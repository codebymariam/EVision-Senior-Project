# EVision v21.5 — decision support at two connected levels

Decisions stays a full module in the sidebar, the central hub. Recommendations also appear **inside** the module whose data
they concern. Both levels come from one backend function (`app/platform/recommendations.py › _all`), so a recommendation shown
in Forecasting is the **same object** — same identifier, same evidence — in Decisions.

```
module screen ── "Full analysis in Decisions" ──▶ Decisions (item highlighted, "Opened from …")
      ▲                                                     │
      └──────────────────── "Back to <module>" ─────────────┘
```

## Rules (a recommendation exists only when its evidence threshold is met)

| Id | Shown in | Threshold (evidence) | Priority |
|---|---|---|---|
| `activity.unserved` | Activity, Insights, Infrastructure | ≥ 1 virtual arrival found every charger busy (last 24 virtual hours) | HIGH if ≥ 5 % of arrivals, else MEDIUM |
| `infrastructure.rebalance.<charger>` | Infrastructure, Activity, Insights | busiest charger occupancy ≥ 60 % and ≥ 1.5 × site mean, least used ≤ 0.5 × mean (24 h) | MEDIUM |
| `infrastructure.saturation` | Infrastructure, Decisions | mean occupancy ≥ 80 % (24 h) | HIGH |
| `infrastructure.inspect.<charger>` | Infrastructure, Activity | ≥ 8 sessions in 7 days and abnormal share ≥ max(2 × recorded share, recorded + 15 pts) | MEDIUM |
| `forecasting.peak_ahead` | Forecasting, Activity | +6 h or +24 h P50 ≥ 1.3 × mean hourly energy of the last 24 h | MEDIUM |
| `forecasting.coverage_low` | Forecasting | ≥ 12 scored +1 h forecasts and P10–P90 coverage < 60 % | LOW |
| `insights.demand_shift` | Insights, Forecasting | ≥ 10 expected arrivals and actual differs by ≥ 30 % (24 h) | MEDIUM up / LOW down |
| `tariffs.confirm_adopted` | Tariffs, Finance | active customer tariff is the imported schedule (adopted scenario) | MEDIUM |
| `tariffs.below_cost_hours` | Tariffs, Finance | customer price + fee < electricity cost in ≥ 1 hour (configured cost) | HIGH |
| `tariffs.no_margin` | Tariffs, Finance | customer price = electricity cost in all 24 hours | LOW |
| `finance.cost_missing` | Finance | no electricity purchasing cost configured | LOW |
| `finance.negative_contribution` | Finance, Tariffs | 7-day revenue > 0 and net operating contribution < 0 | HIGH |
| `finance.free_charging_cost` | Finance, Tariffs | free customer charging and a configured electricity cost | LOW |
| `sustainability.set_factor` / `sustainability.confirm_factor` | Sustainability | no factor / default (not operator-entered) factor | LOW |
| `security.open_incidents` | Security Center | ≥ 1 open real (non-test) investigation | HIGH if ≥ 5, else MEDIUM |

Every item carries: why, action, evidence lines, basis (virtual site data · your configuration · security records), uncertainty,
scope (site or a charger) and links to the modules that show the data.

## The Decisions hub (`GET /api/v1/platform/decisions/hub`)

* Priority counts, the operational status (MONITOR) and the **investment decision** from the historical engine
  (`services.decision`): ABSTAIN when the recorded evidence is stale (China data end 2021; research data are not an operating
  site), MONITOR for KU's monthly meter data. **INVEST is never produced from virtual, what-if or security-test results.**
* Prioritised actions with a category filter and a status menu (Acknowledge · Mark done · Dismiss · Reopen —
  `POST /recommendations/{id}/status`, stored insert-only in `plat_recommendation_status`).
* Charger optimisation table (24 h occupancy, 7-day sessions / energy / revenue / abnormal share, role).
* Pricing trade-off: the same completed virtual sessions of 7 days priced under the active tariff, the imported reference and
  free charging, against the configured electricity cost. Demand is held fixed.
* What-if scenarios (seeded simulation, stored separately as SIMULATED), risks and uncertainty, safeguards, decision history
  (investment-decision changes + status changes).

## Safeguards (unchanged)

MONITOR / ABSTAIN gates, no assumed charger ratings or site capacity, what-if ≠ forecast, test data isolated, recorded payments
never re-priced.
