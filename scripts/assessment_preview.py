"""Review, promote and roll back a coordinated static assessment dataset."""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from experiment_common import digest

CORE_FILES = {"overview.json", "charts.json"}
MAP_FILES = {
    "projects.json",
    "highlights.json",
    "context.json",
    "context-road.json",
    "context-building.json",
    "context-water_supply.json",
    "context-wastewater.json",
}


def dataset_files(directory: Path) -> tuple[str, ...]:
    manifest = json.loads((directory / "manifest.json").read_text())
    allowed = CORE_FILES | MAP_FILES | {"contractors.json", "flood_districts.json", "cases.json"}
    names = set(manifest["sha256"])
    if not names <= allowed or not CORE_FILES <= names:
        raise ValueError("Unknown or incomplete coordinated dataset files")
    if not (names & MAP_FILES):
        raise ValueError("Coordinated dataset needs map files")
    map_files = manifest.get("map_files", {})
    if map_files and (not set(map_files) <= MAP_FILES or not set(map_files) <= names):
        raise ValueError("Map file index disagrees with the manifest")
    if not map_files and "projects.json" not in names:
        raise ValueError("Dataset needs a map file index or legacy projects.json")
    return tuple(sorted(names)) + ("manifest.json",)


def hashes(directory: Path) -> dict:
    return {name: digest(directory / name) for name in dataset_files(directory)}


def map_documents(directory: Path) -> list[dict]:
    manifest = json.loads((directory / "manifest.json").read_text())
    names = manifest.get("map_files") or {"projects.json": []}
    return [json.loads((directory / name).read_text()) for name in names]


def mapped(directory: Path) -> dict:
    if not (directory / "manifest.json").exists():
        return {}
    features = [f for doc in map_documents(directory) for f in doc["data"]["features"]]
    rows = {row["properties"]["id"]: row["properties"] for row in features}
    if len(rows) != len(features):
        raise ValueError("Duplicate IDs in preview/baseline map dataset")
    return rows


def counts(rows: dict) -> dict:
    return {
        "mapped": len(rows),
        "categories": dict(sorted(Counter(row["project_type"] for row in rows.values()).items())),
        "tiers": dict(sorted(Counter(row["verification_status"] for row in rows.values()).items())),
    }


def validate_dataset(directory: Path) -> None:
    manifest = json.loads((directory / "manifest.json").read_text())
    for name in dataset_files(directory)[:-1]:
        if manifest["sha256"].get(name) != digest(directory / name):
            raise ValueError(f"Preview data checksum changed: {name}")
    if not manifest.get("assessment_releases"):
        raise ValueError("Preview needs reviewed assessment-release provenance")
    overview = json.loads((directory / "overview.json").read_text())["data"]
    charts = json.loads((directory / "charts.json").read_text())["data"]
    documents = map_documents(directory)
    for key in ["total_projects", "with_coordinates", "assessed_count", "not_visible_count"]:
        if key not in manifest or manifest[key] != overview.get(key):
            raise ValueError(f"Dataset manifest/overview counts disagree: {key}")
    mapped_count = len(mapped(directory))
    if (
        mapped_count != manifest["with_coordinates"]
        or sum(doc["meta"]["feature_count"] for doc in documents) != mapped_count
        or sum(doc["meta"]["total_matching"] for doc in documents) != mapped_count
        or sum(row["value"] for row in charts["tier_dist"]) != manifest["assessed_count"]
        or sum(row["value"] for row in charts["status_dist"]) != manifest["total_projects"]
    ):
        raise ValueError("Dataset map/chart counts disagree with the manifest")


def make_preview(directory: Path, baseline: Path) -> dict:
    validate_dataset(directory)
    before, after = mapped(baseline), mapped(directory)
    return {
        "schema_version": 1,
        "kind": "assessment_preview",
        "baseline_sha256": hashes(baseline),
        "preview_sha256": hashes(directory),
        "before": counts(before),
        "after": counts(after),
        "added_ids": sorted(set(after) - set(before)),
        "removed_ids": sorted(set(before) - set(after)),
        "tier_changes": [
            {
                "contractId": pid,
                "before": before[pid]["verification_status"],
                "after": after[pid]["verification_status"],
            }
            for pid in sorted(set(before) & set(after))
            if before[pid]["verification_status"] != after[pid]["verification_status"]
        ],
        "release_sha256": [
            item["sha256"]
            for item in json.loads((directory / "manifest.json").read_text())["assessment_releases"]
        ],
    }


def tree_hashes(directory: Path) -> dict:
    result = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError("Dataset trees cannot contain symlinks")
        if path.is_file():
            result[str(path.relative_to(directory))] = digest(path)
    return result


def distinct_directories(*paths: Path) -> list[Path]:
    resolved = [path.resolve() for path in paths]
    if any(
        a.is_relative_to(b) or b.is_relative_to(a)
        for i, a in enumerate(resolved)
        for b in resolved[i + 1 :]
    ):
        raise ValueError("Preview, target, backup and archive directories must not overlap")
    return resolved


def promote(preview: Path, target: Path, backup: Path, preview_sha256: str) -> None:
    preview, target, backup = distinct_directories(preview, target, backup)
    receipt = backup.with_name(backup.name + ".promotion.json")
    if not target.is_dir() or backup.exists() or receipt.exists():
        raise ValueError("Promotion needs an existing target and unused backup/receipt paths")
    if digest(preview / "preview.json") != preview_sha256:
        raise ValueError("Preview differs from the explicitly reviewed checksum")
    report = json.loads((preview / "preview.json").read_text())
    if report.get("schema_version") != 1 or report.get("kind") != "assessment_preview":
        raise ValueError("Unknown preview schema")
    validate_dataset(preview)
    if hashes(preview) != report["preview_sha256"] or hashes(target) != report["baseline_sha256"]:
        raise ValueError("Preview or target dataset changed since preview preparation")
    original = tree_hashes(target)
    tree_hashes(preview)
    backup.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".assessment-", dir=target.parent) as temporary:
        stage = Path(temporary) / "data"
        shutil.copytree(target, stage)
        for name in dataset_files(preview):
            shutil.copy2(preview / name, stage / name)
        if "projects.json" not in dataset_files(preview):
            (stage / "projects.json").unlink(missing_ok=True)
        promoted = tree_hashes(stage)
        # Recheck before swapping; preserve unrelated imagery/cases/Wayback assets.
        if tree_hashes(target) != original:
            raise ValueError("Target changed during promotion")
        target.rename(backup)
        try:
            stage.rename(target)
            receipt.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "kind": "assessment_promotion",
                        "target": str(target),
                        "preview_sha256": preview_sha256,
                        "backup_tree": original,
                        "promoted_tree": promoted,
                    },
                    indent=2,
                )
                + "\n"
            )
        except Exception:
            if target.exists():
                target.rename(stage)
            backup.rename(target)
            raise


def rollback(target: Path, backup: Path, archive: Path) -> None:
    target, backup, archive = distinct_directories(target, backup, archive)
    receipt = json.loads(backup.with_name(backup.name + ".promotion.json").read_text())
    if receipt.get("kind") != "assessment_promotion" or receipt.get("target") != str(target):
        raise ValueError("Rollback receipt does not describe this target")
    if archive.exists() or tree_hashes(target) != receipt["promoted_tree"]:
        raise ValueError("Current dataset changed or rollback archive path is already used")
    if tree_hashes(backup) != receipt["backup_tree"]:
        raise ValueError("Backup changed after promotion")
    archive.parent.mkdir(parents=True, exist_ok=True)
    target.rename(archive)
    try:
        backup.rename(target)
    except Exception:
        archive.rename(target)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    publish = commands.add_parser("promote")
    publish.add_argument("--preview", type=Path, required=True)
    publish.add_argument("--preview-sha256", required=True)
    for name, command in [("promote", publish), ("rollback", commands.add_parser("rollback"))]:
        command.add_argument("--target", type=Path, required=True)
        command.add_argument("--backup", type=Path, required=True)
        if name == "rollback":
            command.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "promote":
        promote(args.preview, args.target, args.backup, args.preview_sha256)
    else:
        rollback(args.target, args.backup, args.archive)


if __name__ == "__main__":
    main()
