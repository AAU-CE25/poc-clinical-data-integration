"""Generate report tables and descriptive figures from the E2 result exports."""

from pathlib import Path

from t7_cases import read_json
from t7_cohort import INTERVALS, ratio


INTERVAL_LABELS = ("Evidence age", "Forecast-to-target gap", "Observation-to-target interval")
AGE_COLORS = {None: "#20435c", 30: "#145b49", 90: "#8a4b11", 180: "#8e3b57", 365: "#6a6374"}


def fraction(num, den):
    share = ratio(num, den)
    return f"{num}/{den} ({share:.1%})" if share is not None else f"{num}/{den} (unavailable)"


def age_label(age):
    return "Unlimited" if age is None else str(age)


def table(headers, rows):
    return "\n".join(["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |",
                      *["| " + " | ".join(map(str, row)) + " |" for row in rows]])


def plot_results(root, summaries, temporal):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42, "axes.spines.top": False,
        "axes.spines.right": False, "axes.labelcolor": "#223343", "text.color": "#223343",
        "axes.edgecolor": "#758697", "xtick.color": "#344a5d", "ytick.color": "#344a5d",
    })
    figures = root / "figures"
    figures.mkdir()

    def save(figure, name):
        figure.savefig(figures / f"{name}.pdf")
        figure.savefig(figures / f"{name}.png", dpi=300)
        plt.close(figure)

    sensitivity = [row for row in summaries if row["arm"] == "supplementary"]
    fig, axes = plt.subplots(1, 2, figsize=(7.5, 3.8), sharex=True, sharey=True, layout="constrained")
    age_order = (30, 90, 180, 365, None)
    marks = {30: "^", 90: "s", 180: "D", 365: "o", None: "x"}
    for ax, cutoff in zip(axes, sorted({row["cutoff_day"] for row in sensitivity})):
        points = {row["max_age_days"]: row for row in sensitivity if row["cutoff_day"] == cutoff}
        series = [points[age] for age in age_order if points[age]["conditional_agreement"] is not None]
        ax.plot([row["issuance_coverage"] for row in series], [row["conditional_agreement"] for row in series],
                color="#a6b0bd", linewidth=1.1, zorder=1)
        for age in reversed(age_order):
            point = points[age]
            marker = marks[age]
            if point["conditional_agreement"] is not None:
                ax.plot(point["issuance_coverage"], point["conditional_agreement"], marker=marker,
                        markersize=8 if age == 365 else 6, color=AGE_COLORS[age], markerfacecolor="none",
                        markeredgewidth=1.35, linestyle="none", zorder=3,
                        label="Unlimited" if age is None else f"{age} days")
        ax.set(title=f"Day {cutoff}", xlabel="Issuance coverage")
        ax.set_xlim(0, .50)
        ax.set_ylim(0, 1.10)
        ax.set_yticks((0, .2, .4, .6, .8, 1))
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(axis="both", alpha=.20)
    axes[0].set_ylabel("Conditional agreement")
    handles, labels = axes[-1].get_legend_handles_labels()
    fig.legend(handles[::-1], labels[::-1], title="Maximum evidence age", loc="outside lower center",
               ncols=5, frameon=False)
    save(fig, "coverage-versus-agreement")

    fig, axes = plt.subplots(2, 3, figsize=(10.1, 5.5), sharey=True, layout="constrained")
    cutoffs = sorted({row["cutoff_day"] for row in summaries if row["arm"] == "primary"})
    for i, cutoff in enumerate(cutoffs):
        for j, (interval, label) in enumerate(zip(INTERVALS, INTERVAL_LABELS)):
            ax = axes[i, j]
            rows = [row for row in temporal if row["arm"] == "primary" and row["cutoff_day"] == cutoff
                    and row["max_age_days"] is None and row["interval"] == interval]
            for index, row in enumerate(rows):
                share = row["conditional_agreement"]
                if share is None:
                    ax.text(index, .035, "0/0", ha="center", color="#647588", fontsize=8)
                else:
                    ax.bar(index, share, width=.68, color="#366f85")
                    ax.text(index, share + .035, f"{row['agreements']}/{row['matched']}", ha="center", fontsize=8)
            ax.set(xticks=range(len(rows)), xticklabels=[row["bin_days"] for row in rows],
                   xlim=(-.55, len(rows) - .45), ylim=(0, 1.18),
                   yticks=(0, .25, .50, .75, 1))
            ax.grid(axis="y", alpha=.25)
            ax.set_axisbelow(True)
            ax.yaxis.set_major_formatter(PercentFormatter(1))
            if j == 0:
                ax.set_ylabel(f"Day {cutoff}\nConditional agreement")
            if i == 0:
                ax.set_title(label)
            else:
                ax.set_xlabel("Days")
    save(fig, "temporal-agreement-unlimited")


def write_report(root: Path, summaries, transitions, temporal):
    primary = [row for row in summaries if row["arm"] == "primary"]
    first, = [row for row in summaries if row["arm"] == "first-usable-day"]
    sensitivity = [row for row in summaries if row["arm"] == "supplementary"]
    audit = read_json(root / "raw-reconciliation.json")
    main_table = table(("Cutoff", "Max age (days)", "Roster", "Eligible", "Issued", "Abstained",
                        "Matched", "No target", "Agree", "Disagree"), [
        [row["cutoff_day"] or "First usable", age_label(row["max_age_days"]),
         *[row[key] for key in ("roster", "eligible", "issued", "abstentions", "matched", "missing_target",
                                "agreements", "disagreements")]] for row in [*primary, first]
    ])
    coverage = table(("Cutoff", "Max age (days)", "Issuance", "Target matching", "Conditional agreement",
                      "Matched / roster", "Median forecast-to-target gap (days)"), [
        [row["cutoff_day"] or "First usable", age_label(row["max_age_days"]), fraction(row["issued"], row["roster"]),
         fraction(row["matched"], row["issued"]), fraction(row["agreements"], row["matched"]),
         fraction(row["matched"], row["roster"]), row["forecast_to_target_days_median"]] for row in [*primary, first]
    ])
    blockers = table(("Cutoff", "Max age (days)", "Unsupported", "Incompatible", "Missing dated evidence",
                      "Latest-day conflict", "Stale"), [
        [row["cutoff_day"] or "First usable", age_label(row["max_age_days"]),
         *[row[key] for key in ("unsupported_cohort_or_mode", "incompatible_required_evidence",
                                "missing_dated_evidence", "latest_known_day_conflict", "stale_input")]]
        for row in [*primary, first]
    ])
    paired = table(("Cutoff", "Unlimited eligible", "Max 180 eligible", "Patients", "Matched", "No target",
                    "Agree", "Disagree", "Conditional agreement"), [
        [row["cutoff_day"], "Yes" if row["unlimited_eligible"] else "No", "Yes" if row["max_180_eligible"] else "No",
         *[row[key] for key in ("patients", "matched", "missing_target", "agreements", "disagreements")],
         fraction(row["agreements"], row["matched"])] for row in transitions
    ])
    sensitivity_table = table(("Cutoff", "Max age (days)", "Abstained", "Issuance", "Target matching",
                               "Conditional agreement", "Disagree"), [
        [row["cutoff_day"], age_label(row["max_age_days"]), row["abstentions"], fraction(row["issued"], row["roster"]),
         fraction(row["matched"], row["issued"]), fraction(row["agreements"], row["matched"]), row["disagreements"]]
        for row in sensitivity
    ])
    intervals_table = table(("Cutoff", "Interval", "0–30 d", "31–90 d", "91–180 d", "181–365 d", ">365 d"), [
        [cutoff, label, *[fraction(row["agreements"], row["matched"]) for row in temporal
                          if row["arm"] == "primary" and row["cutoff_day"] == cutoff
                          and row["max_age_days"] is None and row["interval"] == interval]]
        for cutoff in sorted({row["cutoff_day"] for row in primary}) for interval, label in zip(INTERVALS, INTERVAL_LABELS)
    ])
    day365 = {row["max_age_days"]: row for row in primary if row["cutoff_day"] == 365}
    retained = next(row for row in transitions if row["cutoff_day"] == 365 and row["max_180_eligible"])
    excluded = next(row for row in transitions if row["cutoff_day"] == 365
                    and row["unlimited_eligible"] and not row["max_180_eligible"])
    unlimited_gaps = {(row["cutoff_day"], row["bin_days"]): row for row in temporal
                      if row["arm"] == "primary" and row["max_age_days"] is None
                      and row["interval"] == "forecast_to_target_days"}
    short_180 = sum(unlimited_gaps[180, bin_name]["matched"] for bin_name in ("0–30", "31–90", "91–180"))
    mid_365, long_365 = (unlimited_gaps[365, bin_name] for bin_name in ("181–365", ">365"))
    findings = f"""# T7 · Formal E1 and E2 evidence

The archived LUAD cohort was replayed in recorded event order. The endpoint was the next usable recorded tumor status. The persistence baseline returns the eligible supporting label unchanged and has no fitted parameters.

## E1 reconstruction and record preservation

`e1-correctness.csv` gives expected and observed behavior, evidence locations and verification methods. `e1-correctness.json` retains structured values. `real-records/` and `synthetic-records/` contain the formal issued records and comparisons. `e1-reopened.json` captures the fresh-process retrieval with original creation metadata. The manifest identifies separately executed software regression evidence and records discrepancies.

## E2 primary comparison and first-usable-day arm

{main_table}

{coverage}

### Primary blockers in precedence order

{blockers}

### Paired eligibility transitions

Outcomes use the unlimited policy for groups eligible under it. The retained forecasts and their comparisons are identical across policies. Rows with zero forecasts have zero comparison counts and unavailable conditional agreement.

{paired}

The policy comparison holds the day and evidence prefix fixed for every patient. At day 180 the two policies selected the same cases. At day 365 the 180-day cap withheld {excluded['patients']} forecasts, leaving {day365[180]['issued']} of the {day365[None]['issued']} eligible under unlimited age. In the retained group {fraction(retained['agreements'], retained['matched'])} matched labels agreed. The excluded group had {fraction(excluded['agreements'], excluded['matched'])} agreement among its matched forecasts under unlimited age. The conditional agreement difference reflects selection into eligibility and matching. Both groups used the same deterministic rule.

The first-usable-day arm asks how often a patient’s initial usable recorded status agrees with the next usable recorded status and uses a different issuance day for each patient. Supporting evidence age is zero at issuance in this arm. The raw TSV contains {audit['patients_with_two_dated_follow_up_days']} patients with at least two recorded days of any tumor-status usability. Only {first['matched']} patients have two distinct unambiguous supported status days. Repeated equal rows within a day contribute provenance to one usable day. Undated rows, missing or unsupported values and conflicting known-label days cannot provide a usable status day. The observed first-to-next gap spans {first['forecast_to_target_days_min']} to {first['forecast_to_target_days_max']} days, with median {first['forecast_to_target_days_median']} days.

## Supplementary exploratory analysis

The unlimited and 180-day results were already known when the additional thresholds and interval analyses were proposed. The policy comparisons reuse the same patients and are descriptive.

{sensitivity_table}

[Coverage versus agreement (PDF)](figures/coverage-versus-agreement.pdf). Policies plotted at the same point had the same issuance coverage and conditional agreement.

### Temporal intervals

Evidence age is issuance cutoff minus supporting observation day. Forecast-to-target gap is target day minus issuance cutoff. Observation-to-target interval is target day minus supporting observation day. Their arithmetic identity was checked across {audit['matched_rows_with_interval_check']} matched patient/configuration rows, including repeated analysis configurations. The evidence-age policy limits the age of inputs at issuance. The primary target remains the first usable later label at any later day in the reviewed extract.

Each cell below gives agreements divided by matched cases within the bin. This table uses the unlimited primary configurations, one patient row per cutoff. The full bins for all arms and the separate bounded-gap target-availability counts are in `temporal-bins.csv` and `exploratory-target-availability.csv`.

{intervals_table}

[Conditional agreement by temporal interval (PDF)](figures/temporal-agreement-unlimited.pdf). Under unlimited age, day-180 comparisons in the three forecast-gap bins through 180 days total {short_180} matches. At day 365, {fraction(mid_365['agreements'], mid_365['matched'])} agreed at gaps of 181–365 days and {fraction(long_365['agreements'], long_365['matched'])} at gaps above 365 days. The two cutoffs show different descriptive patterns.

Irregular recording, varying matched fractions and sparse bins limit comparisons. Repeated patient/configuration rows do not supply independent observations for inference. These results support no threshold selection or claim of clinically validated predictive performance.

## Limitations and review

The frozen extract supplies diagnosis-relative recorded event days. Actual historical information availability and clinical onset are unknown. SYNTHETIC-01 specifies a simulated arrival and correction sequence. Missing later targets describe record availability and have no agreement value. The archived diagnosis-origin Cox outputs are a separate component. Independent human reference-case verification is pending.
"""
    (root / "report.md").write_text(findings, encoding="utf-8")
