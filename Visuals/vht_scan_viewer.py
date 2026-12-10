from pathlib import Path
from collections import defaultdict

import numpy as np
import pydicom

import streamlit as st
from PIL import Image

COLORS = {
    "lung": "#568da5",
    "nodule": "#8746bc",
    "tumor": "#d64e2a",
    "tumour": "#d64e2a",
}


@st.cache_data(show_spinner=False)
def index_source_scans(root):
    series = defaultdict(list)

    for path in Path(root).rglob("*.dcm"):
        # The index needs only modality and series identity, not full headers.
        # Full source geometry and identity are still validated during study loading.
        ds = pydicom.dcmread(path, stop_before_pixels=True,
                             specific_tags=["Modality", "SeriesInstanceUID"])

        if ds.Modality in ("CT", "PT"):
            series[str(ds.SeriesInstanceUID)].append(str(path))

    return dict(series)


def seg_attribute(seg, frame, sequence, attribute):
    for group in (
        frame,
        *getattr(seg, "SharedFunctionalGroupsSequence", [])
    ):
        items = getattr(group, sequence, None)

        if items and hasattr(items[0], attribute):
            return np.asarray(
                getattr(items[0], attribute),
                dtype=float
            )

    raise ValueError(f"Missing SEG attribute: {attribute}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def determine_alignment(seg, frame, scan):
    position = seg_attribute(
        seg, frame, "PlanePositionSequence", "ImagePositionPatient"
    )

    orientation = seg_attribute(
        seg, frame, "PlaneOrientationSequence", "ImageOrientationPatient"
    )

    spacing = seg_attribute(
        seg, frame, "PixelMeasuresSequence", "PixelSpacing"
    )

    target_position = np.asarray(scan.ImagePositionPatient, dtype=float)
    target_orientation = np.asarray(scan.ImageOrientationPatient, dtype=float)
    target_spacing = np.asarray(scan.PixelSpacing, dtype=float)

    require(
        (seg.Rows, seg.Columns) == (scan.Rows, scan.Columns),
        "Image dimensions differ"
    )

    require(
        np.allclose(spacing, target_spacing, atol=0.001, rtol=0),
        "Pixel spacing differs"
    )

    for flip_rows, flip_columns in [
        (False, False),
        (True, False),
        (False, True),
        (True, True)
    ]:
        corrected_position = position.copy()
        corrected_orientation = orientation.copy()

        if flip_rows:
            corrected_position += (
                orientation[3:] * spacing[0] * (seg.Rows - 1)
            )
            corrected_orientation[3:] *= -1

        if flip_columns:
            corrected_position += (
                orientation[:3] * spacing[1] * (seg.Columns - 1)
            )
            corrected_orientation[:3] *= -1

        if (
            np.linalg.norm(corrected_position - target_position) <= 0.1
            and np.allclose(
                corrected_orientation,
                target_orientation,
                atol=0.001,
                rtol=0
            )
        ):
            return flip_rows, flip_columns

    raise ValueError("No matching orientation correction found")


@st.cache_resource(show_spinner=False, max_entries=2)
def load_scan_study(seg_path, scan_paths, expected_patient, expected_study, expected_series, revision=None):
    seg = pydicom.dcmread(seg_path)

    slices = [
        pydicom.dcmread(path, stop_before_pixels=True)
        for path in scan_paths
    ]

    require(bool(slices), "No source slices available")
    require(seg.SegmentationType == "BINARY", "Unsupported segmentation type")
    require(str(seg.PatientID) == expected_patient, "SEG patient mismatch")
    require(str(seg.StudyInstanceUID) == expected_study, "SEG study mismatch")

    orientation = np.asarray(slices[0].ImageOrientationPatient, dtype=float)
    normal = np.cross(orientation[:3], orientation[3:])

    slices.sort(
        key=lambda ds: np.dot(
            np.asarray(ds.ImagePositionPatient, dtype=float),
            normal
        )
    )

    lookup = {}

    for i, scan in enumerate(slices):
        require(str(scan.PatientID) == expected_patient, "Patient mismatch")
        require(str(scan.StudyInstanceUID) == expected_study, "Study mismatch")
        require(str(scan.SeriesInstanceUID) == expected_series, "Series mismatch")

        require(
            str(scan.FrameOfReferenceUID) == str(seg.FrameOfReferenceUID),
            "Frame of reference mismatch"
        )

        require(
            np.allclose(scan.ImageOrientationPatient, orientation, atol=0.001, rtol=0),
            "Inconsistent scan orientation"
        )

        uid = str(scan.SOPInstanceUID)
        require(uid not in lookup, "Duplicate source slice")
        lookup[uid] = i

    labels = {
        int(segment.SegmentNumber): str(segment.SegmentLabel)
        for segment in seg.SegmentSequence
    }

    masks = defaultdict(list)
    pixels = seg.pixel_array.astype(bool)

    require(
        len(seg.PerFrameFunctionalGroupsSequence) == int(seg.NumberOfFrames),
        "Unexpected segmentation frame count"
    )

    for i, frame in enumerate(seg.PerFrameFunctionalGroupsSequence):
        references = {
            str(source.ReferencedSOPInstanceUID)
            for derivation in getattr(frame, "DerivationImageSequence", [])
            for source in getattr(derivation, "SourceImageSequence", [])
        }

        candidates = references.intersection(lookup)

        require(
            len(candidates) == 1,
            "Missing or ambiguous source slice"
        )

        slice_index = lookup[next(iter(candidates))]
        scan = slices[slice_index]

        flip_rows, flip_columns = determine_alignment(seg, frame, scan)

        mask = pixels[i]

        if flip_rows:
            mask = np.flipud(mask)

        if flip_columns:
            mask = np.fliplr(mask)

        segment_number = int(
            frame.SegmentIdentificationSequence[0]
            .ReferencedSegmentNumber
        )

        require(segment_number in labels, "Unknown segment")

        masks[slice_index].append((segment_number, mask))

    return {
        "paths": [str(ds.filename) for ds in slices],
        "modality": str(slices[0].Modality),
        "masks": dict(masks),
        "labels": labels
    }


@st.cache_data(show_spinner=False, max_entries=64)
def read_scan_slice(path):
    ds = pydicom.dcmread(path)

    pixels = (
        ds.pixel_array.astype(np.float32)
        * float(getattr(ds, "RescaleSlope", 1))
        + float(getattr(ds, "RescaleIntercept", 0))
    )

    return pixels, tuple(map(float, ds.PixelSpacing))

@st.cache_data(show_spinner=False)
def source_series_metadata(path):
    ds = pydicom.dcmread(path, stop_before_pixels=True)

    return {
        "patient": str(ds.PatientID),
        "study": str(ds.StudyInstanceUID),
        "modality": str(ds.Modality),
        "description": str(
            getattr(ds, "SeriesDescription", "Unknown series")
        )
    }


@st.cache_resource(show_spinner=False, max_entries=4)
def load_unannotated_scan(scan_paths, expected_patient, expected_study, expected_series):
    slices = [
        pydicom.dcmread(path, stop_before_pixels=True)
        for path in scan_paths
    ]

    require(bool(slices), "No source slices available")

    first = slices[0]

    orientation = np.asarray(
        first.ImageOrientationPatient,
        dtype=float
    )

    normal = np.cross(
        orientation[:3],
        orientation[3:]
    )

    for ds in slices:
        require(str(ds.PatientID) == expected_patient, "Patient mismatch")
        require(str(ds.StudyInstanceUID) == expected_study, "Study mismatch")
        require(str(ds.SeriesInstanceUID) == expected_series, "Series mismatch")
        require(str(ds.FrameOfReferenceUID) == str(first.FrameOfReferenceUID), "Frame mismatch")

        require(
            np.allclose(
                ds.ImageOrientationPatient,
                orientation,
                atol=0.001,
                rtol=0
            ),
            "Inconsistent slice orientation"
        )

    slices.sort(
        key=lambda ds: np.dot(
            np.asarray(ds.ImagePositionPatient, dtype=float),
            normal
        )
    )

    return {
        "paths": [str(ds.filename) for ds in slices],
        "modality": str(first.Modality),
        "masks": {},
        "labels": {}
    }

def initial_source_slice(data):
    """Prefer a verified lesion overlay, then any annotated slice, then the midpoint."""
    candidates = []
    for index, masks in data["masks"].items():
        for number, mask in masks:
            pixels = int(np.count_nonzero(mask))
            if pixels:
                name = data["labels"][number].casefold()
                lesion = any(role in name for role in ("tumor", "tumour", "nodule"))
                candidates.append((lesion, pixels, -index))
    return -max(candidates)[2] if candidates else len(data["paths"]) // 2


@st.fragment
def render_scan_viewer(study, source_root, scope):
    st.subheader("Source imaging")

    index = index_source_scans(str(source_root))

    referenced = set(study.get("referenced_series_uids", []))
    available = {}

    for uid, paths in index.items():
        if not paths:
            continue

        meta = source_series_metadata(paths[0])

        if (
            meta["patient"] != study["patient_id"]
            or meta["study"] != study["study_uid"]
        ):
            continue

        # Supplement the selected segmentation with standalone CT series.
        if uid not in referenced and (
            meta["modality"] != "CT" or len(paths) < 2
        ):
            continue

        suffix = (
            " · Source annotations"
            if uid in referenced
            else " · No source annotations"
        )

        available[uid] = meta["description"] + suffix

    if not available:
        st.info("No source scans are available locally.")
        return

    series_uid = st.selectbox(
        "Source series",
        sorted(available, key=lambda uid: (uid not in referenced, available[uid])),
        format_func=available.get,
        key=f"scan-series-{scope}"
    )

    try:
        if series_uid in referenced:
            data = load_scan_study(
                study["source_seg"],
                tuple(index[series_uid]),
                str(study["patient_id"]),
                str(study["study_uid"]),
                series_uid
            )
        else:
            data = load_unannotated_scan(
                tuple(index[series_uid]),
                str(study["patient_id"]),
                str(study["study_uid"]),
                series_uid
            )
    except Exception as exc:
        st.error(f"Source imaging unavailable: {exc}")
        return

    modality = data["modality"]
    modality_name = "PET" if modality == "PT" else modality

    annotation_status = (
        "Source-referenced segmentation overlays"
        if data["labels"]
        else "No annotations from the selected segmentation"
    )

    st.caption(
        f"{modality_name} · {len(data['paths'])} slices · "
        f"{annotation_status}"
    )

    controls, image_area = st.columns([1, 3])

    with controls:
        selected = []
        opacity = 0.0

        if data["labels"]:
            selected = st.multiselect(
                "Visible annotations",
                list(data["labels"]),
                default=list(data["labels"]),
                format_func=data["labels"].get,
                key=f"scan-labels-{scope}-{series_uid}"
            )

            opacity = st.slider(
                "Annotation opacity",
                0.0, 1.0, 0.35, 0.05,
                key=f"scan-opacity-{scope}-{series_uid}"
            )
        else:
            st.info("The selected segmentation does not reference this series.")

        slice_index = st.slider(
            "Slice",
            0,
            len(data["paths"]) - 1,
            initial_source_slice(data),
            key=f"scan-index-{scope}-{series_uid}"
        )

        if modality == "CT":
            window = st.selectbox(
                "Display window",
                ["Lung", "Soft tissue", "Bone"],
                key=f"scan-window-{scope}-{series_uid}"
            )

            vmin, vmax = {
                "Lung": (-1000, 400),
                "Soft tissue": (-160, 240),
                "Bone": (-450, 1050)
            }[window]

    pixels, spacing = read_scan_slice(data["paths"][slice_index])

    if modality == "PT":
        vmin = 0
        vmax = max(float(np.percentile(pixels, 99.5)), 1e-6)

    with image_area:
        # Normalize pixel intensities to the display range.
        normalized = np.clip(
            (pixels - vmin) / (vmax - vmin),
            0, 1
        )

        if modality == "PT":
            normalized = 1 - normalized

        grayscale = (normalized * 255).astype(np.uint8)

        # Preserve physical image proportions.
        display_width = 512
        display_height = round(
            display_width
            * pixels.shape[0] / pixels.shape[1]
            * spacing[0] / spacing[1]
        )

        display_size = (display_width, display_height)

        # Smooth interpolation for the scan intensities.
        base = Image.fromarray(grayscale).resize(
            display_size,
            resample=Image.Resampling.BILINEAR
        )

        rgb = np.asarray(base.convert("RGB")).copy()

        # Overlay the original segmentation masks.
        for segment_number, mask in data["masks"].get(slice_index, []):
            if segment_number not in selected:
                continue

            label = data["labels"][segment_number].lower()

            color = next(
                (c for name, c in COLORS.items() if name in label),
                "#e39e45"
            )

            color_rgb = np.array([
                int(color[1:3], 16),
                int(color[3:5], 16),
                int(color[5:7], 16)
            ])

            # Preserve segmentation boundaries during resizing.
            resized_mask = Image.fromarray(
                mask.astype(np.uint8) * 255
            ).resize(
                display_size,
                resample=Image.Resampling.NEAREST
            )

            visible_mask = np.asarray(resized_mask) > 0

            rgb[visible_mask] = (
                (1 - opacity) * rgb[visible_mask]
                + opacity * color_rgb
            ).astype(np.uint8)

        st.image(
            rgb,
            caption=f"{modality_name} slice {slice_index + 1}/{len(data['paths'])}{_slice_reference(data['paths'][slice_index])}",
            width=512
        )

        if modality == "PT":
            st.caption(
                "Native PET resolution: "
                f"{pixels.shape[1]} × {pixels.shape[0]}. "
                "Interpolated for display. "
                "Intensity scaled per slice; not an SUV measurement."
            )

@st.cache_data(show_spinner=False, max_entries=128)
def _slice_reference(path):
    ds = pydicom.dcmread(path, stop_before_pixels=True, specific_tags=[
        "ImagePositionPatient", "ImageOrientationPatient", "InstanceNumber",
    ])
    parts = []
    pos = getattr(ds, "ImagePositionPatient", None)
    if pos is not None and len(pos) == 3:
        ori = getattr(ds, "ImageOrientationPatient", ())
        axial = len(ori) == 6 and np.allclose([ori[2], ori[5]], 0, atol=1e-5)
        label = "Axial position" if axial else "Image origin z"
        parts.append(f"{label} {float(pos[2]):.1f} mm")
    instance = getattr(ds, "InstanceNumber", None)
    if instance is not None and str(instance).strip():
        parts.append(f"DICOM instance {instance}")
    return "".join(" \u00b7 " + part for part in parts)
