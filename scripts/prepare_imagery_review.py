"""Prepare real, dated independent imagery for blinded AI and human review.

Archive publication dates are never treated as capture dates. All human review
and release-approval fields remain pending. This command produces no predictions.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import io
import json
import math
import re
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests
from experiment_common import digest, read_csv
from PIL import Image, ImageDraw, ImageFont
from shapely.errors import GEOSException
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
CATALOG_URL = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json"


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def request(url: str, *, params=None, data=None) -> requests.Response:
    # curl's wall-clock limit also bounds a slow streamed body. Requests' read
    # timeout alone can leave archive queries running indefinitely.
    command = [
        "curl",
        "--silent",
        "--show-error",
        "--location",
        "--fail",
        "--connect-timeout",
        "10",
        "--max-time",
        "35",
        "--retry",
        "1",
        "--retry-delay",
        "1",
        "--retry-max-time",
        "40",
        "--user-agent",
        "Ghostwatch-independent-imagery-review/1.0",
    ]
    if params is not None:
        command.append("--get")
    for key, value in (data if data is not None else params or {}).items():
        command.extend(["--data-urlencode", f"{key}={value}"])
    command.append(url)
    try:
        result = subprocess.run(command, capture_output=True, timeout=50)
    except subprocess.TimeoutExpired as error:
        raise requests.Timeout(f"Public imagery request exceeded 50 seconds: {url}") from error
    if result.returncode:
        raise requests.RequestException(result.stderr.decode(errors="replace")[:250])
    response = requests.Response()
    response.status_code = 200
    response._content = result.stdout
    response.url = requests.Request("GET", url, params=params).prepare().url
    return response


def samples(root: Path = ROOT) -> list[dict]:
    rows = []
    for category in ["new_roads", "bridges"]:
        path = root / "data/experiments" / category / "sample.csv"
        manifest = json.loads(path.with_suffix(".manifest.json").read_text())
        if digest(path) != manifest["review_sheet_sha256"]:
            raise ValueError("Frozen review sample checksum differs from its manifest")
        for record in read_csv(path).to_dict("records"):
            rows.append({"category": category, **record})
    return rows


def review_windows(row: dict) -> dict | None:
    try:
        start = date.fromisoformat(str(row["startDate"])[:10])
        completion = date.fromisoformat(str(row["completionDate"])[:10])
        if completion < start:
            return None
        return {
            "before": (start - timedelta(days=365), start),
            "after": (completion + timedelta(days=1), completion + timedelta(days=366)),
        }
    except (ValueError, OverflowError):
        return None


def capture_date(attributes: dict) -> date | None:
    # Esri's SRC_DATE2 is UTC epoch milliseconds; SRC_DATE is YYYYMMDD.
    try:
        value = attributes.get("SRC_DATE2")
        if value is not None and value != "":
            return datetime.fromtimestamp(float(value) / 1000, UTC).date()
        value = str(attributes["SRC_DATE"])
        return datetime.strptime(value, "%Y%m%d").date()
    except (ValueError, KeyError, TypeError, OverflowError, OSError):
        return None


def releases(catalog: dict) -> list[dict]:
    result = []
    for rnum, item in catalog.items():
        match = re.search(r"\d{4}-\d{2}-\d{2}", item.get("itemTitle", ""))
        if (
            match
            and date.fromisoformat(match.group()) <= date.today()
            and item.get("metadataLayerUrl")
        ):
            result.append({"release_id": str(rnum), "archive_date": match.group(), **item})
    return sorted(result, key=lambda item: item["archive_date"])


def metadata_path(out: Path, item: dict, zoom: int) -> Path:
    return out / "metadata" / f"{item['release_id']}-z{zoom}.geojson"


def recover_cached_parts(items: list[dict], rows: list[dict], out: Path, zooms: list[int]) -> int:
    recovered = 0
    parts = math.ceil(len(rows) / 60)
    for item in items:
        for zoom in zooms:
            path = metadata_path(out, item, zoom)
            if path.exists():
                continue
            pieces, issues = [], []
            for index in range(parts):
                part = metadata_path(out / f"part-{index}", item, zoom)
                if part.exists():
                    pieces.append(json.loads(part.read_text()))
                else:
                    issues.append({"part": index, "error_type": "uncached_subquery"})
            if not pieces:
                continue
            unique = {
                str(feature.get("id", feature["properties"].get("OBJECTID"))): feature
                for piece in pieces
                for feature in piece["features"]
            }
            write_json(
                path,
                {
                    "type": "FeatureCollection",
                    "features": list(unique.values()),
                    "request_failures": issues,
                    "query_complete": not issues,
                },
            )
            recovered += 1
    return recovered


def query_metadata(
    item: dict,
    zoom: int,
    rows: list[dict],
    out: Path,
    retry_incomplete: bool = False,
    compact: bool = False,
) -> dict:
    path = metadata_path(out / "compact" if compact else out, item, zoom)
    if path.exists():
        cached = json.loads(path.read_text())
        if not retry_incomplete or (
            cached.get("query_complete", True) and not cached.get("request_failures")
        ):
            return cached
    chunk_size = 60
    if len(rows) > chunk_size:
        # GET matches the provider's client, with bounded URL length. Large POST
        # requests can stall even while small GET queries remain available.
        chunks = [rows[index : index + chunk_size] for index in range(0, len(rows), chunk_size)]

        def part(index):
            return query_metadata(
                item,
                zoom,
                chunks[index],
                out / (f"compact-part-{index}" if compact else f"part-{index}"),
                retry_incomplete,
                compact,
            )

        pieces, issues = [], []
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = {pool.submit(part, index): index for index in range(len(chunks))}
            for future in concurrent.futures.as_completed(futures):
                try:
                    pieces.append(future.result())
                except Exception as error:
                    issues.append(
                        {
                            "part": futures[future],
                            "error_type": type(error).__name__,
                            "reason": "Metadata subquery failed; other parts retained",
                        }
                    )
        unique = {
            str(feature.get("id", feature["properties"].get("OBJECTID"))): feature
            for piece in pieces
            for feature in piece["features"]
        }
        data = {
            "type": "FeatureCollection",
            "features": list(unique.values()),
            "request_failures": issues,
            "query_complete": not issues,
        }
        write_json(path, data)
        return data
    payload = {
        "f": "geojson",
        "where": "1=1",
        "geometryType": "esriGeometryMultipoint",
        "geometry": json.dumps(
            {
                "points": [
                    [round(float(r["longitude"]), 6), round(float(r["latitude"]), 6)]
                    if compact
                    else [float(r["longitude"]), float(r["latitude"])]
                    for r in rows
                ],
                "spatialReference": {"wkid": 4326},
            },
            separators=(",", ":") if compact else None,
        ),
        "inSR": "4326",
        "outSR": "4326",
        "outFields": "*",
        "returnGeometry": "true",
        "geometryPrecision": 5 if compact else 7,
        "maxAllowableOffset": 0.001 if compact else 0.00001,
        "spatialRel": "esriSpatialRelIntersects",
        "resultRecordCount": 2000,
    }
    url = f"{item['metadataLayerUrl']}/{23 - zoom}/query"
    data = request(url, params=payload).json()
    if data.get("error") or data.get("type") != "FeatureCollection":
        raise ValueError(f"Metadata service failed for {item['release_id']} zoom {zoom}")
    if data.get("exceededTransferLimit") or data.get("properties", {}).get("exceededTransferLimit"):
        if len(rows) <= 1:
            raise ValueError("Point query exceeds metadata service limit")
        midpoint = len(rows) // 2
        # Recursive batches have separate cache files and preserve all features.
        left = query_metadata(
            item, zoom, rows[:midpoint], out / "batch-a", retry_incomplete, compact
        )
        right = query_metadata(
            item, zoom, rows[midpoint:], out / "batch-b", retry_incomplete, compact
        )
        unique = {
            feature.get("id", str(feature["properties"])): feature
            for feature in left["features"] + right["features"]
        }
        data = {"type": "FeatureCollection", "features": list(unique.values())}
    write_json(path, data)
    return data


def collect_metadata(
    items: list[dict],
    rows: list[dict],
    out: Path,
    zooms: list[int],
    workers: int,
    cached_only: bool = False,
    retry_incomplete: bool = False,
    compact: bool = False,
) -> dict:
    observations = {f"{r['category']}/{r['contractId']}": [] for r in rows}
    failures = []
    jobs = [(item, zoom) for item in items for zoom in zooms]
    if cached_only:
        cache_root = out / "compact" if compact else out
        jobs = [job for job in jobs if metadata_path(cache_root, *job).exists()]

    def collect(job):
        item, zoom = job
        data = query_metadata(item, zoom, rows, out, retry_incomplete, compact)
        features, geometries, invalid = [], [], 0
        for feature in data["features"]:
            try:
                geometry = shape(feature.get("geometry") or {})
                if geometry.is_empty or not geometry.is_valid:
                    raise ValueError("Unusable metadata footprint")
                if compact:
                    # Discovery envelope only: include possible boundary matches.
                    # Every selected date is checked again at the exact source point.
                    geometry = geometry.buffer(0.0015)
            except (GEOSException, ValueError, TypeError, AttributeError):
                invalid += 1
                continue
            features.append(feature)
            geometries.append(geometry)
        tree = STRtree(geometries)
        found = {}
        for row in rows:
            point = Point(float(row["longitude"]), float(row["latitude"]))
            matches = [int(index) for index in tree.query(point) if geometries[index].covers(point)]
            # Match the official client's first-feature behavior; verify selected
            # images with exact single-point queries before any image review.
            if matches:
                attrs = features[min(matches)]["properties"]
                captured = capture_date(attrs)
                if captured is not None:
                    found[f"{row['category']}/{row['contractId']}"] = {
                        "release_id": item["release_id"],
                        "archive_date": item["archive_date"],
                        "capture_date": captured.isoformat(),
                        "zoom": zoom,
                        "attributes": attrs,
                        "metadata_url": f"{item['metadataLayerUrl']}/{23 - zoom}/query",
                        "tile_template": item["itemURL"],
                        "overlapping_metadata_records": len(matches),
                        "discovery_only": compact,
                    }
        return found, invalid, data.get("request_failures", [])

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(collect, job): job for job in jobs}
        completed = 0
        for future in concurrent.futures.as_completed(futures):
            item, zoom = futures[future]
            try:
                found, invalid, partial_issues = future.result()
                if partial_issues:
                    failures.append(
                        {
                            "release_id": item["release_id"],
                            "zoom": zoom,
                            "error_type": "partial_metadata_query",
                            "reason": (
                                f"{len(partial_issues)} subqueries unavailable; "
                                "valid results retained"
                            ),
                        }
                    )
                if invalid:
                    failures.append(
                        {
                            "release_id": item["release_id"],
                            "zoom": zoom,
                            "error_type": "invalid_metadata_geometry",
                            "reason": (
                                f"{invalid} unusable source footprints skipped; "
                                "valid footprints retained"
                            ),
                        }
                    )
                for key, value in found.items():
                    observations[key].append(value)
            except Exception as error:
                failures.append(
                    {
                        "release_id": item["release_id"],
                        "zoom": zoom,
                        "error_type": type(error).__name__,
                        "reason": str(error)[:250],
                    }
                )
            completed += 1
            if completed % 10 == 0 or completed == len(jobs):
                print(
                    f"[review metadata] {completed}/{len(jobs)}; failures={len(failures)}",
                    flush=True,
                )
                write_json(
                    out
                    / (
                        "metadata-index.compact.partial.json"
                        if compact
                        else "metadata-index.partial.json"
                    ),
                    {"observations": observations, "failures": failures},
                )
    result = {
        "observations": observations,
        "failures": failures,
        "release_count": len({item["release_id"] for item, zoom in jobs}),
        "queried_releases": [
            {
                "release_id": item["release_id"],
                "zoom": zoom,
                "mode": "compact" if compact else "detailed",
            }
            for item, zoom in jobs
        ],
        "cached_only": cached_only,
        "zooms": zooms,
        "mode": "compact" if compact else "detailed",
        "footprint_tolerance_degrees": 0.001 if compact else 0.00001,
    }
    write_json(out / ("metadata-index.compact.json" if compact else "metadata-index.json"), result)
    return result


def choose_pair(row: dict, records: list[dict], zooms: list[int]) -> dict:
    windows = review_windows(row)
    if windows is None:
        return {
            "before": None,
            "after": None,
            "within_windows": False,
            "reason": "invalid_construction_dates",
        }
    options = []
    for zoom in zooms:
        values = [record for record in records if record["zoom"] == zoom]
        selected = {}
        for name, (start, end) in windows.items():
            usable = [
                record
                for record in values
                if start <= date.fromisoformat(record["capture_date"]) < end
            ]
            exact = [
                record
                for record in usable
                if record.get("discovery_method") == "exact_point_date_search"
            ]
            if exact:
                # Prefer an actual acquisition at this point to a footprint-only
                # candidate that can describe a neighboring acquisition.
                usable = exact
            # Nearest before start / earliest after completion reduces ambiguity.
            usable.sort(key=lambda record: (record["capture_date"], record["archive_date"]))
            selected[name] = (usable[-1] if name == "before" else usable[0]) if usable else None
        quality = sum(value is not None for value in selected.values())
        options.append((quality, zoom, selected))
    _, zoom, selected = max(options, key=lambda option: (option[0], option[1]))
    return {
        **selected,
        "zoom": zoom,
        "within_windows": all(selected.values()),
        "reason": "dated_pair_available"
        if all(selected.values())
        else "no_qualifying_capture_pair_found",
        "windows": {
            name: [start.isoformat(), end.isoformat()] for name, (start, end) in windows.items()
        },
    }


def verify_capture(row: dict, record: dict, out: Path, phase: str | None = None) -> dict:
    key = f"{row['category']}-{row['contractId']}-{record['release_id']}-z{record['zoom']}"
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
    if path.exists():
        data = json.loads(path.read_text())
    else:
        response = request(record["metadata_url"], params=params)
        data = response.json()
        if data.get("error"):
            raise ValueError("Point metadata query failed")
        write_json(path, data)
    if not data.get("features"):
        raise ValueError("Exact point query found no acquisition metadata")
    attributes = data["features"][0]["attributes"]
    captured = capture_date(attributes)
    if captured is None:
        raise ValueError("Exact point capture date is unknown")
    if record.get("discovery_only"):
        windows = review_windows(row)
        if (
            not windows
            or phase not in windows
            or not (windows[phase][0] <= captured < windows[phase][1])
        ):
            raise ValueError("Exact point capture date is outside the required review window")
    elif captured.isoformat() != record["capture_date"]:
        raise ValueError("Exact point capture date differs from bulk footprint lookup")
    return {
        **record,
        "discovery_capture_date": record["capture_date"],
        "capture_date": captured.isoformat(),
        "attributes": attributes,
        "source_url": requests.Request("GET", record["metadata_url"], params=params).prepare().url,
        "point_metadata_sha256": digest(path),
    }


def pixel_point(longitude: float, latitude: float, zoom: int) -> tuple[float, float]:
    scale = 256 * 2**zoom
    x = (longitude + 180) / 360 * scale
    y = (1 - math.asinh(math.tan(math.radians(latitude))) / math.pi) / 2 * scale
    return x, y


def pixel_coordinates(x: float, y: float, zoom: int) -> list[float]:
    scale = 256 * 2**zoom
    return [
        x / scale * 360 - 180,
        math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / scale)))),
    ]


def imagery(row: dict, record: dict, name: str, out: Path) -> dict:
    zoom = record["zoom"]
    x, y = pixel_point(float(row["longitude"]), float(row["latitude"]), zoom)
    side = 4 if row["category"] == "new_roads" else 2
    left = math.floor(x / 256) - side // 2 + int(x % 256 >= 128)
    top = math.floor(y / 256) - side // 2 + int(y % 256 >= 128)
    mosaic = Image.new("RGB", (256 * side, 256 * side))
    tiles = []
    for tile_y in range(top, top + side):
        for tile_x in range(left, left + side):
            path = out / "tiles" / record["release_id"] / str(zoom) / str(tile_y) / f"{tile_x}.jpg"
            url = (
                record["tile_template"]
                .replace("{level}", str(zoom))
                .replace("{row}", str(tile_y))
                .replace("{col}", str(tile_x))
            )
            if not path.exists():
                response = request(url)
                image = Image.open(io.BytesIO(response.content))
                image.load()
                if image.size != (256, 256):
                    raise ValueError("Unexpected imagery tile size")
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = None
                try:
                    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
                        temporary = Path(stream.name)
                        stream.write(response.content)
                    temporary.replace(path)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
            with Image.open(path) as image:
                mosaic.paste(image.convert("RGB"), ((tile_x - left) * 256, (tile_y - top) * 256))
            tiles.append({"url": url, "sha256": digest(path)})
    destination = out / "imagery" / row["category"] / row["contractId"] / f"{name}.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    mosaic.save(destination)
    return {
        **record,
        "image": str(destination.relative_to(out)),
        "image_sha256": digest(destination),
        "image_width": side * 256,
        "image_height": side * 256,
        "pixel_origin": [left * 256, top * 256],
        "point_pixel": [x - left * 256, y - top * 256],
        "bounds": [
            pixel_coordinates(left * 256, (top + side) * 256, zoom),
            pixel_coordinates((left + side) * 256, top * 256, zoom),
        ],
        "attribution": "Esri World Imagery Wayback / "
        + str(record["attributes"].get("NICE_DESC", "")),
        "tiles": tiles,
        "date_scope": (
            "Acquisition metadata verified at the DPWH point; "
            "surrounding mosaic may include other acquisitions."
        ),
    }


def approved_pairs(out: Path, rows: list[dict]) -> dict:
    """Retain the exact reviewed pixels when a broader search finds alternatives."""
    packet_path, decision_path = out / "packet.json", out / "user-decisions.json"
    if not packet_path.exists() or not decision_path.exists():
        return {}
    packet = json.loads(packet_path.read_text())
    decisions = json.loads(decision_path.read_text())
    frozen = {(p["category"], p["contractId"]): p for p in rows}
    previous = {(p["category"], p["contractId"]): p for p in packet["projects"]}
    reusable = {}
    for decision in decisions.get("projects", []):
        key = (decision["category"], decision["contractId"])
        old = previous.get(key)
        if (
            decision.get("eligibility_status") != "approved"
            or old is None
            or old["sample"] != frozen.get(key)
            or not old["imagery"]["within_windows"]
        ):
            continue
        images = [old["imagery"].get(name) or {} for name in ["before", "after"]]
        if "|".join(i.get("image_sha256", "") for i in images) != decision["images_sha"]:
            continue
        valid = True
        for item in images:
            path = (out / item.get("image", "")).resolve()
            if (
                not path.is_relative_to(out.resolve())
                or not path.is_file()
                or digest(path) != item["image_sha256"]
            ):
                valid = False
                break
        if valid:
            reusable[key] = old
    return reusable


def make_packet(
    rows: list[dict],
    index: dict,
    out: Path,
    zooms: list[int],
    workers: int,
    pairs_only: bool = False,
) -> dict:
    reusable = approved_pairs(out, rows)

    def collect(row):
        previous = reusable.get((row["category"], row["contractId"]))
        if previous is not None:
            return {
                **previous,
                "imagery": {**previous["imagery"], "reused_approved_pair": True},
            }
        pair = choose_pair(
            row, index["observations"].get(f"{row['category']}/{row['contractId']}", []), zooms
        )
        result = {
            "category": row["category"],
            "contractId": row["contractId"],
            "split": row["split"],
            "sample": row,
            "human_review_status": "pending",
            "imagery": pair,
        }
        if pairs_only and not pair["within_windows"]:
            result["imagery"]["retrieval_note"] = "Images not fetched without a complete dated pair"
            return result
        for name in ["before", "after"]:
            if pair[name] is not None:
                try:
                    verified = verify_capture(row, pair[name], out, name)
                    result["imagery"][name] = imagery(row, verified, name, out)
                except Exception as error:
                    result["imagery"]["within_windows"] = False
                    result["imagery"]["reason"] = "image_or_point_metadata_failure"
                    result["imagery"][name] = {
                        **pair[name],
                        "error": type(error).__name__,
                        "reason": str(error)[:250],
                    }
        return result

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for value in pool.map(collect, rows):
            results.append(value)
            if len(results) % 10 == 0 or len(results) == len(rows):
                print(f"[review imagery] {len(results)}/{len(rows)}", flush=True)
                write_json(out / "packet.partial.json", {"projects": results})
    packet = {
        "schema_version": 1,
        "kind": "independent_imagery_review_packet",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "publication_ready": False,
        "human_approval": "pending",
        "catalog_sha256": digest(out / "waybackconfig.json"),
        "collector_sha256": digest(Path(__file__)),
        "frozen_samples": {
            category: {
                "sample_sha256": digest(ROOT / "data/experiments" / category / "sample.csv"),
                "manifest_sha256": digest(
                    ROOT / "data/experiments" / category / "sample.manifest.json"
                ),
            }
            for category in ["new_roads", "bridges"]
        },
        "metadata_release_count": index["release_count"],
        "metadata_queries": index.get("queried_releases", []),
        "search_scope": "Recorded archive/zoom queries only; not exhaustive imagery availability",
        "metadata_failures": index["failures"],
        "projects": results,
    }
    write_json(out / "packet.json", packet)
    # A compact table is useful even for dates/locations without usable imagery.
    with (out / "imagery-availability.csv").open("w", newline="") as handle:
        fields = [
            "category",
            "contractId",
            "split",
            "description",
            "pair_available",
            "before_capture",
            "after_capture",
            "reason",
            "human_review_status",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for value in results:
            pair = value["imagery"]
            writer.writerow(
                {
                    "category": value["category"],
                    "contractId": value["contractId"],
                    "split": value["split"],
                    "description": value["sample"]["description"],
                    "pair_available": pair["within_windows"],
                    "reason": pair["reason"],
                    "before_capture": (pair.get("before") or {}).get("capture_date", ""),
                    "after_capture": (pair.get("after") or {}).get("capture_date", ""),
                    "human_review_status": "pending",
                }
            )
    return packet


def render_packet(packet: dict, out: Path) -> None:
    findings = out / "ai-findings.json"
    ai = json.loads(findings.read_text()) if findings.exists() else {}
    decisions = out / "user-decisions.json"
    decision = json.loads(decisions.read_text()) if decisions.exists() else None
    template = Path(__file__).with_name("imagery_review_viewer.html").read_text()
    for placeholder, value in [
        ("__PACKET_JSON__", packet),
        ("__AI_JSON__", ai),
        ("__USER_DECISION_JSON__", decision),
    ]:
        template = template.replace(
            placeholder, json.dumps(value, allow_nan=False).replace("<", "\\u003c")
        )
    (out / "index.html").write_text(template)
    font_path = "/System/Library/Fonts/Supplemental/Arial.ttf"
    font = (
        ImageFont.truetype(font_path, 18) if Path(font_path).exists() else ImageFont.load_default()
    )
    usable = [p for p in packet["projects"] if p["imagery"]["within_windows"]]
    (out / "contact-sheets").mkdir(exist_ok=True)
    for previous in (out / "contact-sheets").glob("pairs-*.jpg"):
        previous.unlink()
    for offset in range(0, len(usable), 3):
        sheet = Image.new("RGB", (1040, 3 * 630), "#101820")
        draw = ImageDraw.Draw(sheet)
        for row, project in enumerate(usable[offset : offset + 3]):
            top = row * 630
            draw.text(
                (8, top + 6),
                f"{project['category']} {project['contractId']} | "
                f"{project['sample']['region']} | {project['split']}",
                font=font,
                fill="white",
            )
            description = project["sample"]["description"]
            draw.text((8, top + 30), description[:115], font=font, fill="#bbcbd7")
            for column, name in enumerate(["before", "after"]):
                item = project["imagery"][name]
                with Image.open(out / item["image"]) as raw:
                    image = raw.convert("RGB")
                    image.thumbnail((512, 512))
                    sheet.paste(image, (8 + column * 520, top + 96))
                    x, y = item["point_pixel"]
                    factor = image.width / item["image_width"]
                    x, y = 8 + column * 520 + x * factor, top + 96 + y * factor
                    draw.line((x - 6, y, x + 6, y), fill="#ff4d5b", width=2)
                    draw.line((x, y - 6, x, y + 6), fill="#ff4d5b", width=2)
                draw.text(
                    (8 + column * 520, top + 56),
                    f"{name.upper()} capture {item['capture_date']} | z{item['zoom']}",
                    font=font,
                    fill="white",
                )
            draw.text(
                (8, top + 610),
                "Red cross: unverified DPWH point. AI review only; human approval pending.",
                font=font,
                fill="#ffc56d",
            )
        sheet.save(out / "contact-sheets" / f"pairs-{offset // 3 + 1:03d}.jpg", quality=94)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--zoom", type=int, action="append", choices=range(15, 20))
    parser.add_argument("--metadata-only", action="store_true")
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Generalized candidate footprints; exact point dates remain mandatory",
    )
    parser.add_argument("--reuse-index", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    parser.add_argument(
        "--retry-incomplete",
        action="store_true",
        help="Retry failed metadata chunks while preserving completed cached requests",
    )
    parser.add_argument(
        "--pairs-only",
        action="store_true",
        help="Fetch complete date-matched pairs first; retain every frozen row",
    )
    parser.add_argument(
        "--cached-only",
        action="store_true",
        help="Reindex all completed cached queries without additional network calls",
    )
    parser.add_argument(
        "--annual",
        action="store_true",
        help="Start with the latest archive in each year; search is not exhaustive",
    )
    args = parser.parse_args()
    if args.retry_incomplete and (args.cached_only or args.reuse_index or args.render_only):
        parser.error("--retry-incomplete requires live metadata queries")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.render_only:
        render_packet(json.loads((out / "packet.json").read_text()), out)
        return
    catalog_path = out / "waybackconfig.json"
    if not catalog_path.exists():
        write_json(catalog_path, request(CATALOG_URL).json())
    catalog = json.loads(catalog_path.read_text())
    rows = samples()
    zooms = args.zoom or [18, 17]
    items = releases(catalog)
    if args.annual:
        years = {item["archive_date"][:4]: item for item in items}
        items = list(years.values())
    items = list(reversed(items))
    if args.cached_only and not args.compact:
        print("Recovered partial query collections:", recover_cached_parts(items, rows, out, zooms))
    previous = (
        json.loads((out / "metadata-index.json").read_text())
        if args.compact and (out / "metadata-index.json").exists()
        else None
    )
    index = (
        json.loads((out / "metadata-index.json").read_text())
        if args.reuse_index
        else collect_metadata(
            items,
            rows,
            out,
            zooms,
            args.workers,
            args.cached_only,
            args.retry_incomplete,
            args.compact,
        )
    )
    if args.compact and previous is not None and not args.reuse_index:
        for key, records in previous["observations"].items():
            # Prefer the detailed footprint when both modes find the same date.
            values = index["observations"].get(key, []) + records
            unique = {(v["release_id"], v["zoom"], v["capture_date"]): v for v in values}
            index["observations"][key] = list(unique.values())
        index["failures"] = previous["failures"] + index["failures"]
        queries = previous.get("queried_releases", []) + index["queried_releases"]
        unique = {(v["release_id"], v["zoom"], v.get("mode", "detailed")): v for v in queries}
        index["queried_releases"] = list(unique.values())
        index["release_count"] = len({v["release_id"] for v in queries})
        index["mode"] = "combined"
    if not args.reuse_index:
        write_json(out / "metadata-index.json", index)
    if not args.metadata_only:
        packet = make_packet(rows, index, out, zooms, args.workers, args.pairs_only)
        render_packet(packet, out)
        print(
            "Dated imagery pairs:",
            sum(row["imagery"]["within_windows"] for row in packet["projects"]),
        )


if __name__ == "__main__":
    main()
