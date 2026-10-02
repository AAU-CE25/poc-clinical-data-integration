# Data sources

Source: GDC API `https://api.gdc.cancer.gov` (`/files`, `/cases`, `/data/{file_id}`, `/status` for the data release).

## Open-access types used
| Data type | Format | Notes |
|---|---|---|
| Clinical Supplement | BCR XML | one `*_clinical.TCGA-*.xml` per patient (OMF/SSF XML and biotab variants also exist) |
| Biospecimen Supplement | BCR XML | `*_biospecimen.TCGA-*.xml`; patient -> sample -> portion -> analyte -> aliquot |
| Masked Somatic Mutation | MAF (.maf.gz) | 140 columns, GRCh38, keyed by Tumor_Sample_Barcode/aliquot; a file may cover several cases |
| Gene Expression Quantification | STAR augmented counts TSV | GENCODE v36, ~4 MB each; no patient IDs inside, link via GDC file->case/aliquot metadata |

Later candidates: copy number, methylation, miRNA, protein, slide images (SVS, large), pathology report PDFs.

## Controlled (out of scope)
BAM, unmasked/raw variants, germline, fusions, splice junctions — require dbGaP authorization.

## TCGA barcode
`TCGA-38-4631-01A-01D-1753-08`

| Part | Value | Meaning |
|---|---|---|
| Project | TCGA | |
| TSS | 38 | tissue source site = **collection site** |
| Participant | 4631 | |
| Sample type + vial | 01A | 01 = Primary Tumor, 11 = Solid Tissue Normal; A = vial |
| Portion + analyte | 01D | portion 01, analyte D (DNA) |
| Plate | 1753 | |
| Center | 08 | **sequencing/characterization center** |

Neither TSS nor center may be relabeled as a simulated clinic. Parser: `lakehouse_poc.barcode`.

## Manifest
`manifests/tcga_lung_open.tsv` is deterministic for a given GDC release (first N cases per project by submitter_id, rows sorted). Multi-valued fields (cases/samples/aliquots of a multi-case MAF) are `;`-joined, sorted, and restricted to cohort cases. Gene expression is limited to workflow `STAR - Counts`.
