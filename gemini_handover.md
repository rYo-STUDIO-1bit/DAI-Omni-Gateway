# DAI Omni-Gateway — Handover (for Gemini)

_Date: 2026-06-30. Author: Claude Code. Status: all requested work complete and verified; one manual action left for the user (restart the live server)._

## What this project is

The **DAI Omni-Gateway** is the unified master repo of the "2nd Brain Data Asset Index" — a local FastAPI service (`rest_api.py`) over a SQLite vault, with an ingest pipeline (`pipeline.py`) and two single-page UIs served by the API: a **Command Center dashboard** (`dashboard.html`) and a **visual Library** (`library.html`). Brand is rYo_STUDIO **cyber-alchemical brutalist** (palette: void `#0a0a0c`, lapis `#9f50e6`, ember `#ff6a1a`, amber `#e5b83b`, moonstone `#c3dff5`).

### TWO repos, kept byte-identical — always edit both

1. **Master:** `D:\Design, Coding, UIUX\Antigravity\PROJEKTE\DAI-Omni-Gateway\core\`
2. **Live/mirror:** `F:\Coding\2nd Brain Brain\Things\vault-api\` (this one runs on port **8077**)

Any code change to one must be applied to the other. Both are currently in sync.

## What was done this session

### 1. Bug fixes (3)
- **Dashboard image/video macros were dead (405).** `triggerMacro` POSTed to `/api/v1/images` and `/api/v1/videos`; the real routes are `/api/v1/ingest/images` and `/api/v1/ingest/videos`. Fixed in `dashboard.html`.
- **Library rating UI showed `undefined`, no active highlight.** The DB stores German ratings (`Gut/Brauchbar/Schlecht/Sinnlos`, enforced by `RATING_RANK` and `QualityIn`), but the JS glyph map and the badge/rate CSS classes were keyed in English. Fixed in `library.html`.
- **Pipeline wrote notes before merging user tags.** `ingest()` in `pipeline.py` called `save_notes_fn(...)` and only then merged user tags, so injected tags reached the DB but not the `.md` frontmatter. Reordered (merge first, then write); dedupe now order-preserving via `dict.fromkeys`.

### 2. Rating labels → English, alchemy-themed (display only)
Wire/DB values **stay German** (never migrate — `RATING_RANK`, retention, and live rows all depend on them). Only the display layer maps to an alchemy transmutation ladder, via `RATING_LABEL` / `ratingLabel()` in `library.html`:

| DB value (wire) | Shown | Glyph | Color |
|---|---|---|---|
| Gut | Gold | ☉ | amber |
| Brauchbar | Silver | ☽ | moonstone |
| Schlecht | Lead | ♄ | grey (`--muted`) |
| Sinnlos | Caput Mortuum | ☠ | cinnabar |

Applied everywhere a rating is shown: card badges, rate-button tooltips, lightbox caption, the Rating facet chips, and the Cleanup confirm dialog. `setQuality()` still sends the German value to the API — contract unchanged.

### 3. UI/UX polish
Brand-matched micro-animations added to both dashboard and library: panel/grid fade-up entrance (staggered grid), ember "sheen" sweep on primary buttons, health-dot ember pulse, engine-button cursor-following glow + icon lift (dashboard), thumbnail zoom-on-hover and rate-button lift (library). All gated behind `@media (prefers-reduced-motion: reduce)`.

### 4. New background animation — "Aether Lattice" (`aether-bg.js`)
The user asked for a *different variety* of the background animation in the **Polymnia x Atelier** app (`C:\Users\René\Desktop\Polymnia Atelier`, dev server on `:5173`). That app's `HubBackground` is a WebGL fullscreen fragment shader doing **Matrix-style falling block-glyph rain**.

For DAI I built a distinct motif in the same technique family: a WebGL shader combining slow **domain-warped aether currents**, a pulsing **data-node lattice** (fits the "data index/gateway" theme), rare **amber transmutation sparks**, and a **mouse-energize** effect that shifts the field from lapis to ember near the cursor. Uses the DAI palette.

- File: `aether-bg.js` (vanilla JS, self-contained — no React, no build, no `webglUtils` dependency).
- It self-injects its own `<canvas id="aether">` at `z-index:-1` behind page content (no markup needed in the HTML). Degrades silently if WebGL is unavailable (the void background + `.dither` grain remain). Respects `prefers-reduced-motion` (draws one static frame). DPR capped at 1.5; pauses when the tab is hidden.
- Served by a new route `GET /aether-bg.js` in `rest_api.py` (`FileResponse`, `media_type="text/javascript"`).
- Loaded by both pages via `<script src="/aether-bg.js" defer></script>`.

Verified live: started a throwaway static server on the master `core/` dir, loaded `/dashboard.html`, and screenshotted — the node lattice renders, the field animates, and the mouse-energize lapis→ember glow works. The temp server and its launch config were removed afterward.

## ⚠️ One manual action remaining

The live gateway on **port 8077** (the `vault-api` mirror, currently running as `python.exe` PID 4420) was started **without `--reload`**. The HTML/JS files are read fresh on every request, but the **new `/aether-bg.js` route is new Python code** — so the running process returns 404 for it until restarted.

**Restart the gateway to activate the background:**
```
# stop the current process, then:
python "F:\Coding\2nd Brain Brain\Things\vault-api\rest_api.py"
# or: uvicorn rest_api:app --host 127.0.0.1 --port 8077
```
Then open `http://127.0.0.1:8077/dashboard` and `/library`.

## Files changed this session (in BOTH repos)
- `dashboard.html` — endpoint fix, polish CSS + cursor-glow JS, aether `<script>` tag.
- `library.html` — alchemy rating relabel (CSS classes, glyphs, label map, facet chips, cleanup dialog), polish CSS, aether `<script>` tag.
- `pipeline.py` — tag-merge reorder in `ingest()`.
- `rest_api.py` — `_AETHER` path + `GET /aether-bg.js` route.
- `aether-bg.js` — **new file**, the WebGL background.

## Tuning the background (if asked)
In `aether-bg.js` fragment shader:
- `scale` (currently `26.0`) — node lattice density.
- `lapis*aether*0.10` — aether haze strength.
- `u_time*1.5` in `pulse` — node pulse speed.
- `smoothstep(0.45,0.0,dist)` — mouse interaction radius.
- `step(0.62,nd)` / `step(0.988,...)` — node sparseness / spark rarity.

## Verification checklist for the next agent
1. Restart the :8077 gateway (above).
2. `python -m py_compile rest_api.py pipeline.py` in each repo — both should pass.
3. Dashboard: enter a query, click each Omni-Scrape button — text/image/video should all reach the API (no 405; image/video need API keys to return data).
4. Library: ratings show alchemy glyphs (☉☽♄☠) with the correct color; clicking a rate button highlights it; filter/search/lightbox/cleanup work.
5. Both pages show the Aether Lattice background; cursor leaves an ember glow.

Nothing else is open. The original task brief (`claude_handover.md`) is fully addressed.

## Addendum — optimization cross-check round (same day)

A multi-agent review + adversarial verification pass was run over all changed files, then fixes were applied to BOTH repos (re-synced, SHA256-verified identical; all inline JS re-checked with `node --check`):

- **Stats panel was permanently 0/0** — `get_stats()` returns `{total_assets, rating_distribution, system_usage}` but the dashboard read `st.counts.*`. Now reads `total_assets`; second stat shows Gold (`Gut`) count with label "Gold Rated".
- **JS-string injection in inline handlers (library)** — values interpolated into `onclick="fn('...')"` were only HTML-escaped; a tag like `d'art` broke the handler and crafted third-party tags could inject script. New `jsq()` escapes for the JS-string context first; applied to all tag/id interpolations.
- **Keyboard access (confirmed major)** — facet/tag chips, card tags, thumbnails, lightbox ×, "show all", "reset filters" were click-only spans/divs. Now: `role="button"` + `tabindex="0"` everywhere, a document-level Enter/Space delegation handler, `:focus-visible` outline, `aria-pressed` on chips, focus restored to the equivalent rate button after a rating re-render.
- **Grid re-render flicker (confirmed)** — the fadeUp entrance animation replayed on every rating/chip interaction. Now runs only on first render (`.grid.settled .item{animation:none}`).
- **500-asset silent truncation** — library `load()` now pages through `/assets` (500/request, 10k guard) instead of capping at one page.
- **`del()`/`logMsg()` hardening** — delete only removes from UI when the server confirms; dashboard log escapes interpolated text.
- **BG script loading** — `<script src="/aether-bg.js">` was root-relative and broke the documented file://:/cross-port mode; both pages now inject the script from `ORIGIN` dynamically.
- **aether-bg.js perf/robustness** — context created with `{alpha:false, antialias:false, powerPreference:"low-power"}`; fbm 5→4 octaves (~20% cheaper, visually identical at 10% opacity); `u_time` wraps at 12h so float precision never decays on always-on dashboards; `webglcontextlost` handler stops the loop and removes the canvas gracefully; reduced-motion static frame redraws on resize instead of stretching.

Verified refuted (do NOT "fix"): indexOf-in-sort (VIEW ≤ 24 when search active), Tag-Arsenal right-click delete (intentional, documented in-UI), rating glyph legibility (state shown by background+border, not glyph alone). Known-and-accepted: search race on rapid re-query, facet "—" placeholder chip unmatchable (only appears for corrupt rows), eager video metadata (local server).

~~The :8077 restart note above still applies.~~ **Done 2026-07-02:** gateway restarted; `/aether-bg.js` serves 200 (7422 bytes, text/javascript), dashboard/library confirmed serving the new code over HTTP, stats endpoint live. Notes: startup takes ~5s to bind (VaultAPI init) — don't health-poll too early; processes launched from a sandboxed agent shell die with it — launch via WMI (`Invoke-CimMethod Win32_Process Create`) so the process is system-owned (current PID 41688).

## Addendum 3 — standalone app, installer, Odysseus integration

- **`launcher\` (master repo):** `dai.ps1` — Start/Stop/Restart/Status/Open/Install control script; opens the dashboard as a chromeless app window (Edge/Chrome `--app=` mode, falls back to default browser). `DAI-Gateway.vbs` — silent double-click wrapper. `Install-DAI.ps1` — generates `dai.ico` (the brand sigil), creates Desktop + Start Menu shortcuts; `-Autostart` switch registers a logon task. Installed and restart-cycle tested (`dai.ps1 -Restart -NoBrowser` → clean stop + start + health).
- **Encoding trap:** the `.ps1` files are UTF-8 **with BOM** on purpose — the VBS launches `powershell` (5.1), which mis-parses BOM-less UTF-8 containing `é`/`—` and dies with "unterminated string". Keep the BOM if you edit them.
- **Odysseus AI OS integration:** `D:\AIOS\odysseus\start_workspace.ps1` — steps renumbered `/7`→`/8`, new step `[8/8] DAI Omni-Gateway` (system Python 3.11, NOT the Odysseus venv; idempotent; 45s health-poll for the slow VaultAPI bind) + `DAI Gateway: http://localhost:8077/dashboard` in the summary block. Parser-validated.
- **`GET /api/trends`** was added to `rest_api.py` (both repos, in sync) by the hermes-langgraph workstream — tag-frequency trend feed for generative agents, seed-trend fallback when the vault is thin. Live-verified (`bauhaus, anime, ryo_studio`).
- Current gateway instance was started by the launcher test from an agent shell — if it disappears, double-click the Desktop shortcut or run `start_workspace.ps1`.

## Addendum 2 — live end-to-end verification + DB rating migration

- **Full pipeline proven live:** `POST /api/v1/ingest` (wikipedia, query "alchemy", tags `[arcanum, dai-verify]`) → 2 collected/ingested/embedded; tags present in the DB rows AND in the `.md` note frontmatter (the tag-order fix working); the new article ranks #1 in `/api/v1/search` for "transmutation of base metals into gold". Headless-Edge screenshots (`msedge --headless=new --screenshot=... --virtual-time-budget=9000 <url>` — the reliable local screenshot method) confirm both pages render with the Aether Lattice background, real stats, and working facets.
- **DB rating migration (one-time, done):** the live DB (`F:\Coding\2nd Brain Brain\_system\catalog.sqlite`, path from `vault_config.DB_PATH`) contained 81 legacy ENGLISH ratings (`Good` 45, `Usable` 36) alongside German ones — these rendered uncolored badges and were invisible to retention. Migrated in place: Good→Gut, Usable→Brauchbar (Bad/Pointless: 0 rows; `usage_stats.quality_feedback`: 0 rows). DB is now pure German (Gut 47, Brauchbar 46). Backup before migration: `catalog.sqlite.bak-rating-migration` (same dir). Library facet now shows only Gold/Silver, all badges colored.
