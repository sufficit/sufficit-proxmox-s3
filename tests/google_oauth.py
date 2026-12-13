# SPDX-License-Identifier: MIT-0
"""Testes sem rede do perfil Google e do transporte XML."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from urllib.parse import parse_qs

from botocore.awsrequest import AWSResponse
from run import module


class Body(BytesIO):
    def stream(self, *args, **kwargs):
        yield self.read()


class GoogleOAuth(unittest.TestCase):
    def mock(self, target, *args, **kwargs):
        item = patch(target, *args, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def setUp(self):
        self.c = module("sufficit-s3")
        import gcs_oauth
        self.g = gcs_oauth
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.c.SECRETS = root / "priv"
        self.c.SECRETS.mkdir()
        self.c.CACHE = root / "cache"
        self.c.CACHE.mkdir()
        self.mock("gcs_oauth.BINDINGS", root)
        self.mock("socket.socket.connect", side_effect=AssertionError("rede proibida"))
        self.mock("socket.getaddrinfo", side_effect=AssertionError("DNS proibido"))
        self.mount = self.mock("os.path.ismount", return_value=True)
        self.scope = dict(endpoint="https://storage.googleapis.com", bucket="example-bucket",
                          prefix="independente/cluster2", style="path", region="auto")
        self.req = dict(self.scope, id="google-novo", action="probe")
        self.key = dict(type="service_account", token_uri=gcs_oauth.TOKEN_URL,
                        project_id="demo", client_email="pve@example.invalid",
                        private_key_id="key-test", private_key="local-test-private")
        self.keyfile = root / "sa.json"
        self.cfg = root / "google-novo.json"
        self.profile = self.c.SECRETS / "google-novo.json"
        self.binding = dict(key_file=str(self.keyfile), project_id="demo")
        self.c.write_json(self.keyfile, self.key)
        self.c.write_json(self.cfg, self.binding)
        self.data = dict(scope=self.scope, id=self.req["id"], auth="google-oauth",
                         service_account=self.key["client_email"])
        self.c.write_json(self.profile, self.data)

    def test_headers(self):
        issue = self.mock("gcs_oauth.issue_token", side_effect=[("one", 0), ("two", 1e20)])
        sent = []

        def send(request, **kwargs):
            sent.append(request)
            return AWSResponse(request.url, 200, {"x-goog-meta-sha256": "a"*64}, Body(b""))

        s3 = self.c.client(self.req)
        s3.meta.events.register("before-send.s3", send)
        bucket = self.scope["bucket"]
        prefix = self.scope["prefix"] + "/"
        obj = dict(Bucket=bucket, Key=prefix + "index/a.json")
        s3.list_objects_v2(Bucket=bucket, Prefix=prefix + "index/")
        self.assertEqual(sent[-1].headers["Authorization"], b"Bearer one")
        s3.put_object(**obj, Body=b"ok", IfNoneMatch="*", Metadata={"sha256": "test"})
        self.assertEqual(sent[-1].headers["Authorization"], b"Bearer two")
        self.assertEqual(sent[-1].headers["x-goog-if-generation-match"], b"0")
        self.assertEqual(sent[-1].headers["x-goog-meta-sha256"], b"test")
        self.assertNotIn("If-None-Match", sent[-1].headers)
        s3.put_object(**obj, Body=b"edit")
        self.assertNotIn("x-goog-if-generation-match", sent[-1].headers)
        self.assertEqual(s3.head_object(**obj)["Metadata"]["sha256"], "a"*64)
        with self.assertRaises(ValueError):
            s3.get_object(Bucket=bucket, Key="dump/legacy.tar")
        with self.assertRaises(ValueError):
            s3.list_objects_v2(Bucket=bucket, Prefix=prefix + "dump/../")
        with self.assertRaises(ValueError):
            s3.get_object(Bucket="another-bucket", Key=obj["Key"])
        self.assertEqual(len(sent), 4)
        self.assertEqual(issue.call_count, 2)

    def test_binding(self):
        for delta in (dict(id="unknown"), dict(endpoint="https://storage.googleapis.com.example.org"),
                      dict(style="virtual"), dict(prefix="other"), dict(bucket="other")):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.c.client(dict(self.req, **delta), self.data)
        self.mount.return_value = False
        with self.assertRaisesRegex(ValueError, "Cache"):
            self.c.client(self.req)
        self.c.write_json(self.cfg, dict(self.binding, require_cache_mount=False))
        self.c.client(self.req)
        self.c.write_json(self.keyfile, dict(self.key, client_email="other@example.invalid"))
        with self.assertRaisesRegex(ValueError, "divergente"):
            self.c.client(self.req)
        self.c.write_json(self.keyfile, dict(self.key, project_id="wrong"))
        with self.assertRaises(ValueError):
            self.c.client(self.req)
        self.c.write_json(self.keyfile, dict(self.key, token_uri="https://example.org"))
        with self.assertRaises(ValueError):
            self.c.client(self.req)
        self.keyfile.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "Permissões"):
            self.c.client(self.req)

    def test_cli(self):
        self.profile.unlink()
        args = SimpleNamespace(**self.req, replace=False, google_oauth=True)
        healthy = dict(state="verified", stage="done", read="empty")
        with patch.object(self.c.os, "geteuid", return_value=0), \
                patch.object(self.c, "cluster_nodes", return_value={"a": [], "b": ["/usr/bin/ssh", "b"]}), \
                patch.object(self.c, "check_node", return_value=healthy), \
                patch.object(self.c.subprocess, "run") as remote:
            # A leitura dos arquivos usa o dono real em testes sem root.
            with patch.object(self.c, "private_json", side_effect=lambda p: json.loads(p.read_text())):
                remote.return_value.stdout = json.dumps(dict(result=healthy))
                self.c.credentials(args)
            sent = remote.call_args.kwargs["input"]
            self.assertNotIn(self.key["private_key"].encode(), sent)
            self.assertNotIn(str(self.keyfile).encode(), sent)
            self.assertEqual(json.loads(sent)["google_account"], self.key["client_email"])
            self.assertEqual(json.loads(self.profile.read_text()), self.data)
        info = self.c.credential_request(dict(self.req, action="credential-info"))
        self.assertEqual(info["auth"], "google-oauth")
        self.assertNotIn("suffix", info)
        self.assertNotIn(self.key["client_email"], json.dumps(info))
        with self.assertRaises(ValueError):
            self.c.credential_request(dict(self.req, action="credential-add",
                                           google_account="invalid", secret="mixed"))

    def test_local_signing(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization
        import jwt
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        conn = self.mock("gcs_oauth.HTTPSConnection").return_value
        reply = conn.getresponse.return_value
        reply.status = 200
        reply.read.return_value = json.dumps(dict(access_token="tmp", token_type="Bearer", expires_in=3600))
        self.assertEqual(self.g.issue_token(dict(self.key, private_key=pem))[0], "tmp")
        token = parse_qs(conn.request.call_args.args[2])["assertion"][0]
        claims = jwt.decode(token, key.public_key(), algorithms=["RS256"], audience=self.g.TOKEN_URL)
        self.assertEqual(claims["iss"], self.key["client_email"])
        self.assertTrue(claims["scope"].endswith("/devstorage.read_write"))
        reply.status = 302
        with self.assertRaises(ValueError):
            self.g.issue_token(dict(self.key, private_key=pem))


if __name__ == "__main__":
    unittest.main(verbosity=2)
