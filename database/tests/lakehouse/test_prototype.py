import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest

pytest.importorskip("deltalake")
pytest.importorskip("pyarrow")
from deltalake import DeltaTable

from lakehouse_poc.lakehouse import pilot_inputs as source
from lakehouse_poc.lakehouse import prototype as p
from lakehouse_poc.extractors.landing import target_path
from lakehouse_poc.extractors.sample_data import DATA_TYPES

CASE = "00000000-0000-0000-0000-000000000001"
PID = source.PARTICIPANT
XML = f"""<b:root xmlns:b="urn:bcr" xmlns:c="urn:clinical" xmlns:s="urn:stage"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<b:patient>
 <b:bcr_patient_barcode>{PID}</b:bcr_patient_barcode><b:bcr_patient_uuid>{CASE}</b:bcr_patient_uuid>
 <c:gender>FEMALE</c:gender><c:age_at_initial_pathologic_diagnosis precision="year">57</c:age_at_initial_pathologic_diagnosis>
 <c:histological_type>Source histology</c:histological_type>
 <c:anatomic_neoplasm_subdivision>R-Lower</c:anatomic_neoplasm_subdivision>
 <c:days_to_initial_pathologic_diagnosis precision="day">0</c:days_to_initial_pathologic_diagnosis>
 <s:stage_event><s:pathologic_stage procurement_status="Discrepancy"/>
 <s:clinical_stage procurement_status="Not Applicable" xsi:nil="true"/>
 <s:system_version>6th</s:system_version></s:stage_event>
 <c:vital_status>Dead</c:vital_status><c:days_to_death>2174</c:days_to_death>
 <c:days_to_last_followup procurement_status="Not Available"/>
 <c:follow_ups>
 <c:follow_up><b:bcr_followup_uuid>follow-1</b:bcr_followup_uuid><c:vital_status>Alive</c:vital_status>
 <c:days_to_last_followup precision="day">10</c:days_to_last_followup></c:follow_up>
 <c:follow_up><b:bcr_followup_uuid>follow-2</b:bcr_followup_uuid><c:vital_status>Dead</c:vital_status>
 <c:days_to_last_followup precision="day">10</c:days_to_last_followup></c:follow_up>
 </c:follow_ups>
 <c:drugs><c:drug><b:bcr_drug_uuid>drug-1</b:bcr_drug_uuid><c:drug_name>Source drug</c:drug_name>
 <c:days_to_drug_therapy_start precision="day">-12</c:days_to_drug_therapy_start>
 <c:days_to_drug_therapy_end procurement_status="Not Available"/></c:drug></c:drugs>
 <c:biologically_unrelated><c:pathologic_stage>DO NOT USE</c:pathologic_stage></c:biologically_unrelated>
</b:patient></b:root>""".encode()


def csv_text(rows, delimiter=","):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter=delimiter, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def annotation(patient=PID, sop="1.2.3.4", study="1.2", series="1.2.3"):
    segments = [
        dict(number=1, label="Lung", role="lung", algorithm_type="AUTOMATIC", algorithm="BAMF-Lung-FDG-PET-CT",
             positive_voxels=4),
        dict(number=2, label="FDG-Avid Tumor", role="tumour", algorithm_type="AUTOMATIC",
             algorithm="BAMF-Lung-FDG-PET-CT", positive_voxels=1),
    ]
    status = dict(lung="available", tumour="available", nodule="not_available")
    return {
        "cohort_id": source.PROJECT, "patient_id": patient, "study_uid": study, "study_date": "19950521",
        "clinical_day": None, "date_note": "De-identified; not aligned.",
        "seg_series_uid": series, "seg_sop_uid": sop, "series_description": "Source AI segmentation",
        "frame_of_reference_uid": "1.99", "referenced_series_uids": ["1.88", "1.77"],
        "annotation_type": "Source segmentation (AUTOMATIC)", "algorithm": "BAMF-Lung-FDG-PET-CT",
        "source_coordinate_system": "LPS", "units": "mm", "seg_spacing_mm": [1.0, 1.0, 5.0],
        "source_seg": f"external/{sop}/source_seg.dcm", "preparation_fingerprint": "1" * 64,
        "preparation": {"segments": segments, "annotation_status": status, "grid_shape": [2, 2, 2],
                        "spacing_mm": [1.0, 1.0, 5.0], "slice_spacing_source": "SpacingBetweenSlices",
                        "origin_lps_mm": [0.0, 0.0, -5.0],
                        "index_to_lps_matrix": [[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [5.0, 0.0, 0.0]],
                        "mesh_method": "marching_cubes level 0.5, zero-padded, unsmoothed", "ignored_labels": []},
        "annotation_status": status, "lung_mesh": f"external/{sop}/lung.stl",
        "tumour_mesh": f"external/{sop}/tumour.stl",
        "sha256": {"source_seg.dcm": "2" * 64, "lung.stl": "3" * 64, "tumour.stl": "4" * 64},
    }


def metadata(objects):
    imaging, inventory, segments = [], [], []
    for a in objects:
        original = dict(
            file=f"incoming/{a['seg_sop_uid']}.dcm", sha256=a["sha256"]["source_seg.dcm"],
            patient_id=a["patient_id"], study_uid=a["study_uid"], sop_uid=a["seg_sop_uid"],
            series_description=a["series_description"], original_path=f"original/{a['seg_sop_uid']}.dcm",
            series_uid=a["seg_series_uid"], collection_id="tcga_luad", annotation_group="fdg",
        )
        inventory.append(original)
        row = {f: a[f] for f in (
            "cohort_id", "patient_id", "study_uid", "study_date", "seg_series_uid", "seg_sop_uid",
            "series_description", "frame_of_reference_uid", "annotation_type", "algorithm",
            "source_coordinate_system", "units", "source_seg",
        )}
        row.update(clinical_day="", collection_id="tcga_luad", annotation_group="fdg",
                   input_file=original["file"], source_sha256=original["sha256"],
                   referenced_series_uids=json.dumps(a["referenced_series_uids"]),
                   pixel_spacing_row_mm="1.0", pixel_spacing_column_mm="1.0", slice_spacing_mm="5.0")
        for role in source.ROLES:
            row[f"{role}_status"] = a["annotation_status"][role]
            row[f"{role}_mesh"] = a.get(f"{role}_mesh", "")
        imaging.append(row)
        for segment in a["preparation"]["segments"]:
            segments.append({f: a[f] for f in ("cohort_id", "patient_id", "study_uid", "seg_sop_uid")} | segment)
    return {
        "README.md": "Synthetic fixture. Viewer joint LPS-to-RAS is a declared contract only.",
        "SOURCE_INVENTORY.json": inventory, "cohorts.json": {"cohorts": [{"cohort_id": source.PROJECT}]},
        "clinical_table_schema.csv": [{"table": "absent.csv", "column": "age", "note": "No clinical rows"}],
        "dataset_summary.json": {"model_outputs_included": False},
        "imaging_manifest.json": {"schema_version": 1, "studies": objects},
        "imaging_metadata.csv": imaging, "segment_metadata.csv": segments,
        "patient_coverage.csv": [{"cohort_id": source.PROJECT, "patient_id": PID, "followup_rows": "999"}],
    }


def write_zip(path, data):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in data.items():
            archive.writestr(name, csv_text(value) if name.endswith(".csv") else
                             json.dumps(value) if name.endswith(".json") else value)


@pytest.fixture
def pilot(tmp_path):
    cohort = [dict(project_id=source.PROJECT, participant_id=PID, case_id=CASE)]
    rows = []
    for i, dtype in enumerate(sorted(DATA_TYPES)):
        rows.append(dict(file_id=f"file-{i}", file_name="source.xml", data_type=dtype,
                         data_format="BCR XML" if "Supplement" in dtype else "TSV",
                         project_id=source.PROJECT, case_id=CASE, case_submitter_id=PID, access="open",
                         md5sum=hashlib.md5(XML).hexdigest(), file_size=str(len(XML)), gdc_data_release="fixture"))
    refs = [dict(project_id=source.PROJECT, participant_id=PID, collection=source.PROJECT,
                 study_instance_uid="1.2", series_instance_uid="1.77", modality="CT", image_count="3")]
    for name, records in (("cohort.tsv", cohort), ("manifest.tsv", rows), ("ct.tsv", refs)):
        (tmp_path / name).write_text(csv_text(records, "\t"), encoding="utf-8")
    clinical = next(r for r in rows if r["data_type"] == "Clinical Supplement")
    xml_path = target_path(tmp_path / "raw", clinical)
    xml_path.parent.mkdir(parents=True)
    xml_path.write_bytes(XML)
    data = metadata([annotation(), annotation("TCGA-99-9999", "2.3.4.5", "2.3", "2.3.4")])
    archive = tmp_path / "metadata.zip"
    write_zip(archive, data)
    kwargs = dict(output=tmp_path / "output", cohort=tmp_path / "cohort.tsv", manifest=tmp_path / "manifest.tsv",
                  imaging_manifest=tmp_path / "ct.tsv", raw_root=tmp_path / "raw")
    return archive, kwargs, data, xml_path


def delta_rows(root, name, layer="silver"):
    return DeltaTable(str(root / layer / name)).to_pyarrow_table().to_pylist()


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    import requests

    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("Pilot must not call live APIs"))


def test_real_delta_rows_schema_and_exact_lineage(pilot):
    archive, kwargs, data, _ = pilot
    result = p.run(archive, **kwargs, expected_sha256=source.digest(archive.read_bytes()))
    root = kwargs["output"]
    assert result["counts"] == dict(participants=1, clinical_facts=5, studies=1, series=2,
                                   annotations=1, segments=2, source_references=2, model_assets=2, asset_inputs=2)
    participant = delta_rows(root, "participants")[0]
    assert participant["gender"] == "FEMALE" and participant["age_at_initial_pathologic_diagnosis"] == 57
    clinical = delta_rows(root, "clinical_facts")
    diagnosis = next(r for r in clinical if r["kind"] == "diagnosis")
    assert diagnosis["pathologic_stage"] is None and diagnosis["clinical_stage"] is None
    cells = json.loads(diagnosis["source_values_json"])
    assert cells["stage_event/pathologic_stage"]["missing_reason"] == "Discrepancy"
    assert cells["stage_event/clinical_stage"]["missing_reason"] == "Not Applicable"
    assert cells["stage_event/clinical_stage"]["attributes"]["{http://www.w3.org/2001/XMLSchema-instance}nil"] == "true"
    assert diagnosis["system_version"] == "6th" and diagnosis["days_to_initial_pathologic_diagnosis"] == 0
    follows = [r for r in clinical if r["record_context"] == "follow_ups/follow_up"]
    assert len(follows) == 2 and {r["days_to_last_followup"] for r in follows} == {10}
    assert {r["source_record_id"] for r in follows} == {"follow-1", "follow-2"}
    assert next(r for r in clinical if r["kind"] == "treatment")["days_to_drug_therapy_start"] == -12
    ann = delta_rows(root, "annotations")[0]
    assert ann["clinical_day"] is None and ann["axis_convention"] is None and ann["derived_at"] is None
    assert ann["source_release"] is None and ann["source_object_version_uuid"] is None
    assert ann["grid_shape"] == [2, 2, 2] and ann["index_to_lps_matrix"][2] == [5, 0, 0]
    assert ann["availability_status"] == "declared" and ann["integrity_status"] == "not_checked"
    refs = delta_rows(root, "source_references")
    assert {r["referenced_series_uid"] for r in refs} == {"1.77", "1.88"}
    missing = next(r for r in refs if r["referenced_series_uid"] == "1.88")
    assert missing["resolved_series_version_id"] is None and missing["source_modality"] is None
    assert missing["referenced_sop_uid"] is None and missing["referenced_frames"] is None
    for asset in delta_rows(root, "model_assets"):
        assert asset["availability_status"] == "declared" and asset["integrity_status"] == "not_checked"
        assert not (root / asset["external_runtime_path"]).exists()
    bundle = p.read_bundle(root, result["bundle_id"])
    assert bundle["predictions"] is None and bundle["survival_label"] is None
    assert bundle["clinical_alignment"] == "unknown_unaligned"
    assert bundle["execution"]["dependencies"]["deltalake"]
    for record in bundle["sources"].values():
        payload = (root / record["path"]).read_bytes()
        assert source.digest(payload) == record["sha256"] and len(payload) == record["bytes"]
    assert bundle["sources"]["metadata.zip"]["sha256"] == source.digest(archive.read_bytes())
    assert all(r["participant_id"] == PID for rows in bundle["records"].values() for r in rows)
    assert {r["row_id"] for r in delta_rows(root, "segments")} == {
        r["segment_version_id"] for r in delta_rows(root, "asset_inputs")}
    assert all(pin["table_version"] == 0 for pin in bundle["silver"].values())


def test_idempotent_rerun_no_delta_commits_or_duplicate_facts(pilot):
    archive, kwargs, _, _ = pilot
    first = p.run(archive, **kwargs)
    before = {name: delta_rows(kwargs["output"], name) for name in p.SILVER_TABLES}
    second = p.run(archive, **kwargs)
    assert first == second
    assert before == {name: delta_rows(kwargs["output"], name) for name in p.SILVER_TABLES}
    assert len(delta_rows(kwargs["output"], "patient_bundles", "gold")) == 1
    assert DeltaTable(str(kwargs["output"] / "gold" / "patient_bundles")).version() == 0
    receipts = [json.loads(line) for line in (kwargs["output"] / "bronze" / "receipts.jsonl").read_text().splitlines()]
    assert [r["status"] for r in receipts] == ["validated_inputs", "published"] * 2
    assert receipts[0]["batch_id"] != receipts[2]["batch_id"]


def test_changed_annotation_preserves_prior_revisions_and_bundle(pilot):
    archive, kwargs, data, _ = pilot
    first = p.run(archive, **kwargs)
    data["imaging_manifest.json"]["studies"][0]["sha256"]["source_seg.dcm"] = "9" * 64
    data["SOURCE_INVENTORY.json"][0]["sha256"] = "9" * 64
    data["imaging_metadata.csv"][0]["source_sha256"] = "9" * 64
    data["imaging_manifest.json"]["studies"][0]["date_note"] = "Revised metadata note; alignment still unknown"
    write_zip(archive, data)
    second = p.run(archive, **kwargs)
    assert second["bundle_id"] != first["bundle_id"]
    annotations = delta_rows(kwargs["output"], "annotations")
    assert len(annotations) == 2
    assert len({r["annotation_id"] for r in annotations}) == 1
    assert len({r["row_id"] for r in annotations}) == 2
    assert len(delta_rows(kwargs["output"], "participants")) == 1
    assert len(delta_rows(kwargs["output"], "segments")) == 4
    assert p.read_bundle(kwargs["output"], first["bundle_id"])["silver"]["annotations"]["table_version"] == 0
    assert p.read_bundle(kwargs["output"], second["bundle_id"])["silver"]["annotations"]["table_version"] == 1


def test_annotation_alternatives_and_multi_segment_mesh_are_preserved(pilot):
    archive, kwargs, _, _ = pilot
    automatic = annotation()
    automatic["preparation"]["segments"].append(
        dict(automatic["preparation"]["segments"][0], number=3, label="Additional lung region"))
    corrected = annotation(sop="1.2.3.8", series=automatic["seg_series_uid"])
    corrected["series_description"] = "Source radiologist 2 corrected variant"
    corrected["annotation_type"] = "Source segmentation (SEMIAUTOMATIC)"
    for segment in corrected["preparation"]["segments"]:
        segment["algorithm_type"] = "SEMIAUTOMATIC"
    write_zip(archive, metadata([automatic, corrected]))
    result = p.run(archive, **kwargs)
    bundle = p.read_bundle(kwargs["output"], result["bundle_id"])
    assert len(bundle["records"]["studies"]) == 1
    assert len(bundle["records"]["series"]) == 2  # One CT reference and one SEG series with two objects.
    assert len(bundle["records"]["annotations"]) == 2
    assert len(bundle["records"]["segments"]) == 5
    assert len(bundle["records"]["model_assets"]) == 4
    lung = next(r for r in bundle["records"]["model_assets"]
                if r["external_runtime_path"] == automatic["lung_mesh"])
    assert len([r for r in bundle["records"]["asset_inputs"] if r["asset_version_id"] == lung["row_id"]]) == 2
    assert bundle["selection_policy"] == "all pilot annotations; no preferred variant"


@pytest.mark.parametrize("damage,match", [
    ("duplicate_annotation", "Duplicate annotation"), ("duplicate_segment", "Duplicate segment"),
    ("orphan_segment", "Orphan segment"), ("orphan_inventory", "Orphan inventory"),
    ("wrong_patient", "patient_id contradiction"), ("wrong_hash", "hash declarations disagree"),
    ("wrong_series", "seg_series_uid contradiction"), ("orphan_mesh", "Mesh/segment role"),
    ("bad_geometry", "geometry"), ("clinical_alignment", "unknown clinical alignment"),
    ("reference_disagreement", "Source-series references disagree"),
])
def test_invalid_cross_file_metadata_blocks_publication(pilot, damage, match):
    archive, kwargs, data, _ = pilot
    if damage == "duplicate_annotation":
        data["imaging_manifest.json"]["studies"].append(copy.deepcopy(data["imaging_manifest.json"]["studies"][0]))
    elif damage == "duplicate_segment":
        data["segment_metadata.csv"].append(dict(data["segment_metadata.csv"][0]))
    elif damage == "orphan_segment":
        data["segment_metadata.csv"].append(dict(data["segment_metadata.csv"][0], seg_sop_uid="unmatched"))
    elif damage == "orphan_inventory":
        data["SOURCE_INVENTORY.json"].append(dict(data["SOURCE_INVENTORY.json"][0], sop_uid="unmatched"))
    elif damage == "wrong_patient":
        data["imaging_metadata.csv"][0]["patient_id"] = "wrong"
    elif damage == "wrong_hash":
        data["SOURCE_INVENTORY.json"][0]["sha256"] = "5" * 64
    elif damage == "wrong_series":
        data["SOURCE_INVENTORY.json"][0]["series_uid"] = "wrong"
    elif damage == "orphan_mesh":
        a = data["imaging_manifest.json"]["studies"][0]
        a["nodule_mesh"] = "external/nodule.stl"
        data["imaging_metadata.csv"][0]["nodule_mesh"] = a["nodule_mesh"]
    elif damage == "bad_geometry":
        data["imaging_manifest.json"]["studies"][0]["preparation"]["index_to_lps_matrix"][0][0] = float("nan")
    elif damage == "clinical_alignment":
        data["imaging_manifest.json"]["studies"][0]["clinical_day"] = 0
    else:
        data["imaging_metadata.csv"][0]["referenced_series_uids"] = "1.100"
    write_zip(archive, data)
    with pytest.raises(ValueError, match=match):
        p.run(archive, **kwargs)
    assert not (kwargs["output"] / "gold").exists()
    assert not (kwargs["output"] / "silver").exists()
    assert not (kwargs["output"] / ".writer.lock").exists()


@pytest.mark.parametrize("damage,match", [
    ("zip", "ZIP SHA256 mismatch"), ("xml", "Size/checksum mismatch"),
    ("missing_xml", "gdc-sample-data"), ("zip_path", "nine named export"),
])
def test_checksums_and_safe_archive_reads(pilot, damage, match):
    archive, kwargs, _, xml_path = pilot
    expected = None
    if damage == "zip":
        expected = "0" * 64
    elif damage == "xml":
        xml_path.write_bytes(b"bad")
    elif damage == "missing_xml":
        xml_path.unlink()
    else:
        with zipfile.ZipFile(archive, "a") as z:
            z.writestr("../outside.txt", "not extracted")
    with pytest.raises(ValueError, match=match):
        p.run(archive, **kwargs, expected_sha256=expected)
    assert not (archive.parent.parent / "outside.txt").exists()
    assert not (kwargs["output"] / "gold").exists()


def test_controlled_publication_failure_keeps_old_bundle_and_retry_recovers(pilot, monkeypatch):
    archive, kwargs, data, _ = pilot
    first = p.run(archive, **kwargs)
    data["imaging_manifest.json"]["studies"][0]["date_note"] = "Changed annotation interpretation"
    write_zip(archive, data)
    original = p.append_revisions

    def fail_assets(path, rows, schema, key):
        if path.name == "model_assets":
            raise OSError("injected write failure")
        return original(path, rows, schema, key)

    monkeypatch.setattr(p, "append_revisions", fail_assets)
    with pytest.raises(OSError, match="injected"):
        p.run(archive, **kwargs)
    assert len(delta_rows(kwargs["output"], "patient_bundles", "gold")) == 1
    assert p.read_bundle(kwargs["output"], first["bundle_id"])["participant_id"] == PID
    assert not (kwargs["output"] / ".writer.lock").exists()
    receipts = (kwargs["output"] / "bronze" / "receipts.jsonl").read_text().splitlines()
    assert json.loads(receipts[-1])["status"] == "failed"
    monkeypatch.setattr(p, "append_revisions", original)
    second = p.run(archive, **kwargs)
    assert second["bundle_id"] != first["bundle_id"]
    assert len(delta_rows(kwargs["output"], "patient_bundles", "gold")) == 2
    assert len(delta_rows(kwargs["output"], "annotations")) == 2


def test_writer_lock_is_exclusive(pilot):
    archive, kwargs, _, _ = pilot
    with p.writer_lock(kwargs["output"]):
        with pytest.raises(ValueError, match="writer lock exists"):
            p.run(archive, **kwargs)
    assert not (kwargs["output"] / ".writer.lock").exists()


def test_existing_bronze_corruption_is_not_silently_overwritten(pilot):
    archive, kwargs, _, _ = pilot
    first = p.run(archive, **kwargs)
    bundle = p.read_bundle(kwargs["output"], first["bundle_id"])
    path = kwargs["output"] / bundle["sources"]["metadata.zip"]["path"]
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Corrupt immutable Bronze"):
        p.run(archive, **kwargs)
    assert path.read_bytes() == b"corrupt"
    assert len(delta_rows(kwargs["output"], "patient_bundles", "gold")) == 1


def test_exact_source_uid_cannot_resolve_to_another_study(pilot):
    archive, kwargs, _, _ = pilot
    text = kwargs["imaging_manifest"].read_text()
    kwargs["imaging_manifest"].write_text(text.replace("\t1.2\t", "\t1.200\t"), encoding="utf-8")
    with pytest.raises(ValueError, match="contradictory study"):
        p.run(archive, **kwargs)
    assert not (kwargs["output"] / "silver").exists()


def test_pinned_read_validation_failure_prevents_gold(pilot, monkeypatch):
    archive, kwargs, _, _ = pilot
    monkeypatch.setattr(p, "verify_pinned", lambda *args: (_ for _ in ()).throw(ValueError("Pinned read failure")))
    with pytest.raises(ValueError, match="Pinned read failure"):
        p.run(archive, **kwargs)
    assert not (kwargs["output"] / "gold").exists()
    assert json.loads((kwargs["output"] / "bronze" / "receipts.jsonl").read_text().splitlines()[-1])["status"] == "failed"


def test_duplicate_json_properties_are_rejected(pilot):
    archive, kwargs, data, _ = pilot
    with zipfile.ZipFile(archive, "w") as z:
        for name, value in data.items():
            if name == "imaging_manifest.json":
                value = json.dumps(value).replace('"schema_version": 1', '"schema_version": 2, "schema_version": 1')
            elif name.endswith(".json"):
                value = json.dumps(value)
            elif name.endswith(".csv"):
                value = csv_text(value)
            z.writestr(name, value)
    with pytest.raises(ValueError, match="Duplicate JSON property"):
        p.run(archive, **kwargs)
    assert not (kwargs["output"] / "gold").exists()

def test_namespace_identity_and_dtd_errors():
    with pytest.raises(ValueError, match="identity contradicts"):
        source.clinical_projection(XML.replace(PID.encode(), b"TCGA-99-9999"), CASE)
    with pytest.raises(ValueError, match="DTD/entity"):
        source.clinical_projection(b"<!DOCTYPE root>" + XML, CASE)
    with pytest.raises(ValueError, match="DTD/entity"):
        source.clinical_projection(("<!DOCTYPE root>" + XML.decode()).encode("utf-16"), CASE)
    with pytest.raises(ValueError, match="Ambiguous XML"):
        source.clinical_projection(XML.replace(b"<c:gender>FEMALE</c:gender>",
                                              b"<c:gender>FEMALE</c:gender><c:gender>MALE</c:gender>"), CASE)


def test_cli_missing_input_is_nonzero_and_never_success(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        p.main(["--metadata-zip", str(tmp_path / "absent.zip"), "--output", str(tmp_path / "output")])
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert "ERROR:" in captured.err and "Published metadata-only" not in captured.out


def test_runtime_fingerprint_is_independent_of_working_directory(tmp_path, monkeypatch):
    before = p.runtime()
    monkeypatch.chdir(tmp_path)
    assert p.runtime() == before


@pytest.mark.parametrize("module_name", ["pilot_inputs", "barcode", "cohort", "landing", "manifest", "sample_data"])
def test_runtime_fingerprints_actual_dependency_sources(module_name, tmp_path, monkeypatch):
    module = getattr(p, module_name)
    before = p.runtime()["code_sha256"]
    source_path = tmp_path / Path(module.__file__).name
    content = Path(module.__file__).read_bytes()
    source_path.write_bytes(content)
    monkeypatch.setattr(module, "__file__", str(source_path))
    assert p.runtime()["code_sha256"] == before
    source_path.write_bytes(content + b"\n# changed dependency source\n")
    assert p.runtime()["code_sha256"] != before


def test_runtime_does_not_hide_missing_dependency_source(tmp_path, monkeypatch):
    monkeypatch.setattr(p.manifest, "__file__", str(tmp_path / "missing_manifest.py"))
    with pytest.raises(FileNotFoundError):
        p.runtime()
