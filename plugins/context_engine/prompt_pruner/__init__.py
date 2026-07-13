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


def register(ctx):
    """Register the PromptPrunerEngine with Hermes."""
    engine = PromptPrunerEngine()
    ctx.register_context_engine(engine)
    logger.info("Registered prompt_pruner context engine")


def is_available() -> bool:
    """Check if the engine is available (always true — zero deps)."""
    return True