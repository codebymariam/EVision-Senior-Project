# EVision

Forecasting and assessment of EV charging infrastructure

A design project completed by a team at Khalifa University, using SwiftUI for an iPad application, a FastAPI backend and a PostgreSQL database. EVision combines EV charging demand forecasts with scenarios for comparing cost, carbon footprint and charging infrastructure options.

[View walkthrough](docs/EVision_walkthrough.mp4) · [Read report](docs/SDP_II_Final_Report_Public.pdf)

## What the app does

- Forecasts demand using seasonal and machine-learning methods, with uncertainty ranges.
- Uses the Forecast Time Machine to forecast from a historical cutoff and compare the forecast with recorded outcomes.
- Recommends Invest, Monitor or Abstain, with reasons and constraints.
- Compares charging infrastructure options, costs and carbon estimates.
- Checks device signatures, handles duplicate readings and keeps separate audit records for each workspace.

Within the Mall workspace, users can run simulations to explore charging demand, cost and carbon footprint. These simulations use historical charging-session patterns. They do not collect live data from charging stations.

## Report

The public copy of the Senior Design Project II report omits student IDs, signature fields, campus records, procurement details and internal administrative appendices. Team names and most technical content remain. Original page numbering is retained, and application screenshots are included in the report.

## Run locally on a Mac

You need Xcode, Python 3.12 and PostgreSQL. The backend runs on your Mac, and the iPad application is built with Xcode.

1. Open Xcode once to finish its setup. Install and start PostgreSQL, for example using Postgres.app.
2. Get **Dataset.zip, version 3**, from the [Jiaxing dataset publisher](https://doi.org/10.6084/m9.figshare.28182251). Consult the publisher's access and reuse terms. From the project folder, create the destination:

   ```bash
   mkdir -p data/historical/jiaxing_ev_charging
   ```

   Put the archive in that folder without unzipping it. To check the file:

   ```bash
   shasum -a 256 data/historical/jiaxing_ev_charging/Dataset.zip
   ```

   The expected SHA-256 is `a97a1e13c0ab0b1dc5533266290b7fe557a563c28db3b53afc9f240f4d369181`.
3. Start the project:

   ```bash
   chmod +x EVision.command
   ./EVision.command start --local-only
   ./EVision.command credentials
   ```

   The launcher installs dependencies, creates missing databases and imports the demonstration data. Credentials are generated locally and stored in `.env`. Do not share this file.
4. Open `ios/EVIntelligence/EVIntelligence.xcodeproj` in Xcode and run it on an iPad simulator. The simulator connects to `http://127.0.0.1:8000`. Use Mall, Bus Station, Government Agency or External Research. Campus datasets are not available in this public version.

Use `./EVision.command status` to check the services and `./EVision.command stop` to stop them.

## Verification

The iPad simulator build succeeded. After the source folders were reorganized, 120 runtime checks and 5 subtests passed; one PostgreSQL-specific check was skipped. Test suites and experiment runners are not included in this minimal version. The report lists the verification results for the full submitted project.

## Files

- `app/`: FastAPI services, forecasting and decision-making modules.
- `ios/`: SwiftUI iPad app, assets and Xcode project.
- `scripts/`, `simulator/` and `config/`: startup helpers, simulated data ingestion and configuration.
- `data/`: runtime inputs, research exports and security reference results.
- `docs/`: walkthrough video and public report.

## Data and limitations

The project uses Jiaxing, ACN-Data, UrbanEV and Norwegian residential charging data. Sources are listed below.

Past charging sessions do not establish current charger availability or verified electrical capacity. The forecasts and charging scenarios depend on stated assumptions. Further work is needed to validate them at live sites and assess usability.

## Team

Alia Alshamsi, Shahad Alnaqbi, Mariam Alshehhi, Mohammed Al Qarah

Supervisor: Prof. Ameena Al-Sumaiti

The team's contributions are retained in the application and simulator code. Other materials have their own terms. This repository does not grant rights to university-owned or third-party materials.

## Data sources

- **Jiaxing:** Yuanshi Zhang, Tongxin Xu, Tao Chen, Qinran Hu, Hongrui Chen, Xukun Hu and Zilv Jiang. *A high-resolution electric vehicle charging transaction dataset with multidimensional features in China* (2025). [Dataset DOI](https://doi.org/10.6084/m9.figshare.28182251). The original archive is obtained from the publisher rather than redistributed here.
- **UrbanEV:** Han Li, Haohao Qu, Xiaojun Tan, Linlin You, Rui Zhu and Wenqi Fan. *UrbanEV: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction* (2025). [Publication](https://doi.org/10.1038/s41597-025-04874-4) · [Repository](https://github.com/IntelligentSystemsLab/UrbanEV). The creators released the project under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/).
- **Norway:** Åse Lekang Sørensen (2024). *Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway*. [Original record and DOI](https://zenodo.org/records/12730566). [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). Some project results use an SDP I transformation of this dataset. The original input and experiment runners are not included here.
- **ACN-Data:** Zachary J. Lee, Tongxin Li and Steven H. Low. *ACN-Data: Analysis and Applications of an Open EV Charging Dataset*, ACM e-Energy (2019). [Publication](https://doi.org/10.1145/3307772.3328313) · [Dataset](https://ev.caltech.edu/dataset). The repository contains transformed research aggregates and outputs; the original dataset's access and reuse terms apply.

Python dependencies are installed from `requirements.txt`. Third-party dependencies retain their own licenses. Citation of a source does not grant additional rights to its materials.
