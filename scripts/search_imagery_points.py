"""Look up exact-point imagery dates when bulk footprint discovery is incomplete."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
from datetime import UTC, date, datetime
from pathlib import Path

import prepare_imagery_review as review


def nearby_releases(items: list[dict], end: date) -> list[dict]:
    earlier = [v for v in items if date.fromisoformat(v["archive_date"]) < end]
    later = [v for v in items if date.fromisoformat(v["archive_date"]) >= end]
    return (earlier[-1:] if earlier else []) + (later[:1] if later else [])


def lookup(row: dict, item: dict, out: Path, zoom: int = 18) -> dict | None:
    url = f"{item['metadataLayerUrl']}/{23 - zoom}/query"
    key = f"{row['category']}-{row['contractId']}-{item['release_id']}-z{zoom}"
    path = out / "point-metadata" / f"{key}.json"
    params = {
        "f": "json",
        "where": "1=1",
        "outFields": "*",
        "returnGeometry": "false",
        "geometryType": "esriGeometryPoint",
        "inSR": 4326,
        "geometry": json.dumps(
            {
                "x": float(row["longitude"]),
                "y": float(row["latitude"]),
                "spatialReference": {"wkid": 4326},
            }
        ),
        "spatialRel": "esriSpatialRelIntersects",
    }
    data = (
        json.loads(path.read_text()) if path.exists() else review.request(url, params=params).json()
    )
    if data.get("error"):
        raise ValueError("Exact point metadata query failed")
    if not path.exists():
        review.write_json(path, data)
    if not data.get("features"):
        return None
    attrs = data["features"][0]["attributes"]
    captured = review.capture_date(attrs)
    if captured is None or captured > date.today():
        return None
    return {
        "release_id": item["release_id"],
        "archive_date": item["archive_date"],
        "capture_date": captured.isoformat(),
        "zoom": zoom,
        "attributes": attrs,
        "metadata_url": url,
        "tile_template": item["itemURL"],
        "discovery_only": False,
        "discovery_method": "exact_point_date_search",
        "point_metadata_sha256": review.digest(path),
    }


def search(out: Path, workers: int) -> None:
    packet = json.loads((out / "packet.json").read_text())
    items = review.releases(json.loads((out / "waybackconfig.json").read_text()))
    index = json.loads((out / "metadata-index.json").read_text())
    done = {
        (p["category"], p["contractId"])
        for p in packet["projects"]
        if p["imagery"]["within_windows"]
    }
    rows = [row for row in review.samples() if (row["category"], row["contractId"]) not in done]
    rows.sort(key=lambda p: (p["split"] != "evaluation", p["category"], p["contractId"]))

    def collect(row):
        periods = review.review_windows(row)
        if periods is None:
            return row, [], []
        observations, failures, seen = [], [], set()
        for phase, (start, end) in periods.items():
            for item in nearby_releases(items, end):
                if item["release_id"] in seen:
                    continue
                seen.add(item["release_id"])
                try:
                    value = lookup(row, item, out)
                    if value is not None:
                        observations.append(value)
                        # A matching acquisition is sufficient for this phase.
                        if start <= date.fromisoformat(value["capture_date"]) < end:
                            break
                except Exception as error:
                    failures.append(
                        {
                            "category": row["category"],
                            "contractId": row["contractId"],
                            "release_id": item["release_id"],
                            "zoom": 18,
                            "error_type": type(error).__name__,
                            "reason": str(error)[:250],
                        }
                    )
        return row, observations, failures

    found, failures, queries = {}, [], {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for number, (row, values, errors) in enumerate(pool.map(collect, rows), 1):
            key = f"{row['category']}/{row['contractId']}"
            found[key] = values
            failures.extend(errors)
            for value in values:
                queries[(value["release_id"], 18, "direct_point")] = {
                    "release_id": value["release_id"],
                    "zoom": 18,
                    "mode": "direct_point",
                }
            if number % 10 == 0 or number == len(rows):
                print(
                    f"[point imagery] {number}/{len(rows)}; query failures={len(failures)}",
                    flush=True,
                )
                review.write_json(
                    out / "point-search.partial.json",
                    {
                        "observations": found,
                        "failures": failures,
                        "projects_checked": number,
                    },
                )
    for key, values in found.items():
        values = index["observations"].get(key, []) + values
        index["observations"][key] = list(
            {(v["release_id"], v["zoom"], v["capture_date"]): v for v in values}.values()
        )
    index["failures"] += failures
    index["queried_releases"] += list(queries.values())
    index["point_search_projects_checked"] = len(rows)
    review.write_json(out / "metadata-index.json", index)
    review.write_json(
        out / "point-search.json",
        {
            "kind": "exact_point_imagery_search",
            "publication_ready": False,
            "projects_checked": len(rows),
            "observations": found,
            "failures": failures,
            "search_scope": (
                "Nearest catalog publication before/after each window end; not exhaustive"
            ),
            "completed_at_utc": datetime.now(UTC).isoformat(),
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=6)
    args = parser.parse_args()
    search(args.out, args.workers)
