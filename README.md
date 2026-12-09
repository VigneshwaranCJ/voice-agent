# VoiceCare: multi-industry AI customer-care voice platform (Sarvam AI)

One shared agent engine. Each business (tenant) gets its own data, knowledge base, agent personality, languages, tools and escalation rules. Two fictional demo businesses are included, in English and Tamil:

- **Sunrise Realty:** real estate in Coimbatore and Chennai.
- **CareWell Multispeciality Hospital:** a hospital in Chennai.

Voice calls run on hosted **Sarvam Voice Agents**, which call this platform's tools over HTTPS. Text chat and the website widget use the platform's own engine. After every conversation, a **post-call analyst agent** records:

- sentiment;
- the outcome;
- a summary;
- the caller's own words;
- follow-ups.

Sentiment can optionally come from a local IndicBERT model instead of the LLM.

| Doc | What's in it |
|---|---|
| [ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) | Components, engine, analyst agent, tenant isolation, data model |
| [ROADMAP.md](docs/ROADMAP.md) | What's done and what's next |
| [SETUP.md](docs/setup/SETUP.md) | Local, Docker and production setup, plus the production checklist |
| [SENTIMENT.md](docs/setup/SENTIMENT.md) | Optional IndicBERT sentiment model (ONNX) |
| [SARVAM_VOICE.md](docs/deploy/SARVAM_VOICE.md) | Voice on Sarvam Voice Agents: architecture and setup |
| [API.md](docs/api/API.md) | REST API reference |
| [SECURITY.md](docs/security/SECURITY.md) | Security model |
| [TESTING.md](docs/testing/TESTING.md) | Test suite and manual checks |
| [REVIEW_FIXES.md](docs/REVIEW_FIXES.md) | Codebase review fixes log |
| [Catalyst](infrastructure/catalyst/README.md) · [IIS](infrastructure/iis/README.md) | Hosting without Docker |

## Quick start (local, no Docker)

You need Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node 20+.

```bash
cp .env.example .env
```

Put your key from https://dashboard.sarvam.ai in `.env` as `SARVAM_API_KEY=...`. Without it the dashboard still works, but AI replies and post-call analysis are off. Deterministic guardrails, such as emergency escalation, still respond.

```bash
uv run --directory backend uvicorn app.main:app --port 8000 --reload
```

```bash
npm --prefix frontend install && npm --prefix frontend run dev
```

Open http://localhost:5173 and sign in with a demo account:

| Email | Password |
|---|---|
| `admin@platform.local` | `SEED_ADMIN_PASSWORD` |
| `admin@sunrise.local` | `SEED_TENANT_PASSWORD` |
| `admin@carewell.local` | `SEED_TENANT_PASSWORD` |

The passwords are the values in `.env`; [SETUP.md](docs/setup/SETUP.md) has the defaults.

- **Test chat:** go to **Agents** and chat with an agent.
- **Voice:** set up a Sarvam Voice Agent first (see [SARVAM_VOICE.md](docs/deploy/SARVAM_VOICE.md)), then use **Test call**.
- **Calls:** ended conversations show their transcript, tool runs, AI analysis, caller rating and token usage there.
- **End chat:** ending a test chat shows how many LLM tokens the call used, split into agent replies and analysis, and lets you rate the chat 1–5 as the caller.

## Docker (PostgreSQL + Redis)

```bash
docker compose up --build
```

- **Where:** the dashboard and API are on http://localhost:8080, through nginx. The backend's own port 8000 is bound to localhost only.
- **Migrations:** the backend runs `alembic upgrade head` on start.
- **Local IndicBERT sentiment:** add `--build-arg SENTIMENT=true` (see [SENTIMENT.md](docs/setup/SENTIMENT.md)).

## Environment variables

`.env.example` documents every variable. The main ones:

| Variable | Required | Purpose |
|---|---|---|
| `SARVAM_API_KEY` | For AI | Sarvam LLM for text chat, the widget and post-call analysis |
| `SARVAM_LLM_MODEL` | No | Default `sarvam-105b-conversations` |
| `SARVAM_AGENTS_API_KEY`, `SARVAM_AGENTS_*_ID` | For voice | Sarvam Voice Agents: signing calls, transcripts, connection check |
| `DATABASE_URL` | No | SQLite by default; `postgresql+asyncpg://…` for Postgres |
| `REDIS_URL` | No | Live conversation state (in-process if unset) |
| `JWT_SECRET`, `ENCRYPTION_KEY` | Outside dev | Token signing; Fernet key for stored integration credentials |
| `CONVERSATION_IDLE_MINUTES` | No | Chats nobody ended (tab closed, server restarted) are closed and analysed after this many idle minutes (default `30`, `0` = off) |
| `ANALYSIS_AUTO_FOLLOW_UP` | No | The analyst opens a follow-up when a caller needs a person (default `true`) |
| `SENTIMENT_PROVIDER` | No | `llm` (default) or `indicbert` |
| `LLM_PRICE_INPUT_INR_PER_MILLION`, `LLM_PRICE_OUTPUT_INR_PER_MILLION` | No | Your Sarvam LLM prices; when both are set, token usage also shows a cost in rupees |
| `SMTP_*`, `PUBLIC_BASE_URL` | No | Email alerts to business admins; `PUBLIC_BASE_URL` also sets the Sarvam tool URLs |
| `SEED_*` | Dev only | Demo accounts |

## What works today

- **Multi-tenant API:** JWT and role-based access, audit log, and tenant-isolated data, tools and knowledge retrieval.
- **Voice on Sarvam Voice Agents:** per-agent links, hashed tool tokens, read-only tool webhook, browser calls from the dashboard and the website widget, and transcripts saved under Calls.
- **Text test chat and website chat widget**, on the platform's own engine: guardrails → context → LLM ⇄ tools.
- **Industry tools against real tables:** real estate and hospital. Bookings need the caller's explicit yes.
- **Guardrails:** emergency and human-request detection, with escalation records and context.
- **Post-call analyst agent:**
  - sentiment, outcome, summary, key quotes and follow-ups;
  - self-correction and fact checks;
  - automatic follow-ups;
  - optional local IndicBERT sentiment.
- **Token usage per call:** Sarvam's reported prompt and completion tokens for the agent's replies and the analysis. They are shown when a call ends, on the call page, in the Calls list and as totals on the dashboard, with a cost in rupees once prices are configured. Voice calls show only the analysis tokens, because Sarvam doesn't report the voice agent's own usage.
- **Post-call rating:** callers rate a widget chat 1–5, and testers rate a test chat when it ends. The dashboard averages the ratings.
- **Dashboard:** businesses, agents (versioned config), knowledge base, integrations, calls with sentiment, AI analysis, ratings and token usage, follow-ups, team, and analytics with caller sentiment, customer satisfaction and LLM token usage.

**Not yet:** bookings over voice, phone channel, pgvector embeddings, OTP caller verification, hotel module. See the [roadmap](docs/ROADMAP.md).
