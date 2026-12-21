import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from opencode_model_setup.cli import _read_api_key, parse_args
from opencode_model_setup.config import load_config
from opencode_model_setup.manager import edit_model, set_default


class CredentialReuseTests(unittest.TestCase):
    def test_reuses_inline_key_without_prompting(self):
        args = parse_args(["--provider", "gpu", "--url", "http://localhost:8000/v1"])
        with patch("opencode_model_setup.cli.getpass.getpass") as prompt:
            self.assertEqual(
                _read_api_key(args, {"settings": {"apiKey": "stored-secret"}}),
                ("stored-secret", None, True),
            )
            prompt.assert_not_called()

    def test_reuses_environment_reference_without_prompting(self):
        args = parse_args(["--provider", "gpu", "--url", "http://localhost:8000/v1"])
        with patch.dict("os.environ", {"GPU_KEY": "secret"}), \
             patch("opencode_model_setup.cli.getpass.getpass") as prompt:
            self.assertEqual(
                _read_api_key(args, {"settings": {"apiKey": "{env:GPU_KEY}"}}),
                ("secret", "GPU_KEY", True),
            )
            prompt.assert_not_called()

    def test_missing_referenced_environment_variable_is_actionable(self):
        args = parse_args(["--provider", "gpu", "--url", "http://localhost:8000/v1"])
        with patch.dict("os.environ", {}, clear=True), self.assertRaisesRegex(
            Exception, "GPU_KEY"
        ):
            _read_api_key(args, {"settings": {"apiKey": "{env:GPU_KEY}"}})


class ManagerTests(unittest.TestCase):
    def test_edit_model_renames_default_reference_and_preserves_fields(self):
        config = {
            "model": "gpu/old",
            "providers": {"gpu": {"models": {"old": {
                "modelID": "org/model", "name": "Model", "custom": {"keep": True}
            }}}},
        }
        answers = iter(["1", "1", "", "", "n", "y", "new-key"])
        with patch("builtins.input", side_effect=lambda _: next(answers)):
            self.assertTrue(edit_model(config))
        models = config["providers"]["gpu"]["models"]
        self.assertNotIn("old", models)
        self.assertEqual(models["new-key"]["custom"], {"keep": True})
        self.assertEqual(config["model"], "gpu/new-key")

    def test_set_default_model_uses_provider_and_model_key(self):
        config = {"providers": {"gpu": {"models": {"qwen": {}}}}}
        with patch("builtins.input", return_value="1"):
            self.assertTrue(set_default(config))
        self.assertEqual(config["model"], "gpu/qwen")


if __name__ == "__main__":
    unittest.main()
