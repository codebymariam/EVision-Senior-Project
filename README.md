# EVision

EV charging demand forecasting and decision support. A Khalifa University senior design project built with **SwiftUI, FastAPI and PostgreSQL**.

[Watch the demo](docs/EVision_walkthrough.mp4) · [Read the public report](docs/SDP_II_Final_Report_Public.pdf)

EVision combines demand forecasts and uncertainty ranges with infrastructure scenarios, tariffs, finance, CO₂e estimates and data-integrity checks. Its Forecast Time Machine lets users forecast from a historical cutoff and reveal the recorded outcomes. The video demonstrates the Mall workspace; its virtual operations are based on historical sessions, not live charger telemetry.

## Run on your Mac

1. Install **Xcode**, **Python 3.12** and **Postgres.app**. Open Postgres.app and initialize/start its server. Open Xcode once and finish its initial setup.
2. Download **Dataset.zip, version 3**, directly from the [Jiaxing dataset publisher](https://doi.org/10.6084/m9.figshare.28182251). Consult its access and reuse terms. From the project folder, create the destination:

   ```bash
   mkdir -p data/historical/jiaxing_ev_charging
   ```

   Put the archive there without unzipping it. Verify it:

   ```bash
   shasum -a 256 data/historical/jiaxing_ev_charging/Dataset.zip
   ```

   Expected SHA-256: `a97a1e13c0ab0b1dc5533266290b7fe557a563c28db3b53afc9f240f4d369181`.
3. Start EVision:

   ```bash
   chmod +x EVision.command
   ./EVision.command start --local-only
   ./EVision.command credentials
   ```

   The launcher installs dependencies, creates missing databases and imports the demonstration data. It generates local login credentials in `.env`; keep that file private.
4. Open `ios/EVIntelligence/EVIntelligence.xcodeproj` in Xcode, select an iPad simulator and press **Run**. Use Mall, Bus Station, Government Agency or External Research. The simulator connects to `http://127.0.0.1:8000`.

Use `./EVision.command stop` to stop the services and `./EVision.command status` to inspect them. For a physical iPad, run without `--local-only`, put the iPad and Mac on the same trusted network, configure your Xcode signing team, and enter the printed iPad server URL in the app.

Optional Smappee monitoring is disabled by default. Its configuration template is `config/smappee.example.json`; credential variables are documented in `.env.example`. `scripts/smappee_setup.py` can inspect authorized service locations after credentials are configured. Only enable monitoring after confirming circuit mappings and coverage; keep real credentials and configuration out of Git.

## Source layout

- `app/`: backend, forecasts, decisions and security.
- `ios/`: iPad source and required app assets.
- `data/`: runtime inputs, research exports and security reference results.
- `scripts/`, `simulator/`, `config/`: startup helpers and runtime configuration.
- `docs/`: demo video and public report, including screenshots.

## Public edition and limitations

Campus records and measured campus research outputs are excluded. Public mode is configured in `app/distribution.py`; the campus monthly API reports unavailable. The public report omits student IDs, signature fields, campus inventory/procurement details and internal administrative appendices. Original page numbering is retained.

Historical records and simulated operations do not establish live availability, verified electrical capacity or future performance. Scenarios depend on stated assumptions; live-site validation and user studies remain future work. The original dataset archive is obtained from the publisher rather than redistributed here.

After the previous layout simplification, 120 focused runtime checks and 5 subtests passed, and the iPad simulator build succeeded. Test suites and developer tooling are excluded. The report's historical verification counts refer to the full submission.

## Team

Alia Alshamsi · Shahad Alnaqbi · Mariam Alshehhi · Mohammed Al Qarah

Supervisor: Prof. Ameena Al-Sumaiti. Original contributions remain in the source. Third-party materials retain their own terms; no blanket license over university data or third-party work is granted.

## Data attribution

- **Jiaxing:** Yuanshi Zhang, Tongxin Xu, Tao Chen, Qinran Hu, Hongrui Chen, Xukun Hu and Zilv Jiang. *A high-resolution electric vehicle charging transaction dataset with multidimensional features in China* (2025). Dataset DOI: https://doi.org/10.6084/m9.figshare.28182251. The original archive is excluded; obtain it directly from the publisher under its terms.
- **UrbanEV:** Han Li, Haohao Qu, Xiaojun Tan, Linlin You, Rui Zhu and Wenqi Fan. *UrbanEV: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction* (2025). DOI: https://doi.org/10.1038/s41597-025-04874-4. Original repository: https://github.com/IntelligentSystemsLab/UrbanEV. The original repository identifies its license as CC0 1.0 Universal: https://creativecommons.org/publicdomain/zero/1.0/.
- **Norway:** Åse Lekang Sørensen (2024), *Electric vehicle charging dataset with 35,000 charging sessions from 12 residential locations in Norway*. DOI: https://doi.org/10.5281/zenodo.12730566. Original record: https://zenodo.org/records/12730566. License: Creative Commons Attribution 4.0 International, https://creativecommons.org/licenses/by/4.0/. Project research results were derived from an SDP I transformation; the original Norway input and research runners are not bundled in this minimal distribution.
- **ACN-Data:** Zachary J. Lee, Tongxin Li and Steven H. Low, *ACN-Data: Analysis and Applications of an Open EV Charging Dataset*, ACM e-Energy (2019), DOI: https://doi.org/10.1145/3307772.3328313. Source: https://ev.caltech.edu/dataset. Integration folders contain transformed research aggregates and outputs; the dataset's original access and reuse terms apply.

Python and Swift dependencies are not vendored as part of this release and retain their respective licenses. Citations identify sources; they do not grant rights over unrelated third-party materials.
