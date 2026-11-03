"""Parsing of TCGA barcodes (https://docs.gdc.cancer.gov/Encyclopedia/pages/TCGA_Barcode/)."""
from __future__ import annotations

from dataclasses import dataclass

SAMPLE_TYPES = {
    "01": "Primary Solid Tumor",
    "02": "Recurrent Solid Tumor",
    "06": "Metastatic",
    "10": "Blood Derived Normal",
    "11": "Solid Tissue Normal",
}


@dataclass(frozen=True)
class TcgaBarcode:
    project: str
    tss: str  # tissue source site = collection site, NOT a sequencing center
    participant: str
    sample_type: str | None = None
    vial: str | None = None
    portion: str | None = None
    analyte: str | None = None
    plate: str | None = None
    center: str | None = None  # sequencing / characterization center

    @property
    def participant_barcode(self) -> str:
        return f"{self.project}-{self.tss}-{self.participant}"

    @property
    def sample_type_label(self) -> str | None:
        return SAMPLE_TYPES.get(self.sample_type) if self.sample_type else None


def parse_barcode(barcode: str) -> TcgaBarcode:
    """Parse a participant-, sample-, portion-, or aliquot-level TCGA barcode."""
    parts = barcode.strip().split("-")
    if len(parts) < 3 or parts[0] != "TCGA":
        raise ValueError(f"Not a TCGA barcode: {barcode!r}")
    fields: dict[str, str | None] = {
        "project": parts[0], "tss": parts[1], "participant": parts[2],
    }
    if len(parts) >= 4:
        if len(parts[3]) != 3:
            raise ValueError(f"Bad sample field in {barcode!r}")
        fields["sample_type"], fields["vial"] = parts[3][:2], parts[3][2:]
    if len(parts) >= 5:
        if len(parts[4]) != 3:
            raise ValueError(f"Bad portion/analyte field in {barcode!r}")
        fields["portion"], fields["analyte"] = parts[4][:2], parts[4][2:]
    if len(parts) >= 7:
        fields["plate"], fields["center"] = parts[5], parts[6]
    return TcgaBarcode(**fields)  # type: ignore[arg-type]
