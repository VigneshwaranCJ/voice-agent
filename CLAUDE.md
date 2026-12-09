# CLAUDE.md — project conventions

Multi-tenant AI customer-care voice platform on Sarvam AI. FastAPI backend (`backend/`) and React/Vite dashboard (`frontend/`). See `docs/architecture/ARCHITECTURE.md`.

## Commands
- Backend dev: `uv run --directory backend uvicorn app.main:app --port 8000 --reload`. Add `--extra sentiment` when `SENTIMENT_PROVIDER=indicbert`.
- Frontend dev: `npm --prefix frontend run dev` (port 5173, proxies `/api` to :8000)
- Tests: `cd backend && uv run pytest -q -p no:cacheprovider -W ignore`. They use a scripted LLM and need no key. Real-model sentiment tests run only with `uv run --extra sentiment` and an exported model; otherwise they're skipped.
- Frontend type-check: `cd frontend && npx tsc --noEmit -p tsconfig.app.json`. A plain `npx tsc --noEmit` uses the root `tsconfig.json`, which only has references, so it checks nothing and always passes.
- Migrations: `cd backend && uv run alembic upgrade head`; check with `alembic check`. Never edit a migration that's already pushed; add a new one.

## Hard rules
- **No secrets in code.** Keys and credentials go only in `.env`, which is git-ignored. Never print `SARVAM_API_KEY`.
- **No fake integrations.** If something isn't wired up, return a clear error or "not configured". Don't simulate success.
- **Tenant isolation everywhere.** Every query filters by `tenant_id` from the principal or `ToolContext`, never from request bodies or LLM arguments. Add an isolation test for every new data path.
- **The engine stays industry-agnostic.** Industry logic lives in `app/industries/<name>/` (module, tools, models). The engine only sees the `IndustryModule` interface.
- **Tools** are registered with `@tool(...)` and Pydantic params. Writes that change bookings use `requires_confirmation=True`, which runs only after the *caller's* explicit yes.
- **Server-side connections to admin-typed addresses** (integration tests, future query tools) go through `check_host` in `app/integrations/connections.py`, which refuses internal addresses in production.
- **A disabled tenant is locked out everywhere:** check `tenant_active` on any new public or token-authenticated route.
- **No PII without verification.** A phone number identifies; it doesn't verify. Never return stored customer data to the model on a phone match alone.
- **Voice runs only on hosted Sarvam Voice Agents.** Their tool calls authenticate with a per-agent tool token (hashed); tenant and agent come from it. Never put a login JWT in a URL.
- Emergency and other guard regexes must be word-bounded for Latin script.
- **Customer satisfaction** comes only from the caller's own 1–5 rating (`conversations.satisfaction`). Never fill it in from sentiment or the model. Public rating routes take tenant and agent from the widget token.
- **The post-call analyst** (`app/analysis/`) is best-effort and must never fail the call. Every outcome is recorded in the row's `status`.
  - LLM output goes through the `submit_analysis` tool and Pydantic validation.
  - Recorded facts override the model in `_verify`.
  - It opens at most one follow-up per conversation.
  - Optional models (IndicBERT) degrade to the LLM with a note. They never make the analysis fail.
- **Token usage:** any new LLM call made for a conversation must record its response's `usage` with `app.llm.usage.usage_rows`.
  - Add the rows right before the final commit, not earlier, because a tool's rollback discards pending rows.
  - Missing counts stay `None`, never 0.
  - Don't estimate usage that a provider doesn't report (e.g. the Sarvam voice agent's own model).

## Gotchas
- **SQLAlchemy async:** a rollback expires ORM objects, and a later lazy load raises `MissingGreenlet`. Keep plain ids (`CallRef`) or expunged objects across commits and rollbacks.
- **SQLite stores naive UTC.** Use `app.core.timeutil.as_utc` before comparing datetimes.
- **Sarvam chat:** if tool messages are present, `tools` must be sent too. To force a final answer, use `tool_choice="none"`, not `tools=None`. HTTP 402 means out of quota. Don't retry or reconnect on 401, 402 or 403 (or WS close code 1003).
- **Windows:** set `PYTHONIOENCODING=utf-8` when printing Tamil. When editing Python that contains regex backslashes, avoid shell heredocs that interpret `\b` or `\n`.
- **The retrieval cache** is per process and invalidated by document `updated_at`. Anything that changes chunks must bump it, as `index_document` does.
- **`uv run` without `--extra sentiment`** uninstalls onnxruntime and tokenizers from the venv, because it syncs to the default set.
- **Windows Smart App Control** on this machine blocks PyTorch DLLs and sometimes regenerated venv launchers (`pytest.exe`). Use `uv run python -m pytest`. Run anything that needs torch (the IndicBERT ONNX export) in WSL or Docker. Don't try to work around the policy.
- **IndicBERT has no neutral class.** Only scores with |p(pos) − p(neg)| ≥ 0.9 count; plain requests are noise. Don't lower `CONFIDENT` without checking real transcripts.
- **Ending a conversation** goes through `claim()` in `app/orchestration/idle.py` (atomic `active → ended_at`). Use `end_conversation` or `close_conversation`; don't set `ended_at` by hand, or the idle sweeper and End chat can both analyse it.
- **Long requests:** ending a conversation or saving a transcript waits for the analyst, which makes up to 3 LLM attempts. Keep that in mind for hosts with request timeouts (Catalyst AppSail: 30 s).

## Docs
- `docs/ROADMAP.md`: status.
- `docs/REVIEW_FIXES.md`: review fixes log.
- `docs/security/SECURITY.md`, `docs/setup/SETUP.md`, `docs/api/API.md`, `docs/testing/TESTING.md`.
- `docs/setup/SENTIMENT.md`: optional IndicBERT sentiment (ONNX export, scoring, limits).
- `docs/deploy/SARVAM_VOICE.md`: voice on Sarvam Voice Agents. `infrastructure/catalyst/README.md` and `infrastructure/iis/README.md` cover hosting without Docker.
- Update the docs above in the same change as the code they describe.
