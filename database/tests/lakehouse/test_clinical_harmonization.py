"""Independent literal clinical values, actual temporary Delta and offline failures."""
import hashlib
import json
from pathlib import Path

import pytest
from deltalake import DeltaTable

from lakehouse_poc.extractors.landing import target_path
from lakehouse_poc.extractors import clinic_feeds
from lakehouse_poc.lakehouse import clinical_harmonization as h
from lakehouse_poc.lakehouse import prototype as p
from lakehouse_poc.lakehouse.clinics import audit, exports, source

CONFIG = Path(__file__).resolve().parents[2] / "mappings" / "simulated_clinics_v1.json"


@pytest.fixture
def clinic(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr(requests.sessions.Session, "request",
                        lambda *a, **k: pytest.fail("Clinic simulation must remain offline"))
    config = json.loads(CONFIG.read_text())
    cases, files = [], []
    for patient, age in zip(config["patients"], [72, 55, 74, 61, 66]):
        pid, cid = patient["participant_id"], patient["case_id"]
        payload = f'''<root xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><patient>
<bcr_patient_barcode>{pid}</bcr_patient_barcode><bcr_patient_uuid>{cid}</bcr_patient_uuid>
<gender>FEMALE</gender><age_at_initial_pathologic_diagnosis precision="year">{age}</age_at_initial_pathologic_diagnosis>
<histological_type>Fixture histology</histological_type><anatomic_neoplasm_subdivision>R-Lower</anatomic_neoplasm_subdivision>
<stage_event><clinical_stage xsi:nil="true" procurement_status="Not Applicable"/>
<pathologic_stage>Stage IB</pathologic_stage><system_version>6th</system_version></stage_event>
</patient></root>'''.encode()
        patient["xml_sha256"] = hashlib.sha256(payload).hexdigest()
        case = dict(case_id=cid, submitter_id=pid, project={"project_id": "TCGA-LUAD"})
        file = dict(file_id=patient["file_id"], file_name="fixture.xml", file_size=len(payload),
                    md5sum=hashlib.md5(payload).hexdigest(), access="open", data_type="Clinical Supplement",
                    data_format="BCR XML", cases=[case])
        path = target_path(tmp_path / "raw", dict(file, project_id="TCGA-LUAD"))
        path.parent.mkdir(parents=True)
        path.write_bytes(payload)
        cases.append(case)
        files.append(file)
    mapping, plan, archive = (tmp_path / n for n in ("mapping.json", "plan.json", "metadata.zip"))
    mapping.write_text(json.dumps(config))
    plan.write_text(json.dumps(dict(format="vht-full-clinical-1", cases=cases, files=files)))
    archive.write_bytes(b"Isolated clinical-only fixture metadata, no imaging references")
    output = tmp_path / "lakehouse"
    output.mkdir()
    exports = tmp_path / "simulation" / "exports"
    manifests = h.export_batch(mapping, plan, tmp_path / "raw", exports)
    kwargs = dict(mapping_path=mapping, plan_path=plan, raw_root=tmp_path / "raw",
                  metadata_zip=archive, output=output, report_path=tmp_path / "simulation" / "report.json")
    return manifests, kwargs, exports


def rows(root, table, layer="silver"):
    return DeltaTable(str(root / layer / table)).to_pyarrow_table().to_pylist()


def versions(root):
    paths = [root / "silver" / n for n in (*p.SILVER_TABLES, *h.AUDIT_TABLES)]
    paths.append(root / "gold" / "patient_bundles")
    return {str(path): DeltaTable(str(path)).version() for path in paths}


def initial(clinic):
    manifests, kwargs, _ = clinic
    return h.ingest_batch(manifests, **kwargs)


def test_initial_five_patient_three_clinic_batch_and_exact_replay(clinic):
    manifests, kwargs, exports = clinic
    first = initial(clinic)
    assert first["status"] == "published" and len(first["publications"]) == 15
    assert {r["clinic_id"] for r in first["publications"]} == {"A", "B", "C"}
    assert len({r["participant_id"] for r in first["publications"]}) == 5
    for publication in first["publications"]:
        bundle = p.read_bundle(kwargs["output"], publication["bundle_id"])
        person, diagnosis = bundle["records"]["participants"][0], bundle["records"]["clinical_facts"][0]
        assert person["gender"] == "FEMALE"
        assert diagnosis["pathologic_stage"] == "Stage IB" and diagnosis["system_version"] == "6th"
        assert diagnosis["clinical_stage"] is None and diagnosis["clinical_date"] is None
        cell = json.loads(diagnosis["source_values_json"])["stage_event/clinical_stage"]
        assert cell["missing_reason"] == "Not Applicable"
        assert cell["upstream_gdc"]["attributes"]["procurement_status"] == "Not Applicable"
        assert len(bundle["records"]["clinical_facts"]) == 1
        assert not bundle["records"]["annotations"] and bundle["predictions"] is None
        if publication["local_patient_id"] == "B-001":
            age = json.loads(person["source_values_json"])["age_at_initial_pathologic_diagnosis"]
            assert person["age_at_initial_pathologic_diagnosis"] is None
            assert age["missing_reason"] == "synthetic_export_omission"
            assert age["upstream_gdc"]["value"] == "72"
    before = versions(kwargs["output"])
    again_paths = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports)
    assert again_paths == manifests
    second = h.ingest_batch(again_paths, **kwargs)
    assert first["publications"] == second["publications"]
    assert versions(kwargs["output"]) == before
    assert len(rows(kwargs["output"], "clinic_identity_mappings")) == 15
    assert len(rows(kwargs["output"], "clinic_validation_results")) == 15


def test_existing_export_and_publication_replay_after_code_fingerprint_changes(clinic, monkeypatch):
    manifests, kwargs, export_root = clinic
    for path in manifests:
        manifest = json.loads(path.read_text())
        manifest["generator_sha256"] = "0" * 64
        path.write_bytes((h.canonical(manifest) + "\n").encode())
    with monkeypatch.context() as old:
        old.setattr(h, "adapter_fingerprint", lambda: "0" * 64)
        old.setattr(exports, "adapter_fingerprint", lambda: "0" * 64)
        old_export = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"],
                                    export_root, correction=True)
        first = h.ingest_batch(manifests, **kwargs)
        correction = h.ingest_batch(old_export, **kwargs)
    original_manifests = {path: path.read_bytes() for path in (*manifests, *old_export)}
    before = versions(kwargs["output"])
    assert h.adapter_fingerprint() != "0" * 64
    assert h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"],
                          export_root) == manifests
    assert h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"],
                          export_root, correction=True) == old_export
    assert all(path.read_bytes() == original for path, original in original_manifests.items())
    assert h.ingest_batch(manifests, **kwargs)["publications"] == first["publications"]
    assert h.ingest_batch(old_export, **kwargs)["publications"] == correction["publications"]
    assert versions(kwargs["output"]) == before


@pytest.mark.parametrize("module", [h, source, audit, clinic_feeds])
def test_refactored_adapter_fingerprints_actual_dependency_sources(module, tmp_path, monkeypatch):
    before = h.adapter_fingerprint()
    copied = tmp_path / Path(module.__file__).name
    copied.write_bytes(Path(module.__file__).read_bytes())
    monkeypatch.setattr(module, "__file__", str(copied))
    assert h.adapter_fingerprint() == before
    copied.write_bytes(copied.read_bytes() + b"\n# modified source\n")
    assert h.adapter_fingerprint() != before
    copied.unlink()
    with pytest.raises(FileNotFoundError):
        h.adapter_fingerprint()


def test_correction_retains_old_values_fact_ids_publications_and_replay(clinic):
    manifests, kwargs, exports = clinic
    first = initial(clinic)
    old_id = next(r["bundle_id"] for r in first["publications"] if r["local_patient_id"] == "B-001")
    old = p.read_bundle(kwargs["output"], old_id)
    correction = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports, True)
    revised = h.ingest_batch(correction, **kwargs)
    new_id = revised["publications"][0]["bundle_id"]
    new = p.read_bundle(kwargs["output"], new_id)
    assert old_id != new_id and p.read_bundle(kwargs["output"], old_id) == old
    assert old["records"]["participants"][0]["age_at_initial_pathologic_diagnosis"] is None
    assert new["records"]["participants"][0]["age_at_initial_pathologic_diagnosis"] == 72
    assert new["execution"]["clinic_profile"]["previous_export_sha256"] == old["execution"]["clinic_profile"]["export_sha256"]
    for table in ("participants", "clinical_facts"):
        assert old["records"][table][0]["fact_id"] == new["records"][table][0]["fact_id"]
        assert old["records"][table][0]["row_id"] != new["records"][table][0]["row_id"]
    assert len(rows(kwargs["output"], "patient_bundles", "gold")) == 16
    before = versions(kwargs["output"])
    assert h.ingest_batch(correction, **kwargs)["publications"] == revised["publications"]
    assert h.ingest_batch(manifests, **kwargs)["publications"] == first["publications"]
    assert versions(kwargs["output"]) == before


@pytest.mark.parametrize("damage,reason", [
    ("identity", "Unmapped"), ("code", "unmapped value code"),
    ("age", "Invalid integer"), ("structure", "CSV headers"), ("upstream", "provenance contradicts"),
])
def test_invalid_batch_is_quarantined_without_partial_gold_and_rejected_replay_is_idempotent(clinic, damage, reason):
    manifests, kwargs, _ = clinic
    path = next(m for m in manifests if m.parent.parent.name == "B-002")
    manifest = json.loads(path.read_text())
    feed = path.parent / "feed.csv"
    if damage == "identity":
        manifest["local_patient_id"] = "UNMAPPED"
    elif damage == "upstream":
        manifest["upstream_cells"]["participant"]["gender"]["value"] = "MALE"
    else:
        payload = feed.read_bytes()
        if damage == "code":
            payload = payload.replace(b",sex,F,", b",sex,X,")
        elif damage == "age":
            payload = payload.replace(b",age_years,55,", b",age_years,fifty,")
        else:
            payload = payload.replace(b"missing_code", b"value", 1)
        feed.write_bytes(payload)
        manifest["export_sha256"] = hashlib.sha256(payload).hexdigest()
    path.write_text(json.dumps(manifest))
    with pytest.raises(h.BatchRejected) as error:
        h.ingest_batch(manifests, **kwargs)
    assert error.value.report["status"] == "rejected" and not error.value.report["publications"]
    assert reason in json.dumps(error.value.report)
    assert not (kwargs["output"] / "gold").exists()
    assert not (kwargs["output"] / "silver" / "participants").exists()
    table = kwargs["output"] / "silver" / "clinic_validation_results"
    before = DeltaTable(str(table)).version()
    with pytest.raises(h.BatchRejected):
        h.ingest_batch(manifests, **kwargs)
    assert DeltaTable(str(table)).version() == before
    assert sum(r["status"] == "rejected" for r in rows(kwargs["output"], table.name)) == 1
    assert list((kwargs["output"] / "bronze").glob("*/clinic_manifest.json"))


def test_mapping_version_collision_is_rejected_and_v2_keeps_v1_readable(clinic):
    _, kwargs, exports = clinic
    first = initial(clinic)
    old = p.read_bundle(kwargs["output"], first["publications"][0]["bundle_id"])
    config = json.loads(kwargs["mapping_path"].read_text())
    config["clinics"]["B"]["codes"]["gender"] = {"FEM": "FEMALE", "M": "MALE"}
    kwargs["mapping_path"].write_text(json.dumps(config))
    changed = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports.parent / "changed")
    with pytest.raises(h.BatchRejected, match="rejected"):
        h.ingest_batch(changed, **kwargs)
    assert len(rows(kwargs["output"], "patient_bundles", "gold")) == 15
    config["mapping_version"] = "clinic-mapping-2"
    kwargs["mapping_path"].write_text(json.dumps(config))
    v2 = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports.parent / "v2")
    result = h.ingest_batch([next(m for m in v2 if m.parent.parent.name == "B-001")], **kwargs)
    assert len(result["publications"]) == 1
    assert p.read_bundle(kwargs["output"], first["publications"][0]["bundle_id"]) == old


def test_failed_correction_reuses_unpublished_revisions_and_retains_old_gold(clinic, monkeypatch):
    _, kwargs, exports = clinic
    first = initial(clinic)
    old_id = next(r["bundle_id"] for r in first["publications"] if r["local_patient_id"] == "B-001")
    old = p.read_bundle(kwargs["output"], old_id)
    correction = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports, True)
    append = p.append_revisions
    def fail(path, *args):
        if path.name == "clinical_facts":
            raise OSError("injected clinical storage failure")
        return append(path, *args)
    monkeypatch.setattr(p, "append_revisions", fail)
    with pytest.raises(OSError, match="injected"):
        h.ingest_batch(correction, **kwargs)
    assert json.loads(kwargs["report_path"].read_text())["status"] == "failed"
    assert len(rows(kwargs["output"], "patient_bundles", "gold")) == 15
    assert p.read_bundle(kwargs["output"], old_id) == old
    assert not (kwargs["output"] / ".writer.lock").exists()
    monkeypatch.setattr(p, "append_revisions", append)
    h.ingest_batch(correction, **kwargs)
    assert len(rows(kwargs["output"], "participants")) == 16
    assert len(rows(kwargs["output"], "patient_bundles", "gold")) == 16


def test_missing_or_corrupt_audit_pin_prevents_read_and_gold(clinic, monkeypatch):
    first = initial(clinic)
    _, kwargs, _ = clinic
    lookup = h.stored_rows
    monkeypatch.setattr(h, "stored_rows", lambda root, name: [] if name == "clinic_validation_results" else lookup(root, name))
    with pytest.raises(ValueError, match="pinned clinic audit"):
        p.read_bundle(kwargs["output"], first["publications"][0]["bundle_id"])


def test_missing_validation_pin_prevents_initial_gold_and_reports_failure(clinic, monkeypatch):
    manifests, kwargs, _ = clinic
    lookup = h.stored_rows
    monkeypatch.setattr(h, "stored_rows", lambda root, name: [] if name == "clinic_validation_results" else lookup(root, name))
    with pytest.raises(ValueError, match="pinned clinic audit"):
        h.ingest_batch(manifests, **kwargs)
    assert not (kwargs["output"] / "gold").exists()
    assert json.loads(kwargs["report_path"].read_text())["status"] == "failed"


def test_malformed_mapping_configuration_is_retained_and_quarantined(clinic):
    _, kwargs, exports = clinic
    config = json.loads(kwargs["mapping_path"].read_text())
    config["identities"][0]["participant_id"] = "TCGA-00-UNKNOWN"
    kwargs["mapping_path"].write_text(json.dumps(config))
    with pytest.raises(h.BatchRejected):
        h.ingest_batch(None, exports_root=exports, **kwargs)
    assert not (kwargs["output"] / "gold").exists()
    assert rows(kwargs["output"], "clinic_validation_results")[0]["status"] == "rejected"
    assert list((kwargs["output"] / "bronze").glob("*/clinic_mapping.json"))


def test_identical_unmapped_submissions_share_one_immutable_quarantine_result(clinic):
    manifests, kwargs, exports = clinic
    path = next(m for m in manifests if m.parent.parent.name == "B-002")
    manifest = json.loads(path.read_text())
    manifest["local_patient_id"] = "UNMAPPED"
    path.write_text(json.dumps(manifest))
    other = exports / "invalid-copy"
    other.mkdir()
    (other / "manifest.json").write_bytes(path.read_bytes())
    (other / "feed.csv").write_bytes((path.parent / "feed.csv").read_bytes())
    with pytest.raises(h.BatchRejected):
        h.ingest_batch([path, other / "manifest.json"], **kwargs)
    assert len(rows(kwargs["output"], "clinic_validation_results")) == 1
    assert not (kwargs["output"] / "gold").exists()


def test_correction_requires_published_predecessor_and_exports_cannot_replace_old_revision(clinic):
    _, kwargs, exports = clinic
    correction = h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports, True)
    with pytest.raises(h.BatchRejected) as error:
        h.ingest_batch(correction, **kwargs)
    assert "predecessor" in json.dumps(error.value.report)
    feed = exports / "A" / "A-001" / "r0001" / "feed.ndjson"
    feed.write_bytes(b"external changed content")
    with pytest.raises(ValueError, match="Immutable clinic export differs"):
        h.export_batch(kwargs["mapping_path"], kwargs["plan_path"], kwargs["raw_root"], exports)
