#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RSS / Atom feed collector.

Fetches any RSS 2.0 or Atom feed and turns each entry into a vault knowledge
asset. No API key required. The feed URL is passed as the `query` argument so
this plugs into the same pipeline interface as the other keyless collectors.

Parsed with the stdlib (xml.etree). HTML in entry bodies is stripped to text.
"""

import re
import json
import time
import html
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

from http_util import request_with_retry
from _env import load_dotenv

load_dotenv()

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

_ATOM_NS = "http://www.w3.org/2005/Atom"
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _slugify(title: str) -> str:
    return _SLUG_RE.sub("-", title.lower()).strip("-") or "untitled"


def _strip_html(raw: str) -> str:
    """Drop tags, unescape entities, collapse whitespace."""
    if not raw:
        return ""
    text = _TAG_RE.sub(" ", raw)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_text(node, *names) -> str:
    """First non-empty child text matching any of `names` (namespace-agnostic)."""
    for child in node:
        if _localname(child.tag) in names and child.text and child.text.strip():
            return child.text.strip()
    return ""


def _atom_link(entry) -> str:
    """Prefer rel=alternate; else first link with an href."""
    fallback = ""
    for child in entry:
        if _localname(child.tag) != "link":
            continue
        href = child.get("href", "")
        if not href:
            continue
        if child.get("rel", "alternate") == "alternate":
            return href
        fallback = fallback or href
    return fallback


def _parse_feed(xml_text: str) -> List[Dict]:
    """Parse an RSS 2.0 or Atom feed into normalized item dicts."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    items: List[Dict] = []
    root_local = _localname(root.tag)

    if root_local == "feed":  # Atom
        for entry in root:
            if _localname(entry.tag) != "entry":
                continue
            title = _find_text(entry, "title")
            link = _atom_link(entry)
            body = _find_text(entry, "summary", "content")
            uid = _find_text(entry, "id") or link or title
            items.append(_make_item(uid, title, link, body,
                                    _find_text(entry, "updated", "published")))
    else:  # RSS 2.0 / RDF: items live under <channel> (or at root for RSS 1.0)
        channel = None
        for child in root:
            if _localname(child.tag) == "channel":
                channel = child
                break
        scope = channel if channel is not None else root
        nodes = list(scope) + (list(root) if channel is not None else [])
        for node in nodes:
            if _localname(node.tag) != "item":
                continue
            title = _find_text(node, "title")
            link = _find_text(node, "link")
            body = _find_text(node, "encoded", "description", "summary")
            uid = _find_text(node, "guid") or link or title
            items.append(_make_item(uid, title, link, body,
                                    _find_text(node, "pubDate", "date")))
    return items


def _make_item(uid: str, title: str, link: str, body: str, published: str) -> Dict:
    title = _WS_RE.sub(" ", html.unescape(title or "")).strip()
    return {
        "id": f"rss_{_slugify(uid or title)}",
        "title": title or "untitled",
        "source": "rss",
        "url": link.strip(),
        "content": _strip_html(body),
        "published": published,
        "tags": [],  # set by collect_from_rss to the feed host
    }


def _feed_tag(feed_url: str) -> str:
    """Derive a stable tag from the feed host (e.g. 'news.ycombinator.com')."""
    m = re.search(r"https?://([^/]+)", feed_url)
    return m.group(1) if m else feed_url


def collect_from_rss(feed_url: str, count: int = 10) -> List[Dict]:
    """Fetch `feed_url` (RSS or Atom) and return its entries. `feed_url` is the
    pipeline `query` argument."""
    print(f"\n[RSS] Fetching '{feed_url}'...")
    headers = {"User-Agent": "2ndBrainVault/1.0 (feed reader)"}

    try:
        resp = request_with_retry(
            "GET", feed_url, headers=headers, timeout=15,
        )
        if resp.status_code != 200:
            print(f"ERROR {resp.status_code}")
            return []

        items = _parse_feed(resp.text)
        tag = _feed_tag(feed_url)
        for item in items:
            item["tags"] = [tag]

        time.sleep(0.3)
        print(f"OK Collected {len(items)} entries")
        return items[:count]

    except Exception as e:
        print(f"ERROR: {e}")
        return []


def save_as_notes(items: List[Dict], notes_dir: Optional[Path] = None) -> List[str]:
    """Write each entry as a Markdown note with frontmatter. Returns paths."""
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
            f"published: {item.get('published', '')}\n"
            f"tags: [{tags}]\n"
            f"id: {item['id']}\n"
            f"---\n\n"
        )
        path.write_text(frontmatter + content + "\n", encoding="utf-8")
        written.append(str(path))

    print(f"OK Wrote {len(written)} notes to {notes_dir}")
    return written


def save_metadata(items: List[Dict]) -> str:
    filename = f"rss_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    filepath = OUTPUT_DIR / filename
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"OK Metadata saved to {filepath}")
    return str(filepath)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="RSS / Atom Feed Collector")
    parser.add_argument("--query", required=True, help="Feed URL (RSS or Atom)")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--notes", action="store_true")

    args = parser.parse_args()
    items = collect_from_rss(args.query, count=args.count)
    if not items:
        print("No entries collected")
        return
    if args.notes:
        save_as_notes(items)
    save_metadata(items)
    print(f"\nOK Done! {len(items)} entries ready")


if __name__ == "__main__":
    main()
