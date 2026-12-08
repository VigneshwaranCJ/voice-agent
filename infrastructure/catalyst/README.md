# Deploy on Zoho Catalyst AppSail + Supabase

One AppSail service runs everything (API, website widget, dashboard) on Catalyst's managed **Python 3.12** runtime.
Voice calls run on hosted Sarvam Voice Agents. The browser talks to Sarvam directly, so AppSail only serves short HTTPS
requests (see [SARVAM_VOICE.md](../../docs/deploy/SARVAM_VOICE.md)).
The database is **Supabase PostgreSQL**. No Docker is needed: the build folder already contains every dependency,
compiled for Linux.

## Know before you start

| Catalyst limit (from the AppSail docs) | Effect here |
|---|---|
| A request must finish within **30 seconds** (support can raise it) | Dashboard, text chat, the website widget and voice are fine: the call's audio WebSocket runs between the browser and Sarvam, not through AppSail. The longest request here is the admin connection check (about 10–20 s). Ending a conversation, or saving a call's transcript, also waits for the post-call analysis. That is usually one LLM call of about 1 s. In the worst case the analyst retries up to 3 times at up to `LLM_TIMEOUT_SECONDS` (20 s) each, which can pass 30 s. The conversation is saved before analysis starts, so it isn't lost; if a request does time out, use **Re-run** on the call. |
| Instances stop when idle (after about 5 minutes) and cold-start on the next request | The first request after a quiet period is slower. Nothing is lost: data lives in Supabase. |
| Up to **5 instances**, local disk not persistent | SQLite can't be used (hence Supabase). Live chat/call state is per instance, so add **Redis** (`REDIS_URL`) for reliable multi-instance chats. |
| The app must listen within **10 seconds** of starting | Handled: the port opens immediately (≈2 s on a cold Linux start) and requests queue until the app is ready (≈8 s); Python is precompiled. |

## 1. Supabase database

1. Create a project at supabase.com. Region: **South Asia (Mumbai)**. Save the database password.
2. Open **Connect** (or Project Settings > Database) > **Connection string** > **Session pooler**. Copy it. It
   looks like `postgresql://postgres.abcd:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`.
3. Replace `[YOUR-PASSWORD]` and add `?sslmode=require` to the end.
   - Use the **Session** pooler (port 5432), not the Transaction pooler (6543), which breaks the asyncpg driver.
     The "Direct connection" is IPv6-only on the free plan.
   - If the password has special characters (`@ : / ?`), URL-encode them (e.g. `@` → `%40`).

Optional, recommended: create a free **Upstash Redis** database (region Mumbai) and copy its `rediss://…` URL.

## 2. Build the deploy folder (on your PC)

```powershell
powershell -ExecutionPolicy Bypass -File infrastructure\catalyst\build-catalyst.ps1
```

This creates `deploy\catalyst-app\` (the AppSail build path) and `deploy\catalyst-env.txt` (the settings to paste,
with fresh `JWT_SECRET` and `ENCRYPTION_KEY`). Re-running keeps `catalyst-env.txt`, so secrets stay the same,
and keeps the `app-config.json` that `catalyst init` writes into `deploy\catalyst-app\`.

## 3. Catalyst CLI and project

```powershell
npm install -g zcatalyst-cli
catalyst login            # India data centre accounts: catalyst login --dc in
mkdir D:\voice-agent\deploy\catalyst-project
cd D:\voice-agent\deploy\catalyst-project
catalyst init             # India: catalyst init --dc in
```

In `catalyst init`:

1. Pick (or create) your Catalyst project.
2. Choose **AppSail** > **Catalyst-Managed Runtime** > your own app.
3. Name: `kural`.
4. Build path: `D:\voice-agent\deploy\catalyst-app`.
5. Stack: **Python 3.12**.
6. Startup command: `python3 -u catalyst_serve.py`.

Then open the generated `app-config.json` and set `"memory": 1024`. The default 512 MB is tight for this app.

## 4. First deploy and settings

```powershell
catalyst deploy
```

The CLI prints the app URL (`https://kural-…development.catalystappsail.com`). Then, in the Catalyst console:

1. Go to AppSail > `kural` > **Configuration** > **Environment variables** (Development).
2. Add every variable from `deploy\catalyst-env.txt`:
   - `DATABASE_URL`: the Supabase string from step 1.
   - `SARVAM_API_KEY`: your key, for text chat and post-call analysis.
   - `SARVAM_AGENTS_API_KEY` and `SARVAM_AGENTS_*_ID`: for voice (see [SARVAM_VOICE.md](../../docs/deploy/SARVAM_VOICE.md)).
   - Leave `SENTIMENT_PROVIDER` unset (`llm`). The local IndicBERT model needs about 250 MB plus onnxruntime, which this bundle doesn't include.
   - `CORS_ORIGINS` and `PUBLIC_BASE_URL`: the AppSail URL.
   - `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD`: your first admin login.
   - `REDIS_URL`: optional.
   - `LLM_PRICE_INPUT_INR_PER_MILLION` and `LLM_PRICE_OUTPUT_INR_PER_MILLION`: optional, your Sarvam prices, so token usage also shows a cost in rupees.
3. Restart or redeploy the service (`catalyst deploy`).

On start the app creates the tables in Supabase, creates the admin, and serves the dashboard. Open the URL and
sign in, then remove `BOOTSTRAP_ADMIN_PASSWORD`.

## 5. Production

In the console, deploy the service to **Production**. Set the same environment variables for the Production
environment (they're separate per environment). The production URL is `https://kural-….catalystappsail.com`.

## 6. Test voice

Voice needs a Sarvam Voice Agent with tools pointing at this service's public URL. Set that up first, following [SARVAM_VOICE.md](../../docs/deploy/SARVAM_VOICE.md). Then open the dashboard on the AppSail URL (it's HTTPS) and go to **Agents → (agent) → Sarvam Voice Agent**:

1. Click **Check connection**. It makes a ~10 s headless call that checks the key, ids, agent version and credits.
2. Click **Test call** and talk to the agent.
3. After hanging up, the call appears under **Calls** with its transcript and AI analysis. If Sarvam hasn't finished the transcript yet, use **Refresh transcript**.

If the check fails, its message says what's wrong: a rejected key, unknown ids, or no credits (402). AppSail doesn't need WebSocket support for any of this.

## 7. Your domain (app.kuralai.com)

Catalyst maps **subdomains only** (not `kuralai.com` itself):

1. At your DNS provider (NameBright today), add a CNAME: host `app`, value `catalyst.cs.zohohost.com`.
2. In the Catalyst console (Production) > **Domain Mappings** > **Add Mapping**: enter `app.kuralai.com`. Catalyst
   shows a hash key.
3. Add a second CNAME: host `<hash_key>.app`, value `catalyst.cs.zohohost.com`. Then click **Verify**.
4. Email support@zohocatalyst.com asking for the free SSL certificate for `app.kuralai.com` (they say within
   48 hours). Then click **Apply**.
5. Add `https://app.kuralai.com` to `CORS_ORIGINS`, and set `PUBLIC_BASE_URL=https://app.kuralai.com`.

## Optional: dashboard on Slate (blocked today)

By default AppSail serves the dashboard next to the API, so every call is same-origin. The dashboard can instead be
hosted on Catalyst Slate with one build-time setting, `VITE_API_BASE`. The API, `widget.js` and `sarvam-voice.js`
stay on AppSail: the website widget and the embed snippet always point at the backend.

**Blocked as of Dec 2026:** the AppSail gateway (`Server: ZGS`) answers CORS preflight (`OPTIONS`) requests itself,
with no `Access-Control-Allow-*` headers, and never passes them to the app. The dashboard sends `Authorization` and
`X-Tenant-ID` headers, so the browser preflights every API call and blocks it. Catalyst's own Slate guide also says
Slate → AppSail calls are blocked. Don't switch until Zoho passes preflights through to the app. To check, this must
return `Access-Control-Allow-Origin` with your Slate address:

```powershell
curl.exe -s -D - -o NUL -X OPTIONS -H "Origin: https://YOUR-SLATE.onslate.in" -H "Access-Control-Request-Method: GET" -H "Access-Control-Request-Headers: authorization,x-tenant-id" https://YOUR-APPSAIL-URL/api/v1/agents
```

When it does:

1. Create `frontend\.env.production` (git-ignored) with `VITE_API_BASE=https://YOUR-APPSAIL-URL` (see
   `frontend\.env.example`), then `npm --prefix frontend run build`.
2. Link and deploy `frontend\dist` as a Slate app: `catalyst slate:link --source D:\voice-agent\frontend\dist --framework static -ni`,
   then `catalyst deploy slate <name> -ni`. `public\_redirects` sends every route to `index.html`.
3. In AppSail's environment variables, add the Slate address to `CORS_ORIGINS` and restart. `PUBLIC_BASE_URL` stays
   the AppSail address, because Sarvam calls the tools there.
4. Delete `frontend\.env.production` before the next AppSail build, or the AppSail dashboard also calls the API by
   its full address (it still works, it's just not needed).

## Updating

Run the build script again, then `catalyst deploy` from `deploy\catalyst-project`. Data stays in Supabase.
