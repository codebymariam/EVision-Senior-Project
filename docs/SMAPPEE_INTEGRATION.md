# Smappee monitoring integration

Read `SMAPPEE_START_HERE.txt` for installation and commissioning. This addition
is disabled by default; neither preview requests nor default startup contact
Smappee. Network calls begin only after enabled configuration, confirmed circuit
mapping and server credentials are all present.

## Application entry points

KU Home and KU Settings → Campus logger readings. The new screen has a local
Main/SAN picker independent of the platform's virtual or monthly campus filters.
It refreshes stored status while visible; cloud polling is performed by the
backend, not by the iPad. Every test-data value is marked as synthetic.

## Authenticated routes

- `GET /api/v1/ku/logger/status?campus=MAIN&preview=false`
- `GET /api/v1/ku/logger/status?campus=SAN&preview=true`
- `POST /api/v1/ku/logger/sync?campus=MAIN`

All routes require an existing EVision KU bearer session. Other workspaces are
forbidden. There is no app route for configuring secrets, changing mappings,
uploading alleged measured values or controlling the physical charger.

## Local configuration

`config/smappee.json` (ignored by Git) contains `enabled` and `campuses.MAIN/SAN`:
`service_location_id`, `coverage_confirmed`, `timestamp_convention_confirmed`,
and `circuits`. Each circuit has `id`, `label`, `measurement_id`,
`consumption_indices`, and an optional `max_average_kw` approved circuit limit.

`SMAPPEE_CONFIG` and `SMAPPEE_STORE` can override the configuration/database
paths. Credential variables are listed in the start guide. No secret is returned
by the status or sync API. HTTP error bodies are not copied into user messages.

The cloud host is fixed to `https://app1pub.smappee.net/dev/v3`, TLS certificate
verification remains enabled, redirects are disabled, and network timeouts are
bounded. OAuth requests use form encoding. Each campus's live sync checks current
metering configuration before reading consumption. The runtime store is separate
from PostgreSQL KU history and all virtual-operation/research tables.

## Evidence boundaries

`TEST_DATA` is a transient in-memory fixture. It never reaches the live database.
`RECEIVING` means recent accepted cloud readings, not a physical commissioning
certificate. The only plotted energy values are complete hours. Missing phases,
intervals and rejected conflicts cause incomplete hours. Test and live states,
campus identity and source coverage are explicit in every status payload.

Changing the mapping creates a separate hashed evidence stream. Previous mapped
rows are retained for audit but are not combined with the current mapping.
Potentially signed plausible bias is not detected by this unit/format validator;
this connector makes no intrusion-detection or production-certification claim.

## Verification

From the EVision folder, use the existing project's Python environment:

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_smappee.py' -v
```

The offline tests exercise normalization, gaps, mapping, isolation, conflicts,
rate limiting, token renewal, endpoint authorization and safe errors. No test
contacts Smappee or opens an existing EVision database. A successful iOS Simulator
target build checks the real SwiftUI sources and app project registration.
