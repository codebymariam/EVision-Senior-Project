# EVision v21.0 — Security Test Lab guide (every workspace)

Open **Security Test Lab** in the sidebar (or Security Center › Test & Research › Security Test Lab). Each workspace has its
own lab, its own TEST devices and its own fixture data; nothing crosses workspaces. Every lab record is stored in
`evision_security` with `is_test = true`, the run id and the workspace, and is excluded from operational counters, badges and
incidents. Historical charging records are only **read** (and protected by database triggers).

## 1. The five labs

| Workspace | Lab | Test data | Limit used by the "above the limit" rule |
|---|---|---|---|
| Khalifa University | `KU_SYNTHETIC` | **Synthetic** signed packets from one virtual test logger `lab-ku-logger` (seeded generator, seed 20261028; one charger, sessions never overlap, power 0.4–0.85 × rating). Nothing is derived from KU's monthly meter records; no KU logger exists. Plus TEST copies of imported KU monthly records for the import-integrity check (KU records only read). | most common listed rating of KU Main Campus chargers: **44 kW** × 1 h (verified KU inventory) |
| External Research | `ACN_RESEARCH` | the archived external **ACN** Caltech aggregate (start of the original EVGuard test period, real public timestamps) replayed by `lab-logger-OTHERCOMPANY` — the existing research demonstration | the illustrative 500 kWh aggregate limit of the archived experiment |
| Mall | `SESSION_MALL` | **replay-derived TEST copy**: hourly energy of the workspace's busiest real post in the last 90 recorded days (post **28**) ESTIMATED from its recorded sessions; device `lab-mall-post-28`; plus TEST copies of real historical session records | configured **TEST-device rating 120 kW** × 1 h — the source has no charger ratings, so no real physical limit is claimed |
| Bus Station | `SESSION_BUS_STATION` | same method, post **60** (`lab-bus-station-post-60`) | TEST rating 120 kW |
| Government Agency | `SESSION_GOV_AGENCY` | same method, post **63** (`lab-gov-agency-post-63`) | TEST rating 120 kW |

Session labs: the source records local time without a zone; TEST packets need an RFC 3339 instant, so they **assume UTC+8**
(China Standard Time) — stated on every step. No ACN data is used outside External Research; no invented ratings.

## 2. Running

* **Guided sequence** — "Run the guided sequence": all scenarios in order in a fresh isolated stream (≈30–90 s).
* **One scenario on its own** — tap a scenario tile. Its prerequisites (e.g. the genuine packet a replay conflicts with) are
  sent silently; only the chosen scenario is reported. Run summary shows SINGLE SCENARIO and its title.
* Terminal: `.venv/bin/python scripts/security_demo.py --workspace MALL [--scenario record_tamper | --list]`.
* API: `POST /api/v1/security/demo/run` with no body (guided) or `{"scenario": "<key>"}`; keys from `GET /api/v1/security/lab`
  (`scenario_options`). Unknown key or another workspace's scenario → 409.

Scenario keys — signed-packet labs (KU, Mall, Bus Station, Government Agency): `normal`, `retransmission`, `hmac`,
`unknown_device`, `conflict`, `sequence`, `timestamp`, `negative`, `over_limit`, `spike`, `persistent`; session labs add
`record_tamper`, `record_duplicate`, `record_implausible`; KU adds `ku_import`; ACN: `normal`, `retransmission`, `hmac`,
`credentials`, `conflict`, `sequence`, `delayed`, `negative`, `over_limit`, `spike`, `persistent`; every lab:
`forecast_integrity` (the forecast-input check that ends every run).

## 3. The ten items shown for every scenario

1 what is manipulated · 2 input (device, hour, kWh, sequence — or the record copy and its source line) · 3 expected result ·
4 actual result (verdict + reason codes / detector flag) · 5 rule (mechanism that decided) · 6 decision (ACCEPTED / FLAGGED
(accepted) / REJECTED / DUPLICATE) · 7 quarantine (yes / no) · 8 could enter forecasts (yes / no) · 9 what it proves ·
10 limitations. (`demo._annotate`, fields `manipulated`, `input`, `expected`, `actual`, `rule`, `decision`, `quarantined`,
`could_influence_forecasts`, `proves`, `limitations`.)

## 4. Outcome categories

| Category | Meaning |
|---|---|
| **PREVENTED** | manipulated value rejected and quarantined — cannot reach forecasts |
| **DETECTED — ADVISORY** | manipulated value flagged for review but **accepted** — it still reaches forecasts (statistical rejection is not validated, so it is never used to reject) |
| **MISSED** | manipulated value accepted without any flag |
| **VALID** | legitimate value accepted, or a benign retry stored once |
| FALSE ALARM | a legitimate value was flagged (reported, never hidden) |

The dashboard never claims "prevented" for a statistical flag.

## 5. Results of the guided sequence (executed on isolated copies, `evidence/runtime/v21_0/security_test_lab_runs_isolated.log`)

| Workspace | Manipulations | Prevented | Advisory | Missed (step) | Valid | False alarms (warm-up + steps) | Forecast inputs |
|---|---|---|---|---|---|---|---|
| KU (synthetic) | 10 | 8 | 0 | 11 spike (41.0 kWh, under the 44 kWh limit), 12 persistent | 5 | 3 of 299 warm-up hours | 165/168 accepted, 0 quarantined values used, hash **VERIFIED**, tamper test detected |
| External Research (ACN) | 9 | 7 | 1 (step 11 spike +100 kWh) | 12 signed bias | 3 | 10 (9 of 192 warm-up hours + step 1) | VERIFIED, 0 quarantined used |
| Mall (post 28) | 12 | 10 | 1 (step 11, 114 kWh) | 12 persistent (0 of 6 hours flagged) | 5 | 0 | VERIFIED, 0 quarantined used |
| Bus Station (post 60) | 12 | 10 | 1 | 12 | 5 | 0 | VERIFIED |
| Government Agency (post 63) | 12 | 10 | 1 | 12 | 5 | 0 | VERIFIED |

Prevented controls (all labs where applicable): INTEGRITY_FAILED (HMAC), UNKNOWN_DEVICE / AUTH_FAILED, MESSAGE_ID_REUSE (replay),
STALE_SEQUENCE, TIMESTAMP_INVALID / STALE_SENT_AT, NEGATIVE_ENERGY, ENERGY_ABOVE_LIMIT; session labs
RECORD_DOES_NOT_MATCH_SOURCE (SHA-256 of the source line), DUPLICATE_SESSION_RECORD, END_BEFORE_START; KU
IMPORT_VALUE_MISMATCH + CONFLICTING_REIMPORT. Results are identical on repeated runs (tested:
`SecurityTestLabs.test_results_are_reproducible`).

**Honest limitations shown in the app:** a trusted device that signs small, plausible false values (the persistent
manipulation) is MISSED in every lab; a plausible spike below the limit may be MISSED (KU) or only DETECTED — ADVISORY (it
is accepted and reaches the forecast); the 24-Hour Trust Gate is report-only and abstains on short streams. A verified
forecast-input hash proves the forecast used exactly the stored accepted records and no quarantined one — **not** that those
values are true.

## 6. Where to investigate after a run

Security Center › Investigate: **Quarantine** (scope "Security Test Lab"), **Forecast Integrity** (lab forecast inputs with
"Verify", plus the operational forecast's own fingerprint at the top), **Audit Trail** (filter Test / Import validation).
Monitor › Analytics has an Operational / Test Lab switch. Research & Validation lists this workspace's lab runs and the
historical evidence verification — ACN research results appear only in External Research.

## 7. Tests (executed)

`tests/test_v21_workspaces.py › SecurityTestLabs` (12 tests): every workspace runs its own lab with its own posts / devices;
the ten items on every step; individual scenarios; same controls and categories everywhere; real verification code for
tampering / replay / quarantine; record-integrity checks on historical copies; advisory and missed reported honestly;
reproducibility; trusted data and operational counters untouched; no cross-workspace access; research never presented as
another workspace's evidence; unsigned history never labelled authenticated. Plus `tests/test_security_integration.py`
(47 tests, v20.2 suite updated for v21).

## v21.1 note

Virtual Operations never create security events, never start a lab and never change security counters (tested). Labs stay
manual (Security Test Lab view or module); virtual operations data, historical records and lab data stay separate.
