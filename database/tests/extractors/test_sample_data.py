import csv
import hashlib
from pathlib import Path

import pytest

from lakehouse_poc.extractors import sample_data as s
from lakehouse_poc.extractors.landing import land, target_path


def write_tsv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def sample(tmp_path):
    participant = "TCGA-38-4628"
    case_id = "00000000-0000-0000-0000-000000000001"
    cohort = [{"project_id": "TCGA-LUAD", "participant_id": participant, "case_id": case_id}]
    payload = b"original"
    rows = [
        dict(file_id=f"file-{i}", file_name="source.txt", md5sum=hashlib.md5(payload).hexdigest(),
             file_size=str(len(payload)), project_id="TCGA-LUAD", data_type=dtype,
             access="open", case_id=case_id, case_submitter_id=participant)
        for i, dtype in enumerate(sorted(s.DATA_TYPES))
    ]
    imaging = [dict(project_id="TCGA-LUAD", participant_id=participant,
                    study_instance_uid="1.2", series_instance_uid="1.2.3", modality="CT")]
    for name, values in [("cohort.tsv", cohort), ("manifest.tsv", rows), ("imaging.tsv", imaging)]:
        write_tsv(tmp_path / name, values)
    args = ["--cohort", str(tmp_path / "cohort.tsv"), "--manifest", str(tmp_path / "manifest.tsv"),
            "--imaging-manifest", str(tmp_path / "imaging.tsv"), "--root", str(tmp_path / "raw"),
            "--receipt", str(tmp_path / "receipt.jsonl")]
    return tmp_path, cohort, rows, imaging, payload, args


def test_metadata_and_summary(sample):
    tmp, cohort, rows, imaging, payload, _ = sample
    assert s.validate_metadata(tmp / "cohort.tsv", tmp / "manifest.tsv", tmp / "imaging.tsv") == (
        cohort, rows, imaging,
    )
    text = s.format_summary(cohort, rows, imaging, tmp / "raw", tmp / "receipt.jsonl",
                            tmp / "imaging.tsv", len(payload) * 4)
    assert "Verified 4 GDC files: 32 bytes" in text
    assert "TCGA-LUAD | Clinical Supplement: 1" in text
    assert "(1 CT series)" in text and "DICOM pixels were NOT downloaded" in text


@pytest.mark.parametrize("change", ["participant", "uuid", "duplicate", "missing_type"])
def test_inconsistent_manifest_rejected(sample, change):
    tmp, _, rows, _, _, args = sample
    if change == "participant":
        rows[0]["case_submitter_id"] = "TCGA-99-9999"
    elif change == "uuid":
        rows[0]["case_id"] = "different-case"
    elif change == "duplicate":
        rows.append(dict(rows[0]))
    else:
        rows.pop()
    write_tsv(tmp / "manifest.tsv", rows)
    with pytest.raises(SystemExit) as exc:
        s.main(args)
    assert exc.value.code == 1
    assert not (tmp / "raw").exists()


@pytest.mark.parametrize("missing", ["cohort.tsv", "manifest.tsv", "imaging.tsv"])
def test_metadata_presence_required(sample, missing):
    tmp, _, _, _, _, args = sample
    (tmp / missing).unlink()
    with pytest.raises(SystemExit) as exc:
        s.main(args)
    assert exc.value.code == 1


def test_imaging_must_cover_cohort(sample):
    tmp, _, _, imaging, _, args = sample
    imaging[0]["participant_id"] = "TCGA-99-9999"
    write_tsv(tmp / "imaging.tsv", imaging)
    with pytest.raises(SystemExit):
        s.main(args)


def test_verify_only_success_and_failure_without_download(sample, monkeypatch, capsys):
    tmp, _, rows, _, payload, args = sample
    monkeypatch.setattr(s, "land", lambda *a: pytest.fail("verify-only attempted a download"))
    with pytest.raises(SystemExit):
        s.main(args + ["--verify-only"])
    for row in rows:
        path = target_path(tmp / "raw", row)
        path.parent.mkdir(parents=True)
        path.write_bytes(payload)
    s.main(args + ["--verify-only"])
    assert "Verified 4 GDC files" in capsys.readouterr().out
    assert not (tmp / "receipt.jsonl").exists()
    target_path(tmp / "raw", rows[0]).write_bytes(b"corrupt!")
    with pytest.raises(SystemExit):
        s.main(args + ["--verify-only"])


def test_corrupt_and_missing_files_recovered_and_rerun_skips(sample, monkeypatch, capsys):
    tmp, _, rows, _, payload, args = sample
    path = target_path(tmp / "raw", rows[0])
    path.parent.mkdir(parents=True)
    path.write_bytes(b"corrupt!")
    calls = []

    def fake_download(file_id, dest):
        calls.append(file_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        return len(payload)

    monkeypatch.setattr(s, "land", lambda rows, root, receipt: land(rows, root, receipt, fake_download))
    s.main(args)
    assert len(calls) == 4
    s.main(args)
    assert len(calls) == 4
    assert "Downloaded 0; skipped 4" in capsys.readouterr().out


@pytest.mark.parametrize("budget", ["0.000001", "0", "-1", "nan", "inf"])
def test_budget_failure_before_download(sample, monkeypatch, budget):
    tmp, _, _, _, _, args = sample
    monkeypatch.setattr(s, "land", lambda *a: pytest.fail("budget checked after download"))
    with pytest.raises(SystemExit) as exc:
        s.main(args + ["--budget-mb", budget])
    assert exc.value.code == 1
    assert not (tmp / "raw").exists()


def test_default_uncapped_preflight_over_50_mb(sample, monkeypatch, capsys):
    tmp, _, rows, _, _, args = sample
    for row in rows:
        row["file_size"] = "20000000"
    write_tsv(tmp / "manifest.tsv", rows)

    def fake_land(selected, root, receipt):
        assert "80,000,000 bytes" in capsys.readouterr().out
        return [{"status": "downloaded"} for row in selected]

    monkeypatch.setattr(s, "land", fake_land)
    monkeypatch.setattr(s, "verify_dataset", lambda selected, root: 80_000_000)
    s.main(args)
    assert "Verified 4 GDC files: 80,000,000 bytes" in capsys.readouterr().out


def test_filter_verifies_only_selected_files(sample, monkeypatch, capsys):
    tmp, _, rows, _, payload, args = sample
    selected = next(row for row in rows if row["data_type"] == "Clinical Supplement")
    path = target_path(tmp / "raw", selected)
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    monkeypatch.setattr(s, "land", lambda *a: pytest.fail("unexpected download"))
    s.main(args + ["--verify-only", "--data-type", "Clinical Supplement"])
    assert "Verified 1 GDC files: 8 bytes" in capsys.readouterr().out


def test_bad_download_fails_without_success_summary(sample, monkeypatch, capsys):
    tmp, _, _, _, _, args = sample

    def corrupt_download(file_id, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"invalid")
        return 7

    monkeypatch.setattr(s, "land", lambda rows, root, receipt: land(rows, root, receipt, corrupt_download))
    with pytest.raises(SystemExit) as exc:
        s.main(args)
    assert exc.value.code == 1
    output = capsys.readouterr()
    assert "md5 mismatch" in output.err
    assert "Verified" not in output.out
    assert not (tmp / "receipt.jsonl").exists()
