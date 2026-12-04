# EVision v21.0 — Tariff Management guide

Same screen in all five workspaces (module **Tariffs**). Tariffs are stored on the server per workspace (`plat_tariffs` in
`evision_platform`), versioned, and never shared between workspaces (another workspace's tariff id → 404; tested).

## 1. Modes

| Mode | Definition | Revenue calculation |
|---|---|---|
| **FREE** | customer price 0; no service fee allowed | 0 — *exact*. Free customer charging does **not** mean free electricity: the organisation's procurement cost is a separate setting (Settings) and is shown as NOT CONFIGURED until entered with a source. |
| **FIXED** | one price per kWh + optional configured service fee per kWh, effective date(s) | energy × (price + fee) — *exact* |
| **HOURLY** | periods covering 00:00–24:00 with no gap and no overlap; any period may be marked **Free** | minute-by-minute (see §3) |
| **WEEKLY** | a weekday template and a weekend template, plus per-day rules (Mon … Sun: template / **free all day** / own hourly schedule), **special dates** (free or own price), effective-date range | minute-by-minute with each day's schedule |
| **IMPORTED_TOU** | the `Time-of-use_Price.csv` reference schedule — only in the three Jiaxing workspaces, always CNY | minute-by-minute; marked as a *reference*: it is **not** assumed to be the historical selling price or the procurement cost |

Validation (server, `app/platform/tariffs.py`): times `HH:MM`, `24:00` for midnight, end after start, prices 0–100 per kWh, full
coverage without gaps/overlaps, weekly calendars must cover all seven days, special dates must be valid dates,
`effective_to ≥ effective_from`, FREE cannot carry a fee. Errors are returned as HTTP 422 with a readable message, shown in the
app ("Tariff not valid").

## 2. Currency

Each workspace has one currency: KU **AED**, Mall / Bus Station / Government Agency **CNY**, External Research **USD**.
A tariff in another currency is refused ("no currency conversion is applied"). Recorded payments stay in CNY.

## 3. Sessions that span several price periods

The source records only a session's total energy, start and end. Scenario revenue therefore spreads the session's energy
evenly over its recorded duration and prices it minute by minute with each day's schedule (across midnight and special dates)
→ basis **ESTIMATE** ("exact multi-period billing is not available from the source"). FREE and FIXED are exact. For KU monthly
totals a time-varying tariff cannot be priced (time of consumption unknown) → "NOT AVAILABLE" with that reason; FREE and FIXED
are computed. External Research hourly series are priced per recorded hour.

## 4. Workflow in the app

1. **Active tariff** card — the version in force (KU: *v1 · Default — free customer charging*, AED 0/kWh).
2. **New tariff version** — name, mode, prices/periods (free toggles), per-day rules, special dates, service fee,
   effective from / to, notes.
3. **Preview** — server-validated description, a Monday-to-Sunday × 24-hour price grid, and (Jiaxing workspaces) the scenario
   revenue on the last 30 recorded days next to the recorded payments of the same sessions — labelled FINANCIAL SCENARIO.
   The preview stores nothing.
4. **Save draft** — creates version *n+1* with status DRAFT.
5. **Activate** — the version becomes ACTIVE; the previous active version becomes ARCHIVED (history kept). Logged in
   "Since your last visit" (TARIFF_SAVED / TARIFF_ACTIVATED).
6. **Versions and history** — every version with status, effective dates and creation time.
7. **Compare** — up to six versions: scenario revenue of each on the same recorded energy (last 365 days).

Finance shows **Recorded (historical payments)** and **Tariff scenario revenue** as separate cards, plus the procurement-cost
assumption / source reference estimate. For Mall, Bus Station and Government Agency, both Historical Finance and Virtual Operations Finance automatically use the **seven imported CNY/kWh TOU periods** as a reference electricity expense estimate if no operator electricity-cost override is set. This is not a verified procurement invoice. The source records session-total energy only: energy is spread evenly over the session duration for estimation, including multiple rates and midnight crossings. Recorded source `electricity charges` are customer-facing transaction fields, not procurement costs. A manually entered flat procurement-rate assumption takes priority; Settings has a **Use imported source tariff for electricity cost** action to clear the override and restore the reference estimate. Scenario revenue and historical payments stay unchanged. Future Simulation can attach a tariff version to price simulated sessions (FINANCIAL SCENARIO on SIMULATED data).

## 5. Effective dates

Effective dates are validated, stored with each version and shown in the version history. Scenario revenue on historical
records is a *what-if*: the selected tariff is applied to the whole evaluation window (the recorded data end in 2021, before any
new effective date), and the result is labelled FINANCIAL SCENARIO. EVision does not bill customers.

## 6. API

| Method | Path | Body / result |
|---|---|---|
| GET | `/api/v1/platform/tariffs` | active, versions, modes, `imported_tou_available`, currency |
| POST | `/api/v1/platform/tariffs/preview` | `{mode, definition}` → description, `hourly_prices` (7 × 24), finance preview — stores nothing |
| POST | `/api/v1/platform/tariffs` | `{name, mode, definition, effective_from?, effective_to?, notes?}` → new DRAFT version |
| POST | `/api/v1/platform/tariffs/{id}/activate` | → ACTIVE (previous ACTIVE → ARCHIVED) |
| POST | `/api/v1/platform/tariffs/compare` | `{tariff_ids: [...], window_days}` |
| GET | `/api/v1/platform/tariffs/{id}` | one version |
| GET | `/api/v1/platform/finance?tariff_id=` | recorded vs scenario |

Definition formats: FIXED `{price_per_kwh, service_fee_per_kwh}`; HOURLY `{periods: [{start, end, price | free}]}`; WEEKLY
`{days: {weekday: [...], weekend: [...] | "FREE", mon…sun: [...] | "FREE"}, special_dates: [{date, label, free | periods}]}`.

## 7. Tests (executed)

`tests/test_v21_workspaces.py › Tariffs`: KU FREE default (AED, revenue 0, procurement not assumed zero); hourly validation
(gap, overlap, short, reversed), midnight boundary, free periods, cross-midnight ESTIMATE; weekly calendar with free weekend and
special date; effective-date order; currency never converted; IMPORTED_TOU only CNY with its reference note; tariff scenarios
never change recorded payments; per-workspace isolation; preview grid (7 × 24).
`tests/ios_tariff_encoding/run.sh`: tariff drafts encoded by the app's real Swift model (fixed, hourly with a free period,
weekly with a free Friday, an own Saturday schedule and two special dates, free, and an invalid one) are accepted / refused by
the live server in all five workspaces (`evidence/runtime/v21_0/ios_tariff_encoding.log`, 25 / 25 PASS).

## v21.1 — Tariffs and Virtual Operations

A virtual session is priced with the tariff **active when it starts** (FREE → 0, FIXED exact, HOURLY / WEEKLY / TOU as the
documented ESTIMATE). Activating a tariff changes later virtual sessions only — completed virtual sessions and recorded
historical payments are never re-priced (tested in `tests/test_v21_1_operations.py`). Without an active tariff, Mall / Bus
Station / Government Agency sessions use the recorded pricing of the recorded session they copy (RECORDED_PRICING); External
Research shows NO_TARIFF. KU stays FREE by default. Electricity cost appears only when a procurement cost per kWh is set.

## v21.5 — prices are in the fields when Tariffs opens

* **Prefilled editor.** `GET /tariffs` returns `editor`: the active tariff written out as field values (every period, price and
  free flag; weekly calendars per day; special dates). The iPad screen fills its fields from it — nothing hides behind a button.
  * Mall / Bus Station / Government Agency: the seven imported periods, verified against `Time-of-use_Price.csv` inside
    `Dataset.zip` (00:00–08:00 ¥0.3784 · 08:00–11:00 ¥0.9014 · 11:00–13:00 ¥0.3784 · 13:00–19:00 ¥0.9014 · 19:00–21:00 ¥1.2064 ·
    21:00–22:00 ¥0.9014 · 22:00–24:00 ¥0.3784; the source's "23:59" is read as 24:00). The CSV's column is an **electricity
    price**; used as customer price it is labelled **Adopted scenario**, never a verified customer tariff.
  * Khalifa University: **FREE OF CHARGE — د.إ0/kWh** (one 00:00–24:00 period at 0, marked free).
  * External Research: **FREE OF CHARGE — $0/kWh** (configurable research default).
* **Edit** any rate (currency symbol shown), mark any period or day free, switch between "Same every day" and "Weekdays and
  weekend" (per-day rules, special dates), add a service fee. The screen checks coverage as you type ("No price 08:00–09:00",
  "Covers 00:00–24:00"); the server validates again.
* **Save** — *Save and activate* (applies to virtual sessions that START after now), *Save and schedule* (from a date: takes
  effect at 00:00 of that virtual date; the window is split exactly there), or *Save as draft version*. Each save is a new
  version; nothing is overwritten. The active card shows the version, the adopted-scenario badge and "In effect since virtual
  time …"; scheduled versions are listed.
* **Restore imported schedule** puts the seven reference rates back into the fields (saving keeps IMPORTED_TOU provenance:
  an unchanged schedule is stored as the imported reference, not as a typed copy). KU / External Research: *Restore free charging*.
* **Compare** the edited prices with the imported reference and the active tariff: price by hour, hours that differ, revenue on
  the same completed virtual sessions (7 days) and, for the China workspaces, the recorded sessions of the last 30 recorded days
  (recorded payments shown for context, never changed). `POST /tariffs/compare-reference` stores nothing.
* Defaults are seeded only when a workspace has no active tariff — an operator's tariff is never overwritten (tested).
* The electricity **purchasing cost** is separate: Finance › Electricity cost (imported schedule as reference estimate · own
  time-of-day schedule · flat rate · not set), stored as settings versions with a stated source.

API additions: `GET /tariffs` → `currency_symbol`, `editor`, `reference`, `scheduled`, `virtual_now`, `rules`;
`POST /tariffs` accepts `"activate": true`; `POST /tariffs/{id}/activate` returns `SCHEDULED` when `effective_from` is after the
virtual date; `POST /tariffs/compare-reference`; `GET /finance/electricity-cost`; `PUT /settings` accepts
`electricity_cost_mode` (SOURCE_TOU · TOU_SCHEDULE · FLAT · NONE) and `electricity_cost_periods`.
Tests: `tests/test_v21_5_tariffs_decisions.py` (12) and `tests/ios_tariff_encoding/run.sh` (the app's own draft built from the
prefilled form reproduces the active tariff in 24/24 hours in all five workspaces).
