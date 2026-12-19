"""Rebuild two compact report tables from the verified e4_report.py cell summaries."""
import csv
from pathlib import Path
src=Path(__file__).resolve().parent
with (src/'analysis/cells.csv').open(encoding="utf-8",newline="") as f:
    rows={(int(r['n']),int(r['percent']),r['executor'],r['replay']):r for r in csv.DictReader(f)}
assert len(rows)==48 and all(int(r['repetitions'])==5 for r in rows.values())
methods=['sequential','local_processes','same_host_http_control','two_host_http']
time=[]
comm=[]
for size in [585,5850]:
    if size>585:
        time.append(r'\midrule')
        comm.append(r'\midrule')
    for percent in (1,10,100):
        a,b=[rows[size,percent,methods[-1],mode] for mode in ('full','selective')]
        k=int(a['k'])
        prefix=[f'{size:,}' if percent==1 else '',fr'{percent}\%',f'{k:,}']
        time.append(' & '.join(prefix+[f"{float(rows[size,percent,m,mode]['median_s']):.3f}" for m in methods for mode in ('full','selective')])+r' \\')
        comm.append(' & '.join(prefix + [f"{float(r[key])/1e6:.3f}" for key in ('median_body_bytes','median_remote_body_bytes') for r in (a,b)] +
                    [f"{r['trials_with_two_hosts']}/5" for r in (a,b)])+r' \\')
for name,lines in [('e4-seconds',time),('e4-traffic',comm)]:
    (src.parent/(name+'.tex')).write_text("\n".join(lines+[r"\bottomrule"])+"\n", encoding="utf-8")
