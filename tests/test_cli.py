import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from opencode_model_setup.cli import (
    _redact_inline_api_keys,
    _unique_model_key,
    main,
    parse_args,
    resolve_select_arg,
    slugify,
)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.models = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        self.order = [1, 0, 2]

    def test_selection_uses_display_order_and_model_ids(self):
        self.assertEqual([m["id"] for m in resolve_select_arg("1,3", self.models, self.order)], ["b", "c"])
        self.assertEqual([m["id"] for m in resolve_select_arg("a,b", self.models, self.order)], ["a", "b"])

    def test_ranges_are_validated_and_deduplicated(self):
        self.assertEqual([m["id"] for m in resolve_select_arg("1-2,2", self.models, self.order)], ["b", "a"])
        with self.assertRaises(SystemExit):
            resolve_select_arg("3-1", self.models, self.order)
        with self.assertRaises(SystemExit):
            resolve_select_arg("4", self.models, self.order)

    def test_slug_collisions_get_stable_suffixes(self):
        used = set()
        first = _unique_model_key("org/model", used)
        second = _unique_model_key("org-model", used)
        self.assertEqual(first, "org-model")
        self.assertNotEqual(first, second)
        self.assertEqual(second, _unique_model_key("org-model", {first}))
        self.assertEqual(slugify("///"), "model")

    def test_yes_mode_is_noninteractive_and_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "opencode.json"
            output = io.StringIO()
            with patch("opencode_model_setup.cli.fetch_models", return_value=[
                {"id": "org/model", "context_length": 65536}
            ]), contextlib.redirect_stdout(output):
                result = main([
                    "--config", str(config_path),
                    "--provider", "local", "--select", "all", "--yes", "--dry-run"
                ])
            self.assertEqual(result, 0)
            self.assertFalse(config_path.exists())
            rendered = output.getvalue()
            self.assertIn('"context": 65536', rendered)
            self.assertIn('"tools": false', rendered)
            self.assertIn('"modelID": "org/model"', rendered)

    def test_failed_auto_test_skips_models_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "opencode.json"
            output = io.StringIO()
            with patch("opencode_model_setup.cli.fetch_models", return_value=[{"id": "org/model"}]), \
                 patch("opencode_model_setup.cli.test_model", return_value=(False, "model unavailable")), \
                 contextlib.redirect_stdout(output):
                result = main([
                    "--url", "localhost:8000/v1", "--config", str(config_path),
                    "--select", "all", "--yes", "--test"
                ])
            self.assertEqual(result, 1)
            self.assertFalse(config_path.exists())
            self.assertIn("No verified models remain", output.getvalue())

    def test_dry_run_redacts_inline_keys_in_all_providers(self):
        config = {
            "providers": {
                "local": {"settings": {"apiKey": "local-secret"}},
                "remote": {"settings": {"apiKey": "remote-secret"}},
                "env": {"settings": {"apiKey": "{env:REMOTE_API_KEY}"}},
                "empty": {"settings": {}},
            }
        }
        rendered = _redact_inline_api_keys(config)
        self.assertEqual(rendered["providers"]["local"]["settings"]["apiKey"], "<redacted>")
        self.assertEqual(rendered["providers"]["remote"]["settings"]["apiKey"], "<redacted>")
        self.assertEqual(rendered["providers"]["env"]["settings"]["apiKey"], "{env:REMOTE_API_KEY}")
        self.assertNotIn("local-secret", json.dumps(rendered))
        self.assertNotIn("remote-secret", json.dumps(rendered))
        self.assertEqual(config["providers"]["local"]["settings"]["apiKey"], "local-secret")

    def test_yes_requires_explicit_selection_and_secret_env(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["--yes"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["--yes", "--select", "all", "--api-key", "secret"])
        args = parse_args(["--yes", "--select", "all", "--api-key-env", "LOCAL_KEY"])
        self.assertEqual(args.api_key_env, "LOCAL_KEY")


if __name__ == "__main__":
    unittest.main()
