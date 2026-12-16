# Testing

```bash
cd backend && uv run pytest -q -p no:cacheprovider -W ignore
```

- **Setup:** tests run on a temporary SQLite database with the demo seed. A scripted LLM test double (`ScriptedLLM` in `tests/conftest.py`) makes tool calling and the post-call analyst deterministic, so no Sarvam key is needed.
- **Sarvam fakes:** the Voice Agents and Analytics HTTP calls are replaced by `httpx.MockTransport` fakes in `test_sarvam_agents.py`.
- **Real-model tests:** two tests in `test_sentiment_model.py` use the real IndicBERT model and are **skipped** unless it is exported and installed (see [SENTIMENT.md](../setup/SENTIMENT.md)). To include them, run:

  ```bash
  cd backend && uv run --extra sentiment python -m pytest -q -p no:cacheprovider -W ignore
  ```

**Windows:** Smart App Control or WDAC may block the venv's `pytest.exe` launcher ("An Application Control policy has blocked this file"). Run `python -m pytest` instead, as above.

## Scenarios

| # | Scenario | Tests |
|---|---|---|
| 1b | Nearby property search | `test_nearby_search.py`: closest projects when an area has none, road distances, other spellings and Tamil names, sold-out and over-budget homes, unknown areas, tenant isolation, starter areas |
| 1c | Search wording | `test_search_wording.py`: budgets, types and places in the forms models send, closest matches when nothing fits, tenant isolation |
| 1d | Mapbox in property search | `test_mapbox.py` (fake Mapbox, no token needed): unlisted towns, driving time, failures, wrong guesses, nothing stored, token never logged, what is sent, tenant isolation |
| 1 | Real estate property enquiry | `test_engine_real_estate.py::test_property_enquiry_uses_database`, `test_budget_filter` |
| 2 | Site visit booking (confirm gate, exec assignment, lead) | `test_site_visit_requires_confirmation_then_books`, `test_site_visit_rejects_past_and_offhours` |
| 3 | Doctor availability | `test_engine_healthcare.py::test_doctor_availability` |
| 4 | Appointment booking, double-booking, cancel authorisation | `test_book_and_double_booking_and_cancel` |
| 5 | Emergency escalation (EN + Tamil) | `test_emergency_escalates_without_llm`, `test_tamil_emergency` |
| 6–7 | Hotel enquiry / reservation | ⬜ The hospitality module isn't built yet |
| 8–10 | Tamil / English / Tanglish | `test_language_switch_and_prompt`, `test_tanglish_handoff`, `test_typed_tamil_detected_by_script` |
| 11 | Customer context retrieval (no personal data on a phone match) | `test_customer_context_across_calls` |
| 12 | Business DB failure, LLM failure | `test_business_db_failure_is_handled`, `test_llm_failure_fallback_then_escalation` |
| 13 | Human handoff | `test_human_handoff_request` |
| 14 | Tenant isolation | `test_tenant_isolation.py` (API, header spoofing, tools, knowledge, widget tokens); also isolation tests in `test_sarvam_agents.py` and `test_analysis.py` |
| 15 | Voice on Sarvam Voice Agents | `test_sarvam_agents.py`: tool token auth, read-only tools, one conversation per interaction, session proxy, transcripts, connection check |
| 16 | Website widget | `test_widget.py`: sessions, agent switch, CORS without preflight, credential scope |
| 17 | Post-call analyst | `test_analysis.py`: retries on invalid output, fact checks, follow-ups (only one per call), skipped and not-configured cases, voice transcripts, staff re-run, API and isolation |
| 18 | IndicBERT sentiment | `test_sentiment_model.py`: calibration and combining maths, fallback to the LLM, ONNX matching PyTorch, real-model calls in English, Tamil and Hindi |
| 18b | Token usage per call | `test_usage.py`: Sarvam `usage` parsing; reply and analysis totals returned when a chat ends; unreported counts are never shown as 0; usage survives a tool rollback; guardrail turns use no tokens; failed analysis attempts still count; voice shows analysis only; dashboard totals and tokens per day, per tenant; rupee cost from configured prices (unknown, not 0, when unpriced or unreported); blank prices in `.env`; isolation |
| 18c | Post-call rating | `test_rating.py`: test-chat rating on the call, the list and the dashboard; 1–5 only; tenant isolation; a widget token rates only its own agent's widget chats |
| 18d | Conversations nobody ended | `test_idle.py`: idle chats closed and analysed, recent ones left alone; chats whose live state was lost (escalated, abandoned, completed); ending twice analyses once; sweeper off at 0; End chat and widget New chat after a restart (and not another business's or agent's chat); voice transcript fetched later, or abandoned after a day |
| 18e | Audit fixes (Dec 2026) | `test_audit_fixes.py`: a disabled business is locked out of the dashboard, widget and tool webhook; the analyst never raises; concurrent Sarvam tool calls share one conversation; past bookings can't be cancelled; one escalation per reason per call; the model can't reassign other leads or read unpublished properties; slot generation (end of day, no duplicates, validation); Test connection refuses internal hosts; sign-in throttling; input validation |
| 19 | Team, follow-ups, email alerts, analytics | `test_team_and_followups.py`, `test_email_alerts.py`, `test_analytics.py`, `test_change_password.py` |
| 20 | Production config, IIS hosting, seed settings | `test_production.py`, `test_iis_hosting.py`, `test_seed_settings.py` |
| — | Review fixes regressions | `test_review_fixes.py` (see [REVIEW_FIXES.md](../REVIEW_FIXES.md)) |

## Manual checks

These need `SARVAM_API_KEY`. Voice also needs a Sarvam Voice Agent; see [SARVAM_VOICE.md](../deploy/SARVAM_VOICE.md).

1. **Start the app:** start the backend and frontend, then sign in as `admin@sunrise.local`.
2. **Property enquiry:** in **Agents → Test chat**, type "I'm looking for a 2BHK apartment in Coimbatore under 70 lakh". Expect Saravanampatti / Peelamedu options. Book a site visit, then check **Business Data**.
   Then open **Business Data**, edit Sunrise Heights 2BHK, set it to **Sold out** and save. Ask again for a 2BHK in Peelamedu in a new chat: the agent should say it's sold out and not offer it. Staff logins see the list without the edit buttons.
3. **Tamil:** switch mid-chat with "எனக்கு Peelamedu-ல 2BHK வேணும்". The reply should come in Tamil.
4. **Unhappy caller:** type "I booked a site visit and nobody turned up, I'm really annoyed", then click **End chat**. The chat should show the call's **token usage**, split into agent replies and post-call analysis. Rate it with the stars (e.g. 2). In **Calls**, expect:
   - a **negative** sentiment badge;
   - an **AI analysis** card with the caller's quotes and a follow-up;
   - the call under the **Negative** filter;
   - **Caller rating** 2/5 in the Summary card.
5. **Hospital:** as `admin@carewell.local`, type "I want a cardiologist appointment tomorrow". Expect real slots; confirm one. Then type "my father has chest pain". Expect 108 guidance and a critical escalation.
6. **Voice:** **Agents → Sarvam Voice Agent → Check connection**, then **Test call**. After hanging up, the transcript and its analysis appear under **Calls**.
7. **Dashboard:** the overview shows the **Caller sentiment** panel, whose labels link to the filtered Calls list. **Customer satisfaction** shows the average rating and how many calls were rated. The **LLM token usage** panel shows the period's tokens, tokens per day and, with `LLM_PRICE_*` set, cost in rupees.
8. **Website widget:** open `/widget-demo.html?agent=AGENT_ID`, ask a question, then click a star under **Rate this chat**. The rating stays after a reload and shows on that call's page.
