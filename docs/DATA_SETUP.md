# Data setup for the public edition

## Campus data

Campus spreadsheets, measured records, asset registers, derived tables, forecasts and research results are not included. They are not downloaded automatically. The public distribution skips campus import and forecast precomputation. Use a demonstration workspace.

## Jiaxing charging transactions

Mall, Bus Station and Government Agency use the dataset by Zhang, Xu, Chen, Hu, Chen, Hu and Jiang:

*A high-resolution electric vehicle charging transaction dataset with multidimensional features in China*, Scientific Data 12, 643 (2025). [Publication](https://doi.org/10.1038/s41597-025-04982-1) · [Dataset](https://doi.org/10.6084/m9.figshare.28182251).

The original archive is intentionally obtained from the publisher rather than redistributed here. The publisher API did not provide a license value during preparation of this public edition; consult the source's current access and reuse terms.

1. Open the dataset record and download **Dataset.zip** from version 3.
2. Place it, still zipped, at `data/historical/jiaxing_ev_charging/Dataset.zip`.
3. Verify its checksum from the project root:

```bash
cd data/historical/jiaxing_ev_charging
shasum -a 256 Dataset.zip
# Expected: a97a1e13c0ab0b1dc5533266290b7fe557a563c28db3b53afc9f240f4d369181
```

Return to the project root and follow `START_HERE.md`. Do not substitute fabricated records for the published archive.

## Other research sources

- **ACN-Data:** Lee, Li and Low, ACM e-Energy (2019), DOI [10.1145/3307772.3328313](https://doi.org/10.1145/3307772.3328313). [Original dataset and access instructions](https://ev.caltech.edu/dataset).
- **UrbanEV:** Li et al., Scientific Data 12, 523 (2025), DOI [10.1038/s41597-025-04874-4](https://doi.org/10.1038/s41597-025-04874-4). [Original repository, CC0](https://github.com/IntelligentSystemsLab/UrbanEV).
- **Norway residential charging:** Åse Lekang Sørensen (2024), DOI [10.5281/zenodo.12730566](https://doi.org/10.5281/zenodo.12730566). [Original record, CC BY 4.0](https://zenodo.org/records/12730566). The project used an hourly aggregate prepared in SDP I. Original Norway inputs and research runners are not bundled in this minimal distribution.

Bundled non-campus aggregates and research outputs are in `data/research/` and `data/security/`. Attribution and source terms are listed in the root README.
