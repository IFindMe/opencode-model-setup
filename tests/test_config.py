import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from opencode_model_setup.config import (
    ConfigError,
    load_config,
    save_config,
    strip_jsonc,
    upsert_model,
    upsert_provider,
)


class JsoncTests(unittest.TestCase):
    def test_strips_comments_and_trailing_commas_without_touching_strings(self):
        source = r'''{
          // line comment
          "url": "https://example.test/a//b",
          "message": "text // inside string",
          "items": [1, 2,], /* block comment */
        }'''
        self.assertEqual(json.loads(strip_jsonc(source)), {
            "url": "https://example.test/a//b",
            "message": "text // inside string",
            "items": [1, 2],
        })

    def test_unterminated_block_comment_is_clear_error(self):
        with self.assertRaisesRegex(ConfigError, "Unterminated block comment"):
            strip_jsonc('{"key": 1 /* never closed')

    def test_loads_object_and_rejects_non_object_root(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.jsonc"
            path.write_text('{"a": 1,}', encoding="utf-8")
            self.assertEqual(load_config(str(path)), {"a": 1})
            path.write_text('[1, 2]', encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "top level"):
                load_config(str(path))

    def test_missing_file_returns_skeleton(self):
        with tempfile.TemporaryDirectory() as directory:
            result = load_config(str(Path(directory) / "missing.json"))
            self.assertIn("$schema", result)
            self.assertEqual(result["providers"] if "providers" in result else {}, {})


class ConfigMutationTests(unittest.TestCase):
    def test_provider_update_preserves_existing_custom_settings(self):
        config = {"providers": {"local": {
            "name": "Existing name", "settings": {"apiKey": "{env:KEY}", "custom": True},
            "models": {"old": {"modelID": "old"}},
        }}}
        provider = upsert_provider(config, "local", name="New name", base_url="http://localhost/v1")
        self.assertEqual(provider["name"], "Existing name")
        self.assertEqual(provider["settings"], {
            "apiKey": "{env:KEY}", "custom": True, "baseURL": "http://localhost/v1"
        })
        self.assertIn("old", provider["models"])

    def test_invalid_provider_shapes_fail_instead_of_overwriting(self):
        with self.assertRaisesRegex(ConfigError, "providers"):
            upsert_provider({"providers": []}, "local", name="Local", base_url="http://localhost/v1")
        with self.assertRaisesRegex(ConfigError, "settings"):
            upsert_provider({"providers": {"local": {"settings": []}}},
                            "local", name="Local", base_url="http://localhost/v1")

    def test_upsert_model_reports_replacement(self):
        provider = {"models": {"a": {
            "modelID": "old", "temperature": 0.2,
            "capabilities": {"legacyFeature": True, "tools": True},
            "limit": {"customLimit": 12, "context": 4096},
        }}}
        self.assertTrue(upsert_model(provider, "a", {
            "modelID": "new", "capabilities": {"tools": False},
            "limit": {"context": 8192},
        }))
        self.assertFalse(upsert_model(provider, "b", {"modelID": "b"}))
        self.assertEqual(provider["models"]["a"]["modelID"], "new")
        self.assertEqual(provider["models"]["a"]["temperature"], 0.2)
        self.assertEqual(provider["models"]["a"]["capabilities"], {
            "legacyFeature": True, "tools": False
        })
        self.assertEqual(provider["models"]["a"]["limit"], {
            "customLimit": 12, "context": 8192
        })

    def test_atomic_save_creates_unique_backup_and_preserves_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "opencode.jsonc"
            path.write_text('{"before": true}\n', encoding="utf-8")
            path.chmod(0o640)
            backup = save_config(str(path), {"after": True})
            self.assertIsNotNone(backup)
            self.assertTrue(Path(backup).exists())
            self.assertEqual(Path(backup).read_text(encoding="utf-8"), '{"before": true}\n')
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"after": True})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            backup2 = save_config(str(path), {"after": 2})
            self.assertNotEqual(backup, backup2)

    def test_failed_atomic_replace_keeps_original_file_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "opencode.json"
            original = '{"original": true}\n'
            path.write_text(original, encoding="utf-8")
            with patch("opencode_model_setup.config.os.replace", side_effect=OSError("simulated failure")):
                with self.assertRaisesRegex(ConfigError, "simulated failure"):
                    save_config(str(path), {"replacement": True})
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_utf8_bom_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "opencode.json"
            path.write_text('\ufeff{"bom": true}', encoding="utf-8")
            self.assertEqual(load_config(str(path)), {"bom": True})

    def test_new_config_is_private_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "opencode.json"
            save_config(str(path), {"safe": True}, backup=False)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
