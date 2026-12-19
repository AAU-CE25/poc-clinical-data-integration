"""Reproduce the counts quoted in the report from the retained trial-level CSV."""
import csv
import json
from pathlib import Path
from statistics import median

d = Path(__file__).resolve().parent / "analysis"
with (d / "trials.csv").open("r", encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 240
idx = {(int(r["n"]),int(r["percent"]),r["executor"],r["replay"],int(r["repetition"])):r for r in rows}
assert len(idx) == len(rows) and all(r['canonical_match']=='True' for r in rows)

def pair(a,b):
    assert a["results_digest"]==b["results_digest"] and a["manifest_digest"]==b["manifest_digest"]
    return float(a["wall_seconds"]) / float(b["wall_seconds"])

def summary(ratios):
    return {"faster":sum(s>1 for s in ratios), "n":len(ratios)}

def times(seq):
    return dict(median=median(seq), minimum=min(seq),maximum=max(seq))

sel={}; large=[]; base=[]; both=[]; remote=[]; local=[]; other=[]
for (n,p,e,m,j),trial in idx.items():
    if m=="selective":
        sel.setdefault(p,[]).append(pair(idx[n,p,e,"full",j],trial))
    if e=="two_host_http":
        s=pair(idx[n,p,"same_host_http_control",m,j],trial)
        remote.append(s)
        if trial['two_hosts_contributed']=='True':
            both.append(s)
        else:
            assert n==585 and p==1 and m=="selective" and int(trial["remote_body_bytes"])==0
        if m=="full":
            base.append(pair(idx[n,p,"sequential",m,j],trial))
            if n==5850:
                large.append(base[-1])
                other.append(pair(idx[n,p,"local_processes",m,j],trial))
    if e=="local_processes" and m=="full":
        local.append(pair(idx[n,p,"sequential",m,j],trial))
http = [r for r in rows if r["executor"]=="two_host_http"]
result = dict(
    selective_vs_full_by_update_percent={k:summary(v) for k,v in sorted(sel.items())},
    distributed_vs_loopback=summary(remote),
    distributed_vs_loopback_both_active=summary(both),
    distributed_vs_sequential_full=summary(base),
    local_processes_vs_sequential_full=summary(local),
    distributed_vs_sequential_full_5850=summary(large),
    distributed_vs_local_processes_full_5850=summary(other),
    verification_seconds={n:times([float(r['verify_seconds']) for r in rows if int(r['n'])==n]) for n in (585,5850)},
    body_bytes_distributed_configuration={k:sum(int(r[k]) for r in http) for k in ('remote_body_bytes','body_bytes')},
    retries_and_failures={k:sum(int(r[k]) for r in rows) for k in ('retries','failed_attempts','failed_batches','duplicate_replies')})
print(json.dumps(result, indent=2))
