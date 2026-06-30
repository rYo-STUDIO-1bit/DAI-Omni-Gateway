#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Integration tests for unsplash/pexels collectors.

`request_with_retry` and `download_file` (already unit-tested in
test_http_util) are stubbed here; sleeps are patched out. Verifies field
mapping, count capping, the no-API-key guard, and that downloads route through
the validated helper.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import unsplash_collector as us   # noqa: E402
import pexels_collector as px     # noqa: E402
import pixabay_collector as pb    # noqa: E402
import flickr_collector as fl     # noqa: E402


class FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(us.time, "sleep", lambda *_: None)
    monkeypatch.setattr(px.time, "sleep", lambda *_: None)
    monkeypatch.setattr(pb.time, "sleep", lambda *_: None)
    monkeypatch.setattr(fl.time, "sleep", lambda *_: None)


# --- unsplash ---------------------------------------------------------------

def _us_photo(i):
    return {
        "id": f"x{i}", "description": f"d{i}", "alt_description": None,
        "urls": {"regular": f"http://img/{i}.jpg", "thumb": f"http://t/{i}"},
        "width": 100, "height": 100,
        "user": {"name": "Jane", "portfolio_url": "http://jane"},
        "color": "#fff", "collections": [], "likes": 3,
    }


def test_unsplash_no_key_returns_empty(monkeypatch):
    monkeypatch.setattr(us, "UNSPLASH_API_KEY", "")
    assert us.collect_from_unsplash("design", count=5) == []


def test_unsplash_collect_maps_and_caps(monkeypatch):
    monkeypatch.setattr(us, "UNSPLASH_API_KEY", "fake")
    payload = {"results": [_us_photo(i) for i in range(5)]}
    monkeypatch.setattr(us, "request_with_retry",
                        lambda *a, **k: FakeResp(payload))

    out = us.collect_from_unsplash("design", count=3, per_page=30)
    assert len(out) == 3                       # capped
    assert out[0]["id"] == "unsplash_x0"       # id prefixed
    assert out[0]["source"] == "unsplash"
    assert out[0]["url"] == "http://img/0.jpg"


def test_unsplash_stops_on_non_200(monkeypatch):
    monkeypatch.setattr(us, "UNSPLASH_API_KEY", "fake")
    monkeypatch.setattr(us, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=403))
    assert us.collect_from_unsplash("design", count=10) == []


def test_unsplash_download_uses_validated_helper(monkeypatch, tmp_path):
    monkeypatch.setattr(us, "ASSET_DIR", tmp_path)
    calls = {}

    def fake_dl(url, dest, **kw):
        calls["validate"] = kw.get("validate_image")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"\xff\xd8\xffdata")
        return True

    monkeypatch.setattr(us, "download_file", fake_dl)
    imgs = [{"id": "unsplash_x0", "url": "http://img/0.jpg"}]
    out = us.download_images(imgs)
    assert out[0]["path"].endswith("unsplash_x0.jpg")
    assert calls["validate"] is True           # image validation on


def test_unsplash_download_failure_sets_none(monkeypatch, tmp_path):
    monkeypatch.setattr(us, "ASSET_DIR", tmp_path)
    monkeypatch.setattr(us, "download_file", lambda *a, **k: False)
    out = us.download_images([{"id": "unsplash_x0", "url": "http://img/0.jpg"}])
    assert out == []                           # nothing downloaded


# --- pexels -----------------------------------------------------------------

def _px_photo(i):
    return {
        "id": i, "alt": f"a{i}",
        "src": {"original": f"http://p/{i}.jpg", "small": f"http://s/{i}"},
        "width": 10, "height": 10,
        "photographer": "Joe", "photographer_url": "http://joe",
    }


def _px_video(i):
    return {
        "id": i, "width": 1920, "height": 1080, "duration": 12,
        "image": f"http://thumb/{i}",
        "photographer": "Joe", "photographer_url": "http://joe",
        "video_files": [{"link": f"http://v/{i}.mp4"}],
    }


def test_pexels_no_key_returns_empty(monkeypatch):
    monkeypatch.setattr(px, "PEXELS_API_KEY", "")
    assert px.collect_from_pexels("x", count=3) == []


def test_pexels_images_map_and_cap(monkeypatch):
    monkeypatch.setattr(px, "PEXELS_API_KEY", "fake")
    payload = {"photos": [_px_photo(i) for i in range(4)]}
    monkeypatch.setattr(px, "request_with_retry", lambda *a, **k: FakeResp(payload))
    out = px.collect_from_pexels("x", content_type="images", count=2, per_page=80)
    assert len(out) == 2
    assert out[0]["id"] == "pexels_img_0"
    assert out[0]["url"] == "http://p/0.jpg"


def test_pexels_videos_map(monkeypatch):
    monkeypatch.setattr(px, "PEXELS_API_KEY", "fake")
    payload = {"media": [_px_video(7)]}
    monkeypatch.setattr(px, "request_with_retry", lambda *a, **k: FakeResp(payload))
    out = px.collect_from_pexels("x", content_type="videos", count=1)
    assert out[0]["id"] == "pexels_vid_7"
    assert out[0]["url"] == "http://v/7.mp4"
    assert out[0]["duration"] == 12


def test_pexels_video_download_skips_image_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(px, "ASSET_DIR", tmp_path)
    seen = {}
    monkeypatch.setattr(px, "download_file",
                        lambda url, dest, **kw: seen.update(validate=kw.get("validate_image")) or
                        (Path(dest).parent.mkdir(parents=True, exist_ok=True), Path(dest).write_bytes(b"v"), True)[-1])
    out = px.download_items([{"id": "pexels_vid_7", "url": "http://v/7.mp4"}], "videos")
    assert out[0]["path"].endswith("pexels_vid_7.mp4")
    assert seen["validate"] is False           # videos skip image check


# --- pixabay ----------------------------------------------------------------

def _pb_image(i):
    return {
        "id": i, "tags": "minimal, design, white",
        "largeImageURL": f"http://pb/{i}_large.jpg",
        "webformatURL": f"http://pb/{i}_web.jpg",
        "previewURL": f"http://pb/{i}_prev.jpg",
        "imageWidth": 1920, "imageHeight": 1080,
        "user": "Ann", "user_id": 99, "pageURL": f"http://pix/{i}", "likes": 5,
    }


def _pb_video(i):
    return {
        "id": i, "tags": "loop, motion", "duration": 8,
        "pageURL": f"http://pix/{i}",
        "videos": {
            "large": {"url": f"http://pbv/{i}_l.mp4", "width": 1920, "height": 1080},
            "tiny": {"url": f"http://pbv/{i}_t.mp4"},
        },
        "user": "Ann",
    }


def test_pixabay_no_key_returns_empty(monkeypatch):
    monkeypatch.setattr(pb, "PIXABAY_API_KEY", "")
    assert pb.collect_from_pixabay("x", count=3) == []


def test_pixabay_images_map_and_cap(monkeypatch):
    monkeypatch.setattr(pb, "PIXABAY_API_KEY", "fake")
    payload = {"hits": [_pb_image(i) for i in range(4)]}
    monkeypatch.setattr(pb, "request_with_retry", lambda *a, **k: FakeResp(payload))
    out = pb.collect_from_pixabay("x", content_type="images", count=2, per_page=200)
    assert len(out) == 2
    assert out[0]["id"] == "pixabay_img_0"
    assert out[0]["url"] == "http://pb/0_large.jpg"
    assert out[0]["tags"] == ["minimal", "design", "white"]   # split from CSV string


def test_pixabay_per_page_clamped(monkeypatch):
    """per_page must clamp to [3,200]; capture what reaches the API."""
    monkeypatch.setattr(pb, "PIXABAY_API_KEY", "fake")
    captured = {}

    def fake_req(method, url, **kw):
        captured["per_page"] = kw["params"]["per_page"]
        return FakeResp({"hits": [_pb_image(0)]})

    monkeypatch.setattr(pb, "request_with_retry", fake_req)
    pb.collect_from_pixabay("x", count=1, per_page=9999)
    assert captured["per_page"] == 200


def test_pixabay_videos_map(monkeypatch):
    monkeypatch.setattr(pb, "PIXABAY_API_KEY", "fake")
    payload = {"hits": [_pb_video(7)]}
    monkeypatch.setattr(pb, "request_with_retry", lambda *a, **k: FakeResp(payload))
    out = pb.collect_from_pixabay("x", content_type="videos", count=1)
    assert out[0]["id"] == "pixabay_vid_7"
    assert out[0]["url"] == "http://pbv/7_l.mp4"       # picks large stream
    assert out[0]["duration"] == 8


def test_pixabay_stops_on_non_200(monkeypatch):
    monkeypatch.setattr(pb, "PIXABAY_API_KEY", "fake")
    monkeypatch.setattr(pb, "request_with_retry",
                        lambda *a, **k: FakeResp({}, status_code=429))
    assert pb.collect_from_pixabay("x", count=10) == []


# --- flickr -----------------------------------------------------------------

def _fl_photo(i):
    return {
        "id": str(1000 + i), "title": f"Photo {i}", "owner": "12@N0",
        "ownername": "Sam", "tags": "minimal white design",
        "url_o": f"http://fl/{i}_o.jpg", "width_o": 4000, "height_o": 3000,
        "url_l": f"http://fl/{i}_l.jpg", "url_m": f"http://fl/{i}_m.jpg",
    }


def _fl_ok(photos):
    return {"stat": "ok", "photos": {"photo": photos}}


def test_flickr_no_key_returns_empty(monkeypatch):
    monkeypatch.setattr(fl, "FLICKR_API_KEY", "")
    assert fl.collect_from_flickr("x", count=3) == []


def test_flickr_maps_and_caps(monkeypatch):
    monkeypatch.setattr(fl, "FLICKR_API_KEY", "fake")
    payload = _fl_ok([_fl_photo(i) for i in range(4)])
    monkeypatch.setattr(fl, "request_with_retry", lambda *a, **k: FakeResp(payload))
    out = fl.collect_from_flickr("x", count=2, per_page=100)
    assert len(out) == 2
    assert out[0]["id"] == "flickr_1000"
    assert out[0]["url"] == "http://fl/0_o.jpg"          # prefers original
    assert out[0]["tags"] == ["minimal", "white", "design"]
    assert out[0]["author"] == "Sam"


def test_flickr_stat_fail_returns_empty(monkeypatch):
    monkeypatch.setattr(fl, "FLICKR_API_KEY", "fake")
    monkeypatch.setattr(fl, "request_with_retry",
                        lambda *a, **k: FakeResp({"stat": "fail", "message": "bad key"}))
    assert fl.collect_from_flickr("x", count=5) == []


def test_flickr_falls_back_to_large_url(monkeypatch):
    monkeypatch.setattr(fl, "FLICKR_API_KEY", "fake")
    photo = _fl_photo(0)
    del photo["url_o"]                                    # no original
    monkeypatch.setattr(fl, "request_with_retry",
                        lambda *a, **k: FakeResp(_fl_ok([photo])))
    out = fl.collect_from_flickr("x", count=1)
    assert out[0]["url"] == "http://fl/0_l.jpg"           # falls back to large
