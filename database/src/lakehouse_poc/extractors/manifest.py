"""Build a deterministic, open-access GDC file manifest for a small TCGA lung cohort."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

import requests

from .cohort import load_cohort

GDC_API = "https://api.gdc.cancer.gov"
PROJECTS = ("TCGA-LUAD", "TCGA-LUSC")
FIELDS = [
    "file_id", "file_name", "md5sum", "file_size", "data_type", "data_category",
    "data_format", "access", "analysis.workflow_type", "cases.case_id",
    "cases.submitter_id", "cases.samples.submitter_id",
    "associated_entities.entity_type", "associated_entities.entity_submitter_id",
]
COLUMNS = [
    "file_id", "file_name", "md5sum", "file_size", "data_type", "data_category",
    "data_format", "access", "project_id", "case_id", "case_submitter_id",
    "sample_submitter_id", "aliquot_submitter_id", "workflow_type", "gdc_data_release",
]
MULTI_SEP = ";"
TIMEOUT = 60


def _in(field: str, values: list[str]) -> dict[str, Any]:
    return {"op": "in", "content": {"field": field, "value": values}}


def file_filter(project: str, case_ids: list[str]) -> dict[str, Any]:
    """Open-access files of the cohort: BCR XML clinical/biospecimen, STAR counts, masked MAF."""
    wanted = {"op": "or", "content": [
        {"op": "and", "content": [
            _in("data_type", ["Clinical Supplement", "Biospecimen Supplement"]),
            _in("data_format", ["BCR XML"]),
        ]},
        {"op": "and", "content": [
            _in("data_type", ["Gene Expression Quantification"]),
            _in("analysis.workflow_type", ["STAR - Counts"]),
        ]},
        _in("data_type", ["Masked Somatic Mutation"]),
    ]}
    return {"op": "and", "content": [
        _in("access", ["open"]),
        _in("cases.project.project_id", [project]),
        _in("cases.case_id", case_ids),
        wanted,
    ]}


def _get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    resp = requests.get(f"{GDC_API}{path}", params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def get_release() -> str:
    status = _get("/status", {})
    return f"{status['data_release']} (commit {status.get('commit', 'n/a')})"


def select_cases(project: str, n: int) -> list[dict[str, str]]:
    """First n cases of a project sorted by submitter_id."""
    data = _get("/cases", {
        "filters": json.dumps(_in("project.project_id", [project])),
        "fields": "case_id,submitter_id", "sort": "submitter_id", "size": n,
    })
    return data["data"]["hits"]


def _join(values: set[str]) -> str:
    return MULTI_SEP.join(sorted(values))


def hit_to_row(hit: dict[str, Any], project: str, release: str, case_ids: set[str]) -> dict[str, Any]:
    """Flatten one /files hit. Multi-case files (e.g. MAF) keep only cohort cases, ';'-joined."""
    cases = [c for c in hit.get("cases", []) if c["case_id"] in case_ids]
    entities = hit.get("associated_entities", [])
    return {
        "file_id": hit["file_id"],
        "file_name": hit["file_name"],
        "md5sum": hit["md5sum"],
        "file_size": hit["file_size"],
        "data_type": hit["data_type"],
        "data_category": hit.get("data_category", ""),
        "data_format": hit.get("data_format", ""),
        "access": hit["access"],
        "project_id": project,
        "case_id": _join({c["case_id"] for c in cases}),
        "case_submitter_id": _join({c["submitter_id"] for c in cases}),
        "sample_submitter_id": _join(
            {s["submitter_id"] for c in cases for s in c.get("samples", [])}),
        "aliquot_submitter_id": _join(
            {e["entity_submitter_id"] for e in entities if e.get("entity_type") == "aliquot"}),
        "workflow_type": hit.get("analysis", {}).get("workflow_type", ""),
        "gdc_data_release": release,
    }


def build_manifest(
    n_cases: int | None = None,
    projects: tuple[str, ...] = PROJECTS,
    cohort: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Build from the legacy first-N selection or an explicit validated cohort."""
    release = get_release()
    rows: dict[str, dict[str, Any]] = {}
    for project in projects:
        if cohort is None:
            if n_cases is None:
                raise ValueError("n_cases is required when no explicit cohort is supplied")
            cases = select_cases(project, n_cases)
        else:
            cases = [
                {"case_id": row["case_id"], "submitter_id": row["participant_id"]}
                for row in cohort if row["project_id"] == project
            ]
            if not cases:
                continue
        case_ids = [c["case_id"] for c in cases]
        data = _get("/files", {
            "filters": json.dumps(file_filter(project, case_ids)),
            "fields": ",".join(FIELDS), "size": 10000,
        })
        for hit in data["data"]["hits"]:
            rows.setdefault(hit["file_id"], hit_to_row(hit, project, release, set(case_ids)))
    return sorted(rows.values(), key=lambda r: (r["project_id"], r["data_type"], r["file_name"], r["file_id"]))


def write_manifest(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("-n", "--cases-per-project", type=int, help="Optional first-N selection; requires --output")
    selection.add_argument("--cohort", type=Path, help="Cohort TSV (default: cohorts/tcga_lung_multimodal.tsv)")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    if args.cases_per_project is not None and (args.cases_per_project < 1 or args.output is None):
        parser.error("--cases-per-project must be positive and requires --output to protect the canonical manifest")
    cohort = (
        None if args.cases_per_project is not None
        else load_cohort(args.cohort or Path("cohorts/tcga_lung_multimodal.tsv"))
    )
    output = args.output or Path("manifests/tcga_lung_multimodal_open.tsv")
    rows = build_manifest(args.cases_per_project, cohort=cohort)
    write_manifest(rows, output)
    total = sum(int(r["file_size"]) for r in rows)
    print(f"Wrote {len(rows)} files ({total / 1e6:.2f} MB) to {output}")


if __name__ == "__main__":
    main()
