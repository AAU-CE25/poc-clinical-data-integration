"""Exercise the distinct replay sections and the pinned reference in the normal app."""

from dataclasses import replace
from unittest.mock import patch

import pytest

from tests.test_patient_evolution import button, control, markdown, open_replay, section


def test_replay_sections_and_read_only_history(tmp_path, monkeypatch):
    analysis = tmp_path / "analysis"
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(analysis))
    app = open_replay()
    computation = {"Run persistence baseline", "Compare with later evidence"}
    assert computation.isdisjoint(w.label for w in app.button)
    assert app.get("plotly_chart") and app.dataframe
    assert not any(w.label == "Issued run" for w in app.selectbox)
    button(app, "Pin current state for comparison").click().run()

    button(app, "Open Clinical evidence").click().run()
    assert app.radio(key="replay-section").value == "Clinical evidence"
    assert not app.get("plotly_chart")
    assert [w.value for w in app.subheader] == ["Clinical evidence"]
    assert computation.isdisjoint(w.label for w in app.button)
    assert not any("pinned" in w.label.lower() for w in app.button)
    source = app.dataframe[0].value
    assert {"Raw value", "Source", "Observation ID", "Value status"} <= set(source.columns)
    row = source.loc[source["Source row"] == 1479].iloc[0]
    assert row["Raw value"] == "TF-Tumor Free" and row["Role"] == "Supports displayed status"

    with patch("vht_replay_view.AnalysisStore.list_runs", side_effect=AssertionError("Inactive saved records loaded")):
        for name in ("Overview", "Clinical evidence", "Evolution"):
            section(app, name)
            assert not app.exception
    button(app, "Open Models and outputs").click().run()
    assert app.radio(key="replay-section").value == "Models and outputs"
    assert control(app.number_input, "Clinical cutoff day").value == 31
    assert control(app.selectbox, "Evidence policy").value == "No age limit"
    assert not analysis.exists()
    button(app, "Run persistence baseline").click().run()
    run_id = control(app.selectbox, "Issued run").value
    control(app.number_input, "Clinical cutoff day").set_value(457).run()
    button(app, "Compare with later evidence").click().run()
    saved_bytes = {p: p.read_bytes() for p in analysis.rglob("*.json")}
    assert len(list(analysis.glob("runs/*/*.json"))) == len(list(analysis.glob("evaluations/*/*.json"))) == 1

    with patch("vht_replay_view.AnalysisStore.evaluate", side_effect=AssertionError("Unexpected evaluation")):
        section(app, "History and provenance")
        assert control(app.selectbox, "Issued run").value == run_id
        assert "Disagreement:** With Tumor on day 457" in markdown(app)
        assert any(node.label == "Original input and issued evidence" for node in app.expander)
        assert any(node.label == "Subsequent evidence and provenance" for node in app.expander)
        assert computation.isdisjoint(w.label for w in app.button)
        comparison_id = next(analysis.glob("evaluations/*/*.json")).stem
        control(app.selectbox, "Comparison scope").set_value(comparison_id).run()
        button(app, "Open Models and outputs").click().run()
        assert control(app.selectbox, "Comparison scope").value == comparison_id
        assert control(app.selectbox, "Issued run").value == run_id
        assert not button(app, "Compare with later evidence").disabled
        section(app, "Evolution")
        assert any(w.value == "Pinned reference" for w in app.subheader)

    assert saved_bytes == {p: p.read_bytes() for p in analysis.rglob("*.json")}
    assert not app.exception and not app.error


@pytest.mark.parametrize("presentation", ("Coordinated", "Tabular"))
def test_pin_distinguishes_settings_evidence_and_eligibility(tmp_path, monkeypatch, presentation):
    analysis = tmp_path / "analysis"
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(analysis))
    app = open_replay()
    app.radio(key="replay-presentation").set_value(presentation).run()

    def comparison_values():
        table = app.table[0].value
        assert list(table.columns) == ["Property", "Pinned reference", "Active state"]
        style = next(element.value for element in app.html if ".st-key-replay-pin-comparison" in element.value)
        assert "table-layout: fixed" in style
        assert "th:first-child { width: 28%; }" in style
        assert "th:nth-child(n+2) { width: 36%; }" in style
        return table.set_index("Property")

    button(app, "Pin current state for comparison").click().run()
    comparison_values()
    assert any("No differences" in w.value for w in app.caption)
    assert bool(app.get("plotly_chart")) == (presentation == "Coordinated")
    assert app.dataframe

    control(app.number_input, "Clinical cutoff day").set_value(365).run()
    comparison_values()
    assert any("Clinical cutoff changed" in w.value and "recorded status is unchanged" in w.value
               for w in app.caption)
    control(app.selectbox, "Evidence policy").set_value("Maximum age 180 days").run()
    comparison_values()
    button(app, "Replace pinned reference with current state").click().run()
    comparison_values()
    assert any("No differences" in w.value for w in app.caption)
    pinned, pinned_policy = app.session_state["replay-pin"]
    control(app.selectbox, "Evidence policy").set_value("No age limit").run()
    values = comparison_values()
    assert values.loc["Clinical cutoff"].tolist() == ["Day 365", "Day 365"]
    assert values.loc["Supporting evidence day"].tolist() == ["Day 31", "Day 31"]
    assert values.loc["Evidence age"].tolist() == ["334 days", "334 days"]
    assert values.loc["Recorded tumor status"].tolist() == ["Tumor Free", "Tumor Free"]
    assert values.loc["Evidence policy"].tolist() == ["Maximum age 180 days", "No age limit"]
    assert values.loc["Computational eligibility", "Active state"] == "Eligible"
    assert "exceeds the policy age limit" in values.loc["Computational eligibility", "Pinned reference"]
    assert any("Only the evidence policy changed" in w.value and "Eligibility differs" in w.value for w in app.caption)

    other_presentation = "Tabular" if presentation == "Coordinated" else "Coordinated"
    app.radio(key="replay-presentation").set_value(other_presentation).run()
    assert comparison_values().equals(values)
    control(app.number_input, "Clinical cutoff day").set_value(457).run()
    assert comparison_values().loc["Recorded tumor status"].tolist() == ["Tumor Free", "With Tumor"]
    assert any("recorded status changed" in w.value for w in app.caption)
    control(app.number_input, "Clinical cutoff day").set_value(31).run()
    assert not app.table
    assert any(w.label == "Pin current state for comparison" for w in app.button)
    assert not any("365" in w.value for w in app.caption)
    control(app.number_input, "Clinical cutoff day").set_value(365).run()
    button(app, "Clear pinned reference").click().run()
    assert not app.table
    app.session_state["replay-pin"] = (replace(pinned, patient_revision="incompatible"), pinned_policy)
    app.radio(key="replay-visibility").set_value("Retrospective review").run()
    assert not app.table
    assert any(w.label == "Pin current state for comparison" for w in app.button)
    assert not analysis.exists() and not app.exception and not app.error
