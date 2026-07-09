from __future__ import annotations

import base64
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace


PLUGIN_PATH = Path(__file__).resolve().parents[2] / "plugins" / "image_gen" / "openai-compatible" / "__init__.py"


def _load_plugin_module():
    spec = importlib.util.spec_from_file_location("test_openai_compatible_image_plugin", PLUGIN_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Response:
    status_code = 200
    text = "ok"

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None


class TestOpenAICompatibleImageProvider:
    def test_registers_configured_alias_provider(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        (tmp_path / "config.yaml").write_text(
            "image_gen:\n"
            "  openai_compatible:\n"
            "    providers:\n"
            "      local-krea2:\n"
            "        display_name: Local Krea2\n"
            "        base_url: http://example.test\n"
            "        api_key: test-key\n"
            "        model: krea/Krea-2-Turbo\n"
        )
        module = _load_plugin_module()
        registered = []
        ctx = SimpleNamespace(register_image_gen_provider=registered.append)

        module.register(ctx)

        assert [p.name for p in registered] == ["local-krea2"]
        assert registered[0].display_name == "Local Krea2"
        assert registered[0].default_model() == "krea/Krea-2-Turbo"

    def test_generate_posts_openai_images_payload_and_saves_b64(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        module = _load_plugin_module()
        seen = {}
        b64 = base64.b64encode(b"fake-image-bytes").decode("ascii")

        def fake_post(url, headers=None, json=None, timeout=None):
            seen.update({"url": url, "headers": headers, "json": json, "timeout": timeout})
            return _Response({"data": [{"b64_json": b64}]})

        monkeypatch.setattr(module.requests, "post", fake_post)
        provider = module.OpenAICompatibleImageProvider(
            "local-krea2",
            {
                "base_url": "http://local.test:30122",
                "api_key": "test-key",
                "model": "krea/Krea-2-Turbo",
                "size_by_aspect": {"square": "512x512"},
                "params": {"num_inference_steps": 8, "guidance_scale": 1.0},
                "timeout": 600,
            },
        )

        result = provider.generate("blue hologram", "square")

        assert result["success"] is True
        assert result["provider"] == "local-krea2"
        assert result["model"] == "krea/Krea-2-Turbo"
        assert Path(result["image"]).read_bytes() == b"fake-image-bytes"
        assert seen["url"] == "http://local.test:30122/v1/images/generations"
        assert seen["headers"]["Authorization"] == "Bearer test-key"
        assert seen["timeout"] == 600
        assert seen["json"] == {
            "model": "krea/Krea-2-Turbo",
            "prompt": "blue hologram",
            "size": "512x512",
            "n": 1,
            "response_format": "b64_json",
            "num_inference_steps": 8,
            "guidance_scale": 1.0,
        }

    def test_dispatch_can_route_to_configured_alias(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        module = _load_plugin_module()
        b64 = base64.b64encode(b"dispatch-image").decode("ascii")
        monkeypatch.setattr(module.requests, "post", lambda *a, **kw: _Response({"data": [{"b64_json": b64}]}))

        from agent import image_gen_registry
        from hermes_cli import plugins as plugins_module
        from tools import image_generation_tool

        image_gen_registry._reset_for_tests()
        provider = module.OpenAICompatibleImageProvider(
            "local-krea2",
            {
                "base_url": "http://local.test:30122",
                "api_key": "test-key",
                "model": "krea/Krea-2-Turbo",
                "size_by_aspect": {"square": "512x512"},
            },
        )
        image_gen_registry.register_provider(provider)
        monkeypatch.setattr(plugins_module, "_ensure_plugins_discovered", lambda force=False: None)

        raw = image_generation_tool._dispatch_to_plugin_provider(
            "draw local cat",
            "square",
            provider_override="local-krea2",
        )
        assert raw is not None
        payload = json.loads(raw)

        assert payload["success"] is True
        assert payload["provider"] == "local-krea2"
        assert payload["model"] == "krea/Krea-2-Turbo"
        image_gen_registry._reset_for_tests()

    def test_missing_token_is_auth_required(self):
        module = _load_plugin_module()
        provider = module.OpenAICompatibleImageProvider(
            "local-krea2",
            {"base_url": "http://local.test:30122", "model": "krea/Krea-2-Turbo"},
        )

        result = provider.generate("blue hologram", "square")

        assert result["success"] is False
        assert result["error_type"] == "auth_required"
        assert "api_key_env" in result["error"]
