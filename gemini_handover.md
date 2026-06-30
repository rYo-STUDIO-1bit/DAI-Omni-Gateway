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
