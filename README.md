# message487-server

FastAPI service for ingesting [Message487](https://github.com/andre487/AndroidMessage487) webhook events into PostgreSQL, extracting OTPs, and optionally relaying events downstream.

> **HTTPS:** The Message487 app only supports HTTPS. TLS/SSL termination is out of scope for this server—put it behind Cloudflare Tunnel, Tailscale, Caddy, or Nginx.

## Setup

```bash
cp env.example .env
uv sync
uv run uvicorn message487.main:app --host 127.0.0.1 --port 8487
```

Alembic migrations (`alembic upgrade head`) run automatically on startup.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `API_KEY` | — | Required API key (`x-api-key` or `Authorization: Bearer`) |
| `DATABASE_URL` | — | Required PostgreSQL DSN (use `?options=-c%20search_path=<schema>` for custom schemas) |
| `ENV` | `production` | Set `dev` or `development` to enable `/docs`, `/redoc`, `/openapi.json` |
| `HOST` | `127.0.0.1` | Bind host |
| `PORT` | `8487` | Bind port |
| `TIMEZONE` | `UTC` | IANA timezone for response timestamps (e.g. `Asia/Kolkata`) |
| `MAX_BODY_SIZE` | `65536` | Max request body size in bytes |
| `OTP_MAX_AGE_MINUTES` | `10` | Max age in minutes for `/get-otp` (`0` disables age filter) |
| `OTP_AUTO_DELETE_MINUTES` | `0` | Auto-delete OTP events after N minutes (`0` disables) |
| `EVENTS_RETENTION_DAYS` | `365` | Auto-delete all events older than N days (`0` disables) |
| `RELAY_URL` | `""` | Optional downstream URL to forward events to (`{source}` expands to `message_type`: `sms` or `notification`) |
| `RELAY_TIMEOUT` | `3.0` | Downstream relay timeout in seconds |
| `RELAY_API_KEY` | `""` | Optional Bearer token for downstream relay |
| `RELAY_HEADERS` | `{}` | Optional JSON object of custom headers for downstream relay |

When `RELAY_URL` is set (e.g. `http://app/webhooks/{source}`), ingested events are forwarded asynchronously via `POST`, replacing `{source}` with `sms` or `notification` (or using the URL as-is if `{source}` is omitted).

## Endpoints

- `POST /webhook` — Ingest SMS/notification event (idempotent on `event_id` + `device_id`)
- `GET /get-otp` — Extract most recent OTP from stored events (`?consume=true` deletes on read)
- `GET /events` — List recent events (`count`, `message_type`, `source`, `sender`, `since`)
- `DELETE /events/{event_id}` — Delete stored event(s) by `event_id`
- `GET /health` — Liveness check (unauthenticated)
- `GET /health/ready` — Readiness check against PostgreSQL (unauthenticated)

## Tests

```bash
uv run pytest
```

## Docker

```bash
cp env.example .env
docker compose up -d
```

Or pull/run directly from Docker Hub:

```bash
docker run -d --env-file .env -p 8487:8487 prasannareddych/message487-server:latest
```
