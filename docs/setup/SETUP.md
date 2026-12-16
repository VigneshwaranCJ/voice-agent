# Setup

## 1. Local development (SQLite, no Docker)

**Prerequisites**
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node 20+
- A Sarvam API key from <https://dashboard.sarvam.ai>

**Steps**

1. Create your env file:
   ```bash
   cp .env.example .env
   ```
2. Edit `.env` and set `SARVAM_API_KEY=...`. Leave the other values as they are for local development.
3. Start the backend:
   ```bash
   cd backend && uv sync && uv run uvicorn app.main:app --reload --port 8000
   ```
4. In another terminal, start the frontend:
   ```bash
   cd frontend && npm install && npm run dev
   ```
5. Open <http://localhost:5173> and sign in with one of these demo accounts:

   | Account | Email | Password |
   |---|---|---|
   | Platform admin | `admin@platform.local` | `SEED_ADMIN_PASSWORD` |
   | Sunrise Realty | `admin@sunrise.local` | `SEED_TENANT_PASSWORD` |
   | CareWell Hospital | `admin@carewell.local` | `SEED_TENANT_PASSWORD` |

   The passwords are the values set in your `.env`.

The backend reads `.env` from either the repo root or `backend/`. On first start it creates the SQLite database and seeds the two fictional businesses, as long as `SEED_DEMO_DATA=true`.

The demo passwords are the `SEED_*` values in `.env`. The defaults are `ChangeMe-Admin-123` for the platform admin and `ChangeMe-Tenant-123` for the two businesses. They're used only when the database is first seeded; to reseed, stop the server and delete `backend/voicecare.db`.

**Optional features**
- **Voice calls:** Sarvam Voice Agents need `SARVAM_AGENTS_API_KEY` and a linked agent. See [SARVAM_VOICE.md](../deploy/SARVAM_VOICE.md).
- **Post-call analysis:** runs automatically when a conversation ends, using `SARVAM_API_KEY`. Set `ANALYSIS_AUTO_FOLLOW_UP=false` to stop it from opening follow-ups.
- **Chats nobody ended:** a background sweeper closes and analyses chats after `CONVERSATION_IDLE_MINUTES` (default 30) without a new message, including those left open by a restart. It also fetches voice transcripts nobody saved. Set it to `0` to turn it off.
- **LLM cost in rupees (optional):** set `LLM_PRICE_INPUT_INR_PER_MILLION` and `LLM_PRICE_OUTPUT_INR_PER_MILLION` to your Sarvam plan's prices. Token usage then shows a cost; left empty, it shows tokens only.
- **Local IndicBERT sentiment:** `SENTIMENT_PROVIDER=indicbert`. It needs `uv sync --extra sentiment` and a one-time model export. After that, start the backend with `--extra sentiment`, because a plain `uv run` removes the extra's packages. See [SENTIMENT.md](SENTIMENT.md).
- **Email alerts:** set `SMTP_*` and `PUBLIC_BASE_URL`.

**Windows notes**
- Install the `tzdata` package. It is already a dependency.
- If a console print of Tamil text fails, set `PYTHONIOENCODING=utf-8`.
- If Smart App Control or WDAC blocks a venv launcher such as `pytest.exe` ("An Application Control policy has blocked this file"), run it through Python: `uv run python -m pytest`. It also blocks PyTorch, which is why the IndicBERT export runs in WSL or Docker.

### Areas for property search

Real-estate businesses need a list of areas, so the search can offer projects near the caller's area. The demo business gets it when it's first seeded. For any other business, or a database created before December 2026, run this once:

```bash
cd backend && uv run python -m app.seed_areas --tenant sunrise-realty
```

Use the business's slug. It adds 130 areas of Coimbatore and Chennai (`--city Chennai` for one city) and warns about project areas that aren't in the list. To add an area, put it in `app/industries/real_estate/data/areas_tn.json` and run the command again; existing rows aren't changed. Then run `uv run python scripts/build_road_distances.py` from `backend/` to measure its road distances (a few minutes, needs internet) and commit `road_km_tn.json`. Until then its distances are estimates.

Optional: with `MAPBOX_ACCESS_TOKEN`, the search also finds towns and addresses outside this list and gives driving times. See [MAPBOX.md](../deploy/MAPBOX.md).

## 2. Docker (PostgreSQL + Redis + nginx)

```bash
docker compose up --build
```

- **Dashboard and API** are at <http://localhost:8080>. nginx proxies `/api`.
- **Local IndicBERT sentiment:** build with `docker compose build --build-arg SENTIMENT=true backend`. The export runs in a throwaway build stage, so the image contains no PyTorch.
- **The backend** is reachable only from this machine, at `127.0.0.1:8000`, by design. The rate limiter can only see real client IPs when requests come through nginx (see `docs/security/SECURITY.md`).
- **Migrations:** the backend runs `alembic upgrade head` on start.

## 3. Production deploy (Docker)

1. **Create the env file.** Copy `.env.production.example` to `.env.production`, which is git-ignored.
   - Generate `JWT_SECRET`, `ENCRYPTION_KEY` and `POSTGRES_PASSWORD` with the commands in the template.
   - Set your production `SARVAM_API_KEY`.
   - Set `CORS_ORIGINS` to your dashboard's `https://` origin.
2. **Start the stack:**
   ```bash
   docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d --build
   ```
   - Postgres, Redis and the backend publish no ports. Only nginx is exposed, on port 80.
   - Migrations run automatically.
   - Demo data is never seeded.
3. **Create the first platform admin.** This runs once and is safe to re-run. It also creates the roles table rows.
   ```bash
   docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.bootstrap --email you@yourcompany.com
   ```
   It asks for the password, which must be 12+ characters. Then sign in and create businesses from **Admin → Tenants**.
4. **Put HTTPS in front of port 80.** Use Caddy, Cloudflare or your cloud's load balancer. Browsers block the microphone without HTTPS.

**What the server checks.** With `ENVIRONMENT=production` the backend **refuses to start** if:
- `JWT_SECRET` is under 32 characters or still the dev default,
- `ENCRYPTION_KEY` is not a valid Fernet key, or
- the database is SQLite.

It logs warnings when:
- CORS is set to localhost, `*` or plain `http`,
- the Sarvam key is missing, or
- Redis is not set.

API docs (`/docs`) are turned off in production.

## 4. Production checklist
- [ ] Set `ENVIRONMENT=production`.
- [ ] Set a random `JWT_SECRET` of 48+ bytes.
- [ ] Set a Fernet `ENCRYPTION_KEY`. `.env.example` has the commands to generate both values.
- [ ] Set `SEED_DEMO_DATA=false` and remove the demo passwords.
- [ ] Set `CORS_ORIGINS` to your dashboard origin only.
- [ ] Serve over HTTPS. Browsers require a secure context for the microphone, except on `localhost`.
- [ ] Set `FORWARDED_ALLOW_IPS` to your proxy's IP if the backend is reachable by anything other than that proxy.
- [ ] Run more than one replica only with `REDIS_URL` set. Rate limiting and the retrieval cache live in each process, so also add a gateway rate limit.
- [ ] Back up PostgreSQL, and decide how long you keep transcripts.

## 5. Running tests
```bash
cd backend && uv run pytest -q -p no:cacheprovider -W ignore
```
See [TESTING.md](../testing/TESTING.md). The tests use a scripted LLM and need no Sarvam key.
