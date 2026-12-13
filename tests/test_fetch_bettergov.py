"""Tests for scripts/fetch_bettergov.py: bettergov's snake_case contract list is
mapped onto the camelCase schema every bake script reads."""

import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch_bettergov as fb  # noqa: E402


def _row(**over):
    row = {
        "contract_id": "14K00302",
        "description": "REVETMENT",
        "category": "GAA 2025 OO-2",
        "component_categories": "Flood Control and Drainage",
        "status": "Completed",
        "contract_php": 1.5e6,
        "amount_paid_php": 0.0,
        "progress_percent": 100.0,
        "dpwh_office": "MIMAROPA Region",
        "region": "MIMAROPA Region",
        "contractor": "X (1)",
        "start_date": date(2024, 1, 1),
        "completion_date": date(2024, 6, 1),
        "infra_year": 2024,
        "program_name": "Regular Infra",
        "source_of_funds": "GAA",
        "latitude": 13.0,
        "longitude": 121.0,
        "report_count": 0,
        "has_satellite_image": True,
    }
    row.update(over)
    return row


def test_to_local_schema_renames_and_builds_location():
    out = fb.to_local_schema(pd.DataFrame([_row()]))
    r = out.iloc[0]
    assert r["contractId"] == "14K00302"
    assert r["componentCategories"] == "Flood Control and Drainage"
    assert r["budget"] == 1.5e6
    assert r["infraYear"] == "2024"
    # MIMAROPA is normalised to the label the deploy already uses
    assert r["location"] == {"province": "Region IV-B", "region": "Region IV-B"}


def test_to_local_schema_keeps_every_column_bake_reads():
    out = fb.to_local_schema(pd.DataFrame([_row()]))
    for col in [
        "contractId",
        "description",
        "category",
        "componentCategories",
        "status",
        "budget",
        "location",
        "contractor",
        "completionDate",
        "infraYear",
        "latitude",
        "longitude",
    ]:
        assert col in out.columns


def test_to_local_schema_missing_region_is_none_not_nan():
    out = fb.to_local_schema(pd.DataFrame([_row(region=float("nan"), dpwh_office=float("nan"))]))
    assert out.iloc[0]["location"] == {"province": None, "region": None}
