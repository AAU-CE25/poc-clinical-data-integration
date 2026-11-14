"""Single-writer, offline patient publications for TCGA lung cohorts (metadata only)."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import version
import json
import os
from pathlib import Path, PurePosixPath
import platform
from typing import Callable, Iterator
from uuid import uuid4
import xml.etree.ElementTree as ET
import zipfile

from ..extractors import barcode, cohort, landing, manifest, sample_data
from . import pilot_inputs
from .pilot_inputs import (
    PARTICIPANT, PROJECT, canonical, digest, identity, load_inputs, reference_list, require, unique,
)

MAPPING_VERSION = "lung-cohort-3"
PIPELINE_VERSION = "local-delta-3"
SILVER_TABLES = (
    "participants", "clinical_facts", "studies", "series", "annotations",
    "segments", "source_references", "model_assets", "asset_inputs",
)


def runtime() -> dict:
    sources = {"lakehouse_poc.lakehouse.prototype": Path(__file__)}
    for module in (pilot_inputs, barcode, cohort, landing, manifest, sample_data):
        require(module.__file__ is not None, f"Missing fingerprint source path: {module.__name__}")
        sources[module.__name__] = Path(module.__file__)
    return {
        "pipeline_version": PIPELINE_VERSION, "mapping_version": MAPPING_VERSION,
        "code_sha256": identity(*[
            (name, digest(path.read_bytes()))
            for name, path in sorted(sources.items())
        ]),
        "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("deltalake", "pyarrow", "arro3-core")},
    }


def schemas():
    import pyarrow as pa

    text, number = pa.string(), pa.int64()
    common = [pa.field(name, text, nullable=False) for name in
              ("row_id", "fact_id", "participant_id", "source_system", "raw_sha256",
               "origin", "provenance_json", "batch_id", "ingested_at")]

    def schema(fields):
        return pa.schema(common + [pa.field(name, dtype) for name, dtype in fields])

    clinical_strings = (
        "kind", "record_context", "source_record_id", "source_values_json", "clinical_date",
        "time_origin", "time_units", "adjudication_status", "histological_type",
        "anatomic_neoplasm_subdivision", "clinical_stage", "pathologic_stage", "system_version",
        "vital_status", "primary_therapy_outcome_success", "followup_treatment_success", "drug_name",
        "radiation_type", "radiation_type_notes", "radiation_dosage", "units", "anatomic_treatment_site",
        "bcr_followup_uuid", "bcr_followup_barcode", "bcr_drug_uuid", "bcr_drug_barcode",
        "bcr_radiation_uuid", "bcr_radiation_barcode", "therapy_types",
    )
    clinical_days = (
        "days_to_initial_pathologic_diagnosis", "days_to_death", "days_to_last_followup",
        "days_to_last_known_alive", "days_to_drug_therapy_start", "days_to_drug_therapy_end",
        "days_to_radiation_therapy_start", "days_to_radiation_therapy_end",
    )
    return {
        "participants": schema([
            ("project_id", text), ("case_id", text), ("gender", text),
            ("age_at_initial_pathologic_diagnosis", number), ("source_values_json", text),
        ]),
        "clinical_facts": schema([(f, text) for f in clinical_strings] + [(f, number) for f in clinical_days]),
        "studies": schema([("collection", text), ("study_instance_uid", text)]),
        "series": schema([
            ("collection", text), ("study_instance_uid", text), ("series_instance_uid", text),
            ("modality", text), ("image_count", number), ("reference_metadata_json", text),
            ("availability_status", text), ("integrity_status", text),
        ]),
        "annotations": schema([
            ("collection", text), ("annotation_id", text), ("seg_series_uid", text),
            ("study_instance_uid", text), ("sop_instance_uid", text),
            ("native_format", text), ("native_uri", text), ("declared_sha256", text),
            ("source_release", text), ("source_object_version_uuid", text),
            ("availability_status", text), ("integrity_status", text),
            ("clinical_day", number), ("alignment_status", text), ("study_date_source", text),
            ("date_note", text), ("frame_of_reference_uid", text),
            ("coordinate_system", text), ("units", text), ("grid_shape", pa.list_(number)),
            ("spacing_mm", pa.list_(pa.float64())), ("origin_lps_mm", pa.list_(pa.float64())),
            ("index_to_lps_matrix", pa.list_(pa.list_(pa.float64()))),
            ("axis_convention", text), ("slice_spacing_source", text),
            ("algorithm", text), ("annotation_type", text), ("series_description", text),
            ("preparation_fingerprint", text), ("preparation_json", text),
            ("source_metadata_json", text), ("algorithm_version", text), ("derived_at", text),
        ]),
        "segments": schema([
            ("annotation_version_id", text), ("segment_number", number), ("label_source", text),
            ("role_source", text), ("algorithm_type", text), ("algorithm", text), ("positive_voxels", number),
        ]),
        "source_references": schema([
            ("annotation_version_id", text), ("source_namespace", text), ("referenced_series_uid", text),
            ("referenced_sop_uid", text), ("referenced_frames", pa.list_(number)),
            ("resolved_series_version_id", text), ("resolution_status", text), ("source_modality", text),
        ]),
        "model_assets": schema([
            ("asset_id", text), ("annotation_version_id", text), ("role", text), ("format", text),
            ("external_runtime_path", text), ("declared_sha256", text),
            ("availability_status", text), ("integrity_status", text),
            ("coordinate_system", text), ("units", text), ("frame_of_reference_uid", text),
            ("preparation_fingerprint", text), ("mesh_method", text), ("converter_version", text),
            ("derived_at", text), ("viewer_contract", text),
        ]),
        "asset_inputs": schema([
            ("asset_version_id", text), ("annotation_version_id", text),
            ("segment_version_id", text), ("segment_number", number),
        ]),
        "bundles": pa.schema([
            pa.field("bundle_id", text, nullable=False), pa.field("participant_id", text, nullable=False),
            pa.field("published_at", text, nullable=False), pa.field("bundle_json", text, nullable=False),
        ]),
    }


def project(inputs: dict, execution: dict, batch_id: str, now: str) -> dict[str, list[dict]]:
    participant_id = inputs.get("participant_id", PARTICIPANT)
    project_id = inputs["participant"]["project_id"]
    require(project_id in ("TCGA-LUAD", "TCGA-LUSC"), "Unsupported patient cohort")
    require(all(a["patient_id"] == participant_id and a["cohort_id"] == project_id
                for a in inputs["annotations"]), "Imaging belongs to another patient/cohort")
    require(all(r["participant_id"] == participant_id and r["collection"] == project_id
                for r in inputs["ct_references"]), "CT reference belongs to another patient/cohort")
    tables: dict[str, list[dict]] = {name: [] for name in SILVER_TABLES}
    sources = {name: digest(payload) for name, payload in inputs["sources"].items()}
    clinical_source = inputs.get("clinical_source", "clinical.xml")
    imaging_hash, clinical_hash = sources["metadata.zip"], sources[clinical_source]

    def add(table: str, key, values: dict, source: str, raw_hash: str, origin: str,
            evidence: dict | None = None) -> dict:
        fact_id = identity(source, participant_id, table, key)
        provenance = dict(execution, evidence=evidence or {}, source_namespace=source)
        row = dict(values, fact_id=fact_id, participant_id=participant_id, source_system=source,
                   raw_sha256=raw_hash, origin=origin, provenance_json=canonical(provenance))
        row["row_id"] = identity(row)
        row.update(batch_id=batch_id, ingested_at=now)
        tables[table].append(row)
        return row

    clinical_evidence = dict(inputs["clinical_manifest"], source=clinical_source,
                             offset_origin=("GDC BCR initial pathologic diagnosis; retain field attributes"
                                            if clinical_source == "clinical.xml" else
                                            "Not applicable: case identity metadata without clinical observations"))
    clinical_namespace, clinical_origin = "GDC", "observed"
    if "clinic_profile" in inputs:
        from .clinical_harmonization import validate_profile

        profile = inputs["clinic_profile"]
        validate_profile(profile)
        require(execution.get("clinic_profile") == profile and clinical_hash == profile["export_sha256"],
                "Synthetic clinical execution/source profile mismatch")
        clinical_namespace, clinical_origin = f"SIMULATED_CLINIC/{profile['clinic_id']}", "derived"
        clinical_evidence.update(clinic_profile=profile, upstream_origin="observed",
                                 offset_origin="Clinical-only synthetic representation; no offsets/dates imported")
    add("participants", participant_id, inputs["participant"], clinical_namespace, clinical_hash, clinical_origin, clinical_evidence)
    for record in inputs["clinical"]:
        add("clinical_facts", (record["kind"], record["record_context"], record["source_record_id"]),
            record, clinical_namespace, clinical_hash, clinical_origin, clinical_evidence)
    refs = inputs["ct_references"]
    annotations = inputs["annotations"]
    inventory = unique(inputs["export"]["SOURCE_INVENTORY.json"], ("collection_id", "sop_uid"), "inventory")
    overview = unique(inputs["export"]["imaging_metadata.csv"], ("cohort_id", "seg_sop_uid"), "imaging CSV")
    study_uids = {r["study_instance_uid"] for r in refs} | {a["study_uid"] for a in annotations}
    for uid in sorted(study_uids):
        add("studies", (project_id, uid), {"collection": project_id, "study_instance_uid": uid},
            "TCIA/IDC metadata", imaging_hash, "observed",
            {"ct_reference_sha256": sources["ct_references.tsv"], "imaging_metadata_sha256": imaging_hash})
    resolved = {}
    for row in refs:
        series = add("series", (row["collection"], row["series_instance_uid"]), {
            "collection": row["collection"], "study_instance_uid": row["study_instance_uid"],
            "series_instance_uid": row["series_instance_uid"], "modality": row["modality"],
            "image_count": int(row["image_count"]), "reference_metadata_json": canonical(row),
            "availability_status": "reference_only", "integrity_status": "not_checked",
        }, "TCIA CT reference manifest", sources["ct_references.tsv"], "observed")
        resolved[(row["collection"], row["series_instance_uid"])] = series
    for uid in sorted({a["seg_series_uid"] for a in annotations}):
        members = [a for a in annotations if a["seg_series_uid"] == uid]
        add("series", (project_id, uid), {
            "collection": project_id, "study_instance_uid": members[0]["study_uid"],
            "series_instance_uid": uid, "modality": "SEG", "image_count": None,
            "reference_metadata_json": canonical({"seg_sop_uids": sorted(a["seg_sop_uid"] for a in members)}),
            "availability_status": "declared", "integrity_status": "not_checked",
        }, f"IDC handoff/{project_id}", imaging_hash, "derived")
    for annotation in annotations:
        sop = annotation["seg_sop_uid"]
        namespace = f"IDC handoff/{annotation['cohort_id']}"
        csv_record = overview[(annotation["cohort_id"], sop)]
        inventory_record = inventory[(csv_record["collection_id"], sop)]
        annotation_id = identity(namespace, sop)
        prep = annotation["preparation"]
        ann = add("annotations", annotation_id, {
            "collection": project_id, "annotation_id": annotation_id,
            "seg_series_uid": annotation["seg_series_uid"], "study_instance_uid": annotation["study_uid"],
            "sop_instance_uid": sop, "native_format": "DICOM BINARY SEG", "native_uri": annotation["source_seg"],
            "declared_sha256": annotation["sha256"]["source_seg.dcm"],
            "source_release": None, "source_object_version_uuid": None,
            "availability_status": "declared", "integrity_status": "not_checked",
            "clinical_day": None, "alignment_status": "unknown_unaligned",
            "study_date_source": annotation["study_date"], "date_note": annotation["date_note"],
            "frame_of_reference_uid": annotation["frame_of_reference_uid"],
            "coordinate_system": "LPS", "units": "mm", "grid_shape": prep["grid_shape"],
            "spacing_mm": prep["spacing_mm"], "origin_lps_mm": prep["origin_lps_mm"],
            "index_to_lps_matrix": prep["index_to_lps_matrix"], "axis_convention": None,
            "slice_spacing_source": prep["slice_spacing_source"], "algorithm": annotation["algorithm"],
            "annotation_type": annotation["annotation_type"], "series_description": annotation["series_description"],
            "preparation_fingerprint": annotation["preparation_fingerprint"],
            "preparation_json": canonical(prep), "source_metadata_json": canonical(annotation),
            "algorithm_version": None, "derived_at": None,
        }, namespace, imaging_hash, "derived",
            {"entry": "imaging_manifest.json", "grain": "studies[] annotation object",
             "declared_source_sha256": annotation["sha256"]["source_seg.dcm"],
             "inventory_record": inventory_record, "imaging_csv_record": csv_record})
        for uid in reference_list(annotation["referenced_series_uids"]):
            match = resolved.get((project_id, uid))
            require(match is None or match["study_instance_uid"] == annotation["study_uid"],
                    "Source reference resolves to a contradictory study")
            add("source_references", (annotation_id, uid), {
                "annotation_version_id": ann["row_id"], "source_namespace": namespace,
                "referenced_series_uid": uid, "referenced_sop_uid": None, "referenced_frames": None,
                "resolved_series_version_id": match["row_id"] if match else None,
                "resolution_status": "resolved_metadata_only" if match else "unresolved",
                "source_modality": match["modality"] if match else None,
            }, namespace, imaging_hash, "derived")
        segments = []
        for segment in prep["segments"]:
            segments.append(add("segments", (annotation_id, segment["number"]), {
                "annotation_version_id": ann["row_id"], "segment_number": segment["number"],
                "label_source": segment["label"], "role_source": segment["role"],
                "algorithm_type": segment["algorithm_type"], "algorithm": segment["algorithm"],
                "positive_voxels": segment["positive_voxels"],
            }, namespace, imaging_hash, "derived"))
        for role in ("lung", "tumour", "nodule"):
            path = annotation.get(f"{role}_mesh")
            if not path:
                continue
            asset_id = identity(annotation_id, role)
            asset = add("model_assets", asset_id, {
                "asset_id": asset_id, "annotation_version_id": ann["row_id"], "role": role, "format": "STL",
                "external_runtime_path": path, "declared_sha256": annotation["sha256"][PurePosixPath(path).name],
                "availability_status": "declared", "integrity_status": "not_checked",
                "coordinate_system": "LPS", "units": "mm",
                "frame_of_reference_uid": annotation["frame_of_reference_uid"],
                "preparation_fingerprint": annotation["preparation_fingerprint"], "mesh_method": prep["mesh_method"],
                "converter_version": None, "derived_at": None,
                "viewer_contract": "README declares joint LPS-to-RAS conversion; implementation unverified",
            }, namespace, imaging_hash, "derived")
            for segment in segments:
                if segment["role_source"] == role:
                    add("asset_inputs", (asset_id, segment["segment_number"]), {
                        "asset_version_id": asset["row_id"], "annotation_version_id": ann["row_id"],
                        "segment_version_id": segment["row_id"], "segment_number": segment["segment_number"],
                    }, namespace, imaging_hash, "derived")
    for rows in tables.values():
        rows.sort(key=lambda r: r["row_id"])
    validate_graph(tables)
    return tables


def validate_graph(tables: dict[str, list[dict]]) -> None:
    require(set(tables) == set(SILVER_TABLES), "Incomplete patient graph")
    require(len(tables["participants"]) == 1, "Exactly one participant is required per publication")
    participant_id = tables["participants"][0]["participant_id"]
    project_id = tables["participants"][0]["project_id"]
    require(isinstance(participant_id, str) and bool(participant_id), "Missing participant identity")
    require(project_id in ("TCGA-LUAD", "TCGA-LUSC"), "Unsupported patient cohort")
    indices = {}
    for name in SILVER_TABLES:
        rows = tables[name]
        require(all(r["participant_id"] == participant_id for r in rows), f"Mixed participant identities in {name}")
        require(len({r["row_id"] for r in rows}) == len(rows), f"Duplicate {name} revision")
        require(len({r["fact_id"] for r in rows}) == len(rows), f"Duplicate {name} fact in selected graph")
        indices[name] = {r["row_id"]: r for r in rows}
    for name in ("studies", "series", "annotations"):
        require(all(r["collection"] == project_id for r in tables[name]), f"Mixed cohorts in {name}")
    studies = {(r["collection"], r["study_instance_uid"]) for r in tables["studies"]}
    series = {(r["collection"], r["series_instance_uid"]): r for r in tables["series"]}
    require(len(series) == len(tables["series"]), "Contradictory/duplicate series keys")
    for row in tables["series"]:
        require((row["collection"], row["study_instance_uid"]) in studies, "Orphan series")
    for row in tables["annotations"]:
        parent = series.get((row["collection"], row["seg_series_uid"]))
        require(parent is not None and parent["modality"] == "SEG"
                and parent["study_instance_uid"] == row["study_instance_uid"], "Invalid SEG series parent")
    for name in ("segments", "source_references", "model_assets"):
        for row in tables[name]:
            require(row["annotation_version_id"] in indices["annotations"], f"Orphan {name}")
    for row in tables["source_references"]:
        resolved = row["resolved_series_version_id"]
        if resolved is not None:
            require(resolved in indices["series"]
                    and indices["series"][resolved]["series_instance_uid"] == row["referenced_series_uid"],
                    "Contradictory resolved source reference")
    for row in tables["asset_inputs"]:
        asset = indices["model_assets"].get(row["asset_version_id"])
        segment = indices["segments"].get(row["segment_version_id"])
        require(asset is not None and segment is not None
                and row["annotation_version_id"] == asset["annotation_version_id"] == segment["annotation_version_id"]
                and row["segment_number"] == segment["segment_number"]
                and asset["role"] == segment["role_source"], "Invalid asset derivation relationship")
    for asset in tables["model_assets"]:
        require(any(r["asset_version_id"] == asset["row_id"] for r in tables["asset_inputs"]),
                "Asset has no exact input segments")


@contextmanager
def writer_lock(root: Path) -> Iterator[None]:
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".writer.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise ValueError(f"Prototype writer lock exists: {lock}. Stop concurrent runs; "
                         "remove a stale lock only after confirming its recorded PID is not running.") from exc
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as fh:
            fh.write(canonical({"pid": os.getpid(), "started_at": datetime.now(timezone.utc).isoformat()}))
        yield
    finally:
        lock.unlink()


def bronze(root: Path, sources: dict[str, bytes]) -> dict:
    records = {}
    for name, payload in sorted(sources.items()):
        sha = digest(payload)
        path = root / "bronze" / sha / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            require(digest(path.read_bytes()) == sha, f"Corrupt immutable Bronze object: {path}")
        else:
            temporary = path.with_suffix(path.suffix + ".part")
            with temporary.open("wb") as fh:
                fh.write(payload)
            require(digest(temporary.read_bytes()) == sha, f"Bronze write checksum mismatch: {path}")
            temporary.replace(path)
        records[name] = {"sha256": sha, "bytes": len(payload), "path": str(path.relative_to(root))}
    return records


def append_revisions(path: Path, rows: list[dict], schema, key: str) -> int:
    import duckdb
    import pyarrow as pa
    from deltalake import DeltaTable, write_deltalake

    existing = {}
    if DeltaTable.is_deltatable(str(path)):
        table = DeltaTable(str(path))
        require(table.to_pyarrow_table().schema.equals(schema), f"Delta schema differs from prototype: {path}")
        ds = table.to_pyarrow_dataset()
        counts = duckdb.execute(f"SELECT count(*), count(DISTINCT {key}) FROM ds").fetchone()
        total_stored, distinct_stored = counts[0], counts[1]
        require(total_stored == distinct_stored, f"Duplicate stored keys: {path}")

        input_keys = [r[key] for r in rows]
        if input_keys:
            placeholders = ",".join(["?"] * len(input_keys))
            colliding = duckdb.execute(
                f"SELECT * FROM ds WHERE {key} IN ({placeholders})",
                input_keys
            ).arrow().read_all().to_pylist()
            existing = {r[key]: r for r in colliding}
    pending = []
    for row in rows:
        if row[key] in existing:
            old = existing[row[key]]
            ignored = {"batch_id", "ingested_at", "published_at"}
            require({k: v for k, v in old.items() if k not in ignored}
                    == {k: v for k, v in row.items() if k not in ignored},
                    f"Immutable revision collision/corruption: {path} {row[key]}")
        else:
            pending.append(row)
    if pending or not DeltaTable.is_deltatable(str(path)):
        arrow = pa.Table.from_pylist(pending, schema=schema)
        arrow.validate(full=True)
        write_deltalake(str(path), arrow, mode="append")
    return DeltaTable(str(path)).version()


def read_bundle(root: Path, bundle_id: str) -> dict:
    """Read an explicit published bundle and verify its pinned Silver graph."""
    import duckdb
    from deltalake import DeltaTable

    path = root / "gold" / "patient_bundles"
    require(DeltaTable.is_deltatable(str(path)), f"Gold table not found: {path}")
    dt = DeltaTable(str(path))
    ds = dt.to_pyarrow_dataset()
    matches = duckdb.execute(
        "SELECT bundle_id, participant_id, bundle_json FROM ds WHERE bundle_id = ?",
        [bundle_id]
    ).fetchall()
    require(len(matches) == 1, f"Unknown/duplicate published bundle: {bundle_id}")
    bid, pid, bundle_json = matches[0]
    bundle = json.loads(bundle_json)
    require(identity(bundle) == bundle_id, "Published bundle checksum/identity mismatch")
    require(pid == bundle["participant_id"],
            "Gold row/payload patient identities disagree")
    verify_pinned(root, bundle)
    return bundle


def verify_pinned(root: Path, bundle: dict) -> None:
    from deltalake import DeltaTable

    require(set(bundle["silver"]) == set(SILVER_TABLES), "Incomplete Silver publication graph")
    tables = {}
    for name, pinned in bundle["silver"].items():
        rows = DeltaTable(str(root / "silver" / name), version=pinned["table_version"]).to_pyarrow_table().to_pylist()
        selected = {r["row_id"]: r for r in rows if r["row_id"] in pinned["row_ids"]}
        require(set(selected) == set(pinned["row_ids"]), f"Published bundle has missing {name} revisions")
        tables[name] = [selected[key] for key in pinned["row_ids"]]
        require([public_row(r) for r in tables[name]] == bundle["records"][name],
                f"Published bundle content differs from pinned {name} revisions")
    validate_graph(tables)
    require(tables["participants"][0]["participant_id"] == bundle["participant_id"],
            "Publication/pinned patient identities disagree")
    if "clinic_profile" in bundle["execution"]:
        from .clinical_harmonization import verify_clinic_pins

        verify_clinic_pins(root, bundle)
    else:
        require(not any(r["source_system"].startswith("SIMULATED_CLINIC/")
                        for name in ("participants", "clinical_facts") for r in tables[name]),
                "Synthetic clinical rows require an explicit publication profile")


def public_row(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in ("ingested_at", "batch_id")}


def run(metadata_zip: Path, *, output: Path = Path("data/lakehouse_pilot"),
        cohort: Path = Path("cohorts/tcga_lung_multimodal.tsv"),
        manifest: Path = Path("manifests/tcga_lung_multimodal_open.tsv"),
        imaging_manifest: Path = Path("manifests/tcia_tcga_lung_ct_references.tsv"),
        raw_root: Path = Path("data/raw/gdc"), expected_sha256: str | None = None,
        participant_id: str = PARTICIPANT) -> dict:
    import pyarrow as pa
    from deltalake.exceptions import DeltaError

    output = output.resolve()
    with writer_lock(output):
        inputs = load_inputs(metadata_zip, cohort, manifest, imaging_manifest, raw_root, expected_sha256, participant_id)
        return _publish_loaded(inputs, output)


def publish_inputs(inputs: dict, output: Path, execution_extra: dict | None = None) -> dict:
    """Publish a validated in-memory patient projection, retaining the same Delta contract."""
    output = output.resolve()
    with writer_lock(output):
        return _publish_loaded(inputs, output, execution_extra)


def _publish_loaded(inputs: dict, output: Path, execution_extra: dict | None = None) -> dict:
    import pyarrow as pa
    from deltalake.exceptions import DeltaError

    execution = dict(runtime(), **(execution_extra or {}))
    if "clinic_profile" in inputs:
        from .clinical_harmonization import validate_profile

        validate_profile(inputs["clinic_profile"])
        require("clinic_profile" not in execution, "Synthetic execution profile must come from validated inputs")
        execution["clinic_profile"] = inputs["clinic_profile"]
    now = datetime.now(timezone.utc).isoformat()
    batch_id = str(uuid4())
    tables = project(inputs, execution, batch_id, now)
    declared_schemas = schemas()
    # Validate all rows before any Silver writes; Delta commits are still per table.
    for name, rows in tables.items():
        require(all(set(row) <= set(declared_schemas[name].names) for row in rows),
                f"Unmapped projected fields: {name}")
        tables[name] = pa.Table.from_pylist(rows, schema=declared_schemas[name]).to_pylist()
        require(all(row["row_id"] and row["fact_id"] for row in tables[name]), f"Missing keys: {name}")
    source_records = bronze(output, inputs["sources"])
    receipt_path = output / "bronze" / "receipts.jsonl"

    def receipt(status: str, **details) -> None:
        with receipt_path.open("a", encoding="utf-8") as fh:
            fh.write(canonical({"batch_id": batch_id, "timestamp": now, "status": status,
                                "sources": source_records, "execution": execution, **details}) + "\n")

    receipt("validated_inputs")
    try:
        return publish(output, tables, declared_schemas, source_records, execution, now, receipt)
    except (ValueError, OSError, DeltaError, pa.ArrowException) as exc:
        receipt("failed", error=str(exc))
        raise

def publish(output: Path, tables: dict, declared_schemas: dict, source_records: dict,
            execution: dict, now: str, receipt: Callable[..., None]) -> dict:
    from deltalake import DeltaTable

    validate_graph(tables)
    participant_id = tables["participants"][0]["participant_id"]
    projected_records = {name: [public_row(r) for r in rows] for name, rows in tables.items()}
    # Another patient's append changes shared table versions, but does not make
    # this patient's unchanged snapshot new. Reuse its original pinned snapshot.
    gold_path = output / "gold" / "patient_bundles"
    if DeltaTable.is_deltatable(str(gold_path)):
        existing = DeltaTable(str(gold_path)).to_pyarrow_table().to_pylist()
        for row in sorted(existing, key=lambda r: (r["published_at"], r["bundle_id"])):
            if row["participant_id"] != participant_id:
                continue
            old = json.loads(row["bundle_json"])
            if (old.get("records") == projected_records and old.get("execution") == execution
                    and old.get("sources") == source_records
                    and old.get("projection_version") == MAPPING_VERSION):
                verified = read_bundle(output, row["bundle_id"])
                receipt("published", bundle_id=row["bundle_id"], silver=verified["silver"])
                return {"bundle_id": row["bundle_id"], "output": str(output), "silver": verified["silver"],
                        "counts": {name: len(rows) for name, rows in verified["records"].items()}}
    silver = {}
    for name in SILVER_TABLES:
        table_version = append_revisions(output / "silver" / name, tables[name], declared_schemas[name], "row_id")
        silver[name] = {"table_version": table_version, "row_ids": [r["row_id"] for r in tables[name]]}
    bundle = {
        "participant_id": participant_id, "projection_version": MAPPING_VERSION,
        "execution": execution, "sources": source_records, "silver": silver,
        "records": {name: [public_row(r) for r in rows] for name, rows in tables.items()},
        "clinical_alignment": "unknown_unaligned", "selection_policy": "all pilot annotations; no preferred variant",
        "adjudication_status": "unresolved", "predictions": None, "survival_label": None,
        "limitations": [
            "Metadata-only imaging; SEG/STL bytes absent and hashes declared, not checked",
            "Source-series resolution may be missing; source instance/frame metadata unavailable",
            "No scan/clinical alignment or current disease-state interpolation",
            "IDC release/version UUID, licensing/DOI and converter/algorithm versions unknown",
            "Axis convention and viewer joint LPS-to-RAS implementation unverified",
            "Clinical observations unreconciled; no colleague clinical rows or survival labels imported",
        ],
    }
    if "clinic_profile" in execution:
        bundle["selection_policy"] = "one explicitly selected clinic demographics/diagnosis export"
        bundle["limitations"] = [
            "Synthetic clinic representation of existing observed GDC values, not a treating clinic",
            "Demographics and diagnosis only; no outcomes, treatments, clinical dates or offsets imported",
            "Clinic copies are not independent patients or clinical assessments; omissions remain explicit",
            "No imaging/prediction publication, clinical alignment, reconciliation or clinical-validity claim",
        ]
    bundle_id = identity(bundle)
    verify_pinned(output, bundle)
    append_revisions(output / "gold" / "patient_bundles", [{
        "bundle_id": bundle_id, "participant_id": participant_id, "published_at": now,
        "bundle_json": canonical(bundle),
    }], declared_schemas["bundles"], "bundle_id")
    verified = read_bundle(output, bundle_id)
    receipt("published", bundle_id=bundle_id, silver=silver)
    return {"bundle_id": bundle_id, "output": str(output), "silver": silver,
            "counts": {name: len(rows) for name, rows in verified["records"].items()}}


def run_cohort(metadata_zip: Path, *, output: Path = Path("data/lakehouse_pilot"),
               cohort: Path = Path("cohorts/tcga_lung_multimodal.tsv"),
               manifest: Path = Path("manifests/tcga_lung_multimodal_open.tsv"),
               imaging_manifest: Path = Path("manifests/tcia_tcga_lung_ct_references.tsv"),
               raw_root: Path = Path("data/raw/gdc"), expected_sha256: str | None = None) -> dict:
    """Preflight all cohort inputs, then publish serially with per-patient commits.

    Fail before writing when any pinned clinical file is missing/invalid. Storage
    failures during publication can leave a completed subset; reruns reuse it.
    """
    members, _, _ = sample_data.validate_metadata(cohort, manifest, imaging_manifest)
    patients = sorted({r["participant_id"] for r in members})
    require(bool(patients), "No patients in pinned cohort")
    require(len(patients) == len(members), "Duplicate cohort participant")
    for pid in patients:
        load_inputs(metadata_zip, cohort, manifest, imaging_manifest, raw_root, expected_sha256, pid)
    results = []
    for pid in patients:
        result = run(metadata_zip, output=output, cohort=cohort, manifest=manifest,
                     imaging_manifest=imaging_manifest, raw_root=raw_root,
                     expected_sha256=expected_sha256, participant_id=pid)
        results.append(dict(participant_id=pid, **result))
    return {"patients": len(results), "output": str(output.resolve()), "publications": results}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata-zip", type=Path, required=True, help="Local metadata-only handoff ZIP")
    parser.add_argument("--metadata-sha256", help="Optional trusted SHA256 of the entire ZIP, not the referenced assets")
    parser.add_argument("--output", type=Path, default=Path("data/lakehouse_pilot"))
    parser.add_argument("--cohort", type=Path, default=Path("cohorts/tcga_lung_multimodal.tsv"))
    parser.add_argument("--manifest", type=Path, default=Path("manifests/tcga_lung_multimodal_open.tsv"))
    parser.add_argument("--imaging-manifest", type=Path, default=Path("manifests/tcia_tcga_lung_ct_references.tsv"))
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw/gdc"))
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--participant", default=PARTICIPANT, help="Patient in the pinned cohort")
    selection.add_argument("--all-patients", action="store_true", help="Publish all pinned cohort patients")
    args = parser.parse_args(argv)
    try:
        import pyarrow as pa
        from deltalake.exceptions import DeltaError

        kwargs = dict(output=args.output, cohort=args.cohort, manifest=args.manifest,
                      imaging_manifest=args.imaging_manifest, raw_root=args.raw_root,
                      expected_sha256=args.metadata_sha256)
        result = (run_cohort(args.metadata_zip, **kwargs) if args.all_patients else
                  run(args.metadata_zip, participant_id=args.participant, **kwargs))
    except ImportError as exc:
        parser.exit(1, f"ERROR: {exc}. Install the optional prototype extra: python -m pip install -e \".[prototype]\"\n")
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"ERROR: Publication stopped: {exc}. Earlier patient publications may have completed; rerunning unchanged inputs reuses them.\n")
    except (DeltaError, pa.ArrowException) as exc:
        parser.exit(1, f"ERROR: Delta/Arrow publication failed: {exc}. Prior published bundles remain pinned; "
                    "resolve the storage/schema error before retrying.\n")
    print(canonical(result))
    print("Published metadata-only pilot; source-series/clinical alignment and binary integrity remain explicit unknowns.")


if __name__ == "__main__":
    main()
