# SPDX-License-Identifier: MIT-0
"""Ensaios descartáveis de assinatura, APT local e ciclo do pacote Debian."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile

SRC = Path(__file__).resolve().parents[1]
PACKAGE = "sufficit-proxmox-s3"


def run(*cmd, cwd=None, env=None, reject=False):
    proc = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=125)
    if bool(proc.returncode) != reject:
        raise RuntimeError(f"Resultado inesperado em {cmd[0]} ({proc.returncode})\n"
                           + proc.stdout.decode(errors="replace")[-1300:])
    return proc.stdout.decode(errors="replace")


def sign(repo, version):
    # Nunca consultar o chaveiro de produção. O agente GPG usa uma pasta temporária.
    with tempfile.TemporaryDirectory(prefix="ss3-gpg-") as home:
        env = dict(os.environ, GNUPGHOME=home)
        gpg = ["gpg", "--batch", "--no-options"]
        try:
            run(*gpg, "--pinentry-mode", "loopback", "--passphrase", "",
                "--quick-generate-key", "S3 Compatible LAB ONLY <test@example.invalid>",
                "rsa3072", "sign", "21d", env=env)
            records = run(*gpg, "--with-colons", "--list-keys", env=env)
            fpr = next(line.split(":")[9] for line in records.splitlines() if line.startswith("fpr:"))
            run("/usr/bin/python3", "-I", SRC / "tools/apt-repo.py", "--version", version,
                "--key", fpr, "--output", repo, "--dist", SRC / "dist", env=env)
            assert (repo / "FINGERPRINT").read_text().strip() == fpr
            (repo / "LAB-ONLY.txt").write_text(
                "Somente laboratório. Chave descartável. Não distribuir nem confiar em produção.\n")
        finally:
            run("gpgconf", "--homedir", home, "--kill", "gpg-agent", env=env)
    print("OK · assinatura do repositório e dos hashes com chave descartável", flush=True)


def fixture_status():
    versions = {"pve-manager": "9.3.1", "libpve-storage-perl": "9.3",
                "perl": "5.40", "ca-certificates": "20260101", "python3": "3.13",
                "python3-jwt": "2.10", "python3-cryptography": "43.0"}
    return "".join(f"Package: {p}\nStatus: install ok installed\nArchitecture: amd64\n"
                   f"Version: {v}\nMaintainer: Test <test@example.invalid>\nDescription: Lab\n\n"
                   for p, v in versions.items())


def apt_config(base, repo):
    # APT_CONFIG é lido antes dos fragmentos. Desabilitar fontes e hooks do hospedeiro.
    for folder in ("lists/partial", "cache/archives/partial", "etc/empty", "log", "download"):
        (base / folder).mkdir(parents=True, exist_ok=True)
    (base / "status").write_text(fixture_status())
    (base / "etc/apt.conf").write_text(f"""
Dir::Etc "{base}/etc";
Dir::Etc::Parts "empty";
Dir::Etc::main "empty.conf";
Dir::Etc::sourcelist "test.sources";
Dir::Etc::sourceparts "empty";
Dir::Etc::trustedparts "empty";
Dir::Etc::trusted "empty.gpg";
Dir::State "{base}";
Dir::State::status "{base}/status";
Dir::Cache "{base}/cache";
Dir::Log "{base}/log";
APT::Architecture "amd64";
APT::Update::Error-Mode "any";
Acquire::Languages "none";
Acquire::Retries "0";
""")
    (base / "etc/test.sources").write_text(
        f"Types: deb\nURIs: {repo.as_uri()}\nSuites: trixie\nComponents: main\n"
        f"Architectures: amd64\nSigned-By: {repo}/{PACKAGE}.gpg\n")
    return dict(os.environ, APT_CONFIG=str(base / "etc/apt.conf"), LC_ALL="C")


def apt_test(lab, repo, version):
    # Os testes negativos modificam só a réplica, nunca os artefatos de saída.
    server = lab / "server"
    shutil.copytree(repo, server)
    base = lab / "apt"
    env = apt_config(base, server)
    run("apt-get", "update", env=env)
    result = run("apt-cache", "policy", PACKAGE, env=env)
    assert f"Candidate: {version}" in result, result
    result = run("apt-get", "--simulate", "--no-install-recommends", "install",
                 PACKAGE + "=" + version, env=env)
    assert f"Inst {PACKAGE} " in result, result
    run("apt-get", "download", PACKAGE + "=" + version, cwd=base / "download", env=env)
    deb = next((base / "download").glob("*.deb"))
    name = f"{PACKAGE}_{version}_all.deb"
    assert deb.read_bytes() == (SRC / "dist" / name).read_bytes()
    print("OK · APT isolado verificou a assinatura, resolveu as dependências simuladas e baixou o pacote", flush=True)

    copy = next((server / "pool").rglob(name))
    with copy.open("r+b") as f:
        f.write(b"X")
    bad = lab / "download-bad"
    bad.mkdir()
    error = run("apt-get", "download", PACKAGE + "=" + version, cwd=bad, env=env, reject=True)
    assert "Hash Sum mismatch" in error, error
    signed = server / "dists/trixie/InRelease"
    msg = signed.read_bytes()
    assert b"Origin: Sufficit" in msg
    signed.write_bytes(msg.replace(b"Origin: Sufficit", b"Origin: Tampered"))
    rejected = apt_config(lab / "rejected", server)
    error = run("apt-get", "update", env=rejected, reject=True)
    assert "BADSIG" in error or "invalid signature" in error.lower(), error
    print("OK · o APT rejeitou o pacote alterado e os metadados adulterados", flush=True)
    return deb


def chroot_fixture(root):
    # Apenas dependências fictícias de pacote e o interpretador local para os scripts.
    # Não montar, copiar ou apontar para a configuração do host.
    for subdir in ("var/lib/dpkg/info", "var/lib/dpkg/updates", "var/lib/dpkg/triggers",
                   "var/lib/dpkg/parts", "var/log", "etc", "tmp", "dev", "usr/share/pve-manager"):
        (root / subdir).mkdir(parents=True, exist_ok=True)
    (root / "var/lib/dpkg/status").write_text(fixture_status())
    (root / "dev/null").touch()
    for name in ("/bin/sh", "/bin/true", "/usr/bin/python3"):
        libs = re.findall(r"(/\S+) \(0x", run("ldd", name))
        for source in [name, *libs]:
            dest = root / source[1:]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
    stdlib = Path(sysconfig.get_path("stdlib"))
    shutil.copytree(stdlib, root / stdlib.relative_to("/"), ignore=shutil.ignore_patterns(
        "__pycache__", "site-packages", "dist-packages", "test", "tests"))
    # Não é necessário executar um servidor PVE para testar a instalação dos arquivos.
    conf = root / "etc/vzdump.conf"
    tpl = root / "usr/share/pve-manager/index.html.tpl"
    conf.write_text("bwlimit: 123\nscript: /bin/true # previous hook\n")
    tpl.write_text('<script src="/pve2/js/pvemanagerlib.js"></script>\n<!-- adjacent integration -->\n')
    return conf, tpl


def lifecycle(lab, deb, version, previous):
    if os.getuid() != 0 or sys.executable != "/usr/bin/python3":
        raise SystemExit("Use /usr/bin/python3 como root no laboratório para o ensaio com dpkg --root")
    root = lab / "guest"
    conf, tpl = chroot_fixture(root)
    original = conf.read_bytes(), tpl.read_bytes()
    manager = "/usr/sbin/sufficit-s3-manage"
    def manage(action):
        return json.loads(run("chroot", root, manager, action))

    def dpkg(*args):
        run("dpkg", f"--root={root}", f"--log={root}/var/log/dpkg.log", *args)

    dpkg("-i", previous or deb)
    assert original == (conf.read_bytes(), tpl.read_bytes())
    if previous:
        for cmd in ("enable-hook", "enable-ui"):
            run("chroot", root, manager, cmd)
    else:
        manage("enable")
    # Os arquivos abaixo são marcadores locais, sem segredos ou dados de produção.
    keep = [root / "etc/pve/priv/sufficit-s3/lab.json", root / "var/cache/sufficit-s3/jobs/retained"]
    for marker in keep:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("retained\n")
    dpkg("-i", deb)
    status = manage("status")
    assert status["version"] == version and status["hook"] and status["ui"], status
    assert tpl.read_text().count("sufficit-s3.js") == 1
    assert original[0] != conf.read_bytes()
    assert (root / "usr/libexec/sufficit-s3").read_text().startswith("#!/usr/bin/python3 -IS\n")
    assert (root / "usr/lib/sufficit-s3/gcs_oauth.py").is_file()
    assert b"adjacent integration" in tpl.read_bytes()
    # Exercitar o gatilho registrado, incluindo o caso desativado pelo administrador.
    for enabled in (True, False):
        if not enabled:
            manage("disable")
        tpl.write_bytes(original[1])
        run("dpkg-trigger", f"--root={root}", "--by-package=pve-manager", "--no-await",
            "/usr/share/pve-manager/index.html.tpl")
        dpkg("--triggers-only", "--pending")
        assert manage("status")["ui"] == enabled
    manage("enable")
    if previous:
        dpkg("-i", previous)
        assert tpl.read_text().count("sufficit-s3.js") == 1
        assert conf.read_text().count("sufficit-s3-hook") == 1
        dpkg("-i", deb)
    dpkg("-r", PACKAGE)
    assert original == (conf.read_bytes(), tpl.read_bytes())
    assert all(p.read_text() == "retained\n" for p in keep)
    assert not (root / manager[1:]).exists()
    print("OK · dpkg isolado, instalação, atualização, gatilho, remoção e preservação dos dados"
          + (" com reversão para a versão anterior" if previous else ""), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--keep-repo", type=Path)
    parser.add_argument("--dpkg", action="store_true")
    args = parser.parse_args()
    version = run(SRC / "bin/sufficit-s3-manage", "--version").strip()
    with tempfile.TemporaryDirectory(prefix="ss3-release-") as temp:
        lab = Path(temp)
        repo = args.keep_repo.absolute() if args.keep_repo else lab / "repo"
        if repo.exists():
            parser.error("Use um novo diretório para o repositório de teste")
        sign(repo, version)
        deb = apt_test(lab, repo, version)
        if args.dpkg:
            lifecycle(lab, deb, version, args.previous)
