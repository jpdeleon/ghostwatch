"""Direct lookups use acquisition dates, not archive publication dates."""

import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import search_imagery_points as points  # noqa: E402


def test_nearest_archives_straddle_window_end_without_claiming_capture_dates():
    items = [{"archive_date": value} for value in ["2020-01-01", "2020-04-01", "2020-07-01"]]
    assert points.nearby_releases(items, date(2020, 4, 1)) == items[:2]
    assert points.nearby_releases(items, date(2019, 1, 1)) == items[:1]
    assert points.nearby_releases(items, date(2021, 1, 1)) == items[-1:]


@pytest.mark.parametrize("attrs", [{"SRC_DATE": 20200203}, None])
def test_direct_point_metadata_is_cached_and_preserves_actual_date(tmp_path, monkeypatch, attrs):
    calls = []
    data = {"features": [{"attributes": attrs}] if attrs is not None else []}

    def request(url, **kwargs):
        calls.append(kwargs["params"])
        return SimpleNamespace(json=lambda: data)

    monkeypatch.setattr(points.review, "request", request)
    row = {"category": "new_roads", "contractId": "fixture", "longitude": 121, "latitude": 14}
    item = {
        "release_id": "archive",
        "archive_date": "2022-01-01",
        "metadataLayerUrl": "https://example.invalid",
        "itemURL": "unused",
    }
    result = points.lookup(row, item, tmp_path)
    assert points.lookup(row, item, tmp_path) == result
    assert len(calls) == 1 and calls[0]["geometryType"] == "esriGeometryPoint"
    if attrs:
        assert result["capture_date"] == "2020-02-03"
        assert result["archive_date"] == "2022-01-01"
        assert result["discovery_only"] is False
    else:
        assert result is None
