# Roadmap

Legend: ✅ done · 🟡 partial · ⬜ pending

## Phase 1 — Foundation ✅
- ✅ Project structure (backend / frontend / infrastructure / docs)
- ✅ FastAPI app, Pydantic settings, structured logging, rate limiting, CORS
- ✅ SQLAlchemy models for all core tables (tenant_id everywhere) + Alembic initial migration
- ✅ JWT auth, RBAC (`platform_admin`, `tenant_admin`, `tenant_agent`), audit log
- ✅ Multi-tenancy: tenant-scoped API + tools + retrieval, `X-Tenant-ID` for platform admins, isolation tests
- ✅ Fernet-encrypted integration credentials; PostgreSQL / MySQL / REST connection tests
- ✅ React + TS + Vite + Tailwind dashboard
- 🟡 PostgreSQL + Redis via Docker Compose. Done so far:
  - The backend image builds, with and without `SENTIMENT=true`.
  - All migrations run on PostgreSQL in compose (upgrade, model check, downgrade).

  ⬜ The full `docker compose up` stack (nginx + frontend + Redis) hasn't been run end to end. Local dev is verified on SQLite with in-memory state.

## Voice on hosted Sarvam Voice Agents 🟡 (2026-11-20)
- ✅ Own STT → LLM → TTS voice pipeline removed (WebSocket, streaming STT/TTS, voice profiles, Voice page, avatars). Migration `0003` drops `voice_profiles` and `agents.voice_profile_id`.
- ✅ Per-agent Sarvam link + hashed tool token; tool webhook `/sarvam/tools/{tool}` runs the agent's read-only tools (tenant from the token); session route for the Sarvam browser SDK; Agents page panel; isolation tests.
- ⬜ Verify with a real Sarvam agent (tool request format isn't in Sarvam's public docs).
- ⬜ Bookings on the Sarvam channel (needs a way to confirm the caller's own "yes").
- ✅ Browser calls via Sarvam's Web SDK (dashboard **Test call**, website widget **Call**), barge-in, dropped-call and mic-denied states; transcripts saved under Calls.
- ✅ Python SDK (`AsyncSamvaadAgent`) connection check and local mic test script; optional business `agent_variables`. Architecture and AppSail assessment: `docs/deploy/SARVAM_VOICE.md`.
- ⬜ First real call with credits, a committed Sarvam agent and `SARVAM_AGENTS_API_KEY`.

## Phase 2 — Voice engine (removed 2026-11-20; replaced by Sarvam Voice Agents above)
- ✅ Sarvam realtime STT WebSocket (`saaras:v4`, VAD endpointing, auto language detection)
- ✅ Sarvam streaming TTS WebSocket (`bulbul:v4-flash`, per-language persona, pace, temperature)
- ✅ Sarvam chat completions with tool calling (`sarvam-105b-conversations`)
- ✅ Browser voice console: AudioWorklet 16 kHz PCM capture, MediaSource MP3 playback
- ✅ Barge-in (VAD speech start cancels TTS + client playback), silence prompts + timeout, STT reconnect, TTS failure fallback to text
- ✅ Live-tested 2026-11-17: REST + streaming STT (EN/TA, language detected), REST + streaming TTS (~0.7 s to first audio), chat tool calling, multi-turn site-visit and doctor bookings
- ⬜ Live microphone call in the browser console (needs a human caller)
- ⬜ Phone channel (Twilio/Exotel media streams → same `VoiceSession`, 8 kHz μ-law)
- ✅ LLM token streaming → sentence-level TTS, TTS socket opened while the LLM thinks (measured: first audio ~0.85 s vs ~1.27 s before). `LLM_STREAMING=false` turns it off

## Phase 3 — Intelligence 🟡
- ✅ Context manager (business / customer / conversation), dynamic system prompts, grounding rules
- ✅ Tool registry: validation, timeouts, confirmation gate, audit, structured errors
- ✅ Guardrails: emergency (EN/TA/Tanglish/HI), human-request, repeated-failure escalation
- ✅ Human handoff records with context summary
- ✅ Post-call analyst agent (2026-11-27): sentiment, outcome, summary, key quotes and follow-ups for every ended text chat and Sarvam call. Validated tool output with self-correction, fact checks against tool runs and escalations, and an automatic follow-up when a person should call back (`ANALYSIS_AUTO_FOLLOW_UP`). Shown in Calls (column, filter, analysis card) and on the dashboard. ⬜ Bulk analysis of calls that ended before this shipped
- ✅ Optional local sentiment model (2026-12-01): ai4bharat/IndicBERTv2-alpha-SentimentClassification exported to ONNX, scoring each caller message (`SENTIMENT_PROVIDER=indicbert`, `docs/setup/SENTIMENT.md`). ⬜ Check its accuracy on real call transcripts (it was trained on product reviews)
- 🟡 RAG: BM25 keyword retrieval (tenant + agent scoped). ⬜ pgvector embeddings + hybrid search (needs embedding provider choice)
- ⬜ Caller verification (OTP) before sharing sensitive records
- ⬜ Admin-defined tools over external DB/REST connections

## Phase 4 — Industry modules 🟡
- ✅ Real estate: search, details, availability, pricing, lead capture, site visit booking, sales executive assignment
- ✅ Healthcare: doctor search, schedules, availability, book / cancel / reschedule, departments, staff transfer, emergency guard
- ✅ Custom: knowledge + leads + handoff with admin instructions
- ⬜ Hospitality (rooms, reservations, modifications, cancellation policy) — currently falls back to custom
- ⬜ Education, banking, e-commerce

## Phase 5 — Dashboard 🟡
- ✅ Dashboard KPIs, business onboarding, business profile, agent config (versioned), voice/languages/tools, knowledge upload/reindex/search test, integrations, calls list + transcript + tool history + escalations, business data views, add/edit form for properties
- ✅ Team management (add people, roles, deactivate with immediate lock-out, admin password reset), change password
- ✅ Follow-ups: lead and escalation workflow (status, assignee, notes, filters, search, CSV export)
- ✅ Agent test chat over HTTP (no microphone or WebSockets needed), config version history with restore, opening-hours editor
- ✅ Calls:
  - filters (status, channel, sentiment, dates), transcript search, CSV export with sentiment and outcome, load more;
  - an AI analysis card per call, with a Re-run button.
- ✅ Token usage per call (2026-12-03), from Sarvam's reported `usage`:
  - shown when a test chat ends (**End chat**) or a test call's transcript is saved;
  - on each call's page, split into replies and analysis;
  - as a Tokens column (and CSV field) in Calls.

  - on the dashboard, as an **LLM token usage** panel for the period;
  - with a cost in rupees when `LLM_PRICE_INPUT_INR_PER_MILLION` and `LLM_PRICE_OUTPUT_INR_PER_MILLION` are set (no prices are assumed).

  Voice calls show only the analysis tokens: Sarvam doesn't report the voice agent's own usage.
- ✅ Analytics: busiest hours and days in the business timezone, lead pipeline, outcomes. A caller sentiment panel links to the filtered Calls list.
- ✅ Website chat widget (`widget.js`, HTTP only, Shadow DOM) with embed snippet and preview page
- ✅ Email alerts to business admins on new leads and handoffs (any SMTP provider; off until configured)
- ✅ Post-call rating (CSAT, 2026-12-03): callers rate a chat 1–5 in the website widget, and testers rate a test chat when it ends. The dashboard's **Customer satisfaction** tile averages the ratings; each call's page shows its rating. It's never inferred from AI sentiment. ⬜ Voice calls can't be rated yet: Sarvam's hosted agent has no rating step.
- ✅ Nearby property search (2026-12-15): when the caller's area has nothing available, `search_properties` offers the closest projects with their distance. It also understands other spellings and Tamil area names, marks homes up to 10% over budget, and no longer offers sold-out projects. Areas are in the `localities` table. ⬜ Dashboard page to edit areas.
- ⬜ CRUD forms for properties/doctors in UI (API exists), recordings (consent-aware)

## Phase 6 — Production ⬜
- ✅ Backend test suite: 160 tests on 2026-12-09, three of them on the real IndicBERT model. Also Dockerfiles, compose and the nginx proxy (the leftover `/api/v1/voice/ws` location is removed).
- ✅ Codebase review: 10 findings fixed (emergency regex, PII on phone match, WS tickets, rollback safety, rate limiter, agent update checks, retrieval cache). See [REVIEW_FIXES.md](REVIEW_FIXES.md)
- ⬜ Run on PostgreSQL in CI, frontend tests, load test of concurrent voice sessions
- ✅ Idle sweeper (2026-12-09): chats nobody ended (tab closed, server restarted) are closed and analysed after `CONVERSATION_IDLE_MINUTES`; voice transcripts nobody saved are fetched from Sarvam. Ending is atomic, so nothing is analysed twice.
- ⬜ Redis-backed rate limiting, secrets manager, data-retention job, monitoring/metrics (Prometheus/OTel), deployment guide
