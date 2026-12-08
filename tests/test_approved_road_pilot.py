"""Pilot approvals remain pinned to reviewed pixels and frozen sample IDs."""

import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import approved_road_pilot as pilot  # noqa: E402


@pytest.fixture
def accepted(tmp_path):
    image = tmp_path / "imagery.png"
    image.write_bytes(b"checksum fixture; not a real imagery observation")
    sha = pilot.digest(image)
    row = {"category": "new_roads", "contractId": "synthetic", "split": "evaluation"}
    pair = {
        "within_windows": True,
        "before": {"image": image.name, "image_sha256": sha},
        "after": {"image": image.name, "image_sha256": sha},
    }
    packet = {"projects": [{**row, "imagery": pair}]}
    decision = {
        "kind": "recorded_user_review_decision",
        "reviewer_name": "test reviewer",
        "projects": [
            {
                **row,
                "images_sha": sha + "|" + sha,
                "eligibility_status": "approved",
                "label": "cannot_tell",
            }
        ],
    }
    return decision, packet, [row], tmp_path


def test_acceptance_preserves_frozen_split_and_unknown_label(accepted):
    rows = pilot.accepted_roads(*accepted)
    assert rows[0]["label"] == "cannot_tell" and rows[0]["split"] == "evaluation"


@pytest.mark.parametrize("change", ["missing_name", "unfrozen", "duplicate", "changed_pixels"])
def test_pilot_rejects_incomplete_or_stale_approvals(accepted, change):
    decision, packet, rows, root = deepcopy(accepted)
    if change == "missing_name":
        decision["reviewer_name"] = ""
    elif change == "unfrozen":
        decision["projects"][0]["contractId"] = "other"
    elif change == "duplicate":
        decision["projects"].append(decision["projects"][0])
    else:
        (root / "imagery.png").write_bytes(b"pixels changed after approval")
    with pytest.raises(ValueError):
        pilot.accepted_roads(decision, packet, rows, root)
