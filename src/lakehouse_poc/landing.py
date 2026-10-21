"""Land manifest files from GDC into data/raw/gdc unchanged, md5-verified and idempotent."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import requests

from .manifest import GDC_API, TIMEOUT

class SizeBudgetExceeded(Exception):
    pass


def read_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def md5_of(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_md5(path: Path, expected: str) -> bool:
    return md5_of(path) == expected


def check_budget(rows: list[dict[str, str]], budget_mb: float | None = None) -> int:
    if budget_mb is not None and (not math.isfinite(budget_mb) or budget_mb <= 0):
        raise ValueError("--budget-mb must be a positive finite number.")
    total = sum(int(r["file_size"]) for r in rows)
    if budget_mb is not None and total > budget_mb * 1_000_000:
        raise SizeBudgetExceeded(
            f"Selected files total {total / 1e6:.2f} MB, exceeding the {budget_mb} MB budget. "
            "Raise --budget-mb or filter with --data-type."
        )
    return total


def target_path(root: Path, row: dict[str, str]) -> Path:
    data_type = row["data_type"].replace(" ", "_")
    return root / row["project_id"] / data_type / row["file_id"] / row["file_name"]


def download(file_id: str, dest: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with requests.get(f"{GDC_API}/data/{file_id}", stream=True, timeout=TIMEOUT) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_content(1 << 20):
                fh.write(chunk)
    tmp.replace(dest)
    return dest.stat().st_size


def land(rows: list[dict[str, str]], root: Path, receipt: Path, downloader=download) -> list[dict]:
    receipt.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    for row in rows:
        dest = target_path(root, row)
        if dest.exists() and verify_md5(dest, row["md5sum"]):
            status, size = "skipped_present", dest.stat().st_size
        else:
            size = downloader(row["file_id"], dest)
            if not verify_md5(dest, row["md5sum"]):
                dest.unlink()
                raise ValueError(f"md5 mismatch for {row['file_id']} ({row['file_name']})")
            status = "downloaded"
        entries.append({
            "timestamp": datetime.now(timezone.utc).isoformat(), "file_id": row["file_id"],
            "path": str(dest), "md5_ok": True, "bytes": size, "status": status,
            "gdc_data_release": row.get("gdc_data_release", ""),
        })
    with receipt.open("a", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")
    return entries


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-m", "--manifest", type=Path, default=Path("manifests/tcga_lung_multimodal_open.tsv"))
    parser.add_argument("--root", type=Path, default=Path("data/raw/gdc"))
    parser.add_argument("--receipt", type=Path, default=Path("data/raw/gdc/_receipts/tcga_lung_multimodal.jsonl"))
    parser.add_argument("--budget-mb", type=float, help="Optional download size limit in MB; no limit by default")
    parser.add_argument("--data-type", action="append", help="Only land these data types (repeatable)")
    args = parser.parse_args(argv)
    rows = read_manifest(args.manifest)
    if args.data_type:
        rows = [r for r in rows if r["data_type"] in args.data_type]
    try:
        total = check_budget(rows, args.budget_mb)
    except (SizeBudgetExceeded, ValueError) as exc:
        raise SystemExit(f"ABORTED: {exc}")
    print(f"Preflight: {len(rows)} selected files, {total:,} bytes ({total / 1e6:.2f} MB).")
    entries = land(rows, args.root, args.receipt)
    downloaded = sum(e["status"] == "downloaded" for e in entries)
    print(f"{len(entries)} files OK ({downloaded} downloaded, {len(entries) - downloaded} already present), "
          f"{sum(e['bytes'] for e in entries) / 1e6:.2f} MB; receipt {args.receipt}")


if __name__ == "__main__":
    main()
