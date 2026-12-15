"""Check the crate against the persisted bytes and the existing replay reference cases."""

from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from extensions.ro_crate.export import export_run
from lakehouse_poc.vht_replay.execution import (
    MAX_180_DAYS, NO_AGE_LIMIT, ComparisonSelector, prepare_request,
)
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, load_luad_archive, synthetic_history
from lakehouse_poc.vht_replay.records import AnalysisStore, RecordError
from lakehouse_poc.vht_replay.state import StateSelector, project

ROOT = Path(__file__).resolve().parents[3]
ORACLE = json.loads((ROOT / "experiments/vht_replay/oracle.json").read_bytes())


def issue(store, history, day=10, arrival=1, policy=NO_AGE_LIMIT, dataset=None):
    state = project(StateSelector.for_history(history, day, arrival), history)
    return store.issue(prepare_request(state, policy), state.selector, history, policy, dataset=dataset)


def snapshot(root):
    return {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in root.rglob("*") if path.is_file()}


def assert_crate(folder, store, run, comparisons):
    data = {p.name: json.loads(p.read_bytes()) for p in folder.glob("*.json")}
    graph = data.pop("ro-crate-metadata.json")["@graph"]
    entities = {e["@id"]: e for e in graph}
    assert len(entities) == len(graph)
    root = entities["./"]
    assert entities["ro-crate-metadata.json"]["conformsTo"] == {"@id": "https://w3id.org/ro/crate/1.1"}
    assert root["conformsTo"] == {"@id": "https://w3id.org/ro/wfrun/process/0.5"}
    assert entities["ro-crate-metadata.json"]["about"] == {"@id": "./"}
    files = {ref["@id"] for ref in root["hasPart"]}
    assert files == {p.name for p in folder.iterdir()} - {"ro-crate-metadata.json"}
    for name in files:
        assert entities[name]["@type"] == "File"
        assert entities[name]["sha256"] == hashlib.sha256((folder / name).read_bytes()).hexdigest()

    def references(value):
        if isinstance(value, dict):
            if "@id" in value:
                assert value["@id"] in entities
            for child in value.values():
                references(child)
        elif isinstance(value, list):
            for child in value:
                references(child)

    references(graph)
    action, = [e for e in graph if e["@type"] == "CreateAction"]
    assert action["identifier"] == run["run_id"]
    assert root["mentions"] == {"@id": action["@id"]}
    assert {"agent", "startTime", "endTime"}.isdisjoint(action)
    assert entities["issued-run.json"]["dateCreated"] == run["created_at"]
    assert root["datePublished"] != run["created_at"]
    model = entities[action["instrument"]["@id"]]
    request = run["request"]
    assert model["@type"] == "SoftwareApplication"
    assert model["identifier"] == request["model_id"]
    assert model["softwareVersion"] == str(request["model_version"])
    assert {obj["@id"] for obj in action["object"]} == {"request.json", "policy.json", "support.json"}
    assert action["result"] == {"@id": "output.json"}
    assert data["request.json"] == request
    assert data["policy.json"] == run["policy"]
    assert data["output.json"] == {"endpoint": run["endpoint"], "output": run["output"]}
    assert data["issued-run.json"]["payload"] == run
    original = next(store.root.glob(f"runs/*/{run['run_id']}.json"))
    assert (folder / "issued-run.json").read_bytes() == original.read_bytes()
    support = data["support.json"]
    assert [row["observation_id"] for row in support] == request["input_observation_ids"]
    assert all(row in run["issued_state"]["observations"] for row in support)
    assert set(data) == {"issued-run.json", "request.json", "policy.json", "output.json", "support.json",
                         *(f"evaluation-{e['evaluation_id']}.json" for e in comparisons)}
    for comparison in comparisons:
        name = f"evaluation-{comparison['evaluation_id']}.json"
        assert entities[name]["about"] == {"@id": action["@id"]}
        assert data[name] == comparison
        assert set(comparison["target_observation_ids"]).isdisjoint(request["input_observation_ids"])


def test_checked_in_example_and_cli_without_history(tmp_path):
    extension = ROOT / "extensions/ro_crate"
    example = extension / "example"
    original = (example / "issued-run.json").read_bytes()
    envelope = json.loads(original)
    key = synthetic_history().patient_key
    store = AnalysisStore(tmp_path / "store")
    run_id = envelope["key"]
    source = store.root / f"runs/{digest(asdict(key))}/{run_id}.json"
    source.parent.mkdir(parents=True)
    source.write_bytes(original)
    run = store.get_run(key, run_id)
    comparisons = [json.loads(p.read_bytes()) for p in example.glob("evaluation-*.json")]
    assert {e["evaluation_selector"]["state"]["arrival_cutoff"] for e in comparisons} == {3, 4, 6}
    assert_crate(example, store, run, comparisons)

    # This minimal store has only the original envelope. No fixtures or
    # evaluations can be read from it and none should be silently generated.
    destination = tmp_path / "export"
    subprocess.run([sys.executable, "-B", extension / "export.py", store.root,
                    key.cohort_id, key.patient_id, run_id, destination], cwd=tmp_path, check=True)
    assert_crate(destination, store, run, [])


def test_correction_and_distinct_history_revision(tmp_path):
    ref = ORACLE["synthetic"]
    history = synthetic_history()
    store = AnalysisStore(tmp_path / "store")
    run = issue(store, history)
    assert run["output"] == ref["output"]
    assert run["issued_state"]["selector"]["arrival_cutoff"] == ref["issue_arrival"]
    key = history.patient_key
    original = snapshot(store.root)
    evaluations = []
    for arrival, target in [(3, ref["first_target"]), (4, ref["corrected_target"])]:
        selector = StateSelector.for_history(history, ref["target_day"], arrival)
        comparison = store.evaluate(run["run_id"], history, ComparisonSelector(selector))
        assert comparison["target_label"] == target
        evaluations.append(comparison)
        before = snapshot(store.root)
        folder = tmp_path / str(arrival)
        export_run(store.root, key, run["run_id"], folder)
        assert_crate(folder, store, run, evaluations)
        assert snapshot(store.root) == before

    # In the standard fixture both arrivals share a revision. Also exercise a
    # changed revision by extending a delivery prefix with the correction.
    prefix = replace(history, deliveries=history.deliveries[:3])
    updated = replace(history, deliveries=history.deliveries[:4])
    assert prefix.revision != updated.revision
    old = issue(store, prefix, 20, 3, MAX_180_DAYS)
    export_run(store.root, key, old["run_id"], tmp_path / "before")
    new = issue(store, updated, 20, 4, MAX_180_DAYS)
    assert old["output"] == ref["first_target"] != new["output"] == ref["corrected_target"]
    export_run(store.root, key, old["run_id"], tmp_path / "after")
    for folder in ("before", "after"):
        assert_crate(tmp_path / folder, store, old, [])
    assert original.items() <= snapshot(store.root).items()


def test_only_contributing_rows_are_support(tmp_path):
    dataset = load_luad_archive(ROOT / "ML/survival_demo/data/raw" / ARCHIVE_NAME)
    ref = ORACLE["real"]
    history = dataset.histories[ref["patient_id"]]
    store = AnalysisStore(tmp_path / "store")
    run = issue(store, history, ref["target_day"], None, dataset=dataset)
    folder = tmp_path / "crate"
    export_run(store.root, history.patient_key, run["run_id"], folder)
    assert_crate(folder, store, run, [])
    assert len(run["issued_state"]["observations"]) == 4
    assert {row["source_ref"]["row"] for row in json.loads((folder / "support.json").read_bytes())} == {1480, 1482}


def test_pinned_luad_single_patient(tmp_path):
    dataset = load_luad_archive(ROOT / "ML/survival_demo/data/raw" / ARCHIVE_NAME)
    ref = ORACLE["real"]
    history = dataset.histories[ref["patient_id"]]
    store = AnalysisStore(tmp_path / "store")
    run = issue(store, history, ref["issue_day"], None, dataset=dataset)
    assert run["output"] == ref["output"]
    selector = run["issued_state"]["selector"]
    assert selector["patient_revision"] == history.revision
    assert selector["arrival_cutoff"] is None and selector["event_cutoff_day"] == ref["issue_day"]
    assert run["request"]["source_digest"] == ORACLE["archive_sha256"]
    comparisons = [store.evaluate(run["run_id"], history, ComparisonSelector(StateSelector.for_history(history, day)))
                   for day in (ref["stale_cutoff"], ref["target_day"])]
    assert comparisons[0]["target_label"] is None
    assert comparisons[1]["target_label"] == ref["target"]
    before = snapshot(store.root)
    folder = tmp_path / "crate"
    export_run(store.root, history.patient_key, run["run_id"], folder)
    assert_crate(folder, store, run, comparisons)
    assert snapshot(store.root) == before
    assert all(b"TCGA-05-5425" not in p.read_bytes() for p in folder.iterdir())


@pytest.mark.parametrize("problem", ["missing", "patient", "bad-id", "digest", "incomplete", "policy", "cutoff",
                                    "observation", "evaluation", "occupied", "inside-store"])
def test_reject_invalid_source_or_destination(tmp_path, problem):
    store = AnalysisStore(tmp_path / "store")
    history = synthetic_history()
    key = history.patient_key
    run = issue(store, history)
    run_id = run["run_id"]
    path = next(store.root.glob("runs/*/*.json"))
    dest = tmp_path / "crate"
    if problem == "missing":
        run_id = "0" * 64
    elif problem == "patient":
        key = replace(key, patient_id="another")
    elif problem == "bad-id":
        run_id = "../bad"
    elif problem == "digest":
        path.write_bytes(path.read_bytes().replace(b"tumor_free", b"with_tumor"))
    elif problem == "occupied":
        dest.mkdir()
        (dest / "keep").write_bytes(b"existing")
    elif problem == "inside-store":
        dest = store.root / "crate"
    else:
        if problem == "evaluation":
            store.evaluate(run_id, history, ComparisonSelector(StateSelector.for_history(history, 20, 3)))
            path = next(store.root.glob("evaluations/*/*.json"))
        envelope = json.loads(path.read_bytes())
        payload = envelope["payload"]
        if problem == "policy":
            payload["policy"]["policy_version"] += 1
        elif problem == "cutoff":
            payload["issued_state"]["selector"]["event_cutoff_day"] += 1
        elif problem == "observation":
            payload["issued_state"]["observations"][0]["patient_key"]["patient_id"] = "another"
        elif problem == "evaluation":
            payload["target_observations"][0]["patient_key"]["patient_id"] = "another"
        else:
            del payload["output"]
        envelope["digest"] = digest(payload)
        path.write_bytes(canonical_json(envelope).encode())
    before = snapshot(tmp_path)
    with pytest.raises((RecordError, FileNotFoundError, FileExistsError, ValueError)):
        export_run(store.root, key, run_id, dest)
    assert snapshot(tmp_path) == before
    assert dest.exists() == (problem == "occupied")
