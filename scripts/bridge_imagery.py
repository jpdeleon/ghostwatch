"""Dated Sentinel-2 crossing evidence, kept independent from approach evidence."""

from __future__ import annotations

import math
from datetime import date

from calibrate_classifier import index_image, make_reducer
from road_imagery import COLLECTION, SCALE_M, windows

from ghostwatch.core.classifier import classify_change

BANDS = ("ndbi", "ndvi", "bsi", "ndwi")
DEFAULT_THRESHOLDS = {"ndbi": 0.10, "ndvi": 0.15, "bsi": 0.10, "ndwi": 0.10}


def cloud_mask(image):
    scl = image.select("SCL")
    clear = scl.eq(4).Or(scl.eq(5)).Or(scl.eq(6))
    return image.updateMask(clear).select(["B2", "B3", "B4", "B8", "B11"])


def index_image_with_ndwi(ee, composite):
    green, nir = composite.select("B3"), composite.select("B8")
    ndwi = green.subtract(nir).divide(green.add(nir)).rename("NDWI")
    return index_image(ee, composite).addBands(ndwi)


def measure(ee, geometry: dict, start: date, end: date, reducer: str) -> dict:
    area = ee.Geometry(geometry)
    collection = (
        ee.ImageCollection(COLLECTION)
        .filterBounds(area)
        .filterDate(start.isoformat(), end.isoformat())
        .map(cloud_mask)
    )
    if collection.size().getInfo() == 0:
        return {}
    indices = index_image_with_ndwi(ee, collection.median())
    # A common mask makes the coverage test apply to all four indices.
    indices = indices.updateMask(indices.mask().reduce(ee.Reducer.min()))
    reducer_obj, _ = make_reducer(ee, reducer)
    values = indices.reduceRegion(
        reducer=reducer_obj, geometry=area, scale=SCALE_M, maxPixels=1_000_000
    ).getInfo()
    # Sum the valid pixel area, avoiding a biased integer-pixel approximation in
    # small crossing corridors. Explicitly use the same grid as the index image.
    covered = (
        ee.Image.pixelArea()
        .updateMask(indices.select("NDBI").mask())
        .reduceRegion(
            reducer=ee.Reducer.sum(),
            geometry=area,
            scale=SCALE_M,
            crs=indices.select("NDBI").projection(),
            maxPixels=1_000_000,
        )
        .getInfo()
    )
    total = area.area(maxError=1).getInfo()
    suffix = "" if reducer == "mean" else "_" + reducer
    return {
        **{band: values.get(band.upper() + suffix, values.get(band.upper())) for band in BANDS},
        "clear_fraction": (covered.get("area", 0) or 0) / total if total else 0,
    }


def evidence(
    before: dict,
    after: dict,
    crossing_type: str,
    thresholds: dict,
    minimum_clear_fraction: float,
    approach: bool = False,
) -> dict:
    result = {"class": "insufficient_data", "reason": "no_imagery"}
    for name, values in [("before", before), ("after", after)]:
        result[name + "_clear_fraction"] = values.get("clear_fraction", 0)
    if not before or not after:
        return result
    if any(
        any(values.get(band) is None or not math.isfinite(values[band]) for band in BANDS)
        or not math.isfinite(values.get("clear_fraction", 0))
        or values.get("clear_fraction", 0) < minimum_clear_fraction
        for values in [before, after]
    ):
        result["reason"] = "insufficient_clear_pixel_coverage"
        return result
    delta = {band: round(after[band] - before[band], 4) for band in BANDS}
    if approach:
        classification, _ = classify_change(
            delta["ndbi"], delta["ndvi"], delta["bsi"], thresholds=thresholds
        )
        classification = classification.value
    elif delta["ndbi"] > thresholds["ndbi"] and (
        crossing_type != "water" or delta["ndwi"] < -thresholds["ndwi"]
    ):
        classification = "construction_detected"
    elif abs(delta["ndbi"]) <= thresholds["ndbi"] / 2 and (
        crossing_type != "water" or abs(delta["ndwi"]) <= thresholds["ndwi"] / 2
    ):
        classification = "no_change"
    else:
        classification = "partial_construction"
    result.update({band + "_d": value for band, value in delta.items()})
    result.update({"class": classification, "reason": "assessed"})
    return result


def assess(
    ee,
    row,
    geometries: dict,
    as_of: date,
    reducer: str,
    thresholds: dict,
    minimum_clear_fraction: float,
) -> dict:
    result = {"contractId": str(row.contractId)}
    period = windows(row.startDate, row.completionDate, as_of)
    if period is None:
        for role in geometries:
            result[role + "_class"] = "insufficient_data"
            result[role + "_reason"] = "invalid_or_unavailable_date_windows"
        return result
    before, after = period
    for name, window in [("before", before), ("after", after)]:
        result[name + "_start"] = window[0].isoformat()
        result[name + "_end_exclusive"] = window[1].isoformat()
    for role, geometry in geometries.items():
        b = measure(ee, geometry, *before, reducer)
        a = measure(ee, geometry, *after, reducer)
        signal = evidence(
            b, a, row.crossing_type, thresholds, minimum_clear_fraction, approach=role != "crossing"
        )
        result.update({role + "_" + key: value for key, value in signal.items()})
    return result
