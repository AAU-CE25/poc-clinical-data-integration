"""Clinic identity, GDC seed checks and seven-field clinical harmonization."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

from ...extractors import clinic_feeds as transport
from ...extractors.landing import target_path
from ..pilot_inputs import canonical, checksum, clinical_projection, digest, integer, require, unique

PROFILE = "clinical-demographics-diagnosis-1"


PATIENTS = {"TCGA-50-6590", "TCGA-50-5941", "TCGA-50-5072", "TCGA-J2-A4AD", "TCGA-J2-A4AG"}


FIELDS = {
    "participant": ("gender", "age_at_initial_pathologic_diagnosis"),
    "diagnosis": ("histological_type", "anatomic_neoplasm_subdivision", "stage_event/clinical_stage",
                  "stage_event/pathologic_stage", "stage_event/system_version"),
}


MANIFEST_KEYS = {
    "format", "is_synthetic", "clinic_id", "local_patient_id", "local_diagnosis_id", "revision",
    "previous_export_sha256", "filename", "export_sha256", "mapping_version", "mapping_sha256",
    "participant_id", "case_id", "file_id", "seed_sha256", "generator_sha256", "upstream_cells", "omissions",
}


class InvalidCell(ValueError):
    def __init__(self, field, value, reason):
        super().__init__(f"{field}: {reason} ({value!r})")
        self.issue = {"field": field, "raw_value": value, "reason": reason}


def mapping_config(payload: bytes) -> dict:
    config = transport.loads(payload)
    require(isinstance(config, dict) and set(config) ==
            {"format", "mapping_version", "patients", "identities", "clinics", "omission"},
            "Unsupported mapping configuration structure")
    require(config["format"] == PROFILE and isinstance(config["mapping_version"], str)
            and bool(config["mapping_version"]), "Unsupported mapping profile/version")
    patients = unique(config["patients"], ("participant_id",), "clinic seed patient")
    require({key[0] for key in patients} == PATIENTS, "Clinic mapping must contain exactly the five approved patients")
    for patient in patients.values():
        require(set(patient) == {"participant_id", "project_id", "case_id", "file_id", "xml_sha256"}
                and patient["project_id"] == "TCGA-LUAD", "Invalid clinic seed identity")
        checksum(patient["xml_sha256"], "clinic seed")
    require(set(config["clinics"]) == {"A", "B", "C"}, "Exactly simulated clinics A/B/C are supported")
    identities = unique(config["identities"], ("clinic_id", "local_patient_id"), "clinic patient mapping")
    unique(config["identities"], ("clinic_id", "local_diagnosis_id"), "clinic diagnosis mapping")
    require(len(identities) == 15, "Exactly fifteen explicit clinic identity mappings are required")
    for clinic_id, clinic in config["clinics"].items():
        require(clinic["encoding"] == {"A": "ndjson", "B": "csv", "C": "xml"}[clinic_id],
                "Unsupported clinic encoding")
        require(set(clinic) == {"encoding", "fields", "codes", "missing_codes"}
                and set(clinic["fields"].values()) == set(FIELDS["participant"] + FIELDS["diagnosis"])
                and len(clinic["fields"]) == 7, "Incomplete/duplicate clinic field mapping")
        require(set(clinic["codes"]) <= set(clinic["fields"].values()), "Unmapped codebook field")
        for codes in [*clinic["codes"].values(), clinic["missing_codes"]]:
            require(isinstance(codes, dict) and bool(codes)
                    and all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in codes.items())
                    and len(set(codes.values())) == len(codes), "Ambiguous/invalid clinic codebook")
        members = [r for r in identities.values() if r["clinic_id"] == clinic_id]
        require({r["participant_id"] for r in members} == PATIENTS and len(members) == 5,
                "Each clinic must map explicitly to the same five patients")
        for row in members:
            require(set(row) == {"clinic_id", "local_patient_id", "local_diagnosis_id", "participant_id"}
                    and re.fullmatch(rf"{clinic_id}-\d{{3}}", row["local_patient_id"]) is not None
                    and re.fullmatch(r"[A-C]-\d{3}-diagnosis", row["local_diagnosis_id"]) is not None,
                    "Invalid synthetic local alias")
    require(config["omission"] == {"clinic_id": "B", "local_patient_id": "B-001", "revision": 1,
                                  "field": "age_at_initial_pathologic_diagnosis",
                                  "reason": "synthetic_export_omission"},
            "Unsupported synthetic omission policy")
    require(identities[("B", "B-001")]["participant_id"] == "TCGA-50-6590",
            "The approved correction belongs only to TCGA-50-6590")
    return config


def load_seeds(plan_payload: bytes, raw_root: Path, config: dict) -> dict:
    plan = transport.loads(plan_payload)
    require(plan["format"] == "vht-full-clinical-1"
            and {c["submitter_id"] for c in plan["cases"]} == PATIENTS
            and len(plan["cases"]) == 5 and len(plan["files"]) == 5, "Use only the existing five-patient plan")
    cases = unique(plan["cases"], ("submitter_id",), "seed case")
    seeds = {}
    for patient in config["patients"]:
        pid = patient["participant_id"]
        case = cases[(pid,)]
        require(case["case_id"] == patient["case_id"]
                and case["project"]["project_id"] == patient["project_id"], "Seed case mapping contradicts pinned plan")
        files = [f for f in plan["files"] if f["file_id"] == patient["file_id"]]
        require(len(files) == 1, "Missing/ambiguous pinned seed file")
        file = files[0]
        require(file["access"] == "open" and file["data_type"] == "Clinical Supplement"
                and file["data_format"] == "BCR XML" and len(file["cases"]) == 1
                and file["cases"][0]["case_id"] == case["case_id"]
                and file["cases"][0]["submitter_id"] == pid
                and file["cases"][0]["project"]["project_id"] == patient["project_id"], "Contradictory seed file identity")
        require(isinstance(file["file_name"], str) and file["file_name"] not in ("", ".", "..")
                and not any(c in file["file_name"] for c in "/\\:"), "Unsafe seed filename")
        path = target_path(raw_root, dict(file, project_id=patient["project_id"]))
        require(path.resolve().is_relative_to(raw_root.resolve()), "Seed file leaves raw root")
        payload = transport.read_bytes(path)
        require(len(payload) == file["file_size"] and hashlib.md5(payload).hexdigest() == file["md5sum"]
                and digest(payload) == patient["xml_sha256"], f"Missing/corrupt pinned clinical seed: {pid}")
        seeds[pid] = seed_projection(patient, payload)
    return seeds


def seed_projection(patient: dict, payload: bytes) -> dict:
    person, facts = clinical_projection(payload, patient["case_id"], patient["participant_id"], patient["project_id"])
    diagnoses = [f for f in facts if f["kind"] == "diagnosis" and f["record_context"] == "patient"]
    require(len(diagnoses) == 1, "Exactly one source diagnosis context is required")
    source_cells = {
        "participant": transport.loads(person["source_values_json"].encode()),
        "diagnosis": transport.loads(diagnoses[0]["source_values_json"].encode()),
    }
    cells = {kind: {field: source_cells[kind][field] for field in fields} for kind, fields in FIELDS.items()}
    return {"payload": payload, "patient": patient, "cells": cells}


def omission_fields(config: dict, alias: dict, revision: int) -> list[str]:
    policy = config["omission"]
    return [policy["field"]] if all(alias[k] == policy[k] for k in ("clinic_id", "local_patient_id")) \
        and revision == policy["revision"] else []


def normalize(records: list[dict], manifest: dict, config: dict, seed: dict) -> tuple[dict, list[dict]]:
    alias = next((a for a in config["identities"] if
                  (a["clinic_id"], a["local_patient_id"]) == (manifest["clinic_id"], manifest["local_patient_id"])), None)
    require(alias is not None, "Unmapped clinic/local patient identity")
    require(all(manifest[k] == alias[k] for k in alias), "Contradictory canonical/local identity")
    clinic = config["clinics"][alias["clinic_id"]]
    expected_omissions = omission_fields(config, alias, manifest["revision"])
    require(manifest["omissions"] == expected_omissions, "Unsupported/contradictory synthetic omission")
    require(manifest["upstream_cells"] == seed["cells"], "Original GDC cell provenance contradicts pinned XML")
    mapped = {}
    for record in transport.validate_records(records):
        kind = record["record_type"]
        expected_id = alias["local_patient_id"] if kind == "participant" else alias["local_diagnosis_id"]
        require(record["local_patient_id"] == alias["local_patient_id"] and record["local_record_id"] == expected_id,
                "Contradictory source record identity")
        cells = {}
        for raw_field, raw in record["fields"].items():
            field = clinic["fields"].get(raw_field)
            if field not in FIELDS[kind]:
                raise InvalidCell(raw_field, raw, "unmapped or wrong-context field")
            if field in cells:
                raise InvalidCell(raw_field, raw, "duplicate canonical field")
            value, reason = raw["value"], None
            if value is None:
                if raw["missing_code"] not in clinic["missing_codes"]:
                    raise InvalidCell(raw_field, raw["missing_code"], "unmapped missing code")
                reason = clinic["missing_codes"][raw["missing_code"]]
            elif field in clinic["codes"]:
                if value not in clinic["codes"][field]:
                    raise InvalidCell(raw_field, value, "unmapped value code")
                value = clinic["codes"][field][value]
            elif field == "age_at_initial_pathologic_diagnosis":
                try:
                    value = integer(value, raw_field, 0)
                except ValueError as exc:
                    raise InvalidCell(raw_field, value, str(exc)) from exc
            original = seed["cells"][kind][field]
            original_value = original["value"]
            if field == "age_at_initial_pathologic_diagnosis" and original_value is not None:
                original_value = integer(original_value, "original age", 0)
            if value != original_value or reason != original["missing_reason"]:
                raise InvalidCell(raw_field, raw, "value/missingness contradicts original observed GDC source")
            cells[field] = {"value": value, "missing_reason": reason, "source_text": raw["value"],
                            "attributes": {}, "clinic_raw": {"field": raw_field, **raw}, "upstream_gdc": original}
        for field in FIELDS[kind]:
            if field in expected_omissions:
                require(field not in cells and seed["cells"][kind][field]["value"] is not None,
                        "Declared omission contradicts feed/source")
                cells[field] = {"value": None, "missing_reason": "synthetic_export_omission", "source_text": None,
                                "attributes": {}, "clinic_raw": {"field": None, "omitted": True},
                                "upstream_gdc": seed["cells"][kind][field]}
            else:
                require(field in cells, f"Missing required source field: {field}")
        mapped[kind] = cells
    participant = {"project_id": seed["patient"]["project_id"], "case_id": seed["patient"]["case_id"],
                   "source_values_json": canonical(mapped["participant"])}
    participant.update({f: c["value"] for f, c in mapped["participant"].items()})
    diagnosis = {"kind": "diagnosis", "record_context": "patient", "source_record_id": alias["local_diagnosis_id"],
                 "source_values_json": canonical(mapped["diagnosis"]), "clinical_date": None, "time_origin": None,
                 "time_units": None, "adjudication_status": "unreconciled"}
    diagnosis.update({f.rsplit("/", 1)[-1]: c["value"] for f, c in mapped["diagnosis"].items()})
    return participant, [diagnosis]
