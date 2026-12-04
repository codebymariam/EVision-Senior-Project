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
| Walkthrough without captions | [Watch/download MP4](docs/EVision_walkthrough_no_text.mp4) |
| Senior Design Project II final report, public edition | [Read PDF](docs/SDP_II_Final_Report_Public.pdf) |
| Application screenshots | [18 screenshots](docs/screenshots) |
| Walkthrough description | [Appendix A](docs/APPENDIX_A_WALKTHROUGH.md) |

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

## Tests

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The suite isolates test databases. PostgreSQL integration tests are skipped by default. Tests that depend on private campus records are excluded; do not compare this suite's count with the full submission's 537-test result. See [public verification](docs/PUBLIC_VERIFICATION.md).

## Repository layout

| Folder | Contents |
|---|---|
| `app/` | FastAPI services, forecasting, decisions and security |
| `ios/` | SwiftUI iPad application and Xcode project |
| `tests/` | Publicly distributable automated tests |
| `scripts/`, `simulator/`, `contracts/` | Setup helpers, simulated ingestion and integration contracts |
| `research/` | Research methods and non-campus experiments |
| `integrations/`, `contrib/` | Team integration code and supporting work |
| `data/demo_synthetic/` | Synthetic demonstration inputs |
| `docs/` | Public report, videos, screenshots and technical guides |

## Data and limitations

External sources include Jiaxing charging transactions, ACN-Data, UrbanEV and the Norway residential charging dataset. Sources and citations are listed in [Data setup](docs/DATA_SETUP.md), [Data provenance](docs/DATA_PROVENANCE_GUIDE.md) and [Third-party notices](THIRD_PARTY_NOTICES.md).

Historical charging-session records do not establish live charger availability, verified electrical capacity or future performance. Financial and infrastructure scenarios depend on explicit assumptions. Prospective live-site validation and user studies remain future work.

## Team

Alia Alshamsi · Shahad Alnaqbi · Mariam Alshehhi · Mohammed Al Qarah  
Supervisor: Prof. Ameena Al-Sumaiti

Original contribution attribution is retained in the integration and contributor folders. Third-party materials retain their own terms. This repository does not grant a blanket license over university data or third-party work.
