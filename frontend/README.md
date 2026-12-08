# VoiceCare dashboard (frontend)

React 19 + TypeScript + Vite + Tailwind. It is the business dashboard, plus the embeddable website widget.

## Commands

```bash
npm install
npm run dev          # http://localhost:5173 — proxies /api and /health to the backend on :8000
npx tsc --noEmit -p tsconfig.app.json   # type-check (the root tsconfig only has references and checks nothing)
npm run lint         # oxlint
npm run build        # dist/: dashboard, then dist/sarvam-voice.js (widget voice bundle, vite.voice.config.ts)
```

Start the backend first (see the [root README](../README.md)).

The dashboard calls the API on its own origin. To host it apart from the backend (e.g. on Catalyst Slate), build with
`VITE_API_BASE` set to the backend address (see `.env.example`). The widget embed snippet and Preview link then point at
the backend too, since it serves `widget.js`. See [infrastructure/catalyst/README.md](../infrastructure/catalyst/README.md)
for why this is blocked on AppSail today.

## Layout

| Path | What |
|---|---|
| `src/pages/` | `Dashboard`, `Agents`, `Calls` (list + call detail), `FollowUps`, `Knowledge`, `BusinessData`, `Team`, `Admin`, `Login` |
| `src/components/` | Shared UI (`ui.tsx`: `Badge`, `Stat`, `Panel`…), `Select`, `DatePicker`, `Toast`, `TestChat`, `SarvamLink` (agent's Sarvam Voice Agent panel), `TokenUsage` (token usage card), `StarRating` (1–5 caller rating) |
| `src/voice/` | Sarvam browser SDK calls: `sarvamCall.ts` (dashboard **Test call**), `widgetEntry.ts` (widget **Call**, built separately) |
| `src/services/api.ts` | `api()` fetch helper: adds the login token and `X-Tenant-ID`, and sends you to `/login` on 401 |
| `src/hooks/` | `useApi` (load + reload), `useAuth` (user, tenants, selected tenant), `useDismiss` |
| `src/utils/tokens.ts` | Token and rupee formatting (`usageLine`, `rupees`, `shortTokens`) |
| `src/types/index.ts` | API types (`Conversation`, `Analysis`, `Sentiment`…), language names, sentiment badge colours |
| `public/widget.js` | The website chat widget (Shadow DOM, HTTP only). Embed with `<script src=".../widget.js" data-agent="AGENT_ID" async></script>`; preview at `/widget-demo.html?agent=AGENT_ID`. After the agent replies, it shows a **Rate this chat** star row |

## What the Calls pages show

- **Calls list:**
  - filters for status, channel, **sentiment** and dates, plus transcript search;
  - a sentiment column, with an alert icon when a person should follow up;
  - CSV export with sentiment and outcome.

  It accepts `?sentiment=negative` (or another label), which the dashboard's **Caller sentiment** panel links to.
- **Call detail:**
  - the transcript, summary, escalations and tool runs;
  - an **AI analysis** card: sentiment, score and trend, who judged it (LLM or IndicBERT), outcome, emotions, topics, the caller's quotes, follow-ups, where the agent fell short, and the fact checks;
  - **Re-run** runs the analyst again;
  - a **Token usage** card: total, prompt and completion tokens, and a bar split into agent replies and analysis, with an estimated cost when prices are set (`TokenUsage.tsx`; formatting helpers in `src/utils/tokens.ts`).
- **When a call ends:** the Agents page test chat (**End chat** or **New chat**) shows the call's token usage. A Sarvam test call shows it once its transcript is saved.
- **Calls list:** also has a **Tokens** column.
- **Ratings:** the test chat's ended card and the website widget have 1–5 stars (`StarRating.tsx`). The call page shows the rating, and the dashboard's **Customer satisfaction** tile averages them.
- **Dashboard:** an **LLM token usage** panel totals the period's tokens, splits them into replies and analysis, and shows tokens per day plus average tokens and cost per conversation. Costs in rupees appear everywhere usage is shown once the backend's `LLM_PRICE_*` settings are set.

The API is described in [docs/api/API.md](../docs/api/API.md).
