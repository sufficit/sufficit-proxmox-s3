# SPDX-License-Identifier: MIT-0
"""OAuth 2.0 para a API XML do Google Cloud Storage."""
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import sys
from threading import Lock
import time
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

HOST = "storage.googleapis.com"
TOKEN_HOST = "oauth2.googleapis.com"
TOKEN_URL = "https://" + TOKEN_HOST + "/token"
BINDINGS = Path("/etc/sufficit-s3/google")


def issue_token(key):
    # O binário do pacote usa -IS. Carregar apenas a distribuição Debian do PyJWT.
    if sys.flags.no_site and "/usr/lib/python3/dist-packages" not in sys.path:
        sys.path.append("/usr/lib/python3/dist-packages")
    import jwt
    now = int(time.time())
    grant = jwt.encode({
        "iss": key["client_email"], "aud": TOKEN_URL, "iat": now, "exp": now + 900,
        "scope": "https://www.googleapis.com/auth/devstorage.read_write",
    }, key["private_key"], algorithm="RS256", headers={"kid": key["private_key_id"]})
    body = urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": grant})
    conn = HTTPSConnection(TOKEN_HOST, timeout=6)
    try:
        conn.request("POST", "/token", body, {"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Autorização recusada pelo Google")
        result = json.loads(response.read(16384))
        token = result["access_token"]
        if not isinstance(token, str) or not token or result["token_type"].lower() != "bearer":
            raise ValueError("Resposta de autenticação inválida")
        return token, time.monotonic() + int(result["expires_in"]) - 120
    finally:
        conn.close()


def load_key(storage_id, private_json, cache):
    # Apenas o administrador local define o caminho. Nenhum RPC recebe a chave.
    binding = private_json(BINDINGS / (storage_id + ".json"))
    if not isinstance(binding, dict) or not isinstance(binding.get("key_file"), str):
        raise ValueError("Vínculo local da conta Google inválido")
    path = Path(binding["key_file"])
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Use o caminho absoluto da chave Google neste nó")
    mount = binding.get("require_cache_mount", True)
    if not isinstance(mount, bool) or (mount and (not os.path.ismount(cache) or cache.is_symlink())):
        raise ValueError("Cache dedicado não montado")
    key = private_json(path)
    if (not isinstance(key, dict) or key.get("type") != "service_account"
            or key.get("token_uri") != TOKEN_URL or not key.get("project_id")
            or key["project_id"] != binding.get("project_id")
            or not all(isinstance(key.get(k), str) and key[k] for k in
                       ("client_email", "private_key", "private_key_id"))):
        raise ValueError("Conta de serviço Google inválida")
    return key


def validate_target(req):
    if req["endpoint"] != "https://" + HOST or req["style"] != "path":
        raise ValueError("OAuth exige https://storage.googleapis.com com estilo path")


def configure(s3, req, profile, private_json, cache):
    validate_target(req)
    if (req["id"] != profile["id"] or not all(req[k] == profile["scope"][k] for k in
            ("endpoint", "style", "bucket", "region", "prefix"))):
        raise ValueError("Destino Google não autorizado")
    key = load_key(req["id"], private_json, cache)
    if key["client_email"] != profile["service_account"]:
        raise ValueError("Conta de serviço divergente")
    lock = Lock()
    token, expiry = None, 0
    directory = "/" + req["bucket"]
    prefixes = tuple(req["prefix"] + "/" + name + "/" for name in ("index", "dump"))

    def authorize(request, **kwargs):
        nonlocal token, expiry
        url = urlsplit(request.url)
        path = unquote(url.path)
        listing = path.rstrip("/") == directory and request.method == "GET"
        if listing:
            values = parse_qs(url.query, keep_blank_values=True).get("prefix", [])
            valid = len(values) == 1 and values[0] in prefixes
        else:
            valid = any(path.startswith(directory + "/" + p) for p in prefixes)
        if (url.scheme != "https" or url.netloc != HOST or not valid
                or request.headers.get("Host", HOST) not in (HOST, HOST.encode())
                or ".." in path.split("/") or url.fragment):
            raise ValueError("Requisição fora do destino autorizado")
        with lock:
            if not token or time.monotonic() >= expiry:
                token, expiry = issue_token(key)
        headers = request.headers
        if headers.get("If-None-Match") in (b"*", "*"):
            del headers["If-None-Match"]
            headers["x-goog-if-generation-match"] = b"0"
        for name in list(headers):
            if name.lower().startswith("x-amz-meta-"):
                headers["x-goog-meta-" + name[len("x-amz-meta-"):]] = headers.pop(name)
        headers["Authorization"] = ("Bearer " + token).encode("ascii")

    def metadata(http_response, parsed, **kwargs):
        if http_response.status_code == 200:
            for name, value in http_response.headers.items():
                if name.lower().startswith("x-goog-meta-"):
                    parsed.setdefault("Metadata", {})[name[len("x-goog-meta-"):].lower()] = value

    s3.meta.events.register_first("before-send.s3", authorize)
    s3.meta.events.register("after-call.s3.HeadObject", metadata)
    return s3
