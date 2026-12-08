"""Check hand-transcribed source facts without importing the replay implementation."""

import csv
import hashlib
import io
import json
from collections import defaultdict
from pathlib import Path
import tarfile


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parents[1] / "ML/survival_demo/data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz"
CASE = "cases.submitter_id"
DAY = "follow_ups.days_to_follow_up"
LABEL = "follow_ups.disease_response"
FOLLOW_UP = "follow_ups.follow_up_id"


def read_member(source, name):
    with io.TextIOWrapper(source.extractfile(name), encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        while True:
            physical_line = max(1, reader.line_num) + 1
            row = next(reader, None)
            if row is None:
                break
            yield physical_line, row


def main():
    oracle = json.loads((HERE / "oracle.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == oracle["archive_sha256"]
    expected = oracle["real"]
    with tarfile.open(ARCHIVE, "r:gz") as source:
        roster = {row[CASE] for _, row in read_member(source, "clinical.tsv")}
        groups = defaultdict(lambda: defaultdict(set))
        selected = []
        for line, row in read_member(source, "follow_up.tsv"):
            if row[CASE] == expected["patient_id"]:
                selected.append([line, row[DAY], row[LABEL], row[FOLLOW_UP]])
            if row[CASE] in roster and row[DAY].isdigit() and row[LABEL] in {"TF-Tumor Free", "WT-With Tumor"}:
                groups[row[CASE]][int(row[DAY])].add(row[LABEL])
    assert selected == expected["rows"], selected
    assert len(roster) == oracle["clinical_patients"], len(roster)
    labels = [[next(iter(days[day])) for day in sorted(days) if len(days[day]) == 1] for days in groups.values()]
    counts = {
        "issued": sum(bool(history) for history in labels),
        "matched": sum(len(history) >= 2 for history in labels),
        "agreements": sum(len(history) >= 2 and history[0] == history[1] for history in labels),
    }
    assert counts == oracle["first_usable_day_arm"], counts
    for row in selected:
        print(*row, sep="\t")
    print(f"Roster: {len(roster)}. First usable day: {counts}.")


if __name__ == "__main__":
    main()
