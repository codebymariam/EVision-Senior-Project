# EVision v21.0 — Data provenance guide

> Public distribution note: this guide describes the full project architecture. KU source records, campus inventory and all campus-derived measurements/results have been removed. The Jiaxing archive must be obtained directly from its publisher; see [Data setup](DATA_SETUP.md).

## 1. Classifications (shown next to every value)

| Label | Meaning | Examples |
|---|---|---|
| HISTORICAL MEASURED | A metered value recorded by the organisation | KU monthly meter energy |
| HISTORICAL RECORDED SESSION | A charging transaction recorded in the source dataset | Mall / Bus Station / Government Agency sessions, recorded CNY payments |
| HISTORICAL ACTUAL | A recorded value revealed during replay / used to score a forecast | replay series, backtest actuals |
| DERIVED HISTORICAL | Computed from recorded records | daily energy, occupancy, arrivals matrix, monthly totals |
| ESTIMATED | Inferred where the source has no direct value | hourly energy of a session (spread over its duration), multi-period tariff revenue |
| FORECAST | Issued by a model at an origin for a target period | +1/+7/+14 d, +1/+3/+6 mo |
| HISTORICAL REPLAY — NOT LIVE | Recorded evidence shown chronologically by the replay clock | Activity › Replay, Home in replay mode |
| SIMULATED | Hypothetical, generated from historical patterns | future simulation, infrastructure scenarios |
| FINANCIAL SCENARIO | Revenue under a configured tariff | tariff preview, comparison, simulated revenue |
| SECURITY TEST | Isolated Security Test Lab data | lab packets, lab quarantine, lab forecast inputs |
| RESEARCH | Research dataset, not an operating site | ACN Caltech aggregate, UrbanEV |

Rules enforced in code and tests:
* Simulated values are never called measured (tested: `FutureSimulation.*`).
* Reconstructed hourly energy is always ESTIMATED.
* The historical session records were **not** HMAC-signed when collected; the Security Center says "Not per reading — the
  historical session records carry no device signatures" and only TEST packets are signed (tested:
  `SecurityTestLabs.test_unsigned_history_is_never_labelled_authenticated`).
* Security test packets are labelled SECURITY TEST / synthetic / replay-derived TEST copy.

## 2. Sources and citations

| Workspace | Source | Citation (documentation only — the app shows journal and DOIs, no personal names) |
|---|---|---|
| Mall, Bus Station, Government Agency | `Dataset.zip` (Jiaxing, China), SHA-256 `a97a1e13…9181` | Zhang Y., Xu T., Chen T., Hu Q., Chen H., Hu X., Jiang Z. *A high-resolution electric vehicle charging transaction dataset with multidimensional features in China*. *Scientific Data* 12, 643 (2025). Data collected in Jiaxing, China. DOI 10.1038/s41597-025-04982-1; data DOI 10.6084/m9.figshare.28182251 |
| Khalifa University | KU monthly meter records and charger asset registers (Main / SAN Campus), imported earlier into `evision_ku` | KU facilities data supplied for the senior project (unchanged since v18.x) |
| External Research | ACN-Data (Caltech site, US) hourly aggregate; UrbanEV; the virtual charging site (simulated) | ACN-Data: Z. J. Lee, T. Li, S. H. Low, *ACN-Data: Analysis and Applications of an Open EV Charging Dataset*, ACM e-Energy 2019, DOI 10.1145/3307772.3328313; dataset at https://ev.caltech.edu/dataset. UrbanEV: H. Li et al., *UrbanEV: An open benchmark dataset for urban electric vehicle charging demand prediction*, *Scientific Data* 12, art. 523 (2025), DOI 10.1038/s41597-025-04874-4. The virtual site is simulated and has no external source. |
| Research studies (KU transfer, security detection) | Norway residential charging sessions, aggregated to hourly demand (`research/ku_transfer/inputs/Norway_Hourly_Demand_corrected.csv`); ACN-Data and UrbanEV as above | Å. L. Sørensen, *Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway*, Zenodo (2024), DOI 10.5281/zenodo.12730566. The "corrected" hourly files come from the SDP I data preparation. This package does not describe those corrections; the report's method section must. KU exclusions are listed in `research/ku_transfer/derived/data_manifest.json`. |

Origin verification for the 🇨🇳 label: the publication states the data were collected in Jiaxing, Zhejiang; the file's district
names (Tongxiang, Xiuzhou, Nanhu) are districts of Jiaxing. Time zone is not stated in the files: timestamps are stored as
recorded; Jiaxing uses UTC+8 (documented, not applied).

## 3. Provenance chain for a historical session

`Dataset.zip` (SHA-256 checked) → line *n* of `Charging_Data.csv` → `hist_sessions.source_line = n`,
`source_row_sha256 = SHA-256(raw line)` → every derived value (daily energy, forecast inputs) → forecast input fingerprint
(`plat_forecasts.input_sha256`). The Security Center re-verifies (a) all stored rows against their source fingerprints
(evidence verification, at start-up and in Research & Validation) and (b) the latest operational forecast's input fingerprint
("Verify again" in Forecast Integrity, audited).

## 4. Data-source indicator and panel

Header / Home: a button such as "Mall · 🇨🇳 China · Historical Recorded Session" opens **Data Source Information**: name, flag,
country, coverage, classification, granularity, currency, source description, dataset name, publisher (journal), DOIs, origin
evidence, time-zone note, posts, record count, import report (archive SHA-256, importer version, rejected / duplicates /
flagged, flag rule) and the list of limitations.

## 5. Personal names

No team member's name appears on any screen or in any UI-generated report or API response used by the app (tested:
`ExecutiveHome.test_no_personal_names_in_ui_responses`; live scan in `tests/v21_live_check.py`). Attribution of original
contributions is preserved in the archived technical documentation (`contrib/mohammed_cybersecurity/`, `integrations/team1/`).
