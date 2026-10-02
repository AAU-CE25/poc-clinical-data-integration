from pathlib import Path

import pytest

from lakehouse_poc.barcode import parse_barcode
from lakehouse_poc import manifest as m
from lakehouse_poc import landing as l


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
    with pytest.raises(l.SizeBudgetExceeded):
        l.check_budget(rows, 50)
    assert l.check_budget(rows, 100) == 60_000_000
