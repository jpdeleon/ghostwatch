"""Check that the road experiment excludes work that cannot establish a new alignment."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from calibrate_classifier import filter_contract_ids  # noqa: E402
from category_candidates import (  # noqa: E402
    bridge_groups,
    completed_geocoded,
    new_roads,
    ports_causeways,
)


def test_new_road_shortlist_excludes_existing_and_mixed_work():
    descriptions = [
        "Construction of Bypass Road",
        "Diversion road construction",
        "Road Opening",
        "Repair of bypass road",
        "Rehabilitation of diversion road",
        "Bypass road resurfacing",
        "Widening of bypass road",
        "Concreting of diversion road",
        "Bypass road improvement",
        "Maintenance of bypass road",
        "Asphalt overlay on bypass",
        "Road construction",
        "Construction of bypass road",
        None,
        "Diversionary works",
    ]
    df = pd.DataFrame(
        {
            "description": descriptions,
            "componentCategories": ["Roads"] * 12 + ["Bridges, Roads", "Roads", "Roads"],
        }
    )
    assert new_roads(df).index.tolist() == [0, 1, 2]


def test_completed_geocoded_rejects_invalid_locations_and_noncompleted():
    df = pd.DataFrame(
        {
            "status": [" Completed "] * 6 + ["Not completed"],
            "latitude": [14, 0, None, 91, 14, 14, 14],
            "longitude": [121, 121, 121, 121, 0, "bad", 121],
        }
    )
    assert completed_geocoded(df).index.tolist() == [0]


def test_allowlist_keeps_string_ids_and_rejects_ineligible_ids(tmp_path):
    path = tmp_path / "reviewed.csv"
    path.write_text("contractId\n001\n")
    df = pd.DataFrame({"contractId": ["001", "002"]})
    assert filter_contract_ids(df, path)["contractId"].tolist() == ["001"]
    path.write_text("contractId\n001\nmissing\n")
    with pytest.raises(ValueError, match="not eligible"):
        filter_contract_ids(df, path)
    path.write_text("contractId\n")
    with pytest.raises(ValueError, match="no eligible projects"):
        filter_contract_ids(df, path)


def test_bridge_groups_partition_exclusions_and_keep_mixed_components():
    df = pd.DataFrame(
        {
            "contractId": list("abcdefghij"),
            "description": [
                "Construction of new bridge",
                "Construction of flyover",
                "Repair and reconstruction of bridge",
                "Replacement of bridge",
                "Construction of hanging bridge",
                "Construction of pedestrian foot bridge",
                "Bridge lighting",
                "Construction of new bridge",
                None,
                "Construction of interchange",
            ],
            "componentCategories": [
                " Bridges ",
                "Roads, Bridges",
                "Bridges",
                "Bridges",
                "Bridges",
                "Bridges",
                "Bridges",
                "Bridges and roads",
                "Bridges",
                "Bridges",
            ],
        }
    )
    groups = bridge_groups(df)
    assert groups["All completed, geocoded bridge-component contracts"].index.tolist() == [
        0,
        1,
        2,
        3,
        4,
        5,
        6,
        8,
        9,
    ]
    assert groups["Remaining new-bridge candidates"]["contractId"].tolist() == ["a", "b", "j"]
    assert groups["Of those candidates: also a Roads component"]["contractId"].tolist() == ["b"]
    # Exclusive groups account for every bridge; subset rows are not added again.
    keys = [
        "Repair / rehabilitation / retrofit / widening / maintenance",
        "Replacement / reconstruction (after excluding the row above)",
        "New-construction keyword pool (after both exclusions)",
        "Other / unmatched descriptions",
    ]
    assert sum(len(groups[key]) for key in keys) == 9
    assert groups[keys[0]]["contractId"].tolist() == ["c"]
    assert groups[keys[1]]["contractId"].tolist() == ["d"]


def test_bridge_groups_accepts_empty_pool():
    df = pd.DataFrame({"description": [None], "componentCategories": ["Roads"]})
    assert all(pool.empty for pool in bridge_groups(df).values())


def test_ports_causeways_keeps_structures_and_drops_roads_buildings_and_repairs():
    descriptions = [
        "CONSTRUCTION OF LIPAY SEAPORT, PALAUIG, ZAMBALES",
        "CONST. OF LUMALANTANG WHARF EXTENSION, ZUMARRAGA, SAMAR",
        "CSSP: BIP - COASTAL ROADS/CAUSEWAY FOR ENVIRONMENTAL PROTECTION/CONSERVATION"
        " - CONSTRUCTION OF ANGASIL CAUSEWAY, LAPU-LAPU CITY",
        "CONSTRUCTION/CONTINUATION OF BREAKWATER STRUCTURE, BINANGONAN",
        "CONSTRUCTION OF FLOOD MITIGATION STRUCTURE (BREAKWATER) AT SICABA",
        # Not the structure itself:
        "CONSTRUCTION OF ACCESS ROAD LEADING TO PICUCUBUAN SEAPORT, BOLINAO",
        "SHOULDER PAVING / CONSTRUCTION OF SALOMAGUE PORT ROAD, CABUGAO",
        "CONSTRUCTION OF MULTI-PURPOSE FACILITY (FISH PORT), MASIU",
        "CONSTRUCTION OF CLASSROOMS 3STY15CL LEGAZPI PORT ES",
        "COASTAL ROADS/CAUSEWAY FOR ENVIRONMENTAL PROTECTION/CONSERVATION"
        " - CONSTRUCTION OF BAGACAY COASTAL ROAD",
        "REHABILITATION AND CONSTRUCTION OF WHARF, LINGAYEN",
        "TRANSPORT SUPPORT FACILITY CONSTRUCTION",
        None,
    ]
    df = pd.DataFrame({"description": descriptions})
    assert ports_causeways(df).index.tolist() == [0, 1, 2, 3, 4]


@pytest.mark.parametrize(
    "description",
    [
        "Construction of Fish Port Access Road, Town",
        "Construction of Port Administration Building, Town",
        "Construction of Port Facilities, Town",
        "Construction of Breakwater and Drainage, Town",
        "Construction of Causeway and Bridge, Town",
        "CONSTRUCTION OF CAUSEWAY APPROACH-PHASE IV OF THE KALIANTANA BRIDGE, NAGA",
        "CONSTRUCTION OF LAKE MAINIT CIRCUMFERENTIAL- LIPATA PORT BY-PASS ROAD "
        "TO WIND POWER GENERATION, SAN FRANCISCO SECTION",
        "CONSTRUCTION OF MASBATE CITY PORT-COASTAL ROAD (DIVERSION ROAD). MASBATE CITY",
    ],
)
def test_ports_causeways_checks_exclusions_after_structure_name(description):
    assert ports_causeways(pd.DataFrame({"description": [description]})).empty


@pytest.mark.parametrize("separator", [",", ";"])
def test_ports_causeways_limits_exclusions_to_construction_clause(separator):
    df = pd.DataFrame({"description": [f"Construction of Wharf{separator} Access Road, Town"]})
    assert ports_causeways(df).index.tolist() == [0]
