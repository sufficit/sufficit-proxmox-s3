# SPDX-License-Identifier: MIT-0
"""Validação em ambiente descartável, sem instalar nada no host."""
import hashlib
import fcntl
import contextlib
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen

import boto3
from botocore.exceptions import ClientError
from moto.server import ThreadedMotoServer

ROOT = Path(__file__).resolve().parents[1]
REV = "3ac027fd9fcd8fdfe6bb3acb1e4b58e8cd1cfde8"
HASHES = {
    "Storage.pm": "acdb18649bb2fe10bf85f664db29e30c820cabe5bdb6edbdd87b72b17e6d234d",
    "Storage/Plugin.pm": "daa56816680a8a5e3ff85f2dca6b6c6ef8905d9276b082cba2224f66d5ac8f25",
}


def source(name, *ranges):
    url = f"https://raw.githubusercontent.com/proxmox/pve-storage/{REV}/src/PVE/{name}"
    with urlopen(url, timeout=15) as f:
        raw = f.read(200000)
    if hashlib.sha256(raw).hexdigest() != HASHES[name]:
        raise ValueError("Fonte divergente " + name)
    lines = raw.decode().splitlines()
    return "\n".join(line for a, b in ranges for line in lines[a - 1:b])


def make_api(lab):
    # Exercita as funções públicas selecionadas do PVE sem distribuir o seu código.
    (lab / "PVE").mkdir()
    (lab / "PVE/RESTHandler.pm").write_text(
        "package PVE::RESTHandler; our %routes; sub register_method { $routes{$_[1]->{name}} = $_[1] } 1;\n")
    (lab / "PVE/JSONSchema.pm").write_text(
        "package PVE::JSONSchema; sub get_standard_option {{} } 1;\n")
    (lab / "PVE/Cluster.pm").write_text("package PVE::Cluster; sub cfs_update {} 1;\n")
    (lab / "PVE/RPCEnvironment.pm").write_text(
        "package PVE::RPCEnvironment; sub get {bless {},__PACKAGE__} sub get_user {'root@pam'} "
        "sub fork_worker { $_[4]->('UPID:lab'); return 'UPID:lab' } 1;\n")
    (lab / "PVE/INotify.pm").write_text("package PVE::INotify; sub nodename {'alpha'} 1;\n")
    (lab / "PVE/Notify.pm").write_text(
        "package PVE::Notify; our @events; sub warning {push @events, [@_]} 1;\n")
    (lab / "PVE/LXC").mkdir()
    for cls in ("QemuConfig", "LXC::Config"):
        (lab / "PVE" / (cls.replace("::", "/") + ".pm")).write_text(
            f"package PVE::{cls}; sub load_config {{return {{}}}} "
            "sub get_backup_volumes {return [{included=>1,volume_config=>{size=>40000000}},"
            "{included=>0,volume_config=>{size=>900000000000}}]} 1;\n")
    parts = [
        "package PVE::Storage::Plugin; use PVE::Storage::Plugin;",
        source("Storage/Plugin.pm", (24, 28)),
        """sub lookup {return 'PVE::Storage::Custom::SufficitS3Plugin'}
sub verify_hints {}
package PVE::Storage;
use strict;
use warnings;
use Cwd qw(abs_path);
use POSIX qw(strftime);
use File::Basename qw(basename);
use Time::Local qw(timelocal);
use JSON::PP qw(decode_json);
sub APIVER { 17 }
use PVE::Storage::Custom::SufficitS3Plugin;
sub config {return decode_json($ENV{LAB_CONFIG})}
sub storage_check_enabled {return $_[0]->{ids}->{$_[1]}}
sub parse_volume_id {return split /:/, $_[0], 2}
sub activate_storage {}
sub activate_storage_list {}
""",
        source("Storage.pm", (187, 187), (319, 329), (643, 650), (838, 869),
               (1508, 1531), (1879, 1906), (1914, 1943), (2091, 2214)),
        "1;\n",
    ]
    (lab / "PVE/Storage.pm").write_text("\n".join(parts))


def module(name):
    loader = SourceFileLoader("lab", str(ROOT / "bin" / name))
    obj = module_from_spec(spec_from_loader("lab", loader))
    loader.exec_module(obj)
    return obj


def lab_processes():
    # O runner sem privilégios não pode consultar os descritores de outros
    # usuários. Isole a lista de processos e preserve os descritores reais.
    iterdir = Path.iterdir

    def entries(path):
        if path == Path("/proc"):
            return iter([path / str(os.getpid())])
        return iterdir(path)

    return patch.object(Path, "iterdir", entries)


def check_manager(lab):
    manage = module("sufficit-s3-manage")
    manage.CONF = lab / "vzdump.conf"
    manage.TPL = lab / "index.html.tpl"
    manage.PREVIOUS = lab / "previous-hook"
    original = "bwlimit: 123\nscript: /bin/true # existing\nionice: 8\n"
    tpl = '<script src="/pve2/js/pvemanagerlib.js?ver=9"></script>' + "\n<!-- k8s -->\n"
    manage.CONF.write_text(original)
    old = '    <script type="text/javascript" src="/pve2/js/sufficit-s3.js"></script>\n'
    manage.TPL.write_text(tpl + old)
    for _ in range(2):
        manage.hook(True)
        manage.ui(True)
    assert manage.CONF.read_text().count(manage.HOOK) == 1
    assert manage.TPL.read_text().count(manage.TAG) == 1
    assert manage.TPL.read_text().count("sufficit-s3.js") == 1
    manage.TPL.write_text(tpl)
    manage.ui(None)
    assert manage.TPL.read_text().count(manage.TAG) == 1
    manage.TPL.write_text("unexpected template")
    try:
        manage.ui(None)
    except SystemExit:
        assert manage.TPL.read_text() == "unexpected template"
    else:
        raise AssertionError("Modelo inesperado aceito")
    manage.TPL.write_text(tpl)
    manage.ui(None)
    assert manage.PREVIOUS.read_text().startswith("/bin/true\n")
    for _ in range(2):
        manage.hook(False)
        manage.ui(False)
    manage.ui(None)
    assert manage.CONF.read_text() == original and manage.TPL.read_text() == tpl
    manage.TPL.write_text(tpl + old)
    manage.ui(None)
    assert manage.TAG in manage.TPL.read_text()
    manage.ui(False)
    manage.TPL.write_text("sem ponto de integração")
    try:
        manage.integration(True)
    except SystemExit:
        assert manage.CONF.read_text() == original and not manage.PREVIOUS.exists()
    else:
        raise AssertionError("Falha de integração não detectada")
    manage.TPL.write_text(tpl)
    for _ in range(2):
        manage.integration(True)
        assert manage.status()["ui"] and manage.status()["hook"]
    manage.integration(False)
    assert manage.CONF.read_text() == original and manage.TPL.read_text() == tpl
    assert not manage.status()["hook"] and not manage.status()["ui_enabled"]
    print("OK: integração reversível, atalhos e reversão de falha parcial", flush=True)


def check_security(client, req, s3, key, name):
    def rejected(fn):
        try:
            fn()
        except (OSError, ValueError):
            return
        raise AssertionError("Entrada inválida aceita")

    valid = dict(req, name=name)
    rejected(lambda: client.credential_request(dict(req, action="credential-test")))
    preview = dict(req, action="credential-info", endpoint="https://example.invalid")
    assert client.credential_request(preview) == {"state": "invalid"}
    rejected(lambda: client.credential_request(dict(preview, action="credential-test", access="only-id")))
    rejected(lambda: client.credential_request(dict(preview, access="unused", secret="unused")))
    print("OK: credenciais exigem HTTPS, escopo salvo e par completo", flush=True)
    for field, value in [("endpoint", "http://example.org"), ("endpoint", "https://@example.org"),
                         ("prefix", "pve/../lab"), ("id", "x/y"), ("style", "auto")]:
        rejected(lambda: client.validate(dict(valid, **{field: value})))
    key.chmod(0o640)
    rejected(lambda: client.Store(valid))
    key.chmod(0o600)
    other = key.with_suffix(".original")
    key.rename(other)
    try:
        key.symlink_to(other)
        rejected(lambda: client.Store(valid))
    finally:
        key.unlink(missing_ok=True)
        other.rename(key)
    store = client.Store(valid)
    meta = store.read(name)
    for field, value in [("size", True), ("size", 1.5), ("protected", 1), ("notes", []),
                         ("notes", "é" * 4100), ("upload", "bad"), ("sha256", "0" * 63)]:
        rejected(lambda: store.validate_meta(name, dict(meta, **{field: value})))
    try:
        store.write(dict(meta, notes="concurrent"), create=True)
    except ClientError as exc:
        assert exc.response["ResponseMetadata"]["HTTPStatusCode"] == 412
    else:
        raise AssertionError("Índice existente substituído")
    assert store.read(name) == meta
    index = dict(Bucket=store.bucket, Key=store.index(name))
    with contextlib.closing(s3.get_object(**index)["Body"]) as stream:
        previous = stream.read()
    try:
        s3.put_object(**index, Body=previous + b" " * 65537)
        rejected(lambda: store.read(name))
    finally:
        s3.put_object(**index, Body=previous)
    print("OK: escopo, permissões, links, metadados e publicação condicional", flush=True)


def check_capacity(client, req, size):
    req = dict(req, action="status")
    store = client.Store(req)
    store.usage_file.unlink(missing_ok=True)
    expected = size + 34 * 1024**2
    assert store.run(req) == [0, expected, 0]
    d = client.capacity(req, details=True)
    assert d["source"] == "catalog" and d["backups"] == 2
    prefs = dict(req, plan_gb=3000, cache_warn_gb=25)
    info = client.capacity(prefs, details=True)
    assert info["plan_bytes"] == 3 * 10**12 and info["source"] == "catalog"
    assert info["cache_warn_bytes"] == 25 * 10**9
    assert store.run(prefs) == [0, expected, 0]
    stored = list((client.CACHE / "lab/restore").glob("*.zst"))
    assert len(stored) == 2
    assert d["cache_files"] == sum(f.stat().st_blocks * 512 for f in stored) and d["cache_free"] > 0
    assert d["cache_total"] >= d["cache_free"] + d["cache_used"]
    assert store.run(dict(req, quota_gb=3)) == [3*10**9, expected, 3*10**9 - expected]
    # Nenhum GET de índice adicional quando o ETag permanece igual.
    first = client.private_json(store.usage_file)
    client.write_json(store.usage_file, dict(first, at=0))
    original = store.read
    store.read = lambda *_: (_ for _ in ()).throw(AssertionError("índice relido"))
    assert store.run(req) == [0, expected, 0]
    store.read = original
    # Uma leitura incompleta não pode ser interpretada como 0 backups.
    client.write_json(store.usage_file, dict(first, at=0, entries={}))
    for path in (store.cache.parent / "catalog").glob("*.json"):
        path.unlink()
    store.read = lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("índice inválido"))
    assert store.run(req) == [0, 0, 0]
    assert client.capacity(req)["source"] == "unknown"
    client.write_json(store.usage_file, first)
    other = dict(req, prefix="new-prefix")
    assert client.capacity(other)["source"] == "unknown"
    assert "plan_bytes" not in client.capacity(dict(prefs, capacity_mode="prefix"), details=True)
    for mode in ("prefix", "auto"):
        scoped = dict(prefs, quota_gb=5, capacity_mode=mode)
        assert store.run(scoped) == [5*10**9, expected, 5*10**9-expected]
        details = client.capacity(scoped, details=True)
        assert details["source"] == "quota" and "plan_bytes" not in details
        assert details["indexed_at"] == first["at"]
    print("OK: cota, estimativa, consumo por ETag, validade e cache local", flush=True)


def check_capacity_commands(lab):
    rpc = str(lab / "b/rpc")
    help_text = subprocess.check_output([rpc, "--help"], timeout=10, text=True)
    assert "account-sample" not in help_text
    assert "credentials" in help_text and "rpc" in help_text
    cron = (ROOT / "debian/cache.cron").read_text()
    assert "mega-refresh" not in cron and "audit-daily" in cron and " clean" in cron
    print("OK: comandos de capacidade descontinuados, auditoria e limpeza preservadas", flush=True)


def run(lab, endpoint):
    scope = dict(endpoint=endpoint, region="us-east-1", bucket="sufficit-lab",
                 prefix="pve/lab", style="path")
    cfg = {"type": "sufficits3", "content": {"backup": 1}, "shared": 1,
           **{"ss3-" + k: v for k, v in scope.items()}}
    os.environ["LAB_CONFIG"] = json.dumps({"ids": {"lab": cfg, "local": {"type": "dir"}}})
    secrets = lab / "priv"
    secrets.mkdir()
    key = secrets / "lab.json"
    key.write_text(json.dumps(dict(scope=scope, access="lab", secret="dummy")))
    key.chmod(0o600)
    s3 = boto3.client("s3", aws_access_key_id="lab", aws_secret_access_key="dummy",
                      endpoint_url=endpoint, region_name=scope["region"])
    bucket = scope["bucket"]
    s3.create_bucket(Bucket=bucket)
    admin = lab / "test-admin"
    admin.write_text("#!/bin/sh\ncat >/dev/null\necho '{\"alpha\":[],\"beta\":[]}'\n")
    admin.chmod(0o700)
    for node in ("a", "b"):
        base = lab / node
        base.mkdir()
        client = base / "rpc"
        client.write_text((ROOT / "bin/sufficit-s3").read_text()
                          .replace("/usr/bin/python3 -I", sys.executable + " -I")
                          .replace("/usr/libexec/sufficit-s3-admin", str(admin))
                          .replace('startswith("https://")', 'startswith("http://127.0.0.1:")')
                          .replace("/etc/pve/priv/sufficit-s3", str(secrets))
                          .replace("/var/cache/sufficit-s3", str(base)))
        client.chmod(0o700)
    perl = ["perl", "-T", "-Ilib", "-Itests/stubs", "-I" + str(lab)]
    subprocess.run(perl + ["-c", "bin/sufficit-s3-hook"], check=True, timeout=10)
    hook = (ROOT / "bin/sufficit-s3-hook").read_text()
    hook = hook.replace("my $id =", f"""
$PVE::Storage::Custom::SufficitS3Plugin::ROOT = '{lab}/a';
$PVE::Storage::Custom::SufficitS3Plugin::CLIENT = '{lab}/a/rpc';
my $id =""").replace("/etc/sufficit-s3/previous-hook", str(lab / "previous-hook"))
    (lab / "hook").write_text(hook)
    (lab / "previous-hook").write_text("/bin/echo\n")
    passthrough = subprocess.check_output(["perl", "-Ilib", "-Itests/stubs", "-I" + str(lab),
                                           str(lab / "hook"), "backup-end", "snapshot", "101"],
                                          env=dict(os.environ, STOREID="local"), timeout=10)
    assert passthrough.strip() == b"backup-end snapshot 101"
    print("OK: o hook original recebe os parâmetros para storage local", flush=True)
    subprocess.run(perl + ["tests/flow.t", str(lab)], check=True, timeout=150)
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=bucket)["Contents"]]
    failed = [key for key in keys if "2026_12_05" in key]
    assert len(failed) == 1 and "/dump/" in failed[0], failed
    print("OK: falha ao publicar o catálogo deixou dados sem índice, isolados", flush=True)
    keys.remove(failed[0])
    assert len(keys) == 4, keys
    data = [k for k in keys if "/dump/" in k]
    assert len(data) == 2 and all(k.startswith("pve/lab/") for k in keys)
    big = next(k for k in data if "qemu" in k)
    assert "-2" in s3.head_object(Bucket=bucket, Key=big)["ETag"]
    print("OK: multipart e remoção remota de índice e dados", flush=True)
    # Conteúdo diferente de mesmo tamanho não deve ser instalado no nó B.
    small = next(k for k in data if "lxc" in k)
    name = small.split("/")[-1]
    target = lab / "b/lab/restore" / name
    size = target.stat().st_size
    client = module("sufficit-s3")
    client.CACHE = lab / "b"
    client.SECRETS = secrets
    req = dict(scope, id="lab", name=name, action="restore")
    check_security(client, req, s3, key, name)
    check_capacity(client, req, size)
    with lab_processes():
        check_cache(client, req, s3)
    assert not s3.list_multipart_uploads(Bucket=bucket).get("Uploads")
    check_diagnostics(client, req, key)
    check_capacity_commands(lab)
    check_admin(lab)
    target.unlink()
    original = s3.head_object(Bucket=bucket, Key=small)
    s3.put_object(Bucket=bucket, Key=small, Body=b"x" * size, Metadata=original["Metadata"])
    for invalid, reason in [(req, "SHA-256"), (dict(req, prefix="other"), "Destino diferente"),
                            (dict(req, name="../etc/passwd"), "Nome de backup")]:
        try:
            client.Store(invalid).run(invalid)
        except ValueError as e:
            assert reason in str(e), e
        else:
            raise AssertionError(reason)
    assert not target.exists()
    print("OK: corrupção, desvio do destino e caminho inválido recusados", flush=True)


def check_admin(lab):
    (lab / "PVE/INotify.pm").write_text("package PVE::INotify; sub nodename {'alpha'} 1;\n")
    (lab / "PVE/SSHInfo.pm").write_text("package PVE::SSHInfo; 1;\n")
    admin = lab / "admin"
    code = (ROOT / "bin/sufficit-s3-admin").read_text().replace('die "root required\\n" if $>;', '')
    code = code.replace("/var/cache/sufficit-s3", str(lab / "a"))
    code = code.replace("my $cfg =", f"$PVE::Storage::Custom::SufficitS3Plugin::CLIENT = '{lab}/a/rpc';\nmy $cfg =")
    admin.write_text(code)

    def cli(*args):
        result = subprocess.run(["perl", "-Ilib", "-Itests/stubs", "-I" + str(lab), str(admin), *args],
                                check=True, capture_output=True, timeout=30)
        return json.loads(result.stdout) if result.stdout else None

    for op in ("mega-on", "mega-off", "mega-refresh"):
        result = subprocess.run(["perl", "-Ilib", "-Itests/stubs", "-I" + str(lab), str(admin), op, "lab"],
                                capture_output=True, timeout=10)
        assert result.returncode != 0 and b"unknown operation" in result.stderr
    failed = cli("pending", "lab")
    interrupted = next(row for row in failed if "2026_12_04" in row["name"])
    assert not interrupted["uploaded"]
    assert next(row for row in failed if "2026_12_05" in row["name"])["uploaded"]
    backup = interrupted["name"]
    job = interrupted["job"]
    result = cli("retry", "lab", job, backup)
    assert result["confirmed"] == "lab:backup/" + backup
    assert (lab / "a/jobs" / job / backup).is_file()
    assert not any(row["name"] == backup for row in cli("pending", "lab"))
    assert cli("audit", "lab")["checked"] == 3
    assert cli("audit-on", "lab", "--full")["scheduled"]
    cli("audit-daily")
    report = cli("audit-report", "lab")
    assert report["ok"] and report["full"] and report["verified_bytes"] > 34 * 1024**2
    assert not cli("audit-off", "lab")["scheduled"]
    print("OK: comandos administrativos, reenvio do dump do hook e auditoria periódica", flush=True)


def check_diagnostics(client, req, key):
    before = key.read_bytes()
    data = dict(req, endpoint="https://example.invalid", action="credential-replace",
                access="FAKEID0001", secret="TestWithoutSecrets")
    healthy = dict(state="verified", stage="done", read="ok", latency_ms=8, bytes_per_second=1000)
    with patch.object(client, "cluster_nodes", return_value={"alpha": [], "beta": None}), \
            patch.object(client, "check_node", return_value=healthy):
        assert client.credential_request(data)["state"] == "offline"
        assert key.read_bytes() == before
    with patch.object(client, "cluster_nodes", return_value={"beta": ["/usr/bin/ssh", "node"]}), \
            patch.object(client.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 1)) as run:
        assert client.credential_request(data)["state"] == "unreachable"
        assert data["secret"] not in str(run.call_args.args)
        assert json.loads(run.call_args.kwargs["input"])["action"] == "credential-probe"
        assert key.read_bytes() == before
    if os.geteuid() == 0:
        args = SimpleNamespace(**{k: data[k] for k in ["id", "bucket", "prefix", "style", "region", "endpoint"]},
                               replace=True, stdin=False)
        with patch.object(client.getpass, "getpass", side_effect=["mock", "mock"]), \
                patch.object(client, "cluster_nodes", return_value={"beta": None}):
            try:
                client.credentials(args)
            except ValueError:
                assert key.read_bytes() == before
            else:
                raise AssertionError("CLI aceitou nó offline")
    print("OK: sem uploads pendentes, indisponibilidade, CLI e rotação bloqueada", flush=True)


def check_cache(client, req, s3):
    store = client.Store(req)
    marker = store.cache / (req["name"] + ".cache.json")
    path = store.cache / req["name"]
    record = client.private_json(marker)
    client.write_json(marker, dict(record, at=int(time.time()) - 90000))
    other = client.CACHE / "jobs" / "failed"
    other.mkdir(parents=True, exist_ok=True)
    failed = other / req["name"]
    failed.write_bytes(b"keep")
    admin = dict(req, cache_max_gb=1, cache_reserve_gb=0)
    available = client.cache_stats(admin)["cache_available"]
    reservation = other / ".reserve"
    client.reserve_space(admin, reservation, available - 1000)
    assert client.cache_stats(admin)["cache_available"] == 1000
    for params in (admin, dict(admin, cache_max_gb=0, cache_reserve_gb=9000000)):
        try:
            client.reserve_space(params, other / "second", 2000)
        except ValueError as e:
            assert "Cache sem espaço" in str(e)
        else:
            raise AssertionError("reserva concorrente aceita")
    reservation.unlink()
    assert client.Store(dict(req, cache_ttl_hours=0)).clean_cache() == 0
    with path.open("rb"):
        assert client.file_in_use(path)
        assert store.clean_cache() == 0
    assert not client.file_in_use(path)
    with open(str(path) + ".lock", "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert store.clean_cache() == 0
    assert store.clean_cache() == 1 and not path.exists() and not marker.exists()
    assert failed.read_bytes() == b"keep"
    store.restore(req["name"])
    assert path.exists() and store.clean_cache() == 0
    print("OK: reservas concorrentes, margem, TTL, locks, leitor ativo e preservação de dumps", flush=True)


def check_bandwidth(lab, endpoint):
    # Um PUT pequeno e um multipart dividindo a banda, contra HTTP real do laboratório.
    import concurrent.futures
    c = module("sufficit-s3")
    c.RATE_DIR = lab / "rate"
    c.CACHE = lab / "metrics"
    req = dict(id="speed", endpoint=endpoint, bucket="speed-test", prefix="cluster",
               region="us-east-1", style="path", action="upload", upload_mbps=64)
    keys = dict(access="lab", secret="dummy")
    s3 = c.Store(req, keys).s3
    s3.create_bucket(Bucket=req["bucket"])
    c.PART_SIZE = 5 * c.MiB
    def send(i):
        store = c.Store(req, keys)
        file = lab / f"data-{i}"
        file.write_bytes(bytes(i * c.MiB))
        state = dict(parts=[], identity=c.cache_identity(file),
                     meta=dict(name=f"vzdump-qemu-10{i}-2026_12_10-16_00_01.vma", upload="a"*32,
                               sha256=c.checksum(file), size=file.stat().st_size))
        budget = c.UploadBudget(req)
        with c.Transfer(dict(req, name=state["meta"]["name"]), "upload") as tracker:
            budget.tracker = tracker
            tracker.stage("upload", size=file.stat().st_size)
            store.s3.meta.events.register("request-created.s3", tracker.attempt)
            store.transfer(file, lab / f"record-{i}", state, budget)
            store.verify(state["meta"]["name"], state["meta"])
        assert tracker.row["retries"] == (1 if i == 11 else 0), tracker.row
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        start = time.monotonic()
        list(pool.map(send, [4, 11]))
        elapsed = time.monotonic() - start
    measured = 15 * c.MiB * 8 / elapsed / 1000000
    print(f"Teste HTTP local com dois envios simultâneos, {measured:.2f} Mb/s agregados", flush=True)
    assert measured <= 65 and measured > 0 and (c.RATE_DIR / "speed.rate").exists()
    assert sorted(row["retries"] for row in c.transfer_status(req)["history"]) == [0, 1]
    print("OK: HTTP 503 local, uma repetição automática registrada", flush=True)


def fail_catalog_put(app):
    failed_part = False
    def wrapped(env, respond):
        nonlocal failed_part
        if (not failed_part and env["REQUEST_METHOD"] == "PUT" and "/speed-test/" in env["PATH_INFO"]
                and "partNumber=2" in env["QUERY_STRING"]):
            failed_part = True
            respond("503 Service Unavailable", [("Content-Type", "application/xml")])
            return [b"<Error><Code>SlowDown</Code><Message>Lab</Message></Error>"]
        if env["REQUEST_METHOD"] == "PUT" and "Credential=LABREADONLY/" in env.get("HTTP_AUTHORIZATION", ""):
            respond("403 Forbidden", [("Content-Type", "application/xml")])
            return [b"<Error><Code>AccessDenied</Code></Error>"]
        if env["REQUEST_METHOD"] == "GET" and "Credential=LABDENIED/" in env.get("HTTP_AUTHORIZATION", ""):
            respond("403 Forbidden", [("Content-Type", "application/xml")])
            return [b"<Error><Code>AccessDenied</Code><Message>DoNotEcho</Message></Error>"]
        path = env["PATH_INFO"]
        if env["REQUEST_METHOD"] == "PUT" and "/index/" in path and "2026_12_05" in path:
            respond("403 Forbidden", [("Content-Type", "application/xml")])
            return [b"<Error><Code>AccessDenied</Code><Message>Test</Message></Error>"]
        return app(env, respond)
    return wrapped


if __name__ == "__main__":
    os.chdir(ROOT)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    subprocess.run(["node", "tests/ui.js"], timeout=10, check=True)
    with tempfile.TemporaryDirectory(prefix="sufficit-s3-") as temp:
        lab = Path(temp)
        check_manager(lab)
        make_api(lab)
        server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
        server.start()
        try:
            server._server.app = fail_catalog_put(server._server.app)
            host, port = server.get_host_and_port()
            check_bandwidth(lab, f"http://{host}:{port}")
            run(lab, f"http://{host}:{port}")
        finally:
            server.stop()
