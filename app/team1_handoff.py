"""Read-only loaders and join rules for the separately labelled Team 1 handoff."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


def team1_handoff_root(project_root: str | Path) -> Path:
    return Path(project_root) / "integrations" / "team1"


def load_team1_handoff(project_root: str | Path) -> dict:
    """Load the packaged ACN replay, UrbanEV scenarios, and passport assets."""
    root = team1_handoff_root(project_root)
    historical = root / "historical" / "SDP_Team2"
    forecast_path = historical / "data" / "acn_forecasts.jsonl"
    outcome_path = historical / "data" / "acn_outcomes.jsonl"
    if not forecast_path.is_file() or not outcome_path.is_file():
        raise FileNotFoundError("Team 1 historical forecast/outcome exports are missing")
    forecasts = pd.read_json(forecast_path, lines=True)
    outcomes = pd.read_json(outcome_path, lines=True)
    urbanev = pd.read_csv(historical / "data" / "urbanev_forecasts.csv", dtype={"origin": "string"})
    events = pd.read_csv(
        historical / "data" / "monitor_invest_events.csv",
        dtype={"source_clock_time": "string"},
    )
    passport = json.loads((historical / "Forecast_Evidence_Passport.json").read_text(encoding="utf-8"))
    replay_html = (historical / "SDP_Historical_Replay.html").read_text(encoding="utf-8")
    if forecasts["record_id"].duplicated().any():
        raise ValueError("ACN handoff contains duplicate forecast record_id values")
    if outcomes["record_id"].duplicated().any():
        raise ValueError("ACN handoff contains duplicate outcome record_id values")
    if urbanev.duplicated(["zone", "history_days", "task", "origin"]).any():
        raise ValueError("UrbanEV handoff contains duplicate forecast join keys")
    return {
        "root": root,
        "historical_root": historical,
        "forecasts": forecasts,
        "outcomes": outcomes,
        "urbanev": urbanev,
        "events": events,
        "passport": passport,
        "replay_html": replay_html,
    }


def gated_forecast_details(row: dict) -> dict:
    """Select only the forecast columns allowed by a historical gate decision."""
    action = str(row.get("gate_action", "")).strip().upper()
    result = {
        "gate_action": action or "UNAVAILABLE",
        "forecast_source": None,
        "p50_kwh": None,
        "lower80_kwh": None,
        "upper80_kwh": None,
        "decision_status": "Unavailable; no gate decision was supplied.",
    }
    if action == "TRANSFER":
        prefix = "TRANSFER"
    elif action == "LOCAL":
        prefix = "LOCAL"
    elif action == "ABSTAIN":
        result["decision_status"] = "No trusted forecast; review/monitor. Do not issue an investment action from this row."
        return result
    else:
        return result
    p50 = row.get(f"{prefix}_p50")
    lower = row.get(f"{prefix}_fixed_lo")
    upper = row.get(f"{prefix}_fixed_hi")
    if any(pd.isna(value) for value in (p50, lower, upper)):
        result["decision_status"] = f"{action} was supplied, but its required fixed interval fields are missing."
        return result
    result.update(
        forecast_source=prefix,
        p50_kwh=float(p50),
        lower80_kwh=float(lower),
        upper80_kwh=float(upper),
        decision_status=f"{action} selected the matching {prefix} P50 and fixed planning interval.",
    )
    return result


def join_monitor_invest_episode(events: pd.DataFrame, forecasts: pd.DataFrame, episode_id: str) -> pd.DataFrame:
    """Join one historical scenario episode to forecasts using the handoff key."""
    subset = events[events["scenario_episode_id"].astype(str) == str(episode_id)].copy()
    if subset.empty:
        return subset
    forecast_cols = [
        "zone", "history_days", "task", "origin", "gate_action",
        "validation_choice", "LOCAL_p50", "LOCAL_fixed_lo", "LOCAL_fixed_hi",
        "TRANSFER_p50", "TRANSFER_fixed_lo", "TRANSFER_fixed_hi",
    ]
    available = [column for column in forecast_cols if column in forecasts.columns]
    return subset.merge(
        forecasts[available],
        how="left",
        left_on=["zone", "history_days", "forecast_task", "source_clock_time"],
        right_on=["zone", "history_days", "task", "origin"],
        validate="many_to_one",
        suffixes=("_scenario", "_forecast"),
    )


def outcomes_available_as_of(
    forecasts: pd.DataFrame,
    outcomes: pd.DataFrame,
    as_of: str | pd.Timestamp,
) -> pd.DataFrame:
    """Return only reference readings whose declared availability has elapsed."""
    clock = pd.Timestamp(as_of)
    if clock.tzinfo is None:
        raise ValueError("Replay clock must include an explicit UTC offset")
    clock = clock.tz_convert("UTC")
    joined = forecasts.merge(
        outcomes[["record_id", "available_at", "recorded_kwh", "kind"]],
        on="record_id",
        how="left",
        validate="one_to_one",
    )
    available = joined["available_at"].dropna().map(pd.Timestamp)
    if any(stamp.tzinfo is None for stamp in available):
        raise ValueError("ACN available_at timestamps must include explicit UTC offsets")
    available_utc = joined["available_at"].map(
        lambda value: pd.Timestamp(value).tz_convert("UTC") if pd.notna(value) else pd.NaT
    )
    return joined[available_utc.notna() & (available_utc <= clock)].copy()
