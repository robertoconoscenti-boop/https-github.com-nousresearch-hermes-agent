"""
Prompt Pruner Context Engine for Hermes Agent.

This engine implements a two-stage compression pipeline:
1. Deterministic prompt pruning (expired context elimination, duplicate
   elimination, dependency restoration) — zero LLM cost
2. Optional LLM summarization fallback if pruning alone doesn't reduce
   tokens below threshold

This preserves the rich structured summaries of Hermes's built-in
ContextCompressor while adding a fast, cheap first pass that removes
obvious waste (superseded tool outputs, duplicate retrieved docs).
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from agent.context_engine import ContextEngine

from .adapter import (
    hermes_to_library_messages,
    library_to_hermes_messages,
    prune_hermes_messages,
    estimate_tokens_hermes,
)
from ._vendored_prompt_pruning import PromptPruner, PromptBuilder, PruneReport

logger = logging.getLogger(__name__)


class PromptPrunerEngine(ContextEngine):
    """
    ContextEngine implementation using prompt-pruning-layer as a fast
    pre-pass before optional LLM summarization.
    """

    name = "prompt_pruner"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the engine.

        Args:
            config: Optional dict with keys:
                - threshold_percent: Fraction of context_length to trigger LLM fallback (default: 0.90)
                - protect_first_n: Minimum messages to keep at head (default: 3)
                - protect_last_n: Minimum messages to keep at tail (default: 20)
                - prune_success_threshold: Token reduction fraction to consider pruning sufficient (default: 0.15)
                - fallback_to_llm: Whether to use LLM summarization when pruning isn't enough (default: True)
                - llm_threshold: Threshold for LLM stage (default: same as threshold_percent, i.e., 0.90)
                - max_turns_before_expire: Max turns before tool outputs expire (default: 100)
                - context_length: Model context window (set by Hermes at runtime)
                - model: Model name (required for internal ContextCompressor)
                - provider, base_url, api_key: For internal compressor
                - periodic_prune_interval: Run deterministic pruning every N turns (default: 10)
                - periodic_prune_enabled: Whether to run periodic pruning (default: True)
        """
        cfg = config or {}

        # Plugin-specific config
        self._prune_threshold = cfg.get("threshold_percent", 0.90)  # LLM fallback at 90%
        self._protect_first_n = cfg.get("protect_first_n", 3)
        self._protect_last_n = cfg.get("protect_last_n", 20)
        self._prune_success_threshold = cfg.get("prune_success_threshold", 0.15)
        self._fallback_to_llm = cfg.get("fallback_to_llm", True)
        self._llm_threshold = cfg.get("llm_threshold", self._prune_threshold)
        self._max_turns_before_expire = cfg.get("max_turns_before_expire", 100)

        # Periodic pruning config
        self._periodic_prune_enabled = cfg.get("periodic_prune_enabled", True)
        self._periodic_prune_interval = cfg.get("periodic_prune_interval", 10)
        self._turn_count = 0

        # Internal state for ContextEngine ABC
        self.last_prompt_tokens: int = 0
        self.last_completion_tokens: int = 0
        self.last_total_tokens: int = 0
        self.threshold_tokens: int = 0
        self.context_length: int = cfg.get("context_length", 0)
        self.compression_count: int = 0

        # Update threshold if context_length provided
        if self.context_length:
            self.threshold_tokens = int(self.context_length * self._prune_threshold)

        # Session state
        self._previous_summary: Optional[str] = None
        self._internal_config: Dict[str, Any] = cfg
        self._internal_compressor = None  # Lazy-initialized ContextCompressor

        # Per-call state (reset each compress())
        self._last_summary_dropped_count = 0
        self._last_summary_fallback_used = False
        self._last_summary_error: Optional[str] = None
        self._last_compress_aborted = False
        self.quiet_mode = cfg.get("quiet_mode", False)

        # Pruner instance
        self._pruner = PromptPruner()
        self._builder = PromptBuilder()

    # -------------------------------------------------------------------------
    # ContextEngine ABC required methods
    # -------------------------------------------------------------------------

    def update_from_response(self, usage: Dict[str, Any]) -> None:
        """Update tracked token usage from an API response."""
        prompt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        completion = usage.get("completion_tokens") or usage.get("output_tokens") or 0
        total = usage.get("total_tokens") or (prompt + completion)

        self.last_prompt_tokens = prompt
        self.last_completion_tokens = completion
        self.last_total_tokens = total

        if self.context_length and not self.threshold_tokens:
            self.threshold_tokens = int(self.context_length * self._prune_threshold)

        # Track turns for periodic pruning
        if prompt > 0:
            self._turn_count += 1
            logger.info("PromptPruner turn count: %d (prompt_tokens=%d, threshold=%d, context_length=%d)",
                        self._turn_count, prompt, self.threshold_tokens, self.context_length)

    def maybe_run_periodic_prune(self, messages: List[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
        """
        Run deterministic pruning periodically to keep context lean.

        This is called from the agent loop (ideally every turn) and runs
        cheap pruning passes without triggering LLM fallback. Returns pruned
        messages if pruning was applied, None otherwise.
        """
        if not self._periodic_prune_enabled:
            logger.info("Periodic prune: disabled, skipping (turn=%d)", self._turn_count)
            return None

        if self._turn_count % self._periodic_prune_interval != 0:
            logger.info("Periodic prune: not due yet (turn=%d, interval=%d, next at turn %d)",
                        self._turn_count, self._periodic_prune_interval,
                        self._turn_count + (self._periodic_prune_interval - self._turn_count % self._periodic_prune_interval))
            return None

        _msg_count = len(messages)
        _min_needed = self._protect_first_n + self._protect_last_n + 3
        if _msg_count < _min_needed:
            logger.info("Periodic prune: due at turn %d but skipped — only %d messages (need >= %d: protect_first=%d + protect_last=%d + 3)",
                        self._turn_count, _msg_count, _min_needed, self._protect_first_n, self._protect_last_n)
            return None

        logger.info("Periodic prune: FIRED at turn %d on %d messages", self._turn_count, _msg_count)
        pruned_messages, report = prune_hermes_messages(messages)

        if report.output_count < report.input_count:
            _before_tokens = estimate_tokens_hermes(messages)
            _after_tokens = estimate_tokens_hermes(pruned_messages)
            logger.info(
                "Periodic pruning: %d -> %d messages (%.1f%% reduction), est tokens %d -> %d (%.1f%%)",
                report.input_count, report.output_count,
                100 * (1 - report.output_count / max(1, report.input_count)),
                _before_tokens, _after_tokens,
                100 * (1 - _after_tokens / max(1, _before_tokens))
            )
            return pruned_messages

        logger.info("Periodic prune: ran at turn %d but nothing to remove (%d -> %d messages)",
                    self._turn_count, report.input_count, report.output_count)
        return None

    def should_compress(self, prompt_tokens: int = None) -> bool:
        """Return True if compaction should fire this turn."""
        tokens = prompt_tokens or self.last_prompt_tokens
        if not tokens or not self.threshold_tokens:
            logger.info("should_compress: SKIP (tokens=%s, threshold=%s — one is zero/falsy)",
                        tokens, self.threshold_tokens)
            return False
        result = tokens >= self.threshold_tokens
        logger.info("should_compress: %s (tokens=%d vs threshold=%d [%d%% of %d context])",
                    result, tokens, self.threshold_tokens,
                    int(100 * tokens / max(1, self.context_length)), self.context_length)
        return result

    def should_compress_preflight(self, messages: List[Dict[str, Any]]) -> bool:
        """
        Quick rough check before the API call (no real token count yet).

        Runs the cheap pruning passes on a sample to estimate if pruning
        would help. If pruning alone would reduce tokens significantly,
        we can fire early; otherwise we wait for real token counts.
        """
        if len(messages) < self._protect_first_n + self._protect_last_n + 3:
            return False

        # Estimate tokens using library's heuristic
        try:
            lib_msgs = hermes_to_library_messages(messages)
            original_tokens = sum(m.approx_token_count() for m in lib_msgs)

            # Run Pass 1 (expired context elimination) — fastest
            after_p1, _ = self._pruner._pass1_expired_context_elimination(lib_msgs)
            p1_tokens = sum(m.approx_token_count() for m in after_p1)

            # Run Pass 2 (duplicate elimination)
            after_p2, _ = self._pruner._pass2_duplicate_context_elimination(after_p1)
            p2_tokens = sum(m.approx_token_count() for m in after_p2)

            reduction = (original_tokens - p2_tokens) / original_tokens if original_tokens > 0 else 0
            return reduction >= self._prune_success_threshold

        except Exception as e:
            logger.debug("Preflight pruning check failed: %s", e)
            return False

    def has_content_to_compress(self, messages: List[Dict[str, Any]]) -> bool:
        """
        Quick check for manual /compress: is there a non-empty middle region?

        Delegates to preflight logic — if pruning would help, there's
        content to compress.
        """
        return self.should_compress_preflight(messages)

    def compress(
        self,
        messages: List[Dict[str, Any]],
        current_tokens: int = None,
        focus_topic: str = None,
        force: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Two-stage compression:
        1. Run deterministic pruning (always runs, cheap, idempotent)
        2. If still over threshold and fallback enabled -> LLM summarization
        """
        start_time = time.time()
        original_count = len(messages)

        # Ensure internal compressor is initialized with model info
        model = self._internal_config.get("model", "gpt-4o-mini")
        self._ensure_internal_compressor(model=model, config=self._internal_config)

        # Reset per-call state
        self._last_summary_dropped_count = 0
        self._last_summary_fallback_used = False
        self._last_summary_error = None
        self._last_compress_aborted = False

        # Stage 1: Deterministic pruning (always runs)
        logger.info("PromptPrunerEngine: Stage 1 - deterministic pruning on %d messages", original_count)
        pruned_messages, report = prune_hermes_messages(messages)

        # Estimate tokens after pruning
        pruned_tokens = estimate_tokens_hermes(pruned_messages)
        original_tokens = current_tokens or estimate_tokens_hermes(messages)

        logger.info(
            "Pruning: %d -> %d messages (%.1f%% reduction), tokens %d -> %d",
            report.input_count, report.output_count,
            100 * (1 - report.output_count / max(1, report.input_count)),
            original_tokens, pruned_tokens
        )

        # Check if pruning alone is sufficient
        threshold = int(self.context_length * self._llm_threshold) if self.context_length > 0 else 0

        if pruned_tokens <= threshold:
            logger.info("Pruning sufficient (tokens %d <= threshold %d), skipping LLM summarization", pruned_tokens, threshold)
            self._update_compression_stats(original_tokens, pruned_tokens)
            return pruned_messages

        # Stage 2: LLM summarization fallback (conditional)
        if not self._fallback_to_llm:
            logger.info("LLM fallback disabled, returning pruned messages at %d tokens", pruned_tokens)
            self._update_compression_stats(original_tokens, pruned_tokens)
            return pruned_messages

        logger.info("Pruning insufficient (%d > %d), invoking LLM summarization", pruned_tokens, threshold)

        # Delegate to internal ContextCompressor for structured summarization
        try:
            final_messages = self._internal_compressor.compress(
                pruned_messages,
                current_tokens=pruned_tokens,
                focus_topic=focus_topic,
                force=force,
            )
            final_tokens = estimate_tokens_hermes(final_messages)
            self._update_compression_stats(original_tokens, final_tokens)
            # Sync back the updated summary
            self._previous_summary = self._internal_compressor._previous_summary
            logger.info("Full compression: %d -> %d tokens (%.1f%%) in %.1fms",
                       original_tokens, final_tokens,
                       100 * (1 - final_tokens / max(1, original_tokens)),
                       (time.time() - start_time) * 1000)
            return final_messages

        except Exception as e:
            logger.error("LLM summarization failed: %s, returning pruned messages", e)
            # Return pruned messages as fallback
            self._update_compression_stats(original_tokens, pruned_tokens)
            return pruned_messages

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    def _ensure_internal_compressor(self, model: str = None, config: Dict[str, Any] = None) -> None:
        """Lazy-initialize the internal ContextCompressor with proper model config."""
        if self._internal_compressor is None:
            from agent.context_compressor import ContextCompressor

            model = model or self._internal_config.get("model", "gpt-4o-mini")
            cfg = config or self._internal_config

            self._internal_compressor = ContextCompressor(
                model=model,
                threshold_percent=self._llm_threshold,
                protect_first_n=cfg.get("protect_first_n", 3),
                protect_last_n=self._protect_last_n,
                summary_target_ratio=cfg.get("summary_target_ratio", 0.20),
                quiet_mode=cfg.get("quiet_mode", False),
                summary_model_override=cfg.get("summary_model_override"),
                base_url=cfg.get("base_url", ""),
                api_key=cfg.get("api_key", ""),
                provider=cfg.get("provider", ""),
                api_mode=cfg.get("api_mode", ""),
                max_tokens=cfg.get("max_tokens"),
            )
            # Sync state
            self._internal_compressor.context_length = self.context_length
            self._internal_compressor.threshold_tokens = self.threshold_tokens
            self._internal_compressor.compression_count = self.compression_count
            self._internal_compressor._previous_summary = self._previous_summary

    def _update_compression_stats(self, before: int, after: int) -> None:
        """Update internal counters."""
        self.compression_count += 1
        savings = (before - after) / before if before > 0 else 0
        self._last_compression_savings_pct = savings * 100

    # -------------------------------------------------------------------------
    # Optional lifecycle hooks
    # -------------------------------------------------------------------------

    def update_model(
        self,
        model: str,
        context_length: int,
        base_url: str = "",
        api_key: str = "",
        provider: str = "",
        api_mode: str = "",
    ) -> None:
        """Called on model switch. Preserves turn_count and compression state."""
        old_turn_count = self._turn_count
        old_context_length = self.context_length
        old_threshold = self.threshold_tokens

        self.context_length = context_length
        self.threshold_tokens = int(context_length * self._prune_threshold)

        logger.info(
            "PromptPruner update_model: model=%s context_length %d->%d threshold %d->%d "
            "(turn_count PRESERVED at %d)",
            model, old_context_length, context_length, old_threshold,
            self.threshold_tokens, old_turn_count,
        )

    def on_session_start(self, session_id: str, **kwargs) -> None:
        """Called when a new conversation session begins."""
        self._previous_summary = None
        if self._internal_compressor:
            self._internal_compressor.on_session_start(session_id, **kwargs)

    def on_session_end(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        """Called at real session boundaries."""
        if self._internal_compressor:
            self._internal_compressor.on_session_end(session_id, messages)

    def on_session_reset(self) -> None:
            """Called on /new or /reset. Reset per-session state."""
            self.last_prompt_tokens = 0
            self.last_completion_tokens = 0
            self.last_total_tokens = 0
            self.compression_count = 0
            self._previous_summary = None
            self._turn_count = 0
            if self._internal_compressor:
                self._internal_compressor.on_session_reset()

    # -------------------------------------------------------------------------
    # Optional: tools (not implemented for this engine)
    # -------------------------------------------------------------------------

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        return []

    def handle_tool_call(self, name: str, args: Dict[str, Any], **kwargs) -> str:
        return f"Tool '{name}' not available in prompt_pruner engine"


def register(ctx):
    """Register the PromptPrunerEngine with Hermes."""
    engine = PromptPrunerEngine()
    ctx.register_context_engine(engine)
    logger.info("Registered prompt_pruner context engine")


def is_available() -> bool:
    """Check if the engine is available (always true — zero deps)."""
    return True