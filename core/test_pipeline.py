#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pipeline tests.

Hermetic test mocks the Wikipedia collector and verifies the full wiring:
collect -> notes -> add_asset -> embed -> semantic search -> stats.
One @live test runs the real flow against Wikipedia.
"""

import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "collectors"))

from vault_api import VaultAPI  # noqa: E402
import vault_config  # noqa: E402
import pipeline  # noqa: E402
import wikipedia_collector as wk  # noqa: E402


@pytest.fixture
def api(tmp_path):
    (tmp_path / "_system").mkdir()
    return VaultAPI(vault_root=tmp_path)


FAKE_ARTICLES = [
    {"id": "wiki_1", "title": "Graphic design", "source": "wikipedia",
     "url": "http://wp/1", "content": "Graphic design is the craft of visual communication and layout.",
     "snippet": "", "tags": ["design"], "lang": "en"},
    {"id": "wiki_2", "title": "Typography", "source": "wikipedia",
     "url": "http://wp/2", "content": "Typography is the art of arranging type and letterforms.",
     "snippet": "", "tags": ["design"], "lang": "en"},
    {"id": "wiki_3", "title": "Blank", "source": "wikipedia",
     "url": "http://wp/3", "content": "", "snippet": "", "tags": ["design"], "lang": "en"},
]


def test_ingest_wires_collect_notes_assets_embed(api, tmp_path, monkeypatch):
    monkeypatch.setattr(wk, "collect_from_wikipedia",
                        lambda q, count=5, lang="en": list(FAKE_ARTICLES))

    notes = tmp_path / "notes"
    stats = pipeline.ingest_wikipedia(api, "design", count=5, notes_dir=notes)

    # 3 collected, 1 has empty content -> 2 ingested + embedded
    assert stats == {"collected": 3, "ingested": 2, "embedded": 2}

    # notes written for the 2 non-empty articles
    assert (notes / "graphic-design.md").is_file()
    assert (notes / "typography.md").is_file()

    # assets landed in the vault
    vstats = api.get_stats()
    assert vstats["total_assets"] == 2
    assert vstats["rating_distribution"]["Gut"] == 2


def test_search_after_ingest_ranks(api, tmp_path, monkeypatch):
    monkeypatch.setattr(wk, "collect_from_wikipedia",
                        lambda q, count=5, lang="en": list(FAKE_ARTICLES))
    pipeline.ingest_wikipedia(api, "design", count=5, notes_dir=tmp_path / "n")

    hits = pipeline.search(api, "visual communication layout", top_k=2)
    assert hits[0]["id"] == "wiki_1"          # graphic-design content closest
    assert {h["id"] for h in hits} == {"wiki_1", "wiki_2"}


def test_ingest_no_results(api, tmp_path, monkeypatch):
    monkeypatch.setattr(wk, "collect_from_wikipedia",
                        lambda q, count=5, lang="en": [])
    stats = pipeline.ingest_wikipedia(api, "zzz", notes_dir=tmp_path / "n")
    assert stats == {"collected": 0, "ingested": 0, "embedded": 0}


def test_ingest_without_embed(api, tmp_path, monkeypatch):
    monkeypatch.setattr(wk, "collect_from_wikipedia",
                        lambda q, count=5, lang="en": list(FAKE_ARTICLES))
    stats = pipeline.ingest_wikipedia(api, "design", embed=False,
                                      notes_dir=tmp_path / "n")
    assert stats["ingested"] == 2
    assert stats["embedded"] == 0
    assert pipeline.search(api, "anything") == []   # nothing embedded


def test_ingest_dispatches_arxiv(api, tmp_path, monkeypatch):
    import arxiv_collector as ax
    fake = [{"id": "arxiv_1", "title": "Neural Nets", "source": "arxiv",
             "url": "http://a/1", "content": "Neural networks learn representations.",
             "authors": ["X"], "tags": ["ml"], "categories": ["cs.LG"]}]
    monkeypatch.setattr(ax, "collect_from_arxiv", lambda q, count=5: list(fake))

    stats = pipeline.ingest(api, "arxiv", "ml", count=3, notes_dir=tmp_path / "n")
    assert stats == {"collected": 1, "ingested": 1, "embedded": 1}
    assert (tmp_path / "n" / "neural-nets.md").is_file()
    hits = pipeline.search(api, "neural network representations", top_k=1)
    assert hits[0]["id"] == "arxiv_1"


def test_ingest_dispatches_hf(api, tmp_path, monkeypatch):
    import hf_collector as hf
    fake = [{"id": "hf_org/ds1", "title": "org/ds1", "source": "huggingface",
             "url": "u", "content": "Image classification benchmark dataset.",
             "tags": ["vision"], "hub_tags": ["task:image-classification"]}]
    monkeypatch.setattr(hf, "collect_from_hf", lambda q, count=10: list(fake))

    stats = pipeline.ingest(api, "hf", "vision", count=5, notes_dir=tmp_path / "n")
    assert stats == {"collected": 1, "ingested": 1, "embedded": 1}
    hits = pipeline.search(api, "image classification benchmark", top_k=1)
    assert hits[0]["id"] == "hf_org/ds1"


def test_ingest_unknown_source_raises(api):
    with pytest.raises(ValueError):
        pipeline.ingest(api, "reddit", "x")


def test_all_collectors_write_notes_to_canonical_wiki():
    """Every knowledge collector must resolve NOTES_DIR to the single canonical
    wiki/concepts (vault_config.WIKI_PATH, now under Things/) so the
    ollama/lmstudio/hermes text-context loaders read the same dir the collectors
    write. Regression guard against collectors recomputing the path themselves
    and drifting from config.
    """
    expected = vault_config.WIKI_PATH / "concepts"
    for name in pipeline.SOURCES:
        mod = importlib.import_module(f"{name}_collector")
        assert mod.NOTES_DIR == expected, (
            f"{name}_collector.NOTES_DIR={mod.NOTES_DIR} != {expected}")
        # must live inside the real vault root.
        assert vault_config.VAULT_ROOT in mod.NOTES_DIR.parents
        assert vault_config.VAULT_ROOT.name == "2nd Brain Brain"


def test_ingest_images_indexes_and_closes_comfyui_loop(api, monkeypatch):
    import pixabay_collector as pb
    items = [
        {"id": "pixabay_img_1", "url": "u1", "tags": ["minimal", "white"],
         "source": "pixabay", "title": "minimal white", "width": 100, "height": 80},
        {"id": "pixabay_img_2", "url": "u2", "tags": ["bold"],
         "source": "pixabay", "title": "bold poster", "width": 50, "height": 50},
    ]
    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10: [dict(x) for x in items])

    def fake_dl(its, ct):
        for it in its:
            it["path"] = f"/fake/{it['id']}.jpg"
        return its
    monkeypatch.setattr(pb, "download_items", fake_dl)

    stats = pipeline.ingest_images(api, "pixabay", "minimal", count=5)
    # clip_embedded is 0 here: no CLIP on 32-bit + the fake files aren't on disk.
    assert stats == {"collected": 2, "downloaded": 2, "ingested": 2,
                     "embedded": 2, "clip_embedded": 0}

    # The loop that was dead: ComfyUI query now finds the indexed image.
    res = api.query("comfyui", ["minimal"])
    assert any(d["id"] == "pixabay_img_1" for d in res["data"])

    # And it's reachable by semantic search on title+tags.
    hits = pipeline.search(api, "minimal white", top_k=1)
    assert hits[0]["id"] == "pixabay_img_1"


def test_ingest_images_tagged_with_query(api, monkeypatch):
    # Photo's own tags differ from the search term; ingest must add the query
    # so the image is retrievable by the term it was collected with.
    import pixabay_collector as pb
    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10:
                        [{"id": "pixabay_img_5", "url": "u", "tags": ["sofa", "furniture"],
                          "source": "pixabay", "title": "a couch"}])
    monkeypatch.setattr(pb, "download_items",
                        lambda its, ct: [dict(it, path="/f/x.jpg") for it in its])

    pipeline.ingest_images(api, "pixabay", "minimal design", count=1)
    res = api.query("comfyui", ["minimal design"])
    assert res["data"][0]["id"] == "pixabay_img_5"     # found by collection term
    assert "sofa" in res["data"][0]["tags"]            # photo tags preserved too


def test_ingest_images_skips_failed_downloads(api, monkeypatch):
    import pixabay_collector as pb
    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10:
                        [{"id": "x", "url": "u", "tags": ["a"], "source": "pixabay", "title": "t"}])
    monkeypatch.setattr(pb, "download_items",
                        lambda its, ct: [dict(it, path=None) for it in its])
    stats = pipeline.ingest_images(api, "pixabay", "x", count=1)
    assert stats["downloaded"] == 0 and stats["ingested"] == 0


def test_ingest_images_no_download_indexes_metadata(api, monkeypatch):
    import flickr_collector as fl
    monkeypatch.setattr(fl, "collect_from_flickr",
                        lambda q, count=10:
                        [{"id": "flickr_1", "url": "u", "tags": ["x"], "source": "flickr", "title": "t"}])
    stats = pipeline.ingest_images(api, "flickr", "x", count=1, download=False)
    assert stats["ingested"] == 1 and stats["downloaded"] == 0
    assert api.get_stats()["total_assets"] == 1


def test_ingest_images_unknown_source_raises(api):
    with pytest.raises(ValueError):
        pipeline.ingest_images(api, "reddit", "x")


def test_ingest_videos_indexes_as_video(api, monkeypatch):
    import pixabay_collector as pb
    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10:
                        [{"id": "pixabay_vid_1", "url": "u", "tags": ["ocean"],
                          "source": "pixabay", "title": "ocean waves",
                          "width": 1920, "height": 1080, "duration": 12}])
    monkeypatch.setattr(pb, "download_items",
                        lambda its, ct: [dict(it, path=f"/fake/{it['id']}.mp4") for it in its])

    stats = pipeline.ingest_videos(api, "pixabay", "ocean", count=3)
    assert stats == {"collected": 1, "downloaded": 1, "ingested": 1, "embedded": 1}

    a = api.get_asset("pixabay_vid_1")
    assert a["type"] == "video"
    assert a["metadata"]["duration"] == 12
    # reachable by text semantic search
    assert any(h["id"] == "pixabay_vid_1"
               for h in pipeline.search(api, "ocean waves", top_k=3))


def test_ingest_videos_unknown_source_raises(api):
    with pytest.raises(ValueError):
        pipeline.ingest_videos(api, "youtube", "x")


def test_ingest_videos_empty_collect(api, monkeypatch):
    import pexels_collector as px
    monkeypatch.setattr(px, "collect_from_pexels",
                        lambda q, content_type="images", count=10: [])
    assert pipeline.ingest_videos(api, "pexels", "x") == {
        "collected": 0, "downloaded": 0, "ingested": 0, "embedded": 0}


def test_ingest_images_empty_collect(api, monkeypatch):
    import unsplash_collector as us
    monkeypatch.setattr(us, "collect_from_unsplash", lambda q, count=10: [])
    assert pipeline.ingest_images(api, "unsplash", "x") == {
        "collected": 0, "downloaded": 0, "ingested": 0, "embedded": 0}


@pytest.mark.live
def test_live_end_to_end(api, tmp_path):
    stats = pipeline.ingest_wikipedia(api, "graphic design", count=2,
                                      notes_dir=tmp_path / "notes")
    assert stats["collected"] >= 1
    assert stats["embedded"] >= 1
    hits = pipeline.search(api, "design and layout", top_k=3)
    assert len(hits) >= 1
    assert hits[0]["id"].startswith("wiki_")
