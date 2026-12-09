# Codebase review — fixes (2026-11-17)

A full review of the codebase found 10 problems. All 10 are fixed, and each has a regression test in
`backend/tests/test_review_fixes.py` unless noted otherwise.

| # | Severity | Problem | Fix | Where |
|---|---|---|---|---|
| 1 | High | The emergency regex had no word boundaries: "benefits" matched `fits`, so ordinary questions were treated as emergencies and escalated. | English and Tanglish patterns are now word-bounded. Prefix matches are explicit (`suicid\w*`, `mayakk\w*`). Tamil and Devanagari patterns stay unbounded because `\b` is unreliable with combining marks. | `app/industries/healthcare/module.py` |
| 2 | High | `identify_customer` returned the stored name, upcoming appointments and past enquiries to anyone who said a phone number. Anyone could read another person's data. | Returns only `is_new_customer`, `verified: false` and record counts. The system prompt says "NOT verified" and never contains stored personal data. The `collected` name comes only from what the caller said in this call. | `app/tools/common.py`, `app/context/manager.py` |
| 3 | High | When a tool failed, `rollback()` also discarded the caller's message, which had not been committed yet. Transcripts lost lines. | The engine commits the user message before any tool runs. | `app/orchestration/engine.py` |
| 4 | Medium | A timed-out tool left partial, uncommitted writes in the session, and the audit commit in `finally` could then persist them. | Roll back on `TimeoutError`, as already done for other exceptions. | `app/tools/registry.py` |
| 5 | High | The dashboard opened the voice WebSocket with the user's long-lived login token in the URL, where proxies and access logs record it. Any JWT for the tenant was accepted. | New `POST /api/v1/agents/{id}/voice-ticket` issues a **1-minute ticket bound to one agent**. The WebSocket accepts only widget tokens and voice tickets, never login JWTs. Tickets are refused by the REST API. The frontend fetches a ticket for each call. | `app/api/voice.py`, `app/core/deps.py`, `frontend/src/services/api.ts`, `VoiceConsole.tsx` |
| 6 | Medium | Behind nginx every client shared the proxy's IP, and so one rate-limit bucket. The per-IP dict also grew without limit. | The limiter keeps only the current minute's counts. uvicorn runs with `--forwarded-allow-ips`. Compose binds backend port 8000 to `127.0.0.1`, so the real client IP comes through nginx. nginx sets `X-Forwarded-For` on the WebSocket route too. | `app/core/ratelimit.py`, `backend.Dockerfile`, `docker-compose.yml`, `nginx.conf` |
| 7 | Medium | A question containing a "yes" word ("can you **confirm** the time?", "is that **right**?") counted as the caller agreeing, which allowed a booking. | `caller_affirmed` rejects questions: a `?`, a leading question word, or Tamil, Tanglish or Hindi question words. | `app/tools/registry.py` |
| 8 | Medium | `PUT /agents/{id}` accepted any `voice_profile_id`, including another tenant's. | The tenant ownership check is shared with create (`_check_voice_profile`). | `app/api/agents.py` |
| 9 | Medium | Changing an agent's industry kept the previous industry's tools enabled. | An industry change with no new config creates a config version with the new industry's default tools. The engine also only exposes tools that the agent's industry offers. | `app/api/agents.py`, `app/orchestration/engine.py` |
| 10 | Low/Perf | Every turn loaded all of a tenant's knowledge chunks and rebuilt BM25 from scratch. | A per-scope BM25 index is cached in memory: up to 256 scopes, least-recently-used evicted. One aggregate query checks whether it is stale (chunk count, document count, latest document update). Ingest always bumps `updated_at`. | `app/knowledge/retrieval.py`, `app/knowledge/ingest.py` |

Updated tests:
- `test_customer_context_across_calls` now checks that no personal data leaks. It used to check that the data was returned.
- `test_voice_ticket_replaces_jwt_on_websocket` covered finding 5.

> **Since then (2026-11-20):** the in-house voice pipeline was removed, and voice now runs on hosted Sarvam Voice Agents. Findings 5 and 8 concerned that removed code:
> - Finding 5: the voice WebSocket and its tickets. Its test was removed with the code.
> - Finding 8: `voice_profile_id`.
>
> Their principles still hold:
> - **No login JWT in a URL.** The dashboard's Sarvam test call sends the login in a header. Widget routes use the 15-minute widget token.
> - **Credentials are bound to one agent.** Sarvam tool tokens are per agent and stored hashed.
>
> See [SECURITY.md](security/SECURITY.md).

# Audit 2 — fixes (2026-12-09)

A second full read of the backend and dashboard found 12 problems. All are fixed, with regression tests in
`backend/tests/test_audit_fixes.py`.

| # | Severity | Problem | Fix | Where |
|---|---|---|---|---|
| 1 | High | "Test connection" for a business database or API connected to any address a business admin typed, from our server: the cloud metadata service, localhost-only ports, internal services (SSRF). | In production, hosts are resolved first; loopback, link-local, reserved and private addresses are refused. REST tests don't follow redirects. `ALLOW_PRIVATE_INTEGRATION_HOSTS` allows private networks for self-hosted installs. | `app/integrations/connections.py`, `app/core/config.py` |
| 2 | High | A disabled business was only refused at login: existing sessions (12 h), its website widget and its Sarvam tool tokens kept working. | `tenant_active` is checked on every dashboard request, widget session and widget call, and on the tool webhook. | `app/core/deps.py`, `app/api/chat.py`, `app/api/sarvam_agents.py` |
| 3 | Medium | No limit on wrong passwords beyond the general rate limit (about 170,000 guesses a day from one address). | 10 failures in 15 minutes per email, or per client address, gives 429 until the window passes. | `app/api/auth.py` |
| 4 | Medium | The post-call analyst raised on database errors, so ending a chat or saving a transcript could fail with 500 after the conversation was already saved. | `analyse_conversation` catches everything, rolls back, logs and returns `None`. | `app/analysis/agent.py` |
| 5 | Medium | Two Sarvam tool calls of the same call arriving together both tried to create the call's conversation; the second got a 500. | The insert is flushed first; on a duplicate key it rolls back, reloads the link and uses the existing conversation. | `app/api/sarvam_agents.py` |
| 6 | Medium | `reschedule_appointment` didn't lock the new slot, so two callers could take it at once (booking already locked it). | `with_for_update()` on the new slot. | `app/industries/healthcare/tools.py` |
| 7 | Medium | Cancel and reschedule found the caller's earliest `booked` appointment, including past ones. | Only upcoming appointments are found. | `app/industries/healthcare/tools.py` |
| 8 | Medium | A transfer tool called twice in one call opened (and emailed) two escalations. `transfer_to_hospital_staff` took any reason string. | An open escalation with the same reason in the same conversation is reused. Both transfer tools accept only the known reasons; distress is high priority in both. | `app/tools/common.py`, `app/industries/healthcare/tools.py` |
| 9 | Medium | `assign_sales_executive` let the model reassign any lead of the business by id; property tools returned unpublished properties by id or name. | Only a lead from this conversation can be reassigned; property lookups only see published properties, like search. | `app/industries/real_estate/tools.py` |
| 10 | Medium | Slot generation with `end_hour=24` created no slots (`24 % 24 = 0`); running it twice duplicated every slot; an unknown timezone gave 500; `end_hour <= start_hour` silently did nothing. | Times are offsets from midnight; existing start times are skipped; both inputs are validated (422). | `app/api/business_data.py` |
| 11 | Low | Dashboard: after switching business, a slower reply for the previous business could overwrite the new one's data on screen. | `useApi` only applies the latest request's result. | `frontend/src/hooks/useApi.ts` |
| 12 | Low | `analytics/overview?days=0` or negative was accepted; a property's `price_max` could be below `price_min`. | Validated (422). | `app/api/conversations.py`, `app/api/business_data.py` |

Found but left as they are:
- **Live chat state in memory on multi-instance hosts.** AppSail can run up to 5 instances; without `REDIS_URL` a widget
  chat that lands on another instance starts a new conversation. Set `REDIS_URL` (Upstash works). The idle sweeper
  still closes and analyses what's left behind.
- **Widget call transcripts by interaction id.** A website visitor can ask the server to fetch a transcript for any
  interaction id of that agent's Sarvam app. The transcript goes only to the business's dashboard, never back to the
  visitor; unknown ids stay pending and are closed as abandoned after a day.
- **Frontend lint warnings** (oxlint: `set-state-in-effect`, fast-refresh exports). Style only; no behaviour change.

## Remaining limitations (by design, tracked in the roadmap)
- **Caller verification.** Being recognised by phone number is not verification. Cancelling or rescheduling still needs the phone number on the booking. Anything more sensitive needs OTP (roadmap, Phase 3).
- **Multi-instance deploys.** The rate limiter and the retrieval cache live in each process. Use Redis, or a gateway rate limit, when running more than one backend replica.
- **IndicBERT sentiment thresholds.** They were set from probe sentences, not real calls, and romanised Tamil (Tanglish) is unreliable. See [SENTIMENT.md](setup/SENTIMENT.md).
- **`FORWARDED_ALLOW_IPS="*"`** in compose is safe only because port 8000 is not published publicly. If you expose the backend directly, set it to your proxy's IP instead.
