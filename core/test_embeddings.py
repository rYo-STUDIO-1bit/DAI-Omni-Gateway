#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for embeddings.py (uses the dependency-free HashingEmbedder)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from vault_api import VaultAPI  # noqa: E402
import embeddings as emb  # noqa: E402


@pytest.fixture
def api(tmp_path):
    (tmp_path / "_system").mkdir()
    return VaultAPI(vault_root=tmp_path)


# --- embedder ---------------------------------------------------------------

def test_hashing_embedder_dim_and_norm():
    e = emb.HashingEmbedder(dim=128)
    v = e.embed("minimal typography design")
    assert len(v) == 128
    norm = sum(x * x for x in v) ** 0.5
    assert norm == pytest.approx(1.0, abs=1e-9)


def test_hashing_embedder_deterministic():
    e = emb.HashingEmbedder()
    assert e.embed("same text here") == e.embed("same text here")


def test_empty_text_is_zero_vector():
    e = emb.HashingEmbedder(dim=64)
    v = e.embed("   !!!  ")  # no alnum tokens
    assert v == [0.0] * 64


def test_stopwords_are_ignored():
    e = emb.HashingEmbedder()
    # "the", "of", "is" are stopwords -> identical vector to the content alone
    assert e.embed("the art of design") == e.embed("art design")


def test_all_stopwords_is_zero_vector():
    e = emb.HashingEmbedder(dim=64)
    assert e.embed("the and is of to a an") == [0.0] * 64


def test_sublinear_tf_dampens_repetition():
    # A word repeated many times should not dominate: its weight is 1+log(n),
    # so a doc spamming "design" stays close to one that mentions it once
    # alongside the same neighbour.
    e = emb.HashingEmbedder()
    spam = e.embed("design " * 20 + "layout")
    once = e.embed("design layout")
    # cosine well above what raw counts would give (raw: layout weight 1/21)
    assert emb.cosine(spam, once) > 0.6


def test_get_embedder_returns_working_embedder():
    # On 32-bit Python sentence-transformers is unavailable -> hashing fallback.
    # On 64-bit with the model installed -> real sentence-transformers backend.
    # Either way get_embedder() must return a usable embedder.
    e = emb.get_embedder()
    assert e.name in ("hashing", "sentence-transformers")
    assert e.dim > 0
    assert len(e.embed("design")) == e.dim


def test_get_embedder_force_hashing():
    # prefer_model=False always yields the dependency-free backend.
    e = emb.get_embedder(prefer_model=False)
    assert e.name == "hashing"
    assert e.dim > 0


# --- cosine -----------------------------------------------------------------

def test_cosine_identical_is_one():
    e = emb.HashingEmbedder()
    v = e.embed("clean minimal layout")
    assert emb.cosine(v, v) == pytest.approx(1.0, abs=1e-9)

def test_cosine_dim_mismatch_raises():
    with pytest.raises(ValueError):
        emb.cosine([1.0, 0.0], [1.0, 0.0, 0.0])


def test_cosine_zero_vector_is_zero():
    assert emb.cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


# --- storage + search -------------------------------------------------------

def test_embed_and_store_unknown_asset_returns_false(api):
    assert emb.embed_and_store(api, "ghost", "text") is False


def test_embed_and_store_then_search(api):
    api.add_asset("min", "p1", "doc", ["minimal"], "t", rating="Gut")
    api.add_asset("loud", "p2", "doc", ["baroque"], "t", rating="Gut")
    assert emb.embed_and_store(api, "min", "minimal clean typography layout")
    assert emb.embed_and_store(api, "loud", "loud baroque ornate gold flourish")

    hits = emb.semantic_search(api, "minimal typography design", top_k=2)
    assert len(hits) == 2
    assert hits[0]["id"] == "min"          # closest term overlap ranks first
    assert hits[0]["score"] >= hits[1]["score"]


def test_search_ignores_unembedded_rows(api):
    api.add_asset("a", "p", "doc", ["x"], "t", rating="Gut")  # no embedding
    assert emb.semantic_search(api, "anything") == []


def test_reindex_all_embeds_every_row(api, tmp_path):
    f = tmp_path / "doc.txt"
    f.write_text("hello world content", encoding="utf-8")
    api.add_asset("withfile", str(f), "doc", ["a"], "t", rating="Gut")
    api.add_asset("nofile", "missing.txt", "doc", ["fallback", "tags"], "t", rating="Gut")

    n = emb.reindex_all(api)
    assert n == 2
    # both now searchable
    assert len(emb.semantic_search(api, "hello world", top_k=5)) == 2


def test_reindex_image_uses_tags_not_file_bytes(api, tmp_path):
    # an image row whose `path` is a binary file must embed from tags/title,
    # never the file's raw bytes (that would poison the vector).
    jpg = tmp_path / "pic.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes(range(256)))
    api.add_asset("img", str(jpg), "image", ["minimal", "poster"], "pixabay",
                  rating="Gut", metadata={"title": "clean minimal poster"})

    emb.reindex_all(api, embedder=emb.HashingEmbedder())
    # the stored vector must equal embedding of "title + tags", not the bytes
    expected = emb.HashingEmbedder().embed("clean minimal poster minimal poster")
    asset = api.get_asset("img")
    import json as _json
    stored = _json.loads(
        __import__("sqlite3").connect(api.db_path)
        .execute("SELECT embeddings FROM assets WHERE id='img'").fetchone()[0]
    )
    assert stored == expected


def test_asset_text_image_skips_binary(tmp_path):
    jpg = tmp_path / "x.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\x00\x01\x02binary")
    text = emb.asset_text("image", str(jpg), '["a","b"]', '{"title":"T"}')
    assert text == "T a b"
    assert "\xff" not in text


def test_min_score_filters(api):
    api.add_asset("a", "p", "doc", ["x"], "t", rating="Gut")
    emb.embed_and_store(api, "a", "completely unrelated vocabulary tokens")
    hits = emb.semantic_search(api, "zzz qqq", top_k=5, min_score=0.99)
    assert hits == []


# --- CLIP / visual search (embedder mocked; 32-bit has no torch/PIL) ---------

class FakeClip:
    """Deterministic CLIP stand-in: a token maps to a one-hot-ish 3-vector so
    cosine ranking is predictable. 'cat'->x, 'dog'->y, else ->z."""
    name = "fake-clip"
    dim = 3

    def _vec(self, s):
        s = (s or "").lower()
        if "cat" in s:
            return [1.0, 0.0, 0.0]
        if "dog" in s:
            return [0.0, 1.0, 0.0]
        return [0.0, 0.0, 1.0]

    def embed_text(self, text):
        return self._vec(text)

    def embed_image(self, path):
        return self._vec(path)


def test_get_clip_embedder_agnostic():
    # None on 32-bit (no torch), a ClipEmbedder on a box with the model.
    e = emb.get_clip_embedder()
    assert e is None or e.name == "clip-ViT-B-32"


def test_clip_embed_and_store_and_visual_search(api):
    api.add_asset("cat1", "cat.jpg", "image", ["a"], "s", rating="Gut")
    api.add_asset("dog1", "dog.jpg", "image", ["b"], "s", rating="Gut")
    fc = FakeClip()
    assert emb.clip_embed_and_store(api, "cat1", "a/cat.jpg", embedder=fc)
    assert emb.clip_embed_and_store(api, "dog1", "a/dog.jpg", embedder=fc)

    hits = emb.visual_search(api, "a photo of a cat", top_k=5, embedder=fc)
    assert hits[0]["id"] == "cat1"
    assert hits[0]["score"] > hits[-1]["score"]


def test_clip_embed_unknown_asset_false(api):
    assert emb.clip_embed_and_store(api, "ghost", "x.jpg", embedder=FakeClip()) is False


def test_clip_store_no_embedder_false(api):
    api.add_asset("i", "i.jpg", "image", [], "s", rating="Gut")
    assert emb.clip_embed_and_store(api, "i", "i.jpg", embedder=None) is False


def test_find_similar_excludes_self(api):
    fc = FakeClip()
    for i in ("cat1", "cat2", "dog1"):
        api.add_asset(i, f"{i}.jpg", "image", [], "s", rating="Gut")
        emb.clip_embed_and_store(api, i, f"{i}.jpg", embedder=fc)
    sim = emb.find_similar_images(api, "cat1", top_k=5)
    ids = [h["id"] for h in sim]
    assert "cat1" not in ids            # self excluded
    assert ids[0] == "cat2"             # other cat ranks first


def test_visual_search_no_clip_returns_empty(api, monkeypatch):
    # When CLIP is unavailable, visual search degrades to empty (not an error).
    monkeypatch.setattr(emb, "get_clip_embedder", lambda: None)
    assert emb.visual_search(api, "anything") == []


def test_image_embeddings_column_exists(api):
    import sqlite3
    cols = {r[1] for r in sqlite3.connect(api.db_path).execute("PRAGMA table_info(assets)")}
    assert "image_embeddings" in cols
