"""Download or verify the committed multimodal GDC sample without refreshing metadata."""
from __future__ import annotations

import argparse
from collections import Counter
import math
from pathlib import Path
import re

import requests

from .cohort import load_cohort
from .landing import DEFAULT_BUDGET_MB, SizeBudgetExceeded, check_budget, land, read_manifest, target_path, verify_md5

DATA_TYPES = {
    "Clinical Supplement", "Biospecimen Supplement",
    "Gene Expression Quantification", "Masked Somatic Mutation",
}


def validate_metadata(
    cohort_path: Path, manifest_path: Path, imaging_path: Path,
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    for path in (cohort_path, manifest_path, imaging_path):
        if not path.is_file():
            raise ValueError(f"Metadata file not found: {path}. Run from the repository root or supply path overrides.")
    cohort = load_cohort(cohort_path)
    members = {(r["project_id"], r["participant_id"]): r["case_id"] for r in cohort}
    rows = read_manifest(manifest_path)
    if not rows:
        raise ValueError(f"Empty GDC manifest: {manifest_path}")
    seen: set[str] = set()
    coverage: dict[tuple[str, str], set[str]] = {key: set() for key in members}
    for row in rows:
        required = {
            "file_id", "file_name", "md5sum", "file_size", "project_id",
            "data_type", "access", "case_id", "case_submitter_id",
        }
        if not required.issubset(row) or any(not row[k] for k in required):
            raise ValueError("GDC manifest has missing required fields.")
        if row["file_id"] in seen:
            raise ValueError(f"Duplicate manifest file ID: {row['file_id']}")
        seen.add(row["file_id"])
        if row["access"] != "open" or row["data_type"] not in DATA_TYPES:
            raise ValueError(f"Unsupported data type/access for {row['file_id']}")
        if int(row["file_size"]) < 0 or not re.fullmatch(r"[0-9a-fA-F]{32}", row["md5sum"]):
            raise ValueError(f"Invalid size/checksum for {row['file_id']}")
        for field in ("project_id", "file_id", "file_name"):
            if row[field] in (".", "..") or any(c in row[field] for c in ("/", "\\", ":")):
                raise ValueError(f"Unsafe manifest path component: {field}")
        participants = row["case_submitter_id"].split(";")
        case_ids = set(row["case_id"].split(";"))
        expected_cases: set[str] = set()
        for participant in participants:
            key = (row["project_id"], participant)
            if key not in members:
                raise ValueError(f"Manifest participant is outside cohort: {key}")
            expected_cases.add(members[key])
            coverage[key].add(row["data_type"])
        if expected_cases != case_ids:
            raise ValueError(f"Manifest case UUIDs do not match cohort participants: {row['file_id']}")
    for key, types in coverage.items():
        if types != DATA_TYPES:
            raise ValueError(f"Missing core GDC data types for {key}: {sorted(DATA_TYPES - types)}")

    imaging = read_manifest(imaging_path)
    if not imaging:
        raise ValueError(f"Empty imaging-reference manifest: {imaging_path}")
    referenced: set[tuple[str, str]] = set()
    series_seen: set[str] = set()
    for row in imaging:
        required = {"project_id", "participant_id", "study_instance_uid", "series_instance_uid", "modality"}
        if not required.issubset(row) or any(not row[k] for k in required):
            raise ValueError("Imaging-reference manifest has missing required fields.")
        key = (row["project_id"], row["participant_id"])
        if key not in members or row["modality"] != "CT":
            raise ValueError(f"Invalid CT reference participant/modality: {key}")
        if row["series_instance_uid"] in series_seen:
            raise ValueError(f"Duplicate CT series reference: {row['series_instance_uid']}")
        series_seen.add(row["series_instance_uid"])
        referenced.add(key)
    if referenced != set(members):
        raise ValueError(f"Missing CT references for cohort participants: {sorted(set(members) - referenced)}")
    return cohort, rows, imaging


def verify_dataset(rows: list[dict[str, str]], root: Path) -> int:
    """Verify every selected file, reporting all missing/corrupt paths together."""
    errors: list[str] = []
    total = 0
    for row in rows:
        path = target_path(root, row)
        if not path.is_file():
            errors.append(f"Missing: {path}")
        elif path.stat().st_size != int(row["file_size"]) or not verify_md5(path, row["md5sum"]):
            errors.append(f"Size/checksum mismatch: {path}")
        else:
            total += path.stat().st_size
    if errors:
        raise ValueError("\n".join(errors) + "\nRun gdc-sample-data without --verify-only to download/repair these files.")
    return total


def format_summary(
    cohort: list[dict[str, str]], rows: list[dict[str, str]], imaging: list[dict[str, str]],
    root: Path, receipt: Path, imaging_path: Path, total: int,
) -> str:
    counts = Counter((r["project_id"], r["data_type"]) for r in rows)
    lines = [f"Verified {len(rows)} GDC files: {total:,} bytes ({total / 1e6:.2f} MB)."]
    for project in sorted({r["project_id"] for r in cohort}):
        participants = sorted(r["participant_id"] for r in cohort if r["project_id"] == project)
        lines.append(f"{project}: {', '.join(participants)}")
    for (project, dtype), count in sorted(counts.items()):
        lines.append(f"  {project} | {dtype}: {count}")
    lines.extend([
        f"Raw root: {root.resolve()}",
        f"Receipt: {receipt.resolve()} (verify-only does not write receipts)",
        f"Imaging references: {imaging_path} ({len(imaging)} CT series)",
        "DICOM pixels were NOT downloaded. Imaging is metadata/reference-only.",
    ])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", type=Path, default=Path("cohorts/tcga_lung_multimodal.tsv"))
    parser.add_argument("--manifest", type=Path, default=Path("manifests/tcga_lung_multimodal_open.tsv"))
    parser.add_argument("--imaging-manifest", type=Path, default=Path("manifests/tcia_tcga_lung_ct_references.tsv"))
    parser.add_argument("--root", type=Path, default=Path("data/raw/gdc"))
    parser.add_argument("--receipt", type=Path, default=Path("data/raw/gdc/_receipts/tcga_lung_multimodal.jsonl"))
    parser.add_argument("--verify-only", action="store_true", help="Offline verification; do not download or write receipts")
    parser.add_argument("--budget-mb", type=float, default=DEFAULT_BUDGET_MB)
    parser.add_argument("--data-type", action="append", choices=sorted(DATA_TYPES), help="Select types (repeatable)")
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.budget_mb) or args.budget_mb <= 0:
            raise ValueError("--budget-mb must be a positive finite number.")
        cohort, rows, imaging = validate_metadata(args.cohort, args.manifest, args.imaging_manifest)
        if args.data_type:
            rows = [r for r in rows if r["data_type"] in args.data_type]
        check_budget(rows, args.budget_mb)
        if not args.verify_only:
            entries = land(rows, args.root, args.receipt)
            downloaded = sum(e["status"] == "downloaded" for e in entries)
            print(f"Downloaded {downloaded}; skipped {len(entries) - downloaded} valid existing files.")
        total = verify_dataset(rows, args.root)
        print(format_summary(cohort, rows, imaging, args.root, args.receipt, args.imaging_manifest, total))
    except (ValueError, OSError, requests.RequestException, SizeBudgetExceeded) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
