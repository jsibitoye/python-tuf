# Copyright 2026, Joshua Seyi Ibitoye
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Exercise response cleanup against a loopback HTTP/1.1 server."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import urllib3

from tuf.api import exceptions
from tuf.ngclient import Urllib3Fetcher


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, _request: object, _client_address: object) -> None:
        # Closing an unread response can reset its server-side connection.
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        body = b"a" * 65536 if self.path == "/large" else b"complete body"
        status = 404 if self.path.startswith("/missing") else 200
        if self.path == "/missing-empty":
            body = b""
        self.send_response(status)
        if self.path == "/bad-gzip":
            self.send_header("Content-Encoding", "gzip")
        length = len(body) + 20 if self.path == "/truncated" else len(body)
        self.send_header("Content-Length", str(length))
        if self.path == "/truncated":
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def log_message(self, _format: str, *_args: object) -> None:
        pass


class TestPoolLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

        # A one-slot pool makes a missing release observable without a hang.
        self.manager = urllib3.PoolManager(maxsize=1, block=True, retries=False)
        self.addCleanup(self.manager.clear)
        self.fetcher = Urllib3Fetcher(socket_timeout=1, chunk_size=8)
        request = patch.object(
            self.fetcher._proxy_env,
            "request",
            side_effect=lambda *args, **kwargs: self.manager.request(
                *args, pool_timeout=0.2, **kwargs
            ),
        )
        request.start()
        self.addCleanup(request.stop)

    def assert_next_download_succeeds(self) -> None:
        self.assertEqual(
            self.fetcher.download_bytes(f"{self.url}/ok", 100),
            b"complete body",
        )

    def test_complete_read(self) -> None:
        self.assert_next_download_succeeds()
        self.assert_next_download_succeeds()

    def test_close_before_first_read(self) -> None:
        stream = self.fetcher.fetch(f"{self.url}/large")
        stream.close()
        self.assert_next_download_succeeds()

    def test_close_after_partial_read(self) -> None:
        stream = self.fetcher.fetch(f"{self.url}/large")
        self.assertEqual(next(stream), b"a" * 8)
        stream.close()
        self.assert_next_download_succeeds()

    def test_length_limit(self) -> None:
        with self.assertRaises(exceptions.DownloadLengthMismatchError):
            self.fetcher.download_bytes(f"{self.url}/large", 5)
        self.assert_next_download_succeeds()

    def test_decode_error(self) -> None:
        with self.assertRaises(exceptions.DownloadError) as raised:
            self.fetcher.download_bytes(f"{self.url}/bad-gzip", 100)
        self.assertIsInstance(
            raised.exception.__cause__, urllib3.exceptions.DecodeError
        )
        self.assert_next_download_succeeds()

    def test_truncated_body(self) -> None:
        with self.assertRaises(exceptions.DownloadError) as raised:
            self.fetcher.download_bytes(f"{self.url}/truncated", 100)
        self.assertIsInstance(
            raised.exception.__cause__, urllib3.exceptions.ProtocolError
        )
        self.assert_next_download_succeeds()

    def test_http_error_with_body(self) -> None:
        with self.assertRaises(exceptions.DownloadHTTPError) as raised:
            self.fetcher.fetch(f"{self.url}/missing")
        self.assertEqual(raised.exception.status_code, 404)
        self.assert_next_download_succeeds()

    def test_http_error_without_body(self) -> None:
        with self.assertRaises(exceptions.DownloadHTTPError) as raised:
            self.fetcher.fetch(f"{self.url}/missing-empty")
        self.assertEqual(raised.exception.status_code, 404)
        self.assert_next_download_succeeds()


if __name__ == "__main__":
    unittest.main()
