from types import SimpleNamespace

from vidgen import media


def test_openverse_asks_only_for_photos_we_may_sell_and_modify(tmp_path, monkeypatch):
    """vidgen crops, grades and captions every photo, so NoDerivatives licenses must be filtered out."""
    sent = {}

    def fake_get(url, params, **kwargs):
        sent.update(params)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"results": []})

    monkeypatch.setattr(media.requests, "get", fake_get)

    assert media.MediaFinder(tmp_path, 1080, 1920)._openverse("ocean waves", 0, 5.0) is None
    assert set(sent["license_type"].split(",")) == {"commercial", "modification"}
