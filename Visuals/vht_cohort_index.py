"""Patient/cohort identity from the frozen GDC discovery plan created by 08.

This module reads metadata only. It never downloads data or infers a cancer
cohort from a patient barcode, an imaging label, or a clinical outcome.
"""
import json
from pathlib import Path
import re
from uuid import UUID


def patient_index_from_plan(plan_path):
    """Return {patient_id: {project_id}} without legacy CSV dependencies.

    Both XML-backed and case-only patients are eligible. Fail on duplicate or
    conflicting identities rather than assigning an image to an ambiguous case.
    """
    path = Path(plan_path)
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing full-cohort plan: {path}. Run notebook 08's setup and "
            "Discover cells first (normally run all of 08 before 05 and 04)."
        )
    plan = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or plan.get("format") != "vht-full-clinical-1":
        raise ValueError("Unsupported GDC discovery plan format; use the plan saved by notebook 08.")
    projects = plan.get("projects")
    if (not isinstance(projects, list) or not projects
            or any(p not in ("TCGA-LUAD", "TCGA-LUSC") for p in projects)
            or len(set(projects)) != len(projects)):
        raise ValueError("The plan must list unique LUAD and/or LUSC project IDs.")
    cases = plan.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("The discovery plan contains no cases.")
    index, case_ids = {}, set()
    for case in cases:
        try:
            pid = case["submitter_id"]
            project = case["project"]["project_id"]
            case_id = str(UUID(case["case_id"]))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Invalid case identity in the GDC discovery plan.") from exc
        if not isinstance(pid, str) or re.fullmatch(r"TCGA-[A-Za-z0-9]{2}-[A-Za-z0-9]{4}", pid) is None:
            raise ValueError("Invalid TCGA patient barcode in the discovery plan.")
        if project not in projects:
            raise ValueError(f"Case {pid} belongs to a project outside the plan.")
        if pid in index or case_id in case_ids:
            raise ValueError(f"Duplicate or conflicting case/patient identity: {pid}.")
        case_ids.add(case_id)
        index[pid] = {project}
    return index


def idc_patient_pairs(plan_path):
    """Exact (IDC collection, patient ID) pairs for filtering SEG candidates."""
    return {(project.lower().replace("-", "_"), pid)
            for pid, projects in patient_index_from_plan(plan_path).items()
            for project in projects}
