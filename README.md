# slack-relay

Configurable Slack event router. Receives all Slack events, forwards only matching ones to your webhooks.

## Why

Slack's Events API sends every event to a single webhook URL. If you use n8n, Zapier, or custom services, they all get hammered with irrelevant events. slack-relay sits in between — it evaluates each event against your routing rules and only forwards the ones that matter.

## How it works

```
Slack Events API
       │
       ▼
  slack-relay          ─── routes.yaml
       │
       ├── @mention?         → n8n webhook
       ├── bot thread reply? → n8n webhook
       ├── button click?     → approval webhook
       ├── keyword match?    → Zapier hook
       └── everything else   → dropped
```

## Quick start

```bash
# Install
uv pip install .

# Configure routes
cp routes.yaml routes.yaml  # edit with your webhook URLs and bot IDs

# Run locally
SLACK_SIGNING_SECRET=your_secret uvicorn slack_relay.main:app --port 8080

# Or with Docker
docker build -t slack-relay .
docker run -p 8080:8080 -e SLACK_SIGNING_SECRET=your_secret slack-relay
```

## Configuration

All routing is defined in `routes.yaml`. No code changes needed.

### Condition types

| Type | Matches | Required fields |
|------|---------|-----------------|
| `app_mention` | Bot was @mentioned | — |
| `bot_thread_reply` | Reply in a thread where a tracked bot posted | `bot_user_ids` |
| `message_contains` | Message text matches regex | `pattern` |
| `block_action` | Block Kit interactive payload | — |
| `any_message` | All channel messages | — |

### Example route

```yaml
routes:
  - name: my-route
    description: "Forward keyword matches to Zapier"
    condition:
      type: message_contains
      pattern: "new client onboarding"
    webhook:
      url: https://hooks.zapier.com/hooks/catch/12345/abcdef/
      secret_env: ZAPIER_SECRET  # optional — value of this env var sent as X-Webhook-Secret
```

### Adding a new webhook target

Just add a route entry with a different `webhook.url`. Any HTTP endpoint that accepts a JSON POST of the Slack event payload works — n8n, Zapier, Make, custom services, etc.

### Hot reload

```bash
curl -X POST https://your-relay/reload -H "X-API-Key: your_key"
```

## Thread tracking

The `bot_thread_reply` condition type needs to know which threads have bot participation. Threads are tracked automatically when:

- An `app_mention` event is received (the mentioned bot's thread is recorded)

For proactive bot posts (bot starts a conversation without being @mentioned), register the thread externally:

```bash
curl -X POST https://your-relay/track-thread \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your_key" \
  -d '{"channel_id": "C001", "thread_ts": "1234.5678", "bot_user_id": "U_BOT"}'
```

Thread state is in-memory (capped at 10,000 entries, oldest evicted first). It resets on restart — this is fine because Slack threads older than a restart are unlikely to receive relevant replies.

## Slack app setup

1. Point your Slack app's **Event Subscriptions Request URL** to `https://your-relay/slack/events`
2. Point **Interactivity Request URL** to `https://your-relay/slack/interactivity`
3. Subscribe to events: `app_mention`, `message.channels`, `message.groups`

## API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/slack/events` | POST | Slack Events API receiver |
| `/slack/interactivity` | POST | Slack interactive payloads |
| `/track-thread` | POST | Register a bot-active thread |
| `/health` | GET | Health check |
| `/stats` | GET | Routing statistics |
| `/reload` | POST | Hot-reload routes.yaml |

## Environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SLACK_SIGNING_SECRET` | Yes | Slack app signing secret for request verification |
| `RELAY_API_KEY` | No | API key for `/track-thread` and `/reload` |
| `ROUTES_PATH` | No | Path to routes.yaml (default: `routes.yaml`) |

## Deploy

Works anywhere that runs Docker. Example for Fly.io:

```bash
fly launch --name slack-relay --region ewr --vm-memory 256
fly secrets set SLACK_SIGNING_SECRET=your_secret RELAY_API_KEY=your_key
fly deploy
```

Keep `min_machines_running = 1` and `auto_stop_machines = "off"` — Slack expects responses within 3 seconds, so the service must always be warm.
