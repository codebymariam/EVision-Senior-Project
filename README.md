# EVision

### EV charging demand forecasting and decision support

A senior design project at **Khalifa University** combining a SwiftUI iPad application, a FastAPI backend and PostgreSQL. EVision connects demand forecasts to infrastructure scenarios, tariffs, financial comparisons, sustainability estimates and data-integrity checks.

[Watch the walkthrough](docs/EVision_walkthrough.mp4) · [Read the public report](docs/SDP_II_Final_Report_Public.pdf) · [Browse screenshots](docs/screenshots) · [Setup guide](START_HERE.md)

[![EVision Mall workspace](docs/screenshots/Fig_B02_Home.jpg)](docs/EVision_walkthrough.mp4)

## Explore the project

- **Forecasting:** seasonal, machine-learning and hybrid forecasts with uncertainty ranges.
- **Forecast Time Machine:** choose a historical cutoff, forecast using evidence available then, and reveal recorded outcomes.
- **Decisions:** INVEST, MONITOR or ABSTAIN recommendations with evidence and limitations.
- **Infrastructure:** compare a baseline with additional charging posts under stated assumptions.
- **Tariffs and finance:** time-of-use prices, charging revenue and electricity costs.
- **Sustainability:** energy-based CO₂e estimates with an explicit emissions factor.
- **Security:** import validation, source fingerprints, workspace isolation, audit trails and an isolated Security Test Lab.

The demonstration follows the **Mall workspace**. Its virtual operations replay patterns from a published charging-session dataset; they are not live charger telemetry.

## Videos and report

| Material | Link |
|---|---|
| Captioned walkthrough, approximately 3 minutes | [Watch/download MP4](docs/EVision_walkthrough.mp4) |
| Senior Design Project II final report, public edition | [Read PDF](docs/SDP_II_Final_Report_Public.pdf) |
| Application screenshots | [18 screenshots](docs/screenshots) |

The report is a **redacted public edition**. Campus measurements, inventory details, procurement information, student IDs, signatures and internal administrative appendices are omitted. Original page numbering is retained. Its historical verification counts describe the full submission, not the reduced public test suite.

## Run locally

Requirements: macOS, Xcode, Python 3.12 and PostgreSQL. The backend runs on your Mac; build the iPad application with Xcode.

1. Follow [Data setup](docs/DATA_SETUP.md) to obtain the Jiaxing archive directly from its publisher.
2. Follow [START_HERE.md](START_HERE.md) for the installation and database setup.
3. Start the project:

```bash
chmod +x EVision.command
./EVision.command start --local-only
./EVision.command credentials
```

Open `ios/EVIntelligence/EVIntelligence.xcodeproj` in Xcode and run on an iPad simulator. Use Mall, Bus Station, Government Agency or External Research. **Campus datasets are excluded**, and the campus monthly API reports that they are unavailable in this public distribution.

Credentials are generated locally and stored in `.env`. Keep that file private.

## Verification

The iPad simulator build succeeded. After simplifying the project layout, 120 focused runtime checks and 5 subtests passed; one PostgreSQL-specific check was skipped. Test suites, experiment runners and developer tooling are excluded from this minimal distribution. The report's historical verification counts refer to the full project submission.

## Repository layout

| Folder | Contents |
|---|---|
| `app/` | FastAPI services, forecasting, decisions and security |
| `ios/` | SwiftUI iPad application and Xcode project |
| `scripts/`, `simulator/` | Startup helpers and simulated ingestion |
| `data/` | Synthetic examples, research exports and security reference data |
| `docs/` | Public report, videos, screenshots and technical guides |

## Data and limitations

External sources include Jiaxing charging transactions, ACN-Data, UrbanEV and the Norway residential charging dataset. Sources and citations are listed in [Data setup](docs/DATA_SETUP.md), [Data provenance](docs/DATA_PROVENANCE_GUIDE.md) and the attribution below.

Historical charging-session records do not establish live charger availability, verified electrical capacity or future performance. Financial and infrastructure scenarios depend on explicit assumptions. Prospective live-site validation and user studies remain future work.

## Team

Alia Alshamsi · Shahad Alnaqbi · Mariam Alshehhi · Mohammed Al Qarah  
Supervisor: Prof. Ameena Al-Sumaiti

Original team contributions are retained in the application and simulator code. Third-party materials retain their own terms. This repository does not grant a blanket license over university data or third-party work.

## Data attribution

- **Jiaxing:** Yuanshi Zhang, Tongxin Xu, Tao Chen, Qinran Hu, Hongrui Chen, Xukun Hu and Zilv Jiang. *A high-resolution electric vehicle charging transaction dataset with multidimensional features in China* (2025). Dataset DOI: https://doi.org/10.6084/m9.figshare.28182251. The original archive is excluded; obtain it directly from the publisher under its terms.
- **UrbanEV:** Han Li, Haohao Qu, Xiaojun Tan, Linlin You, Rui Zhu and Wenqi Fan. *UrbanEV: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction* (2025). DOI: https://doi.org/10.1038/s41597-025-04874-4. Original repository: https://github.com/IntelligentSystemsLab/UrbanEV. The original repository identifies its license as CC0 1.0 Universal: https://creativecommons.org/publicdomain/zero/1.0/.
- **Norway:** Åse Lekang Sørensen (2024), *Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway*. DOI: https://doi.org/10.5281/zenodo.12730566. Original record: https://zenodo.org/records/12730566. License: Creative Commons Attribution 4.0 International, https://creativecommons.org/licenses/by/4.0/. Project research results were derived from an SDP I transformation; the original Norway input and research runners are not bundled in this minimal distribution.
- **ACN-Data:** Zachary J. Lee, Tongxin Li and Steven H. Low, *ACN-Data: Analysis and Applications of an Open EV Charging Dataset*, ACM e-Energy (2019), DOI: https://doi.org/10.1145/3307772.3328313. Source: https://ev.caltech.edu/dataset. Integration folders contain transformed research aggregates and outputs; the dataset's original access and reuse terms apply.

Python and Swift dependencies are not vendored as part of this release and retain their respective licenses. Citations identify sources; they do not grant rights over unrelated third-party materials.
