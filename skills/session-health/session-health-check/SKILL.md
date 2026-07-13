---
name: session-health-check
description: "Check current session for health issues: stuck states, failure patterns, context pressure, and compaction problems."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [Diagnostic, Session, Health, Monitoring]
---

# Session Health Check

Use this workflow when:
- The agent seems stuck, slow, or unresponsive
- Context appears corrupted or truncated
- The user reports degraded behavior
- After a long session (>50 turns) or after compaction

## Step 1: Gather session metadata

Call the `session_search` tool without a query to browse the current session and
get the message count and approximate size:

```
session_search()
```

Count the messages returned. If `session_search` returns a large result, the
session has high message volume.

To check for other recent sessions on the same profile:

```
session_search(sort="recent")
```

Record these facts before diagnosing:
- Approximate message count (from session_search output size)
- Whether compaction has run recently (check for compaction markers)
- Session start time (from first messages)

## Step 2: Scan for failure patterns

Call `session_search` with role_filter to search for common failure patterns:

**Empty assistant turns** (model produced no text):
```
session_search(query='assistant', role_filter='assistant')
```

**Tool errors** (scan for error-containing tool results):
```
session_search(query='error')
```

**Rate limiting** (provider-side throttling):
```
session_search(query='rate_limit')
```

Look for these red-flag patterns:
- Empty assistant turns: model produced no text; check token limits or provider errors
- Tool-call loops: repeated tool call with same arguments; agent is stuck
- Compaction markers: `compaction` or `context_size` keys; context window may be full
- API errors: `error_code` or `rate_limit`; provider-side issues
- Truncated output: `truncated` in tool results; output limits hit

## Step 3: Check context window health

If the session is >30k tokens, compaction may be causing context loss:

1. Look at the most recent compaction timestamp (check `state.db` or session metadata)
2. If compaction ran in the last 10 turns, the agent may have lost important mid-conversation context
3. Check `MEMORY.md` or the memory tool for what was retained vs. lost

## Step 4: Report and recommend

Summarize findings in this format:

```
## Session Health Report

**Session**: <ID>
**Messages**: <count>
**Last compaction**: <timestamp or "never">
**Issues found**: <count>

### Issues
1. <issue description> => <recommendation>
2. <issue description> => <recommendation>

### Recommendations
- <actionable step 1>
- <actionable step 2>
```

## Boundaries

- This skill only READS session data — never modifies sessions
- Do not run during an active conversation turn
- For automated monitoring, schedule via cron rather than agent-triggered
- The report is for the user/operator, not for the agent to act on autonomously
