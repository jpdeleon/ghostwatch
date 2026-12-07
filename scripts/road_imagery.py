"""Experimental road-point composites with project dates and explicit cloud masking."""

from __future__ import annotations

import math
from datetime import date, timedelta

from calibrate_classifier import index_image, make_reducer

from ghostwatch.core.classifier import classify_change

COLLECTION_START = date(2017, 3, 28)
COLLECTION = "COPERNICUS/S2_SR_HARMONIZED"
SCALE_M = 20  # B11 (SWIR) is native 20 m; resampling does not create 10 m detail.


def windows(start: object, completion: object, as_of: date) -> tuple | None:
    try:
        start_date = date.fromisoformat(str(start)[:10])
        finish_date = date.fromisoformat(str(completion)[:10])
        before = (start_date - timedelta(days=365), start_date)
        after = (finish_date + timedelta(days=1), finish_date + timedelta(days=366))
    except (ValueError, OverflowError):
        return None
    if finish_date < start_date:
        return None
    if before[0] < COLLECTION_START or after[1] > as_of:
        return None
    return before, after


def cloud_mask(image):
    # Retain SCL vegetation, bare ground and water; exclude clouds, shadows,
    # snow, defective/no-data and unclassified pixels. See linked catalog in docs.
    scl = image.select("SCL")
    clear = scl.eq(4).Or(scl.eq(5)).Or(scl.eq(6))
    return image.updateMask(clear).select(["B2", "B4", "B8", "B11"])


def measure(ee, geometry, start: date, end: date, reducer: str) -> dict:
    collection = (
        ee.ImageCollection(COLLECTION)
        .filterBounds(geometry)
        .filterDate(start.isoformat(), end.isoformat())
        .map(cloud_mask)
    )
    if collection.size().getInfo() == 0:
        return {}
    indices = index_image(ee, collection.median())
    reducer_obj, _ = make_reducer(ee, reducer)
    values = indices.reduceRegion(
        reducer=reducer_obj, geometry=geometry, scale=SCALE_M, maxPixels=1_000_000
    ).getInfo()
    count = (
        indices.select("NDBI")
        .reduceRegion(
            reducer=ee.Reducer.count(), geometry=geometry, scale=SCALE_M, maxPixels=1_000_000
        )
        .getInfo()
    )
    # reduceRegion percentiles suffix their output names, unlike reduceRegions.
    suffix = "" if reducer == "mean" else "_" + reducer
    return {
        "ndbi": values.get("NDBI" + suffix),
        "ndvi": values.get("NDVI" + suffix),
        "bsi": values.get("BSI" + suffix),
        "valid_pixels": count.get("NDBI", 0) or 0,
    }


def assess(ee, row, as_of: date, buffer: int, reducer: str, thresholds=None) -> dict:
    result = {
        "contractId": str(row.contractId),
        "change_class": "insufficient_data",
        "reason": "invalid_or_unavailable_date_windows",
        "confidence": 0.0,
        "ndbi_d": None,
        "ndvi_d": None,
        "bsi_d": None,
        "before_valid_pixels": 0,
        "after_valid_pixels": 0,
    }
    period = windows(row.startDate, row.completionDate, as_of)
    if period is None:
        return result
    before, after = period
    for name, window in [("before", before), ("after", after)]:
        result[name + "_start"] = window[0].isoformat()
        result[name + "_end_exclusive"] = window[1].isoformat()
    geometry = ee.Geometry.Point([float(row.longitude), float(row.latitude)]).buffer(buffer)
    b = measure(ee, geometry, *before, reducer)
    a = measure(ee, geometry, *after, reducer)
    result["before_valid_pixels"] = b.get("valid_pixels", 0)
    result["after_valid_pixels"] = a.get("valid_pixels", 0)
    if not b or not a:
        result["reason"] = "no_imagery"
        return result
    minimum = math.ceil(0.25 * math.pi * buffer**2 / SCALE_M**2)
    if any(
        not math.isfinite(values.get("valid_pixels", 0))
        or values.get("valid_pixels", 0) < minimum
        or any(
            values.get(band) is None or not math.isfinite(values[band])
            for band in ["ndbi", "ndvi", "bsi"]
        )
        for values in [b, a]
    ):
        result["reason"] = "insufficient_clear_pixel_coverage"
        return result
    nd, vd, sd = (round(a[band] - b[band], 4) for band in ["ndbi", "ndvi", "bsi"])
    classification, confidence = classify_change(nd, vd, sd, thresholds=thresholds)
    result.update(
        change_class=classification.value,
        confidence=confidence,
        reason="assessed",
        ndbi_d=nd,
        ndvi_d=vd,
        bsi_d=sd,
    )
    return result
