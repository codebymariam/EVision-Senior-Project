"""EVision v21.0 — the five organization workspaces (single source of truth for names, origin and evidence labels).

Internal tenant codes are stable routing identifiers (OTHERCOMPANY is kept for compatibility); every user-facing label
comes from this registry. Geographic origin is stated only where a source documents it:

* Mall / Bus Station / Government Agency: Zhang, Y. et al. (2025) "A high-resolution electric vehicle charging transaction
  dataset with multidimensional features in China", Scientific Data 12, doi:10.1038/s41597-025-04982-1 (data: figshare
  doi:10.6084/m9.figshare.28182251). The publication describes charging transactions collected in Jiaxing, Zhejiang
  Province, China; the district names in the files (Tongxiang, Xiuzhou, Nanhu) are districts / a county-level city of
  Jiaxing. The files do not state a time zone; timestamps are stored exactly as recorded (source local time).
* Khalifa University: KU facilities meter records (Abu Dhabi, UAE) already in evision_ku.
* External Research: several research datasets with their own origins (listed per dataset).
"""

from __future__ import annotations

from typing import Any

# Evidence classifications used everywhere (API, app, exports)
HISTORICAL_MEASURED = "HISTORICAL MEASURED"
HISTORICAL_SESSION = "HISTORICAL RECORDED SESSION"
DERIVED_HISTORICAL = "DERIVED HISTORICAL"
ESTIMATED = "ESTIMATED"
FORECAST = "FORECAST"
SIMULATED = "SIMULATED"
HISTORICAL_REPLAY = "HISTORICAL REPLAY"
FINANCIAL_SCENARIO = "FINANCIAL SCENARIO"
SECURITY_TEST = "SECURITY TEST"
RESEARCH = "RESEARCH"

JIAXING_SOURCE = {
    # The published title of the data descriptor, word for word (Scientific Data 12, article 643).
    "dataset_name": "A high-resolution electric vehicle charging transaction dataset with multidimensional features in China",
    # UI shows the journal and DOIs only — no personal names on any screen (author list: DATA_PROVENANCE_GUIDE.md).
    "publisher": "Scientific Data 12 (2025), Springer Nature — data descriptor (see the DOIs)",
    "citation_doi": "10.1038/s41597-025-04982-1",
    "data_doi": "10.6084/m9.figshare.28182251",
    "files": ["Charging_Data.csv", "Time-of-use_Price.csv", "Weather_Data.csv"],
    "time_zone_note": "Timestamps are stored exactly as recorded. The files do not state a time zone; the source location "
                      "(Jiaxing) uses China Standard Time (UTC+8). No conversion is applied.",
    "origin_evidence": "Publication describes data collected in Jiaxing, Zhejiang, China; file district names (Tongxiang, Xiuzhou, "
                       "Nanhu) are in Jiaxing.",
}

SESSION_LIMITATIONS = [
    "Historical charging-session records, not live device telemetry: nothing here is a live charger feed.",
    "Transaction energy is kWh delivered per session; it is not instantaneous power (kW).",
    "Charger rated power, site electrical capacity and real-time availability are not in the source.",
    "Hourly energy is ESTIMATED by spreading each session's energy evenly over its recorded duration.",
    "Recorded prices and payments are in CNY; no currency conversion is applied.",
    "The original records were not HMAC-signed; security tests use synthetic signed test packets only.",
    "A recorded payment time earlier than the recorded end time occurs in the source and is kept as recorded (informational note PAYMENT_BEFORE_END; the row stays VALID).",
]

WORKSPACES: dict[str, dict[str, Any]] = {
    "KU": {
        "code": "KU", "display_name": "Khalifa University", "short_name": "KU",
        "flag": "🇦🇪", "country": "United Arab Emirates", "coverage": "Abu Dhabi · Main Campus and SAN Campus",
        "card_label": "UAE · Measured Campus Data · Free charging",
        "source_description": "Khalifa University EV charging infrastructure — facilities meter records",
        "classification": HISTORICAL_MEASURED, "granularity": "monthly meter energy",
        "kind": "MONTHLY_METER", "currency": "AED", "default_tariff": "FREE",
        "site_id": "KU_MAIN", "database": "evision_ku",
        "limitations": [
            "Monthly meter energy only — no session, hourly or live readings exist for KU.",
            "Not every listed charger is individually metered (metered vs unmetered is preserved).",
            "KU records are imports without device signatures; no KU charging logger exists yet.",
            "Customer charging is free by default; organisational electricity cost is reported separately.",
        ],
    },
    "OTHERCOMPANY": {
        "code": "OTHERCOMPANY", "display_name": "External Research", "short_name": "Research",
        "flag": "🌐", "country": "International", "coverage": "Several research datasets (origin per dataset)",
        "card_label": "International · Research & Replay · Free charging",
        "source_description": "ACN, UrbanEV and other documented research sources; virtual charging site",
        "classification": RESEARCH, "granularity": "hourly research series (per dataset)",
        "kind": "RESEARCH", "currency": "USD", "default_tariff": "FREE",
        "site_id": "OTHERCOMPANY_MAIN", "database": "evision_othercompany",
        "datasets": [
            {"id": "ACN", "name": "ACN-Data (Caltech site)", "country": "United States", "flag": "🇺🇸",
             "coverage": "Caltech, Pasadena, California", "classification": "HISTORICAL MEASURED (research)",
             "reference": "Lee, Li & Low (2019), ACN-Data, ACM e-Energy, doi:10.1145/3307772.3328313"},
            {"id": "URBANEV", "name": "UrbanEV", "country": "China", "flag": "🇨🇳", "coverage": "Shenzhen",
             "classification": "ESTIMATED (duration × pile rating)", "reference": "UrbanEV research dataset (traffic-zone level)"},
            {"id": "SIMULATOR", "name": "Virtual charging site", "country": "—", "flag": "🧪",
             "coverage": "Simulated site", "classification": SIMULATED, "reference": "EVision virtual-site simulator"},
        ],
        "limitations": [
            "Research data and replays — not operational measurements of any organisation.",
            "Research findings do not establish protection effectiveness at KU or any other site.",
            "Customer charging is free in this research workspace by default (USD 0/kWh); hypothetical paid tariffs are optional.",
        ],
    },
    "MALL": {
        "code": "MALL", "display_name": "Mall", "short_name": "Mall",
        "flag": "🇨🇳", "country": "China", "coverage": "Tongxiang, Jiaxing, Zhejiang",
        "card_label": "China · Historical Charging Sessions",
        "source_description": "Shopping Mall category of Charging_Data.csv (Jiaxing EV charging dataset)",
        "classification": HISTORICAL_SESSION, "granularity": "charging sessions (to the second)",
        "kind": "SESSIONS", "currency": "CNY", "default_tariff": "IMPORTED_TOU",
        "category": "Shopping Mall", "post_ids": list(range(21, 29)),
        "site_id": "MALL_HIST_SITE", "database": "evision_mall_history", "source": JIAXING_SOURCE,
        "limitations": SESSION_LIMITATIONS,
    },
    "BUS_STATION": {
        "code": "BUS_STATION", "display_name": "Bus Station", "short_name": "Bus Station",
        "flag": "🇨🇳", "country": "China", "coverage": "Tongxiang, Jiaxing, Zhejiang",
        "card_label": "China · Historical Charging Sessions",
        "source_description": "Bus Station category of Charging_Data.csv (Jiaxing EV charging dataset)",
        "classification": HISTORICAL_SESSION, "granularity": "charging sessions (to the second)",
        "kind": "SESSIONS", "currency": "CNY", "default_tariff": "IMPORTED_TOU",
        "category": "Bus Station", "post_ids": list(range(53, 61)),
        "site_id": "BUS_HIST_SITE", "database": "evision_bus_station", "source": JIAXING_SOURCE,
        "limitations": SESSION_LIMITATIONS + [
            "The location category is 'Bus Station'; the source does not identify vehicles, so sessions are not assumed to be "
            "electric buses or fleet charging."],
    },
    "GOV_AGENCY": {
        "code": "GOV_AGENCY", "display_name": "Government Agency", "short_name": "Gov. Agency",
        "flag": "🇨🇳", "country": "China", "coverage": "Xiuzhou, Jiaxing, Zhejiang",
        "card_label": "China · Historical Charging Sessions",
        "source_description": "Government Agency category of Charging_Data.csv (Jiaxing EV charging dataset)",
        "classification": HISTORICAL_SESSION, "granularity": "charging sessions (to the second)",
        "kind": "SESSIONS", "currency": "CNY", "default_tariff": "IMPORTED_TOU",
        "category": "Government Agency", "post_ids": list(range(61, 69)),
        "site_id": "GOV_HIST_SITE", "database": "evision_government_agency", "source": JIAXING_SOURCE,
        "limitations": SESSION_LIMITATIONS + [
            "No government fleet operations or historical charging policies are known; free vs paid charging is a scenario only."],
    },
}

ORDER = ["KU", "OTHERCOMPANY", "MALL", "BUS_STATION", "GOV_AGENCY"]
SESSION_WORKSPACES = [c for c in ORDER if WORKSPACES[c]["kind"] == "SESSIONS"]

# Electricity-related CO2e reference factors (configurable per workspace in Settings). Never reused across countries.
EMISSION_DEFAULTS = {
    "KU": {"kg_per_kwh": 0.243, "year": 2024,
           "source": "EWEC 2024 grid reference supplied by Team 1 — dated estimate (UAE)", "class": "DOCUMENTED_ESTIMATE"},
    "OTHERCOMPANY": {"kg_per_kwh": None, "year": None,
                     "source": "Not configured — research datasets come from several countries", "class": "NOT_CONFIGURED"},
    **{c: {"kg_per_kwh": 0.5617, "year": 2022,
           "source": "East China regional grid average, 2022 (Ministry of Ecology and Environment & National Bureau of Statistics, "
                     "published Dec 2024). Reference year differs from the 2019–2021 data period.",
           "class": "REGIONAL_REFERENCE"} for c in ("MALL", "BUS_STATION", "GOV_AGENCY")},
}


def info(code: str) -> dict[str, Any]:
    return WORKSPACES[code]


def public_card(code: str) -> dict[str, Any]:
    w = WORKSPACES[code]
    return {"code": code, "display_name": w["display_name"], "flag": w["flag"], "country": w["country"],
            "coverage": w["coverage"], "card_label": w["card_label"], "source_description": w["source_description"],
            "classification": w["classification"]}
