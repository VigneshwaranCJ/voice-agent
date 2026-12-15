# API reference

The base path is `/api/v1`. All endpoints except `auth/login`, `public/*` and `/health` need a token:

```
Authorization: Bearer <jwt>
```

A platform admin picks a tenant by adding:

```
X-Tenant-ID: <tenant_id>
```

Interactive docs are at `/docs` (FastAPI OpenAPI). They are turned off when `ENVIRONMENT` isn't `development`.

## Auth
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/login` | `{email, password}` → `{access_token, user}` |
| GET | `/auth/me` | Current user |
| POST | `/auth/change-password` | `{current_password, new_password}` (12+ chars). Own account only. |

## Team (`/users`)
Scope comes from the principal: the selected business's users, or platform admins when none is selected.
| Method | Path | Notes |
|---|---|---|
| GET | `/users` | Anyone in the scope (to pick assignees) |
| POST | `/users` | Admins. `{email, full_name, role, password}`; business roles `tenant_admin` / `tenant_agent` |
| PATCH | `/users/{id}` | Admins. `{full_name?, role?, is_active?}`. Deactivation locks the user out immediately. |
| POST | `/users/{id}/reset-password` | Admins, for someone else. `{new_password}` |

## Email alerts
| Method | Path | Notes |
|---|---|---|
| GET | `/notifications/email` | Admins. `{configured, recipients}` (the business's active admins) |
| POST | `/notifications/email/test` | Admins. Sends a test to yourself; 503 when SMTP isn't configured |

## Tenants & business
| Method | Path | Role |
|---|---|---|
| GET | `/industries` | any |
| GET / POST | `/tenants` | GET: any. POST: platform admin. |
| GET / PUT | `/business-profile` | PUT: tenant admin |

## Agents
| Method | Path | Notes |
|---|---|---|
| GET | `/agents/tools/catalog` | All tools, with their JSON schemas |
| GET / POST | `/agents` | Tools are checked against the agent's industry. |
| GET / PUT | `/agents/{id}` | Changing `industry` without sending `config` resets tools to that industry's defaults. |
| PUT | `/agents/{id}/config` | Creates a new config version |
| GET | `/agents/{id}/config/history` | Earlier config versions |
| POST | `/agents/{id}/chat` | Text test console. Body: `{text, conversation_id?, language?}`. Returns 503 if no Sarvam key is set. |
| POST | `/conversations/{id}/end` | Ends a text-console conversation and runs the post-call analyst (see [Calls & analytics](#calls--analytics)). Returns `{ok, usage}`, where `usage` is the call's [token usage](#token-usage). Ending an already-ended conversation returns `already_ended: true` and the same usage |
| POST | `/conversations/{id}/rating` | `{score}` 1–5: the caller's post-call rating (e.g. after a test chat). Rating again replaces it. Saved as the conversation's `satisfaction`; audited as `rating` |

## Knowledge
| Method | Path | Notes |
|---|---|---|
| GET | `/knowledge/documents` | |
| POST | `/knowledge/documents/upload` | Multipart upload: PDF, DOCX, TXT, MD or CSV, up to 16 MB |
| POST | `/knowledge/documents/text` | Add an FAQ or policy as plain text |
| POST | `/knowledge/documents/{id}/reindex` | |
| DELETE | `/knowledge/documents/{id}` | |
| GET | `/knowledge/search?q=` | Test retrieval |

## Business data
| Method | Path | Notes |
|---|---|---|
| GET / POST | `/data/properties` | Adding needs a business admin. `status` is `available`, `sold_out` or `upcoming`; prices are in rupees. Audited |
| PUT | `/data/properties/{id}` | Replaces every field, so send the whole property. Business admins only. Audited |
| GET | `/data/sales-executives` | |
| GET | `/data/departments` | |
| GET / POST | `/data/doctors` | |
| POST | `/data/doctors/{id}/slots/generate` | |

## Integrations
| Method | Path | Notes |
|---|---|---|
| GET / POST | `/integrations/connections` | Credentials are encrypted and never returned |
| POST | `/integrations/connections/{id}/test` | Opens a real connection: PostgreSQL, MySQL or REST |
| DELETE | `/integrations/connections/{id}` | |

## Calls & analytics
| Method | Path | Notes |
|---|---|---|
| GET | `/conversations` | Filters: `status`, `channel`, `language`, `agent_id`, `date_from`, `date_to`, `q` (searches summaries and transcripts), `sentiment` (`positive`, `neutral`, `negative`, `mixed`); `limit` ≤ 500, `offset`. Analysed rows include `sentiment`, `sentiment_score`, `outcome`, `needs_human`. Every row has `total_tokens` (`null` when no token counts were reported) and `satisfaction` (the caller's 1–5 rating, `null` until rated) |
| GET | `/conversations/{id}` | Transcript, tool history, escalations, `analysis` (the post-call analyst's findings, or `null`) and `usage` ([token usage](#token-usage)) |
| POST | `/conversations/{id}/analysis` | Runs the post-call analyst again on an ended conversation (409 while active). Any role in the business, staff included. Returns the analysis; `status` is `done`, `failed`, `not_configured` or `skipped`. Never opens a second follow-up for the same conversation |
| GET | `/escalations`, `/leads`, `/appointments` | Leads and escalations include `assigned_to` and `notes`. Follow-ups the analyst opened have reason `follow_up` and `context.source = "post_call_analysis"` |
| PATCH | `/leads/{id}` | `{status?, assigned_to?, notes?}`; `assigned_to: null` unassigns |
| PATCH | `/escalations/{id}` | `{status?, assigned_to?, notes?}`; assigning an open escalation marks it `assigned` |
| GET | `/analytics/overview` | KPIs; `daily` and `hours` are in the business's timezone; `leads`, `escalations` by status; `customer_satisfaction` (average caller rating, 1–5, or `null`) and `satisfaction_ratings` (how many were rated); `sentiment` (`analysed`, `by_label`, `average_score`, `needs_human`); `usage`: [token usage](#token-usage) of the period's conversations, plus `conversations` (how many used the LLM) and `daily` (`[{date, tokens}]`, reported tokens per day in the business's timezone) |

### The `analysis` object
| Field | Meaning |
|---|---|
| `status` | `done` (findings below), `failed` (`error` says why), `not_configured` (no `SARVAM_API_KEY`), `skipped` (the caller said nothing) |
| `sentiment`, `sentiment_score`, `sentiment_trend` | `positive` / `neutral` / `negative` / `mixed`; −1 to 1; `improving` / `steady` / `worsening` |
| `sentiment_source` | Who judged sentiment: the LLM's model name, or `IndicBERTv2-alpha-SentimentClassification` when `SENTIMENT_PROVIDER=indicbert` |
| `outcome`, `resolved` | `resolved`, `booked`, `lead_captured`, `information_only`, `escalated`, `unresolved` or `abandoned`; whether the caller's main need was met |
| `summary`, `topics`, `emotions` | For the team, in English |
| `key_quotes` | The caller's own words, checked against the transcript |
| `follow_ups`, `needs_human`, `escalation_id` | Next steps (`{action, priority}`); whether a person should call back; the follow-up the analyst opened, if any |
| `agent_issues` | Where the AI agent fell short |
| `checks` | Corrections the fact checks made, and notes (e.g. IndicBERT and the LLM disagreed, or IndicBERT couldn't run) |
| `attempts`, `model`, `error`, `updated_at` | How many LLM tries it took; the LLM used; the failure reason; when it last ran |

### Token usage
Tokens of every LLM request this platform made for a conversation: the agent's replies (`reply`) and the post-call analyst (`analysis`, including retries and re-runs). They come from the provider's `usage` field (Sarvam reports them). One row per request is stored in `llm_usage`.

```json
{"requests": 2, "unreported": 0, "prompt_tokens": 3156, "completion_tokens": 218, "total_tokens": 3374,
 "reasoning_tokens": 0, "cached_tokens": 0,
 "by_purpose": {"reply": {"requests": 1, "total_tokens": 2079, "...": "same fields"},
                "analysis": {"requests": 1, "total_tokens": 1295, "...": "same fields"}},
 "models": ["sarvam-105b-conversations"],
 "cost_inr": 0.0312, "pricing": {"currency": "INR", "input_per_million": 8.0, "output_per_million": 24.0}}
```

- **Missing counts:** a token field is `null`, not `0`, when no request reported it. `unreported` counts the requests that gave no numbers.
- **Cost:** `cost_inr` (overall and per purpose) is prompt tokens × input price + completion tokens × output price, using `LLM_PRICE_INPUT_INR_PER_MILLION` and `LLM_PRICE_OUTPUT_INR_PER_MILLION`. It is `null`, and `pricing` is `null`, when those aren't both set; it is also `null` when no counts were reported. The prices in the example are placeholders: set yours from your Sarvam plan.
- **Guardrail turns** (e.g. an emergency) make no LLM request.
- **Voice calls:** the Sarvam Voice Agent runs its own model inside Sarvam, and **Sarvam doesn't report that usage**. Voice calls show only the analysis.

## Public widget
| Method | Path | Notes |
|---|---|---|
| POST | `/public/agents/{id}/session` | Returns a 15-min widget token plus the agent's greeting. Only for agents with `public_widget_enabled`. |
| POST | `/public/chat` | `{text, conversation_id?, token}`; the widget token may instead go in `Authorization: Bearer`. Any Content-Type (the widget sends `text/plain` so browsers skip the CORS preflight, which Catalyst AppSail's gateway drops). Any origin, no cookies. |
| POST | `/public/chat/{conversation_id}/end` | `{token}` (or the header). Ends the widget chat; the post-call analyst then runs on it |
| POST | `/public/chat/{conversation_id}/rating` | `{token, score}` (score 1–5). The visitor rates their widget chat. Only a `widget` conversation of the token's own agent; others get 404 |
| GET | `/public/sarvam/{agent_id}/{widget_token}/orgs/{org}/workspaces/{ws}/apps/{app}/url` | The widget's **Call** button (Sarvam browser SDK `baseUrl`). Token in the path so no custom header (no preflight). Only for this agent, with the public widget on and an enabled Sarvam link; returns Sarvam's `{url, reference_id}`. |

The session response includes `voice: {org_id, workspace_id, app_id}` when the agent can take Sarvam calls (link enabled and `SARVAM_AGENTS_API_KEY` set), else `null`; the widget shows **Call** only then and loads `/sarvam-voice.js` (built by `vite.voice.config.ts`).

Embed: `<script src="https://YOUR-DASHBOARD/widget.js" data-agent="AGENT_ID" async></script>` (optional `data-color`, `data-title`, `data-position="left"`). Preview: `/widget-demo.html?agent=AGENT_ID`.

## Voice calls: hosted Sarvam Voice Agents
Voice runs only on Sarvam Voice Agents: Sarvam handles speech, the LLM and the voice, and calls our tools over HTTPS,
so no WebSocket passes through our host. (The platform's own STT → LLM → TTS pipeline and `/voice/ws` were removed.)
| Method | Path | Notes |
|---|---|---|
| GET | `/agents/{id}/sarvam` | The agent's link: `org_id`, `workspace_id`, `app_id`, `enabled`, `has_token`, `tool_url`. Never returns the token. |
| PUT | `/agents/{id}/sarvam` | Tenant admin. `{org_id, workspace_id, app_id, enabled}` |
| POST | `/agents/{id}/sarvam/token` | Tenant admin. New tool token, shown once (only its SHA-256 is stored); the old one stops working. |
| POST | `/sarvam/tools/{tool_name}` | Called by Sarvam. `Authorization: Bearer <tool token>`, body = tool arguments as JSON, optional `X-Interaction-Id` (groups a call's tool runs into one conversation). Tenant and agent come from the token. Only the agent's enabled **read-only** tools run; write tools (bookings, leads, transfers) return `ok: false` because the caller's own confirmation can't be checked on this channel yet. 401 for a bad or disabled token. |
| GET | `/agents/{id}/sarvam/call-config` | `{org_id, workspace_id, app_id, agent_variables?}` for a dashboard test call (link values, else `SARVAM_AGENTS_*_ID` defaults; `agent_variables` only with `SARVAM_AGENTS_SEND_CONTEXT=true`). 404 if the agent can't take calls. |
| POST | `/agents/{id}/sarvam/check` | Tenant admin. Server-side connection check with Sarvam's Python SDK (`AsyncSamvaadAgent`, headless): connects, streams silence, waits for the greeting, always `stop()`s. Returns `{connected, interaction_id, agent_spoke, agent_audio_ms, first_agent_text, error, seconds}`. 409 if a check for this agent is already running. Uses a few seconds of Sarvam call time. |
| POST | `/agents/{id}/sarvam/calls` | `{interaction_id}` after a dashboard test call: fetches Sarvam's transcript (Analytics API `GET /analytics/v1/{org}/{ws}/{app}/transcripts/{interaction_id}`, key server-side) and stores it under Calls (channel `sarvam_voice`, same conversation as that call's tool runs). `pending: true` while Sarvam hasn't finished it (nothing stored; retry). Idempotent. Once stored, the post-call analyst runs. `analysis` in the response gives its `status`, and `usage` gives the call's [token usage](#token-usage) (analysis only). |
| POST | `/public/sarvam/calls` | Same for the website widget: `{token, interaction_id}`, any Content-Type. Returns only `{ok, pending}`; the transcript goes to the business's dashboard. |
| POST | `/conversations/{id}/sarvam-transcript` | Re-fetch a Sarvam call's transcript (the call record keeps the interaction id in `call_sessions.external_ref`). |
| GET | `/sarvam/runtime/{agent_id}/orgs/{org}/workspaces/{ws}/apps/{app}/url` | For the Sarvam browser SDK as `baseUrl` (`/api/v1/sarvam/runtime/{agent_id}/`, login in `customHeaders`). Ids must match the link. Adds `X-API-Key: SARVAM_AGENTS_API_KEY` server-side and returns Sarvam's `{url, reference_id}`. 503 if the key isn't set, 402 if Sarvam is out of credits. |
