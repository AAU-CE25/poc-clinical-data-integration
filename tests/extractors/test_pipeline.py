import json
from importlib.metadata import distribution
from pathlib import Path
import subprocess
import sys
import sysconfig

import pytest

from lakehouse_poc.extractors.barcode import parse_barcode
from lakehouse_poc.extractors import cohort as c
from lakehouse_poc.extractors import manifest as m
from lakehouse_poc.extractors import landing as l


ENTRY_POINTS = {
    "gdc-sample-data": "lakehouse_poc.extractors.sample_data:main",
    "gdc-cohort": "lakehouse_poc.extractors.cohort:main",
    "gdc-manifest": "lakehouse_poc.extractors.manifest:main",
    "gdc-land": "lakehouse_poc.extractors.landing:main",
    "lakehouse-pilot": "lakehouse_poc.lakehouse.prototype:main",
}


def test_installed_console_entry_points():
    actual = {entry.name: entry.value for entry in distribution("lakehouse-poc").entry_points
              if entry.group == "console_scripts"}
    assert actual == ENTRY_POINTS


@pytest.mark.parametrize("command", sorted(ENTRY_POINTS))
def test_installed_commands_help_outside_checkout(command, tmp_path):
    executable = Path(sysconfig.get_path("scripts")) / (command + (".exe" if sys.platform == "win32" else ""))
    result = subprocess.run([str(executable), "--help"], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert "usage:" in result.stdout and "--help" in result.stdout


def test_extractor_package_imports_without_optional_delta_dependencies(tmp_path):
    code = """
import importlib
import importlib.abc
import sys

class NoDelta(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('deltalake', 'pyarrow'):
            raise AssertionError('Extractor imported optional dependency: ' + fullname)

sys.meta_path.insert(0, NoDelta())
for name in ('lakehouse_poc', 'lakehouse_poc.lakehouse',
             'lakehouse_poc.extractors', 'lakehouse_poc.extractors.barcode',
             'lakehouse_poc.extractors.cohort', 'lakehouse_poc.extractors.manifest',
             'lakehouse_poc.extractors.landing', 'lakehouse_poc.extractors.sample_data'):
    importlib.import_module(name)
assert not any(name.split('.')[0] in ('deltalake', 'pyarrow') for name in sys.modules)
"""
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True, capture_output=True, text=True)


def test_parse_aliquot_barcode():
    b = parse_barcode("TCGA-38-4631-01A-01D-1753-08")
    assert (b.tss, b.participant, b.sample_type, b.vial) == ("38", "4631", "01", "A")
    assert (b.portion, b.analyte, b.plate, b.center) == ("01", "D", "1753", "08")
    assert b.sample_type_label == "Primary Solid Tumor"
    assert b.participant_barcode == "TCGA-38-4631"


def test_parse_participant_and_normal():
    assert parse_barcode("TCGA-38-4631").sample_type is None
    assert parse_barcode("TCGA-38-4631-11A").sample_type_label == "Solid Tissue Normal"


@pytest.mark.parametrize("bad", ["foo", "TCGA-38", "TCGA-38-4631-1"])
def test_parse_invalid(bad):
    with pytest.raises(ValueError):
        parse_barcode(bad)


def _hit(fid, name, cases, dtype="Masked Somatic Mutation"):
    return {"file_id": fid, "file_name": name, "md5sum": "x", "file_size": 10, "data_type": dtype,
            "access": "open", "cases": cases,
            "associated_entities": [{"entity_type": "aliquot", "entity_submitter_id": "TCGA-A-1-01A-11D"},
                                    {"entity_type": "case", "entity_submitter_id": "TCGA-A-1"}],
            "analysis": {"workflow_type": "Aliquot Ensemble Somatic Variant Merging and Masking"}}


def test_multivalued_fields_restricted_to_cohort_and_sorted():
    hit = _hit("f1", "a.maf.gz", [
        {"case_id": "c2", "submitter_id": "TCGA-B-2", "samples": [{"submitter_id": "S2"}]},
        {"case_id": "c1", "submitter_id": "TCGA-A-1", "samples": [{"submitter_id": "S1"}]},
        {"case_id": "cX", "submitter_id": "TCGA-Z-9", "samples": []},
    ])
    row = m.hit_to_row(hit, "TCGA-LUAD", "rel", {"c1", "c2"})
    assert row["case_id"] == "c1;c2" and row["case_submitter_id"] == "TCGA-A-1;TCGA-B-2"
    assert row["sample_submitter_id"] == "S1;S2"
    assert row["aliquot_submitter_id"] == "TCGA-A-1-01A-11D"


def test_manifest_deterministic(monkeypatch, tmp_path):
    hits = [_hit("f2", "b", [{"case_id": "c1", "submitter_id": "A"}]),
            _hit("f1", "a", [{"case_id": "c1", "submitter_id": "A"}])]

    def run(order):
        monkeypatch.setattr(m, "get_release", lambda: "rel")
        monkeypatch.setattr(m, "select_cases", lambda p, n: [{"case_id": "c1", "submitter_id": "A"}])
        monkeypatch.setattr(m, "_get", lambda path, params: {"data": {"hits": order}})
        out = tmp_path / "m.tsv"
        m.write_manifest(m.build_manifest(1, ("TCGA-LUAD",)), out)
        return out.read_text()

    assert run(hits) == run(list(reversed(hits)))


def test_md5_and_idempotent_landing(tmp_path):
    import hashlib
    payload = b"hello"
    row = {"file_id": "f1", "file_name": "x.txt", "data_type": "Clinical Supplement",
           "project_id": "TCGA-LUAD", "md5sum": hashlib.md5(payload).hexdigest(), "file_size": "5"}
    calls = []

    def fake(fid, dest):
        calls.append(fid)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        return len(payload)

    rc = tmp_path / "r.jsonl"
    assert l.land([row], tmp_path, rc, fake)[0]["status"] == "downloaded"
    assert l.land([row], tmp_path, rc, fake)[0]["status"] == "skipped_present"
    assert calls == ["f1"] and len(rc.read_text().splitlines()) == 2
    bad = dict(row, file_id="f2", md5sum="0" * 32)
    with pytest.raises(ValueError):
        l.land([bad], tmp_path, rc, fake)


def test_size_budget():
    rows = [{"file_size": "30000000"}, {"file_size": "30000000"}]
    assert l.check_budget(rows) == 60_000_000
    with pytest.raises(l.SizeBudgetExceeded):
        l.check_budget(rows, 50)
    assert l.check_budget(rows, 100) == 60_000_000


@pytest.mark.parametrize("budget", ["0", "-1", "nan", "inf", "50"])
def test_landing_explicit_budget_failure_before_download(monkeypatch, budget):
    monkeypatch.setattr(l, "read_manifest", lambda path: [{"file_size": "60000000"}])
    monkeypatch.setattr(l, "land", lambda *args: pytest.fail("download before budget validation"))
    with pytest.raises(SystemExit):
        l.main(["--budget-mb", budget])


def test_landing_default_uncapped_preflight(monkeypatch, capsys):
    monkeypatch.setattr(l, "read_manifest", lambda path: [{"file_size": "60000000"}])

    def fake_land(*args):
        assert "60,000,000 bytes" in capsys.readouterr().out
        return [{"status": "downloaded", "bytes": 60_000_000}]

    monkeypatch.setattr(l, "land", fake_land)
    l.main([])


def _cohort_case(participant, *, survival=True, complete=True, case_id=None):
    files = []
    if complete:
        files = [
            {"data_type": "Clinical Supplement", "data_format": "BCR XML", "access": "open"},
            {"data_type": "Biospecimen Supplement", "data_format": "BCR XML", "access": "open"},
            {"data_type": "Gene Expression Quantification", "access": "open",
             "analysis": {"workflow_type": "STAR - Counts"}},
            {"data_type": "Masked Somatic Mutation", "access": "open"},
        ]
    return {
        "case_id": case_id or f"uuid-{participant}",
        "submitter_id": participant,
        "project": {"project_id": "TCGA-LUAD"},
        "files": files,
        "demographic": {
            "vital_status": "Alive",
        } if survival else {"vital_status": "Alive"},
        "diagnoses": [{"days_to_last_follow_up": 100 if survival else None}],
    }


def _ct_series(participant):
    return {
        "PatientID": participant,
        "Collection": "TCGA-LUAD",
        "Modality": "CT",
        "StudyInstanceUID": f"study-{participant}",
        "SeriesInstanceUID": f"series-{participant}",
        "ImageCount": 12,
        "CollectionURI": "https://doi.org/example",
        "LicenseName": "CC BY 3.0",
        "LicenseURI": "https://creativecommons.org/licenses/by/3.0/",
    }


def test_load_cohort_validates_required_columns_and_duplicate_resolution(tmp_path):
    path = tmp_path / "cohort.tsv"
    path.write_text(
        "project_id\tparticipant_id\tcase_id\n"
        "TCGA-LUAD\tTCGA-01-0001\t00000000-0000-0000-0000-000000000001\n",
        encoding="utf-8",
    )
    assert c.load_cohort(path)[0]["participant_id"] == "TCGA-01-0001"
    path.write_text(
        "project_id\tparticipant_id\tcase_id\n"
        "TCGA-LUAD\tTCGA-01-0001\t00000000-0000-0000-0000-000000000001\n"
        "TCGA-LUAD\tTCGA-01-0001\t00000000-0000-0000-0000-000000000002\n",
        encoding="utf-8",
    )
    with pytest.raises(c.CohortValidationError, match="Duplicate cohort participant"):
        c.load_cohort(path)


def test_load_cohort_rejects_invalid_public_ids(tmp_path):
    path = tmp_path / "cohort.tsv"
    path.write_text(
        "project_id\tparticipant_id\tcase_id\n"
        "TCGA-LUAD\tTCGA-invalid\tbad-uuid\n",
        encoding="utf-8",
    )
    with pytest.raises(c.CohortValidationError, match="Invalid TCGA participant"):
        c.load_cohort(path)


def test_manifest_uses_explicit_cohort_case_uuids(monkeypatch):
    case_id = "00000000-0000-0000-0000-000000000001"
    cohort = [{"project_id": "TCGA-LUAD", "participant_id": "TCGA-38-4628", "case_id": case_id}]
    hit = _hit("f1", "sample.maf.gz", [{"case_id": case_id, "submitter_id": "TCGA-38-4628"}])
    monkeypatch.setattr(m, "get_release", lambda: "release")

    def fake_get(path, params):
        assert path == "/files"
        filters = json.loads(params["filters"])
        assert case_id in str(filters)
        return {"data": {"hits": [hit]}}

    monkeypatch.setattr(m, "_get", fake_get)
    rows = m.build_manifest(cohort=cohort)
    assert len(rows) == 1
    assert rows[0]["case_id"] == case_id
    assert rows[0]["case_submitter_id"] == "TCGA-38-4628"


def test_manifest_cli_defaults_to_matched_cohort(monkeypatch):
    cohort = [{"project_id": "TCGA-LUAD", "participant_id": "TCGA-38-4628", "case_id": "case"}]
    monkeypatch.setattr(m, "load_cohort", lambda path: (
        cohort if path == Path("cohorts/tcga_lung_multimodal.tsv") else pytest.fail(str(path))
    ))
    monkeypatch.setattr(m, "build_manifest", lambda n, *, cohort: (
        [] if n is None and cohort else pytest.fail("Wrong cohort selection")
    ))
    writes = []
    monkeypatch.setattr(m, "write_manifest", lambda rows, path: writes.append((rows, path)))
    m.main([])
    assert writes == [([], Path("manifests/tcga_lung_multimodal_open.tsv"))]


def test_manifest_cli_protects_canonical_manifest_for_first_n():
    with pytest.raises(SystemExit) as exc:
        m.main(["-n", "5"])
    assert exc.value.code == 2


def test_landing_cli_defaults_to_matched_manifest_and_receipt(monkeypatch):
    reads = []
    receipts = []
    monkeypatch.setattr(l, "read_manifest", lambda path: reads.append(path) or [])
    monkeypatch.setattr(l, "land", lambda rows, root, receipt: receipts.append(receipt) or [])
    l.main([])
    assert reads == [Path("manifests/tcga_lung_multimodal_open.tsv")]
    assert receipts == [Path("data/raw/gdc/_receipts/tcga_lung_multimodal.jsonl")]


def test_survival_endpoint_requires_vital_status_and_matching_time():
    assert c.survival_endpoint({
        "demographic": {"vital_status": "Dead", "days_to_death": 50},
    }) == (True, "vital_status + days_to_death")
    assert c.survival_endpoint({
        "demographic": {"vital_status": "Alive"},
        "diagnoses": [{"days_to_last_follow_up": 100}],
    }) == (True, "vital_status + days_to_last_follow_up")
    assert c.survival_endpoint({
        "demographic": {"vital_status": "Alive"},
        "diagnoses": [{"days_to_last_follow_up": None}],
    }) == (False, "")


def test_cohort_selects_lexical_survival_complete_intersection_deterministically():
    participants = [f"TCGA-01-{number:04d}" for number in range(1, 8)]
    cases = [_cohort_case(pid, complete=pid != participants[0]) for pid in reversed(participants)]
    series = [_ct_series(pid) for pid in reversed(participants)]
    kwargs = dict(count=5, selection_date="2026-10-19", gdc_release="release",
                  retrieved_date="2026-10-19")
    cohort, references = c.select_project("TCGA-LUAD", series, cases, **kwargs)
    reversed_cohort, reversed_references = c.select_project(
        "TCGA-LUAD", list(reversed(series)), list(reversed(cases)), **kwargs,
    )
    selected = [row["participant_id"] for row in cohort]
    assert selected == participants[1:6]
    assert cohort == reversed_cohort
    assert references == reversed_references
    assert all(row["survival_endpoint_available"] == "true" for row in cohort)
    assert len(references) == 5 and all(row["modality"] == "CT" for row in references)


def test_cohort_relaxes_only_survival_when_fewer_than_requested():
    patients = [f"TCGA-01-{number:04d}" for number in range(1, 5)]
    cases = [_cohort_case(pid, survival=pid in patients[2:]) for pid in patients]
    # Make the first two survival endpoints incomplete; remaining valid participants still qualify.
    for case in cases[:2]:
        case["diagnoses"][0]["days_to_last_follow_up"] = None
    cohort, _ = c.select_project(
        "TCGA-LUAD", [_ct_series(pid) for pid in patients], cases, count=3,
        selection_date="2026-10-19", gdc_release="release",
        retrieved_date="2026-10-19",
    )
    assert [row["participant_id"] for row in cohort] == [patients[0], patients[2], patients[3]]
    assert [row["survival_endpoint_available"] for row in cohort] == ["false", "true", "true"]


def test_cohort_requires_every_core_file_and_unambiguous_gdc_case():
    patient = "TCGA-01-0001"
    good = _cohort_case(patient)
    missing = _cohort_case("TCGA-01-0002", complete=False)
    with pytest.raises(c.CohortValidationError, match="only 1 patients"):
        c.select_project(
            "TCGA-LUAD", [_ct_series(patient), _ct_series("TCGA-01-0002")],
            [good, missing], count=2, selection_date="2026-10-19", gdc_release="release",
            retrieved_date="2026-10-19",
        )
    with pytest.raises(c.CohortValidationError, match="Ambiguous"):
        c.select_project(
            "TCGA-LUAD", [_ct_series(patient)], [good, dict(good)], count=1,
            selection_date="2026-10-19", gdc_release="release",
            retrieved_date="2026-10-19",
        )
