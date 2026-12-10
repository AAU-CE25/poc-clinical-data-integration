"""Study-bound imaging context for the patient evolution workspace."""

from dataclasses import dataclass
import json
from pathlib import Path

import streamlit as st

MESHES = {"Lungs": "lung_mesh", "Tumor annotation": "tumour_mesh", "Nodule annotation": "nodule_mesh"}
ASSET_FIELDS = ("source_seg", *MESHES.values())
UID_FIELDS = {
    "patient_id": "PatientID", "study_uid": "StudyInstanceUID", "seg_series_uid": "SeriesInstanceUID",
    "seg_sop_uid": "SOPInstanceUID", "frame_of_reference_uid": "FrameOfReferenceUID",
}
MANIFEST = "Bundled imaging manifest"
STATUS = {
    "missing": "Missing locally", "checksum_mismatch": "Checksum mismatch", "invalid_path": "Invalid asset path",
    "identity_mismatch": "DICOM identity mismatch", "verified": "Verified locally",
    "unreadable": "Unreadable", "unsupported_geometry": "Unsupported coordinate convention",
}


@dataclass(frozen=True)
class StudyAssets:
    viewer_record: dict | None
    checks: dict[str, str]


@st.cache_data(show_spinner=False, max_entries=3)
def manifest_rows(path, modified_ns):
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or not isinstance(payload.get("studies"), list):
        raise ValueError("Unsupported imaging manifest.")
    return payload["studies"]


def bound_studies(rows, patient_key):
    """Use cohort, patient and complete DICOM identity to scope study selections."""
    studies = {}
    for row in rows:
        if (row.get("cohort_id"), row.get("patient_id")) != (patient_key.cohort_id, patient_key.patient_id):
            continue
        if not all(row.get(field) for field in UID_FIELDS):
            continue
        identity = (row["study_uid"], row["seg_series_uid"], row["seg_sop_uid"])
        if identity in studies:
            raise ValueError("Duplicate study/series/annotation identity in the selected source.")
        studies[identity] = row
    return dict(sorted(studies.items(), key=lambda item: (item[1].get("study_date") or "", item[0])))


def verify_study_assets(row, asset_root):
    """Check only the selected declaration. Never expose an unchecked mesh or SEG to a viewer."""
    import pydicom
    from vht_lakehouse import _safe_path, _sha

    record = dict(row)
    checks = {}
    for field in ASSET_FIELDS:
        if not row.get(field):
            continue
        record[field] = None
        try:
            path = _safe_path(Path(asset_root).resolve(), row[field])
        except (ValueError, TypeError):
            checks[field] = "invalid_path"
            continue
        try:
            if not path.is_file():
                checks[field] = "missing"
            elif _sha(path) != row.get("sha256", {}).get(path.name):
                checks[field] = "checksum_mismatch"
            else:
                checks[field] = "verified"
                record[field] = str(path)
        except OSError:
            checks[field] = "unreadable"
    if record.get("source_seg"):
        try:
            seg = pydicom.dcmread(record["source_seg"], stop_before_pixels=True)
            refs = {str(series.SeriesInstanceUID) for series in getattr(seg, "ReferencedSeriesSequence", ())}
            if (str(getattr(seg, "Modality", "")) != "SEG"
                    or any(str(getattr(seg, tag, "")) != row[field] for field, tag in UID_FIELDS.items())
                    or refs != set(row.get("referenced_series_uids", ()))):
                checks["source_seg"] = "identity_mismatch"
        except (OSError, ValueError, AttributeError):
            checks["source_seg"] = "unreadable"
    if row.get("source_coordinate_system") != "LPS" or row.get("units") != "mm":
        checks["coordinate_system"] = "unsupported_geometry"
    usable = (checks.get("source_seg") == "verified" and "coordinate_system" not in checks
              and any(record.get(field) for field in MESHES.values()))
    return StudyAssets(record if usable else None, checks)


def _label(row):
    from vht_progression_geometry import study_date

    return f"{study_date(row) or 'Undated'} · {row.get('algorithm') or 'Source annotation'} · {row['seg_sop_uid'][-12:]}"


def study_provenance(row, result, publication):
    from vht_progression_geometry import study_date

    date = study_date(row)
    with st.expander("Study identifiers and asset verification"):
        st.json({
            "patient_key": {"cohort_id": row["cohort_id"], "patient_id": row["patient_id"]},
            "publication_id": publication, "study_uid": row["study_uid"], "series_uid": row["seg_series_uid"],
            "seg_sop_uid": row["seg_sop_uid"], "acquisition_date": date.isoformat() if date else None,
            "asset_status": result.checks, "time_relation": "patient_link_only",
            "relation_evidence": "Same-patient lakehouse publication" if publication else "Bundled imaging manifest identity",
        })
        st.json({key: row.get(key) for key in (*UID_FIELDS, "referenced_series_uids", "annotation_type", "algorithm",
                                             "seg_spacing_mm", "source_seg", *MESHES.values(), "sha256")})
        st.write({field: STATUS[status] for field, status in result.checks.items()})


def _compare_examinations(study, first, second, assets, scope, publication):
    st.caption("Lesion correspondence is unresolved. The examinations are unregistered and measured in their own coordinate frames.")
    matching = study.get("algorithm") and study.get("algorithm") == second.get("algorithm")
    shared_roles = [role for role, field in MESHES.items() if study.get(field) and second.get(field)]
    if matching and shared_roles:
        st.caption("Source metadata shows a shared annotation role and algorithm. Acquisition protocol comparability is unresolved.")
    else:
        st.caption("The selected annotation roles or algorithms differ. Acquisition protocol comparability is unresolved.")
    another = verify_study_assets(second, assets)
    st.write(f"**Examinations:** {_label(study)} / {_label(second)}")
    if first.viewer_record is None or another.viewer_record is None:
        st.info("A verified SEG and surface are required for each examination.")
        study_provenance(second, another, publication)
        return
    fields = {role: field for role, field in MESHES.items()
              if first.viewer_record.get(field) and another.viewer_record.get(field)}
    if not fields:
        st.info("The examinations have no shared verified surface role.")
        study_provenance(second, another, publication)
        return
    from vht_progression_geometry import study_date
    from vht_progression_views import render_separate_examinations

    first_date, second_date = study_date(study), study_date(second)
    if first_date and second_date:
        st.caption(f"Recorded acquisition interval: {abs((second_date - first_date).days)} days.")
    role = st.selectbox("Surface role", fields, key=f"replay-comparison-role-{scope}-{second['seg_sop_uid']}")
    render_separate_examinations(first.viewer_record, another.viewer_record, fields[role], scope,
                                 scan_root=assets / "data/dicom_source_scans")
    study_provenance(second, another, publication)


def render_studies(patient_key, day, assets, publication, patient, replay_scope):
    """Render anatomy within an explicitly retrospective, same-patient workspace."""
    st.subheader("Anatomy and imaging")
    manifest = assets / "imaging_manifest.json"
    try:
        if publication is None:
            rows = manifest_rows(manifest, manifest.stat().st_mtime_ns)
        elif patient is not None:
            rows = getattr(patient, "imaging_metadata", ()) or patient.studies
        else:
            return
        studies = bound_studies(rows, patient_key)
    except (OSError, ValueError, TypeError) as exc:
        st.info(f"Study inventory unavailable. {exc}")
        return
    if not studies:
        st.info("No examination is declared for this patient in the selected source.")
        return
    scope = f"{replay_scope}-{patient_key.patient_id}-{publication or 'manifest'}"
    previous_scope, previous = st.session_state.get("replay-study-selection", (None, None))
    options = list(studies)
    index = options.index(previous) if previous_scope == scope and previous in studies else 0
    key = f"replay-study-{scope}"
    if key in st.session_state and st.session_state[key] not in studies:
        st.session_state[key] = options[0]
    selected = st.selectbox("Imaging study", options, index=index, key=key,
                            format_func=lambda key: _label(studies[key]))
    st.session_state["replay-study-selection"] = (scope, selected)
    study = studies[selected]
    result = verify_study_assets(study, assets)
    st.caption(f"Same patient · clinical alignment unknown. The selected clinical day ({day}) is relative to diagnosis. "
               "Examinations retain their own de-identified acquisition dates.")
    st.caption(f"Study source · {MANIFEST if publication is None else 'Selected lakehouse publication'}")
    others = [key for key, row in studies.items() if row["study_uid"] != study["study_uid"]]
    panel = st.radio("Examination view", ["Inspect examination", "Compare examinations"] if others else ["Inspect examination"],
                     horizontal=True, key=f"replay-study-panel-{scope}-{study['seg_sop_uid']}")
    study_scope = f"{scope}-{study['seg_sop_uid']}"
    if panel == "Compare examinations":
        second = st.selectbox("Second examination", others, format_func=lambda key: _label(studies[key]),
                              key=f"replay-second-study-{study_scope}")
        _compare_examinations(study, result, studies[second], assets, study_scope, publication)
    elif result.viewer_record is None:
        st.session_state.pop("vht-linked-position", None)
        st.info("Study metadata is available. The examination needs a verified SEG and at least one surface for inspection.")
    else:
        from vht_workspace import render_imaging_inspection

        # Additional same-examination records can supply verified fusion inputs.
        same_exam = [result.viewer_record]
        for key, row in studies.items():
            if key != selected and row["study_uid"] == study["study_uid"]:
                checked = verify_study_assets(row, assets)
                if checked.viewer_record is not None:
                    same_exam.append(checked.viewer_record)
        render_imaging_inspection(result.viewer_record, same_exam, assets / "data/dicom_source_scans", f"replay-{study_scope}")
    study_provenance(study, result, publication)
