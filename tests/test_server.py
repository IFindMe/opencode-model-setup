import io
import json
import unittest
from unittest.mock import patch

from opencode_model_setup.server import (
    ServerError,
    _NoRedirectHandler,
    detect_context,
    extra_bits,
    fetch_models,
    model_status,
    normalize_url,
)
from opencode_model_setup.server import test_model as probe_model


class FakeResponse:
    def __init__(self, value):
        self.payload = value if isinstance(value, bytes) else json.dumps(value).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        return self.payload if size < 0 else self.payload[:size]


class UrlTests(unittest.TestCase):
    def test_redirects_are_not_followed(self):
        handler = _NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://elsewhere.test/"))

    def test_normalizes_hostname_and_keeps_reverse_proxy_prefix(self):
        self.assertEqual(normalize_url("gpu-box:8000"), "http://gpu-box:8000/v1")
        self.assertEqual(normalize_url("https://example.test/openai/v1/"),
                         "https://example.test/openai/v1")
        self.assertEqual(normalize_url("http://example.test/proxy"),
                         "http://example.test/proxy/v1")

    def test_rejects_unsafe_or_ambiguous_urls(self):
        for value in ("", "ftp://example.test", "http://user:pass@example.test",
                      "http://example.test/v1?token=secret", "http://example.test/#fragment"):
            with self.subTest(value=value):
                with self.assertRaises(ServerError):
                    normalize_url(value)


class DiscoveryTests(unittest.TestCase):
    def test_accepts_standard_object_response(self):
        with patch("opencode_model_setup.server._open_url", return_value=FakeResponse({"data": [{"id": "model-a"}]})):
            self.assertEqual(fetch_models("http://localhost/v1"), [{"id": "model-a"}])

    def test_accepts_top_level_array_and_deduplicates_ids(self):
        value = [{"id": "a"}, {"id": "a"}, {"id": "b"}]
        with patch("opencode_model_setup.server._open_url", return_value=FakeResponse(value)):
            self.assertEqual(fetch_models("http://localhost/v1"), [{"id": "a"}, {"id": "b"}])

    def test_response_size_is_bounded(self):
        response = FakeResponse(b" " * (5 * 1024 * 1024 + 1))
        with patch("opencode_model_setup.server._open_url", return_value=response):
            with self.assertRaisesRegex(ServerError, "exceeds"):
                fetch_models("http://localhost/v1")

    def test_empty_list_is_valid_and_invalid_shapes_are_rejected(self):
        with patch("opencode_model_setup.server._open_url", return_value=FakeResponse({"data": []})):
            self.assertEqual(fetch_models("http://localhost/v1"), [])
        with patch("opencode_model_setup.server._open_url", return_value=FakeResponse({"models": "wrong"})):
            with self.assertRaisesRegex(ServerError, "model array"):
                fetch_models("http://localhost/v1")
        with patch("opencode_model_setup.server._open_url", return_value=FakeResponse({"data": [{}]})):
            with self.assertRaisesRegex(ServerError, "missing.*id"):
                fetch_models("http://localhost/v1")

    def test_context_metadata_and_status_are_best_effort(self):
        self.assertEqual(detect_context({"n_ctx": "8192"}), 8192)
        self.assertIsNone(detect_context({"context_length": True}))
        self.assertEqual(model_status({"status": {"value": "ready"}}), "loaded")
        self.assertEqual(model_status({"loaded": False}), "unloaded")
        self.assertEqual(model_status({}), "unknown")
        self.assertIn("context=8192", extra_bits({"n_ctx": 8192}))

    def test_completion_probe_uses_token_field_accepted_by_server(self):
        error = __import__("urllib.error", fromlist=["HTTPError"]).HTTPError(
            "http://localhost/v1/chat/completions", 400, "Bad Request", {},
            io.BytesIO(b"max_tokens is not supported")
        )
        with patch("opencode_model_setup.server._open_url", side_effect=[error, FakeResponse({"choices": []})]):
            self.assertEqual(probe_model("http://localhost/v1", "", "model"), (True, "responded OK"))


if __name__ == "__main__":
    unittest.main()
