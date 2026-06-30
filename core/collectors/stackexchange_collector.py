#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stack Exchange collector.

Searches a Stack Exchange site (default stackoverflow) via the keyless
Stack Exchange API and turns each question into a vault knowledge asset.
No API key required (anonymous quota applies); JSON (gzip auto-decoded).

API: https://api.stackexchange.com/2.3/search/advanced?q=...&site=stackoverflow
"""

import re
import json
import time
import html
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

from http_util import request_with_retry
from _env import load_dotenv

load_dotenv()

SE_API_URL = "https://api.stackexchange.com/2.3/search/advanced"
OUTPUT_DIR = Path(__file__).parent.parent / "collections"
# Notes dir comes from vault_config.WIKI_PATH (single source of truth, now
# under Things/) so the ollama/lmstudio/hermes text-context loaders read the
# exact dir the collectors write. collectors/ sits one level below
# vault-api/; add the parent to sys.path so the import also works standalone.
import sys
_VAULT_API_DIR = str(Path(__file__).resolve().parent.parent)
if _VAULT_API_DIR not in sys.path:
    sys.path.insert(0, _VAULT_API_DIR)
from vault_config import WIKI_PATH  # noqa: E402
NOTES_DIR = WIKI_PATH / "concepts"
OUTPUT_DIR.mkdir(exist_ok=True, parents=True)
NOTES_DIR.mkdir(exist_ok=True, parents=True)

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _slugify(title: str) -> str:
    return _SLUG_RE.sub("-", title.lower()).strip("-") or "untitled"


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", raw))).strip()


def _map_question(q: Dict, query: str, site: str) -> Dict:
    qid = q.get("question_id", "")
    title = html.unescape((q.get("title") or "").strip())
    body = _strip_html(q.get("body") or "")
    se_tags = [t for t in q.get("tags", []) if t]
    if not body:
        body = (f"{title}. Score {q.get('score', 0)}, "
                f"{q.get('answer_count', 0)} answers, "
                f"{'answered' if q.get('is_answered') else 'unanswered'}. "
                f"Tags: {', '.join(se_tags)}.")
    return {
        "id": f"stackexchange_{site}_{qid}",
        "title": title or f"Question {qid}",
        "source": "stackexchange",
        "url": q.get("link", ""),
        "content": body,
        "tags": [query],
        "se_tags": se_tags,
        "site": site,
        "score": q.get("score", 0),
        "answer_count": q.get("answer_count", 0),
        "is_answered": q.get("is_answered", False),
    }


def collect_from_stackexchange(
    query: str, count: int = 10, site: str = "stackoverflow"
) -> List[Dict]:
    """Search a Stack Exchange `site` for `query`, ranked by relevance."""
    print(f"\n[StackExchange] Searching {site} for '{query}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (knowledge collector)"}

    try:
        resp = request_with_retry(
            "GET", SE_API_URL, headers=headers, timeout=15,
            params={
                "order": "desc",
                "sort": "relevance",
                "q": query,
                "site": site,
                "filter": "withbody",
                "pagesize": count,
            },
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        data = resp.json()
        items_raw = data.get("items", []) if isinstance(data, dict) else []
        if not items_raw:
            print("No results")
            return []

        items = [_map_question(q, query, site) for q in items_raw[:count]]
        time.sleep(0.3)
        print(f"OK Collected {len(items)} questions")
        return items

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each question as a Markdown note with frontmatter. Returns paths."""
    notes_dir = Path(notes_dir) if notes_dir else NOTES_DIR
    notes_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for item in items:
        content = (item.get("content") or "").strip()
        if not content:
            continue
        slug = _slugify(item["title"])
        path = notes_dir / f"{slug}.md"
        tags = ", ".join(item.get("tags", []))
        frontmatter = (
            f"---\n"
            f"title: {item['title']}\n"
            f"source: {item['source']}\n"
            f"url: {item['url']}\n"
            f"score: {item.get('score', 0)}\n"
            f"tags: [{tags}]\n"
            f"id: {item['id']}\n"
            f"---\n\n"
        )
        path.write_text(frontmatter + content + "\n", encoding="utf-8")
        written.append(str(path))

    print(f"OK Wrote {len(written)} notes to {notes_dir}")
    return written


def save_metadata(items: List[Dict]) -> str:
    filename = f"stackexchange_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Stack Exchange Collector")
    parser.add_argument("--query", required=True)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--site", default="stackoverflow")
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_stackexchange(args.query, count=args.count, site=args.site)
    if not items:
        print("No questions collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} questions ready")


if __name__ == "__main__":
    main()
