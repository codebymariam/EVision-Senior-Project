"""EVision Security (v20.1) — Mohammed's EVGuard telemetry security integrated into the EVision backend.

* ``evguard_v1/``  — Mohammed's original modules, copied unchanged (SHA-256 identical to his package). They define the
  wire contract (canonical packet, HMAC-SHA256 signing), his SQLite reference engine and the frozen Isolation Forest.
* ``engine.py``   — the PostgreSQL port of his ``SecurityEngine.ingest`` decision logic, tenant-scoped, with every
  EVision adaptation marked in the code and listed in CYBERSECURITY_IMPLEMENTATION_LOG.md.
* ``store.py`` / ``models.py`` — the separate ``evision_security`` database (never evision_ku / evision_othercompany /
  evision_mall). Cybersecurity test and demonstration data never enter the KU, External Research or Mall databases.
* ``registry.py`` — device registry. HMAC secrets and device tokens live only on the backend
  (``var/security/device_secrets.json``, mode 0600); the database stores SHA-256 token digests; the iPad app never
  receives either.
* ``detectors.py`` — Mohammed's Isolation Forest baseline plus the contextual / residual / CUSUM candidates evaluated in
  the pre-registered study. Statistical results are ADVISORY by default (flag for review, never silent rejection).
* ``audit.py``    — runtime security log sink used by every ingestion path (device gateway, Mall ingest, legacy
  measurement endpoint, virtual-site simulator).
* ``provenance.py`` — forecast-input integrity: which accepted records fed each forecast, and a verifiable hash.
* ``device_client.py`` / ``mall_link.py`` — packet building and signing for the co-located simulated devices; the Mall
  ingest verifier (a reading is stored only with a matching ACCEPTED signed record).
* ``service.py``  — shared engine instances and startup (schema + registry; never blocks EVision from starting).
* ``demo.py``     — the controlled demonstration (isolated security-lab stream, labelled TEST).
* ``api.py``      — ``/api/v1/security/*``.
"""
