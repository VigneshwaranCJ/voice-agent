# Mapbox in property search (optional)

With a Mapbox token, `search_properties` can:
- **place towns and addresses that aren't in the business's area list** ("Vellanaipatti", "12 Avinashi Road") and offer the projects near them;
- **say the driving time** to each nearby project (`drive`: "about 15 minutes by car, without traffic").

Without a token, or when Mapbox fails, search works as before from the area list and the saved road distances.

## Turn it on
1. Create a token at <https://console.mapbox.com> → Tokens. Use one token for this app only. Don't add a URL restriction: the requests come from the server, not a web page.
2. Set `MAPBOX_ACCESS_TOKEN` in `.env` or the host's environment variables. Never put it in code or the dashboard.
3. Restart the app. `/health` then shows `"mapbox_configured": true`. This says a token is set, not that Mapbox accepts it; a rejected token logs `mapbox_failed` with status 401 or 403.
4. In Sarvam, add this to the `search_properties` tool's `locality` description: "Area, town or address, as the caller said it." The response template needs no change: `drive` arrives inside `nearby`.

## When it is called
Only when the caller's area has nothing available. A listed area needs one request (Matrix). A place that isn't listed needs two (Geocoding v6, then Matrix). Each has a 2.5 s limit.

Listed areas keep their saved OpenStreetMap distance, which averages many trips. Mapbox's distance is used only for places outside the list. Both are to the project's **area**, not its exact plot.

## What Mapbox's terms allow
From the [Product Terms](https://www.mapbox.com/legal/product-terms) dated 2026-10-20. Read the current version before going live.

| Rule | What the app does |
|---|---|
| Points of interest (colleges, malls, hospitals) may be used only with a Mapbox map, and never for lead generation (2.7.5). Streets count as points of interest too (3.54). | Doesn't ask for them. Only `place`, `locality`, `neighborhood` and `address` are requested. |
| Results may not be stored or cached (1.9, 2.7.2, 2.10.1). | Every search asks again. The tool log keeps the projects, without the place or the travel details. |
| Mapbox attribution must be visible to users (1.4). | **Open:** a phone call can't show a logo. |
| The services may not be used to "train, operate or improve" AI (1.5). | **Open:** it isn't clear how this applies to an AI agent that looks up a distance. |

**Ask Mapbox about the open points before real customers call.** A saved transcript may also contain a place or distance that the agent said aloud; ask about that too.

## Privacy
Mapbox receives only the place text and area positions, never the caller's name, number or conversation. Text with six or more digits in a row is never sent. A caller may name their own address, so the business's privacy notice should mention Mapbox.
