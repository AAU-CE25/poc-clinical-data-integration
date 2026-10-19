"""Select reproducible GDC/TCIA multimodal lung cohort references."""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import requests

from .barcode import parse_barcode

GDC_API = "https://api.gdc.cancer.gov"
NBIA_API = "https://services.cancerimagingarchive.net/nbia-api/services/v1"
PROJECTS = ("TCGA-LUAD", "TCGA-LUSC")
CRITERIA_VERSION = "1.0"
COHORT_COLUMNS = [
    "project_id", "participant_id", "case_id", "imaging_collection",
    "ct_study_count", "ct_series_count", "ct_image_count",
    "representative_study_uid", "representative_series_uid", "modalities",
    "vital_status", "survival_endpoint_available", "survival_endpoint",
    "selection_criteria_version", "selection_date", "gdc_data_release",
    "tcia_api", "tcia_collection_uri", "observed_synthetic",
]
IMAGING_COLUMNS = [
    "project_id", "participant_id", "collection", "study_instance_uid",
    "series_instance_uid", "modality", "image_count", "manufacturer",
    "manufacturer_model_name", "series_description", "body_part_examined",
    "collection_uri", "license_name", "license_uri", "api_reference",
    "metadata_retrieved_date",
]
GDC_CASE_FIELDS = [
    "case_id", "submitter_id", "project.project_id", "demographic.vital_status",
    "demographic.days_to_death", "diagnoses.days_to_last_follow_up",
    "files.data_type", "files.data_format", "files.access",
    "files.analysis.workflow_type",
]
TIMEOUT = 120


class CohortValidationError(ValueError):
    """Raised when cohort IDs or source records cannot be resolved unambiguously."""


def load_cohort(path: Path) -> list[dict[str, str]]:
    """Read and validate a cohort definition for manifest generation."""
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        required = {"project_id", "participant_id", "case_id"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise CohortValidationError(
                f"Cohort file must contain columns: {', '.join(sorted(required))}"
            )
        rows = list(reader)
    if not rows:
        raise CohortValidationError(f"Cohort file is empty: {path}")
    seen_participants: set[tuple[str, str]] = set()
    seen_cases: set[str] = set()
    for row in rows:
        project = row["project_id"]
        participant = row["participant_id"]
        case_id = row["case_id"]
        if project not in PROJECTS or not participant or not case_id:
            raise CohortValidationError(f"Invalid project or empty ID in cohort row: {row}")
        try:
            parse_barcode(participant)
            UUID(case_id)
        except ValueError as exc:
            raise CohortValidationError(f"Invalid TCGA participant or GDC case UUID: {row}") from exc
        key = (project, participant)
        if key in seen_participants:
            raise CohortValidationError(f"Duplicate cohort participant: {project}/{participant}")
        if case_id in seen_cases:
            raise CohortValidationError(f"Duplicate GDC case UUID in cohort: {case_id}")
        seen_participants.add(key)
        seen_cases.add(case_id)
    return rows


def _request_json(url: str, params: dict[str, Any]) -> Any:
    response = requests.get(url, params=params, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def fetch_ct_series(project: str) -> list[dict[str, Any]]:
    """Fetch CT series metadata from the public TCIA NBIA Search REST API v1."""
    return _request_json(f"{NBIA_API}/getSeries", {
        "Collection": project, "Modality": "CT", "format": "json",
    })


def fetch_gdc_cases(project: str, participant_ids: list[str]) -> list[dict[str, Any]]:
    if not participant_ids:
        return []
    filters = {"op": "and", "content": [
        {"op": "in", "content": {"field": "project.project_id", "value": [project]}},
        {"op": "in", "content": {"field": "submitter_id", "value": participant_ids}},
    ]}
    data = _request_json(f"{GDC_API}/cases", {
        "filters": json.dumps(filters, separators=(",", ":")),
        "fields": ",".join(GDC_CASE_FIELDS), "size": 10000,
    })
    return data["data"]["hits"]


def fetch_gdc_release() -> str:
    status = _request_json(f"{GDC_API}/status", {})
    return f"{status['data_release']} (commit {status.get('commit', 'n/a')})"


def _has_core_files(case: dict[str, Any]) -> bool:
    files = case.get("files", [])
    return (
        any(f.get("access") == "open" and f.get("data_type") == "Clinical Supplement"
            and f.get("data_format") == "BCR XML" for f in files)
        and any(f.get("access") == "open" and f.get("data_type") == "Biospecimen Supplement"
                and f.get("data_format") == "BCR XML" for f in files)
        and any(f.get("access") == "open" and f.get("data_type") == "Gene Expression Quantification"
                and f.get("analysis", {}).get("workflow_type") == "STAR - Counts" for f in files)
        and any(f.get("access") == "open" and f.get("data_type") == "Masked Somatic Mutation"
                for f in files)
    )


def survival_endpoint(case: dict[str, Any]) -> tuple[bool, str]:
    demographic = case.get("demographic") or {}
    vital_status = (demographic.get("vital_status") or "").strip().casefold()
    if vital_status == "dead" and demographic.get("days_to_death") not in (None, ""):
        return True, "vital_status + days_to_death"
    diagnoses = case.get("diagnoses") or []
    if vital_status == "alive" and any(
        diagnosis.get("days_to_last_follow_up") not in (None, "")
        for diagnosis in diagnoses
    ):
        return True, "vital_status + days_to_last_follow_up"
    return False, ""


def select_project(
    project: str,
    series: list[dict[str, Any]],
    cases: list[dict[str, Any]],
    *,
    count: int = 5,
    selection_date: str,
    gdc_release: str,
    retrieved_date: str,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Resolve CT patients to GDC cases, filter core file availability, then order deterministically."""
    if project not in PROJECTS:
        raise CohortValidationError(f"Unsupported project: {project}")
    if count < 1:
        raise CohortValidationError("Cohort size must be positive")

    series_by_patient: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in series:
        patient_id = item.get("PatientID")
        try:
            image_count = int(item["ImageCount"])
        except (KeyError, TypeError, ValueError) as exc:
            raise CohortValidationError(f"NBIA CT series has no valid ImageCount: {item}") from exc
        if (
            item.get("Collection") != project or item.get("Modality") != "CT"
            or not patient_id or not item.get("StudyInstanceUID")
            or not item.get("SeriesInstanceUID") or image_count < 0
        ):
            raise CohortValidationError(f"Unexpected/non-CT NBIA record: {item}")
        series_by_patient[patient_id].append(item)

    cases_by_submitter: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in cases:
        if case.get("project", {}).get("project_id") != project:
            raise CohortValidationError(f"GDC returned a case from the wrong project: {case}")
        cases_by_submitter[case.get("submitter_id", "")].append(case)
    duplicates = sorted(pid for pid, matched in cases_by_submitter.items() if len(matched) > 1)
    if duplicates:
        raise CohortValidationError(f"Ambiguous GDC participant resolution: {duplicates}")

    eligible: list[tuple[str, dict[str, Any], list[dict[str, Any]], bool, str]] = []
    for participant_id in sorted(series_by_patient):
        matches = cases_by_submitter.get(participant_id, [])
        if len(matches) != 1:
            continue
        case = matches[0]
        if not _has_core_files(case):
            continue
        available, endpoint = survival_endpoint(case)
        eligible.append((participant_id, case, series_by_patient[participant_id], available, endpoint))

    preferred = [record for record in eligible if record[3]]
    chosen = preferred[:count]
    if len(chosen) < count:
        chosen_ids = {record[0] for record in chosen}
        fallback = [record for record in eligible if record[0] not in chosen_ids]
        chosen.extend(fallback[:count - len(chosen)])
    if len(chosen) < count:
        raise CohortValidationError(
            f"{project}: only {len(eligible)} patients satisfy CT + all four open GDC file requirements; "
            f"need {count}. No imaging or core-file criteria were relaxed."
        )
    chosen.sort(key=lambda record: record[0])

    tcia_url = f"{NBIA_API}/getSeries?{urlencode({'Collection': project, 'Modality': 'CT', 'format': 'json'})}"
    cohort_rows: list[dict[str, str]] = []
    imaging_rows: list[dict[str, str]] = []
    for participant_id, case, patient_series, endpoint_available, endpoint in chosen:
        ordered_series = sorted(
            patient_series,
            key=lambda item: (item.get("StudyInstanceUID", ""), item.get("SeriesInstanceUID", "")),
        )
        study_uids = sorted({item["StudyInstanceUID"] for item in ordered_series if item.get("StudyInstanceUID")})
        representative = ordered_series[0]
        cohort_rows.append({
            "project_id": project,
            "participant_id": participant_id,
            "case_id": case["case_id"],
            "imaging_collection": project,
            "ct_study_count": str(len(study_uids)),
            "ct_series_count": str(len(ordered_series)),
            "ct_image_count": str(sum(int(item["ImageCount"]) for item in ordered_series)),
            "representative_study_uid": representative.get("StudyInstanceUID", ""),
            "representative_series_uid": representative.get("SeriesInstanceUID", ""),
            "modalities": "CT",
            "vital_status": (case.get("demographic") or {}).get("vital_status", ""),
            "survival_endpoint_available": str(endpoint_available).lower(),
            "survival_endpoint": endpoint,
            "selection_criteria_version": CRITERIA_VERSION,
            "selection_date": selection_date,
            "gdc_data_release": gdc_release,
            "tcia_api": "NBIA Search REST API v1",
            "tcia_collection_uri": representative.get("CollectionURI", ""),
            "observed_synthetic": "observed",
        })
        for item in ordered_series:
            imaging_rows.append({
                "project_id": project,
                "participant_id": participant_id,
                "collection": item.get("Collection", ""),
                "study_instance_uid": item.get("StudyInstanceUID", ""),
                "series_instance_uid": item.get("SeriesInstanceUID", ""),
                "modality": item.get("Modality", ""),
                "image_count": str(item.get("ImageCount", "")),
                "manufacturer": item.get("Manufacturer", ""),
                "manufacturer_model_name": item.get("ManufacturerModelName", ""),
                "series_description": item.get("SeriesDescription", ""),
                "body_part_examined": item.get("BodyPartExamined", ""),
                "collection_uri": item.get("CollectionURI", ""),
                "license_name": item.get("LicenseName", ""),
                "license_uri": item.get("LicenseURI", ""),
                "api_reference": tcia_url,
                "metadata_retrieved_date": retrieved_date,
            })
    return cohort_rows, imaging_rows


def _write_tsv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build_cohort(count: int = 5) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    today = datetime.now(timezone.utc).date().isoformat()
    release = fetch_gdc_release()
    cohort_rows: list[dict[str, str]] = []
    imaging_rows: list[dict[str, str]] = []
    for project in PROJECTS:
        series = fetch_ct_series(project)
        patient_ids = sorted({item["PatientID"] for item in series})
        cases = fetch_gdc_cases(project, patient_ids)
        project_cohort, project_images = select_project(
            project, series, cases, count=count, selection_date=today,
            gdc_release=release, retrieved_date=today,
        )
        cohort_rows.extend(project_cohort)
        imaging_rows.extend(project_images)
    cohort_rows.sort(key=lambda row: (row["project_id"], row["participant_id"]))
    imaging_rows.sort(key=lambda row: (
        row["project_id"], row["participant_id"], row["study_instance_uid"], row["series_instance_uid"],
    ))
    return cohort_rows, imaging_rows


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", "--participants-per-project", type=int, default=5)
    parser.add_argument("--cohort-output", type=Path, default=Path("cohorts/tcga_lung_multimodal.tsv"))
    parser.add_argument("--imaging-output", type=Path, default=Path("manifests/tcia_tcga_lung_ct_references.tsv"))
    args = parser.parse_args(argv)
    cohort_rows, imaging_rows = build_cohort(args.participants_per_project)
    _write_tsv(args.cohort_output, COHORT_COLUMNS, cohort_rows)
    _write_tsv(args.imaging_output, IMAGING_COLUMNS, imaging_rows)
    print(
        f"Wrote {len(cohort_rows)} participants and {len(imaging_rows)} CT series references "
        f"to {args.cohort_output} and {args.imaging_output}"
    )


if __name__ == "__main__":
    main()
