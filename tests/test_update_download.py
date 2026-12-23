import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app


class FakeResponse:
    def __init__(self, chunks, error=None):
        self.chunks = chunks
        self.error = error
        self.headers = {"content-length": str(sum(len(chunk) for chunk in chunks))}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    def raise_for_status(self):
        return None

    async def aiter_bytes(self, chunk_size):
        for chunk in self.chunks:
            yield chunk
        if self.error:
            raise self.error


class FakeClient:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    def stream(self, method, url):
        return self.response


class UpdateDownloadTests(unittest.TestCase):
    def test_download_reports_progress_and_returns_verified_file(self):
        payload = b"small installer fixture"
        digest = hashlib.sha256(payload).hexdigest()
        client = TestClient(app.app, raise_server_exceptions=False)
        fake_client = FakeClient(FakeResponse([payload[:8], payload[8:]]))

        with patch.object(app.httpx, "AsyncClient", return_value=fake_client):
            response = client.post(
                "/api/update/download",
                json={"url": "https://updates.example/setup.exe", "sha256": digest},
            )

        self.assertEqual(response.status_code, 200, response.text)
        downloaded = Path(response.json()["path"])
        try:
            self.assertEqual(downloaded.read_bytes(), payload)
            self.assertEqual(response.json()["size_bytes"], len(payload))
            progress = client.get("/api/update/progress").json()
            self.assertEqual(progress["status"], "complete")
            self.assertEqual(progress["downloaded_bytes"], len(payload))
            self.assertEqual(progress["total_bytes"], len(payload))
        finally:
            downloaded.unlink(missing_ok=True)

    def test_timeout_removes_partial_file_and_reports_error(self):
        created_files = []
        real_mkstemp = tempfile.mkstemp

        def track_temp_file(*args, **kwargs):
            descriptor, path = real_mkstemp(*args, **kwargs)
            created_files.append(Path(path))
            return descriptor, path

        fake_response = FakeResponse([b"partial"], error=httpx.ReadTimeout("stalled"))
        client = TestClient(app.app, raise_server_exceptions=False)

        with (
            patch.object(app.tempfile, "mkstemp", side_effect=track_temp_file),
            patch.object(app.httpx, "AsyncClient", return_value=FakeClient(fake_response)),
        ):
            response = client.post(
                "/api/update/download",
                json={"url": "https://updates.example/setup.exe"},
            )

        self.assertEqual(response.status_code, 504, response.text)
        self.assertEqual(len(created_files), 1)
        self.assertFalse(created_files[0].exists())
        progress = client.get("/api/update/progress").json()
        self.assertEqual(progress["status"], "error")
        self.assertIn("javob bermayapti", progress["error"])


if __name__ == "__main__":
    unittest.main()
