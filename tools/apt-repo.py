#!/usr/bin/python3 -I
# SPDX-License-Identifier: MIT-0
"""Monta um instantâneo APT local. Não gera chaves e não publica na rede."""
import argparse
from email.utils import formatdate
import gzip
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

PACKAGE = "sufficit-proxmox-s3"


def run(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, check=True, timeout=90).stdout


def fingerprint(value):
    if not re.fullmatch("[0-9A-Fa-f]{40}", value):
        raise argparse.ArgumentTypeError("Informe a impressão digital completa da chave OpenPGP v4")
    return value.upper()


def prepare(root, dist, version, key):
    deb = f"{PACKAGE}_{version}_all.deb"
    source = f"{PACKAGE}_{version}.tar.gz"
    artifacts = [deb, source]
    sums = (dist / "SHA256SUMS").read_text()
    expected = ""
    for name in artifacts:
        with open_artifact(dist / name) as f:
            expected += f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {name}\n"
    if expected != sums:
        raise SystemExit("Lista de artefatos ou SHA-256 divergente")
    for field, value in [("Package", PACKAGE), ("Version", version), ("Architecture", "all")]:
        if run("dpkg-deb", "-f", dist / deb, field).decode().strip() != value:
            raise SystemExit(f"Campo Debian divergente em {field}")
    pool = root / "pool/main/s" / PACKAGE
    index = root / "dists/trixie"
    binary = index / "main/binary-amd64"
    pool.mkdir(parents=True)
    binary.mkdir(parents=True)
    shutil.copyfile(dist / deb, pool / deb)
    downloads = root / "releases" / version
    downloads.mkdir(parents=True)
    os.link(pool / deb, downloads / deb)
    shutil.copyfile(dist / source, downloads / source)
    (downloads / "SHA256SUMS").write_text(sums)
    run("sha256sum", "--check", "SHA256SUMS", cwd=downloads)
    packages = run("apt-ftparchive", "packages", "pool", cwd=root)
    if packages.count(b"Package: " + PACKAGE.encode() + b"\n") != 1:
        raise SystemExit("Índice APT não contém o pacote esperado")
    (binary / "Packages").write_bytes(packages)
    (binary / "Packages.gz").write_bytes(gzip.compress(packages, mtime=0))
    fields = dict(Origin="Sufficit", Label="S3 Compatible", Suite="trixie", Codename="trixie",
                  Architectures="amd64", Components="main")
    opts = [flag for k, v in fields.items() for flag in ("-o", f"APT::FTPArchive::Release::{k}={v}")]
    release = run("apt-ftparchive", *opts, "release", "dists/trixie", cwd=root)
    expiry = formatdate(time.time() + 14 * 86400, usegmt=True)
    (index / "Release").write_bytes(f"Valid-Until: {expiry}\n".encode() + release)

    gpg = ["gpg", "--batch", "--no-options"]
    ring = root / f"{PACKAGE}.gpg"
    public = run(*gpg, "--export-options", "export-minimal", "--export", key)
    if not public:
        raise SystemExit("Chave pública indisponível")
    ring.write_bytes(public)
    (root / "FINGERPRINT").write_text(key + "\n")
    for original, signed, opt in [
        (index / "Release", index / "InRelease", "--clearsign"),
        (index / "Release", index / "Release.gpg", "--detach-sign"),
        (downloads / "SHA256SUMS", downloads / "SHA256SUMS.asc", "--detach-sign"),
    ]:
        run(*gpg, "--local-user", key, "--armor", "--digest-algo", "SHA256",
            "--output", signed, opt, original)
        verify = ["gpgv", "--status-fd=1", "--keyring", ring, signed]
        if opt == "--detach-sign":
            verify.append(original)
        report = run(*verify).decode()
        if not any(key in line.split()[2:] for line in report.splitlines()
                   if line.startswith("[GNUPG:] VALIDSIG ")):
            raise SystemExit("Assinatura não corresponde à chave solicitada")
    for path in root.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    root.chmod(0o755)


def open_artifact(path):
    if path.is_symlink() or not path.is_file():
        raise SystemExit(f"Artefato ausente ou inválido em {path}")
    return path.open("rb")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--key", type=fingerprint, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9][0-9A-Za-z.+~\-]*", args.version):
        parser.error("Versão inválida")
    out = args.output.absolute()
    if out.exists() or out.is_symlink():
        parser.error("Escolha um diretório de saída novo")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp) / "apt"
        prepare(root, args.dist.resolve(), args.version, args.key)
        root.rename(out)
    print(f"Repositório local verificado em {out}")


if __name__ == "__main__":
    main()
