# Security model

## Secrets
- Every secret lives in `.env`, which is git-ignored, or in the deploy platform's secret store. None are in source code or the frontend bundle.
  - Secrets include `SARVAM_API_KEY`, `JWT_SECRET`, `ENCRYPTION_KEY` and database URLs.
- The Sarvam key is used **only by the backend**. The browser never sees it.
- Stored business-system credentials (Integrations) are encrypted with Fernet (`ENCRYPTION_KEY`). The API never returns them.
- If `ENCRYPTION_KEY` is missing outside `development`, the server refuses to store credentials.
- `MAPBOX_ACCESS_TOKEN` (optional) is used only by the backend. It travels in Mapbox's URL, so request URLs aren't logged. Mapbox receives place names and area positions, never caller details. See [MAPBOX.md](../deploy/MAPBOX.md).

## Authentication & roles
- Passwords are hashed with PBKDF2-SHA256. Sessions are HS256 JWTs signed with `JWT_SECRET`.
- The JWT carries `role` and `tid` (tenant id):
  - `platform_admin`: all tenants. It picks one with the `X-Tenant-ID` header.
  - `tenant_admin`: manages its own tenant.
  - `tenant_agent`: read access and the test console.
- A non-platform user who sends an `X-Tenant-ID` header for another tenant gets **403**.
- A **disabled business** (`tenants.is_active = false`) is locked out at once: its users' existing sessions get 403, its
  website widget stops working, and its Sarvam tool tokens are refused. Logins were already refused.
- **Sign-in throttling:** after 10 wrong passwords in 15 minutes for one email, or from one client address, sign-in
  answers 429 for the rest of that window. The count is per process.

### Voice and widget credentials
Voice runs on hosted Sarvam Voice Agents. Audio flows between the browser and Sarvam, so no voice WebSocket reaches this platform. (The in-house voice WebSocket and its tickets were removed on 2026-11-20.) **Login JWTs never go in a URL.**

| Credential | Issued by | Lifetime | Usable for |
|---|---|---|---|
| Sarvam tool token (`svt_…`) | `POST /api/v1/agents/{id}/sarvam/token` (tenant admin) | Until rotated or the link is disabled | `POST /sarvam/tools/{tool}` for that one agent. Shown once; only its SHA-256 is stored. Tenant and agent come from the token, never from the body or the model. |
| Widget token (`kind=widget`) | `POST /api/v1/public/agents/{id}/session` (agents with `public_widget_enabled`) | 15 min | That agent's public chat and widget **Call** routes only |
| Login JWT | `POST /auth/login` | `JWT_EXPIRE_MINUTES` | REST API. The dashboard's test call sends it in a header (`customHeaders`), never in the URL. |

- **Rejected by the REST API:** widget tokens get 401.
- **Server-side only:** the Sarvam Voice Agents key (`SARVAM_AGENTS_API_KEY`). The session route adds it before forwarding to Sarvam, so the browser never sees it.
- **Read-only on voice:** only an agent's **read-only** tools run over the tool webhook. Writes (bookings, leads, transfers) are refused until the caller's own "yes" can be verified on that channel.

## Tenant isolation
- Every business table has `tenant_id`. Every query filters by the tenant from the token, never from the request body.
- Tools get `tenant_id` and `agent_id` from the `ToolContext` built by the server. The LLM can't supply or override them.
- An agent can only call tools enabled for it **and** offered by its industry. Others return `denied`.
- Knowledge retrieval is scoped to the tenant, plus the agent or shared documents.
- The post-call analyst loads evidence (transcript, tool runs, escalations) only through the conversation's own `tenant_id`, and its re-run and read routes are tenant-scoped.
- Isolation is tested in:
  - `tests/test_tenant_isolation.py`: the API, tools, retrieval and widget tokens;
  - `test_sarvam_agents.py`: tool tokens, links and transcripts;
  - `test_analysis.py`: analyses, the sentiment filter and analytics.

## Caller data & personal information
- **A phone number is identification, not verification.** `identify_customer` links the call to a customer record but returns no stored personal data: no name, appointments or enquiries. The prompt marks the caller as "NOT verified".
- Cancelling or rescheduling checks the phone number against the booking itself.
- Bookings, cancellations and reschedules need the **caller's** explicit yes:
  - The model can't confirm and execute in the same turn.
  - A question such as "can you confirm…?" doesn't count as a yes.
- Planned: OTP verification before sharing any stored record.

## Post-call analysis
- **What leaves the server:** the analyst sends the conversation's transcript, tool names and escalation summaries to the Sarvam LLM. This is the same provider that handles the chat, and it uses `SARVAM_API_KEY`.
- **Local sentiment:** with `SENTIMENT_PROVIDER=indicbert`, caller messages are scored on the server itself (ONNX Runtime). Nothing is sent anywhere for sentiment.
- **Personal data:**
  - The analyst is told to leave phone numbers and personal details out of summaries and follow-ups. That is an instruction to the model, not a filter.
  - Key quotes are kept only if they appear in the caller's own words. Everything is stored in the business's own tenant.
- **Only writes:**
  - its own analysis row;
  - the conversation's summary and `resolved` flag;
  - at most **one** `follow_up` escalation per conversation, internal to the business's queue. Turn this off with `ANALYSIS_AUTO_FOLLOW_UP=false`.

  It never contacts the caller or changes bookings.
- **Re-runs** are audited (`analysis.rerun` in `audit_logs`).

## Caller ratings
- A rating is a number from 1 to 5 stored on the conversation (`satisfaction`). No free text is collected.
- The public route takes tenant and agent from the widget token and accepts only that agent's widget chats. Dashboard ratings are tenant-scoped and audited.

## Token usage records
- `llm_usage` stores only token counts, the model name and the purpose (`reply` or `analysis`) for each LLM request. It stores no prompts, replies or caller data.
- Rows carry the conversation's `tenant_id` and are read only through tenant-scoped routes: the call page, the Calls list, the dashboard overview and the end-of-chat response. They are never returned on the public widget routes.

## Emergency handling (healthcare)
- A deterministic, word-bounded regex runs **before** the LLM (English, Tamil, Tanglish, Hindi).
- When it matches:
  - The caller is told to call 108.
  - A `critical` escalation is created.
  - No LLM call is made.

## Abuse controls
- Each client IP gets a fixed per-minute rate limit (`RATE_LIMIT_PER_MINUTE`).
  - Behind nginx the real IP comes from `X-Forwarded-For`, which uvicorn trusts via `--forwarded-allow-ips`.
  - Backend port 8000 is bound to localhost in compose.
  - For multi-replica deploys, use Redis or a gateway limiter.
- Tool calls have a timeout (`tool_timeout_seconds`), are validated with Pydantic, and are written to the audit table (`tool_executions`).
- Admin changes are written to `audit_logs`.
- **Business database / API "Test connection"** runs from the server to an address the business admin types. In
  production it refuses the server itself (loopback, link-local such as the cloud metadata service `169.254.169.254`,
  unspecified and reserved addresses) and private networks. REST tests don't follow redirects. Self-hosted installs
  whose business databases are on an internal network can set `ALLOW_PRIVATE_INTEGRATION_HOSTS=true`; the server
  itself and link-local addresses stay refused.

## Reporting
Report security problems privately to the maintainers. Don't open a public issue.
