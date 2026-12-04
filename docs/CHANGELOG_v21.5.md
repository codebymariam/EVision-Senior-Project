# EVision v21.5 — Best of v21.0 restored · prefilled Tariffs · decision support everywhere · UX clean-up

Base: the uploaded `EVision-v21_4-integrated-navigation.zip`. Same architecture (one FastAPI server, one sign-in, one launcher,
PostgreSQL, native SwiftUI iPad app), same dark-navy design, all five workspaces, virtual operations, per-charger forecasting,
cybersecurity and workspace isolation kept. Full comparison: `FEATURE_COMPARISON_v21.5.md`.

## What changed for the user

* **Tariffs** — the prices are already in the editable fields: the seven imported China rates (verified against
  `Time-of-use_Price.csv`, badge *Adopted scenario*), KU *FREE OF CHARGE — د.إ0/kWh*, External Research *FREE OF CHARGE —
  $0/kWh*. Edit rates, free periods/days, daily or weekly schedules, service fee; save as a new version (activate now, from a
  virtual date, or draft); see the active version and since when it is in effect; restore the imported schedule; compare the
  edited prices with the reference (by hour and revenue). See `TARIFF_MANAGEMENT_GUIDE.md`.
* **Finance** — currency symbols everywhere (¥ · د.إ · $); the active customer schedule and the electricity-cost schedule side
  by side; a prefilled electricity-cost editor (imported schedule / own schedule / flat / not set — no special button); the
  tariff-scenario picker on recorded payments is back.
* **Decisions** stays in the sidebar as the central hub (prioritised actions with evidence, uncertainty and status, charger
  optimisation, pricing trade-off, investment decision MONITOR/ABSTAIN, what-if scenarios, risks, history). The same
  recommendations appear in context in Home, Activity, Insights, Forecasting, Infrastructure, Tariffs, Finance, Sustainability
  and Security, with "Full analysis in Decisions" and "Back to …". See `DECISION_SUPPORT_GUIDE.md`.
* **Restored from v21.0** (reachable without a global mode): investment decision with evidence; recorded charger assets and
  recorded occupancy by hour; recorded Insights as charts (heat map, arrivals, monthly, durations, posts, end causes, weather);
  KU Model Lab summary; tariff scenario on recorded payments.
* **New**: charger detail sheet (tap any charger), charging-session timeline (Gantt), demand-versus-capacity chart, sustainability
  comparison (virtual vs recorded average day), forecast CO₂e for +1/+6/+24 h, alert explanations with links.
* **Settings** is application configuration only; customer prices → Tariffs, electricity cost → Finance, emission factor →
  Sustainability (each prefilled, validated, with save confirmations).
* **UX clean-up**: distinct sidebar icons; repeated workspace names, the truncated "HISTORICAL SESSIONS" badge and the duplicate
  "Backend connected" pill removed; developer details behind disclosures.

## Fixes

* Recorded hourly energy estimate (`providers.hourly_estimated`) mixed seconds and microseconds (bug since v21.0) — values
  were inflated ~10⁶× and sessions starting inside the window were skipped. Now in seconds; 7-day total 17,395 kWh vs
  17,433 kWh of overlapping session energy (Mall).
* Two v21.0/v21.1 tests still expected "no default tariff" in the China workspaces (v21.3 behaviour) — updated.

## Files

| File | Change |
|---|---|
| `app/platform/recommendations.py` | **new** — rules, contextual lists, hub, status |
| `app/platform/config_store.py` | editor form, reference info, scheduling/promotion, `activate`, provenance of unchanged schedule, electricity cost model + editor, settings validation |
| `app/platform/tariffs.py` | editable form, hourly schedule, currency symbols, period comparison |
| `app/platform/operations.py` | scheduled tariffs take effect at the virtual date (window split), cost model, Finance schedules, timeline, charger detail, demand vs capacity, sustainability comparison |
| `app/platform/services.py` | Finance cost model, `tariff_compare_reference`, Home recommendations + investment |
| `app/platform/providers.py` | hourly estimate unit fix |
| `app/platform/api.py` | `/recommendations`, `/recommendations/{id}/status`, `/decisions/hub`, `/operations/timeline`, `/operations/chargers/{id}`, `/finance/electricity-cost`, `/tariffs/compare-reference` |
| `app/platform/models.py`, `store.py` | `plat_recommendation_status` (new table), `plat_tariffs.activated_virtual_at` (new column) — additive |
| `app/instance.py` | release 21.5 |
| iOS `Screens/DecisionSupportViews.swift` | **new** (added to the Xcode target) — recommendation cards, Decisions hub, charger detail, timeline, demand vs capacity |
| iOS `Screens/TariffViews.swift` | rewritten — prefilled editor, compare, reference, versions |
| iOS `Screens/PlatformModules.swift` | Activity, Insights, Infrastructure, Finance, Sustainability, Alerts, Settings rebuilt; Forecasting strips + KU Model Lab |
| iOS `Screens/OperationsViews.swift`, `PlatformHomeView.swift`, `PlatformComponents.swift`, `HomeView.swift`, `SecurityCenterView.swift`, `RootView.swift`, `AppState.swift` | charger tap, Home Decision Center, label/indicator clean-up, icons |
| iOS `PlatformModels.swift`, `PlatformStore.swift` | new models and loaders |
| `tests/test_v21_5_tariffs_decisions.py` | **new** — 12 tests |
| `tests/v21_live_check.py`, `tests/ios_swift_decode/capture_fixtures.py`, `tests/ios_tariff_encoding/*`, `tests/ios_typecheck/stubs/SwiftUI.swift`, `tests/test_v214_navigation.py`, `tests/test_v21_workspaces.py`, `tests/test_v21_1_operations.py` | v21.5 checks |
| `FEATURE_COMPARISON_v21.5.md`, `DECISION_SUPPORT_GUIDE.md`, `TESTING_v21.5.md`, `TARIFF_MANAGEMENT_GUIDE.md`, `README.md` | documentation |

## Database changes (additive, automatic at start)

`evision_platform`: new table `plat_recommendation_status`; new nullable column `plat_tariffs.activated_virtual_at`
(`ALTER TABLE … ADD COLUMN IF NOT EXISTS`). Settings rows gain optional keys (`electricity_cost_mode`, `electricity_cost_periods`)
in their JSON — older rows are read unchanged (a saved flat cost stays FLAT). Nothing else is written; `evision_ku`, history
databases and `evision_security` are unchanged.

## Limitations

* Xcode was not available: Swift type-check against SDK stubs (0 errors) and JSON decoding with the app's models (657 PASS)
  only — **XCODE BUILD REQUIRED ON MAC**.
* Queue waiting time, charger power ratings for the China sites, KU per-charger history and price response of drivers remain
  unsupported (see the comparison report).
