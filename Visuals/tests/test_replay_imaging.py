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
    assert app.radio(key="replay-section").value == "Anatomy and imaging"
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    assert all(item.label != "Imaging study" for item in app.selectbox)
    app.radio(key="replay-visibility").set_value("Retrospective review").run()
    assert selector(app, "Imaging study").value[0] == other["study_uid"]
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert app.radio(key="replay-section").value == "Evolution"
    assert any(node.value == "Evidence at the active cutoff" for node in app.subheader)
    assert all(item.label != "Imaging study" for item in app.selectbox)
    app.radio(key="replay-mode").set_value("TCGA-LUAD records").run()
    assert app.selectbox(key="replay-patient").value is None
    assert all(item.label != "Imaging study" for item in app.selectbox)
    app.selectbox(key="replay-patient").set_value("TCGA-05-5420").run()
    app.radio(key="replay-section").set_value("History and provenance").run()
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert app.radio(key="replay-section").value == "History and provenance"
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    app.radio(key="replay-visibility").set_value("Retrospective review").run()
    assert any(node.label == "Complete synthetic delivery log" for node in app.expander)
    assert not app.exception and not app.error


def test_linked_position_uses_native_masks_and_survives_layout_changes(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    import numpy as np
    from PIL import Image
    from streamlit.testing.v1 import AppTest
    import vht_linked_viewer as viewer
    from vht_scan_viewer import initial_source_slice

    study = declaration()
    uid = study["referenced_series_uids"][0]
    paths = [tmp_path / f"source-{i}.dcm" for i in range(7)]
    for path in paths:
        path.touch()
    seg = tmp_path / "seg.dcm"
    seg.touch()
    study["source_seg"] = str(seg)
    headers = [SimpleNamespace(
        PatientID=study["patient_id"], StudyInstanceUID=study["study_uid"], SeriesInstanceUID=uid,
        FrameOfReferenceUID=study["frame_of_reference_uid"], Rows=8, Columns=8, Modality="CT",
        ImagePositionPatient=[0, 0, i], ImageOrientationPatient=[1, 0, 0, 0, 1, 0],
        PixelSpacing=[1, 1],
    ) for i in range(7)]
    first = np.zeros((8, 8), dtype=bool)
    second = first.copy()
    first[1:3, 1:3] = True
    second[5:7, 5:7] = True
    source = {"paths": [str(p) for p in paths], "labels": {1: "Nodule"}, "modality": "CT",
              "masks": {1: [(1, first)], 5: [(1, second)]}}
    assert initial_source_slice(source) == 1
    assert initial_source_slice(dict(source, masks={})) == 3
    monkeypatch.setattr(viewer, "index_source_scans", lambda _: {uid: source["paths"]})
    monkeypatch.setattr(viewer, "find_fusion_pairs", lambda *_: [])
    monkeypatch.setattr(viewer, "series_metadata", lambda _: {
        "patient": study["patient_id"], "study": study["study_uid"],
        "frame": study["frame_of_reference_uid"], "modality": "CT",
    })
    monkeypatch.setattr(viewer, "load_scan_study", lambda *_: source)
    monkeypatch.setattr(viewer, "source_headers", lambda *_: headers)
    monkeypatch.setattr(viewer.pydicom, "dcmread", lambda path, **_: headers[paths.index(Path(path))])
    monkeypatch.setattr(viewer, "read_scan_slice", lambda _: (np.zeros((8, 8)), (1, 1)))
    monkeypatch.setattr(viewer, "linked_scene_html", lambda *_, **__: "")
    monkeypatch.setattr(viewer, "plane_geometry", lambda *_: np.zeros((4, 3)))
    monkeypatch.setattr(viewer, "plane_patch", lambda *_: None)
    monkeypatch.setattr(viewer, "send_plane", lambda *_, **__: None)
    monkeypatch.setattr(viewer, "mpr_render_slice", lambda *_: (Image.new("RGB", (8, 8)), None, 8))

    app = AppTest.from_string('''
import streamlit as st
from vht_linked_viewer import render_linked_viewer
study = st.session_state["study"]
render_linked_viewer(study, [study], ".", "linked-test")
''')
    app.session_state["study"] = study
    app.run()
    assert not app.exception and not app.error
    assert control(app.select_slider, "Linked slice").value == 1
    control(app.selectbox, "Lesion").set_value(2).run()
    assert control(app.select_slider, "Linked slice").value == 5
    control(app.select_slider, "Linked slice").set_value(4).run()
    control(app.radio, "Imaging layout").set_value("Four-panel MPR").run()
    assert control(app.selectbox, "Lesion").value == 2
    assert control(app.select_slider, "Axial slice").value == 4
    control(app.select_slider, "Coronal slice").set_value(7).run()
    control(app.radio, "Imaging layout").set_value("Single slice").run()
    assert control(app.selectbox, "Lesion").value == 2
    assert control(app.select_slider, "Linked slice").value == 4
    control(app.selectbox, "Orientation").set_value("Coronal").run()
    assert control(app.select_slider, "Linked slice").value == 7

    # A same-path geometry revision and a different SEG identity both reset the cursor.
    paths[0].write_bytes(b"fixture geometry revision")
    app.run()
    assert control(app.selectbox, "Lesion").value == 0
    assert control(app.select_slider, "Linked slice").value == 1
    control(app.selectbox, "Lesion").set_value(2).run()
    app.session_state["study"] = dict(study, seg_sop_uid="1.2.9")
    app.run()
    assert control(app.selectbox, "Lesion").value == 0
    assert control(app.select_slider, "Linked slice").value == 1
    assert not app.exception and not app.error
