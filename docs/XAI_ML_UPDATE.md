# XAI and machine-learning update (on top of release 21.5)

## What changed

| Area | Change | Files |
|---|---|---|
| Forecasting tab (iPad) | "Why this forecast?" card for Khalifa University and External Research, opening the existing explanation screens | `ios/…/Screens/PlatformModules.swift` |
| Per-forecast explanation | "What pushed this forecast up or down": exact grouped Shapley values for each Team 1 forecast | `app/explanations.py`, `app/operations_api.py`, `ios/…/Screens/ExplainSheets.swift`, `ios/…/ForecastInsightModels.swift` |
| ML on real data | Gradient-boosting challenger for Mall, Bus Station and Government Agency, compared with the rule on the same days, with a per-forecast "Why?" | `app/platform/ml_forecasting.py` (new), `app/platform/services.py`, `ios/…/PlatformModels.swift`, `ios/…/Screens/PlatformModules.swift` |
| Speed | The explanation endpoint loads and pairs the ~100 000 stored forecasts once, with a column-only query; importance reads only the window it uses. Results are identical to 21.5 | `app/sim_site.py`, `app/operations_api.py`, `app/explanations.py` |
| Timeout | The iPad waits up to 90 s for a forecast explanation (other requests: 15 s) | `ios/…/APIClient.swift`, `ios/…/SiteStore.swift` |

## AI in EVision

* **Team 1 forecaster** (External Research, simulated hourly feed): direct quantile gradient boosting (scikit-learn
  HistGradientBoosting), +1/+6/+24 h, calibrated 80 % range (conformalized quantile regression).
* **ML challenger** (Mall, Bus Station, Government Agency, real Jiaxing sessions, 731 days): gradient boosting per horizon
  (+1/+7/+14 days). Inputs: the rule's own forecast, the last seven days, two and four weeks earlier, recent level and
  weekday. Each model only sees days whose outcome was known before its forecast origin.
* **Isolation Forest** (Security Test Lab): flags unusual meter readings (advisory).
* **KU Model Lab**: automatic selection between statistical time-series models (SARIMA, Holt-Winters, Theta, regression).
  No ML for KU: 49 monthly values are too few (the code requires ≥ 120).

## ML challenger results (real data, the rule's 180 backtest days, same days for both)

| Workspace · measure | +1 day | +7 days | +14 days |
|---|---|---|---|
| Mall · energy | **ML 11 % lower error** | rule better (ML +24 %) | rule better (ML +28 %) |
| Mall · sessions | **ML 16 % lower** | rule better (+19 %) | rule better (+18 %) |
| Bus Station · energy | **ML 6 % lower** | rule better (+10 %) | rule better (+21 %) |
| Bus Station · sessions | **ML 17 % lower** | rule better (+14 %) | rule better (+26 %) |
| Government Agency · energy | **ML 16 % lower** | rule better (+7 %) | rule better (+8 %) |
| Government Agency · sessions | **ML 17 % lower** | rule better (+7 %) | rule better (+13 %) |

ML counts as more accurate only when its error is at least 2 % lower. The model was revised once after the first
evaluation (day-of-year and month inputs removed, 150 boosting rounds at learning rate 0.1). The next-day result held
in both versions (first version: ML better in 4 of 6 series). The rule remains the operational forecast on Home and
Decisions; the challenger is reported on the Forecasting tab.

## XAI in EVision

| Explanation | Scope | Method |
|---|---|---|
| What this model relies on (in general) | Team 1 model run | Grouped permutation importance on the run's 14 held-out days |
| What pushed this forecast up or down | One Team 1 forecast; one ML challenger forecast | Exact interventional Shapley values over input groups (all 2^G combinations); the amounts add up exactly to the forecast minus the model's average forecast |
| Why this forecast? (KU) | One KU monthly forecast | Exact additive decomposition of the selected statistical model |
| Why did the forecast change? | KU and Team 1 forecasts | Comparison of stored forecast vintages |
| Why this decision? | Site status, EV growth outlook | Declared rules, demand used, capacity, assumptions |
| Evidence level | Team 1 forecasts | Declared rule: ADEQUATE / LIMITED / INSUFFICIENT |

Not provided: values for each of the 31 individual model inputs (only input groups), and causal claims.

## Verification

* Speed-up: accuracy, trust rule, forecast pairing and importance are identical to 21.5 on synthetic data at full size
  (36 463 readings, 109 389 forecasts); accuracy + trust 3.1 s → 0.8 s.
* Shapley values: additive to the model output, equal to the issued P50, and equal to a brute-force average over all
  720 orderings of the 6 groups.
* ML challenger: the daily series rebuilt from `Dataset.zip` matches the backend API; the rule's error computed by the
  challenger equals the rule backtest's own error, so both are scored on the same days.
* iPad app builds; the new JSON fields decode with the app's models.
