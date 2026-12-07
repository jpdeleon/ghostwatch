"""Validate human-verified crossing and approach polygons before Earth Engine access."""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from shapely import transform
from shapely.geometry import Point, shape

CROSSING_TYPES = {"water", "flyover", "interchange"}
ROLES = ("crossing", "approach_a", "approach_b")


def polygons(geometry: dict) -> list:
    if geometry.get("type") != "GeometryCollection" or len(geometry.get("geometries", [])) != 3:
        raise ValueError("Geometry needs crossing, approach_a, approach_b polygons in that order")
    shapes = []
    for item in geometry["geometries"]:
        if item.get("type") != "Polygon":
            raise ValueError("Each crossing/approach geometry must be a Polygon")
        for ring in item.get("coordinates", []):
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("Polygon rings must be closed")
            for coord in ring:
                if (
                    len(coord) != 2
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in coord)
                    or not all(math.isfinite(v) for v in coord)
                    or not -180 <= coord[0] <= 180
                    or not -90 <= coord[1] <= 90
                ):
                    raise ValueError("Geometry coordinates must be finite WGS84 longitude/latitude")
        polygon = shape(item)
        if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
            raise ValueError("Invalid or empty crossing/approach polygon")
        shapes.append(polygon)
    return shapes


def verified_geometries(path: Path, approved: pd.DataFrame, max_offset_m: float) -> dict:
    """Validate association near the source point, not a reviewer-edited coordinate.

    Small local distances use an equirectangular projection around the DPWH point.
    Proximity is a sanity check; explicit human association remains mandatory.
    """
    if not math.isfinite(max_offset_m) or max_offset_m <= 0:
        raise ValueError("Maximum geometry offset must be finite and positive")
    data = json.loads(path.read_text())
    if data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        raise ValueError("Geometry file must be a GeoJSON FeatureCollection")
    result = {}
    source = approved.set_index("contractId")
    for feature in data["features"]:
        props = feature.get("properties", {})
        pid = props.get("contractId")
        if feature.get("type") != "Feature" or not isinstance(pid, str) or pid in result:
            raise ValueError("Geometry features need unique string contract IDs")
        if pid not in source.index or props.get("verified_contractId") != pid:
            raise ValueError("Geometry is not associated with an approved contract")
        if props.get("geometry_review_status") != "approved" or any(
            not isinstance(props.get(key), str) or not props[key].strip()
            for key in ["geometry_source", "geometry_reviewer", "geometry_date"]
        ):
            raise ValueError(
                "Geometry needs human verification and source/reviewer/date provenance"
            )
        try:
            reviewed_on = date.fromisoformat(props["geometry_date"])
        except ValueError as exc:
            raise ValueError("Invalid geometry review date") from exc
        if reviewed_on > date.today():
            raise ValueError("Geometry review date cannot be in the future")
        geometry = feature.get("geometry") or {}
        shapes = polygons(geometry)
        row = source.loc[pid]
        lon, lat = float(row.longitude), float(row.latitude)

        def local(coordinates):
            x, y = coordinates.T
            return np.column_stack(
                (
                    np.radians(x - lon) * 6_371_000 * math.cos(math.radians(lat)),
                    np.radians(y - lat) * 6_371_000,
                )
            )

        crossing, a, b = [transform(polygon, local) for polygon in shapes]
        if crossing.centroid.distance(Point(0, 0)) > max_offset_m or any(
            math.hypot(x, y) > 4 * max_offset_m
            for polygon in [crossing, a, b]
            for x, y in polygon.exterior.coords
        ):
            raise ValueError("Crossing geometry is offset from the source contract location")
        if any(
            left.intersection(right).area > 0.01
            for left, right in [(crossing, a), (crossing, b), (a, b)]
        ):
            raise ValueError("Crossing and approach interiors must be separate")
        if a.distance(crossing) > 60 or b.distance(crossing) > 60:
            raise ValueError("Approaches must be within 60 m of the crossing corridor")
        result[pid] = dict(zip(ROLES, geometry["geometries"], strict=True))
    if set(result) != set(source.index):
        raise ValueError("Geometry must cover exactly the approved contracts")
    return result
