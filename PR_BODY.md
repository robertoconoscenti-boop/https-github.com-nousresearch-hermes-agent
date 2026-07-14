fix(agent): strip reasoning replay fields for strict chat-completions providers

## Problem

Assistant messages in agent history can carry two non-standard reasoning replay fields: `reasoning` (trajectory reasoning text) and `reasoning_details` (OpenRouter's unified structured-reasoning format, e.g. signed Anthropic thinking blocks). `reasoning_details` is deliberately kept on API-bound messages so OpenRouter can maintain multi-turn reasoning continuity — but it is not part of the OpenAI Chat Completions message schema, and it currently reaches **every** chat-completions endpoint.

Strict OpenAI-compatible providers (Fireworks, Mistral, and many self-hosted/proxy gateways) reject any request whose replayed assistant messages contain these fields with HTTP 400 `Extra inputs are not permitted, field: 'messages[N].reasoning_details'`. Once a session contains such a turn, every subsequent request fails. The common trigger is a mixed-provider session: turns produced via OpenRouter (or an Anthropic reasoning model) persist `reasoning_details`, and a model switch or fallback to a strict direct provider makes the whole history unreplayable. The existing reactive recovery only fires on Anthropic-flavored `thinking_signature` error text, so these generic 400s classify as non-retryable format errors — and even when recovery applies, it costs a failed round trip per session.

## Change

- `ChatCompletionsTransport.convert_messages()` now strips `reasoning` / `reasoning_details` from the wire copy of messages, gated on the target endpoint via a new `_base_url_consumes_reasoning_details()` helper: the fields are kept for endpoints that consume the replay (`openrouter.ai`, `nousresearch.com`) and stripped for everything else, including when no `base_url` is supplied (safe default for strict providers). This mirrors the existing keep/strip pattern used for the Gemini `extra_content` thought_signature.
- `build_kwargs()` passes `base_url` through to `convert_messages()` (it is already provided by both the profile and legacy call paths).
- The max-iterations summary path in `agent/chat_completion_helpers.py` hand-builds messages and bypasses the transport; it already mirrored the other schema-foreign strips (`tool_name`, `codex_*`, `timestamp`) but leaked `reasoning_details`. The same gated strip is mirrored there.

## Correctness notes

- OpenRouter/Nous behavior is unchanged: `reasoning_details` is still replayed for reasoning continuity (signed Anthropic thinking blocks on tool-call turns require it). A new test pins this.
- Only the wire copy is sanitized — `convert_messages()` uses the existing copy-on-write scheme, so persisted history keeps the fields and future turns on routes that consume them can still replay reasoning state. A test asserts the source list is untouched.
- `reasoning` was already popped on the main-loop `api_messages` build for all providers ("trajectory storage only"); stripping it in the transport extends the same guarantee to direct `_build_api_kwargs()` entry points without changing main-loop behavior.
- `reasoning_content` is intentionally not touched: it is a provider-schema echo-back field (DeepSeek/Kimi thinking mode) reconciled per-provider by `reapply_reasoning_echo_for_provider()`.

## Tests

New:
- `tests/agent/transports/test_chat_completions.py`: strips `reasoning`/`reasoning_details` for a strict base_url and when base_url is unknown; keeps them for `openrouter.ai` / `inference-api.nousresearch.com`; source messages never mutated.
- `tests/run_agent/test_strict_api_validation.py`: end-to-end through `_build_api_kwargs()` — stripped for a Fireworks agent (history retained, `reasoning_content` untouched), kept for an OpenRouter agent.

Runs (all green):
- `tests/agent/transports/`, `tests/run_agent/test_strict_api_validation.py`
- `tests/run_agent/test_provider_parity.py`, `test_deepseek_reasoning_content_echo.py`, `test_thinking_only_sanitizer.py`, `test_thinking_sig_recovery_persistence.py`, `test_deepseek_v4_thinking_live.py`, `tests/agent/test_compressed_summary_metadata.py`, `tests/plugins/model_providers/`
- Full `tests/agent/` + `tests/run_agent/` (one pre-existing environment-dependent failure in `tests/agent/lsp/test_broken_set.py` reproduces identically on a clean checkout of `main`).
