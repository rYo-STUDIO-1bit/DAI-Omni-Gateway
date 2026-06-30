#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hugging Face image-dataset collector.

Pulls REAL images out of Hugging Face image datasets via the keyless public
datasets-server REST API (no `datasets` package, no token for public datasets):

    /splits?dataset=ID                         -> available config/split
    /rows?dataset=ID&config=&split=&offset=&length=  -> rows incl. image `src`

Two query modes:
  * dataset id  ("huggan/anime-faces")  -> pull straight from that dataset
  * free text   ("anime faces")          -> search the Hub, pick the first
    public dataset that exposes an Image column, pull from it

Image cells come back as {"src": "https://datasets-server.../image.jpg?..."}.
Label (ClassLabel) values are mapped to their names; short string columns are
kept as captions. Both become tags so the image is retrievable by meaning.

Distinct from hf_collector.py (that one searches dataset *metadata* as
knowledge assets). This one downloads pixels and indexes them as image assets,
mirroring the pixabay collector contract (`collect_from_hf_images` +
`download_items`) so the pipeline wires it like any other image source.
"""

import re
import json
import time
import urllib.parse
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from datetime import datetime

from http_util import request_with_retry, download_file

import sys as _sys
_VA = str(Path(__file__).resolve().parent.parent)
if _VA not in _sys.path:
    _sys.path.insert(0, _VA)
from vault_config import ASSET_PATH  # noqa: E402

DS_SERVER = "https://datasets-server.huggingface.co"
HF_SEARCH = "https://huggingface.co/api/datasets"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
ASSET_DIR = ASSET_PATH
OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
(ASSET_DIR / "images").mkdir(exist_ok=True, parents=True)

_UA = {"User-Agent": "2ndBrainVault/1.0 (hf image collector)"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ROWS_PER_REQ = 100          # datasets-server caps `length` at 100
# columns whose string value is worth keeping as a caption tag
_CAPTION_KEYS = ("caption", "text", "prompt", "title", "description",
                 "label", "name", "tag", "tags", "alt_text")


def _slug(s: str) -> str:
    return _SLUG_RE.sub("-", s.lower()).strip("-") or "x"


def _get_json(url: str, params: Optional[Dict] = None) -> Optional[Dict]:
    """GET + parse JSON via the shared retrying HTTP helper. None on failure."""
    try:
        resp = request_with_retry("GET", url, headers=_UA, params=params, timeout=25)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception:
        return None


def _name_tags(dataset: str) -> List[str]:
    """Tokenize a dataset id into tag words, e.g. 'huggan/anime-faces' ->
    ['huggan', 'anime', 'faces']."""
    parts = re.split(r"[/\-_]+", dataset.lower())
    return [p for p in parts if len(p) > 1]


def _resolve_dataset(query: str) -> Optional[str]:
    """Map a query to a loadable image dataset id.

    A query containing '/' and no spaces is treated as an explicit id. Anything
    else is a Hub search; the first candidate that the datasets-server can serve
    AND that has an Image column wins.
    """
    q = query.strip()
    if "/" in q and " " not in q:
        return q

    results = _get_json(HF_SEARCH, {
        "search": q, "limit": 20, "sort": "downloads", "direction": -1,
    })
    if not isinstance(results, list):
        return None
    for d in results:
        did = d.get("id")
        if not did:
            continue
        cfg_split = _first_config_split(did)
        if not cfg_split:
            continue
        config, split = cfg_split
        if _image_columns(did, config, split):
            return did
    return None


def _first_config_split(dataset: str) -> Optional[Tuple[str, str]]:
    """Return (config, split) for a dataset, preferring a 'train'/'default'
    combo. None if the datasets-server can't serve it (gated/broken/too big)."""
    data = _get_json(f"{DS_SERVER}/splits",
                     {"dataset": dataset})
    splits = (data or {}).get("splits") or []
    if not splits:
        return None
    # prefer split named train, then config named default
    splits.sort(key=lambda s: (s.get("split") != "train",
                               s.get("config") != "default"))
    s = splits[0]
    return s.get("config", "default"), s.get("split", "train")


def _features(dataset: str, config: str, split: str) -> List[Dict]:
    data = _get_json(f"{DS_SERVER}/first-rows",
                     {"dataset": dataset, "config": config, "split": split})
    return (data or {}).get("features", []) or []


def _image_columns(dataset: str, config: str, split: str) -> List[str]:
    return [f["name"] for f in _features(dataset, config, split)
            if (f.get("type") or {}).get("_type") == "Image"]


def _classlabel_names(features: List[Dict]) -> Dict[str, List[str]]:
    out = {}
    for f in features:
        t = f.get("type") or {}
        if t.get("_type") == "ClassLabel" and t.get("names"):
            out[f["name"]] = t["names"]
    return out


def _row_caption_tags(row: Dict, classlabels: Dict[str, List[str]]) -> List[str]:
    """Extract tag-worthy text from a row's non-image columns."""
    tags = []
    for key, val in row.items():
        if key not in _CAPTION_KEYS and key.lower() not in _CAPTION_KEYS:
            continue
        if key in classlabels and isinstance(val, int) and 0 <= val < len(classlabels[key]):
            tags.append(str(classlabels[key][val]))
        elif isinstance(val, str) and 0 < len(val) <= 120:
            tags.append(val.strip())
    return tags


def collect_from_hf_images(
    query: str,
    count: int = 20,
    config: Optional[str] = None,
    split: Optional[str] = None,
) -> List[Dict]:
    """Collect up to `count` image rows from a Hugging Face image dataset.

    `query` is a dataset id ('huggan/anime-faces') or free text ('anime faces').
    Returns pixabay-shaped items: {id, title, source, url, tags, width, height}.
    """
    dataset = _resolve_dataset(query)
    if not dataset:
        print(f"ERROR: no loadable HF image dataset for '{query}'")
        return []

    if not (config and split):
        cs = _first_config_split(dataset)
        if not cs:
            print(f"ERROR: datasets-server can't serve '{dataset}' (gated/broken?)")
            return []
        config, split = config or cs[0], split or cs[1]

    features = _features(dataset, config, split)
    img_cols = [f["name"] for f in features
                if (f.get("type") or {}).get("_type") == "Image"]
    if not img_cols:
        print(f"ERROR: '{dataset}' has no Image column (cols: "
              f"{[f['name'] for f in features]})")
        return []
    classlabels = _classlabel_names(features)
    base_tags = _name_tags(dataset)
    free_text = query.strip().lower() if dataset != query.strip() else ""

    print(f"\n[HF-img] {dataset} [{config}/{split}] cols={img_cols} "
          f"-> up to {count} images")

    items: List[Dict] = []
    offset = 0
    seen_total = None
    while len(items) < count:
        if seen_total is not None and offset >= seen_total:
            break
        length = min(_ROWS_PER_REQ, count - len(items))
        data = _get_json(f"{DS_SERVER}/rows", {
            "dataset": dataset, "config": config, "split": split,
            "offset": offset, "length": length,
        })
        rows = (data or {}).get("rows") or []
        if not rows:
            break
        seen_total = (data or {}).get("num_rows_total", seen_total)

        for entry in rows:
            row = entry.get("row", {})
            ridx = entry.get("row_idx", offset)
            caption_tags = _row_caption_tags(row, classlabels)
            for col in img_cols:
                cell = row.get(col)
                src = cell.get("src") if isinstance(cell, dict) else None
                if not src:
                    continue
                suffix = f"_{col}" if len(img_cols) > 1 else ""
                tags = base_tags + caption_tags
                if free_text:
                    tags = tags + free_text.split()
                items.append({
                    "id": f"hf_{_slug(dataset)}_{ridx}{suffix}",
                    "title": (caption_tags[0] if caption_tags
                              else f"{dataset} #{ridx}"),
                    "source": "huggingface",
                    "url": src,
                    "thumbnail_url": "",
                    "width": (cell.get("width", 0) if isinstance(cell, dict) else 0),
                    "height": (cell.get("height", 0) if isinstance(cell, dict) else 0),
                    "dataset": dataset,
                    "page_url": f"https://huggingface.co/datasets/{dataset}",
                    "tags": [t for t in tags if t],
                })
                if len(items) >= count:
                    break
            if len(items) >= count:
                break

        offset += len(rows)
        time.sleep(0.2)

    print(f"OK Collected {len(items)} image rows from {dataset}")
    return items[:count]


def download_items(items: List[Dict], content_type: str = "images",
                   limit: Optional[int] = None) -> List[Dict]:
    """Download each image's signed `src` URL locally (retry + image validation).

    Signature matches the other image collectors so the pipeline can call
    `download_items(items, "images")`.
    """
    if limit:
        items = items[:limit]
    asset_subdir = ASSET_DIR / "images"
    print(f"\n[HF-img] Downloading {len(items)} images...")

    for i, item in enumerate(items, 1):
        url = item.get("url")
        if not url:
            item["path"] = None
            continue
        # strip the signed query string before guessing the extension
        clean = url.split("?")[0]
        ext = clean.rsplit(".", 1)[-1].lower()
        if ext not in ("jpg", "jpeg", "png", "webp", "gif", "bmp"):
            ext = "jpg"
        local_path = asset_subdir / f"{item['id']}.{ext}"
        ok = download_file(url, local_path, validate_image=True, timeout=30)
        item["path"] = str(local_path) if ok else None
        print(f"  [{i}/{len(items)}] {item['id'][:40]} "
              f"{'OK' if ok else 'FAIL'}")
        time.sleep(0.15)

    downloaded = [it for it in items if it.get("path")]
    print(f"OK Downloaded {len(downloaded)} images")
    return downloaded


def save_metadata(items: List[Dict]) -> str:
    filename = f"hf_images_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Hugging Face image-dataset collector")
    parser.add_argument("--query", required=True,
                        help="dataset id ('huggan/anime-faces') or free text")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--config")
    parser.add_argument("--split")
    parser.add_argument("--download", action="store_true")

    args = parser.parse_args()
    items = collect_from_hf_images(args.query, count=args.count,
                                   config=args.config, split=args.split)
    if not items:
        print("No images collected")
        return
    if args.download:
        items = download_items(items, "images")
    save_metadata(items)
    print(f"\nOK Done! {len(items)} images ready")


if __name__ == "__main__":
    main()
