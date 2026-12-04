> **v21.4 note:** the global data-mode dropdown described in older sections of this document has been retired. Virtual operations open automatically. Historical records, replay, forecasting, what-if analysis and cybersecurity are accessed through their relevant dedicated modules; see `CHANGELOG_v21.4.md` and `TESTING_v21.4.md`.

# EVision v21.1 — Virtual Operations guide

v21.1 keeps the v21.0 interface and adds a continuously running **virtual charging site** to every workspace. It is the
default view after sign-in: no Start button and no date to choose. Historical Data, Historical Replay, Future Simulation and
the Security Test Lab view are still one tap away in the view menu at the top of every screen.

> Virtual operations are driven by each workspace's own recorded evidence. They are **not** live charger telemetry, not
> historical records and not security events. The header says so once ("Virtual Operations · Based on historical data"); tap
> it for the full source, pricing and assumptions.

## 1. What runs

| Workspace | Chargers | What drives arrivals and sessions | Pricing by default |
|---|---|---|---|
| Mall | real posts **21–28** | recorded session starts per post and hour of the week (last 365 recorded days); each session copies the energy, duration and end cause of a recorded session of the same post and 4-hour block | recorded pricing of the copied session (no tariff active) |
| Bus Station | real posts **53–60** | same, from Bus Station records | recorded pricing |
| Government Agency | real posts **61–68** | same, from Government Agency records | recorded pricing |
| Khalifa University | Campus inputs are excluded from the public distribution. | Use a demo workspace; this public package does not reproduce campus operations. |
| External Research | eight virtual 22 kW chargers R-01…R-08 (research profile RESEARCH_SCENARIO_8x22KW) | ACN Caltech hour-of-week energy profile, scaled to the ACN mean daily energy | none until a tariff is activated |

Real charger ratings are never invented: the Jiaxing workspaces show ratings as unknown; KU shows the inventory's listed kW;
External Research's 22 kW is a stated configuration.

## 2. How it works (backend, `app/platform/operations.py`)

* **One persistent state per workspace** (`plat_ops_state`): virtual clock, status, speed, generation, seed. All screens read
  it — Home, Activity, Insights, Forecasting, Infrastructure, Decisions, Finance, Sustainability, Alerts.
* **Advances with real time while EVision is in use**: default one virtual hour every 30 real seconds (5 s, 15 s, 30 s, 60 s,
  5 min or real time — Data Source sheet / Activity). The site is advanced on every read; at most 10 real minutes are caught up
  per read, so a closed laptop does not fast-forward days. A new site opens with the previous 6 virtual hours already run
  (sessions in progress at sign-in). The virtual clock starts at the local time of the computer running EVision.
* **Session lifecycle**: arrival → starts on its post (or any free charger) → energy delivered evenly over its duration →
  completes and is charged → charger becomes available. An arrival that finds every charger busy is recorded as *not served*.
  Abnormal endings appear only where the copied recorded session ended abnormally (end cause shown) — never invented faults.
* **Deterministic and duplicate-free**: the arrivals of virtual hour H come from `default_rng([seed, generation, H])`;
  processing is chronological, so results do not depend on how often clients poll. A unique key
  `(workspace, generation, session_key)` and a per-workspace lock + `SELECT … FOR UPDATE` mean concurrent clients cannot create
  duplicates; there is no background job to duplicate. `GET /operations/verify` regenerates recent sessions and compares.
* **Restart-safe**: state lives in PostgreSQL; after a restart the clock resumes where it was.
* **Tariffs**: a session is priced with the tariff **active when it started** (FREE → 0; FIXED exact; HOURLY / WEEKLY / TOU via
  the documented minute-by-minute ESTIMATE). Activating a new tariff changes later sessions only. Without a tariff, Jiaxing
  sessions use the recorded pricing of the session they copy. Recorded historical payments are never touched.
* **Electricity cost** only when a procurement cost per kWh is configured in Settings (then cost and net operating
  contribution appear). The source's "electricity charge" fields are customer billing items, not procurement cost.
* **Forecasts** (`plat_ops_forecasts`): at every virtual hour boundary, +1 h / +6 h / +24 h hourly-energy forecasts — the site's
  own hour-of-week P10/P50/P90 × the recent level ratio of the last 24 virtual hours (clipped 0.7–1.4). When a target hour has
  passed, its actual is filled in; Forecasting shows MAE, WAPE, bias (actual − forecast, the same sign as everywhere else in EVision) and P10–P90 coverage per horizon. These are scored
  against virtual outcomes and are labelled as such — historical validation stays under Historical Data › Forecasting.
* **Alerts** (computed from the state): demand above the forecast range, forecast range missed often, chargers almost fully
  occupied, a continuously occupied charger, arrivals not served, unusual share of abnormal endings (vs the recorded share),
  charging below electricity cost, electricity cost not configured, no tariff configured. The "data end 2021" notice stays in
  Historical Data; real security incidents stay in the Security Center.
* **Decisions** in Virtual Operations are **operational recommendations** (guide drivers to a less used charger, expect a
  busier period, arrivals not served → test with an Infrastructure scenario, consider a time-of-use tariff scenario). The action
  stays MONITOR; investment decisions remain under Historical Data (MONITOR / ABSTAIN) — virtual results never justify
  building chargers.
* **"Since your last visit"** receives one VIRTUAL_DAY summary per completed virtual day (sessions, kWh, revenue) plus the
  start / reset of the virtual site.

## 3. What each screen shows in Virtual Operations (same v21.0 layouts)

| Screen | Content |
|---|---|
| Home | the same executive summary, five KPIs — **Active Sessions, Energy Delivered, Charging Revenue, Charger Occupancy, Forecast Demand** — Decision Center, critical alerts, since-last-visit, hourly energy chart with the +1/+6/+24 h forecasts, and a compact **Active sessions** strip (one chip per charger) that opens Activity. Refreshes about every 6 s. |
| Activity | tiles (active, available, energy, revenue, completed / not served), a card per charger (status, session id, start, elapsed, progress, energy, charge so far, expected end; last abnormal ending), recently completed sessions, pause / speed controls. Refreshes every 3 s. |
| Finance | Today / 7 days / 30 days: charging revenue (+ accruing), energy, electricity cost, net operating contribution, service charges, revenue per session / kWh / charger, revenue-and-cost trend, revenue by charger, tariff effects, free vs paid, session charges; links to Tariff Management and to the recorded historical finance. |
| Forecasting | last 48 virtual hours with forecasts, the forecast table and forecast-versus-outcome scores. |
| Insights · Infrastructure · Sustainability · Alerts · Decisions | arrivals vs expected, occupancy, session statistics, end causes; chargers with status and 24 h use; daily CO₂e of energy delivered with the configured factor (no avoided emissions claimed); virtual alerts; operational recommendations. |

Labels: within Virtual Operations normal metric names are used; the evidence label appears only where it differs from the view
(e.g. a FORECAST value). Charts keep distinct legends (Energy delivered vs Forecast). "Backend connected" (server reachable) and
"Virtual site running · 3/8 charging" (virtual status) are separate pills.

## 4. Storage and isolation

`plat_ops_state`, `plat_ops_sessions`, `plat_ops_forecasts` in `evision_platform`, every row scoped by workspace (created
additively at start-up). History databases, `evision_ku` and `evision_security` are not written. Security Test Labs remain
manual; virtual operations never create security events or change security counters (tested).

## 5. API

| Method | Path | |
|---|---|---|
| GET | `/api/v1/platform/operations` | state now (starts / resumes the site) |
| POST | `/api/v1/platform/operations/control` | `{"action": "pause" | "resume" | "speed" | "reset", "seconds_per_hour": 30}` |
| GET | `/api/v1/platform/operations/sessions?limit=` | active + recently completed sessions |
| GET | `/api/v1/platform/operations/verify` | reproducibility check |
| GET | `/api/v1/platform/{home,insights,forecast,infrastructure,decisions,alerts,finance,sustainability}?mode=operations` | module payloads (`finance` also `period=day|week|month`) |

## 6. Tests (executed)

`tests/test_v21_1_operations.py` (11): automatic start with each workspace's own chargers and a 6-hour pre-roll; sessions start,
progress and finish, and Home / Finance / Insights / Decisions agree with the state; repeated reads and six concurrent clients
create no duplicates; tariff change applies to later sessions only (exact charges checked); KU free and electricity cost
separate; hourly forecasts issued and scored; restart resumes without fast-forwarding idle time; engine result independent of
polling pattern; pause / resume / speed; isolation (no shared sessions, history / KU / security unchanged); since-last-visit
VIRTUAL_DAY entries, virtual alerts without the 2021 data warning, MONITOR with safeguards. Live: `tests/v21_live_check.py`
(clock advances between reads, KPI names, never presented as telemetry, forecasts, reproducibility — all five workspaces).


## China reference electricity expense (v21.1 tariff fix)

For Mall, Bus Station and Government Agency the Finance dashboard uses the imported `Time-of-use_Price.csv` schedule
(7 CNY/kWh periods) as an **estimated electricity expense** whenever no flat operator assumption is set. Energy is
allocated uniformly over each session's duration, with the relevant hourly rates and midnight crossings applied.
The virtual clock is an illustrative local operating time, not evidence of actual 2026 Chinese site operations.
The estimate is not an actual utility bill or a validated wholesale tariff. A flat rate entered in Settings overrides
the reference; an explicit Settings action can restore it. Costs for existing virtual sessions are recomputed at
Finance view time, so previously completed sessions with null stored costs are included without rewriting their
original data or their customer revenue. KU and External Research retain the previous settings-only behavior.
