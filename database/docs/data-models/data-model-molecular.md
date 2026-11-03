# Data model: Molecular

This proposed logical model links material inputs to separate mutation and expression results; it is not an implemented schema.

```mermaid
erDiagram
    SOURCE_FILE ||..o{ ASSAY : contributes
    ASSAY ||--|{ ASSAY_INPUT : uses
    ALIQUOT ||--o{ ASSAY_INPUT : supplies
    ASSAY ||..o{ MUTATION_OBSERVATION : reports
    ASSAY ||--o{ GENE_EXPRESSION : reports
    ASSAY ||--o{ RNA_SUMMARY : reports

    SOURCE_FILE {
        string source_file_id PK
        string file_name
        string gdc_data_release
    }
    ASSAY {
        string assay_id PK
        string source_file_id FK
        string workflow_type
        string genome_build
        string gene_model
    }
    ALIQUOT {
        string aliquot_id PK
        string source_uuid
        string source_barcode
    }
    ASSAY_INPUT {
        string assay_id PK, FK
        string aliquot_id PK, FK
        string role PK
        string association_source
    }
    MUTATION_OBSERVATION {
        string mutation_record_id PK
        string assay_id FK
        string chromosome
        int start_position
        int end_position
        string reference_allele
        string tumor_seq_allele2
    }
    GENE_EXPRESSION {
        string assay_id PK, FK
        string gene_id_versioned PK
        string gene_name
        int unstranded_counts
        decimal tpm_unstranded
        decimal fpkm_unstranded
    }
    RNA_SUMMARY {
        string assay_id PK, FK
        string summary_name PK
        int unstranded_counts
        int stranded_first_counts
        int stranded_second_counts
    }
```

PK/FK marks logical keys, not enforced Delta constraints; `||` means one, `o{` zero or many, `|{` one or many.
Multiple PK fields form a compound key; non-key source attributes may be null.
`ALIQUOT` is the same entity as in [biospecimen](data-model-biospecimen.md), shown with fewer fields.
The [shared identity/time/revision/provenance contract](../overview.md#shared-identity-time-revision-and-provenance-contract) applies without changing assay-input roles or source mappings. Patient linkage does not prove that a particular imaged nodule was sampled or genetically characterized.

## Source mapping

The [GDC manifest](../../manifests/tcga_lung_multimodal_open.tsv) pins masked MAF and STAR augmented-count files.
The diagram shows key fields; retain other source columns in raw files and source-linked attributes.

| Record | Source mapping |
|---|---|
| Source file | Manifest `file_id`, `file_name`, `gdc_data_release`; `case_id`, `case_submitter_id`, `sample_submitter_id`, `aliquot_submitter_id` help verify associations. |
| Assay context | Manifest `workflow_type`; MAF `NCBI_Build` (GRCh38 here); STAR `# gene-model: GENCODE v36`. Genome build and gene annotation are distinct. |
| Assay input | MAF `Tumor_Sample_Barcode`, `Tumor_Sample_UUID`, `Matched_Norm_Sample_Barcode`, `Matched_Norm_Sample_UUID`, `case_id`; verify tumour/normal roles against GDC and biospecimen metadata. RNA gene rows contain no patient ID. |
| Mutation observation | `Chromosome`, `Start_Position`, `End_Position`, `Reference_Allele`, `Tumor_Seq_Allele2` -> displayed variant fields; also retain `Tumor_Seq_Allele1`, `Hugo_Symbol`, `Variant_Classification`, `GDC_FILTER` and source row identity. |
| Gene expression | `gene_id`, `gene_name`, `unstranded`, `tpm_unstranded`, `fpkm_unstranded` -> displayed fields; also retain `gene_type`, `stranded_first`, `stranded_second`, `fpkm_uq_unstranded`. |
| RNA summary | `gene_id` values `N_unmapped`, `N_multimapping`, `N_noFeature`, `N_ambiguous` identify summary rows; counts come from `unstranded`, `stranded_first`, `stranded_second`, not normalized columns. |

## Interpretation

- **Grain:** `ASSAY` is a proposed result scope within a source file, not a claim about physical assay count. A multi-case file may contribute several scopes; verify input grouping before assigning IDs. `ASSAY_INPUT` requires `(assay_id, aliquot_id, role)` plus association evidence; roles distinguish tumour, matched normal or RNA input. Keep unresolved links explicit rather than inventing an aliquot.
- **Linkage:** never pair independently sorted semicolon-separated manifest identifiers positionally. Verify file/case/material associations with source/API metadata and the biospecimen hierarchy; do not assign an entire multi-case file to one participant.
- **Expression:** `(assay_id, gene_id_versioned)` is a candidate key after duplicate checks. Keep full versioned IDs such as `ENSG00000000003.15`; `N_*` rows are not genes. Raw counts, strand-specific counts, TPM, FPKM and FPKM-UQ are distinct measures, not substitutes.
- **Meaning:** preserve workflow, genome build, gene-model version, filters and source row identity. Missing mutations do not prove wild type; MAF annotations are not automatic clinical interpretations. Any derived snapshot summary remains separate from [survival labels](data-model-clinical.md).

Related: [source formats](../data-sources.md).
