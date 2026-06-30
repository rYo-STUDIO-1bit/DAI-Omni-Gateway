"""
Ingest a LOCAL folder into the gateway (one-off / reusable).

The web collectors all download from APIs; this indexes files that already
live on disk. Used to pull the rYo_STUDIO Design System into DAI:
images -> assets/images (copied so the /file route can serve them) + text
embedding + CLIP image vector; docs -> wiki/concepts + text embedding.

Run with the 64-bit interpreter so embeddings are 384-dim MiniLM (matching
the catalog) and CLIP is available:

    & "C:\\Users\\René\\AppData\\Local\\Programs\\Python\\Python311\\python.exe" ingest_local.py
"""
import shutil
import sys
from pathlib import Path

from vault_api import VaultAPI
from vault_config import ASSET_PATH, WIKI_PATH
import embeddings as E

SRC = Path(r"H:\Downloads\Opera\rYo_STUDIO Design System")
SOURCE = "ryo_studio"
COMMON_IMG_TAGS = ["rYo_STUDIO", "design-system", "screenshot", "brutalist", "alchemical", "ui"]
COMMON_DOC_TAGS = ["rYo_STUDIO", "design-system", "documentation"]

# filename keyword -> extra tags
THEME_TAGS = {
    "golden": ["golden", "elixir", "theme", "light"],
    "matrix": ["matrix", "elixir", "theme", "green"],
    "nigredo": ["nigredo", "calcination", "dark"],
    "hero": ["hero", "triptych", "layout"],
    "v4": ["v4", "archive", "layout"],
    "mechanics": ["mechanics", "interaction"],
    "misc": ["miscellanea", "well"],
    "readability": ["readability", "type"],
    "stretched": ["hero", "layout"],
    "bottom": ["hero", "layout"],
}

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DOCS = [
    "readme.md", "SKILL.md", "CURRENT-STATE.md", "HANDOVER.md", "CLAUDE.md",
    "fonts.css", "styles.css",
    "tokens/colors.css", "tokens/typography.css",
    "tokens/effects.css", "tokens/spacing.css",
]


def slug(name: str) -> str:
    return "".join(c if (c.isalnum() or c in "-_") else "-" for c in name).strip("-").lower()


def tags_for(stem: str, common):
    tags = list(common)
    low = stem.lower()
    for key, extra in THEME_TAGS.items():
        if key in low:
            tags += extra
    # split the stem itself into words as tags
    for part in low.replace("_", "-").split("-"):
        if part and part not in tags:
            tags.append(part)
    # dedupe, keep order
    seen, out = set(), []
    for t in tags:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def main():
    if not SRC.is_dir():
        print(f"FAIL source not found: {SRC}")
        sys.exit(1)

    api = VaultAPI()
    text_embedder = E.get_embedder()
    clip = E.get_clip_embedder()
    print(f"text embedder dim={text_embedder.embed('x').__len__()}  clip={'on' if clip else 'OFF'}")

    img_dir = Path(ASSET_PATH) / "images"
    note_dir = Path(WIKI_PATH) / "concepts"
    img_dir.mkdir(parents=True, exist_ok=True)
    note_dir.mkdir(parents=True, exist_ok=True)

    n_img = n_doc = n_clip = 0

    # --- images: screenshots/ + any top-level images ---
    img_files = []
    ss = SRC / "screenshots"
    if ss.is_dir():
        img_files += [p for p in ss.iterdir() if p.suffix.lower() in IMAGE_EXT]
    img_files += [p for p in SRC.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT]

    for p in img_files:
        aid = f"ryo_ds_img_{slug(p.stem)}"
        dest = img_dir / f"{aid}{p.suffix.lower()}"
        shutil.copyfile(p, dest)
        tags = tags_for(p.stem, COMMON_IMG_TAGS)
        title = p.stem.replace("-", " ").replace("_", " ")
        meta = {"title": title, "source_file": str(p), "collection": "rYo_STUDIO Design System"}
        try:
            from PIL import Image
            with Image.open(dest) as im:
                meta["width"], meta["height"] = im.width, im.height
        except Exception:
            pass
        api.add_asset(
            asset_id=aid, path=str(dest), asset_type="image", tags=tags,
            source=SOURCE, rating="Gut", metadata=meta,
        )
        E.embed_and_store(api, aid, f"{title}. rYo_STUDIO design system. " + ", ".join(tags), text_embedder)
        if clip is not None and E.clip_embed_and_store(api, aid, str(dest), clip):
            n_clip += 1
        n_img += 1
        print(f"  img  {aid}  ({', '.join(tags[:6])})")

    # --- docs: copy into wiki/concepts, embed the text ---
    for rel in DOCS:
        src = SRC / rel
        if not src.is_file():
            continue
        name = rel.replace("/", "-")
        aid = f"ryo_ds_doc_{slug(Path(name).stem)}"
        dest = note_dir / f"{aid}.md"
        text = src.read_text(encoding="utf-8", errors="replace")
        # css files: keep as a fenced block so they read as a note
        if src.suffix.lower() == ".css":
            text = f"# rYo_STUDIO design system — {src.name}\n\n```css\n{text}\n```\n"
        dest.write_text(text, encoding="utf-8")
        tags = tags_for(Path(name).stem, COMMON_DOC_TAGS)
        api.add_asset(
            asset_id=aid, path=str(dest), asset_type="knowledge", tags=tags,
            source=SOURCE, rating="Gut",
            metadata={"title": f"rYo_STUDIO Design System — {src.name}", "source_file": str(src)},
        )
        E.embed_and_store(api, aid, text[:4000], text_embedder)
        n_doc += 1
        print(f"  doc  {aid}")

    print(f"\nDONE  images={n_img} (clip={n_clip})  docs={n_doc}  total assets now={api.get_stats().get('total_assets')}")


if __name__ == "__main__":
    main()
