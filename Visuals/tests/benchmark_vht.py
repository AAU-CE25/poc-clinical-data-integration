"""Read-only server-side VHT benchmark; place in Visuals and run there."""
import argparse
import os
import platform
import statistics
import time
from pathlib import Path
import numpy as np

ASSETS = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(os.environ.get(
        "VHT_LAKEHOUSE_ROOT", ASSETS.parent / "database/data/lakehouse_pilot")))
    parser.add_argument("--patients", nargs="+", default=["TCGA-50-5072","TCGA-50-6590"])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least one")
    import streamlit
    import plotly
    from vht_data_source import IsolatedLakehouseDataSource
    from vht_anatomy_viewer import viewer_html
    from vht_scan_viewer import index_source_scans, load_scan_study, read_scan_slice
    from vht_fusion_viewer import find_fusion_pairs, load_fusion_pair, load_fused_slice
    from vht_linked_viewer import (source_headers, lesion_catalog, reformat_plane,
                                   render_rgb, native_axes, mpr_jump)
    print(f"Python {platform.python_version()} | Streamlit {streamlit.__version__} | Plotly {plotly.__version__}")
    print(f"{platform.system()} {platform.machine()} | logical CPUs: {os.cpu_count()}")
    print("Elapsed seconds. First = first call at this point in a fresh process, not cold disk.")
    print("Repeat median = identical calls in the same process, potentially cached.")
    print("Server work only; browser transfer, rendering, and interaction latency are excluded.")
    print(f"{'Operation':48} {'First (s)':>12} {'Repeat median (s)':>19}", flush=True)
    failed = []
    skipped = []

    def measure(label, fn):
        durations = []
        result = None
        try:
            for _ in range(args.repeats+1):
                start = time.perf_counter()
                result = fn()
                durations.append(time.perf_counter()-start)
            print(f"{label:48} {durations[0]:12.3f} {statistics.median(durations[1:]):19.3f}",flush=True)
            return result
        except Exception as exc:
            failed.append(label)
            print(f"FAIL | {label} | {type(exc).__name__}: {exc}",flush=True)
            return None

    def skip(label, detail):
        skipped.append(label)
        print(f"SKIP | {label} | {detail}",flush=True)

    source = IsolatedLakehouseDataSource(args.root,ASSETS)
    index = measure("Publication index (worker read)",source.publications)
    if index is None:
        return 1
    scan_root = ASSETS/"data/dicom_source_scans"
    scans = measure("DICOM source index",lambda:index_source_scans(str(scan_root)))
    if scans is None:
        return 1

    for pid in args.patients:
        pid = pid.upper()
        print(f"\n--- {pid} ---",flush=True)
        rows = index[index.participant_id.eq(pid) & index.source_label.fillna("").eq("")]
        if rows.empty:
            skip(pid,"No original publication"); continue
        bid = rows.iloc[0].bundle_id
        print(f"Publication: {bid[:12]}")
        patient = measure("Patient read (worker)",lambda:source.patient(pid,bid))
        if patient is None:
            continue
        if patient.cohort_id=="TCGA-LUAD":
            measure("Published prediction read (worker)",lambda:source.predictions(patient))
        if not patient.studies:
            skip("Imaging","No verified local annotation sets"); continue
        # One representative source per patient, not every series.
        candidate = next(((s,u) for s in patient.studies
                          for u in s.get("referenced_series_uids",[]) if scans.get(u)),None)
        if candidate is None:
            skip("Source imaging","No matching local source series"); continue
        study,uid = candidate
        print(f"Source series suffix: {uid[-12:]}")
        html = measure("3D anatomy HTML generation",lambda:viewer_html(study))
        if html is not None:
            print(f"3D HTML payload: {len(html.encode('utf-8'))/1024/1024:.2f} MiB (uncompressed)")
        data = measure("Native segmentation and source loading",lambda:load_scan_study(
            study["source_seg"],tuple(scans[uid]),pid,str(study["study_uid"]),uid))
        if data is not None:
            headers = measure("Source geometry headers",lambda:source_headers(tuple(data["paths"])))
            if headers is not None:
                print(f"Grid: {len(headers)} x {headers[0].Rows} x {headers[0].Columns}; {headers[0].Modality}")
                ids = list(range(len(headers)))
                mid = ids[len(ids)//2]
                lesions = measure("Native lesion catalog",lambda:lesion_catalog(data,headers))
                if lesions:
                    axes = native_axes(headers)
                    measure("Native lesion jump",lambda:mpr_jump(lesions[0],axes,ids,None,False))
                pixels = measure("Native axial pixel decode",lambda:read_scan_slice(data["paths"][mid]))
                if pixels is not None:
                    masks = {data["labels"][n]:m for n,m in data["masks"].get(mid,[])}
                    measure("Axial annotation RGB compositing",lambda:render_rgb(
                        pixels[0],masks,list(masks),data["modality"],"Lung"))
                if len(ids)>1:
                    measure("Native coronal reformat (first loads volume)",lambda:reformat_plane(
                        data,headers,ids,"Coronal",headers[0].Rows//2))
                    measure("Native sagittal reformat",lambda:reformat_plane(
                        data,headers,ids,"Sagittal",headers[0].Columns//2))
        pairs = measure("Fusion candidate discovery",lambda:find_fusion_pairs(study,patient.studies,scan_root))
        if not pairs:
            skip("Fusion","No compatible pair for representative study"); continue
        ct,pet = pairs[0]
        print(f"Fusion series: CT {ct['uid'][-12:]}, PET {pet['uid'][-12:]}")
        fused = measure("Fusion preparation",lambda:load_fusion_pair(ct,pet))
        if fused is None:
            continue
        indices = list(map(int,fused["overlap"]))
        if not indices:
            skip("Fusion slices","No overlapping slices"); continue
        mid = indices[len(indices)//2]
        headers = fused["ct_headers"]
        measure("Fused axial sampling",lambda:load_fused_slice(ct,pet,mid))
        if len(indices)>1:
            measure("Fused coronal reformat (first loads volume)",lambda:reformat_plane(
                fused,headers,indices,"Coronal",headers[0].Rows//2,True))
            measure("Fused sagittal reformat",lambda:reformat_plane(
                fused,headers,indices,"Sagittal",headers[0].Columns//2,True))

    print(f"\nFailed operations: {len(failed)} | Skipped operations: {len(skipped)}")
    return int(bool(failed))


if __name__=="__main__":
    raise SystemExit(main())
