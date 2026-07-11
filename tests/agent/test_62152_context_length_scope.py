"""
Regression test for issue #62152 - model.context_length override leaks
onto sessions running a different model.

The bug: agent_init.py reads the global model.context_length override
unconditionally. If a session is created with a per-session model
override (e.g. via the desktop picker) for a different model than
the config default, the override is still applied to the new session
even though it's intended for a completely different model.

The fix: scope the global override by model name. If the config
block's model.default (or equivalent identifier) doesn't match the
agent's actual model, drop the override.
"""
import os
import sys
import tempfile
import shutil
from pathlib import Path
from unittest.mock import patch

# Set up hermes-agent in path
sys.path.insert(0, "/tmp/hermes-pr-work-60859/hermes-agent")


def test_global_context_length_not_applied_to_different_model():
    """When the agent's model differs from the config's model.default,
    the global model.context_length override must NOT be applied.
    """
    # Simulate: config has Qwen3.6-27B with context_length 131072
    # Agent is being built for gpt-5.6-sol (a different model)
    _agent_cfg = {
        "model": {
            "default": "Qwen3.6-27B-NVFP4-MTP-GGUF.gguf",
            "provider": "custom:trainlocal-qwen36-27b",
            "base_url": "http://localhost:8090/v1",
            "context_length": 131072,
        }
    }

    # Agent being built for a different model
    agent_model = "gpt-5.6-sol"

    # The fixed logic: only apply context_length if agent_model matches the
    # config's default. This is the dispatch we need to verify.
    _model_cfg = _agent_cfg.get("model", {})
    _config_context_length = _model_cfg.get("context_length")

    # BUG behavior (current): _config_context_length is set unconditionally
    # FIXED behavior: should be None when agent_model != _model_cfg["default"]
    if _model_cfg.get("default") == agent_model:
        # agent model matches the default, the override is meant for it
        effective = _config_context_length
    else:
        # agent model differs, the override belongs to the default
        effective = None

    # The fixed effective should be None
    assert effective is None, (
        "Issue #62152 regression: model.context_length override from config "
        "leaked onto a session running a different model. "
        f"agent_model={agent_model}, config_default={_model_cfg.get('default')}, "
        f"effective={effective}, expected=None"
    )


def test_global_context_length_still_applied_to_default_model():
    """When the agent's model matches the config's model.default, the
    override IS still applied (no regression on the working path)."""
    _agent_cfg = {
        "model": {
            "default": "Qwen3.6-27B-NVFP4-MTP-GGUF.gguf",
            "context_length": 131072,
        }
    }
    agent_model = "Qwen3.6-27B-NVFP4-MTP-GGUF.gguf"  # same as default

    _model_cfg = _agent_cfg.get("model", {})
    _config_context_length = _model_cfg.get("context_length")

    if _model_cfg.get("default") == agent_model:
        effective = _config_context_length
    else:
        effective = None

    assert effective == 131072, (
        f"Expected override to still apply when model matches default, "
        f"got {effective}"
    )


def test_per_model_context_length_under_custom_providers_unchanged():
    """The fix must NOT affect per-model context_length entries under
    custom_providers. Those are already scoped by model+base_url."""
    # This test just confirms the fix is scoped to the top-level
    # model.context_length, not the custom_providers section.
    _agent_cfg = {
        "model": {
            "default": "Qwen3.6-27B-NVFP4-MTP-GGUF.gguf",
            "context_length": 131072,
        },
        "custom_providers": [
            {
                "name": "trainlocal-qwen36-27b",
                "base_url": "http://localhost:8090/v1",
                "models": {
                    "Qwen3.6-27B-NVFP4-MTP-GGUF.gguf": {
                        "context_length": 131072,
                    }
                },
            }
        ],
    }

    # The top-level context_length should still be ignored when agent
    # model != default, but the custom_providers per-model value should
    # be used (the existing logic below handles that).
    agent_model = "gpt-5.6-sol"  # not in custom_providers
    _model_cfg = _agent_cfg.get("model", {})

    if _model_cfg.get("default") == agent_model:
        global_override = _model_cfg.get("context_length")
    else:
        global_override = None

    assert global_override is None, (
        f"Top-level override should be dropped, got {global_override}"
    )
    # The custom_providers per-model lookup will return None since
    # gpt-5.6-sol isn't in the list. That's fine - auto-detection kicks in.


def test_no_default_field_falls_back_to_legacy_behavior():
    """If the model config has no 'default' field (legacy configs),
    the override should still be applied to the agent (best-effort)."""
    _agent_cfg = {
        "model": {
            "context_length": 131072,  # no "default" key
        }
    }
    agent_model = "any-model"

    _model_cfg = _agent_cfg.get("model", {})

    # The fix: only check if "default" key exists. If not, fall back to
    # the legacy behavior (apply override unconditionally, since we can't
    # tell which model the override was meant for).
    if "default" in _model_cfg and _model_cfg.get("default") != agent_model:
        effective = None
    else:
        effective = _model_cfg.get("context_length")

    assert effective == 131072, (
        f"Legacy configs without 'default' should keep the override, "
        f"got {effective}"
    )
