import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
from core.keys import KeyManager


class KeyTestEndpointTests(unittest.TestCase):
    def test_gemini_key_test_uses_compatible_manager_call_signature(self):
        key = {
            "id": "test-key",
            "key": "not-a-real-api-key",
            "provider": "gemini",
            "label": "test",
            "model": "gemini-3.8-flash",
        }
        public_key = {"id": "test-key", "provider": "gemini", "label": "test"}

        class FakeRateLimiter:
            def __init__(self):
                self.calls = []

            def acquire(self, *args):
                self.calls.append(args)

        limiter = FakeRateLimiter()
        with (
            patch.object(app.store, "get_keys", return_value=[key]),
            patch.object(app.store, "public_keys", return_value=[public_key]),
            patch.object(app.studio, "_shared_rate_limiter", return_value=limiter),
            patch.object(KeyManager, "_call", return_value='{"ok": true}'),
        ):
            response = TestClient(app.app, raise_server_exceptions=False).post(
                "/api/keys/test-key/test"
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["keys"], [public_key])
        self.assertEqual(len(limiter.calls), 1)


if __name__ == "__main__":
    unittest.main()
