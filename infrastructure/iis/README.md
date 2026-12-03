# Windows IIS hosting (e.g. SmarterASP.NET)

One IIS site runs everything: IIS's **HttpPlatformHandler** starts a bundled Python 3.12. It serves the API,
the website widget and the built dashboard from one process. The database is SQLite in `App_Data`. Voice calls run
on hosted Sarvam Voice Agents: the browser talks to Sarvam directly, and this site serves only short HTTPS requests
(see [SARVAM_VOICE.md](../../docs/deploy/SARVAM_VOICE.md)).

Use this only on hosts that can't run Docker. It is a single-process setup: one app process, an SQLite file,
and in-memory call state. For anything larger, use `docker-compose.prod.yml`.

## Host requirements

The host must confirm all of these:

- HttpPlatformHandler is allowed, and `web.config` may start `python\python.exe`.
- The app folder is writable (for `App_Data`).
- Outbound HTTPS to `api.sarvam.ai` is allowed, for text chat and post-call analysis.
- For voice, outbound HTTPS/WSS to `apps.sarvam.ai` is also allowed (signed call URLs, transcripts, connection check).

The IIS WebSocket module is no longer needed: no voice WebSocket goes through this site.

Leave `SENTIMENT_PROVIDER` unset (`llm`). The bundle doesn't include the optional IndicBERT model or onnxruntime.

Optional: set `LLM_PRICE_INPUT_INR_PER_MILLION` and `LLM_PRICE_OUTPUT_INR_PER_MILLION` to your Sarvam prices so token usage also shows a cost in rupees.

## Build

```powershell
powershell -ExecutionPolicy Bypass -File infrastructure\iis\build-bundle.ps1
```

This creates `deploy\kural-iis\` and `deploy\kural-iis.zip`. `deploy\` is git-ignored because the bundle's
`.env` holds secrets.

- **First build:** generates `JWT_SECRET` and `ENCRYPTION_KEY`.
- **Before uploading:** fill in `SARVAM_API_KEY`, `CORS_ORIGINS`, `BOOTSTRAP_ADMIN_EMAIL` and
  `BOOTSTRAP_ADMIN_PASSWORD` (12+ characters) in `deploy\kural-iis\.env`, then run the script again to
  rebuild the zip. Rebuilds keep the existing `.env`.
- **More admins:** add numbered pairs, `BOOTSTRAP_ADMIN_EMAIL_2` / `BOOTSTRAP_ADMIN_PASSWORD_2` and so on
  up to `_10`. Each is created on the next start if it doesn't exist yet; existing users are never changed.

## Deploy

1. Empty the site's root folder.
2. Upload the zip there and extract it. `web.config`, `serve.py`, `.env`, `python\` and `static\` must be at
   the root.
3. Recycle the site.
4. Open the site and sign in with the bootstrap admin. Then remove `BOOTSTRAP_ADMIN_PASSWORD` from the
   server's `.env`.

To update, upload a new zip but **keep `App_Data\`**, which holds the database. Startup logs are written to
`App_Data\logs\`.
