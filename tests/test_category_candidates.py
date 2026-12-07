"""Check that the road experiment excludes work that cannot establish a new alignment."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from calibrate_classifier import filter_contract_ids  # noqa: E402
from category_candidates import completed_geocoded, new_roads  # noqa: E402


def test_new_road_shortlist_excludes_existing_and_mixed_work():
    descriptions = [
        "Construction of Bypass Road", "Diversion road construction", "Road Opening",
        "Repair of bypass road", "Rehabilitation of diversion road", "Bypass road resurfacing",
        "Widening of bypass road", "Concreting of diversion road", "Bypass road improvement",
        "Maintenance of bypass road", "Asphalt overlay on bypass", "Road construction",
        "Construction of bypass road", None, "Diversionary works",
    ]
    df = pd.DataFrame({
        "description": descriptions,
        "componentCategories": ["Roads"] * 12 + ["Bridges, Roads", "Roads", "Roads"],
    })
    assert new_roads(df).index.tolist() == [0, 1, 2]


def test_completed_geocoded_rejects_invalid_locations_and_noncompleted():
    df = pd.DataFrame({
        "status": [" Completed "] * 6 + ["Not completed"],
        "latitude": [14, 0, None, 91, 14, 14, 14],
        "longitude": [121, 121, 121, 121, 0, "bad", 121],
    })
    assert completed_geocoded(df).index.tolist() == [0]


def test_allowlist_keeps_string_ids_and_rejects_ineligible_ids(tmp_path):
    path = tmp_path / "reviewed.csv"
    path.write_text("contractId\n001\n")
    df = pd.DataFrame({"contractId": ["001", "002"]})
    assert filter_contract_ids(df, path)["contractId"].tolist() == ["001"]
    path.write_text("contractId\n001\nmissing\n")
    with pytest.raises(ValueError, match="outside the eligible category"):
        filter_contract_ids(df, path)
    path.write_text("contractId\n")
    with pytest.raises(ValueError, match="no eligible projects"):
        filter_contract_ids(df, path)
