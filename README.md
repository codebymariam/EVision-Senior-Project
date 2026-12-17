<p align="center">
  <img src="docs/evision-logo.png" width="110" alt="EVision logo">
</p>

<h1 align="center">EVision</h1>

<p align="center">
  <b>Forecasting and assessment of EV charging infrastructure</b><br>
  Senior Design Project · Khalifa University
</p>

<p align="center">
  <a href="docs/EVision_walkthrough.mp4"><b>▶ Watch the walkthrough</b></a> &nbsp;·&nbsp;
  <a href="docs/SDP_II_Final_Report_Public.pdf"><b>Read the report</b></a>
</p>

EVision is an iPad app, built with SwiftUI, that runs on a FastAPI backend with a PostgreSQL database. It combines EV charging demand forecasts with scenarios for comparing cost, carbon footprint and charging infrastructure options.

| | |
|---|---|
| ![Activity: sessions, energy and usage per charging post](docs/screenshots/activity.jpg) | ![Forecast Time Machine: forecast from a past date, then reveal what happened](docs/screenshots/forecast-time-machine.jpg) |
| ![Decisions: recommendations with evidence and trade-offs](docs/screenshots/decisions.jpg) | ![Tariffs and Finance: time-of-use prices, revenue and cost](docs/screenshots/finance.jpg) |

## What the app does

- Forecasts demand using seasonal and machine-learning methods, with uncertainty ranges.
- Uses the Forecast Time Machine to forecast from a historical cutoff and compare the forecast with recorded outcomes.
- Recommends Invest, Monitor or Abstain, with reasons and constraints.
- Compares charging infrastructure options, costs and carbon estimates.
- Checks device signatures, handles duplicate readings and keeps separate audit records for each workspace.

Within the Mall workspace, users can run simulations to explore charging demand, cost and carbon footprint. These simulations use historical charging-session patterns. They do not collect live data from charging stations.

## Built with

- **iPad app:** Swift and SwiftUI
- **Backend:** Python 3.12 and FastAPI
- **Database:** PostgreSQL
- **Forecasting:** seasonal baseline, machine-learning and hybrid models, with P10–P90 ranges

## Verification

The iPad simulator build succeeded. 120 runtime checks and 5 subtests passed; one PostgreSQL-specific check was skipped. The report lists the verification results for the full submitted project.

## Source code

The source code is not published in this repository. It is kept in a private repository, and evaluators can request access from the team.

## Report

The public copy of the Senior Design Project II report omits student IDs, signature fields, campus records, procurement details and internal administrative appendices. Team names and most technical content remain. Original page numbering is retained, and application screenshots are included in the report.

## Data and limitations

The project uses Jiaxing, ACN-Data, UrbanEV and Norwegian residential charging data. Sources are listed below.

Past charging sessions do not establish current charger availability or verified electrical capacity. The forecasts and charging scenarios depend on stated assumptions. Further work is needed to validate them at live sites and assess usability.

## Team

Alia Alshamsi, Shahad Alnaqbi, Mariam Alshehhi, Mohammed Al Qarah

Supervisor: Prof. Ameena Al-Sumaiti

## Data sources

- **Jiaxing:** Yuanshi Zhang, Tongxin Xu, Tao Chen, Qinran Hu, Hongrui Chen, Xukun Hu and Zilv Jiang. *A high-resolution electric vehicle charging transaction dataset with multidimensional features in China* (2025). [Dataset DOI](https://doi.org/10.6084/m9.figshare.28182251).
- **UrbanEV:** Han Li, Haohao Qu, Xiaojun Tan, Linlin You, Rui Zhu and Wenqi Fan. *UrbanEV: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction* (2025). [Publication](https://doi.org/10.1038/s41597-025-04874-4) · [Repository](https://github.com/IntelligentSystemsLab/UrbanEV). The creators released the project under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/).
- **Norway:** Åse Lekang Sørensen (2024). *Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway*. [Original record and DOI](https://zenodo.org/records/12730566). [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). Some project results use an SDP I transformation of this dataset.
- **ACN-Data:** Zachary J. Lee, Tongxin Li and Steven H. Low. *ACN-Data: Analysis and Applications of an Open EV Charging Dataset*, ACM e-Energy (2019). [Publication](https://doi.org/10.1145/3307772.3328313) · [Dataset](https://ev.caltech.edu/dataset).

Each dataset keeps its own access and reuse terms. Citing a source does not grant additional rights to its materials.

## Copyright

© 2026 the EVision team. All rights reserved.

This repository is published so the project can be viewed and evaluated. No permission is granted to copy, modify, distribute or sell any part of it. See [LICENSE](LICENSE). This repository does not grant rights to university-owned or third-party materials.
