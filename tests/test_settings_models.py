import json
import tempfile
import unittest
from pathlib import Path

from config import DEFAULT_MODELS, FALLBACK_MODELS
from core.settings import SettingsStore, clean_model


class GeminiModelSettingsTests(unittest.TestCase):
    def test_gemini_38_is_the_default_and_is_accepted(self):
        self.assertEqual(DEFAULT_MODELS["gemini"], "gemini-3.8-flash")
        self.assertEqual(clean_model("gemini", ""), "gemini-3.8-flash")
        self.assertEqual(clean_model("gemini", "gemini-3.8-flash"), "gemini-3.8-flash")
        self.assertEqual(FALLBACK_MODELS["gemini"][0], "gemini-3.8-flash")

    def test_new_gemini_keys_use_38_by_default(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SettingsStore(Path(folder) / "settings.json")
            item = store.add_key("gemini", "AIza" + "A" * 32)

        self.assertEqual(item["model"], "gemini-3.8-flash")

    def test_previous_default_is_migrated_without_changing_custom_models(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({
                "keys": [
                    {
                        "id": "default",
                        "provider": "gemini",
                        "key": "AIza" + "A" * 32,
                        "label": "default",
                        "model": "gemini-2.5-flash",
                    },
                    {
                        "id": "custom",
                        "provider": "gemini",
                        "key": "AIza" + "B" * 32,
                        "label": "custom",
                        "model": "gemini-2.5-pro",
                    },
                ],
            }), encoding="utf-8")

            store = SettingsStore(path)
            models = {item["id"]: item["model"] for item in store.get_keys()}

        self.assertEqual(models["default"], "gemini-3.8-flash")
        self.assertEqual(models["custom"], "gemini-2.5-pro")


if __name__ == "__main__":
    unittest.main()
