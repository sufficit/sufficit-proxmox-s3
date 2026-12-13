# SPDX-License-Identifier: MIT-0
"""Ensaios de interrupção e auditoria com um S3 descartável em memória."""
import fcntl
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import uuid
from unittest.mock import patch

from moto import mock_aws
from run import lab_processes, module


class Maintenance(unittest.TestCase):
    def setUp(self):
        self.enterContext(lab_processes())
        mock = mock_aws()
        mock.start()
        self.addCleanup(mock.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client = c = module("sufficit-s3")
        c.CACHE = Path(tmp.name)
        c.SECRETS = c.CACHE / "priv"
        c.SECRETS.mkdir()
        c.PART_SIZE = 5 * c.MiB
        self.name = "vzdump-qemu-500-2026_12_11-00_00_00.vma.zst"
        self.req = dict(id="lab", job=str(uuid.uuid4()), name=self.name, protected=True, notes="cópia",
                        action="upload", endpoint="https://s3.amazonaws.com", region="us-east-1",
                        bucket="test-backup", prefix="lab", style="path")
        c.write_json(c.SECRETS / "lab.json", dict(scope=c.validate(self.req), access="test", secret="test"))
        self.store = c.Store(self.req)
        self.s3 = self.store.s3
        self.s3.create_bucket(Bucket=self.store.bucket)
        self.folder = c.CACHE / "jobs" / self.req["job"]
        self.folder.mkdir(mode=0o700, parents=True)
        self.source = self.folder / self.name
        self.source.write_bytes(b"test")
        self.journal = self.folder / (self.name + ".upload.json")
        c.write_json(self.folder / ".job", {"id": "lab"})
        c.write_json(self.folder / ".active", {"id": "lab", "name": self.name})
        replace = patch.object(c, "client", return_value=self.s3)
        replace.start()
        self.addCleanup(replace.stop)

    def abort(self):
        (self.folder / ".job").unlink()
        (self.folder / ".active").rename(self.folder / (self.name + ".failed.json"))

    def retry(self):
        return self.client.upload_request(dict(self.req, retry=True))

    def cached_backup(self):
        self.req["protected"] = False
        meta = self.client.upload_request(self.req)
        self.store.commit(self.name, meta)
        self.store.restore(self.name)
        self.cached = self.store.cache / self.name
        self.marker = self.store.cache / (self.name + ".cache.json")
        self.record = self.client.private_json(self.marker)
        self.expired = dict(self.record, at=self.record["at"] - 90000)
        self.client.write_json(self.marker, self.expired)
        return meta

    def test_deleted_restore_cache(self):
        meta = self.cached_backup()
        # Outro nó remove o volume pelo mesmo caminho que o PVE usa.
        self.client.Store(self.req).run(dict(self.req, action="delete", upload=meta["upload"]))
        self.client.write_json(self.marker, self.record)
        self.assertEqual(self.store.clean_cache(), 0)
        self.client.write_json(self.marker, self.expired)
        self.assertEqual(self.client.Store(dict(self.req, cache_ttl_hours=0)).clean_cache(), 0)
        with self.cached.open("rb"):
            self.assertEqual(self.store.clean_cache(), 0)
        with open(str(self.cached) + ".lock", "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.store.clean_cache(), 0)
        with patch.object(self.client, "file_in_use", side_effect=PermissionError) as readers:
            self.assertEqual(self.store.clean_cache(), 0)
            readers.assert_called_once_with(self.cached)
            self.assertTrue(self.cached.exists() and self.marker.exists())
        with patch.object(self.s3, "delete_object", side_effect=AssertionError("DELETE no S3")):
            self.assertEqual(self.store.clean_cache(), 1)
            self.assertEqual(self.store.clean_cache(), 0)
        self.assertFalse(self.cached.exists() or self.marker.exists())
        self.assertTrue(self.source.exists())

    def test_cache_incomplete_deletion(self):
        meta = self.cached_backup()
        data = self.store.data(self.name, meta)
        self.s3.delete_object(Bucket=self.store.bucket, Key=data)
        self.assertEqual(self.store.clean_cache(), 0)
        self.s3.delete_object(Bucket=self.store.bucket, Key=self.store.index(self.name))
        self.s3.put_object(Bucket=self.store.bucket, Key=data, Body=b"test")
        self.assertEqual(self.store.clean_cache(), 0)
        self.s3.delete_object(Bucket=self.store.bucket, Key=data)
        self.store.write(dict(meta, upload=uuid.uuid4().hex))
        self.assertEqual(self.store.clean_cache(), 0)
        self.assertTrue(self.cached.exists() and self.marker.exists())

    def test_cache_ambiguous_absence(self):
        self.cached_backup()
        self.store.run(dict(self.req, action="delete"))
        for op in ("get_object", "head_object", "list_objects_v2"):
            for code, status in (("AccessDenied", 403), ("NoSuchBucket", 404), ("SlowDown", 503)):
                err = self.client.ClientError({"Error": {"Code": code},
                                               "ResponseMetadata": {"HTTPStatusCode": status}}, op)
                with self.subTest(op=op, code=code), patch.object(self.s3, op, side_effect=err):
                    self.assertEqual(self.store.clean_cache(), 0)
            with patch.object(self.s3, op, side_effect=TimeoutError):
                self.assertEqual(self.store.clean_cache(), 0)
        with patch.object(self.s3, "list_objects_v2", return_value={"IsTruncated": True}):
            self.assertEqual(self.store.clean_cache(), 0)
        self.assertTrue(self.cached.exists() and self.marker.exists())

    def test_cache_marker_guard(self):
        self.cached_backup()
        self.store.run(dict(self.req, action="delete"))
        for change in ({"scope": {}}, {"sha256": "bad"}, {"upload": "bad"}, {"at": True}):
            self.client.write_json(self.marker, dict(self.expired, **change))
            self.assertEqual(self.store.clean_cache(), 0)
        self.client.write_json(self.marker, self.expired)
        self.cached.write_bytes(b"replacement")
        self.assertEqual(self.store.clean_cache(), 0)
        self.assertEqual(self.cached.read_bytes(), b"replacement")

    def test_cache_inconsistent_listing_and_races(self):
        meta = self.cached_backup()
        self.store.run(dict(self.req, action="delete"))
        key = self.store.data(self.name, meta)
        # HEAD pode ver o dump mesmo quando a listagem não o devolveu.
        with patch.object(self.s3, "head_object", return_value={"ContentLength": meta["size"]}):
            self.assertEqual(self.store.clean_cache(), 0)
        pages = self.s3.get_paginator("list_objects_v2")
        for last in ({"Contents": [{"Key": key}], "IsTruncated": False},
                     {"IsTruncated": True}, {"Contents": []}):
            def listing(**params):
                prefix = params["Prefix"]
                if prefix.endswith("index/"):
                    yield {"Prefix": prefix, "IsTruncated": False}
                else:
                    yield {"Prefix": prefix, "IsTruncated": True}
                    yield dict(last, Prefix=prefix)
            with patch.object(pages, "paginate", side_effect=listing), \
                    patch.object(self.s3, "get_paginator", return_value=pages):
                self.assertEqual(self.store.clean_cache(), 0)

        def renew(**kwargs):
            self.client.write_json(self.marker, self.record)
            raise self.client.ClientError({"Error": {"Code": "404"},
                                           "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")
        with patch.object(self.s3, "head_object", side_effect=renew):
            self.assertEqual(self.store.clean_cache(), 0)
        self.assertTrue(self.cached.exists())
        self.assertEqual(self.client.private_json(self.marker), self.record)

    def test_cache_cleanup_scoped_and_batched(self):
        self.cached_backup()
        self.store.run(dict(self.req, action="delete"))
        c = self.client
        names = [self.name.replace("qemu-500", "qemu-" + str(i)) for i in (501, 502)]
        for name in names:
            path = self.store.cache / name
            path.write_bytes(self.cached.read_bytes())
            (self.store.cache / (name + ".lock")).touch()
            c.write_json(self.store.cache / (name + ".cache.json"),
                         dict(self.expired, identity=c.cache_identity(path), upload=uuid.uuid4().hex))
        with self.assertRaises(ValueError):
            self.store.clean_cache(only="../" + self.name)
        self.assertEqual(self.store.clean_cache(only=self.name), 1)
        self.assertTrue(all((self.store.cache / name).exists() for name in names))
        with patch.object(self.s3, "get_paginator", wraps=self.s3.get_paginator) as pages:
            self.assertEqual(self.store.clean_cache(), 2)
            self.assertEqual(pages.call_count, 2)
        self.assertEqual(self.store.clean_cache(), 0)

    def test_part_plan(self):
        c = self.client
        c.PART_SIZE = 32 * c.MiB
        self.assertEqual(c.part_plan(10**11, 0, 3), (32*c.MiB, 3))
        self.assertEqual(c.part_plan(10**12, 12500000, 3), (96*c.MiB, 3))
        self.assertEqual(c.part_plan(10**9, 125000, 3), (5*c.MiB, 1))
        for size in [32*c.MiB, 10**11, 10**12, 3*10**12, 5*1024*10000*c.MiB]:
            for rate in (0, 125000, 12500000):
                width, workers = c.part_plan(size, rate, 3)
                self.assertTrue(5*c.MiB <= width <= 5120*c.MiB)
                self.assertTrue(1 <= workers <= 3)
                self.assertLessEqual((size + width - 1) // width, 10000)
        with self.assertRaises(ValueError):
            c.part_plan(5120 * 10000 * c.MiB + 1, 0, 3)

    def test_expired_upload(self):
        self.source.write_bytes(bytes(6 * self.client.MiB))
        with patch.object(self.s3, "complete_multipart_upload", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            self.client.upload_request(self.req)
        self.abort()
        state = self.client.private_json(self.journal)
        self.s3.abort_multipart_upload(Bucket=self.store.bucket, Key=self.store.data(self.name, state["meta"]),
                                       UploadId=state["multipart"])
        # Moto não retorna NoSuchUpload de forma consistente em CompleteMultipartUpload.
        expired = self.client.ClientError({"Error": {"Code": "NoSuchUpload"}}, "CompleteMultipartUpload")
        with patch.object(self.s3, "complete_multipart_upload", side_effect=expired), self.assertRaisesRegex(ValueError, "expirado"):
            self.retry()
        self.assertEqual(self.client.private_json(self.journal)["parts"], [])
        self.assertIsNone(self.store.read(self.name, optional=True))
        self.assertTrue(self.source.exists())
        self.assertEqual(self.retry(), state["meta"])

    def test_optional_listing(self):
        listing = self.s3.list_objects_v2
        denied = self.client.ClientError({"Error": {"Code": "AccessDenied"},
                                          "ResponseMetadata": {"HTTPStatusCode": 403}}, "ListObjectsV2")
        def restricted(**kw):
            if kw["Prefix"].endswith("dump/"):
                raise denied
            return listing(**kw)
        with patch.object(self.s3, "list_objects_v2", side_effect=restricted):
            row = self.client.check_node(self.req, {})
        self.assertEqual(row["state"], "verified")
        self.assertEqual(row["dump"], "denied")
        self.assertEqual(row["abort"], "ok")

    def test_catalog(self):
        meta = self.client.upload_request(self.req)
        self.store.commit(self.name, meta)
        other = self.client.Store(self.req)
        with patch.object(self.store, "read", wraps=self.store.read) as reads:
            self.assertEqual(self.store.listing(None), [meta])
            self.assertEqual(self.store.listing(500), [meta])
            self.assertEqual(reads.call_count, 1)
            other.write(dict(meta, notes="nova nota"))
            self.assertEqual(self.store.listing(None)[0]["notes"], "nova nota")
            self.assertEqual(reads.call_count, 2)
            self.store.req["fresh"] = True
            self.store.listing(None)
            self.assertEqual(reads.call_count, 3)
            self.store.req.pop("fresh")
            self.s3.delete_object(Bucket=self.store.bucket, Key=self.store.index(self.name))
            self.assertEqual(self.store.listing(None), [])
            self.assertFalse(list((self.store.cache.parent / "catalog").glob("*.json")))

    def test_catalog_large(self):
        # Somente metadados sintéticos. Nenhum dump ou acesso à rede.
        names = [f"vzdump-lxc-{i}-2026_12_11-00_00_00.tar.zst" for i in range(100, 1100)]
        tags = dict.fromkeys(names, "A")
        def read(name, expected_etag=None):
            return dict(name=name, size=80, upload="b"*32, sha256="a"*64, notes=expected_etag, protected=False)
        with patch.object(self.store, "indexes", side_effect=lambda: iter(tags.items())), \
                patch.object(self.store, "read", side_effect=read) as fetch:
            self.assertEqual(len(self.store.listing(None)), 1000)
            self.assertEqual(fetch.call_count, 1000)
            fetch.reset_mock()
            self.assertEqual(len(self.store.listing(None)), 1000)
            self.assertEqual(fetch.call_count, 0)
            tags[names[0]] = "B"
            self.assertEqual(self.store.listing(None)[0]["notes"], "B")
            self.assertEqual(fetch.call_count, 1)

    def test_progress(self):
        c = self.client
        with c.Transfer(self.req, "upload") as tr:
            tr.stage("upload", size=1000, done=300)
            tr.progress(80)
            tr.attempt(type("Request", (), {"context": {"retries": {"attempt": 2}}}))
            tr.save(True)
            status = c.dashboard(self.req)
            self.assertEqual(status["uploads"][0]["done"], 380)
            self.assertEqual(status["uploads"][0]["transferred"], 80)
            self.assertEqual(status["uploads"][0]["retries"], 1)
            self.assertFalse(c.dashboard(dict(self.req, prefix="other"))["uploads"])
            with patch.object(c, "process_marker", return_value=None):
                self.assertEqual(c.dashboard(self.req)["history"][0]["state"], "interrupted")
        self.assertFalse(c.dashboard(self.req)["uploads"])
        with self.assertRaises(ValueError), c.Transfer(self.req, "upload"):
            raise ValueError("confidential")
        data = c.dashboard(self.req)
        self.assertNotIn("confidential", str(data))
        self.assertEqual(len(data["history"]), 2)
        self.assertEqual({x["state"] for x in data["history"]}, {"ok", "failed"})

    @unittest.skipUnless(shutil.which("age-keygen") and shutil.which("age"), "age não instalado")
    def test_encryption(self):
        c = self.client
        c.AGE, c.AGE_KEYGEN = shutil.which("age"), shutil.which("age-keygen")
        key = c.SECRETS / "trial"
        subprocess.run([c.AGE_KEYGEN, "-o", str(key)], check=True, capture_output=True, timeout=8)
        pub = subprocess.check_output([c.AGE_KEYGEN, "-y", key], timeout=8).decode().strip()
        actual = c.SECRETS / ("lab." + pub + ".age")
        self.req.update(age_recipient=pub)
        self.source.write_bytes(os.urandom(6 * c.MiB))
        with self.assertRaisesRegex(ValueError, "indisponível"):
            c.upload_request(self.req)
        self.assertFalse(list(self.store.indexes()))
        self.assertNotIn("Contents", self.s3.list_objects_v2(Bucket=self.store.bucket))
        key.rename(actual)
        with patch.object(self.s3, "complete_multipart_upload", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            c.upload_request(self.req)
        self.abort()
        with self.assertRaisesRegex(ValueError, "política"):
            c.upload_request(dict(self.req, retry=True, age_recipient=""))
        meta = self.retry()
        self.assertEqual(meta["age"], pub)
        self.assertGreater(meta["size"], meta["plain_size"])
        self.assertNotEqual(meta["sha256"], meta["plain_sha256"])
        obj = self.s3.get_object(Bucket=self.store.bucket, Key=self.store.data(self.name, meta))
        self.assertTrue(obj["Body"].read(40).startswith(b"age-encryption.org/v1"))
        with patch.object(c.time, "time", return_value=c.time.time() + 90000):
            self.store.audit(orphans=True)
            recovered = self.store.check_recovery(self.name, meta["upload"])
            self.assertEqual(recovered["meta"]["age"], pub)
        self.store.commit(self.name, meta)
        self.req.pop("age_recipient")
        actual.rename(key)
        with self.assertRaisesRegex(ValueError, "indisponível"):
            self.store.restore(self.name)
        self.assertFalse((self.store.cache / self.name).exists())
        key.rename(actual)
        self.store.restore(self.name)
        self.assertEqual((self.store.cache / self.name).read_bytes(), self.source.read_bytes())
        self.assertNotIn("AGE-SECRET", str(c.dashboard(self.req)))

    def test_forecast(self):
        c = self.client
        now = int(c.time.time())
        req = dict(self.req, plan_gb=3)
        row = dict(scope=c.validate(req), count=1, at=now, bytes=10**9)
        self.store.usage_file.parent.mkdir(parents=True)
        for i in (2, 1, 0):
            row["samples"] = c.usage_samples(row, now - 86400*i, 10**9-i*10**8)
            c.write_json(self.store.usage_file, row)
            if i:
                self.assertNotIn("days", c.forecast(req))
        self.assertEqual(c.forecast(req)["days"], 20)
        self.assertEqual(c.forecast(dict(req, quota_gb=2))["days"], 10)
        self.assertNotIn("days", c.forecast(dict(req, capacity_mode="prefix")))
        row["samples"][0][1] = 10**9
        c.write_json(self.store.usage_file, row)
        self.assertFalse(c.forecast(req)["growing"])

    def test_resume(self):
        self.source.write_bytes(os.urandom(11 * self.client.MiB))
        upload = self.s3.upload_part
        def flaky(**kwargs):
            if kwargs["PartNumber"] == 2:
                raise TimeoutError
            return upload(**kwargs)
        with patch.object(self.s3, "upload_part", side_effect=flaky), self.assertRaises(TimeoutError):
            self.client.upload_request(self.req)
        self.assertFalse(self.client.pending(self.req))
        self.assertIsNone(self.store.read(self.name, optional=True))
        with self.assertRaises(ValueError):
            self.retry()
        self.abort()
        self.assertEqual(self.client.pending(self.req)[0]["parts"], 2)
        self.client.PART_SIZE = 32 * self.client.MiB
        self.req["upload_workers"] = 1
        with patch.object(self.s3, "upload_part", wraps=upload) as sent:
            meta = self.retry()
            self.assertEqual([x.kwargs["PartNumber"] for x in sent.call_args_list], [2])
        h = self.client.dashboard(self.req)["history"]
        self.assertEqual({x["state"] for x in h}, {"ok", "failed"})
        self.assertEqual((h[0]["state"], h[0]["retry"]), ("ok", True))
        self.assertEqual(h[0]["transferred"], 5 * self.client.MiB)
        self.assertTrue(any(x["retry"] and x["state"] == "failed" for x in h[1:]))
        self.assertTrue(meta["protected"])
        self.assertEqual(meta["notes"], "cópia")
        self.assertEqual(meta["sha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.store.commit(self.name, meta)
        self.store.restore(self.name)
        self.assertEqual(self.source.read_bytes(), (self.store.cache / self.name).read_bytes())
        self.assertEqual(self.retry(), meta)

    def test_publish_only(self):
        meta = self.client.upload_request(self.req)
        self.abort()
        with patch.object(self.s3, "put_object", side_effect=AssertionError):
            self.assertEqual(self.retry(), meta)
        self.assertTrue(self.source.is_file())

    def test_after_restart(self):
        meta = self.client.upload_request(self.req)
        state = self.client.private_json(self.journal)
        self.client.write_json(self.journal, dict(state, boot="another-boot"))
        self.assertEqual(self.client.pending(self.req)[0]["name"], self.name)
        self.assertEqual(self.retry(), meta)

    def test_guards(self):
        self.client.upload_request(self.req)
        self.abort()
        with self.source.open("rb") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.retry()
        with self.assertRaises(ValueError):
            self.client.upload_request(dict(self.req, prefix="other", retry=True))
        self.assertFalse(self.client.dashboard(dict(self.req, prefix="other"))["pending"])
        t = self.source.stat().st_mtime_ns
        self.source.write_bytes(b"edit")
        os.utime(self.source, ns=(t, t))
        with self.assertRaises(ValueError):
            self.retry()

    def test_no_incomplete_dump(self):
        self.abort()
        with self.assertRaises(FileNotFoundError):
            self.retry()
        self.assertFalse(self.client.pending(self.req))
        self.assertIsNone(self.store.read(self.name, optional=True))

    def test_integrity(self):
        meta = self.client.upload_request(self.req)
        self.store.commit(self.name, meta)
        ok = self.store.audit(full=True)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["verified_bytes"], meta["size"])
        self.assertEqual(ok["checked"], 1)
        self.s3.put_object(Bucket=self.store.bucket, Key=self.store.data(self.name, meta),
                           Body=b"fake", Metadata={"sha256": meta["sha256"]})
        self.assertTrue(self.store.audit()["ok"])
        bad = self.store.audit(full=True)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["details"][0]["code"], "checksum")
        self.assertEqual(bad, self.client.maintenance(dict(self.req, action="audit-report")))
        self.s3.delete_object(Bucket=self.store.bucket, Key=self.store.data(self.name, meta))
        self.assertEqual(self.store.audit()["errors"], 1)

    def test_orphans(self):
        meta = self.client.upload_request(self.req)
        self.assertEqual(self.store.audit(orphans=True)["recent"], 1)
        with patch.object(self.client.time, "time", return_value=self.client.time.time() + 90000):
            result = self.store.audit(orphans=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["candidates"], 1)
            self.assertEqual(result["details"][0]["upload"], meta["upload"])
            self.store.commit(self.name, meta)
            self.assertTrue(self.store.audit(orphans=True)["ok"])
        get_pages = self.s3.get_paginator
        count = 0
        def limited(op):
            nonlocal count
            count += 1
            if count == 2:
                raise self.client.ClientError({"Error": {"Code": "AccessDenied"}}, "ListObjectsV2")
            return get_pages(op)
        with patch.object(self.s3, "get_paginator", side_effect=limited):
            partial = self.store.audit(orphans=True)
            self.assertEqual(partial["orphan_scan"], "incomplete")
            self.assertFalse(partial["ok"])
            self.assertEqual(partial["errors"], 1)
        self.store.verify(self.name, meta)

    def test_recovery_and_dashboard(self):
        c = self.client
        meta = c.upload_request(self.req)
        name, uid = self.name, meta["upload"]
        self.abort()
        self.assertEqual(len(c.dashboard(self.req)["pending"]), 1)
        self.store.audit(orphans=True)
        with self.assertRaises(ValueError):
            self.store.check_recovery(name, uid)
        with patch.object(c.time, "time", return_value=c.time.time() + 90000):
            self.store.audit(orphans=True)
            with self.assertRaises(ValueError):
                self.store.check_recovery(name, "b"*32)
            checked = self.store.check_recovery(name, uid)
            self.store.recover(checked)
            self.assertTrue(self.store.read(name)["protected"])
            self.assertEqual(self.store.read(name)["notes"], "")
            with self.assertRaises(ValueError):
                self.store.recover(checked)
            self.assertTrue(self.store.audit(full=True, orphans=True)["ok"])
            self.assertEqual(c.dashboard(self.req)["report"]["candidates"], 0)
            self.assertFalse(c.read_sample(self.store.cache.parent/"audit.json",
                                           dict(c.validate(self.req), prefix="other")))

    def test_bad_recovery(self):
        c = self.client
        meta = c.upload_request(self.req)
        key = self.store.data(self.name, meta)
        self.s3.put_object(Bucket=self.store.bucket, Key=key, Body=b"fake", Metadata={"sha256":meta["sha256"]})
        with patch.object(c.time, "time", return_value=c.time.time() + 90000):
            self.store.audit(orphans=True)
            with self.assertRaisesRegex(ValueError, "Integridade"):
                self.store.check_recovery(self.name, meta["upload"])
        self.assertIsNone(self.store.read(self.name, optional=True))

    def test_download_status(self):
        c = self.client
        self.store.cache.mkdir(parents=True)
        with c.DownloadProgress(self.req, self.name, 800) as p:
            p(800)
            p.verifying()
            row = c.dashboard(self.req)["downloads"][0]
            self.assertEqual(row["stage"], "verify")
            self.assertEqual(row["done"], 800)
        self.assertEqual(c.dashboard(self.req)["downloads"], [])

    def test_warnings(self):
        c = self.client
        self.req.update(cache_warn_gb=9000000, max_age_hours=1)
        self.assertTrue(self.store.audit()["low_cache"])
        self.assertEqual(self.store.audit()["overdue"], 1)
        meta = c.upload_request(self.req)
        self.store.commit(self.name, meta)
        with patch.object(c.time, "time", return_value=2050000000):
            self.assertEqual(self.store.audit()["overdue"], 1)
        self.req.update(cache_warn_gb=0, max_age_hours=0)
        self.assertTrue(self.store.audit()["ok"])

    def test_schedule(self):
        def run(action, **extra):
            return self.client.maintenance(dict(self.req, action=action, **extra))
        self.assertTrue(run("audit-on", full=True)["scheduled"])
        self.assertTrue(run("audit-daily")["full"])
        self.assertTrue(run("audit-report")["ok"])
        with self.assertRaises(ValueError):
            run("audit-daily", prefix="elsewhere")
        self.assertFalse(run("audit-off")["scheduled"])
        with self.assertRaises(FileNotFoundError):
            run("audit-daily")

    def test_capacity_ignores_legacy_sample(self):
        c = self.client
        req = dict(self.req, plan_gb=3000)
        scope = c.validate(req)
        # Uma atualização não deve reutilizar a última amostra da versão anterior.
        legacy = c.SECRETS / "capacity/lab.json"
        legacy.parent.mkdir()
        c.write_json(legacy, dict(scope=scope, at=int(c.time.time()), total=10**12, used=123))
        self.store.usage_file.parent.mkdir(exist_ok=True)
        with patch.object(c.subprocess, "run", side_effect=AssertionError):
            self.assertEqual(c.capacity(req)["source"], "unknown")
            c.write_json(self.store.usage_file, dict(scope=scope, at=int(c.time.time()), bytes=42, count=1))
            info = c.capacity(req, details=True)
            self.assertEqual((info["source"], info["used"], info["total"], info["avail"]), ("catalog", 42, 0, 0))
            self.assertEqual(info["plan_bytes"], 3 * 10**12)
            self.assertNotIn("account_state", info)
            self.assertNotIn("sampled_at", info)
            self.assertEqual(c.capacity(dict(req, quota_gb=1))["avail"], 10**9 - 42)


if __name__ == "__main__":
    unittest.main(verbosity=2)
