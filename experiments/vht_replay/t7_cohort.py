"""Run E2 with the frozen cohort kernel and reconcile with grouped raw TSV."""

import csv
import json
import re
import tarfile
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import asdict
from statistics import median

from check_reference import CASE, DAY, FOLLOW_UP, LABEL, read_member
from lakehouse_poc.vht_replay.cohort import CohortInput, CohortStore, CutoffRule, Operation, ReplaySpec
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT, EvidencePolicy, Reason
from lakehouse_poc.vht_replay.observations import LUAD
from t7_cases import write_json


RAW_LABELS = {"TF-Tumor Free": "tumor_free", "WT-With Tumor": "with_tumor"}
EMPTY_TOKENS = {
    "", "--", "'--", "unknown", "not reported", "not available", "not applicable",
    "[unknown]", "[not reported]", "[not available]", "[not applicable]",
}
INTERVALS = ("evidence_age_days", "forecast_to_target_days", "observation_to_target_days")


def read_raw(archive, reference_patient):
    """Derive the raw roster and physical records without the replay normalizer."""
    with tarfile.open(archive, "r:gz") as source:
        groups = {row[CASE].strip(): [] for _, row in read_member(source, "clinical.tsv")}
        reference_rows, unlinked = [], []
        for line, row in read_member(source, "follow_up.tsv"):
            patient = row[CASE].strip()
            values = [line, row[DAY], row[LABEL], row[FOLLOW_UP]]
            if patient == reference_patient:
                reference_rows.append(values)
            if patient in groups:
                groups[patient].append(values)
            else:
                unlinked.append(values)
    return groups, reference_rows, unlinked


def raw_history(records):
    known, missing, incompatible = defaultdict(list), [], []
    for line, raw_day, raw_label, _ in records:
        day_text, label = raw_day.strip(), raw_label.strip()
        if not re.fullmatch(r"[+-]?[0-9]+", day_text) or int(day_text) < 0:
            continue
        day = int(day_text)
        if label in RAW_LABELS:
            known[day].append((RAW_LABELS[label], line))
        elif label.casefold() in EMPTY_TOKENS:
            missing.append((day, line))
        else:
            incompatible.append((day, line))
    days = {}
    for day, labels in sorted(known.items()):
        distinct = {label for label, _ in labels}
        days[day] = (distinct.pop() if len(distinct) == 1 else None, sorted(line for _, line in labels))
    return days, missing, incompatible


def raw_result(history, cutoff, max_age, *, first=False):
    days, missing, incompatible = history
    usable = [day for day, (label, _) in days.items() if label is not None]
    if first:
        cutoff = usable[0] if usable else None
    prefix = [day for day in days if cutoff is None or day <= cutoff]
    visible_missing = [line for day, line in missing if cutoff is None or day <= cutoff]
    visible_incompatible = [line for day, line in incompatible if cutoff is None or day <= cutoff]
    support_day = prefix[-1] if prefix else None
    label, support_rows = days[support_day] if support_day is not None else (None, [])
    # A patient with no first usable day still has a full-extract diagnostic projection.
    # Its age counter refers to the latest known day, which can be conflicted.
    diagnostic_day = (max([*days, *(day for day, _ in missing), *(day for day, _ in incompatible)], default=0)
                      if cutoff is None else cutoff)
    age = diagnostic_day - support_day if support_day is not None else None
    if label is None and visible_incompatible:
        reason = "incompatible_required_evidence"
    elif support_day is None:
        reason = "missing_dated_evidence"
    elif label is None:
        reason = "latest_known_day_conflict"
    elif max_age is not None and age > max_age:
        reason = "stale_input"
    else:
        reason = "eligible"
    output = label if reason == "eligible" else None
    target_day = next((day for day in usable if cutoff is not None and day > cutoff), None) if output else None
    target_label, target_rows = days[target_day] if target_day is not None else (None, [])
    outcome = "abstained"
    if output:
        outcome = "missing_target" if target_label is None else ("agreement" if output == target_label else "disagreement")
    return {
        "cutoff_day": cutoff, "reason": reason, "recorded_label": label, "observed_day": support_day,
        "age_days": age, "support_rows": support_rows, "missing_rows": sorted(visible_missing),
        "incompatible_rows": sorted(visible_incompatible), "output": output, "target_day": target_day,
        "target_label": target_label, "target_rows": target_rows, "outcome": outcome,
    }


def policy(age):
    if age is None:
        return NO_AGE_LIMIT
    if age == 180:
        return MAX_180_DAYS
    return EvidencePolicy(f"max-{age}-days", 1, age)


def outcome_of(row):
    if row["forecast"] is None:
        return "abstained"
    result = row["comparison"]
    if result["status"] == "matched" and type(result["agreement"]) is bool:
        return "agreement" if result["agreement"] else "disagreement"
    if result["status"] == "no_later_usable_record_in_pinned_extract" and result["agreement"] is None:
        return "missing_target"
    return "unexpected_comparison"


def replay_arm(store, name, spec, inputs, raw, source_lines, differences, check):
    generation = store.run(spec, inputs)
    identities = {key: generation[key] for key in ("generation_id", "manifest_digest", "results_digest", "specification")}
    policies = {item.key: item for item in spec.policies}
    records = []
    for patient in generation["results"]["patients"]:
        pid = patient["patient_key"]["patient_id"]
        for row in patient["rows"]:
            comparison = row["comparison"] or {}
            forecast = row["forecast"] or {}
            age_limit = policies[row["policy_key"]].max_age_days
            age, gap = row["age_days"], comparison.get("gap_days")
            day, target_day = row["cutoff_day"], comparison.get("target_day")
            interval = target_day - row["observed_day"] if target_day is not None else None
            outcome = outcome_of(row)
            records.append({
                "arm": name, "patient_key": patient["patient_key"], "patient_revision": patient["patient_revision"],
                "archive_sha256": inputs.luad_import.archive_sha256, "clock": "recorded_event_order",
                "generation_id": generation["generation_id"], "manifest_digest": generation["manifest_digest"],
                "policy": asdict(policies[row["policy_key"]]), **row, "outcome": outcome,
                "evidence_age_days": age if day is not None and row["recorded_label"] is not None else None,
                "forecast_to_target_days": gap, "observation_to_target_days": interval,
            })
            actual = {
                **{key: row[key] for key in ("cutoff_day", "reason", "recorded_label", "observed_day", "age_days")},
                **{column: sorted(source_lines[oid] for oid in ids) for column, ids in (
                    ("support_rows", row["supporting_ids"]), ("missing_rows", row["missing_ids"]),
                    ("incompatible_rows", row["incompatible_ids"]),
                    ("target_rows", comparison.get("target_observation_ids", [])),
                )},
                "output": forecast.get("output"), "target_day": target_day,
                "target_label": comparison.get("target_label"), "outcome": outcome,
            }
            expected = raw_result(raw[pid], day, age_limit, first=spec.cutoff_rule == CutoffRule.FIRST_USABLE)
            deviations = {key: {"expected": expected[key], "observed": value}
                          for key, value in actual.items() if value != expected[key]}
            if expected["target_day"] is not None:
                expected_gap = expected["target_day"] - expected["cutoff_day"]
                if gap != expected_gap or interval != age + gap or gap <= 0:
                    deviations["intervals"] = {"expected_gap": expected_gap, "age": age, "gap": gap, "interval": interval}
            if deviations:
                differences.append({"arm": name, "patient_id": pid, "cutoff_day": day,
                                    "max_age_days": age_limit, "fields": deviations})
    frozen_summary = {(
        row["cutoff_day"], row["policy_key"]
    ): [row["patients"], row["eligible"], row["issued"], row["evaluation"]["targets"],
        row["evaluation"]["agreements"], row["evaluation"]["disagreements"], row["evaluation"]["without_target"]]
        for row in generation["results"]["summary"]}
    summaries = summarize(records)
    own_summary = {(row["cutoff_day"], row["policy_key"]): [
        row[key] for key in ("roster", "eligible", "issued", "matched", "agreements", "disagreements", "missing_target")
    ] for row in summaries}
    check(f"E2 {name} frozen reducer and export agree", True, frozen_summary == own_summary, "e2-summary.csv")
    return records, summaries, identities


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def describe(values):
    if not values:
        return {"n": 0, "min": None, "median": None, "max": None}
    return {"n": len(values), "min": min(values), "median": median(values), "max": max(values)}


def summarize(records):
    groups = defaultdict(list)
    for item in records:
        cutoff = item["cutoff_day"] if item["arm"] != "first-usable-day" else None
        groups[(item["arm"], cutoff, item["policy"]["max_age_days"], item["policy_key"])].append(item)
    summary = []
    for (arm, cutoff, age, key), group in sorted(
        groups.items(), key=lambda entry: (entry[0][0], entry[0][1] or 0, entry[0][2] is not None, entry[0][2] or 0)
    ):
        counts = Counter(item["outcome"] for item in group)
        blockers = Counter(item["reason"] for item in group if not item["eligible"])
        matched_rows = [item for item in group if item["outcome"] in {"agreement", "disagreement"}]
        roster, matched = len(group), len(matched_rows)
        issued = sum(row["forecast"] is not None for row in group)
        summary.append({
            "arm": arm, "cutoff_day": cutoff, "max_age_days": age, "policy_key": key, "roster": roster,
            "eligible": sum(item["eligible"] for item in group), "issued": issued, "abstentions": counts["abstained"],
            "matched": matched, "missing_target": counts["missing_target"],
            "agreements": counts["agreement"], "disagreements": counts["disagreement"],
            "issuance_coverage": ratio(issued, roster), "target_matching_coverage": ratio(matched, issued),
            "conditional_agreement": ratio(counts["agreement"], matched), "matched_roster_coverage": ratio(matched, roster),
            **{reason.value: blockers[reason] for reason in Reason if reason != Reason.ELIGIBLE},
            **{f"{interval}_{stat}": value for interval in INTERVALS
               for stat, value in describe([item[interval] for item in matched_rows]).items()},
        })
    return summary


def paired(primary, check):
    paired_rows, audit = [], []
    grouped = defaultdict(dict)
    for item in primary:
        grouped[(item["cutoff_day"], item["patient_key"]["patient_id"])][item["policy"]["max_age_days"]] = item
    for (cutoff, pid), group in grouped.items():
        unlimited, limited = group[None], group[180]
        keys = ("state_id", "observation_ids", "supporting_ids", "missing_ids", "incompatible_ids", "recorded_label")
        same_prefix = all(unlimited[key] == limited[key] for key in keys)
        same_retained = not (unlimited["eligible"] and limited["eligible"]) or (
            unlimited["forecast"] == limited["forecast"] and unlimited["comparison"] == limited["comparison"]
        )
        if not same_prefix or not same_retained or (limited["eligible"] and not unlimited["eligible"]):
            audit.append({"patient_id": pid, "cutoff_day": cutoff, "same_prefix": same_prefix,
                          "same_retained": same_retained, "restricted_only": limited["eligible"] and not unlimited["eligible"]})
        paired_rows.append({
            "cutoff_day": cutoff, "patient_id": pid, "unlimited_eligible": unlimited["eligible"],
            "max_180_eligible": limited["eligible"], "unlimited_reason": unlimited["reason"],
            "max_180_reason": limited["reason"], "unlimited_outcome": unlimited["outcome"],
            "max_180_outcome": limited["outcome"], "same_issuance_prefix": same_prefix,
        })
    check("E2 paired identical prefixes and retained outcomes", [], audit, "paired-patients.csv")
    transitions = []
    for cutoff in sorted({row["cutoff_day"] for row in paired_rows}):
        for unlimited, restricted in ((True, True), (True, False), (False, True), (False, False)):
            group = [item for item in paired_rows if item["cutoff_day"] == cutoff
                     and (item["unlimited_eligible"], item["max_180_eligible"]) == (unlimited, restricted)]
            counts = Counter(item["unlimited_outcome" if unlimited else "max_180_outcome"] for item in group)
            blockers = Counter(item["max_180_reason"] for item in group if not restricted)
            matched = counts["agreement"] + counts["disagreement"]
            transitions.append({
                "cutoff_day": cutoff, "unlimited_eligible": unlimited, "max_180_eligible": restricted,
                "patients": len(group), "outcome_policy": "unlimited" if unlimited else "max_180" if restricted else None,
                "matched": matched, "missing_target": counts["missing_target"], "agreements": counts["agreement"],
                "disagreements": counts["disagreement"], "conditional_agreement": ratio(counts["agreement"], matched),
                **{reason.value: blockers[reason] for reason in Reason if reason != Reason.ELIGIBLE},
            })
    reason_pairs = Counter((item["cutoff_day"], item["unlimited_reason"], item["max_180_reason"]) for item in paired_rows)
    return paired_rows, transitions, [
        {"cutoff_day": cutoff, "unlimited_reason": unlimited, "max_180_reason": limited, "patients": count}
        for (cutoff, unlimited, limited), count in sorted(reason_pairs.items())
    ]


def temporal(records, summaries, limits, horizons):
    labels = [f"0–{limits[0]}"] + [f"{low + 1}–{high}" for low, high in zip(limits, limits[1:])] + [f">{limits[-1]}"]
    by_config = defaultdict(list)
    for row in records:
        key = (row["arm"], row["cutoff_day"] if row["arm"] != "first-usable-day" else None, row["policy_key"])
        if row["outcome"] in {"agreement", "disagreement"}:
            by_config[key].append(row)
    bins, bounded = [], []
    for summary in summaries:
        scope = {key: summary[key] for key in ("arm", "cutoff_day", "max_age_days", "policy_key")}
        group = by_config[(scope["arm"], scope["cutoff_day"], scope["policy_key"])]
        for interval in INTERVALS:
            group_bins = defaultdict(list)
            for row in group:
                group_bins[bisect_left(limits, row[interval])].append(row)
            for index, label in enumerate(labels):
                matched = len(group_bins[index])
                agree = sum(row["outcome"] == "agreement" for row in group_bins[index])
                bins.append({**scope, "interval": interval, "bin_days": label,
                             "matched": matched, "agreements": agree, "conditional_agreement": ratio(agree, matched)})
        if scope["arm"] != "supplementary":
            for horizon in horizons:
                found = sum(row["forecast_to_target_days"] <= horizon for row in group)
                bounded.append({**scope, "horizon_days": horizon, "issued": summary["issued"],
                                "with_target_by_horizon": found, "all_matched": len(group),
                                "matched_only_after_horizon": len(group) - found,
                                "missing_target_in_extract": summary["missing_target"],
                                "target_matching_coverage_by_horizon": ratio(found, summary["issued"])})
    return bins, bounded


def write_csv(path, rows):
    fields = list(rows[0])
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_e2(root, dataset, oracle, config, raw_groups, check):
    checks = []
    source_lines, observations = {}, []
    for pid, history in dataset.histories.items():
        revision = history.revision
        for obs in history.observations:
            ref = obs.source_ref
            source_lines[obs.observation_id] = ref.row
            observations.append({
                "patient_id": pid, "patient_revision": revision, "observation_id": obs.observation_id,
                "archive_sha256": ref.archive_sha256, "member": ref.member, "source_row": ref.row,
                "follow_up_id": ref.follow_up_id, "raw_day": obs.raw_day, "raw_status": obs.raw_value,
                "day": obs.day, "normalized_label": obs.normalized_value, "day_status": obs.day_status,
                "value_status": obs.value_status,
            })
    write_csv(root / "observation-provenance.csv", observations)
    raw = {pid: raw_history(rows) for pid, rows in raw_groups.items()}
    for pid in sorted(raw_groups.keys() & dataset.histories.keys()):
        raw_rows = sorted(raw_groups[pid])
        normalized = sorted([
            obs.source_ref.row, obs.raw_day, obs.raw_value, obs.source_ref.follow_up_id or ""
        ] for obs in dataset.histories[pid].observations)
        expected = [[line, day, label, "" if fid.strip().casefold() in EMPTY_TOKENS else fid.strip()]
                    for line, day, label, fid in raw_rows]
        if expected != normalized:
            checks.append({"patient_id": pid, "raw": expected, "normalized": normalized})
    check("E2 exact patient roster", sorted(raw_groups), sorted(dataset.histories), "raw-reference.json")
    check("E2 normalized source fields match raw TSV", [], checks, "raw-reconciliation.json")

    raw_usable = {pid: raw_result(hist, None, None, first=True) for pid, hist in raw.items()}
    counts = Counter(item["outcome"] for item in raw_usable.values())
    raw_first = {"issued": len(raw_groups) - counts["abstained"],
                 "matched": counts["agreement"] + counts["disagreement"], "agreements": counts["agreement"],
                 "disagreements": counts["disagreement"]}
    expected_first = oracle["first_usable_day_arm"]
    check("E2 first usable day grouped raw totals vs oracle", expected_first,
          {key: raw_first[key] for key in expected_first}, "raw-reconciliation.json")
    store = CohortStore(root / "cohort-records")
    inputs = CohortInput.from_luad(dataset)
    cutoffs = tuple(oracle["policy_comparison"]["cutoffs"])
    primary_ages = oracle["policy_comparison"]["max_age_days"]
    specs = {
        "primary": ReplaySpec(LUAD, cutoffs, tuple(map(policy, primary_ages)), Operation.EVALUATE),
        "first-usable-day": ReplaySpec(LUAD, (), (NO_AGE_LIMIT,), Operation.EVALUATE, CutoffRule.FIRST_USABLE),
        "supplementary": ReplaySpec(LUAD, cutoffs, tuple(map(policy, config["supplementary_max_age_days"])),
                                    Operation.EVALUATE),
    }
    all_records, summaries, generations, differences = {}, [], {}, []
    for arm, spec in specs.items():
        all_records[arm], items, generations[arm] = replay_arm(
            store, arm, spec, inputs, raw, source_lines, differences, check
        )
        summaries.extend(items)
    primary = [row for row in summaries if row["arm"] == "primary"]
    historical = config["historical_fixed_grid"]
    observed = [{key: row[key] for key in historical[0]} for row in primary]
    check("E2 historical fixed grid reconciliation", historical, observed, "raw-reconciliation.json")
    first, = [row for row in summaries if row["arm"] == "first-usable-day"]
    check("E2 first usable day execution vs grouped raw totals", raw_first,
          {key: first[key] for key in raw_first}, "raw-reconciliation.json")
    check("E2 per-patient agreement with raw grouped computation", 0, len(differences), "raw-reconciliation.json")
    primary_subset = {(row["patient_key"]["patient_id"], row["cutoff_day"], row["policy_key"]): row
                      for row in all_records["primary"]}
    overlap = [{key: row[key] for key in ("patient_key", "cutoff_day", "policy_key")}
               for row in all_records["supplementary"]
               if (original := primary_subset.get((row["patient_key"]["patient_id"], row["cutoff_day"], row["policy_key"])))
               and any(row[key] != original[key] for key in row if key not in {"arm", "generation_id"})]
    check("E2 duplicated primary configurations reproduce in sensitivity grid", [], overlap, "per-patient.jsonl")
    check("E2 outcome counts partition issued forecasts and roster", [],
          [row for row in summaries if row["eligible"] != row["issued"] or
           row["issued"] + row["abstentions"] != row["roster"] or
           row["matched"] + row["missing_target"] != row["issued"] or
           row["agreements"] + row["disagreements"] != row["matched"]], "e2-summary.csv")
    write_json(root / "raw-reconciliation.json", {
        "roster": len(raw), "raw_first_usable_day_totals": raw_first, "oracle_first_usable_day": expected_first,
        "historical_fixed_grid": historical, "executed_fixed_grid": observed,
        "normalized_source_discrepancies": checks, "patient_configuration_discrepancies": differences,
        "raw_follow_up_rows": sum(map(len, raw_groups.values())),
        "patients_with_follow_up_rows": sum(map(bool, raw_groups.values())),
        "patients_with_two_dated_follow_up_days": sum(
            len(set(days) | {day for day, _ in missing} | {day for day, _ in incompatible}) >= 2
            for days, missing, incompatible in raw.values()
        ),
        "known_conflicted_patient_days": sum(label is None for days, _, _ in raw.values() for label, _ in days.values()),
        "first_usable_day_conflict_diagnostics": [
            {"patient_id": pid, **row}
            for pid, row in raw_usable.items() if row["reason"] == "latest_known_day_conflict"
        ],
        "patient_configuration_rows": sum(map(len, all_records.values())),
        "matched_rows_with_interval_check": sum(row["matched"] for row in summaries),
    })
    records = [row for rows in all_records.values() for row in rows]
    with (root / "per-patient.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in records:
            handle.write(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
    paired_patients, transitions, blocker_transitions = paired(all_records["primary"], check)
    intervals, bounded = temporal(records, summaries, config["interval_bin_upper_days"],
                                  config["exploratory_target_horizons_days"])
    label_pairs = Counter((row["forecast"]["output"], row["comparison"]["target_label"])
                          for row in all_records["first-usable-day"] if row["outcome"] in {"agreement", "disagreement"})
    first_labels = [
        {"issued_label": label, "target_label": target, "patients": label_pairs[label, target]}
        for label in sorted(RAW_LABELS.values()) for target in sorted(RAW_LABELS.values())
    ]
    for filename, rows in (
        ("e2-summary.csv", summaries), ("primary-summary.csv", primary), ("first-usable-day.csv", [first]),
        ("first-usable-day-label-transitions.csv", first_labels),
        ("supplementary-summary.csv", [row for row in summaries if row["arm"] == "supplementary"]),
        ("paired-patients.csv", paired_patients), ("paired-policy-transitions.csv", transitions),
        ("paired-blocker-transitions.csv", blocker_transitions), ("temporal-bins.csv", intervals),
        ("exploratory-target-availability.csv", bounded),
    ):
        write_csv(root / filename, rows)
    return summaries, transitions, intervals, generations
