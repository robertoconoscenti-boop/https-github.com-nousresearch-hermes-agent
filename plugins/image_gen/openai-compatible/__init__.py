"""Generic OpenAI-compatible Images API backend.

This plugin lets operators compose local/proxy image backends into the normal
`image_generate` provider surface without writing a bespoke Python plugin for
every LAN service. Each configured endpoint registers as its own provider alias,
so calls can switch between OpenAI, xAI, Codex, FAL, Krea, and local OpenAI-style
image APIs with the same one-call `provider` / `model` override fields.

Config shape::

    image_gen:
      provider: openai-codex
      model: gpt-image-2-high
      openai_compatible:
        providers:
          local-krea2:
            display_name: Local Krea 2 Turbo
            base_url: http://localhost:30122
            api_key_env: KREA2_TOKEN        # or api_key_file / api_key
            model: krea/Krea-2-Turbo
            size_by_aspect:
              square: 512x512
              landscape: 1024x576
              portrait: 576x1024
            params:
              response_format: b64_json
              num_inference_steps: 8
              guidance_scale: 1.0
            timeout: 600

The endpoint is expected to implement the OpenAI Images generation shape:
POST /v1/images/generations -> {"data": [{"b64_json": "..."}]} or URL.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from agent.image_gen_provider import (
    DEFAULT_ASPECT_RATIO,
    ImageGenProvider,
    error_response,
    resolve_aspect_ratio,
    save_b64_image,
    save_url_image,
    success_response,
)

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_NAME = "openai-compatible"
DEFAULT_IMAGES_PATH = "/v1/images/generations"
DEFAULT_TIMEOUT = 300.0

_DEFAULT_SIZES = {
    "square": "1024x1024",
    "landscape": "1536x1024",
    "portrait": "1024x1536",
}


def _load_image_gen_config() -> Dict[str, Any]:
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
        section = cfg.get("image_gen") if isinstance(cfg, dict) else None
        return section if isinstance(section, dict) else {}
    except Exception as exc:  # noqa: BLE001
        logger.debug("could not load image_gen config: %s", exc)
        return {}


def _load_openai_compatible_config() -> Dict[str, Any]:
    cfg = _load_image_gen_config()
    for key in ("openai_compatible", "openai-compatible", "openai_compat"):
        value = cfg.get(key)
        if isinstance(value, dict):
            return value
    return {}


def _expand_path(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(value)))


def _read_api_key(config: Dict[str, Any]) -> str:
    """Resolve a bearer token from explicit config, env, or a local file."""
    direct = config.get("api_key")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    env_name = config.get("api_key_env")
    if isinstance(env_name, str) and env_name.strip():
        value = os.environ.get(env_name.strip())
        if value and value.strip():
            return value.strip()

    file_name = config.get("api_key_file")
    if isinstance(file_name, str) and file_name.strip():
        try:
            return _expand_path(file_name).read_text(encoding="utf-8").strip()
        except OSError as exc:
            logger.debug("could not read image provider api_key_file %s: %s", file_name, exc)
            return ""

    return ""


def _coerce_models(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = config.get("models")
    if isinstance(raw, list):
        out: List[Dict[str, Any]] = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                out.append({"id": item.strip(), "display": item.strip()})
            elif isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip():
                out.append(dict(item))
        if out:
            return out

    model = config.get("model")
    if isinstance(model, str) and model.strip():
        return [{"id": model.strip(), "display": model.strip()}]
    return []


def _provider_configs() -> Dict[str, Dict[str, Any]]:
    compat = _load_openai_compatible_config()
    providers = compat.get("providers")
    out: Dict[str, Dict[str, Any]] = {}
    if isinstance(providers, dict):
        for name, value in providers.items():
            if isinstance(name, str) and name.strip() and isinstance(value, dict):
                out[name.strip()] = dict(value)

    # Also support a single directly-configured provider under image_gen.openai_compatible.
    if any(key in compat for key in ("base_url", "api_key", "api_key_env", "api_key_file")):
        base_cfg = {k: v for k, v in compat.items() if k != "providers"}
        out.setdefault(DEFAULT_PROVIDER_NAME, base_cfg)

    return out


class OpenAICompatibleImageProvider(ImageGenProvider):
    """OpenAI Images-compatible endpoint registered under a configured alias."""

    def __init__(self, provider_name: str, config: Dict[str, Any]):
        self._name = provider_name
        self._config = dict(config)

    @property
    def name(self) -> str:
        return self._name

    @property
    def display_name(self) -> str:
        value = self._config.get("display_name") or self._config.get("name")
        return str(value).strip() if isinstance(value, str) and value.strip() else self._name

    def is_available(self) -> bool:
        return bool(str(self._config.get("base_url") or "").strip()) and bool(_read_api_key(self._config))

    def list_models(self) -> List[Dict[str, Any]]:
        return _coerce_models(self._config)

    def default_model(self) -> Optional[str]:
        models = self.list_models()
        if models:
            return models[0]["id"]
        return None

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": self.display_name,
            "badge": str(self._config.get("badge") or "custom"),
            "tag": str(
                self._config.get("tag")
                or "OpenAI-compatible /v1/images/generations endpoint from config.yaml"
            ),
            "env_vars": [],
        }

    def capabilities(self) -> Dict[str, Any]:
        modalities = self._config.get("modalities")
        if isinstance(modalities, list) and modalities:
            clean = [str(m) for m in modalities if isinstance(m, str) and m.strip()]
        else:
            clean = ["text"]
        return {"modalities": clean, "max_reference_images": 0}

    def _resolve_model(self, explicit: Optional[str] = None) -> str:
        if isinstance(explicit, str) and explicit.strip():
            return explicit.strip()
        value = self._config.get("model")
        if isinstance(value, str) and value.strip():
            return value.strip()
        default = self.default_model()
        return default or ""

    def _resolve_size(self, aspect_ratio: str) -> str:
        aspect = resolve_aspect_ratio(aspect_ratio)
        sizes = self._config.get("size_by_aspect")
        if isinstance(sizes, dict):
            value = sizes.get(aspect)
            if isinstance(value, str) and value.strip():
                return value.strip()
        value = self._config.get("size")
        if isinstance(value, str) and value.strip():
            return value.strip()
        return _DEFAULT_SIZES.get(aspect, _DEFAULT_SIZES["square"])

    def _endpoint(self) -> str:
        base_url = str(self._config.get("base_url") or "").strip().rstrip("/")
        path = str(self._config.get("images_path") or DEFAULT_IMAGES_PATH).strip()
        if not path.startswith("/"):
            path = "/" + path
        return base_url + path

    def _headers(self, api_key: str) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "Hermes-Agent/1.0 (openai-compatible-image-gen)",
        }
        extra = self._config.get("headers")
        if isinstance(extra, dict):
            for key, value in extra.items():
                if isinstance(key, str) and isinstance(value, str):
                    headers[key] = value
        return headers

    def generate(
        self,
        prompt: str,
        aspect_ratio: str = DEFAULT_ASPECT_RATIO,
        *,
        image_url: Optional[str] = None,
        reference_image_urls: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        prompt = (prompt or "").strip()
        aspect = resolve_aspect_ratio(aspect_ratio)
        if not prompt:
            return error_response(
                error="Prompt is required and must be a non-empty string",
                error_type="invalid_argument",
                provider=self._name,
                aspect_ratio=aspect,
            )
        if image_url or reference_image_urls:
            return error_response(
                error=f"Provider '{self._name}' supports text-to-image only",
                error_type="modality_unsupported",
                provider=self._name,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        base_url = str(self._config.get("base_url") or "").strip()
        if not base_url:
            return error_response(
                error=f"image_gen.openai_compatible provider '{self._name}' is missing base_url",
                error_type="invalid_config",
                provider=self._name,
                prompt=prompt,
                aspect_ratio=aspect,
            )
        api_key = _read_api_key(self._config)
        if not api_key:
            return error_response(
                error=(
                    f"image_gen.openai_compatible provider '{self._name}' has no API key. "
                    "Set api_key_env, api_key_file, or api_key."
                ),
                error_type="auth_required",
                provider=self._name,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        model_id = self._resolve_model(kwargs.get("model"))
        if not model_id:
            return error_response(
                error=f"image_gen.openai_compatible provider '{self._name}' has no model configured",
                error_type="invalid_config",
                provider=self._name,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        payload: Dict[str, Any] = {
            "model": model_id,
            "prompt": prompt,
            "size": self._resolve_size(aspect),
            "n": int(self._config.get("n") or 1),
            "response_format": str(self._config.get("response_format") or "b64_json"),
        }
        params = self._config.get("params")
        if isinstance(params, dict):
            payload.update(params)

        timeout = float(self._config.get("timeout") or DEFAULT_TIMEOUT)
        try:
            response = requests.post(
                self._endpoint(),
                headers=self._headers(api_key),
                json=payload,
                timeout=timeout,
            )
            response.raise_for_status()
        except requests.HTTPError as exc:
            resp = exc.response
            status = resp.status_code if resp is not None else 0
            try:
                body = resp.json() if resp is not None else {}
                err = body.get("error") if isinstance(body, dict) else None
                if isinstance(err, dict):
                    err_msg = err.get("message") or str(err)
                else:
                    err_msg = err or (resp.text[:300] if resp is not None else str(exc))
            except Exception:  # noqa: BLE001
                err_msg = resp.text[:300] if resp is not None else str(exc)
            return error_response(
                error=f"{self.display_name} image generation failed ({status}): {err_msg}",
                error_type="api_error",
                provider=self._name,
                model=model_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )
        except requests.Timeout:
            return error_response(
                error=f"{self.display_name} image generation timed out ({int(timeout)}s)",
                error_type="timeout",
                provider=self._name,
                model=model_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )
        except requests.ConnectionError as exc:
            return error_response(
                error=f"{self.display_name} connection error: {exc}",
                error_type="connection_error",
                provider=self._name,
                model=model_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        try:
            result = response.json()
        except Exception as exc:  # noqa: BLE001
            return error_response(
                error=f"{self.display_name} returned invalid JSON: {exc}",
                error_type="invalid_response",
                provider=self._name,
                model=model_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list) or not data:
            return error_response(
                error=f"{self.display_name} returned no image data",
                error_type="empty_response",
                provider=self._name,
                model=model_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )
        first = data[0] if isinstance(data[0], dict) else {}
        b64 = first.get("b64_json")
        url = first.get("url")
        try:
            if isinstance(b64, str) and b64.strip():
                saved_path = save_b64_image(b64, prefix=f"{self._name}_{model_id.replace('/', '_')}")
            elif isinstance(url, str) and url.strip():
                saved_path = save_url_image(url, prefix=f"{self._name}_{model_id.replace('/', '_')}")
            else:
                return error_response(
                    error=f"{self.display_name} response contained neither b64_json nor url",
                    error_type="empty_response",
                    provider=self._name,
                    model=model_id,
                    prompt=prompt,
                    aspect_ratio=aspect,
                )
        except Exception as exc:  # noqa: BLE001
            return error_response(
                error=f"Could not save generated image: {exc}",
                error_type="io_error",
                provider=self._name,
                model=model_id,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        return success_response(
            image=str(saved_path),
            model=model_id,
            prompt=prompt,
            aspect_ratio=aspect,
            provider=self._name,
            extra={"size": payload.get("size")},
        )


def _build_providers() -> List[OpenAICompatibleImageProvider]:
    return [OpenAICompatibleImageProvider(name, cfg) for name, cfg in sorted(_provider_configs().items())]


def register(ctx: Any) -> None:
    for provider in _build_providers():
        ctx.register_image_gen_provider(provider)
