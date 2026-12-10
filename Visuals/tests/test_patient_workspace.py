"""Exercise guarded source handoffs in the normal app with small publication fixtures."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from tests.test_patient_evolution import button, control, markdown, open_replay
from vht_patient_workspace import ReplayEntry, SourceTransition

PATIENT = "TCGA-05-5420"
LUAD = "TCGA-LUAD"
RESTRICTED = "Cutoff-restricted replay"


def publication(bundle, pid=PATIENT, cohort=LUAD, simulated=False):
    return dict(bundle_id=bundle, participant_id=pid, project_id=cohort, published_at="2026-10-02",
                source_label="SIMULATED clinic fixture" if simulated else "", has_declared_model=False)


def patient_view(row):
    return SimpleNamespace(patient_id=row["participant_id"], cohort_id=row["project_id"],
                           publication_id=row["bundle_id"], simulated=bool(row["source_label"]),
                           studies=[], annotation_count=0, imaging_metadata=[],
                           summary={"clinical_record_count": 0, "cards": [], "followup": []},
                           timeline={"events": [], "undated_records": []}, provenance={}, asset_checks=pd.DataFrame())


@pytest.fixture
def sources(tmp_path, monkeypatch):
    rows = {row["bundle_id"]: row for row in [publication("gdc-a"), publication("gdc-b"),
            publication("simulated-a", simulated=True), publication("other-patient", "TCGA-50-5072"),
            publication("other-cohort", cohort="TCGA-LUSC"), publication("publication-only", pid="TCGA-ZZ-0000")]}
    index = Mock(side_effect=lambda *_: pd.DataFrame(rows.values()))
    load = Mock(side_effect=lambda pid, bid: patient_view(rows[bid]))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "isolated-source"))
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setattr("vht_data_source.IsolatedLakehouseDataSource.publications", index)
    monkeypatch.setattr("vht_data_source.IsolatedLakehouseDataSource.patient", load)
    return rows, index, load


def open_review(app):
    app.radio(key="replay-section").set_value("Anatomy and imaging").run()
    button(app, "Enter retrospective review").click().run()
    control(app.checkbox, "Choose a same-patient lakehouse publication").check().run()
    return control(app.selectbox, "Context publication")


def test_same_patient_publication_round_trip_restores_restricted_controls(sources, tmp_path):
    _, index, load = sources
    app = open_replay()
    control(app.number_input, "Clinical cutoff day").set_value(365).run()
    control(app.selectbox, "Evidence policy").set_value("Maximum age 180 days").run()
    index.assert_not_called()
    picker = open_review(app)
    assert picker.value is None
    assert len(picker.options) == 3
    load.assert_not_called()
    picker.set_value("gdc-b").run()
    control(app.number_input, "Clinical cutoff day").set_value(457).run()
    button(app, "Open selected publication").click().run()
    assert not app.exception and not app.error
    assert app.radio(key="vht-patient-source").value == "TCGA publications"
    assert not any(w.label == "Patient" for w in app.selectbox)
    assert any(title.value == PATIENT for title in app.title)
    assert app.session_state["vht-publication-case"].publication == "gdc-b"
    app.radio(key="patient_view_page").set_value("Provenance").run()
    versions = next(table.value for table in app.dataframe if "Publication" in table.value)
    assert versions.loc[versions["Status"] == "Selected", "Publication"].tolist() == ["gdc-b"]
    assert all(call.args == (PATIENT, "gdc-b") for call in load.call_args_list)
    button(app, "Return to cutoff-restricted replay").click().run()
    assert app.selectbox(key="replay-patient").value == PATIENT
    assert app.radio(key="replay-visibility").value == RESTRICTED
    assert control(app.number_input, "Clinical cutoff day").value == 365
    assert control(app.selectbox, "Evidence policy").value == "Maximum age 180 days"
    assert "With Tumor" not in markdown(app)
    app.run()
    assert app.selectbox(key="replay-patient").value == PATIENT
    assert not (tmp_path / "analysis").exists()


def test_restricted_destinations_do_not_call_retrospective_loaders(sources, monkeypatch):
    _, index, load = sources

    def forbidden(*_):
        raise AssertionError("Retrospective loader called during restricted replay")

    index.side_effect = load.side_effect = forbidden
    monkeypatch.setattr("vht_replay_imaging.manifest_rows", forbidden)
    monkeypatch.setattr("vht_replay_view._read_cox", forbidden)
    app = open_replay()
    for section in ("Anatomy and imaging", "Models and outputs", "History and provenance"):
        app.radio(key="replay-section").set_value(section).run()
        assert not app.exception and not app.error
        assert not any(w.label in ("Context publication", "Imaging study", "Archived output version") for w in app.selectbox)
    app.radio(key="vht-patient-source").set_value("TCGA publications").run()
    assert not app.exception and not app.error
    assert button(app, "Open retrospective TCGA publications")
    index.assert_not_called()


def test_patient_change_revokes_review_before_examination_load(sources, monkeypatch):
    app = open_replay()
    open_review(app)
    monkeypatch.setattr("vht_replay_imaging.manifest_rows", Mock(side_effect=AssertionError("Review grant was carried")))
    app.selectbox(key="replay-patient").set_value("TCGA-50-5072").run()
    assert not app.exception
    assert app.radio(key="replay-visibility").value == RESTRICTED
    assert button(app, "Enter retrospective review")


def browse_publications(app):
    app.radio(key="vht-patient-source").set_value("TCGA publications").run()
    button(app, "Open retrospective TCGA publications").click().run()


def test_publication_first_replay_and_overlapping_simulated_identity(sources):
    app = open_replay()
    browse_publications(app)
    app.radio(key="tcga-source").set_value("Simulated clinic publications").run()
    control(app.selectbox, "Patient").set_value(PATIENT).run()
    assert any("SIMULATED clinic fixture" in node.value for node in app.caption)
    assert not any(w.label == "Open cutoff-restricted replay" for w in app.button)
    assert app.session_state["vht-publication-case"].publication == "simulated-a"

    app.radio(key="tcga-source").set_value("GDC publications").run()
    app.selectbox(key="tcga-cohort").set_value(LUAD).run()
    control(app.selectbox, "Patient").set_value("TCGA-50-5072").run()
    assert app.session_state["vht-publication-case"].publication == "other-patient"
    button(app, "Open cutoff-restricted replay").click().run()
    assert app.selectbox(key="replay-patient").value == "TCGA-50-5072"
    assert app.radio(key="replay-visibility").value == RESTRICTED
    assert control(app.number_input, "Clinical cutoff day").value == 0
    assert not app.exception and not app.error


def test_missing_replay_patient_stays_in_publication_and_lusc_has_no_replay(sources):
    app = open_replay()
    browse_publications(app)
    control(app.selectbox, "Patient").set_value("TCGA-ZZ-0000").run()
    button(app, "Open cutoff-restricted replay").click().run()
    assert any("unavailable in the frozen LUAD source" in node.value for node in app.info)
    assert app.session_state["vht-publication-case"].patient == "TCGA-ZZ-0000"
    app.selectbox(key="tcga-cohort").set_value("TCGA-LUSC").run()
    control(app.selectbox, "Patient").set_value(PATIENT).run()
    assert app.session_state["vht-publication-case"].cohort == "TCGA-LUSC"
    assert not any(w.label == "Open cutoff-restricted replay" for w in app.button)


def test_replay_only_case_and_wrong_loaded_publication_fail_closed(sources):
    rows, _, load = sources
    del rows["gdc-a"], rows["gdc-b"]
    app = open_replay()
    app.radio(key="replay-section").set_value("Anatomy and imaging").run()
    button(app, "Enter retrospective review").click().run()
    control(app.checkbox, "Choose a same-patient lakehouse publication").check().run()
    assert any("No same-patient GDC publication" in node.value for node in app.info)
    load.assert_not_called()
    assert app.selectbox(key="replay-patient").value == PATIENT

    rows["gdc-a"] = publication("gdc-a")
    from vht_publication_view import publication_index

    publication_index.clear()
    app.run()
    load.side_effect = lambda *_: patient_view(rows["other-cohort"])
    control(app.selectbox, "Context publication").set_value("gdc-a").run()
    assert any("does not match the selected real patient" in node.value for node in app.info)
    assert not any(w.label == "Open selected publication" for w in app.button)


@pytest.mark.parametrize("field,value", [("patient", "TCGA-50-5072"), ("cohort", "TCGA-LUSC"),
                                         ("revision", "obsolete"), ("source_digest", "different-archive")])
def test_incompatible_return_is_consumed_and_never_switches_to_another_patient(sources, field, value):
    app = open_replay()
    open_review(app).set_value("gdc-b").run()
    button(app, "Open selected publication").click().run()
    assert not app.exception and not app.error
    origin = app.session_state["vht-publication-case"]
    entry = app.session_state["vht-publication-return"]
    app.session_state["vht-transition"] = SourceTransition(origin, replace(entry, case=replace(entry.case, **{field: value})))
    app.run()
    assert not app.exception and not app.error
    assert "vht-transition" not in app.session_state
    if field in {"patient", "cohort"}:
        assert app.radio(key="vht-patient-source").value == "TCGA publications"
        assert app.session_state["vht-publication-case"] == origin
    else:
        assert app.selectbox(key="replay-patient").value is None
        assert any("requested replay patient" in w.value for w in app.warning)
    app.run()
    assert not app.exception
    if field in {"revision", "source_digest"}:
        assert app.selectbox(key="replay-patient").value is None


def test_delayed_publication_request_cannot_reuse_grant_after_review_exit(sources):
    app = open_replay()
    open_review(app).set_value("gdc-b").run()
    origin = app.session_state["replay-case"]
    stale = SourceTransition(origin, app.session_state["replay-reviewed-publication"])
    app.radio(key="replay-visibility").set_value(RESTRICTED).run()
    app.session_state["vht-transition"] = stale
    app.run()
    assert app.radio(key="vht-patient-source").value == "Patient replay"
    assert app.radio(key="replay-visibility").value == RESTRICTED
    assert "vht-transition" not in app.session_state
    assert any("no longer matches" in w.value for w in app.warning)
    assert not app.exception


def test_missing_frozen_source_during_bound_return_keeps_requested_identity(sources, monkeypatch):
    app = open_replay()
    open_review(app).set_value("gdc-b").run()
    button(app, "Open selected publication").click().run()
    entry = app.session_state["vht-publication-return"]
    assert isinstance(entry, ReplayEntry) and entry.case.patient == PATIENT
    monkeypatch.setattr("vht_replay_view._luad_dataset", lambda *_: None)
    button(app, "Return to cutoff-restricted replay").click().run()
    assert not app.exception
    assert not any(w.label == "LUAD patient" for w in app.selectbox)
    assert any("requested replay patient" in w.value for w in app.warning)


def test_explicit_patient_selection_and_active_only_overview(sources):
    _, index, load = sources
    app = open_replay(select_patient=False)
    assert app.selectbox(key="replay-patient").value is None
    assert not app.number_input and not app.get("plotly_chart")
    assert "replay-case" not in app.session_state
    app.selectbox(key="replay-patient").set_value(PATIENT).run()
    assert app.radio(key="replay-section").value == "Overview"
    assert app.radio(key="replay-section").options == [
        "Overview", "Evolution", "Anatomy and imaging", "Clinical evidence",
        "Models and outputs", "History and provenance",
    ]
    assert "Tumor Free" in markdown(app)
    assert not app.get("plotly_chart")
    assert not any(w.label == "Run persistence baseline" for w in app.button)
    app.radio(key="replay-section").set_value("Clinical evidence").run()
    assert app.dataframe and not app.get("plotly_chart")
    app.radio(key="replay-section").set_value("Models and outputs").run()
    assert "Tumor Free" in markdown(app)
    assert not button(app, "Run persistence baseline").disabled
    app.selectbox(key="replay-patient").set_value(None).run()
    assert "replay-case" not in app.session_state and not app.number_input
    index.assert_not_called()
    browse_publications(app)
    assert control(app.selectbox, "Patient").value is None
    load.assert_not_called()
    control(app.selectbox, "Patient").set_value("TCGA-50-5072").run()
    assert app.radio(key="patient_view_page").options == [
        "Overview", "Evolution", "Anatomy and imaging", "Clinical evidence",
        "Models and outputs", "History and provenance",
    ]
    assert not app.exception


def test_restricted_run_reopens_after_section_and_publication_round_trip(sources, tmp_path):
    app = open_replay()
    button(app, "Open Models and outputs").click().run()
    button(app, "Run persistence baseline").click().run()
    run_id = control(app.selectbox, "Issued run").value
    assert run_id
    original = {p: p.read_bytes() for p in (tmp_path / "analysis").rglob("*.json")}
    app.radio(key="replay-section").set_value("Overview").run()
    app.radio(key="replay-section").set_value("Models and outputs").run()
    assert control(app.selectbox, "Issued run").value == run_id
    open_review(app).set_value("gdc-b").run()
    control(app.number_input, "Clinical cutoff day").set_value(457).run()
    button(app, "Open selected publication").click().run()
    button(app, "Return to cutoff-restricted replay").click().run()
    assert control(app.number_input, "Clinical cutoff day").value == 31
    assert app.radio(key="replay-section").value == "Evolution"
    assert any("Selected forecast · Tumor Free · issued day 31" in item.value for item in app.caption)
    button(app, "Open Models and outputs").click().run()
    assert control(app.selectbox, "Issued run").value == run_id
    assert all(w.label != "Comparison scope" for w in app.selectbox)
    assert original == {p: p.read_bytes() for p in (tmp_path / "analysis").rglob("*.json")}
    assert not app.exception and not app.error
