# OpenClaw

OpenClaw is an autonomous local-business web sales platform that discovers leads, enriches business data, builds demo websites, runs personalized outreach, handles follow-ups, and processes subscription payments.

## Architecture

- Python 3.12+
- FastAPI API service
- PostgreSQL 16 (async SQLAlchemy)
- Redis pub/sub + rate limiting
- Anthropic for generation/classification
- Google Places for discovery and enrichment
- Resend + Twilio outreach channels
- Stripe subscription billing
- Public demo pages served from the API (`/demo/{slug}`), with optional Cloudflare Pages deployment

## Quick Start

1. Copy `.env.example` to `.env` and set required API keys.
   - Set `DEMO_SITE_BASE_URL` to your public API origin (example: `https://api.openclaw.fueki-tech.com`).
   - Keep `DEMO_SITE_USE_CUSTOM_DOMAIN=false` unless your `DEMO_SITE_PREVIEW_DOMAIN` DNS + SSL are fully configured.
   - Keep `CORS_ALLOW_PAGES_PREVIEWS=true` when using Cloudflare Pages preview deployments for the dashboard.
   - Set `STRIPE_PRICE_ID` (monthly offer) and optionally `STRIPE_ONE_TIME_PRICE_ID` (one-time buyout offer).
   - Optional hardening: set `TWILIO_VALIDATE_WEBHOOK_SIGNATURE=true` in production once webhook DNS/proxy headers are stable.
   - Website quality gates: tune `BUILDER_MIN_QUALITY_SCORE` (strategy quality) and `BUILDER_MIN_RENDER_SCORE` (final HTML quality).
   - If your dashboard runs on rotating Cloudflare Pages preview URLs, use either:
     - `CORS_ALLOWED_ORIGINS=https://openclaw-demos.pages.dev,https://*.openclaw-demos.pages.dev`
     - or `CORS_ALLOWED_ORIGIN_REGEX=^https://[a-z0-9-]+\\.openclaw-demos\\.pages\\.dev$`
   - Optional: set Cloudflare variables if you also want background Pages deployments for archival/debugging.
2. Start infrastructure and services:

```bash
docker compose up --build
```

3. Run migrations:

```bash
alembic upgrade head
```

4. Seed search targets:

```bash
python scripts/seed_search_targets.py --all
```

## Local Development

Install dependencies:

```bash
pip install -e ".[all]"
playwright install chromium --with-deps
```

Run API:

```bash
uvicorn src.api.main:app --reload
```

Dashboard preconfiguration (optional, avoids re-entering settings):

```bash
# in dashboard build environment
VITE_API_BASE_URL=https://api.your-domain.com
VITE_ADMIN_TOKEN=your-admin-api-key
```

Run an agent:

```bash
python -m src.agents --agent scout
```

## Tests

```bash
pytest
```
