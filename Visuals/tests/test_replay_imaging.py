"""Study-context acceptance tests with isolated manifests and no downloads."""

import hashlib
from types import SimpleNamespace

import pandas as pd
import pytest
from pydicom.dataset import Dataset

from lakehouse_poc.vht_replay.observations import LUAD, PatientKey
from tests.test_patient_evolution import control, open_replay
from tests.test_prepare_imaging import dataset
from vht_replay_imaging import StudyAssets, bound_studies, verify_study_assets

PATIENT = PatientKey(LUAD, "TCGA-50-5072")


def declaration(index=1, patient=PATIENT.patient_id):
    return {"patient_id": patient, "cohort_id": LUAD, "study_uid": f"1.2.3.{index}",
            "seg_series_uid": f"1.2.4.{index}", "seg_sop_uid": f"1.2.5.{index}",
            "frame_of_reference_uid": f"1.2.6.{index}", "referenced_series_uids": [f"1.2.7.{index}"],
            "study_date": f"2000010{index}", "clinical_day": None, "source_coordinate_system": "LPS",
            "units": "mm", "algorithm": "Synthetic test algorithm", "source_seg": "seg.dcm", "nodule_mesh": "mesh.stl"}


def test_study_binding_scopes_both_cohort_and_patient():
    first = declaration()
    cross_patient = declaration(2, "TCGA-05-5420")
    wrong_cohort = {**declaration(3), "cohort_id": "TCGA-LUSC"}
    incomplete = {**declaration(4), "seg_sop_uid": None}
    assert list(bound_studies([first, cross_patient, wrong_cohort, incomplete], PATIENT).values()) == [first]
    with pytest.raises(ValueError, match="Duplicate study"):
        bound_studies([first, first], PATIENT)


def test_asset_verification_requires_hashes_and_exact_dicom_identity(tmp_path):
    row = declaration()
    missing = verify_study_assets(row, tmp_path)
    assert missing == StudyAssets(None, {"source_seg": "missing", "nodule_mesh": "missing"})

    seg = dataset(patient=PATIENT.patient_id)
    seg.StudyInstanceUID = row["study_uid"]
    seg.SeriesInstanceUID = row["seg_series_uid"]
    seg.SOPInstanceUID = row["seg_sop_uid"]
    seg.file_meta.MediaStorageSOPInstanceUID = seg.SOPInstanceUID
    seg.FrameOfReferenceUID = row["frame_of_reference_uid"]
    source = Dataset()
    source.SeriesInstanceUID = row["referenced_series_uids"][0]
    seg.ReferencedSeriesSequence = [source]
    seg.save_as(tmp_path / "seg.dcm", enforce_file_format=True)
    (tmp_path / "mesh.stl").write_bytes(b"fixture mesh payload")
    row["sha256"] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in tmp_path.iterdir()}
    verified = verify_study_assets(row, tmp_path)
    assert verified.viewer_record is not None
    assert set(verified.checks.values()) == {"verified"}
    for changed in ({"seg_series_uid": "1.2.9"}, {"referenced_series_uids": ["1.2.10"]}, {"patient_id": "TCGA-17-Z060"}):
        mismatch = verify_study_assets({**row, **changed}, tmp_path)
        assert mismatch.viewer_record is None and mismatch.checks["source_seg"] == "identity_mismatch"
    assert verify_study_assets({**row, "source_seg": "../seg.dcm"}, tmp_path).checks["source_seg"] == "invalid_path"
    (tmp_path / "mesh.stl").write_bytes(b"changed")
    damaged = verify_study_assets(row, tmp_path)
    assert damaged.viewer_record is None and damaged.checks["nodule_mesh"] == "checksum_mismatch"


def test_anatomy_scope_study_selection_and_missing_assets(tmp_path, monkeypatch):
    first, second = declaration(), declaration(2)
    other = declaration(3, "TCGA-05-5420")
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    monkeypatch.setattr("vht_replay_imaging.manifest_rows", lambda *_: [first, second, other])
    monkeypatch.setattr("vht_replay_imaging.verify_study_assets", lambda *_: StudyAssets(None, {"source_seg": "missing"}))
    publications = pd.DataFrame([("bundle-a", PATIENT.patient_id, "2026-10-02", LUAD, "")],
                                columns=["bundle_id", "participant_id", "published_at", "project_id", "source_label"])
    monkeypatch.setattr("vht_data_source.IsolatedLakehouseDataSource.publications", lambda *_: publications)
    monkeypatch.setattr("vht_data_source.IsolatedLakehouseDataSource.patient", lambda *_: SimpleNamespace(
        patient_id=PATIENT.patient_id, cohort_id=LUAD, simulated=False, publication_id="bundle-a",
        imaging_metadata=[first, other], studies=[],
    ))

    def selector(app, name):
        return next(widget for widget in app.selectbox if widget.label == name)

    app = open_replay()
    app.selectbox(key="replay-patient").set_value(PATIENT.patient_id).run()
    app.radio(key="replay-section").set_value("Anatomy and imaging").run()
    assert all(item.label != "Imaging study" for item in app.selectbox)
    app.radio(key="replay-visibility").set_value("Retrospective review").run()
    assert len(selector(app, "Imaging study").options) == 2
    second_key = (second["study_uid"], second["seg_series_uid"], second["seg_sop_uid"])
    selector(app, "Imaging study").set_value(second_key).run()
    control(app.slider, "Clinical timeline").set_value(180).run()
    assert selector(app, "Imaging study").value == second_key
    assert any("alignment unknown" in item.value and "180" in item.value for item in app.caption)
    assert any("needs a verified SEG" in item.value for item in app.info)
    exam_view = next(item for item in app.radio if item.label == "Examination view")
    exam_view.set_value("Compare examinations").run()
    assert len(selector(app, "Second examination").options) == 1
    assert any("correspondence is unresolved" in item.value for item in app.caption)
    app.radio(key="replay-presentation").set_value("Tabular").run()
    assert selector(app, "Imaging study").value == second_key
    assert len(selector(app, "Second examination").options) == 1
    control(app.checkbox, "Choose a same-patient lakehouse publication").check().run()
    control(app.selectbox, "Context publication").set_value("bundle-a").run()
    assert len(selector(app, "Imaging study").options) == 1
    assert selector(app, "Imaging study").value[0] == first["study_uid"]
    app.selectbox(key="replay-patient").set_value("TCGA-05-5420").run()
    assert next(item for item in app.radio if item.label == "Patient workspace").value == "Anatomy and imaging"
    assert selector(app, "Imaging study").value[0] == other["study_uid"]
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert next(item for item in app.radio if item.label == "Patient workspace").value == "Clinical evidence"
    assert any(node.value == "Evidence at the active cutoff" for node in app.subheader)
    assert all(item.label != "Imaging study" for item in app.selectbox)
    app.radio(key="replay-mode").set_value("TCGA-LUAD records").run()
    assert next(item for item in app.radio if item.label == "Patient workspace").value == "Clinical evidence"
    assert any(node.value == "Evidence at the active cutoff" for node in app.subheader)
    app.radio(key="replay-section").set_value("Source context").run()
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert app.radio(key="replay-section").value == "Source context"
    assert any(node.label == "Complete synthetic delivery log" for node in app.expander)
    assert not app.exception and not app.error
