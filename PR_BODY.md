perf(gateway): byte-stable system prompts — pin the session-context render, deliver per-turn notes on the user message

## Problem

The composed gateway system prompt changes bytes between consecutive turns — byte-diffing a production capture localized the churn to the tail (~char 36,864 of 39,618). Two consequences, both per message:

1. **Provider prompt cache re-key.** The system prompt is the head of every request, so a one-byte change re-prefills the entire context. Production first-call prompt-cache hit rate measured 0.1%.
2. **Full AIAgent rebuild.** The ephemeral prompt participates in the gateway agent-cache signature (`_agent_config_signature`), so any byte change also discards the cached agent — tool schemas, LLM clients, frozen system prompt — and rebuilds it.

The volatile bytes all come from the `## Current Session Context` block, re-rendered from live platform state on every message:

- **Discord auto-thread rename** moves the `**Source:**` line and the origin-delivery line on turn 2 (placeholder title → generated title), and any later rename does it again.
- **Voice-channel state** (members/speaking) serializes differently essentially every turn the bot sits in a voice channel.
- **One-shot notes** — the auto-reset notice and the first-contact intro / profile-build directive — are present on turn 1 and absent on turn 2, a guaranteed diff.
- **`get_connected_platforms()`** returns platforms in dict insertion order, so a gateway restart or mid-process platform registration can reorder the `**Connected Platforms:**` line with zero semantic change.

## Change

Stacks on the api_content sidecar PR ("feat(cache): persist the exact bytes sent to the API in an api_content sidecar") and should merge after it.

1. **Per-session pin for the session-context render** (`gateway/run.py`). `_pinned_session_context_prompt` keys the rendered bytes by `_ephemeral_change_key` — a sha256 over exactly the fields `build_session_context_prompt` renders (platform, chat/thread ids, chat name/type/topic, user identity, shared-multi-user flag, Discord ids + tools gate + message-id *presence*, connected platforms, home channels, redact_pii, hermes-home display). Key hit → the pinned bytes are returned verbatim; key miss → one re-render and re-pin. The only re-renders left are real state changes: thread rename (including the one-shot auto-thread rename at turn 2), topic edit, `/sethome`, `redact_pii` flip, toolset flip. The pin (and the voice-channel last-value below) is dropped in `_evict_cached_agent`, so a rebuilt agent always re-renders once.

2. **Per-turn one-shot facts move onto the current user message** (`gateway/run.py`, `agent/turn_context.py`). The auto-reset notice, first-contact intro / profile-build directive, and voice-channel state no longer append to the ephemeral system prompt. They are staged per session (`_set_pending_turn_sidecar_notes`), consumed exactly once at the turn boundary in `run_sync`, and delivered by the prologue through the same user-message injection channel as plugin context — so the api_content sidecar persists the exact sent bytes and history replays them stably. Multimodal (list) content cannot take the string sidecar; the notes are appended as a durable text part instead of being dropped. Staged-but-never-consumed notes are cleared on session finalization (session keys are source-derived and reused by the next conversation) and staging happens after the message-text early-out, so an aborted turn cannot leak notes forward.

3. **Voice-channel note only-when-changed** (`gateway/run.py`). `_voice_channel_sidecar_note` compares the live Discord voice-channel context against the last value delivered for the session and emits `[Voice channel now: ...]` only on change (leaving the channel emits a "not connected" note once). The Discord section of the session-context prompt carries a static pointer line telling the model where the state appears (`gateway/session.py`).

4. **Sorted `get_connected_platforms()`** (`gateway/config.py`) so the rendered platform list and derived home-channel blocks are byte-stable across restarts and registration order.

## Correctness notes

- **Staleness is bounded by the key invariant**: any renderer input whose change alters the rendered bytes must appear in `_ephemeral_change_key`. The parity test mutates every rendered field and asserts render-change ⇒ key-change; omitting a field would mean serving stale (cosmetic) context, while an extra field only costs a spurious re-render. Message-id is keyed by presence only — its value is delivered per-turn in the user message and does not render.
- **Notes cannot be lost or double-delivered.** Staging is one-shot (popped in `run_sync`), the prologue consume clears the agent attribute, and `run_sync` assigns the attribute unconditionally so a reused cached agent never replays a stale note. The multimodal fallback appends the note as message content (persisted and replayed as-is).
- **No behavior change for non-gateway paths.** CLI/run_agent never set `_gateway_turn_context_notes`; the prologue consume is a no-op without it.
- **Intended one-time byte changes**: the static voice-channel pointer line in the Discord session context, and the connected-platforms sort (both stabilize immediately after deployment).

## Tests

- `tests/gateway/test_prompt_tail_freeze.py` (new, 37 tests): key↔render parity across every rendered input (incl. redact_pii and the Discord tools gate; message-id value change is a no-bust), pin verbatim-reuse identity, auto-thread rename busts exactly once then sha256-equal composed prompts, codex `_content_cache_key` constancy across turns, voice-channel only-when-changed matrix, one-shot staging semantics, connected-platforms order.
- `tests/agent/test_gateway_turn_sidecar.py` (new, 8 tests): consume is one-shot; string content delivers via the api_content sidecar with clean stored content; notes order after plugin context; multimodal list-append fallback.
- `tests/gateway`, `tests/agent`, `tests/run_agent` run against a clean checkout of the base: no failures unique to this change.

## Measured impact

Production gateway (Discord, median ~156k-token contexts): before, the composed system prompt changed at the tail nearly every turn and first-call prompt-cache hit rate was 0.1%, with a full AIAgent rebuild per message. With this change plus the api_content sidecar PR it stacks on, first-call prompt-cache hit rate went to 98.7% — all 220 messages in the measurement window replayed the head prefix intact, reusing the cached agent instead of rebuilding it.
