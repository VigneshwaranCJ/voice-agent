# Architecture — Multi-Industry AI Customer Care Voice Platform

**Status:**
- **Foundation, industry modules, dashboard, voice and post-call analysis are implemented.** See [ROADMAP.md](../ROADMAP.md).
- **Voice changed on 2026-11-20.** The platform's own STT → LLM → TTS pipeline was removed: the browser WebSocket, `VoiceSession`, Sarvam streaming STT/TTS, voice profiles, the Voice page and avatars. Voice calls now run only on hosted **Sarvam Voice Agents**, which call this platform's tools over HTTPS; see [SARVAM_VOICE.md](../deploy/SARVAM_VOICE.md).
- **The platform's own engine** (guardrails → context → LLM ⇄ tools) runs text chat and the website widget.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Voice | Hosted Sarvam Voice Agents; browser ⇄ Sarvam audio via Sarvam's Web SDK | Sarvam handles speech, barge-in and playback. Every request to this platform is short HTTPS, which works on hosts without WebSockets (Catalyst AppSail). |
| Voice tools | Sarvam calls `POST /sarvam/tools/{tool}` with a per-agent hashed token | Tenant and agent come from the token. Only read-only tools run until the caller's own "yes" can be verified on voice. |
| Text channels | Dashboard test chat and website widget on the platform's engine | Full control: guardrails, tool confirmation gate, tenant context |
| Channels | Browser voice (dashboard + widget) and text now; phone later | |
| Languages | Tamil (`ta-IN`) + English (`en-IN`) by default; any Sarvam language per agent | The reply language follows the caller (script detection for typed text) |
| LLM | Sarvam `sarvam-105b-conversations` (chat completions, function calling) behind a swappable provider (`app/llm/`) | |
| Post-call analysis | An analyst agent on the same LLM; optional local IndicBERT (ONNX) for sentiment | Structured findings with fact checks; sentiment can stay on the server |
| DB | PostgreSQL in production (Docker, Supabase); SQLite for local dev, tests and single-process hosts | Same SQLAlchemy models, portable types |
| Retrieval | Keyword (BM25) over tenant-scoped chunks; pgvector embeddings later | Needs an embedding-provider decision |
| Session state | Redis when `REDIS_URL` is set, in-process otherwise | |

## Sarvam APIs used

| Purpose | Endpoint | Auth |
|---|---|---|
| LLM (text chat, widget, post-call analyst) | `POST https://api.sarvam.ai/v1/chat/completions` with `tools` | `SARVAM_API_KEY` (`api-subscription-key`) |
| Voice call signed URL | `GET {SARVAM_AGENTS_BASE_URL}orgs/{org}/workspaces/{ws}/apps/{app}/url` (via our session route) | `SARVAM_AGENTS_API_KEY` (`X-API-Key`) |
| Call transcripts | `GET {SARVAM_AGENTS_ANALYTICS_URL}/{org}/{ws}/{app}/transcripts/{interaction_id}` | `SARVAM_AGENTS_API_KEY` |
| Connection check | Sarvam Python SDK `AsyncSamvaadAgent` (headless ~10 s call) | `SARVAM_AGENTS_API_KEY` |
| Tool calls (inbound) | Sarvam → `POST /api/v1/sarvam/tools/{tool}` | Per-agent tool token (Bearer) |

## Component view

```
Dashboard / website widget (React)
  │  text: POST /agents/{id}/chat, /public/chat ──▶ AgentEngine (app/orchestration/engine.py)
  │                                                   ├─ Guardrails (emergency, human request, distress)
  │                                                   ├─ ContextManager (business + customer + conversation)
  │                                                   ├─ LLM provider (Sarvam chat, tool calling)
  │                                                   └─ ToolRegistry (tenant-scoped, validated, timed out, audited)
  │
  │  voice: GET signed URL via /sarvam/runtime/... ──▶ (adds X-API-Key) ──▶ Sarvam app-runtime
  └──── audio WebSocket, browser ⇄ Sarvam directly ────────────────────────▶ Sarvam Voice Agent
                                                                                 │ POST /sarvam/tools/{tool}
                                                        ToolRegistry (read-only) ◀┘
  conversation ends (text) / transcript saved (voice: Sarvam Analytics API)
                                                     └─▶ Post-call analyst (app/analysis/agent.py)
                                                           ├─ LLM: summary, outcome, quotes, follow-ups
                                                           └─ optional IndicBERT ONNX: sentiment (app/analysis/sentiment.py)
```

### Shared engine vs. industry modules

The engine has **no industry logic**. Each industry is an `IndustryModule` (`app/industries/<name>/`) that contributes:
- its own tables (`properties`, `sales_executives`, `departments`, `doctors`, `doctor_slots`, …), all with `tenant_id`;
- tools (`search_properties`, `book_appointment`, …) registered into the `ToolRegistry`;
- default instructions and guardrail hooks (e.g. healthcare emergency rules).

An agent selects which tools are enabled (`agent_configurations.enabled_tools`). A *custom* industry uses only common tools (knowledge search, lead capture, human handoff) plus admin-written instructions; external REST/DB tools are Phase 3/4.

### Context management

`ContextManager.build()` assembles only what the current turn needs:
1. **Business context** — business profile (hours, locations, contact), active agent config, top-k knowledge chunks for the latest user utterance.
2. **Customer context** — only after identification (`identify_customer` tool by phone match). A phone number is **not** verification, so no stored PII (name, appointments, enquiries) is returned to the model or put in the prompt — only "unverified caller" plus record counts. Sensitive actions re-check the phone against the booking itself. OTP verification is on the roadmap.
3. **Conversation context** — Redis/in-memory session state: message history (trimmed), collected slots, detected language (from STT, or from script for typed text).

Structured facts (availability, pricing, schedules) are *never* put in the prompt wholesale; the LLM must call tools. The system prompt forbids inventing them.

### Post-call analyst agent

`app/analysis/agent.py` runs after a conversation ends: from `end_conversation` (text chat, widget) and from `save_transcript` (Sarvam calls). It can also be re-run with `POST /conversations/{id}/analysis`.

1. **Evidence.** It loads the transcript, tool runs, escalations and call record, all filtered by the conversation's `tenant_id`.
2. **Reason.** The LLM must hand in its findings by calling `submit_analysis`, a tool whose parameters are the `AnalysisIn` Pydantic schema.
3. **Self-correct.** A missing or invalid submission goes back to the model with the validation errors. It gets up to 3 attempts.
4. **Verify.** Recorded facts override the model. Quotes not found in the caller's words are dropped. "booked" needs a successful booking tool run, and "lead_captured" a successful write tool. Escalated conversations stay escalated. Each correction is listed in `checks`.
5. **Act.** It saves one `conversation_analyses` row per conversation and replaces the conversation's summary. It sets `resolved` if nothing else did. If a person should follow up and nothing is open, it opens a `follow_up` escalation, once per conversation.

With `SENTIMENT_PROVIDER=indicbert`, a local classifier owns the sentiment label, score and trend. It is ai4bharat/IndicBERTv2-alpha-SentimentClassification, run with ONNX Runtime (`app/analysis/sentiment.py`). It scores each caller message and combines the scores; the LLM's view is kept as a note. If the classifier can't run, the LLM's sentiment is used. See `docs/setup/SENTIMENT.md`.

It never raises for model trouble. The row's `status` (`done`, `failed`, `not_configured`, `skipped`) says what happened. It is industry-agnostic: it reads tool registry flags, never industry tables.

### Tenant isolation

- Every tenant-owned row carries `tenant_id`; all repository/tool queries filter by it (`ToolContext.tenant_id` is fixed by the session, never by LLM arguments).
- JWT carries `tenant_id` and `role`. Roles: `platform_admin` (cross-tenant, must pass `X-Tenant-ID`), `tenant_admin`, `tenant_agent` (read-only operations).
- Knowledge retrieval is tenant + agent scoped.
- Tests in `backend/tests/test_tenant_isolation.py` assert cross-tenant access is refused.

### Conversation lifecycle

**Text** (dashboard test chat, website widget):
1. `start_conversation` creates the `conversation` and the in-memory or Redis state, and records the greeting.
2. Each turn runs through the AgentEngine:
   1. Guardrails first. Emergency and human-request patterns escalate without calling the LLM.
   2. Context.
   3. The LLM ⇄ tools loop: up to `MAX_TOOL_ROUNDS` (4) rounds, `LLM_TIMEOUT_SECONDS` (20 s) per LLM call.
   4. The reply.
3. Escalations (human request, emergency, distress, repeated failure) write an `escalation_records` row with a summary.
4. `end_conversation` sets the status (`completed`, `escalated` or `abandoned`), then runs the post-call analyst.
5. **Nobody ended it?** The idle sweeper (`app/orchestration/idle.py`, every 5 minutes, first run a minute after startup) handles chats that went quiet for `CONVERSATION_IDLE_MINUTES` (default 30), for example when a visitor closed the tab:
   - If the live state still exists, it ends the chat normally.
   - If the state was lost (a restart, or a Redis expiry), it rebuilds the outcome from the stored messages and escalations.
   - The analyst then runs either way.
   - Voice calls whose transcript was never saved get it fetched from Sarvam. With still none after 24 hours, they're closed as abandoned (`end_reason = no_transcript`).
   - Ending is claimed atomically (`status = active AND ended_at IS NULL`), so a double click or two servers can't end and analyse a conversation twice.

**Voice** (Sarvam Voice Agents):
1. The browser asks the session route for a signed URL. The route adds `SARVAM_AGENTS_API_KEY` server-side.
2. The browser then talks to Sarvam directly.
3. During the call, Sarvam calls the tool webhook. Runs with the same `X-Interaction-Id` are grouped into one `conversation` + `call_session` (`call_sessions.external_ref`).
4. After the call, `save_transcript` fetches the transcript from Sarvam's Analytics API, stores it under Calls, then runs the post-call analyst. If Sarvam hasn't finished the transcript, nothing is stored and the caller retries.

**Failure handling:**
- **Tool failures and timeouts** go back to the LLM as structured errors, so it apologises instead of inventing.
- **LLM failure** gives a polite fallback line. A second failure in a row escalates.
- **Sarvam errors** are mapped to clear messages; 401, 402 and 403 are never retried.
- **The analyst** records failures in its row and never fails the call.

### Security

- Passwords: PBKDF2-SHA256 (600k iterations). JWT HS256 with `JWT_SECRET`.
- Credentials for business DB connections are Fernet-encrypted (`ENCRYPTION_KEY`) and never returned by the API.
- Per-IP rate limiting middleware; request validation via Pydantic; audit log for admin writes and tool executions.
- Bookings/cancellations require explicit caller confirmation (`requires_confirmation` tools). The Sarvam voice channel refuses write tools for now.
- Sarvam tool tokens are stored as SHA-256 hashes only. Login JWTs never go in a URL.
- Call recording is off by default and requires per-agent consent setting (Phase 5).

See [SECURITY.md](../security/SECURITY.md).

## Data model

Core tables: `tenants, users, roles, business_profiles, agents, agent_configurations, sarvam_agent_links, supported_languages, database_connections, tool_definitions, knowledge_documents, knowledge_chunks, customers, conversations, conversation_messages, conversation_analyses, llm_usage, call_sessions, tool_executions, appointments, leads, escalation_records, analytics_events, audit_logs`.

Removed with the in-house voice pipeline: `voice_profiles` (migration 0003) and `call_events` (0005). `conversation_analyses` was added in 0006, and its `sentiment_source` column in 0007. `llm_usage` (0008) holds one row of reported tokens per LLM request made for a conversation, either a reply or the analysis. The engine and the analyst add these rows with their final commit, so a tool's rollback can't drop them. The call page, the Calls list and the dashboard total these rows; with `LLM_PRICE_*` set, they also price them in rupees (computed when read, never stored). `conversations.satisfaction` holds the caller's own 1–5 rating from the test chat or the website widget; it is never filled in from sentiment.

Industry tables: `properties, sales_executives, localities` (real estate), `departments, doctors, doctor_slots` (healthcare). Site visits and doctor bookings both go to the shared `appointments` table.

**Nearby property search.** `localities` (migration 0009) lists the areas callers name, per business, with a position and other spellings (including Tamil). It covers areas where the business has no projects. When `search_properties` finds nothing available in the caller's area, it returns the closest available projects within 10 km under `nearby`. The distances are by road, measured once from OpenStreetMap and shipped in `data/road_km_tn.json`, so it works without a map service. With `MAPBOX_ACCESS_TOKEN` set, a town or address that isn't in the table is looked up on Mapbox during the search, and driving times are added; nothing from Mapbox is stored ([MAPBOX.md](../deploy/MAPBOX.md)). For an area a business added or moved itself, the distance is estimated as the straight line × 1.35. Without Mapbox, an area that isn't in the table is never guessed. The code is in `app/industries/real_estate/places.py`; the starter list is `data/areas_tn.json`, and `scripts/build_road_distances.py` makes the distances (both files © OpenStreetMap contributors, ODbL).

Migrations: Alembic in `backend/migrations`.
