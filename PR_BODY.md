feat(gateway): render todo item statuses in tool progress bubbles

## Problem

When the agent calls the `todo` tool, the gateway progress bubble only shows the transient start preview (e.g. `📋 todo: "planning 2 task(s)"`). The actual plan — which tasks exist and their statuses — never reaches the chat, even though the tool result contains it. Users watching a long run see "planning N task(s)" forever with no idea what the agent decided to do.

Separately, the progress editor's throttle loop had a flush gap: when an update arrived inside the throttle window, the loop slept out the remaining interval and then `continue`d back to `queue.get_nowait()`. If no later event ever arrived (the todo completion is often the last progress event before the model starts writing its reply), the accumulated lines were never delivered until the progress task was cancelled at run end.

## Change

- `agent/display.py`: new `format_todo_result_for_progress()` renders the todo tool's JSON result as a compact block — a summary header (`📋 tasks: 4 total · 1 doing · 1 todo · 1 done · 1 cancelled`) plus a fenced `text` list of per-item markers/statuses. Caps at 12 items (`… +N more`), truncates long task text, and escapes ``` in user-controlled task content so it cannot terminate the markdown fence. Returns `None` for anything that doesn't parse as a todo result, so callers fall back to existing behavior.
- `gateway/run.py`: on a successful `tool.completed` for `todo`, the progress callback queues a `("__replace_last_matching__", prefix, block)` message. The progress editor replaces the most recent line starting with the todo prefix (matching both the raw `📋 todo:` form and the friendly-label form) with the final status block, in the same editable bubble; if no matching line exists (bubble already rolled over), it appends instead. Prefix matching from the end means parallel tool-start lines queued after todo are not overwritten. The handler is duplicated in the CancelledError drain path, mirroring the existing `__dedup__`/`__reset__` handling.
- Throttle fix: after sleeping out the remaining throttle interval, deliver the accumulated lines instead of looping back for more input, so the final progress state is rendered even when no later queue item arrives.
- Non-string queue payloads are now coerced with `str(raw)` before joining, keeping the editor robust if a marker tuple ever falls through to the default branch.

## Correctness notes

- The todo formatting is wrapped in try/except and logs at debug on failure — a malformed tool result can never break the progress stream.
- Counts come from the result's `summary` when present (with defensive int coercion) and fall back to `len(todos)` for the total.
- The onboarding long-tool hint logic inside the `tool.completed` branch is unchanged; it was re-indented one level because the branch now also handles the todo replacement.
- The `__replace_last_matching__` marker is internal to `gateway/run.py`; nothing outside the progress queue produces or consumes it.

## Tests

- `tests/agent/test_display.py`: 4 new tests for the formatter — summary/status rendering, non-todo JSON returns `None`, `max_items` truncation with `+N more`, and code-fence escaping with a non-numeric summary field.
- `tests/gateway/test_run_progress_topics.py`: new end-to-end test with a fake agent that starts todo + a parallel terminal tool, completes todo, then idles past the throttle window — asserts the start preview is replaced by the status block, the parallel terminal line is preserved after it, and the final edit is delivered without a trailing queue event (the throttle-flush fix).
- Full `tests/gateway` + `tests/agent` suites pass locally.
