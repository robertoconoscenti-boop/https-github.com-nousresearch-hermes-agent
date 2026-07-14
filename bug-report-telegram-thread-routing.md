## Summary

When the agent sends files or images via direct `curl` calls to `api.telegram.org`
(using a Bot API token), the `message_thread_id` is sourced from `channel_directory.json` —
a static snapshot captured at gateway startup. This causes files to land in a stale or
wrong topic/thread, while text messages (which the gateway routes directly) arrive correctly.

**Root cause:** `channel_directory.json` is updated only at gateway startup. When a user
switches between Telegram topics mid-session, the gateway correctly routes new text
messages to the active thread (e.g. `266376`), but the agent's skill still reads the
old thread_id (e.g. `266272`) from the static file. There is no mechanism for the agent
to query the gateway's current thread_id at send time.

**Evidence from gateway.log:**
```
Flushing text batch agent:main:telegram:dm:309030386:266376  ← text: correct thread
Image/curl → Bot API → message_thread_id=266272              ← file: stale thread
```

## Three Contributing Factors

### 1. Agent cannot discover current session thread_id at runtime
`channel_directory.json` is a static snapshot. Even though `gateway/sessions.py`
stores `thread_id` per session in `state.db`, there is no API endpoint or tool
that exposes this to the agent. The skill falls back to reading the stale file.

### 2. Direct Bot API calls bypass gateway routing
When the agent sends files via `curl` directly to `api.telegram.org` (not through
the gateway adapter), it manually includes `message_thread_id` from the static
file. This path completely bypasses `send_message_tool.py`'s normal routing through
`_send_via_adapter()` → live adapter → `adapter.send()`, which would route correctly.

### 3. Workaround in skill is fragile
The existing skill documents a broadcast-to-all-threads workaround (Pitfall 10)
to handle inaccessible topics. This works but delivers to all threads, not just
the current one — creating noise and defeating topic isolation.

## Impact
- Files (images, documents) sent via `curl` land in wrong Telegram topics
- Text messages routed via gateway adapter arrive correctly
- The mismatch is silent: Bot API returns `ok: true` regardless of whether the
  topic exists or is accessible
- Users must manually search for delivered files in other threads

## Reproduction

```
# Agent session active in thread 266376 (Telegram DM with sef1roth_bot)
# channel_directory.json still has thread_id=266272 from startup
# Agent sends file:
curl -F "photo=@/path/to/image.jpg" \
     -F "chat_id=309030386" \
     -F "message_thread_id=266272" \   ← WRONG (stale)
     "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendPhoto"
# Result: image lands in thread 266272, not 266376
# Meanwhile gateway.log shows: "Flushing text batch ...:266376" for text
```

## Proposed Fix (Option A — Recommended)

Add a lightweight gateway API endpoint that returns the current session's thread_id
for a given platform:

```
GET /session/current-thread?platform=telegram

Response: { "thread_id": "266376", "chat_id": "309030386" }
```

The agent skill calls this before every file send to get the correct thread_id.
This addresses the root cause rather than working around it.

**Implementation locations:**
- `gateway/api.py` or `gateway/routes.py`: new endpoint returning session thread_id
- `agent/session_context.py` or similar: expose `get_current_thread_id(platform)`
- `telegram-outbound-file-delivery` skill: call the endpoint before sending

Until the core fix is available, skill-side mitigation:
```python
import sqlite3, os
hermes_home = os.path.expanduser("~/.hermes")
conn = sqlite3.connect(f"{hermes_home}/state.db")
cursor = conn.execute(
    "SELECT thread_id FROM sessions WHERE chat_id=? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1",
    (chat_id,)
)
row = cursor.fetchone()
current_thread_id = row[0] if row else None
```
(Falls back to `channel_directory.json` if DB returns no result.)

## Related Issues
- **#57889** (open): "fix(telegram): deliver standalone sends and cron attachments into private DM topic lanes" — related but does not cover the agent-skill direct curl gap
- **#55265**: Cron delivery to private chat forum-topics lands in General
- **#48056**: Telegram DM topic cron delivery falls back out of topic

---

Reported by: Gaijin-01
Date: 2026-07-14
Platform: hermes-agent (nousresearch/hermes-agent)
Branch: `fix/telegram-topic-routing-curl`
