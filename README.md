<p align="center">
  <img src="docs/evision-logo.png" width="110" alt="EVision logo">
</p>

<h1 align="center">EVision</h1>

<p align="center">
  <b>Forecasting and assessment of EV charging infrastructure</b><br>
  Senior Design Project · Khalifa University
</p>

<p align="center">
  <img src="https://img.shields.io/badge/iPad_app-SwiftUI-0D96F6?logo=swift&logoColor=white" alt="iPad app built with SwiftUI">
  <img src="https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI backend">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/Database-PostgreSQL-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL database">
</p>

<p align="center">
  <a href="docs/SDP_II_Final_Report_Public.pdf"><b>📄 Read the report</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/codebymariam/EVision-Senior-Project/raw/main/docs/EVision_walkthrough.mp4"><b>🎬 Download the walkthrough video</b></a> (MP4, 3 min)
</p>

EVision is an iPad app that helps decide whether and how to invest in EV charging infrastructure. It combines charging-demand forecasts with scenarios for comparing cost, carbon footprint and charging infrastructure options. The app is built with SwiftUI and runs on a FastAPI backend with a PostgreSQL database.

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/screenshots/activity.jpg" alt="Activity screen"></td>
<td width="50%"><img src="docs/screenshots/forecast-time-machine.jpg" alt="Forecast Time Machine screen"></td>
</tr>
<tr>
<td align="center"><b>Activity</b><br>Sessions, energy and usage for each charging post</td>
<td align="center"><b>Forecast Time Machine</b><br>Forecast from a past date, then compare with what happened</td>
</tr>
<tr>
<td><img src="docs/screenshots/decisions.jpg" alt="Decisions screen"></td>
<td><img src="docs/screenshots/infrastructure.jpg" alt="Infrastructure screen"></td>
</tr>
<tr>
<td align="center"><b>Decisions</b><br>Invest, Monitor or Abstain, with the evidence behind it</td>
<td align="center"><b>Infrastructure</b><br>Utilisation for each post, plus what-if expansion planning</td>
</tr>
<tr>
<td><img src="docs/screenshots/finance.jpg" alt="Finance screen"></td>
<td><img src="docs/screenshots/security-center.jpg" alt="Security Center screen"></td>
</tr>
<tr>
<td align="center"><b>Tariffs and Finance</b><br>Time-of-use prices, revenue and cost</td>
<td align="center"><b>Security Center</b><br>Signature checks, duplicate rejection and audit records</td>
</tr>
</table>

## What the app does

| Feature | What it does |
|---|---|
| **Demand forecasting** | Forecasts charging demand with seasonal, machine-learning and hybrid models, with uncertainty ranges. |
| **Forecast Time Machine** | Forecasts from a historical cutoff, then compares the forecast with the recorded outcome. |
| **Decisions** | Recommends Invest, Monitor or Abstain, with reasons and constraints. |
| **Infrastructure and cost** | Compares charging infrastructure options, costs and carbon estimates. |
| **Security** | Checks device signatures, handles duplicate readings and keeps separate audit records for each workspace. |
| **Workspaces** | Mall, Bus Station, Government Agency and External Research. Each workspace has its own account and sees only its own data. |

In the Mall workspace, users can run simulations to explore charging demand, cost and carbon footprint. These simulations replay historical charging-session patterns. They do not collect live data from charging stations.

## Results

The iPad simulator build succeeded, and 120 runtime checks and 5 subtests passed. One PostgreSQL-specific check was skipped. The [report](docs/SDP_II_Final_Report_Public.pdf) lists the verification results for the full submitted project.

> [!NOTE]
> **The source code is not published in this repository.** It is kept in a private repository, and evaluators can request access from the team.

## About the report

This public copy of the Senior Design Project II report leaves out student IDs, signature fields, campus records, procurement details and internal administrative appendices. Team names and most of the technical content remain. The original page numbers are kept, and the report includes screenshots of the app.

## Limitations

- Past charging sessions don't show current charger availability or verified electrical capacity.
- The forecasts and charging scenarios depend on stated assumptions.
- They still need to be validated at live sites, and usability still needs to be assessed.

## Team

| Team | Supervisor |
|---|---|
| Alia Alshamsi · Shahad Alnaqbi · Mariam Alshehhi · Mohammed Al Qarah | Prof. Ameena Al-Sumaiti |

## Data sources

The project uses four EV charging datasets: Jiaxing, ACN-Data, UrbanEV and Norwegian residential charging data.

<details>
<summary><b>Full citations</b></summary>

- **Jiaxing:** Yuanshi Zhang, Tongxin Xu, Tao Chen, Qinran Hu, Hongrui Chen, Xukun Hu and Zilv Jiang. *A high-resolution electric vehicle charging transaction dataset with multidimensional features in China* (2025). [Dataset DOI](https://doi.org/10.6084/m9.figshare.28182251).
- **UrbanEV:** Han Li, Haohao Qu, Xiaojun Tan, Linlin You, Rui Zhu and Wenqi Fan. *UrbanEV: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction* (2025). [Publication](https://doi.org/10.1038/s41597-025-04874-4) · [Repository](https://github.com/IntelligentSystemsLab/UrbanEV). The creators released the project under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/).
- **Norway:** Åse Lekang Sørensen (2024). *Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway*. [Original record and DOI](https://zenodo.org/records/12730566). [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). Some project results use an SDP I transformation of this dataset.
- **ACN-Data:** Zachary J. Lee, Tongxin Li and Steven H. Low. *ACN-Data: Analysis and Applications of an Open EV Charging Dataset*, ACM e-Energy (2019). [Publication](https://doi.org/10.1145/3307772.3328313) · [Dataset](https://ev.caltech.edu/dataset).

Each dataset keeps its own access and reuse terms. Citing a source does not grant additional rights to its materials.

</details>

## Copyright

© 2026 the EVision team. All rights reserved.

This repository is published so the project can be viewed and evaluated. No permission is granted to copy, modify, distribute or sell any part of it. See [LICENSE](LICENSE). This repository does not grant rights to university-owned or third-party materials.
