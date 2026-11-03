"""Offline validation and patient-scoped source projections for TCGA lung cohorts."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from ..extractors.landing import target_path
from ..extractors.sample_data import validate_metadata, verify_dataset

PARTICIPANT = "TCGA-50-5045"
PROJECT = "TCGA-LUAD"
ENTRIES = {
    "README.md", "SOURCE_INVENTORY.json", "clinical_table_schema.csv", "cohorts.json",
    "dataset_summary.json", "imaging_manifest.json", "imaging_metadata.csv",
    "patient_coverage.csv", "segment_metadata.csv",
}
ROLES = ("lung", "tumour", "nodule")


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def identity(*parts: Any) -> str:
    return digest(canonical(parts).encode("utf-8"))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def checksum(value: Any, context: str) -> str:
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None,
            f"Invalid SHA256 declaration: {context}")
    return value


def external_path(value: Any) -> str:
    require(isinstance(value, str) and bool(value), "Missing external runtime path")
    path = PurePosixPath(value)
    require(not path.is_absolute() and ".." not in path.parts and "\\" not in value and ":" not in value,
            f"Unsafe external runtime path: {value}")
    return value


def unique(rows: list[dict], fields: tuple[str, ...], context: str) -> dict[tuple, dict]:
    result = {}
    for row in rows:
        require(isinstance(row, dict), f"Invalid record in {context}")
        key = tuple(row[field] for field in fields)
        require(all(isinstance(v, (str, int)) and not isinstance(v, bool) and v != "" for v in key),
                f"Empty/invalid identity in {context}: {key}")
        require(key not in result, f"Duplicate {context} key: {key}")
        result[key] = row
    return result


def integer(value: Any, context: str, minimum: int | None = None) -> int:
    require(not isinstance(value, bool) and re.fullmatch(r"-?\d+", str(value)) is not None,
            f"Invalid integer: {context} = {value!r}")
    number = int(value)
    require(minimum is None or number >= minimum, f"Out-of-range integer: {context}")
    return number


def vector(value: Any, size: int, context: str, positive: bool = False) -> list[float]:
    require(isinstance(value, list) and len(value) == size, f"Invalid geometry shape: {context}")
    require(all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                and (not positive or v > 0) for v in value), f"Invalid geometry numbers: {context}")
    return [float(v) for v in value]


def reference_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = json.loads(value) if value.startswith("[") else value.split(";") if value else []
    require(isinstance(value, list) and all(isinstance(v, str) and v for v in value),
            "Invalid referenced_series_uids list")
    require(len(value) == len(set(value)), "Duplicate referenced_series_uids")
    return sorted(value)


def read_export(payload: bytes) -> dict[str, Any]:
    """Read named entries only, with bounded decompression and no path extraction."""
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"Duplicate JSON property: {key}")
            result[key] = value
        return result

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        infos = archive.infolist()
        names = [entry.filename for entry in infos]
        require(len(names) == len(set(names)) and set(names) == ENTRIES,
                "Metadata ZIP must contain exactly the nine named export entries, without duplicates")
        require(sum(entry.file_size for entry in infos) <= 32_000_000
                and all(entry.file_size <= 10_000_000 for entry in infos),
                "Metadata ZIP exceeds the prototype's decompression limit")
        result = {}
        for name in sorted(ENTRIES):
            text = archive.read(name).decode("utf-8-sig")
            if name.endswith(".json"):
                result[name] = json.loads(text, object_pairs_hook=object_pairs)
            elif name.endswith(".csv"):
                reader = csv.DictReader(io.StringIO(text))
                require(reader.fieldnames is not None and len(reader.fieldnames) == len(set(reader.fieldnames)),
                        f"Invalid CSV headers: {name}")
                rows = list(reader)
                require(all(None not in row and None not in row.values() for row in rows),
                        f"Malformed CSV rows: {name}")
                result[name] = rows
            else:
                result[name] = text
    validate_export(result)
    return result


def validate_export(data: dict[str, Any]) -> None:
    manifest = data["imaging_manifest.json"]
    require(manifest["schema_version"] == 1, "Only imaging manifest schema_version=1 is supported")
    objects = manifest["studies"]
    require(isinstance(objects, list) and bool(objects), "No annotation objects in manifest")
    annotations = unique(objects, ("cohort_id", "seg_sop_uid"), "annotation")
    overview = unique(data["imaging_metadata.csv"], ("cohort_id", "seg_sop_uid"), "imaging CSV")
    inventory = unique(data["SOURCE_INVENTORY.json"], ("collection_id", "sop_uid"), "inventory")
    segments = unique(data["segment_metadata.csv"], ("cohort_id", "seg_sop_uid", "number"), "segment")
    cohorts = unique(data["cohorts.json"]["cohorts"], ("cohort_id",), "export cohort")
    require(annotations.keys() == overview.keys(), "Manifest/CSV annotation identities disagree")
    used_inventory, used_segments = set(), set()
    studies, series, asset_hashes = {}, {}, {}
    for key, annotation in annotations.items():
        cohort, sop = key
        require((cohort,) in cohorts, f"Unknown export cohort: {cohort}")
        row = overview[key]
        inv_key = (row["collection_id"], sop)
        require(inv_key in inventory, f"Missing inventory parent: {key}")
        original = inventory[inv_key]
        used_inventory.add(inv_key)
        for source, field in (("patient_id", "patient_id"), ("study_uid", "study_uid"),
                              ("series_uid", "seg_series_uid"), ("series_description", "series_description")):
            require(original[source] == annotation[field], f"Inventory/manifest {field} contradiction: {key}")
        for field in ("patient_id", "study_uid", "seg_series_uid", "series_description", "study_date",
                      "frame_of_reference_uid", "annotation_type", "algorithm", "source_coordinate_system",
                      "units", "source_seg"):
            require(isinstance(annotation[field], str) and bool(annotation[field])
                    and row[field] == annotation[field], f"CSV/manifest {field} contradiction: {key}")
        require(row["annotation_group"] == original["annotation_group"]
                and row["input_file"] == original["file"], f"Inventory/CSV context contradiction: {key}")
        for path in (original["file"], original["original_path"], annotation["source_seg"]):
            external_path(path)
        hashes = annotation["sha256"]
        source_hash = checksum(hashes["source_seg.dcm"], str(key))
        require(source_hash == checksum(original["sha256"], str(key)) == row["source_sha256"],
                f"Source hash declarations disagree: {key}")
        for path in (original["file"], annotation["source_seg"]):
            require(path not in asset_hashes or asset_hashes[path] == source_hash,
                    f"Conflicting content for external asset path: {path}")
            asset_hashes[path] = source_hash
        require(annotation["clinical_day"] is None and row["clinical_day"] == "",
                f"This export profile requires unknown clinical alignment: {key}")
        require(annotation["source_coordinate_system"] == "LPS" and annotation["units"] == "mm",
                f"Unsupported source coordinate contract: {key}")
        require(isinstance(annotation["date_note"], str) and bool(annotation["date_note"]),
                f"Missing alignment note: {key}")
        refs = reference_list(annotation["referenced_series_uids"])
        require(refs == reference_list(row["referenced_series_uids"]),
                f"Source-series references disagree: {key}")
        require(bool(refs), f"Missing declared source-series references: {key}")
        for target, relation in (
            (studies, ((cohort, annotation["study_uid"]), annotation["patient_id"])),
            (series, ((cohort, annotation["seg_series_uid"]), (annotation["study_uid"], annotation["patient_id"]))),
        ):
            rel_key, parent = relation
            require(rel_key not in target or target[rel_key] == parent, f"Inconsistent imaging parent: {rel_key}")
            target[rel_key] = parent
        prep = annotation["preparation"]
        shape = prep["grid_shape"]
        require(isinstance(shape, list) and len(shape) == 3, f"Invalid grid_shape: {key}")
        shape = [integer(v, "grid_shape", 1) for v in shape]
        spacing = vector(prep["spacing_mm"], 3, "spacing_mm", positive=True)
        require(spacing == vector(annotation["seg_spacing_mm"], 3, "seg_spacing_mm", positive=True),
                f"Spacing metadata disagree: {key}")
        csv_spacing = [float(row[f]) for f in
                       ("pixel_spacing_row_mm", "pixel_spacing_column_mm", "slice_spacing_mm")]
        require(spacing == vector(csv_spacing, 3, "CSV spacing", positive=True), f"CSV spacing differs: {key}")
        vector(prep["origin_lps_mm"], 3, "origin_lps_mm")
        matrix = prep["index_to_lps_matrix"]
        require(isinstance(matrix, list) and len(matrix) == 3, "index_to_lps_matrix must be 3 x 3")
        a, b, c = [vector(v, 3, "index_to_lps_matrix") for v in matrix]
        determinant = (a[0]*(b[1]*c[2]-b[2]*c[1]) - a[1]*(b[0]*c[2]-b[2]*c[0])
                       + a[2]*(b[0]*c[1]-b[1]*c[0]))
        require(math.isfinite(determinant) and determinant != 0, "Singular geometry matrix")
        require(prep["annotation_status"] == annotation["annotation_status"], "Annotation status disagreement")
        require(isinstance(prep["mesh_method"], str) and bool(prep["mesh_method"]), "Missing mesh method")
        require(isinstance(prep["ignored_labels"], list), "Invalid ignored_labels")
        checksum(annotation["preparation_fingerprint"], "preparation_fingerprint")
        local = unique(prep["segments"], ("number",), "preparation segment")
        require(bool(local), f"No segments: {key}")
        for (number,), segment in local.items():
            number = integer(number, "segment number", 1)
            segment_key = (cohort, sop, str(number))
            require(segment_key in segments, f"Missing segment CSV record: {segment_key}")
            used_segments.add(segment_key)
            segment_row = segments[segment_key]
            require(segment_row["patient_id"] == annotation["patient_id"]
                    and segment_row["study_uid"] == annotation["study_uid"], f"Segment parent contradiction: {segment_key}")
            for field in ("label", "role", "algorithm_type", "algorithm"):
                require(isinstance(segment[field], str) and bool(segment[field])
                        and segment_row[field] == segment[field], f"Segment {field} contradiction: {segment_key}")
            voxels = integer(segment["positive_voxels"], "positive_voxels", 0)
            require(voxels <= math.prod(shape) and voxels == integer(segment_row["positive_voxels"], "CSV voxels", 0),
                    f"Segment voxel count contradiction: {segment_key}")
            require(segment["role"] in ROLES, f"Unsupported segment role: {segment_key}")
        expected_hashes = {"source_seg.dcm"}
        for role in ROLES:
            mesh = annotation.get(f"{role}_mesh", "")
            role_segments = [s for s in prep["segments"] if s["role"] == role]
            status = annotation["annotation_status"][role]
            require(row[f"{role}_status"] == status and row[f"{role}_mesh"] == mesh,
                    f"Mesh/status CSV contradiction: {key} {role}")
            require(bool(mesh) == bool(role_segments) == (status == "available"),
                    f"Mesh/segment role relationship contradiction: {key} {role}")
            if mesh:
                external_path(mesh)
                expected_hashes.add(PurePosixPath(mesh).name)
                mesh_hash = checksum(hashes[PurePosixPath(mesh).name], f"{key} {role}")
                require(mesh not in asset_hashes or asset_hashes[mesh] == mesh_hash,
                        f"Conflicting content for external asset path: {mesh}")
                asset_hashes[mesh] = mesh_hash
        require(set(hashes) == expected_hashes, f"Orphan/missing mesh hash declarations: {key}")
    require(used_inventory == inventory.keys(), "Orphan inventory records")
    require(used_segments == segments.keys(), "Orphan segment records")


def child(parent: ET.Element, path: str) -> ET.Element | None:
    current = parent
    for part in path.split("/"):
        matches = [e for e in current if e.tag.rsplit("}", 1)[-1] == part]
        require(len(matches) <= 1, f"Ambiguous XML parent-context path: {path}")
        if not matches:
            return None
        current = matches[0]
    return current


def source_value(parent: ET.Element, path: str) -> dict:
    element = child(parent, path)
    if element is None:
        return {"value": None, "missing_reason": "element_absent", "attributes": {}, "tag": None}
    text = (element.text or "").strip() or None
    nil = element.attrib.get("{http://www.w3.org/2001/XMLSchema-instance}nil") in ("true", "1")
    require(not nil or text is None, f"Contradictory xsi:nil and value: {path}")
    missing = text is None or nil or text in ("[Not Available]", "[Not Applicable]", "[Unknown]")
    return {
        "value": None if missing else text,
        "missing_reason": (element.attrib.get("procurement_status") or ("xsi:nil" if nil else text)
                           or "empty") if missing else None,
        "source_text": text, "attributes": dict(element.attrib), "tag": element.tag,
        "nested_xml": ET.tostring(element, encoding="unicode") if len(element) else None,
    }


def clinical_projection(payload: bytes, case_id: str, participant_id: str = PARTICIPANT,
                        project_id: str = PROJECT) -> tuple[dict, list[dict]]:
    class NoDTD(ET.TreeBuilder):
        def doctype(self, name, pubid, system):
            raise ValueError("DTD/entity declarations are not supported in clinical XML")

    require(b"<!DOCTYPE" not in payload.upper() and b"<!ENTITY" not in payload.upper(),
            "DTD/entity declarations are not supported in clinical XML")
    root = ET.fromstring(payload, parser=ET.XMLParser(target=NoDTD()))
    patients = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "patient"]
    require(len(patients) == 1, "Expected exactly one BCR XML patient")
    patient = patients[0]
    value = lambda path: source_value(patient, path)["value"]
    require(value("bcr_patient_barcode") == participant_id
            and str(value("bcr_patient_uuid")).lower() == case_id.lower(), "Clinical XML identity contradicts cohort")
    demographics = {f: source_value(patient, f) for f in
                    ("bcr_patient_barcode", "bcr_patient_uuid", "gender", "age_at_initial_pathologic_diagnosis")}
    age = demographics["age_at_initial_pathologic_diagnosis"]["value"]
    participant = {
        "project_id": project_id, "case_id": case_id, "gender": value("gender"),
        "age_at_initial_pathologic_diagnosis": integer(age, "age", 0) if age is not None else None,
        "source_values_json": canonical(demographics),
    }
    diagnosis_fields = ("histological_type", "anatomic_neoplasm_subdivision", "days_to_initial_pathologic_diagnosis",
                        "stage_event/clinical_stage", "stage_event/pathologic_stage", "stage_event/system_version")
    outcome_fields = ("vital_status", "days_to_death", "days_to_last_followup",
                      "days_to_last_known_alive", "primary_therapy_outcome_success", "followup_treatment_success")
    facts = []

    def fact(element: ET.Element, kind: str, context: str, source_id: str, fields: tuple[str, ...]) -> None:
        values = {f: source_value(element, f) for f in fields}
        record = {"kind": kind, "record_context": context, "source_record_id": source_id,
                  "source_values_json": canonical(values), "clinical_date": None,
                  "time_origin": "GDC BCR initial pathologic diagnosis; source days_to_* definitions",
                  "time_units": "days", "adjudication_status": "unreconciled"}
        for field, cell in values.items():
            name = field.rsplit("/", 1)[-1]
            v = cell["value"]
            record[name] = integer(v, field) if name.startswith("days_to_") and v is not None else v
        facts.append(record)

    fact(patient, "diagnosis", "patient", case_id, diagnosis_fields)
    fact(patient, "outcome", "patient", case_id, outcome_fields)
    for container_name, element_name, id_fields, fields in (
        ("follow_ups", "follow_up", ("bcr_followup_uuid", "bcr_followup_barcode"),
         outcome_fields),
        ("drugs", "drug", ("bcr_drug_uuid", "bcr_drug_barcode"),
         ("drug_name", "days_to_drug_therapy_start", "days_to_drug_therapy_end", "therapy_types")),
        ("radiations", "radiation", ("bcr_radiation_uuid", "bcr_radiation_barcode"),
         ("radiation_type", "radiation_type_notes", "days_to_radiation_therapy_start",
          "days_to_radiation_therapy_end", "radiation_dosage", "units", "anatomic_treatment_site")),
    ):
        container = child(patient, container_name)
        if container is None:
            continue
        for element in container:
            if element.tag.rsplit("}", 1)[-1] != element_name:
                continue
            source_id = next((source_value(element, f)["value"] for f in id_fields
                              if source_value(element, f)["value"]), None)
            require(source_id is not None, f"Missing stable source identity: {container_name}/{element_name}")
            fact(element, "outcome" if element_name == "follow_up" else "treatment",
                 f"{container_name}/{element_name}", source_id, id_fields + fields)
    unique(facts, ("kind", "record_context", "source_record_id"), "clinical fact")
    return participant, facts


def load_inputs(metadata_zip: Path, cohort_path: Path, manifest_path: Path, imaging_path: Path,
                raw_root: Path, expected_sha256: str | None = None,
                participant_id: str = PARTICIPANT) -> dict:
    pinned = {
        "cohort.tsv": cohort_path.read_bytes(), "gdc_manifest.tsv": manifest_path.read_bytes(),
        "ct_references.tsv": imaging_path.read_bytes(),
    }
    cohort, manifest, imaging = validate_metadata(cohort_path, manifest_path, imaging_path)
    require(pinned == {
        "cohort.tsv": cohort_path.read_bytes(), "gdc_manifest.tsv": manifest_path.read_bytes(),
        "ct_references.tsv": imaging_path.read_bytes(),
    }, "Pinned source manifests changed during input validation; retry with stable inputs")
    members = [r for r in cohort if r["participant_id"] == participant_id]
    require(len(members) == 1, f"Patient {participant_id} must appear exactly once in pinned cohort")
    member = members[0]
    project_id = member["project_id"]
    require(project_id in ("TCGA-LUAD", "TCGA-LUSC"), "Only pinned TCGA lung cohorts are supported")
    rows = [r for r in manifest if r["data_type"] == "Clinical Supplement"
            and r["project_id"] == project_id and r["case_submitter_id"] == participant_id]
    require(len(rows) == 1 and rows[0]["data_format"] == "BCR XML",
            "Pilot requires exactly one pinned BCR XML Clinical Supplement")
    verify_dataset(rows, raw_root)
    require(metadata_zip.stat().st_size <= 32_000_000, "Metadata ZIP exceeds prototype size limit")
    archive = metadata_zip.read_bytes()
    if expected_sha256 is not None:
        require(digest(archive) == checksum(expected_sha256, "expected ZIP checksum"), "Metadata ZIP SHA256 mismatch")
    export = read_export(archive)
    xml_path = target_path(raw_root, rows[0])
    xml = xml_path.read_bytes()
    require(len(xml) == int(rows[0]["file_size"])
            and hashlib.md5(xml).hexdigest() == rows[0]["md5sum"], "Clinical XML changed during input read")
    participant, clinical = clinical_projection(xml, member["case_id"], participant_id, project_id)
    pilot = [a for a in export["imaging_manifest.json"]["studies"]
             if a["cohort_id"] == project_id and a["patient_id"] == participant_id]
    references = [r for r in imaging if r["participant_id"] == participant_id]
    for row in references:
        require(row.get("collection") == project_id, "Pilot CT reference collection must match the pinned project")
        integer(row.get("image_count"), "CT reference image_count", 0)
    return {
        "participant_id": participant_id, "export": export, "annotations": pilot, "participant": participant, "clinical": clinical,
        "clinical_manifest": rows[0], "ct_references": references,
        "sources": {
            "metadata.zip": archive, "clinical.xml": xml, **pinned,
        },
    }
