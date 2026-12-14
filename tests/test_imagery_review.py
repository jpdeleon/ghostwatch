"""Real-review preparation contracts; these fixtures never assert real construction."""

import concurrent.futures
import io
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from queue import Queue
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prepare_imagery_review as review  # noqa: E402


def project():
    return {
        "category": "new_roads",
        "contractId": "synthetic",
        "split": "evaluation",
        "startDate": "2020-06-01",
        "completionDate": "2021-06-01",
        "latitude": 14.0,
        "longitude": 121.0,
        "description": "SYNTHETIC review fixture",
    }


def record(captured, archive="2025-01-01", zoom=18):
    return {
        "capture_date": captured,
        "archive_date": archive,
        "zoom": zoom,
        "release_id": "synthetic",
        "metadata_url": "https://example.invalid/query",
    }


def test_selection_uses_capture_dates_not_archive_dates_and_picks_both_windows():
    before = record("2020-02-01", archive="2025-01-01")
    after = record("2021-09-01", archive="2025-01-01")
    # Same publication year as construction, but acquired outside both windows.
    irrelevant = record("2015-01-01", archive="2021-01-01")
    pair = review.choose_pair(project(), [before, after, irrelevant], [18, 17])
    assert pair["within_windows"] is True
    assert pair["before"] is before and pair["after"] is after


def test_date_boundaries_exclude_construction_and_interval_ends():
    rows = [record("2020-06-01"), record("2021-06-01"), record("2022-06-02")]
    pair = review.choose_pair(project(), rows, [18])
    assert not pair["within_windows"]
    assert pair["before"] is None and pair["after"] is None
    assert review.review_windows({**project(), "startDate": "bad"}) is None
    assert review.review_windows({**project(), "startDate": "0001-01-01"}) is None


def test_complete_lower_zoom_pair_wins_over_a_single_high_zoom_image():
    values = [
        record("2020-02-01", zoom=18),
        record("2020-02-01", zoom=17),
        record("2021-09-01", zoom=17),
    ]
    pair = review.choose_pair(project(), values, [18, 17])
    assert pair["within_windows"] and pair["zoom"] == 17
    assert pair["before"]["zoom"] == pair["after"]["zoom"] == 17


def test_confirmed_point_acquisition_is_preferred_to_an_unverified_footprint_date():
    exact = {**record("2020-02-01"), "discovery_method": "exact_point_date_search"}
    tentative = record("2020-05-01")
    pair = review.choose_pair(project(), [exact, tentative, record("2021-09-01")], [18])
    assert pair["before"] is exact and pair["within_windows"]


def test_capture_timestamp_is_utc_and_malformed_dates_remain_unknown():
    value = datetime(2020, 2, 1, tzinfo=UTC).timestamp() * 1000
    assert review.capture_date({"SRC_DATE2": value}) == date(2020, 2, 1)
    assert review.capture_date({"SRC_DATE": 20200201}) == date(2020, 2, 1)
    assert review.capture_date({"SRC_DATE2": "bad"}) is None
    assert review.capture_date({}) is None


@pytest.mark.parametrize("zoom", [17, 18])
def test_canvas_georeferencing_roundtrips_the_source_point(zoom):
    point = [121.774, 12.8797]
    pixels = review.pixel_point(*point, zoom)
    assert review.pixel_coordinates(*pixels, zoom) == pytest.approx(point, abs=1e-9)


def test_invalid_service_geometry_does_not_discard_other_valid_footprints(tmp_path, monkeypatch):
    attrs = {"SRC_DATE": 20200201}
    data = {
        "type": "FeatureCollection",
        "features": [
            {"properties": attrs, "geometry": {"type": "Polygon", "coordinates": None}},
            {
                "properties": attrs,
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [120, 13],
                            [122, 13],
                            [122, 15],
                            [120, 15],
                            [120, 13],
                        ]
                    ],
                },
            },
        ],
    }
    monkeypatch.setattr(review, "query_metadata", lambda *args: data)
    item = {
        "release_id": "test",
        "archive_date": "2021-01-01",
        "metadataLayerUrl": "https://example.invalid",
        "itemURL": "https://example.invalid/{level}/{row}/{col}",
    }
    result = review.collect_metadata([item], [project()], tmp_path, [18], 1)
    values = result["observations"]["new_roads/synthetic"]
    assert len(values) == 1 and values[0]["capture_date"] == "2020-02-01"
    assert result["failures"][0]["error_type"] == "invalid_metadata_geometry"


def test_exact_point_metadata_must_match_bulk_lookup(tmp_path, monkeypatch):
    response = SimpleNamespace(json=lambda: {"features": [{"attributes": {"SRC_DATE": 20180101}}]})
    monkeypatch.setattr(review, "request", lambda *args, **kwargs: response)
    with pytest.raises(ValueError, match="differs"):
        review.verify_capture(project(), record("2020-02-01"), tmp_path)


def test_failed_capture_verification_keeps_human_review_and_publication_pending(
    tmp_path, monkeypatch
):
    (tmp_path / "waybackconfig.json").write_text("{}")
    index = {
        "release_count": 1,
        "failures": [],
        "observations": {
            "new_roads/synthetic": [
                record("2020-02-01"),
                record("2021-09-01"),
            ]
        },
    }

    def unavailable(*args):
        raise RuntimeError("source unavailable")

    monkeypatch.setattr(review, "verify_capture", unavailable)
    packet = review.make_packet([project()], index, tmp_path, [18], 1)
    assert packet["human_approval"] == "pending" and packet["publication_ready"] is False
    row = packet["projects"][0]
    assert row["human_review_status"] == "pending"
    assert row["imagery"]["within_windows"] is False
    assert row["imagery"]["reason"] == "image_or_point_metadata_failure"
    assert row["imagery"]["before"]["error"] == "RuntimeError"
    assert row["imagery"]["before"]["capture_date"] == "2020-02-01"
    assert json.loads((tmp_path / "packet.json").read_text())["publication_ready"] is False


def test_recovering_cached_chunks_preserves_missing_query_provenance(tmp_path):
    item = {"release_id": "archive"}
    path = review.metadata_path(tmp_path / "part-0", item, 18)
    feature = {"id": 7, "properties": {"OBJECTID": 7}, "geometry": None}
    review.write_json(path, {"type": "FeatureCollection", "features": [feature]})
    # Two required chunks, only one cached: a recovery must remain incomplete.
    count = review.recover_cached_parts([item], [project()] * 61, tmp_path, [18])
    assert count == 1
    recovered = json.loads(review.metadata_path(tmp_path, item, 18).read_text())
    assert recovered["features"] == [feature]
    assert recovered["query_complete"] is False
    assert recovered["request_failures"] == [{"part": 1, "error_type": "uncached_subquery"}]


def test_retry_incomplete_queries_reuses_successful_chunks(tmp_path, monkeypatch):
    item = {"release_id": "archive", "metadataLayerUrl": "https://example.invalid"}
    existing = {"id": 7, "properties": {"OBJECTID": 7}, "geometry": None}
    recovered = {"id": 8, "properties": {"OBJECTID": 8}, "geometry": None}
    review.write_json(
        review.metadata_path(tmp_path / "part-0", item, 18),
        {"type": "FeatureCollection", "features": [existing]},
    )
    review.recover_cached_parts([item], [project()] * 61, tmp_path, [18])
    calls = []

    def request(url, **kwargs):
        calls.append(json.loads(kwargs["params"]["geometry"])["points"])
        return SimpleNamespace(json=lambda: {"type": "FeatureCollection", "features": [recovered]})

    monkeypatch.setattr(review, "request", request)
    unchanged = review.query_metadata(item, 18, [project()] * 61, tmp_path)
    assert not unchanged["query_complete"] and not calls
    result = review.query_metadata(item, 18, [project()] * 61, tmp_path, True)
    assert result["query_complete"] and not result["request_failures"]
    assert {f["id"] for f in result["features"]} == {7, 8}
    assert len(calls) == 1 and len(calls[0]) == 1


def test_broader_search_keeps_exact_user_approved_images(tmp_path):
    row = project()
    image = tmp_path / "pixels.png"
    image.write_bytes(b"test-only pixels")
    sha = review.digest(image)
    prior = {
        "category": row["category"],
        "contractId": row["contractId"],
        "sample": row,
        "imagery": {
            "within_windows": True,
            "before": {"image": image.name, "image_sha256": sha},
            "after": {"image": image.name, "image_sha256": sha},
        },
    }
    review.write_json(tmp_path / "packet.json", {"projects": [prior]})
    review.write_json(
        tmp_path / "user-decisions.json",
        {
            "projects": [
                {
                    "category": row["category"],
                    "contractId": row["contractId"],
                    "eligibility_status": "approved",
                    "images_sha": sha + "|" + sha,
                }
            ]
        },
    )
    key = (row["category"], row["contractId"])
    assert review.approved_pairs(tmp_path, [row])[key] == prior
    assert review.approved_pairs(tmp_path, [{**row, "startDate": "2023-01-01"}]) == {}
    image.write_bytes(b"changed pixels")
    assert review.approved_pairs(tmp_path, [row]) == {}


@pytest.mark.parametrize("captured,allowed", [(20200203, True), (20210203, False)])
def test_compact_discovery_dates_are_replaced_only_by_in_window_exact_dates(
    tmp_path, monkeypatch, captured, allowed
):
    response = SimpleNamespace(
        json=lambda: {
            "features": [{"attributes": {"SRC_DATE": captured}}],
        }
    )
    monkeypatch.setattr(review, "request", lambda *args, **kwargs: response)
    candidate = {**record("2020-02-01"), "discovery_only": True}
    if allowed:
        exact = review.verify_capture(project(), candidate, tmp_path, "before")
        assert exact["capture_date"] == "2020-02-03"
        assert exact["discovery_capture_date"] == "2020-02-01"
    else:
        with pytest.raises(ValueError, match="outside"):
            review.verify_capture(project(), candidate, tmp_path, "before")


def test_concurrent_collectors_publish_complete_tiles_from_unique_files(tmp_path, monkeypatch):
    pixels = io.BytesIO()
    Image.new("RGB", (256, 256), "red").save(pixels, format="JPEG")
    content = pixels.getvalue()
    row = {**project(), "category": "bridges"}
    item = {**record("2020-02-01"), "tile_template": "{level}/{row}/{col}", "attributes": {}}
    x, y = review.pixel_point(row["longitude"], row["latitude"], item["zoom"])
    left = int(x // 256) - 1 + int(x % 256 >= 128)
    top = int(y // 256) - 1 + int(y % 256 >= 128)
    first_url = f"18/{top}/{left}"
    destination = tmp_path / "tiles" / "synthetic" / "18" / str(top) / f"{left}.jpg"
    downloads = Barrier(2)
    staged = Queue()
    publish = [Event(), Event()]
    published = Queue()
    replace = Path.replace

    def request(url):
        if url == first_url:
            downloads.wait(timeout=10)
        return SimpleNamespace(content=content)

    def replace_tile(source, target):
        if target == destination:
            ready = Event()
            staged.put((source, ready))
            assert ready.wait(timeout=10)
            result = replace(source, target)
            published.put(source)
            return result
        return replace(source, target)

    monkeypatch.setattr(review, "request", request)
    monkeypatch.setattr(Path, "replace", replace_tile)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(review.imagery, {**row, "contractId": str(i)}, item, "before", tmp_path)
            for i in range(2)
        ]
        try:
            pending = [staged.get(timeout=10), staged.get(timeout=10)]
            publish = [ready for _, ready in pending]
            assert pending[0][0] != pending[1][0]
            assert not destination.exists()
            for temporary, _ in pending:
                assert temporary.parent == destination.parent
                assert temporary.read_bytes() == content
            publish[0].set()
            published.get(timeout=10)
            reader = review.imagery({**row, "contractId": "reader"}, item, "before", tmp_path)
            assert destination.read_bytes() == content
        finally:
            for ready in publish:
                ready.set()
        results = [future.result(timeout=10) for future in futures]

    def unexpected_request(url):
        pytest.fail(f"Cached imagery requested again: {url}")

    monkeypatch.setattr(review, "request", unexpected_request)
    cached = review.imagery({**row, "contractId": "cached"}, item, "before", tmp_path)
    assert all(result["image_sha256"] == cached["image_sha256"] for result in [*results, reader])
    for result in [*results, reader, cached]:
        assert len(result["tiles"]) == 4
        for tile in result["tiles"]:
            assert tile["sha256"] == review.digest(destination)
        with Image.open(tmp_path / result["image"]) as image:
            image.load()
            assert image.size == (512, 512)
    assert not list((tmp_path / "tiles").rglob("*.tmp"))


def test_failed_tile_publication_cleans_up_temporary_file(tmp_path, monkeypatch):
    pixels = io.BytesIO()
    Image.new("RGB", (256, 256)).save(pixels, format="JPEG")
    monkeypatch.setattr(review, "request", lambda url: SimpleNamespace(content=pixels.getvalue()))

    def fail_replace(source, target):
        raise OSError("publication failed")

    monkeypatch.setattr(Path, "replace", fail_replace)
    item = {**record("2020-02-01"), "tile_template": "{level}/{row}/{col}", "attributes": {}}
    with pytest.raises(OSError, match="publication failed"):
        review.imagery(project(), item, "before", tmp_path)
    assert not list((tmp_path / "tiles").rglob("*.tmp"))
    assert not list((tmp_path / "tiles").rglob("*.jpg"))


@pytest.mark.parametrize("existing_index", [False, True])
def test_compact_search_persists_canonical_index_for_reuse(tmp_path, monkeypatch, existing_index):
    (tmp_path / "waybackconfig.json").write_text("{}")
    item = {
        "release_id": "synthetic",
        "archive_date": "2025-01-01",
        "metadataLayerUrl": "https://example.invalid",
        "itemURL": "https://example.invalid/{level}/{row}/{col}",
    }
    detailed = {**record("2020-02-01"), "discovery_only": False}
    if existing_index:
        review.write_json(
            tmp_path / "metadata-index.json",
            {
                "observations": {"new_roads/synthetic": [detailed]},
                "failures": [{"error_type": "previous_failure"}],
                "queried_releases": [{"release_id": "synthetic", "zoom": 18}],
            },
        )
    monkeypatch.setattr(review, "samples", lambda: [project()])
    monkeypatch.setattr(review, "releases", lambda catalog: [item])
    monkeypatch.setattr(
        review,
        "query_metadata",
        lambda *args: {
            "features": [
                {
                    "properties": {"SRC_DATE": 20200201},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[120, 13], [122, 13], [122, 15], [120, 15], [120, 13]]],
                    },
                }
            ],
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "prepare_imagery_review",
            "--out",
            str(tmp_path),
            "--compact",
            "--metadata-only",
            "--zoom",
            "18",
        ],
    )
    review.main()
    canonical = json.loads((tmp_path / "metadata-index.json").read_text())
    compact = json.loads((tmp_path / "metadata-index.compact.json").read_text())
    assert len(compact["observations"]["new_roads/synthetic"]) == 1
    assert compact["observations"]["new_roads/synthetic"][0]["discovery_only"] is True
    if existing_index:
        assert canonical["mode"] == "combined"
        assert canonical["observations"]["new_roads/synthetic"] == [detailed]
        assert canonical["failures"] == [{"error_type": "previous_failure"}]
        assert len(canonical["queried_releases"]) == 2
    else:
        assert canonical == compact

    def unexpected_collection(*args):
        pytest.fail("Index reuse attempted another metadata collection")

    consumed = []
    rendered = []

    def make_packet(rows, index, out, zooms, workers, pairs_only):
        consumed.append(index)
        return {"projects": []}

    monkeypatch.setattr(review, "collect_metadata", unexpected_collection)
    monkeypatch.setattr(review, "make_packet", make_packet)
    monkeypatch.setattr(review, "render_packet", lambda packet, out: rendered.append(packet))
    monkeypatch.setattr(
        sys, "argv", ["prepare_imagery_review", "--out", str(tmp_path), "--reuse-index"]
    )
    review.main()
    assert consumed == [canonical]
    assert rendered == [{"projects": []}]
