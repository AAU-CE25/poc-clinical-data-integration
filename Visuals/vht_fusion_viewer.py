from pathlib import Path

import numpy as np
import pydicom
import streamlit as st
import matplotlib as mpl

from scipy.interpolate import RegularGridInterpolator
from scipy.ndimage import binary_erosion

from vht_scan_viewer import (
    index_source_scans,
    load_scan_study,
    read_scan_slice,
)


ANNOTATION_COLORS = {
    "Lungs": "#568da5",
    "Nodules": "#8746bc",
    "Tumor": "#d64e2a",
}


@st.cache_data(show_spinner=False)
def series_metadata(path):
    ds = pydicom.dcmread(path, stop_before_pixels=True)

    return {
        "patient": str(ds.PatientID),
        "study": str(ds.StudyInstanceUID),
        "frame": str(ds.FrameOfReferenceUID),
        "modality": str(ds.Modality),
    }


def find_fusion_pairs(selected_study, studies, source_root):
    index = index_source_scans(str(source_root))

    candidates = []

    for study in studies:
        if study["patient_id"] != selected_study["patient_id"]:
            continue

        if study["study_uid"] != selected_study["study_uid"]:
            continue

        for uid in study.get("referenced_series_uids", []):
            paths = index.get(uid, [])

            if not paths:
                continue

            meta = series_metadata(paths[0])

            if (
                meta["patient"] != selected_study["patient_id"]
                or meta["study"] != selected_study["study_uid"]
                or meta["frame"] != selected_study["frame_of_reference_uid"]
            ):
                continue

            candidates.append({
                "study": study,
                "uid": uid,
                "paths": tuple(paths),
                "metadata": meta,
            })

    ct_candidates = [
        c for c in candidates
        if c["metadata"]["modality"] == "CT"
    ]

    pet_candidates = [
        c for c in candidates
        if c["metadata"]["modality"] == "PT"
    ]

    return [
        (ct, pet)
        for ct in ct_candidates
        for pet in pet_candidates
    ]


def validate_grid(headers):
    first = headers[0]

    for ds in headers:
        if (
            ds.PatientID != first.PatientID
            or ds.StudyInstanceUID != first.StudyInstanceUID
            or ds.FrameOfReferenceUID != first.FrameOfReferenceUID
            or ds.SeriesInstanceUID != first.SeriesInstanceUID
        ):
            raise ValueError("Inconsistent source series identity")

        if (ds.Rows, ds.Columns) != (first.Rows, first.Columns):
            raise ValueError("Inconsistent image dimensions")

        np.testing.assert_allclose(
            ds.ImageOrientationPatient,
            [1, 0, 0, 0, 1, 0],
            atol=0.001,
            rtol=0
        )

        np.testing.assert_allclose(
            ds.PixelSpacing,
            first.PixelSpacing,
            atol=0.001,
            rtol=0
        )

        np.testing.assert_allclose(
            ds.ImagePositionPatient[:2],
            first.ImagePositionPatient[:2],
            atol=0.001,
            rtol=0
        )

    z = np.array([
        float(ds.ImagePositionPatient[2])
        for ds in headers
    ])

    if not np.all(np.diff(z) > 0):
        raise ValueError("Unexpected slice positions")

    return z


def load_candidate(candidate):
    study = candidate["study"]

    return load_scan_study(
        study["source_seg"],
        candidate["paths"],
        str(study["patient_id"]),
        str(study["study_uid"]),
        candidate["uid"]
    )


@st.cache_resource(show_spinner=False, max_entries=2)
def load_fusion_pair(ct_candidate, pet_candidate):
    ct_data = load_candidate(ct_candidate)
    pet_data = load_candidate(pet_candidate)

    ct_headers = [
        pydicom.dcmread(path, stop_before_pixels=True)
        for path in ct_data["paths"]
    ]

    pet_headers = [
        pydicom.dcmread(path, stop_before_pixels=True)
        for path in pet_data["paths"]
    ]

    if (
        ct_headers[0].PatientID != pet_headers[0].PatientID
        or ct_headers[0].StudyInstanceUID != pet_headers[0].StudyInstanceUID
        or ct_headers[0].FrameOfReferenceUID != pet_headers[0].FrameOfReferenceUID
    ):
        raise ValueError("CT and PET coordinate frames do not match")

    ct_z = validate_grid(ct_headers)
    pet_z = validate_grid(pet_headers)

    overlap = np.flatnonzero(
        (ct_z >= pet_z.min()) & (ct_z <= pet_z.max())
    )

    if not len(overlap):
        raise ValueError("CT and PET have no overlapping slices")

    origin = np.asarray(
        pet_headers[0].ImagePositionPatient,
        dtype=float
    )

    row_spacing, col_spacing = map(
        float, pet_headers[0].PixelSpacing
    )

    pet_x = (
        origin[0]
        + np.arange(pet_headers[0].Columns) * col_spacing
    )

    pet_y = (
        origin[1]
        + np.arange(pet_headers[0].Rows) * row_spacing
    )

    volume = np.stack([
        read_scan_slice(path)[0]
        for path in pet_data["paths"]
    ])

    positive = volume[
        np.isfinite(volume) & (volume > 0)
    ]

    if not positive.size:
        raise ValueError("No positive PET intensities available")

    pet_max = float(np.percentile(positive, 99.5))

    interpolator = RegularGridInterpolator(
        (pet_z, pet_y, pet_x),
        volume,
        method="linear",
        bounds_error=False,
        fill_value=np.nan
    )

    tumor_volume = np.zeros(volume.shape, dtype=np.uint8)

    for index, annotations in pet_data["masks"].items():
        for number, mask in annotations:
            label = pet_data["labels"][number].lower()

            if "tumor" in label or "tumour" in label:
                tumor_volume[index] |= mask.astype(np.uint8)

    tumor_interpolator = RegularGridInterpolator(
        (pet_z, pet_y, pet_x),
        tumor_volume,
        method="nearest",
        bounds_error=False,
        fill_value=0
    )

    return {
        "ct_data": ct_data,
        "ct_headers": ct_headers,
        "overlap": overlap,
        "pet_interpolator": interpolator,
        "tumor_interpolator": tumor_interpolator,
        "pet_max": pet_max
    }


@st.cache_data(show_spinner=False, max_entries=32)
def load_fused_slice(ct_candidate, pet_candidate, index):
    data = load_fusion_pair(ct_candidate, pet_candidate)

    header = data["ct_headers"][index]

    ct_pixels, _ = read_scan_slice(
        data["ct_data"]["paths"][index]
    )

    origin = np.asarray(header.ImagePositionPatient, dtype=float)

    row_spacing, col_spacing = map(float, header.PixelSpacing)

    x = origin[0] + np.arange(header.Columns) * col_spacing
    y = origin[1] + np.arange(header.Rows) * row_spacing

    xx, yy = np.meshgrid(x, y)
    zz = np.full_like(xx, origin[2])

    coordinates = np.stack([zz, yy, xx], axis=-1)

    pet_pixels = data["pet_interpolator"](coordinates)

    pet_pixels = np.clip(
        pet_pixels / data["pet_max"],
        0, 1
    )

    masks = {
        label: np.zeros(ct_pixels.shape, dtype=bool)
        for label in ANNOTATION_COLORS
    }

    ct_data = data["ct_data"]

    for number, mask in ct_data["masks"].get(index, []):
        label = ct_data["labels"][number].lower()

        if "lung" in label:
            masks["Lungs"] |= mask

        elif "nodule" in label:
            masks["Nodules"] |= mask

    masks["Tumor"] = (
        data["tumor_interpolator"](coordinates) > 0
    )

    return ct_pixels, pet_pixels, masks


def hex_to_rgb(color):
    return np.array([
        int(color[1:3], 16),
        int(color[3:5], 16),
        int(color[5:7], 16)
    ], dtype=np.float32)


@st.fragment
def render_fusion_viewer(ct_candidate, pet_candidate, scope):
    try:
        data = load_fusion_pair(ct_candidate, pet_candidate)

    except Exception as exc:
        st.error(f"PET/CT fusion unavailable: {exc}")
        return

    controls, image_area = st.columns([1, 3])

    with controls:
        st.markdown("**Display controls**")

        overlap = data["overlap"]

        index = st.slider(
            "CT slice",
            int(overlap[0]),
            int(overlap[-1]),
            int(overlap[len(overlap) // 2]),
            key=f"fusion-slice-{scope}"
        )

        show_pet = st.checkbox(
            "Show PET activity",
            value=True,
            key=f"fusion-pet-{scope}"
        )

        pet_opacity = st.slider(
            "PET opacity",
            0.0, 1.0, 0.6, 0.05,
            key=f"fusion-opacity-{scope}"
        )

        threshold = st.slider(
            "Minimum PET intensity",
            0.0, 1.0, 0.15, 0.05,
            key=f"fusion-threshold-{scope}"
        )

        selected = st.multiselect(
            "Visible annotations",
            list(ANNOTATION_COLORS),
            default=list(ANNOTATION_COLORS),
            key=f"fusion-annotations-{scope}"
        )

        style = st.selectbox(
            "Annotation style",
            ["Outline", "Filled", "Both"],
            key=f"fusion-style-{scope}"
        )

        annotation_opacity = st.slider(
            "Annotation opacity",
            0.0, 1.0, 0.4, 0.05,
            key=f"fusion-annotation-opacity-{scope}"
        )

        window = st.selectbox(
            "CT display window",
            ["Lung", "Soft tissue", "Bone"],
            key=f"fusion-window-{scope}"
        )

    try:
        ct, pet, masks = load_fused_slice(
            ct_candidate,
            pet_candidate,
            index
        )

    except Exception as exc:
        st.error(f"Could not render fused slice: {exc}")
        return

    vmin, vmax = {
        "Lung": (-1000, 400),
        "Soft tissue": (-160, 240),
        "Bone": (-450, 1050)
    }[window]

    gray = np.clip(
        (ct - vmin) / (vmax - vmin),
        0, 1
    ) * 255

    rgb = np.repeat(
        gray[..., None],
        3,
        axis=-1
    ).astype(np.float32)

    if show_pet:
        valid = np.isfinite(pet)
        values = np.nan_to_num(pet, nan=0.0)

        colors = mpl.colormaps["hot"](values)[..., :3] * 255

        alpha = np.where(
            valid & (values >= threshold),
            values * pet_opacity,
            0.0
        )[..., None]

        rgb = rgb * (1 - alpha) + colors * alpha

    for label in selected:
        mask = masks[label]
        color = hex_to_rgb(ANNOTATION_COLORS[label])

        if style in ("Filled", "Both"):
            rgb[mask] = (
                rgb[mask] * (1 - annotation_opacity)
                + color * annotation_opacity
            )

        if style in ("Outline", "Both"):
            boundary = mask & ~binary_erosion(
                mask,
                iterations=2
            )

            rgb[boundary] = color

    with image_area:
        st.image(
            np.clip(rgb, 0, 255).astype(np.uint8),
            caption=(
                f"PET/CT fusion · "
                f"Slice {index + 1}/{len(data['ct_headers'])}"
            ),
            width=512
        )

        if show_pet:
            gradient = np.linspace(0, 1, 256)
            gradient = np.tile(gradient, (15, 1))

            color_scale = (
                mpl.colormaps["hot"](gradient)[..., :3] * 255
            ).astype(np.uint8)

            st.image(color_scale, width=512)

            st.caption("0.0 — Relative PET intensity — 1.0")

        legend = " &nbsp; ".join(
            f'<span style="color:{ANNOTATION_COLORS[label]}">'
            f'● {label}</span>'
            for label in selected
        )

        st.markdown(legend, unsafe_allow_html=True)

        st.caption(
            "PET intensities are normalized for visualization. "
            "The fusion and source annotations have not been "
            "clinically validated."
        )