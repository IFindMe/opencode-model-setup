import tempfile
import unittest
from unittest.mock import patch

from opencode_model_setup.cli import _read_api_key, parse_args
from opencode_model_setup.config import save_config
from opencode_model_setup.manager import ProviderModelManager, edit_model, set_default
from opencode_model_setup.server import ServerError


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
            ServerError, "GPU_KEY"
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


class CatalogManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_pending_catalog_model_can_be_installed(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            save_config(config_path, {
                "providers": {
                    "gpu": {
                        "name": "GPU",
                        "settings": {"baseURL": "http://localhost:8000/v1"},
                        "models": {},
                    }
                }
            }, backup=False)
            app = ProviderModelManager(config_path)
            async with app.run_test():
                app.catalog_models = [{
                    "id": "org/qwen-model",
                    "name": "Qwen Model",
                    "context_length": 65536,
                }]
                app.populate_models()
                self.assertIsNone(app.model_key)
                self.assertEqual(app.catalog_model_id, "org/qwen-model")
                app.action_install_catalog_model()
                installed = app.config["providers"]["gpu"]["models"]["org-qwen-model"]
                self.assertEqual(installed["modelID"], "org/qwen-model")
                self.assertEqual(installed["limit"]["context"], 65536)
                self.assertFalse(installed["capabilities"]["tools"])


class TuiWorkflowRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_edit_rejects_output_above_context_without_mutating(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            original = {
                "providers": {"gpu": {"models": {"qwen": {
                    "modelID": "qwen", "name": "Qwen",
                    "limit": {"context": 8192, "output": 4096},
                    "capabilities": {"tools": False},
                }}}}
            }
            save_config(config_path, original, backup=False)
            app = ProviderModelManager(config_path)
            async with app.run_test() as pilot:
                await pilot.pause()
                app.finish_model_edit({
                    "key": "qwen", "name": "Qwen", "model_id": "qwen",
                    "context": "4096", "output": "8192", "tools": "false",
                })
                self.assertEqual(
                    app.config["providers"]["gpu"]["models"]["qwen"]["limit"],
                    {"context": 8192, "output": 4096},
                )

    async def test_invalid_models_field_is_rendered_without_crashing(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            save_config(config_path, {"providers": {"broken": {"models": []}}}, backup=False)
            app = ProviderModelManager(config_path)
            async with app.run_test() as pilot:
                await pilot.pause()
                models = app.query_one("#models")
                self.assertEqual(models.row_count, 1)
                self.assertIn("not an object", str(app.query_one("#details").render()))
                self.assertFalse(app.query_one("#edit-model").display)

    async def test_failed_reload_keeps_last_valid_configuration_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            save_config(config_path, {"providers": {"gpu": {"models": {}}}}, backup=False)
            app = ProviderModelManager(config_path)
            async with app.run_test() as pilot:
                await pilot.pause()
                previous_config = app.config
                save_config(config_path, {"providers": []}, backup=False)
                app.reload_config()
                self.assertEqual(app.config, previous_config)
                self.assertEqual(app.query_one("#providers").row_count, 1)
                self.assertIn("keeping the last successfully loaded", str(
                    app.query_one("#status").render()
                ))

    async def test_catalog_refresh_runs_in_worker_and_updates_ui(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            save_config(config_path, {
                "providers": {"gpu": {
                    "settings": {"baseURL": "http://localhost:8000/v1"},
                    "models": {},
                }}
            }, backup=False)
            app = ProviderModelManager(config_path)
            with patch("opencode_model_setup.manager.fetch_models", return_value=[
                {"id": "org/model", "context_length": 32768}
            ]):
                async with app.run_test() as pilot:
                    app.action_refresh_catalog()
                    self.assertTrue(app._catalog_refreshing)
                    await pilot.pause(0.2)
                    self.assertFalse(app._catalog_refreshing)
                    self.assertEqual(len(app.catalog_models), 1)
                    self.assertEqual(app.catalog_model_id, "org/model")

    async def test_invalid_provider_entry_renders_without_crashing(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            save_config(config_path, {"providers": {"broken": "not-an-object"}}, backup=False)
            app = ProviderModelManager(config_path)
            async with app.run_test() as pilot:
                await pilot.pause()
                providers = app.query_one("#providers")
                self.assertEqual(providers.row_count, 1)
                self.assertEqual(app.provider_id, "broken")

    def test_documented_keyboard_actions_are_bound(self):
        bindings = {binding[0] for binding in ProviderModelManager.BINDINGS}
        self.assertIn("ctrl+d", bindings)
        self.assertIn("shift+x", bindings)
        self.assertIn("a", bindings)


class TuiSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def test_tui_mounts_and_loads_provider_model_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = f"{directory}/opencode.json"
            save_config(config_path, {
                "model": "gpu/qwen",
                "providers": {
                    "gpu": {
                        "name": "GPU server",
                        "settings": {"baseURL": "http://localhost:8000/v1"},
                        "models": {
                            "qwen": {
                                "name": "Qwen",
                                "modelID": "qwen-model",
                                "limit": {"context": 32768},
                            }
                        },
                    }
                },
            }, backup=False)
            app = ProviderModelManager(config_path)
            async with app.run_test() as pilot:
                await pilot.pause()
                providers = app.query_one("#providers")
                models = app.query_one("#models")
                self.assertEqual(providers.row_count, 1)
                self.assertEqual(models.row_count, 1)
                self.assertEqual(app.provider_id, "gpu")
                self.assertEqual(app.model_key, "qwen")
                clear_default = app.query_one("#clear-default")
                self.assertTrue(clear_default.display)


if __name__ == "__main__":
    unittest.main()
