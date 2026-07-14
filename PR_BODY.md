refactor(agent): remove the inter-tool delay

## Problem

`tool_delay` sleeps 1.0s between sequential tool calls (`agent/tool_executor.py`). It has been present verbatim since the initial commit with no documented rationale, and on inspection it protects nothing:

- The sleep runs between **local tool executions**. The next LLM request only goes out after the whole batch completes, so it rate-limits no API.
- The parallel read-only tool path already runs with **no delay** — the two paths are inconsistent for no stated reason.
- The cost is real: every multi-tool turn pays (N−1) seconds of dead wall-clock. Per-turn tracing on a production deployment showed 0.06s tool executions spaced 1.08s apart; a 30-tool sequential turn spends 29 seconds asleep.

We have been running with the delay at 0 in production for several days across three gateways with no observed provider-side throttling or behavioral issues.

## Change

Remove the sleep, the `tool_delay` constructor parameter (`AIAgent.__init__` / `initialize_agent`), and the now-dead `agent.tool_delay = 0` assignments scattered across tests.

Note this removes a public constructor kwarg. In-repo, `run_agent.py` was the only pass-through caller and no config surface (config.yaml / CLI flag / env) exposed it. If maintainers prefer a deprecation cycle, I'm happy to keep an accepted-but-ignored kwarg for one release instead.

## Tests

- `tests/run_agent/test_run_agent.py`: 422 passed on this branch.
- Sequential-tool-loop suites (tool_call, guardrail, overflow, 413, malformed, partial-stream, completion-explainer): all pass.
- Removed only dead `agent.tool_delay = 0` lines from tests; no assertions changed.

## Measured impact

(N−1) seconds saved per sequential multi-tool turn; typical agentic turns in our tracing ran 5–30 tool calls.
