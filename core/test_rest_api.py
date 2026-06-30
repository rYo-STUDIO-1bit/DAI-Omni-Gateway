#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for rest_api (FastAPI wrapper).

Uses TestClient + dependency override so a temp-DB VaultAPI is injected;
no live server, no real vault.
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
from vault_api import VaultAPI  # noqa: E402
import rest_api  # noqa: E402


@pytest.fixture
def client(tmp_path):
    (tmp_path / "_system").mkdir()
    api = VaultAPI(vault_root=tmp_path)

    good = tmp_path / "good.txt"
    good.write_text("minimal typography knowledge", encoding="utf-8")
    api.add_asset("a_good", str(good), "image",
                  ["minimal", "typography"], "unsplash", rating="Gut")
    api.add_asset("a_schlecht", "nope.png", "image",
                  ["minimal"], "hf", rating="Schlecht")

    rest_api.app.dependency_overrides[rest_api.get_api] = lambda: api
    yield TestClient(rest_api.app)
    rest_api.app.dependency_overrides.clear()


def test_health(client):
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "comfyui" in body["systems"]
    assert body["ratings"] == ["Sinnlos", "Schlecht", "Brauchbar", "Gut"]


def test_query_by_tags(client):
    r = client.get("/api/v1/comfyui", params={"tags": "minimal,typography",
                                              "min_quality": "Brauchbar"})
    assert r.status_code == 200
    ids = {d["id"] for d in r.json()["data"]}
    assert ids == {"a_good"}


def test_query_quality_filter(client):
    r = client.get("/api/v1/comfyui", params={"tags": "minimal",
                                              "min_quality": "Gut"})
    assert {d["id"] for d in r.json()["data"]} == {"a_good"}


def test_query_text(client):
    r = client.get("/api/v1/comfyui", params={"q": "good.txt",
                                              "min_quality": "Sinnlos"})
    assert {d["id"] for d in r.json()["data"]} == {"a_good"}


def test_query_unknown_system_404(client):
    r = client.get("/api/v1/nope", params={"q": "x"})
    assert r.status_code == 404


def test_query_missing_args_400(client):
    r = client.get("/api/v1/comfyui")
    assert r.status_code == 400


def test_query_bad_limit_422(client):
    r = client.get("/api/v1/comfyui", params={"q": "x", "limit": 0})
    assert r.status_code == 422


def test_stats(client):
    r = client.get("/api/v1/stats")
    assert r.status_code == 200
    assert r.json()["total_assets"] == 2


def test_add_asset(client):
    payload = {"asset_id": "new1", "path": "x.png", "tags": ["bold"],
               "source": "test", "rating": "Gut"}
    r = client.post("/api/v1/assets", json=payload)
    assert r.status_code == 201
    assert r.json()["asset_id"] == "new1"
    # confirm queryable
    r2 = client.get("/api/v1/comfyui", params={"tags": "bold", "min_quality": "Gut"})
    assert {d["id"] for d in r2.json()["data"]} == {"new1"}


def test_add_asset_validation_422(client):
    # empty asset_id violates min_length=1
    r = client.post("/api/v1/assets", json={"asset_id": "", "path": "x"})
    assert r.status_code == 422


def test_rate_asset(client):
    r = client.post("/api/v1/assets/a_good/rate",
                    json={"system": "comfyui", "quality_feedback": "great"})
    assert r.status_code == 200
    stats = client.get("/api/v1/stats").json()
    assert stats["system_usage"]["comfyui"] == 1


def test_set_quality_route(client):
    r = client.put("/api/v1/assets/a_good/quality", json={"rating": "Sinnlos"})
    assert r.status_code == 200
    assert client.get("/api/v1/assets/a_good").json()["rating"] == "Sinnlos"


def test_set_quality_invalid_400(client):
    assert client.put("/api/v1/assets/a_good/quality",
                      json={"rating": "Nope"}).status_code == 400


def test_set_quality_missing_404(client):
    assert client.put("/api/v1/assets/ghost/quality",
                      json={"rating": "Gut"}).status_code == 404


def test_retention_and_cleanup_routes(client):
    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    # an obviously-stale Sinnlos (rated 99 days ago)
    from datetime import datetime, timedelta
    old = (datetime.now() - timedelta(days=99)).isoformat()
    api.add_asset("junk", "nope.png", "image", ["x"], "s",
                  rating="Sinnlos", metadata={"rated_at": old})

    prev = client.get("/api/v1/retention").json()
    assert prev["delete_count"] >= 1

    # dry run leaves it; real run removes it
    assert client.post("/api/v1/cleanup", json={"dry_run": True}).json()["dry_run"] is True
    assert client.get("/api/v1/assets/junk").status_code == 200

    done = client.post("/api/v1/cleanup", json={"dry_run": False}).json()
    assert "junk" in done["deleted"]
    assert client.get("/api/v1/assets/junk").status_code == 404


def test_search_route_ranks(client):
    import embeddings as emb
    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    api.add_asset("loud", "p2", "doc", ["baroque"], "t", rating="Gut")
    emb.embed_and_store(api, "a_good", "minimal clean typography layout")
    emb.embed_and_store(api, "loud", "loud baroque ornate gold")

    r = client.get("/api/v1/search", params={"q": "minimal typography", "top_k": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["data"][0]["id"] == "a_good"


def test_search_route_requires_q(client):
    assert client.get("/api/v1/search").status_code == 422


def test_search_not_captured_as_system(client):
    # /api/v1/search must hit the search route, not query(system="search")
    r = client.get("/api/v1/search", params={"q": "x"})
    assert r.status_code == 200
    assert "data" in r.json()


def test_ingest_endpoint_runs_pipeline(client, monkeypatch, tmp_path):
    sys.path.insert(0, str(Path(__file__).parent / "collectors"))
    import wikipedia_collector as wk

    monkeypatch.setattr(wk, "collect_from_wikipedia", lambda q, count=5, lang="en": [
        {"id": "wiki_1", "title": "Graphic design", "source": "wikipedia",
         "url": "u", "content": "Graphic design is visual communication and layout.",
         "snippet": "", "tags": ["design"], "lang": "en"},
    ])
    monkeypatch.setattr(wk, "NOTES_DIR", tmp_path / "notes")  # avoid real wiki/concepts

    r = client.post("/api/v1/ingest", json={"query": "design", "count": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "wikipedia"
    assert body["ingested"] == 1 and body["embedded"] == 1

    # ingested + embedded -> now retrievable via the search route
    r2 = client.get("/api/v1/search", params={"q": "visual layout communication"})
    assert any(h["id"] == "wiki_1" for h in r2.json()["data"])


def test_ingest_unsupported_source_400(client):
    r = client.post("/api/v1/ingest", json={"source": "reddit", "query": "x"})
    assert r.status_code == 400


def test_ingest_validation_422(client):
    r = client.post("/api/v1/ingest", json={"query": "", "count": 3})
    assert r.status_code == 422


def test_ingest_images_endpoint(client, monkeypatch):
    sys.path.insert(0, str(Path(__file__).parent / "collectors"))
    import pixabay_collector as pb

    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10:
                        [{"id": "pixabay_img_9", "url": "u", "tags": ["minimal"],
                          "source": "pixabay", "title": "minimal", "width": 10, "height": 10}])
    monkeypatch.setattr(pb, "download_items",
                        lambda its, ct: [dict(it, path=f"/fake/{it['id']}.jpg") for it in its])

    r = client.post("/api/v1/ingest/images", json={"source": "pixabay", "query": "minimal"})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "pixabay" and body["ingested"] == 1

    # indexed as a comfyui-queryable image asset
    r2 = client.get("/api/v1/comfyui", params={"tags": "minimal"})
    assert any(d["id"] == "pixabay_img_9" for d in r2.json()["data"])


def test_ingest_images_bad_source_400(client):
    r = client.post("/api/v1/ingest/images", json={"source": "reddit", "query": "x"})
    assert r.status_code == 400


def test_ingest_videos_endpoint(client, monkeypatch):
    sys.path.insert(0, str(Path(__file__).parent / "collectors"))
    import pixabay_collector as pb

    monkeypatch.setattr(pb, "collect_from_pixabay",
                        lambda q, content_type="images", count=10:
                        [{"id": "pixabay_vid_7", "url": "u", "tags": ["waves"],
                          "source": "pixabay", "title": "waves", "width": 10,
                          "height": 10, "duration": 5}])
    monkeypatch.setattr(pb, "download_items",
                        lambda its, ct: [dict(it, path=f"/fake/{it['id']}.mp4") for it in its])

    r = client.post("/api/v1/ingest/videos", json={"source": "pixabay", "query": "waves"})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "pixabay" and body["ingested"] == 1
    assert client.get("/api/v1/assets/pixabay_vid_7").json()["type"] == "video"


def test_ingest_videos_bad_source_400(client):
    r = client.post("/api/v1/ingest/videos", json={"source": "youtube", "query": "x"})
    assert r.status_code == 400


def test_serve_file_video_ok(client, tmp_path, monkeypatch):
    monkeypatch.setattr(rest_api, "_VAULT_ROOT_RESOLVED", tmp_path.resolve())
    vid = tmp_path / "assets" / "videos" / "clip.mp4"
    vid.parent.mkdir(parents=True)
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42")  # mp4-ish header
    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    api.add_asset("vid_ok", str(vid), "video", ["x"], "pixabay", rating="Gut")
    r = client.get("/api/v1/file/vid_ok")
    assert r.status_code == 200
    assert r.content.startswith(b"\x00\x00\x00\x18ftyp")


def test_list_assets_endpoint(client):
    r = client.get("/api/v1/assets")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2                     # a_good + a_schlecht seeded
    assert {a["id"] for a in body["data"]} == {"a_good", "a_schlecht"}


def test_get_asset_endpoint(client):
    assert client.get("/api/v1/assets/a_good").json()["id"] == "a_good"
    assert client.get("/api/v1/assets/missing").status_code == 404


def test_delete_asset_endpoint(client):
    assert client.delete("/api/v1/assets/a_good").status_code == 200
    assert client.delete("/api/v1/assets/a_good").status_code == 404   # gone
    assert client.get("/api/v1/stats").json()["total_assets"] == 1


def test_list_assets_not_captured_as_system(client):
    # /api/v1/assets must hit the list route, not query(system="assets")
    r = client.get("/api/v1/assets")
    assert r.status_code == 200
    assert "data" in r.json() and "limit" in r.json()


def test_cors_header_present(client):
    r = client.get("/api/v1/stats", headers={"Origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") == "*"


def test_cors_preflight_allowed(client):
    r = client.options("/api/v1/ingest", headers={
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "POST",
    })
    assert r.status_code in (200, 204)
    assert r.headers.get("access-control-allow-origin") == "*"


def test_dashboard_serves_html(client):
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "2nd Brain Data Gateway" in r.text
    assert "/api/v1" in r.text          # wired to the API
    assert "ingestImages" in r.text     # image-ingest wired
    assert "/ingest/images" in r.text
    assert "loadAssets" in r.text       # asset list + delete wired


def test_library_serves_html(client):
    r = client.get("/library")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "/api/v1" in r.text          # wired to the API
    assert "/file/" in r.text           # thumbnails hit the file route
    assert "runSearch" in r.text        # semantic search wired


def test_serve_file_ok(client, tmp_path, monkeypatch):
    # the file route validates against the module-level vault root; point it at
    # tmp so a temp image passes the path-safety check
    monkeypatch.setattr(rest_api, "_VAULT_ROOT_RESOLVED", tmp_path.resolve())
    img = tmp_path / "assets" / "pic.jpg"
    img.parent.mkdir(parents=True)
    img.write_bytes(b"\xff\xd8\xff\xe0JFIF-bytes")  # minimal jpeg-ish payload

    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    api.add_asset("img_ok", str(img), "image", ["x"], "pixabay", rating="Gut")

    r = client.get("/api/v1/file/img_ok")
    assert r.status_code == 200
    assert r.content.startswith(b"\xff\xd8\xff")


def test_serve_file_unknown_id_404(client):
    assert client.get("/api/v1/file/nope").status_code == 404


def test_serve_file_non_image_404(client):
    # a_good is type "image" in the fixture but a_schlecht path is missing;
    # add a non-image asset to assert the type guard
    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    api.add_asset("doc1", "note.md", "knowledge", ["t"], "wikipedia", rating="Gut")
    assert client.get("/api/v1/file/doc1").status_code == 404


def test_serve_file_outside_root_403(client, tmp_path, monkeypatch):
    # asset path resolves outside the vault root -> blocked
    monkeypatch.setattr(rest_api, "_VAULT_ROOT_RESOLVED", (tmp_path / "vault").resolve())
    (tmp_path / "vault").mkdir()
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"\xff\xd8\xff")
    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    api.add_asset("escape", str(outside), "image", ["x"], "pixabay", rating="Gut")
    assert client.get("/api/v1/file/escape").status_code == 403


def test_serve_file_missing_on_disk_404(client, tmp_path, monkeypatch):
    monkeypatch.setattr(rest_api, "_VAULT_ROOT_RESOLVED", tmp_path.resolve())
    api = rest_api.app.dependency_overrides[rest_api.get_api]()
    api.add_asset("ghost", str(tmp_path / "gone.jpg"), "image", ["x"], "pixabay", rating="Gut")
    assert client.get("/api/v1/file/ghost").status_code == 404


def test_visual_route_clip_off(client, monkeypatch):
    import embeddings
    monkeypatch.setattr(embeddings, "get_clip_embedder", lambda: None)
    body = client.get("/api/v1/visual", params={"q": "red car"}).json()
    assert body["clip"] is False and body["count"] == 0


def test_visual_route_returns_hits(client, monkeypatch):
    import embeddings
    monkeypatch.setattr(embeddings, "get_clip_embedder", lambda: object())
    monkeypatch.setattr(embeddings, "visual_search",
                        lambda api, q, top_k=24, min_score=0.0: [{"id": "img9", "score": 0.7}])
    body = client.get("/api/v1/visual", params={"q": "red car"}).json()
    assert body["clip"] is True
    assert body["data"][0]["id"] == "img9"


def test_visual_route_not_captured_as_system(client, monkeypatch):
    # /api/v1/visual must hit the visual route, not query(system="visual")
    import embeddings
    monkeypatch.setattr(embeddings, "get_clip_embedder", lambda: None)
    assert client.get("/api/v1/visual", params={"q": "x"}).status_code == 200


def test_visual_similar_route(client, monkeypatch):
    import embeddings
    monkeypatch.setattr(embeddings, "find_similar_images",
                        lambda api, asset_id, top_k=12: [{"id": "near1", "score": 0.9}])
    r = client.get("/api/v1/visual/similar/a_good")
    assert r.status_code == 200
    assert r.json()["data"][0]["id"] == "near1"


def test_visual_similar_unknown_404(client):
    assert client.get("/api/v1/visual/similar/nope").status_code == 404
