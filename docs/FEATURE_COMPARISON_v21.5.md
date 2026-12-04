# EVision v21.5 — feature comparison: v21.0 · v21.4 · v21.5

How this was done: every module of v21.0 was compared with v21.4 **in the running app's navigation and backend**, not by
file presence. A feature counts as available only when (1) a screen reaches it from the sidebar without a global mode switch,
(2) it is fed by a working endpoint, and (3) the response decodes with the app's real Swift models (decode harness, 657 checks).

Legend — **Restored**: present in v21.0, unreachable or reduced in v21.4, reachable again in v21.5 · **Improved**: reachable in
v21.4 but shown as raw tables/JSON or incomplete; v21.5 draws or completes it · **Preserved**: kept as in v21.4 · **New** ·
**Unsupported**: the data cannot support it; the app says so instead of inventing it.

## Why v21.4 felt thinner

v21.4 removed the global mode picker and locked the app to Virtual Operations. Every v21.0 screen that only appeared in
*Historical Data* became unreachable (the code was still there), and several recorded-data views survived only as generic JSON
tables inside collapsed sections. The Tariffs editor could not show stored prices at all (the app never read them back), so the
China schedule appeared only as a mode name. v21.5 brings these back **inside each module** (local "Virtual site / Recorded
history" views and collapsible sections) without re-introducing a global mode.

## Module by module

| Module · feature | v21.0 | v21.4 | v21.5 | Where in v21.5 | Backend |
|---|---|---|---|---|---|
| **Home** · executive summary, 5 KPIs, alerts, since last visit, chart | ✓ | ✓ | Preserved | Home | `/home?mode=operations` |
| Home · Decision Center | investment decision only | operational MONITOR only | **Improved** — top 3 recommendations (same ids as Decisions) + operations status + investment MONITOR/ABSTAIN line; each opens its analysis in Decisions | Home › Decision Center | `/home` (`recommendations`, `investment`) |
| **Activity** · live chargers, sessions, progress, charges | — | ✓ | Preserved | Activity | `/operations` |
| Activity · detailed charger view | v20 Mall screens | ✗ | **Restored / New** — tap any charger: status, session in progress, 24 h energy with forecast points, 7-day statistics, end causes, sessions table, recorded history of the same post, its recommendations | Activity › charger card; Infrastructure › Detail | `/operations/chargers/{id}`, `/infrastructure/chargers/{id}` |
| Activity · charging-session timeline | ✗ | ✗ | **New** — Gantt chart per charger (6/12/24/48 h), abnormal endings and unserved arrivals marked | Activity › Session timeline | `/operations/timeline` |
| Activity · recorded history | Historical Data mode | JSON tables (collapsed) | **Improved** — daily energy, monthly energy + sessions charts; source values under "Source details" | Activity › Recorded charging history | `/insights?mode=historical` |
| Activity · historical replay | ✓ (mode) | ✓ (collapsed) | Preserved | Activity › Historical replay | `/replay/*` |
| **Insights** · virtual patterns | — | partial bar charts | **Improved** — arrivals vs usual rate, occupancy per charger, session statistics, abnormal-ending causes, arrival pressure | Insights › Virtual site now | `/insights?mode=operations` |
| Insights · recorded analysis (weekday × hour heat map, hourly/weekday arrivals, monthly trend, durations, energy by post, end causes, weather correlation, session statistics) | ✓ (JSON + heat map) | collapsed JSON | **Restored + Improved** — every series drawn as a chart, labelled heat map with scale | Insights › Recorded history | `/insights?mode=historical` |
| Insights · KU seasonal profile, research hourly profile | ✓ | ✓ | Preserved (charts) | Insights › Recorded history | same |
| **Forecasting** · site +1/+6/+24 h with P10–P90 and scoring | — | ✓ | Preserved | Forecasting | `/forecast?mode=operations` |
| Forecasting · individual charger forecasts | — | ✓ | Preserved | Forecasting › scope menu | `/forecast?charger_id=` |
| Forecasting · recorded backtests, sessions measure, per-post recorded forecast | ✓ (mode) | ✓ (collapsed) | Preserved | Forecasting › Recorded-data forecasts | `/forecast?mode=historical` |
| Forecasting · KU Model Lab summary | ✓ | ✗ (only outside operations) | **Restored** | Forecasting › Recorded-data forecasts (KU) | `/forecast?mode=historical` (`ku_model_lab`) |
| Forecasting · explanations, revision history (vintages) | ✓ | ✓ | Preserved; model/input details moved into a "Model and input details" disclosure | Forecasting | `/forecast/revisions` |
| Forecasting · forecast-driven recommendations | ✗ | ✗ | **New** (busy period ahead, low coverage) | Forecasting | `/recommendations?module=forecasting` |
| **Infrastructure** · charger table | JSON asset table | JSON asset table | **Improved** — native table with status, occupancy bar, sessions, energy, rating (Unknown when not in data), last ending, Detail | Infrastructure | `/infrastructure?mode=operations` |
| Infrastructure · demand vs capacity | recorded occupancy by hour (strip) | ✗ | **Restored + New** — chargers in use by hour (average / peak) vs number of chargers, unserved arrivals marked; recorded occupancy by hour vs 100 % | Infrastructure; › Recorded assets | `demand_vs_capacity`; `/infrastructure?mode=historical` |
| Infrastructure · recorded assets (per post 90-day occupancy, p99 rate, first/last recorded), KU verified inventory summary | ✓ (mode) | ✗ | **Restored** | Infrastructure › Recorded assets, occupancy and charger history | `/infrastructure?mode=historical` |
| Infrastructure · expansion planning (baseline vs scenario, optional rating/capacity/cost assumptions, saved runs) | ✓ | ✓ | Preserved; optional assumptions and the random seed grouped under one disclosure | Infrastructure › Expansion planning | `/infrastructure/scenario(s)` |
| Infrastructure · capacity / maintenance recommendations | ✗ | ✗ | **New** (rebalance, saturation, inspect charger) | Infrastructure | `/recommendations?module=infrastructure` |
| **Decisions** · investment decision with evidence (MONITOR / ABSTAIN) | ✓ (Historical Data) | ✗ (operations only) | **Restored** | Decisions › Investment decision | `/decisions/hub` (`investment`) |
| Decisions · central hub (all recommendations, priority, evidence, uncertainty, status, links back) | ✗ | ✗ | **New** | Decisions | `/decisions/hub`, `/recommendations/{id}/status` |
| Decisions · charger-level optimisation, pricing trade-off, risks, decision history | ✗ | ✗ | **New** | Decisions | `/decisions/hub` |
| Decisions · what-if scenarios | ✓ (Simulation mode) | ✓ (collapsed) | Preserved | Decisions › What-if scenarios and comparisons | `/simulation/*` |
| **Tariffs** · prices visible and editable on open | ✗ (empty form) | ✗ (summary line / "Imported TOU" choice) | **New** — every period and rate already in the fields | Tariffs › Prices | `/tariffs` (`editor`) |
| Tariffs · China seven-period schedule, verified against `Time-of-use_Price.csv` | reference mode | default since v21.3, not editable | **Improved** — adopted-scenario badge, editable, "Restore imported schedule" | Tariffs | `/tariffs` (`reference`) |
| Tariffs · KU / External Research free | KU free | free (summary only) | **Improved** — "FREE OF CHARGE — د.إ0/kWh" / "$0/kWh" and 00:00–24:00 at 0 in the fields | Tariffs | `/tariffs` |
| Tariffs · daily / weekly schedules, free hours and days, special dates | ✓ | ✓ | Preserved (now prefilled) | Tariffs › Prices | `/tariffs` POST |
| Tariffs · save as version, activate now or from a date, effective time shown | draft + activate | draft + activate | **Improved** — "Save and activate" / "Save and schedule" (takes effect at 00:00 of the virtual date); active shows "In effect since virtual time …" | Tariffs | `/tariffs` (`activate`, `effective_from`) |
| Tariffs · compare edited prices with the reference | compare saved versions | compare saved versions | **New** — price by hour (edited / reference / active), hours that differ, revenue on the same virtual and recorded sessions | Tariffs › Edited prices versus the imported reference | `/tariffs/compare-reference` |
| **Finance** · virtual revenue, cost, net, per session / kWh / charger, trend, by tariff, free vs paid | — | ✓ | Preserved with currency symbols | Finance | `/finance?mode=operations` |
| Finance · active customer schedule and electricity-cost schedule side by side | ✗ | ✗ | **New** | Finance | `customer_tariff`, `electricity_cost_schedule` |
| Finance · electricity purchasing cost editor (imported schedule / own schedule / flat / not set), prefilled | Settings (flat only) | Settings + "Use imported source tariff" button | **Improved / moved** — no special button; the seven rates appear as rows; own schedules allowed | Finance › Electricity cost | `/finance/electricity-cost`, `PUT /settings` |
| Finance · recorded payments, by charger, monthly trend | ✓ | ✓ (collapsed) | Preserved | Finance › Recorded payments and tariff scenarios | `/finance?mode=historical` |
| Finance · tariff scenario applied to recorded sessions (picker) | ✓ | ✗ | **Restored** | same section | `/finance?tariff_id=` |
| **Sustainability** · CO₂e of virtual energy, recorded monthly CO₂e | ✓ | ✓ | Preserved | Sustainability | `/sustainability` |
| Sustainability · comparison (virtual average day vs recorded average day, g CO₂e/kWh) | ✗ | ✗ | **New** | Sustainability | `comparison` |
| Sustainability · forecast-related CO₂e | ✗ | +1 h only | **Improved** — +1/+6/+24 h with P10–P90 | Sustainability | `/forecast` × factor |
| Sustainability · emission factor editor | Settings | Settings | **Moved**, prefilled, source required | Sustainability › Emission factor | `PUT /settings` |
| **Alerts** · operational + recorded-data notices, security link | ✓ | ✓ | **Improved** — each alert has an Explanation (why it matters, basis) and a link to the screen with the data | Alerts | `/alerts` |
| **Security Center / Test Lab** | ✓ | ✓ | Preserved; open-incident recommendation shown at the top | Security Center | security API |
| **Settings** | assumptions + app settings | assumptions as raw JSON + empty inputs | **Improved** — application configuration only (campus, Home window, server/account); assumptions linked to Tariffs / Finance / Sustainability | Settings | `/settings` |

## Remains unsupported (stated in the app, not invented)

| Feature | Why |
|---|---|
| Measured queue / waiting time | No source records waiting time; the virtual model counts unserved arrivals only. |
| Charger power utilisation / electrical capacity for the China sites | Rated power and site capacity are not in the dataset (shown as "Unknown"). |
| KU per-charger sessions and hourly history | KU records monthly meter totals only; KU's virtual hourly pattern is a stated assumption. |
| External Research recorded charger inventory | The ACN aggregate has no per-charger records. |
| Verified customer prices for the China sites | The dataset's price file is an electricity price; using it as customer price is labelled an adopted scenario. |
| INVEST recommendations from 2019–2021 data | The investment decision abstains (stale evidence) or monitors; virtual and what-if results never justify investment. |
| Driver response to price changes | Tariff comparisons hold demand fixed and say so. |

## UX clean-up (all five workspaces)

* Distinct sidebar icons: Home `house`, Activity `bolt.car`, Insights `lightbulb`, Forecasting `chart.line.uptrend.xyaxis`,
  Infrastructure `ev.charger`, Decisions `arrow.triangle.branch` (Insights and Forecasting no longer look alike).
* Repetition removed: the truncated "HISTORICAL SESSIONS" badge under the workspace name; the workspace name above every page
  title on iPad (kept on compact width where there is no sidebar); the workspace name inside the data-source button (now "Data
  source"); the second "Backend connected" pill in page headers (one connection indicator remains, in the sidebar; an offline
  banner still appears on every page); the long "Workspace: …" line and capitalised pill in the Security Center.
* Developer terms moved out of the main view: input hashes ("Model and input details"), JSON source values ("Source details"),
  random seeds (inside the optional-assumptions disclosure).
* Confusing button removed: "Use imported source tariff for electricity cost" (the imported schedule is now a basis you pick,
  with its seven rates shown).
* Inputs: prefilled from saved values, currency symbol in front of every price, units after it (/kWh, kg CO₂e/kWh), dark-theme
  field backgrounds, inline validation ("No price 08:00–09:00", "Covers 00:00–24:00"), clear "Saved" / "Not saved" banners.
* Decisions stays in the sidebar (the third request supersedes the second's "remove Decisions"), and decision support also
  appears in context in Home, Activity, Insights, Forecasting, Infrastructure, Tariffs, Finance, Sustainability and Security.
