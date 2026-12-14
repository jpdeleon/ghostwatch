"""Tests for the ranked presence/absence tier logic in scripts/bake_projects.py.

The calibration finding (tmp/ghostmap-overhaul-*/run-notes.md) is that the binary
classifier over-flags, so markers come from a continuous absence_score and a
percentile-style cut, not is_ghost_project. These tests pin that mapping: only
completed, assessable, flat/negative-NDBI projects read as NOT_VISIBLE (red).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import bake_projects as bp  # noqa: E402
import pandas as pd  # noqa: E402


def test_absence_score_none_is_zero():
    assert bp.absence_score(None) == 0.0


def test_absence_score_center_is_zero():
    # NDBI delta at the center maps to score 0 (no anomaly).
    assert bp.absence_score(bp.ABSENCE_CENTER) == 0.0


def test_absence_score_strong_negative_is_max():
    # Built-up index falling hard => maximal absence, clamped at 1.0.
    assert bp.absence_score(-0.20) == 1.0


def test_absence_score_construction_is_zero():
    # Strong positive NDBI (construction) clamps to 0 absence.
    assert bp.absence_score(0.30) == 0.0


def test_absence_score_monotonic():
    # More negative delta => higher score.
    assert bp.absence_score(-0.10) > bp.absence_score(0.0) >= bp.absence_score(0.05)


def test_construction_detected_is_verified_green():
    tier, score = bp.tier_for("COMPLETED", "construction_detected", 0.22)
    assert tier == "VERIFIED"
    assert score == 0.0


def test_unclassified_is_context():
    assert bp.tier_for("COMPLETED", None, None) == ("UNVERIFIED", None)


def test_insufficient_data_is_context():
    assert bp.tier_for("COMPLETED", "insufficient_data", None) == ("UNVERIFIED", None)


def test_completed_flat_nodata_is_not_visible_red():
    # Completed + built-up index fell hard => top of absence rank => red.
    tier, score = bp.tier_for("COMPLETED", "no_change", -0.15)
    assert tier == "NOT_VISIBLE"
    assert score >= bp.ABSENCE_CUT


def test_completed_weak_signal_is_inconclusive_not_red():
    # Completed but only a mild flatness => below the cut => not surfaced as red.
    tier, score = bp.tier_for("COMPLETED", "no_change", 0.05)
    assert tier == "INCONCLUSIVE"
    assert score < bp.ABSENCE_CUT


def test_only_completed_can_read_not_visible():
    # An ongoing project with the same flat signal is never red.
    tier, _ = bp.tier_for("ONGOING", "no_change", -0.15)
    assert tier == "INCONCLUSIVE"


def test_partial_construction_is_amber_not_red():
    tier, _ = bp.tier_for("COMPLETED", "partial_construction", -0.05)
    assert tier == "PARTIAL"


# --- work type from componentCategories (category is often a budget label) ---


def test_work_type_pure_flood_is_classified():
    assert bp.work_type("Flood Control and Drainage") == ("FLOOD_CONTROL", True)


def test_work_type_pure_bridge_is_context():
    assert bp.work_type("Bridges") == ("BRIDGE", False)


def test_work_type_mixed_bridge_roads_is_context_bridge():
    assert bp.work_type("Bridges, Roads") == ("BRIDGE", False)


def test_work_type_mixed_flood_roads_is_context_flood():
    assert bp.work_type("Flood Control and Drainage, Roads") == ("FLOOD_CONTROL", False)


def test_work_type_roads_only_is_context():
    assert bp.work_type("Roads") == ("ROAD", False)


def test_additional_source_classes_are_context():
    for source, kind in [
        ("Buildings and Facilities", "BUILDING"),
        ("Water Provision and Storage", "WATER_SUPPLY"),
        ("Septage and Sewerage Plants", "WASTEWATER"),
        ("Buildings and Facilities, Roads", "BUILDING"),
    ]:
        assert bp.work_type(source) == (kind, False)


def test_work_type_missing_is_excluded():
    assert bp.work_type(None) == (None, False)


def test_missing_source_locations_serialize_as_empty_strings():
    import json

    for value in [None, float("nan")]:
        location = {"region": value, "province": value}
        assert bp.region_of(location) == bp.province_of(location) == ""
        json.dumps({"region": bp.region_of(location)}, allow_nan=False)


def test_ports_map_frame_moves_only_unassessed_port_rows():
    df = pd.DataFrame(
        {
            "title": [
                "CONSTRUCTION OF LIPAY SEAPORT, PALAUIG",
                "CONSTRUCTION OF BREAKWATER, NAIC",
                "CONSTRUCTION OF ACCESS ROAD LEADING TO SEAPORT",
            ],
            "project_type": ["ROAD", "FLOOD_CONTROL", "ROAD"],
            "verification_status": ["UNVERIFIED", "NOT_VISIBLE", "UNVERIFIED"],
        }
    )
    out = bp.ports_map_frame(df)
    assert out["project_type"].tolist() == ["SEAPORT", "FLOOD_CONTROL", "ROAD"]
    assert df["project_type"].tolist() == ["ROAD", "FLOOD_CONTROL", "ROAD"]
