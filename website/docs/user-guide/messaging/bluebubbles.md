# BlueBubbles (iMessage)

Connect Hermes to Apple iMessage via [BlueBubbles](https://bluebubbles.app/) — a free, open-source macOS server that bridges iMessage to any device.

## Prerequisites

- A **Mac** (always on) running [BlueBubbles Server](https://bluebubbles.app/)
- Apple ID signed into Messages.app on that Mac
- BlueBubbles Server v1.0.0+ (webhooks require this version)
- Network connectivity between Hermes and the BlueBubbles server

## Setup

### 1. Install BlueBubbles Server

Download and install from [bluebubbles.app](https://bluebubbles.app/). Complete the setup wizard — sign in with your Apple ID and configure a connection method (local network, Ngrok, Cloudflare, or Dynamic DNS).

### 2. Get your Server URL and Password

In BlueBubbles Server → **Settings → API**, note:
- **Server URL** (e.g., `http://192.168.1.10:1234`)
- **Server Password**

### 3. Configure Hermes

Run the setup wizard:

```bash
hermes gateway setup
```

Select **BlueBubbles (iMessage)** and enter your server URL and password.

Or set environment variables directly in `~/.hermes/.env`:

```bash
BLUEBUBBLES_SERVER_URL=http://192.168.1.10:1234
BLUEBUBBLES_PASSWORD=your-server-password
```

#### Optional: Require mentions in group chats

By default, Hermes responds to every authorized BlueBubbles/iMessage DM or group message. To make group chats opt-in, enable mention gating:

```yaml
platforms:
  bluebubbles:
    enabled: true
    require_mention: true
```

With `require_mention: true`, DMs still work normally, but group-chat messages are ignored unless they match a mention pattern. If you do not configure custom patterns, Hermes uses conservative defaults for `Hermes` and `@Hermes agent` variants.

For a custom agent name, set regex patterns:

```yaml
platforms:
  bluebubbles:
    require_mention: true
    mention_patterns:
      - '(?<![\w@])@?amos\b[,:\-]?'
```

#### Optional: Tune iMessage reply UX

BlueBubbles works best with lightweight native iMessage cues instead of extra progress bubbles. Configure the iMessage-specific behavior under `platforms.bluebubbles`:

```yaml
platforms:
  bluebubbles:
    enabled: true
    # React to inbound messages when Hermes starts processing them.
    auto_react: true
    auto_react_type: like

    # Keep final replies in one iMessage bubble unless the message exceeds
    # the platform length limit. Set true to split paragraphs into bubbles.
    split_paragraph_replies: false

    # Typing indicators default on. Set false to opt out if BlueBubbles/iMessage
    # leaves a stale typing bubble in your environment.
    typing_indicators: true
    typing_refresh_interval: 4

    # Mark inbound iMessages read after processing.
    send_read_receipts: true
```

Advanced webhook behavior can also be configured here without using `extra`:

```yaml
platforms:
  bluebubbles:
    webhook_host: 127.0.0.1
    webhook_port: 8645
    webhook_path: /bluebubbles-webhook
    webhook_events: [new-message, updated-message]
```

### 4. Authorize Users

Choose one approach:

**DM Pairing (recommended):**
When someone messages your iMessage, Hermes automatically sends them a pairing code. Approve it with:
```bash
hermes pairing approve bluebubbles <CODE>
```
Use `hermes pairing list` to see pending codes and approved users.

**Pre-authorize specific users** (legacy env allowlist):
```bash
BLUEBUBBLES_ALLOWED_USERS=user@icloud.com,+155****4567
```

**Open access** (legacy env escape hatch):
```bash
BLUEBUBBLES_ALLOW_ALL_USERS=true
```

Prefer DM pairing over static env allowlists when possible.

### 5. Start the Gateway

```bash
hermes gateway run
```

Hermes will connect to your BlueBubbles server, register a webhook, and start listening for iMessage messages.

## How It Works

```
iMessage → Messages.app → BlueBubbles Server → Webhook → Hermes
Hermes → BlueBubbles REST API → Messages.app → iMessage
```

- **Inbound:** BlueBubbles sends webhook events to a local listener when new messages arrive. No polling — instant delivery.
- **Outbound:** Hermes sends messages via the BlueBubbles REST API.
- **Media:** Images, voice messages, videos, and documents are supported in both directions. Inbound attachments are downloaded and cached locally for the agent to process.

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `BLUEBUBBLES_SERVER_URL` | Yes | — | BlueBubbles server URL |
| `BLUEBUBBLES_PASSWORD` | Yes | — | Server password |
| `BLUEBUBBLES_WEBHOOK_HOST` | Legacy | `127.0.0.1` | Webhook listener bind address; prefer `platforms.bluebubbles.webhook_host` |
| `BLUEBUBBLES_WEBHOOK_PORT` | Legacy | `8645` | Webhook listener port; prefer `platforms.bluebubbles.webhook_port` |
| `BLUEBUBBLES_WEBHOOK_PATH` | Legacy | `/bluebubbles-webhook` | Webhook URL path; prefer `platforms.bluebubbles.webhook_path` |
| `BLUEBUBBLES_HOME_CHANNEL` | No | — | Phone/email for cron delivery |
| `BLUEBUBBLES_ALLOWED_USERS` | Legacy | — | Comma-separated authorized users; prefer DM pairing |
| `BLUEBUBBLES_ALLOW_ALL_USERS` | Legacy | `false` | Allow all users; prefer DM pairing or explicit approval |
| `BLUEBUBBLES_REQUIRE_MENTION` | Legacy | `false` | Require a mention pattern before responding in group chats; prefer `platforms.bluebubbles.require_mention` |
| `BLUEBUBBLES_MENTION_PATTERNS` | Legacy | Hermes wake words | JSON array, newline-separated, or comma-separated regex patterns; prefer `platforms.bluebubbles.mention_patterns` |

Prefer `~/.hermes/config.yaml` for non-secret BlueBubbles behavior such as `auto_react`, `split_paragraph_replies`, `typing_indicators`, `send_read_receipts`, `webhook_events`, and webhook listener settings. `BLUEBUBBLES_SERVER_URL` and `BLUEBUBBLES_PASSWORD` should remain in `~/.hermes/.env` because they are connection credentials.

## Features

### Text Messaging
Send and receive iMessages. Markdown is automatically stripped for clean plain-text delivery.

### Rich Media
- **Images:** Photos appear natively in the iMessage conversation
- **Voice messages:** Audio files sent as iMessage voice messages
- **Videos:** Video attachments
- **Documents:** Files sent as iMessage attachments

### Tapback Reactions
Love, like, dislike, laugh, emphasize, and question reactions. Requires the BlueBubbles [Private API helper](https://docs.bluebubbles.app/helper-bundle/installation).

### Typing Indicators
Shows "typing..." in the iMessage conversation while the agent is processing. Requires Private API.

### Read Receipts
Automatically marks messages as read after processing. Requires Private API.

### Chat Addressing
You can address chats by email or phone number — Hermes resolves them to BlueBubbles chat GUIDs automatically. No need to use raw GUID format.

## Private API

Some features require the BlueBubbles [Private API helper](https://docs.bluebubbles.app/helper-bundle/installation):
- Tapback reactions
- Typing indicators
- Read receipts
- Creating new chats by address

Without the Private API, basic text messaging and media still work.

## Troubleshooting

### "Cannot reach server"
- Verify the server URL is correct and the Mac is on
- Check that BlueBubbles Server is running
- Ensure network connectivity (firewall, port forwarding)

### Messages not arriving
- Check that the webhook is registered in BlueBubbles Server → Settings → API → Webhooks
- Verify the webhook URL is reachable from the Mac
- Check `hermes logs gateway` for webhook errors (or `hermes logs -f` to follow in real-time)

### "Private API helper not connected"
- Install the Private API helper: [docs.bluebubbles.app](https://docs.bluebubbles.app/helper-bundle/installation)
- Basic messaging works without it — only reactions, typing, and read receipts require it

