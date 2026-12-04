"""Numerical visualization checks. Place in Visuals and run with its environment."""
import argparse
import ast
import os
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

ASSETS = Path(__file__).resolve().parent


def app_functions():
    # The app renders immediately on import. Load only these pure calculation
    # and figure functions from the actual installed app, without running its UI.
    names = {"synthetic_burden_surface", "treatment_interval",
             "illustrative_spatial_values", "spatial_prediction", "spatial_prediction_sd",
             "spatial_mask", "mesh_section_segments", "mesh_section_mask", "spatial_field_figure"}
    tree = ast.parse((ASSETS / "vht_app.py").read_text(encoding="utf-8-sig"))
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    if {n.name for n in functions} != names:
        raise RuntimeError("Expected app functions not found")
    namespace = {"np": np, "go": go, "make_subplots": make_subplots}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(ASSETS / "vht_app.py"), "exec"), namespace)
    return SimpleNamespace(**namespace)


def validate_measurement(lesion, linked):
    mask = lesion["mask"]
    z,y,x = lesion["axes"]
    # Independent reference: sum occupied pixels per slice with physical pixel
    # area, using slice-center midpoint intervals (including endpoints).
    z_width = np.empty(len(z))
    z_width[0],z_width[-1] = z[1]-z[0],z[-1]-z[-2]
    z_width[1:-1] = (z[2:]-z[:-2])/2
    pixel_area = (x[1]-x[0])*(y[1]-y[0])
    offset = int(lesion["offset"][0])
    areas = np.count_nonzero(mask,axis=(1,2))*pixel_area
    expected = sum(float(a)*z_width[offset+i] for i,a in enumerate(areas))/1000
    actual = linked.lesion_measurements(lesion)
    np.testing.assert_allclose(actual["volume_cm3"], expected, rtol=1e-8, atol=1e-9)
    np.testing.assert_allclose(actual["max_axial_area_mm2"], max(areas), rtol=1e-8)
    assert actual["voxel_count"] == np.count_nonzero(mask)
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(os.environ.get(
        "VHT_LAKEHOUSE_ROOT", ASSETS.parent / "database/data/lakehouse_pilot")))
    parser.add_argument("--patients", nargs="+", default=["TCGA-50-5072","TCGA-50-6590"])
    parser.add_argument("--synthetic-only", action="store_true")
    args = parser.parse_args()
    import vht_linked_viewer as linked
    app = app_functions()
    outcomes = []
    def report(name, status, detail=""):
        outcomes.append(status)
        print(f"{status:4} | {name} | {detail}", flush=True)
    def run(name, fn):
        try:
            report(name, "PASS", fn() or "")
        except Exception as exc:
            report(name, "FAIL", f"{type(exc).__name__}: {exc}")

    def box():
        mask = np.ones((3,4,5),bool)
        lesion = {"mask":mask,"offset":np.array([1,1,1]),
                  "axes":(np.arange(6)*2.,np.arange(7)*.8,np.arange(8)*.5)}
        m = validate_measurement(lesion, linked)
        np.testing.assert_allclose([m["volume_cm3"],m["lr_mm"],m["ap_mm"],m["si_mm"],m["max_axial_area_mm2"]],
                                   [.048,2.5,3.2,6.,8.])
        lesion["axes"] = (np.array([0,2,5,9,14,20.]),*lesion["axes"][1:])
        m = validate_measurement(lesion,linked)
        np.testing.assert_allclose(m["volume_cm3"],.084)
        return "Uniform and irregular z spacing"

    def projection():
        header = SimpleNamespace(PatientID="test",StudyInstanceUID="study",FrameOfReferenceUID="frame",
                                 ImagePositionPatient=[10,20,30],ImageOrientationPatient=[1,0,0,0,1,0],
                                 PixelSpacing=[2,3],Rows=4,Columns=5)
        study = {"patient_id":"test","study_uid":"study","frame_of_reference_uid":"frame"}
        actual = linked.plane_geometry(header,study)
        np.testing.assert_allclose(actual,[[-8.5,-19,30],[-23.5,-19,30],[-23.5,-27,30],[-8.5,-27,30]])
        np.testing.assert_allclose(linked.cursor_pixel(header,[16,24,30],5,4),[2,2])
        bad = dict(study,frame_of_reference_uid="different")
        try:
            linked.plane_geometry(header,bad)
        except ValueError:
            pass
        else:
            raise AssertionError("Mismatched frame accepted")
        return "LPS-to-RAS corners, pixel projection, mismatched frame rejected"

    def overlay():
        pixels = np.full((16,16),-500.)
        mask = np.zeros_like(pixels,dtype=bool); mask[4:12,4:12] = True
        base = linked.render_rgb(pixels,{},[],"CT","Lung")
        for style in ("Outline","Filled","Both"):
            off = linked.render_rgb(pixels,{"Tumor":mask},["Tumor"],"CT","Lung",annotation_opacity=0,style=style)
            np.testing.assert_array_equal(off,base)
            on = linked.render_rgb(pixels,{"Tumor":mask},["Tumor"],"CT","Lung",annotation_opacity=1,style=style)
            assert np.any(on != base)
            np.testing.assert_array_equal(on[~mask],base[~mask])
        return "All styles transparent at zero opacity"

    def intervals():
        for values in ([100,92,83,75,70,66,64],[100,96,91,87,85,86,89]):
            narrow = app.treatment_interval({"values":values},"Narrow spread")
            wide = app.treatment_interval({"values":values},"Wide spread")
            for lo,hi in (narrow,wide):
                np.testing.assert_allclose((lo+hi)/2,values)
                assert np.all(lo>=0) and np.all(lo<=values) and np.all(hi>=values)
            assert np.all(wide[0]<=narrow[0]) and np.all(wide[1]>=narrow[1])
        return "Bounds contain central values; wide intervals contain narrow intervals"

    def shapes():
        base = np.asarray(app.synthetic_burden_surface(100))
        for value in (64,89,100):
            current = np.asarray(app.synthetic_burden_surface(value))
            ratio = np.linalg.norm(current)/np.linalg.norm(base)
            np.testing.assert_allclose(ratio**3,value/100,rtol=1e-10)
        return "Uniform scale cubed equals relative volume"

    def fields():
        cursor=(0.,0.,0.)
        for pattern in ("Localized","Distributed"):
            for uncertainty in (False,True):
                f = app.spatial_field_figure(pattern,cursor,uncertainty=uncertainty)
                field = app.spatial_prediction_sd if uncertainty else app.spatial_prediction
                limit = 20 if uncertainty else 100
                assert f.layout.coloraxis.cmin==0 and f.layout.coloraxis.cmax==limit
                surface = f.data[0]
                np.testing.assert_allclose(surface.surfacecolor,field(np.asarray(surface.x),np.asarray(surface.y),np.asarray(surface.z),pattern))
                sections = [t for t in f.data if t.type=="heatmap"]
                assert len(sections)==3
                for t in sections:
                    values = np.asarray(t.z)
                    assert np.nanmin(values)>=0 and np.nanmax(values)<=limit
                    iy,ix=np.argmin(abs(np.asarray(t.y))),np.argmin(abs(np.asarray(t.x)))
                    np.testing.assert_allclose(values[iy,ix],field(*cursor,pattern))
                    assert np.isnan(values[0,0])
        return "Both patterns, prediction and SD, surface and three cursor intersections"

    run("Analytical lesion volume and extents",box)
    run("Slice geometry and cursor projection",projection)
    run("Annotation opacity",overlay)
    run("Treatment uncertainty intervals",intervals)
    run("Synthetic 3D relative volume",shapes)
    run("Spatial field consistency",fields)

    if not args.synthetic_only:
        from vht_data_source import IsolatedLakehouseDataSource
        from vht_scan_viewer import index_source_scans, load_scan_study
        source = IsolatedLakehouseDataSource(args.root,ASSETS)
        try:
            index = source.publications()
            scans = index_source_scans(str(ASSETS/"data/dicom_source_scans"))
        except Exception as exc:
            report("Patient data setup","FAIL",str(exc))
            return 1
        for pid in args.patients:
            rows = index[index.participant_id.eq(pid.upper()) & index.source_label.fillna("").eq("")]
            if rows.empty:
                report(pid,"SKIP","No original publication")
                continue
            try:
                patient = source.patient(pid.upper(),rows.iloc[0].bundle_id)
            except Exception as exc:
                report(pid,"FAIL",str(exc)); continue
            found = 0
            for study in patient.studies:
                for uid in study.get("referenced_series_uids",[]):
                    if uid not in scans:
                        report(f"{pid} / {uid[-12:]}","SKIP","Source scan not local")
                        continue
                    label = f"{pid} / {uid[-12:]}"
                    def native():
                        nonlocal found
                        data = load_scan_study(study["source_seg"],tuple(scans[uid]),
                                               pid.upper(),str(study["study_uid"]),uid)
                        headers = linked.source_headers(tuple(data["paths"]))
                        lesions = linked.lesion_catalog(data,headers)
                        if not lesions:
                            report(label,"SKIP","No tumor/nodule in this source")
                            return
                        for lesion in lesions:
                            m = validate_measurement(lesion,linked)
                            axes = lesion["axes"]
                            jump = linked.mpr_jump(lesion,axes,list(range(len(axes[0]))),None,False)
                            assert jump is not None, "No native lesion jump"
                            zi,yi,xi=jump
                            assert linked.sample_component(lesion,[axes[2][xi],axes[1][yi],axes[0][zi]])
                            found += 1
                            report(f"{label} / {lesion['name']} {lesion['number']}","PASS",
                                   f"{m['volume_cm3']:.4f} cm3; {m['voxel_count']} voxels; jump inside mask")
                    try:
                        native()
                    except Exception as exc:
                        report(label,"FAIL",str(exc))
            if not found:
                report(pid,"SKIP","No native lesion measurements checked")
    print("\n" + " | ".join(f"{s}: {outcomes.count(s)}" for s in ("PASS","FAIL","SKIP")))
    print("Numerical consistency only; visual alignment and clinical accuracy are separate questions.")
    return int("FAIL" in outcomes)


if __name__ == "__main__":
    raise SystemExit(main())
