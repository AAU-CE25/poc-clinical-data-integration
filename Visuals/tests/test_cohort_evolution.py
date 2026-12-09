"""Exercise the normal Streamlit cohort route using the frozen LUAD source."""

from lakehouse_poc.vht_replay.cohort import CohortStore, CutoffRule, Operation
from lakehouse_poc.vht_replay.observations import LUAD
from tests.test_patient_evolution import button, control, markdown, open_replay


def open_cohort(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    app.radio(key="replay-research-view").set_value("Cohort analysis").run(timeout=25)
    assert not app.exception and not app.error
    return app


def test_cohort_projection_drill_down_and_return_preserve_context(tmp_path, monkeypatch):
    calls = []
    original = CohortStore.run

    def observe(self, spec, inputs, **kwargs):
        calls.append(spec)
        return original(self, spec, inputs, **kwargs)

    monkeypatch.setattr(CohortStore, "run", observe)
    app = open_cohort(tmp_path, monkeypatch)
    assert not calls
    assert app.text_input(key="cohort-days").value == "180, 365"
    button(app, "Run cohort replay").click().run(timeout=25)
    assert len(calls) == 1 and calls[0].operation == Operation.PROJECT
    generation = control(app.selectbox, "Completed cohort generation").value
    assert control(app.metric, "Roster patients").value == "585"
    assert not any("Retrospective comparison" in heading.value for heading in app.subheader)
    assert not any("Issued forecast" in frame.value for frame in app.dataframe)
    control(app.selectbox, "Result cutoff").set_value(365).run()
    policy = next(key for key in calls[0].policies if key.max_age_days == 180)
    control(app.selectbox, "Result policy").set_value(policy.key).run()
    control(app.checkbox, "Only policy changes").check().run()
    control(app.text_input, "Find patient").set_value("TCGA-05-5420").run()
    assert control(app.selectbox, "Inspect cohort patient").value == "TCGA-05-5420"
    rows = next(frame.value for frame in app.dataframe if "Observation age (days)" in frame.value)
    assert rows["Patient"].tolist() == ["TCGA-05-5420"]
    assert rows["Observation age (days)"].tolist() == [334]
    button(app, "Open patient at selected cutoff and policy").click().run()
    assert app.radio(key="replay-research-view").value == "Patient workspace"
    assert app.selectbox(key="replay-patient").value == "TCGA-05-5420"
    assert control(app.slider, "Clinical timeline").value == control(app.number_input, "Clinical cutoff day").value == 365
    assert control(app.selectbox, "Evidence policy").value == "Maximum age 180 days"
    assert "exceeds the policy age limit" in markdown(app)
    assert "With Tumor" not in markdown(app)
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    app.radio(key="replay-research-view").set_value("Cohort analysis").run()
    assert control(app.selectbox, "Completed cohort generation").value == generation
    assert control(app.selectbox, "Result cutoff").value == 365
    assert control(app.selectbox, "Result policy").value == policy.key
    assert control(app.text_input, "Find patient").value == "TCGA-05-5420"
    assert control(app.checkbox, "Only policy changes").value
    assert len(calls) == 1 and not app.exception and not app.error
    fresh = open_cohort(tmp_path, monkeypatch)
    assert control(fresh.selectbox, "Completed cohort generation").value == generation
    assert control(fresh.metric, "Roster patients").value == "585"
    assert len(calls) == 1


def test_cohort_review_targets_stay_separate_and_return_to_review(tmp_path, monkeypatch):
    app = open_cohort(tmp_path, monkeypatch)
    button(app, "Run cohort replay").click().run(timeout=25)
    restricted_generation = control(app.selectbox, "Completed cohort generation").value
    assert not any("evaluate" in option.lower() for option in control(app.selectbox, "Cohort computation").options)
    app.radio(key="cohort-visibility").set_value("Retrospective review").run()
    app.checkbox(key="cohort-first-usable").check().run()
    button(app, "Run cohort replay").click().run(timeout=25)
    reviewed = control(app.selectbox, "Completed cohort generation").value
    assert reviewed != restricted_generation
    assert control(app.metric, "Issued forecasts").value == "458"
    assert control(app.metric, "Usable subsequent target").value == "258 of 458"
    assert control(app.metric, "Agreements among targets").value == "205 of 258"
    control(app.text_input, "Find patient").set_value("TCGA-05-5420").run()
    assert "With Tumor on day 457" in markdown(app)
    button(app, "Open patient at selected cutoff and policy").click().run()
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    assert control(app.number_input, "Clinical cutoff day").value == 31
    assert "With Tumor" not in markdown(app)
    app.radio(key="replay-research-view").set_value("Cohort analysis").run()
    assert app.radio(key="cohort-visibility").value == "Retrospective review"
    assert control(app.selectbox, "Completed cohort generation").value == reviewed
    assert control(app.text_input, "Find patient").value == "TCGA-05-5420"
    app.radio(key="cohort-visibility").set_value("Cutoff-restricted replay").run()
    assert control(app.selectbox, "Completed cohort generation").value == restricted_generation
    assert all("evaluate" not in option.lower() for option in control(app.selectbox, "Completed cohort generation").options)
    assert "With Tumor on day 457" not in markdown(app)
    assert all(metric.label != "Usable subsequent target" for metric in app.metric)
    store = CohortStore(tmp_path / "analysis")
    assert len(store.list_generations(LUAD)) == 2
    assert store.get_generation(reviewed)["specification"]["cutoff_rule"] == CutoffRule.FIRST_USABLE
    assert not app.exception and not app.error
