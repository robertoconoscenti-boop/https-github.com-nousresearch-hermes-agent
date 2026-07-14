"""Prompt Pruner Context Engine Plugin.

A hybrid context engine that runs deterministic prompt pruning (expired context
elimination, duplicate context elimination, dependency restoration) as a first
pass, then falls back to LLM summarization if compression is still needed.

Based on the prompt-pruning-layer library (Emmimal, MIT License):
https://github.com/Emmimal/prompt-pruning-layer

Version: 1.0.0 (vendored from prompt-pruning-layer commit a1b2c3d)
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Re-export the vendored library
from . import _vendored_prompt_pruning  # noqa: F401

# Engine class for plugin discovery
from .engine import PromptPrunerEngine

# Utility functions
from .adapter import (
    hermes_to_library_messages,
    library_to_hermes_messages,
    prune_hermes_messages,
    estimate_tokens_hermes,
)

# Workload parameter extraction from real sessions
from .scripts.extract_workload_params import (
    extract_from_sessions,
    WorkloadConfig,
)

__all__ = [
    "PromptPrunerEngine",
    "hermes_to_library_messages",
    "library_to_hermes_messages",
    "prune_hermes_messages",
    "estimate_tokens_hermes",
    "extract_from_sessions",
    "WorkloadConfig",
]


# Module-level engine singleton — survives re-registration on model switches
# so turn_count and compression state are not reset.
_engine_instance = None


def register(ctx):
    """Register the PromptPrunerEngine with Hermes.

    Uses a module-level singleton so that re-registration (which happens
    on model switches via _load_engine_from_dir) does NOT reset the engine
    state (_turn_count, compression history, previous summary).
    """
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = PromptPrunerEngine()
        logger.info("Registered prompt_pruner context engine (new instance)")
    else:
        logger.info("Re-registering prompt_pruner context engine (preserving existing state: turn_count=%d)",
                    _engine_instance._turn_count)
    ctx.register_context_engine(_engine_instance)


def is_available() -> bool:
    """Check if the engine is available (always true — zero deps)."""
    return True