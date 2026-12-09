"""Verify the four exact T4 annotation/source joins and save representative overlays."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

VISUALS = Path(__file__).resolve().parents[2] / "Visuals"
sys.path.insert(0, str(VISUALS))

import numpy as np
import pydicom
from PIL import Image

from vht_linked_viewer import render_rgb
from vht_replay_imaging import verify_study_assets
from vht_scan_viewer import index_source_scans, load_scan_study, read_scan_slice


TARGETS = (
    ("TCGA-17-Z060", "19861231", "tumour", "PT", 227,
     "1.3.6.1.4.1.14519.5.2.1.7777.9002.292919645190710972936738843168",
     "1.2.276.0.7230010.3.1.3.17436516.2895214.1720648981.96381",
     "1.3.6.1.4.1.14519.5.2.1.7777.9002.184090432410112475082865806512"),
    ("TCGA-17-Z060", "19870502", "tumour", "PT", 307,
     "1.3.6.1.4.1.14519.5.2.1.7777.9002.181465797007333800185507110323",
     "1.2.276.0.7230010.3.1.3.17436516.2895519.1720648985.547450",
     "1.3.6.1.4.1.14519.5.2.1.7777.9002.288362362800776037620206512011"),
    ("TCGA-50-5072", "20000211", "nodule", "CT", 348,
     "1.3.6.1.4.1.14519.5.2.1.6450.9002.288546507090256430792536709588",
     "1.2.276.0.7230010.3.1.3.17436516.2162402.1720640331.344904",
     "1.3.6.1.4.1.14519.5.2.1.6450.9002.138126480457862075495863975412"),
    ("TCGA-50-5072", "20000419", "nodule", "CT", 348,
     "1.3.6.1.4.1.14519.5.2.1.6450.9002.583820547490466057447627106523",
     "1.2.276.0.7230010.3.1.3.17436516.2164486.1720640380.670732",
     "1.3.6.1.4.1.14519.5.2.1.6450.9002.379381983062361120381828578254"),
)
VERIFIED = "verified within-examination SEG/source geometry"


def sha(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def source_summary(paths):
    tags = ["SOPInstanceUID", "Modality", "PixelSpacing", "ImageOrientationPatient", "ImagePositionPatient",
            "Rows", "Columns", "SliceThickness", "ConvolutionKernel", "KVP", "ProtocolName", "Units",
            "ReconstructionMethod", "CorrectedImage"]
    headers = [pydicom.dcmread(path, stop_before_pixels=True, specific_tags=tags) for path in paths]
    normal = np.cross(headers[0].ImageOrientationPatient[:3], headers[0].ImageOrientationPatient[3:])
    positions = [float(np.dot(normal, ds.ImagePositionPatient)) for ds in headers]
    hashes = [{"sop_uid": str(ds.SOPInstanceUID), "sha256": sha(path)} for ds, path in zip(headers, paths)]
    return {"protocol_tags": {tag: sorted({str(getattr(ds, tag, "")) for ds in headers})
                             for tag in tags[1:] if tag != "ImagePositionPatient"},
            "spacing_between_slice_centers_mm": sorted({round(float(gap), 3) for gap in np.diff(positions)}),
            "slice_center_coverage_mm": round(max(positions) - min(positions), 2),
            "source_instance_hashes": hashes}


def audit(target, rows, series_index, output):
    patient, date, role, modality, count, study, seg_series, source_series = target
    result = {"patient": patient, "date": date, "role": role, "expected_source_instances": count,
              "study_uid": study, "seg_series_uid": seg_series, "source_series_uid": source_series,
              "clinical_alignment": "unverified", "lesion_correspondence": "unresolved"}
    matching = [row for row in rows if row.get("seg_series_uid") == seg_series]
    if len(matching) != 1:
        return {**result, "status": "exact SEG series declaration absent or ambiguous"}
    row = matching[0]
    if ((row["patient_id"], row["study_date"], row["study_uid"], row["referenced_series_uids"])
            != (patient, date, study, [source_series])):
        return {**result, "status": "manifest identity mismatch"}
    assets = verify_study_assets(row, VISUALS)
    result.update(asset_checks=assets.checks, declared_sha256=row["sha256"], seg_sop_uid=row["seg_sop_uid"],
                  frame_uid=row["frame_of_reference_uid"], algorithm=row["algorithm"], seg_spacing_mm=row["seg_spacing_mm"])
    scan_paths = series_index.get(source_series, [])
    result["local_source_instances"] = len(scan_paths)
    if assets.viewer_record is None or len(scan_paths) != count:
        return {**result, "status": "verified asset or complete source series unavailable"}
    try:
        data = load_scan_study(assets.viewer_record["source_seg"], tuple(scan_paths), patient, study, source_series)
        if data["modality"] != modality:
            raise ValueError("Source modality differs from the target")
        roles = {segment["number"] for segment in row["preparation"]["segments"] if segment["role"] == role}
        overlays = [(int(mask.sum()), index, number, mask) for index, masks in data["masks"].items()
                    for number, mask in masks if number in roles]
        if not overlays:
            raise ValueError("Candidate role has no referenced SEG frame")
        area, index, number, mask = max(overlays, key=lambda item: item[0])
        if area == 0:
            raise ValueError("Candidate role contains no foreground pixels")
        pixels, _ = read_scan_slice(data["paths"][index])
        label = data["labels"][number]
        rgb = render_rgb(pixels, {label: mask}, [label], modality, "Lung", style="Both")
        image = f"{patient}-{date}.png"
        Image.fromarray(rgb).save(output / image)
        result.update(status=VERIFIED, modality=modality,
                      mask_slice_count=len(data["masks"]), role_foreground_slice_count=len({i for a, i, _, _ in overlays if a}),
                      representative_overlay=image, representative_source_slice=index + 1,
                      representative_foreground_pixels=area, **source_summary(data["paths"]))
    except (OSError, ValueError, AttributeError) as exc:
        result["status"] = f"Could not verify geometry: {exc}"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the audit JSON and overlays")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    row_list = json.loads((VISUALS / "imaging_manifest.json").read_text(encoding="utf-8"))["studies"]
    scans = index_source_scans(str(VISUALS / "data/dicom_source_scans"))
    results = [audit(target, row_list, scans, args.output) for target in TARGETS]
    (args.output / "study-audit.json").write_text(json.dumps({"schema_version": 1, "studies": results}, indent=2), encoding="utf-8")
    for row in results:
        print(row["patient"], row["date"], row["status"], row.get("representative_overlay", ""))
    return 0 if all(row["status"] == VERIFIED for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
