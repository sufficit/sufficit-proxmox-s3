# SPDX-License-Identifier: MIT-0
"""Inspeciona o pedido assinado do SDK sem abrir conexões com os provedores."""
from io import BytesIO
from unittest.mock import patch
from urllib.parse import urlsplit
import unittest

from botocore.awsrequest import AWSResponse
from botocore.exceptions import ClientError
from run import module

PROVIDERS = {
    "MEGA S4": ("s3.g.megas4.com", "us-east-1"),
    "Google Cloud Storage": ("storage.googleapis.com", "southamerica-east1"),
    "Amazon S3": ("s3.us-east-1.amazonaws.com", "us-east-1"),
    "Wasabi": ("s3.us-east-1.wasabisys.com", "us-east-1"),
    "MinIO": ("minio.example.org:9000", "us-east-1"),
    "Cloudflare R2": ("example.r2.cloudflarestorage.com", "auto"),
}


class Body(BytesIO):
    def stream(self, *args, **opts):
        yield self.read()


class Providers(unittest.TestCase):
    def inspect(self, host, region):
        c = module("sufficit-s3")
        cfg = dict(action="commit", id="test", endpoint="https://" + host, region=region,
                   bucket="example-backups", prefix="lab", style="path")
        meta = dict(name="vzdump-lxc-101-2026_01_01-01_00_00.tar.zst", size=1234,
                    protected=True, upload="1"*32, sha256="a"*64, notes="")
        requests = []

        def response(request, **kwargs):
            requests.append(request)
            status = 412 if len(requests) == 1 else 200
            return AWSResponse(request.url, status, {}, Body(b""))

        with patch("socket.socket.connect", side_effect=AssertionError("rede proibida")), \
                patch("socket.getaddrinfo", side_effect=AssertionError("DNS proibido")):
            store = c.Store(cfg, dict(access="local", secret="disposable"))
            store.s3.meta.events.register("before-send.s3", response)
            with self.assertRaises(ClientError) as ex:
                store.write(meta, create=True)
            self.assertEqual(ex.exception.response["ResponseMetadata"]["HTTPStatusCode"], 412)
            self.assertEqual(len(requests), 1, "não repetir a criação sem proteção")
            store.write(meta, create=False)
        self.assertEqual(len(requests), 2)
        create, edit = requests
        self.assertEqual(urlsplit(create.url).netloc, host)
        self.assertEqual(urlsplit(create.url).path, "/example-backups/lab/index/" + meta["name"] + ".json")
        google = host == "storage.googleapis.com"
        header = "x-goog-if-generation-match" if google else "if-none-match"
        self.assertEqual(create.headers.get(header), b"0" if google else b"*")
        self.assertIn(header.encode(), create.headers["Authorization"])
        self.assertIn(("/" + region + "/s3/aws4_request").encode(), create.headers["Authorization"])
        self.assertNotIn("if-none-match" if google else "x-goog-if-generation-match", create.headers)
        self.assertNotIn("x-goog-if-generation-match", edit.headers)
        self.assertNotIn("if-none-match", edit.headers)

    def test_providers(self):
        for label, params in PROVIDERS.items():
            with self.subTest(provider=label):
                self.inspect(*params)

    def test_custom(self):
        self.inspect("storage.googleapis.com.example.org", "auto")


if __name__ == "__main__":
    unittest.main(verbosity=2)
