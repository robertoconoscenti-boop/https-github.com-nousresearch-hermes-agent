from __future__ import annotations


class TestXAIImageGenerationProvider:
    def test_resolve_model_prefers_call_override(self, monkeypatch):
        from plugins.image_gen.xai import _resolve_model

        monkeypatch.setenv("XAI_IMAGE_MODEL", "grok-imagine-image")

        model_id, meta = _resolve_model("grok-imagine-image-quality")

        assert model_id == "grok-imagine-image-quality"
        assert meta["display"] == "Grok Imagine Image (Quality)"

    def test_resolve_model_ignores_unknown_call_override(self, monkeypatch):
        from plugins.image_gen.xai import _resolve_model

        monkeypatch.setenv("XAI_IMAGE_MODEL", "grok-imagine-image")

        model_id, meta = _resolve_model("not-a-real-grok-image-model")

        assert model_id == "grok-imagine-image"
        assert meta["display"] == "Grok Imagine Image"
