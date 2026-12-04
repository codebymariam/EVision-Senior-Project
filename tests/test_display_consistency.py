"""Numbers and names the iPad app shows must agree with each other and with the cited source.

* Sustainability: the CO2e tile is the energy tile times the grid-factor tile. It used to add up per-day CO2e values
  that were each rounded to 0.1 kg, so it could be a few tenths of a kg away from energy x factor.
* Data Source panel: the Jiaxing dataset is named by the published title of its data descriptor.
* A "Done" message belongs to the action and screen that produced it; it is not carried onto other screens.
* The Time Machine shows its evidence source in words, not the backend key ("recorded:").
* Workspaces without the KU Smappee logger are not told about Smappee.
* The emission-factor recommendation quotes the factor's source once, without a stray ", 2022)" after it.
* Reopening the app while signed in keeps the virtual site live (the first requests carry the saved token, and a
  failed first workspace load is retried instead of stopping the 3-second polling for the whole session).
* A break-even amount is shown as 0, never "-0" (backend rounding and the app's number formatter).
* A load cancelled by leaving a screen is not reported as "Backend connection failed: cancelled".
* Infrastructure's charger table follows the same 3-second live tick as the "Virtual site running" pill above it (it
  was read once, so the pill could say "2/8 charging" over a table of "6 charging"), and its status column and counts
  come from the pill's own snapshot, so a session ending between two reads cannot make them disagree.
* Charts of virtual and recorded times plot them as the same wall-clock time in the device's zone, so their axes read
  like the text. Swift Charts labels axes in the device's zone (it ignores the view's time-zone setting), so a UAE iPad
  (UTC+4) drew virtual 04:00 at "8 AM" and a charger's 14:24 near "6 PM".
* Home says "1 session", not "1 sessions", and no longer puts today's energy (which includes sessions in progress) in
  brackets after the completed count, where it read as the energy of the completed sessions alone.
* Activity's session timeline follows the live tick (read once, its "now" edge fell behind the sessions table) and has
  one row per charger in order 21…28 (rows came in order of first session, and an idle charger had none).
* A charger's "today" tiles say they count completed sessions (as Home does) and show the running session's charge as
  accruing; a post charging since 01:30 read "Sessions today 0 · Revenue today ¥0".
* Energy-by-hour charts (Home, Forecasting, a charger's detail) plot completed hours only. The hour in progress was
  drawn as a full hour, so every line seemed to collapse at its right edge next to the +1 h forecast for that same hour.
  The demand-level line says "above" or "below" normal instead of an unsigned "1% versus normal".
* The forecast chart links its +1 h, +6 h and +24 h points with a dashed line and band. The notes beside it said the
  horizons were "never joined into a curve"; they now say the line only links separate target points.
* Prices per kWh keep up to 4 decimals at any size: the imported 19:00-21:00 rate 1.2064 read "¥1.21/kWh" in a table
  where 0.3784 kept all four. The daily CO2e chart says its last bar is today so far.
* The tariff comparison chart draws the last hour (23:00-24:00) and its axis ends at 24, not past it.
* Security Test Lab: a TEST packet's hour is shown as source local time with its stored UTC hour after it. It read
  "Source Local Time (Test Packets Assume Utc+8) 27 Nov · 17:00 UTC" (title-cased by .capitalized, and a UTC value
  under a "local time" label). A single attack scenario no longer shows "0 valid inputs handled correctly".
* Home's "Virtual site running · N/8 charging" pill uses Home's own snapshot (the pill polls every 3 s and Home every
  ~6 s, so it said "8/8" above a page saying "7 of 8").
* Finance's revenue-by-hour (or day) chart has a bucket for every period, so an hour without completed sessions is 0
  instead of the cost line jumping over it; the subtitle says the last bar is the period in progress (and, for 7 or 30
  days, that the first bar is part of a day, since the window is 7 x 24 h).
* Finance counts a session that delivered no energy (most end in a fault) as "no energy", not as free charging (it read
  "Free 4 (0 kWh)" under a tariff without free periods), and the session table's two "End" columns are now "End" (the
  time) and "How it ended" (duplicate header ids also broke the SwiftUI ForEach).
* Money always has two decimals ("¥13.00" beside "¥13.88", "¥107.40" beside "¥78.01"); it dropped trailing zeros and
  showed one decimal from 100 up, so a column mixed "¥13", "¥16.9" and "¥21.47". The energy columns of the session and
  per-charger tables have fixed decimals for the same reason ("20.90 kWh" beside "36.97 kWh" and "0.00 kWh"). Home's
  revenue tile is money too ("¥474.20", not "474.2 CNY"). The Decisions charger table, the Infrastructure charger table
  and the forecast table keep one decimal ("1,398.0 kWh" beside "1,727.1 kWh"); a rate keeps at least two decimals
  ("¥0.00/kWh" beside "¥0.761/kWh"); a negative amount reads "-¥7,150.98", not "¥-7,150.98".
* The Time Machine shows its cutoff and targets as dates ("Cutoff: 31 Dec 2021 00:00", "Target day 31 Dec 2021"), not
  the backend strings "2021-12-31T00:00:00". Each forecast carries its unit ("1873.00 kWh"); before the reveal the row
  no longer ends in "error — kWh".
* Layout found while recording the walkthrough: the charger table is no longer cut off beside the pricing table,
  the red "not served" number on Demand versus capacity is in the legend, the cost line sits over its own bar, and
  Security Center answers that open nothing are not drawn as greyed-out disabled buttons.
* Found during the final review: Home's revenue caption and summary use the currency symbol ("+ ¥39.03 accruing", not
  "CNY 39.03 accruing"), and its live kWh and % tiles keep one decimal ("80.0 kWh", not "80 kWh" after "94.7 kWh");
  every alert category has its own advice; Finance's "Imported" picker label and save caption are no
  longer cut off; Sustainability's forecast CO2e range keeps two decimals and the factor class is in words; the
  Security Test Lab subtitle says what the lab is and the "Actual" line labels the record status. The Data Source
  sheet shows its rows in full and tariff rates as "¥0.3784–¥1.2064/kWh"; its provenance record shows dates as
  dates and the post IDs as a list (they were drawn as a bar chart). Backend sentences write dates as "31 Dec 2021"
  ("last 90 days to 2021-12-31" in Decisions). A what-if run shows occupancy as percentages ("52.6%", not
  "0.5257") and its daily dates as "1 Jan 2022".
* Bias is actual − forecast on every screen. The live "Forecast versus outcome" table used forecast − actual and showed
  it without a sign or unit ("2.98" under "Bias"), so it read as the opposite of the KU and forecast-history screens.

The Swift checks read the source text; they do not replace an Xcode build.
- Time Machine "Why did it miss?" heading wrote the raw target timestamp; it now reads "Target day 14 Dec 2021".
- Decisions › Pricing trade-off explains a net of exactly zero when the price and the cost are the same imported schedule.
- Security Test Lab step inputs wrote session times as "2021-12-29 11:04:57"; they now read "29 Dec 2021 11:04:57".
"""
from pathlib import Path

import math

from app.platform import operations, recommendations, time_machine_service, workspaces

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / "ios" / "EVIntelligence" / "EVIntelligence"
MOD = (IOS / "Screens" / "PlatformModules.swift").read_text()
PUBLISHED_TITLE = "A high-resolution electric vehicle charging transaction dataset with multidimensional features in China"


def _summary_view() -> str:
    return MOD.split("private struct EnergyAndEmissionsSummary: View {")[1].split("\n}\n")[0]


def test_co2e_tile_is_energy_times_factor():
    view = _summary_view()
    assert "let totalCO2 = factor.map { totalEnergy * $0 }" in view
    assert 'value: totalCO2.map(PlatJSON.format) ?? "—", unit: "kg"' in view
    assert '"co2e_kg"' not in view  # no longer adds up the rows' rounded CO2e values


def test_rounded_daily_co2e_can_disagree_with_energy_times_factor():
    # Why the tile changed. The backend sends each day as round(energy, 1) and round(energy x factor, 1)
    # (operations.sustainability). 14 days of 1.26 kWh at 0.5617 kg/kWh:
    factor, days = 0.5617, [1.26] * 14
    energy_tile = sum(round(e, 1) for e in days)                  # 14 x 1.3 = 18.2 kWh shown
    old_tile = sum(round(e * factor, 1) for e in days)           # 14 x 0.7 = 9.8 kg (old tile)
    new_tile = energy_tile * factor                              # 18.2 x 0.5617 = 10.2 kg (new tile)
    assert f"{old_tile:.1f}" != f"{energy_tile * factor:.1f}"    # old: a reader's check of energy x factor fails
    assert f"{new_tile:.1f}" == f"{18.2 * 0.5617:.1f}"           # new: it always holds


def test_both_sustainability_screens_use_the_summary():
    assert MOD.count("EnergyAndEmissionsSummary(rows:") == 2


def test_jiaxing_dataset_uses_published_title():
    assert workspaces.JIAXING_SOURCE["dataset_name"] == PUBLISHED_TITLE
    assert workspaces.JIAXING_SOURCE["citation_doi"] == "10.1038/s41597-025-04982-1"
    for code in workspaces.SESSION_WORKSPACES:
        assert workspaces.WORKSPACES[code]["source"]["dataset_name"] == PUBLISHED_TITLE


def test_provenance_guide_cites_the_same_title():
    guide = (ROOT / "docs" / "DATA_PROVENANCE_GUIDE.md").read_text()
    assert PUBLISHED_TITLE in guide
    assert "*EV charging transaction dataset with multidimensional features*" not in guide


def test_done_message_is_cleared_by_a_new_action_and_by_changing_screen():
    store = (IOS / "PlatformStore.swift").read_text()
    act = store.split("private func act<")[1].split("do {")[0]
    assert "actionMessage = nil" in act          # e.g. running a scenario no longer shows "Forecast snapshot saved."
    root = (IOS / "RootView.swift").read_text()
    on_change = root.split(".onChange(of: appState.selectedTab)")[1].split(".task {")[0]
    assert "platform.actionMessage = nil" in on_change and "ops.actionMessage = nil" in on_change


def test_time_machine_scope_is_shown_in_words():
    assert '\\(d["scope"]?.string ?? "")' not in MOD
    assert '\\(r["scope"]?.string ?? "")' not in MOD
    assert MOD.count("scopeText(") == 3              # the helper and its two uses
    assert '"recorded": "Recorded periods"' in MOD   # the same words as the Evidence picker
    assert 'Text("Recorded periods").tag("recorded")' in MOD


def test_smappee_note_only_in_ku():
    assert "Smappee" in time_machine_service.journal_note("KU")
    for code in workspaces.ORDER:
        if code != "KU":
            assert "Smappee" not in time_machine_service.journal_note(code)


def test_emission_factor_recommendation_quotes_source_once():
    for code in ("MALL", "KU"):
        ef = workspaces.EMISSION_DEFAULTS[code]
        settings = {"emission_factor_kg_per_kwh": ef["kg_per_kwh"], "emission_factor_year": ef["year"],
                    "emission_factor_source": ef["source"], "emission_factor_class": ef["class"]}
        why = recommendations._sustainability(code, {"settings": settings})[0]["why"]
        assert why.count(ef["source"].rstrip(".")) == 1
        assert ".," not in why and "., " not in why and not why.endswith("..")
        assert f"(reference year {ef['year']})" in why


def _swift(*parts: str) -> str:
    return (IOS.joinpath(*parts)).read_text()


def test_live_site_keeps_polling_after_a_refused_first_load():
    task = _swift("RootView.swift").split(".task {", 1)[1]
    assert task.index("await appState.applySavedToken()") < task.index("await platform.refreshWorkspace()")
    assert "func applySavedToken() async" in _swift("AppState.swift")
    poll = _swift("PlatformStore.swift").split("func startOpsPolling()", 1)[1].split("func stopOpsPolling()", 1)[0]
    assert "if self.workspace.value == nil { await self.refreshWorkspace() }" in poll


def test_break_even_amount_is_never_negative_zero():
    for v in (-0.001, -0.004, -0.0):
        r = operations._r(v)
        assert r == 0 and math.copysign(1.0, r) == 1.0
    assert operations._r(-0.006) == -0.01                     # real negatives keep their sign
    fmt = _swift("PlatformModels.swift").split("static func format(_ n: Double) -> String {", 1)[1].split("\n    }\n", 1)[0]
    assert 's.hasPrefix("-") && s.dropFirst().allSatisfy({ "0.,".contains($0) })' in fmt


def test_cancelled_loads_are_not_reported_as_failures():
    assert "static func isCancellation(_ error: Error) -> Bool" in _swift("APIClient.swift")
    assign = _swift("SecurityStore.swift").split("private func assign<T>", 1)[1].split("private func get<", 1)[0]
    assert assign.index("if APIError.isCancellation(error) { return }") < assign.index("actionError = message(error)")


def test_layout_fixes_found_while_recording():
    decisions = _swift("Screens", "DecisionSupportViews.swift")
    assert "chargers(h).frame(maxWidth: .infinity)" not in decisions          # no longer squeezed beside the pricing table
    assert "arrivals not served (every charger busy)" in decisions
    finance = _swift("Screens", "OperationsViews.swift").split("private struct FinanceTrendChart", 1)[1].split("// MARK:", 1)[0]
    assert finance.count('unit: f.period == "day" ? .hour : .day') == 2     # bars and the cost line use the same slot
    assert ".disabled(!navigable(a.key))" not in _swift("Screens", "SecurityCenterView.swift")


def test_charger_table_follows_the_live_pill():
    store = _swift("PlatformStore.swift").split("func refreshInfrastructureLive() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "guard mode == .operations, infrastructure.value != nil, !infrastructureTickInFlight else { return }" in store
    assert "infrastructure = .loaded(v)" in store and ".failed" not in store     # a failed tick keeps the shown table
    infra = MOD.split('ModuleScaffold(title: "Infrastructure"', 1)[1].split("private func chargerTable", 1)[0]
    assert ".onChange(of: platform.lastOpsUpdate) { _, _ in Task { await platform.refreshInfrastructureLive() } }" in infra
    table = MOD.split("private func chargerTable(_ v: PlatJSON) -> some View {", 1)[1].split("private var scenario", 1)[0]
    assert "let live = platform.mode == .operations ? platform.ops.value : nil" in table
    assert 'Text("\\(o.counts.charging) charging · \\(o.counts.available) available")' in table   # the pill's counts
    assert '(liveCharger[id]?.status ?? a["status"]?.string) == "CHARGING"' in table


def test_charger_today_tiles_count_completed_sessions():
    import inspect
    src = inspect.getsource(operations.charger_detail)
    assert 'PlatOpsSession.status == "COMPLETED"' in src and 'today = [r for r in week if r["completed_at"] > day0]' in src
    view = _swift("Screens", "DecisionSupportViews.swift").split("private func content(_ d: PlatOpsChargerDetail)", 1)[1]
    assert 'MetricTile(label: "Completed today"' in view and 'label: "Revenue · completed today"' in view
    assert 'label: "Sessions today"' not in view and 'label: "Revenue today"' not in view
    assert 'accruing" } : nil' in view



SOURCE_CLOCK_VIEWS = {
    ("Screens", "PlatformModules.swift"): ["RecordedActivityCharts", "HistoricalFinanceDetail", "CO2Chart",
                                          "ChargerDrilldownPanel", "ForecastVintagesPanel"],
    ("Screens", "PlatformComponents.swift"): ["PlatExecutiveChart"],
    ("Screens", "DecisionSupportViews.swift"): ["ChargerHourlyChart", "RecordedChargerHistory", "TimelineChart"],
    ("Screens", "OperationsViews.swift"): ["FinanceTrendChart"],
}


def test_source_time_charts_plot_the_source_wall_clock():
    comp = _swift("Screens", "PlatformComponents.swift")
    helper = comp.split("static func chartDate(_ s: String?) -> Date? {", 1)[1].split("\n    }\n", 1)[0]
    assert "guard let d = parse(s) else { return nil }" in helper
    assert "d.addingTimeInterval(-TimeInterval(TimeZone.current.secondsFromGMT(for: d)))" in helper
    assert "sourceClock" not in comp
    for parts, views in SOURCE_CLOCK_VIEWS.items():
        src = _swift(*parts)
        for v in views:
            decl = next(k for k in (f"struct {v}: View", f"struct {v}<") if k in src)
            block = src.split(decl, 1)[1].split("\n}\n", 1)[0]
            assert "PlatDate.chartDate(" in block and "PlatDate.parse(" not in block, v
    tm = MOD.split("@ViewBuilder private func comparison(_ d: PlatJSON) -> some View {", 1)[1].split("Recommended:", 1)[0]
    assert "PlatDate.chartDate(" in tm and "PlatDate.parse(" not in tm and "timeZone" not in tm


def test_home_completed_count_and_energy_wording():
    import inspect
    src = inspect.getsource(operations)
    assert "sessions completed today (" not in src                     # energy no longer attributed to completed sessions
    assert "done_text = f\"{n_done} session{'' if n_done == 1 else 's'} completed today\"" in src
    assert "kWh delivered so far today; {done_text}." in src
    assert '"session" if stt["counts"]["charging"] == 1 else "sessions"' in src



def test_session_timeline_is_live_and_ordered():
    store = _swift("PlatformStore.swift").split("func refreshTimelineLive(hours: Int) async {", 1)[1].split("\n    }\n", 1)[0]
    assert "guard mode == .operations, timeline.value != nil, !timelineTickInFlight else { return }" in store
    dsv = _swift("Screens", "DecisionSupportViews.swift")
    assert ".onChange(of: platform.lastOpsUpdate) { _, _ in Task { await platform.refreshTimelineLive(hours: hours) } }" in dsv
    chart = dsv.split("private struct TimelineChart: View {", 1)[1].split("\n}\n", 1)[0]
    assert ".chartYScale(domain: t.chargers)" in chart


def test_hourly_charts_plot_completed_hours_only():
    import inspect
    src = inspect.getsource(operations.home)
    assert 'for x in series\n' in src and 'if not x["partial"]]' in src     # Home chart drops the hour in progress
    ops = _swift("Screens", "OperationsViews.swift")
    assert "actual: f.history.filter { $0.partial != true }.map {" in ops        # Forecasting chart
    assert "versus normal" not in ops and '"above" : "below"' in ops
    hourly = _swift("Screens", "DecisionSupportViews.swift").split("private struct ChargerHourlyChart: View {", 1)[1].split("\n}\n", 1)[0]
    assert "guard p.partial != true," in hourly                                  # charger detail bars


def test_forecast_chart_notes_match_the_drawn_line():
    import inspect
    from app.platform import services
    chart = _swift("Screens", "PlatformComponents.swift").split("struct PlatExecutiveChart: View {", 1)[1].split("\n}\n", 1)[0]
    assert "AreaMark(" in chart and "dash: [6, 4]" in chart          # the chart does draw a linking line and band
    for src in (inspect.getsource(operations), inspect.getsource(services), _swift("Screens", "OperationsViews.swift")):
        assert "never joined into a curve" not in src and "not a continuous line" not in src
        assert "not one continuous curve" not in src
    assert "the dashed line and band only link" in inspect.getsource(services)
    assert "dashed line and shaded band only link those points" in inspect.getsource(operations)


def test_prices_keep_four_decimals_and_partial_day_is_labelled():
    models = _swift("PlatformModels.swift")
    rate = models.split("static func formatRate(_ n: Double) -> String {", 1)[1].split("\n    }\n", 1)[0]
    assert "f.maximumFractionDigits = 4" in rate
    assert "f.minimumFractionDigits = 2" in rate                          # "¥0.00/kWh" beside "¥0.761/kWh", not "¥0/kWh"
    assert 'signed(PlatJSON.formatRate(amount), currency) + "/kWh"' in _swift("Screens", "PlatformComponents.swift")
    table = _swift("Screens", "TariffViews.swift").split("struct ScheduleTable: View {", 1)[1].split("\n}\n", 1)[0]
    assert "PlatJSON.formatRate(p.price))/kWh" in table and "PlatJSON.format(p.price)" not in table
    assert '"Energy delivered × emission factor; the last bar is today so far"' in MOD


def test_tariff_comparison_covers_the_whole_day():
    view = _swift("Screens", "TariffViews.swift").split("struct CompareReferenceView", 1)[1]
    assert "$0.hour == 23" in view and "hour: 24" in view      # the 23:00 rate is held to 24:00
    assert ".chartXScale(domain: 0...24)" in view


def test_lab_hour_is_source_local_with_utc_and_labels_keep_their_case():
    sec = _swift("Screens", "SecurityCenterView.swift")
    lab = sec.split("static func labHour(_ iso: String?, basis: String?) -> String {", 1)[1].split("\n    }\n", 1)[0]
    assert "source local (" in lab and "sourceTime(iso)" in lab
    demo = _swift("Screens", "SecurityDemoResearchViews.swift")
    assert "SecUI.labHour(h, basis: i.timeBasis)" in demo
    assert "validSteps > 0 || v > 0" in demo                    # no "0 valid inputs" on a single attack scenario
    basis = _swift("SecurityModels.swift").split("static func timeBasis(_ raw: String?) -> String? {", 1)[1].split("\n    }\n", 1)[0]
    assert "raw.capitalized" not in basis


def test_home_pill_uses_the_home_snapshot():
    comp = _swift("Screens", "PlatformComponents.swift")
    assert "OpsStatusPill(snapshot: liveSnapshot)" in comp and "snapshot?.counts ?? o.counts" in comp
    assert "liveSnapshot: platform.home.value?.operations" in _swift("Screens", "PlatformHomeView.swift")


def test_finance_trend_has_every_period():
    import inspect
    src = inspect.getsource(operations.finance)
    assert 'buckets[k] = {"period": k, "sessions": 0' in src
    ops = _swift("Screens", "OperationsViews.swift")
    assert "the last bar is the hour in progress" in ops
    assert "the first bar is part of a day, the last is today so far" in ops    # 7 x 24 h starts mid-day


def test_finance_free_charging_and_session_table_headers():
    ops = _swift("Screens", "OperationsViews.swift")
    assert '"Charge", "How it ended"]' in ops and '"Charge", "End"]' not in ops
    assert 'label: "No energy", count: fp.noEnergySessions ?? 0' in ops


def test_money_has_two_fixed_decimals():
    models = _swift("PlatformModels.swift")
    assert "static func formatMoney(_ n: Double) -> String { formatFixed(n, digits: 2) }" in models
    fixed = models.split("static func formatFixed(_ n: Double, digits: Int) -> String {", 1)[1].split("\n    }\n", 1)[0]
    assert "f.minimumFractionDigits = digits" in fixed and "f.maximumFractionDigits = digits" in fixed
    assert 'allSatisfy({ "0.,".contains($0) })' in fixed                  # never "-0.00"
    comp = _swift("Screens", "PlatformComponents.swift")
    assert "return signed(PlatJSON.formatMoney(amount), currency)" in comp
    # The minus goes before the symbol: "-¥7,150.98" (Net of free charging), not "¥-7,150.98".
    assert 'number.hasPrefix("-") ? "-\\(symbol(currency))\\(number.dropFirst())"' in comp
    # Home's revenue tile (a KPI with unit "CNY") read "474.2 CNY" while Activity read "¥323.63".
    home = _swift("Screens", "PlatformHomeView.swift")
    assert "if let v = kpi.value, let u = kpi.unit, PlatformCurrency.isCode(u) {" in home
    assert "ValueWithUnit(value: PlatformCurrency.money(v, u), unit: nil, font: DS.Typography.kpi)" in home


def test_energy_table_columns_have_fixed_decimals():
    """The session table read "20.9 kWh" beside "36.97 kWh" and "0 kWh"; the per-charger table "810.5" beside "96.9"."""
    ops = _swift("Screens", "OperationsViews.swift")
    assert 'Text("\\(PlatJSON.formatFixed(s.energyKwh ?? 0, digits: 2)) kWh").font(.caption.monospacedDigit())' in ops
    assert 'Text("\\(PlatJSON.formatFixed(c.energyKwh ?? 0, digits: 1)) kWh").font(.caption.monospacedDigit())' in ops
    assert 'Text("\\(PlatJSON.format(s.energyKwh ?? 0)) kWh").font(.caption.monospacedDigit())' not in ops
    assert 'Text("\\(PlatJSON.formatFixed(p.p50 ?? 0, digits: 1)) kWh")' in ops                     # forecast table
    # its range read "24.98–99.75" above "42.1–103.8"
    assert 'Text("\\(PlatJSON.formatFixed(p.p10 ?? 0, digits: 1))–\\(PlatJSON.formatFixed(p.p90 ?? 0, digits: 1))")' in ops
    # Decisions › Charger optimisation read "1,727.1 kWh" beside "1,398 kWh" and "814 kWh".
    assert 'Text("\\(PlatJSON.formatFixed(c.energyKwhWeek ?? 0, digits: 1)) kWh")' in _swift("Screens", "DecisionSupportViews.swift")
    assert 'a["energy_kwh_last_24h"]?.double.map { PlatJSON.formatFixed($0, digits: 1) }' in MOD     # Infrastructure chargers
    assert "let cells = scenarioCells(kv.1)" in MOD and "if fractional, let d = v.double { return PlatJSON.formatFixed(d, digits: 1) }" in MOD
    # Sustainability's two comparison bars read "752.1 kg · 1,339 kWh" above "760.6 kg · 1,354.1 kWh".
    assert '"\\(PlatJSON.formatFixed($0, digits: 1)) kg · \\(PlatJSON.formatFixed(r.kwh, digits: 1)) kWh"' in MOD
    import re
    for name in ("OperationsViews.swift", "DecisionSupportViews.swift", "PlatformModules.swift"):
        cells = re.findall(r'Text\("\\\(PlatJSON\.format\([^)]*\)\) kWh"\)\.font\(\.caption\.monospacedDigit', _swift("Screens", name))
        assert not cells, (name, cells)                                   # no table energy cell drops its decimals


def test_time_machine_dates_are_readable():
    tm = MOD
    assert 'Text("Cutoff: \\(PlatDate.text(d["origin"]?.string, style: "d MMM yyyy HH:mm"))' in tm
    assert 'Text(tmTarget(p["target"]?.string, period: d["period"]?.string))' in tm
    assert 'Text("Target \\(p["target"]?.string ?? "")")' not in tm
    # Before the reveal there is no error yet: no "error — kWh"; the forecast carries its own unit.
    assert '· error \\(number(p["errors"]?[name])) kWh").font(.caption)' not in tm
    assert 'Text("\\(name): \\(number(p["predictions"]?[name])) kWh" + (p["errors"]?[name]?.double != nil' in tm


def test_bias_is_actual_minus_forecast_everywhere():
    """The live "Forecast versus outcome" table showed forecast − actual as an unsigned "2.98" under "Bias", while the
    KU and forecast-history screens show actual − forecast with a sign and kWh: the same word meant opposite signs."""
    from datetime import datetime, timedelta

    import numpy as np

    from app.platform import forecasting as F
    from app.platform.providers import Period

    t0 = datetime(2020, 1, 1)
    per = [Period(t0 + timedelta(days=d), t0 + timedelta(days=d + 1), 100 + 30 * math.sin(d / 7 * 2 * math.pi) + d * 0.5,
                  10, t0 + timedelta(days=d + 1)) for d in range(400)]
    bt = F.backtest(per, "DAY")                     # demand keeps rising, so a seasonal-profile forecast runs low
    checked = 0
    for m in bt["metrics"]:
        rows = [x for x in bt["rows"] if x["horizon"] == m["horizon"]]
        if rows:
            assert m["bias"] > 0
            assert math.isclose(m["bias"], float(np.mean([x["actual"] - x["p50"] for x in rows])), rel_tol=1e-9)
            checked += 1
    assert checked
    ops_py = (ROOT / "app" / "platform" / "operations.py").read_text()
    assert '"bias": _r(np.mean([f.actual - f.p50 for f in xs]), 2)' in ops_py
    assert "f.p50 - f.actual" not in ops_py
    assert "Bias is actual − forecast (P50)" in ops_py              # said under the table
    assert '"bias": float(np.mean(a - p))' in (ROOT / "app" / "platform" / "forecasting.py").read_text()
    ops = _swift("Screens", "OperationsViews.swift")
    assert '"MAE (kWh)", "WAPE", "Bias (kWh)", "P10–P90 coverage"' in ops
    assert 'Text(e.bias.map { ($0 < 0 ? "−" : "+") + PlatJSON.formatFixed(abs($0), digits: 2) } ?? "—")' in ops
    assert 'Text(e.mae.map { PlatJSON.formatFixed($0, digits: 2) } ?? "—")' in ops


def test_every_module_loads_its_recommendations_when_it_opens():
    # An empty strip is an empty Group, which never runs its .task, so strips stayed blank until something else
    # loaded them. ModuleContent loads the module's recommendations each time a screen opens; the poller keeps the
    # visible strip (or the Decisions hub) current as the virtual site moves.
    root = _swift("RootView.swift")
    assert ".task(id: tab) { await platform.screenChanged(to: tab) }" in root
    store = _swift("PlatformStore.swift")
    assert "func screenChanged(to tab: MainTab) async" in store
    assert "await self.refreshVisibleDecisionSupport()" in store
    import re
    strips = set()
    for f in (ROOT / "ios" / "EVIntelligence" / "EVIntelligence" / "Screens").glob("*.swift"):
        strips |= set(re.findall(r'RecommendationsStrip\(module: "(\w+)", tab: \.(\w+)\)', f.read_text(encoding="utf-8")))
    assert len(strips) == 8, strips
    for module, tab in strips:
        assert f'case .{tab}: return "{module}"' in store, (module, tab)


def test_an_expired_sign_in_returns_to_the_sign_in_screen():
    # Sign-ins last 8 hours (EVISION_TOKEN_TTL_SECONDS). A saved, expired token used to leave the app on every screen
    # with "Backend unreachable — check that EVision is running", which is the wrong advice.
    assert 'TOKEN_TTL_SECONDS = int(os.getenv("EVISION_TOKEN_TTL_SECONDS", "28800"))' in (ROOT / "app" / "main.py").read_text()
    state = _swift("AppState.swift")
    assert "} catch APIError.badResponse(let status, let detail) where status == 401 {" in state
    assert "endExpiredSession(APIError.badResponse(status, detail))" in state
    assert "loginErrorKind = .sessionExpired" in state
    login = _swift("Screens", "LoginView.swift")
    assert 'case .sessionExpired: return "Your sign-in has expired"' in login
    assert "Sign-ins last 8 hours" in login


def test_metric_tiles_in_a_row_have_the_same_height():
    # A captionless tile ("Available Chargers", the Decisions priority counts) was shorter than its captioned
    # neighbours and sat lower in the row.
    ds = _swift("DesignSystem.swift")
    tile = ds[ds.index("struct MetricTile: View"):ds.index("struct KeyValueRow: View")]
    assert 'Text(caption ?? " ")' in tile
    assert "if let caption {" not in tile


def test_card_grids_align_their_cells_at_the_top():
    # A taller card (a two-line caption) must not push its shorter neighbours down to the row's vertical centre.
    import re
    for f in (ROOT / "ios" / "EVIntelligence" / "EVIntelligence").rglob("*.swift"):
        for line in f.read_text(encoding="utf-8").splitlines():
            if "GridItem(.adaptive" in line:
                assert "alignment:" in line, (f.name, line.strip())


def test_live_charger_energy_has_fixed_decimals():
    # A charging post read "13.8 kWh" beside "39.32 kWh" and "1 kWh"; the live tiles jumped between "138" and "138.4".
    ops = _swift("Screens", "OperationsViews.swift")
    assert 'Text("\\(PlatJSON.formatFixed(s.energyKwh ?? 0, digits: 2)) kWh")' in ops
    assert 'value: PlatJSON.formatFixed(o.today.energyKwh ?? 0, digits: 1), unit: "kWh"' in ops
    assert 'PlatJSON.formatFixed(charger.energyKwh ?? 0, digits: 2)) kWh"' in _swift("Screens", "PlatformHomeView.swift")
    assert 'caption: "\\(PlatJSON.formatFixed(d.today.energyKwh ?? 0, digits: 2)) kWh")' in _swift("Screens", "DecisionSupportViews.swift")
    for name in ("OperationsViews.swift", "PlatformHomeView.swift", "DecisionSupportViews.swift"):
        assert 'PlatJSON.format(s.energyKwh' not in _swift("Screens", name)
        assert 'PlatJSON.format(charger.energyKwh' not in _swift("Screens", name)


def test_unsaved_workspace_settings_are_not_called_version_0():
    assert '"is_default": True' in (ROOT / "app" / "platform" / "config_store.py").read_text()
    mods = _swift("Screens", "PlatformModules.swift")
    assert 'v["is_default"]?.bool == true ? "Default settings · not saved yet"' in mods


def test_account_settings_describe_this_workspace():
    # The Mall uses recorded sessions; the sheet described the retired fictional Mall simulator to every workspace, showed
    # the KU site id after a relaunch, and carried an internal QA note.
    s = _swift("Screens", "SettingsView.swift")
    assert "Fictional charging facility" not in s and "SIMULATED — MALL USE CASE" not in s
    assert "XCODE BUILD REQUIRED" not in s and "visual QA" not in s
    assert 'Section("Data labels used in this workspace")' in s
    assert 'LabeledContent("HISTORICAL RECORDED SESSION"' in s
    assert 'Button("Sign out", role: .destructive)' in s
    assert '@AppStorage("siteId") var siteId: String = "KU_MAIN"' in _swift("AppState.swift")
    assert '"site_id": "MALL_HIST_SITE"' in (ROOT / "app" / "main.py").read_text()


def test_session_percentiles_have_fixed_decimals():
    # "P10 0 · P90 35.01" beside "Energy P50 15.09 kWh".
    mods = _swift("Screens", "PlatformModules.swift")
    assert 'caption: "P10 \\(fixedStat(st["energy_kwh"]?["p10"], 2)) · P90 \\(fixedStat(st["energy_kwh"]?["p90"], 2))")' in mods
    assert 'value: fixedStat(st["energy_kwh"]?["p50"], 2), unit: "kWh"' in mods
    assert 'st["energy_kwh"]?["p10"]?.displayText' not in mods


def test_time_machine_hybrid_line_adds_up_on_screen():
    # "Hybrid: 2313.35 kWh" above "Hybrid = seasonal 2210.61 + ML correction 102.75" (2313.36), and "+ ML correction -126.74".
    mods = _swift("Screens", "PlatformModules.swift")
    assert "Text(hybridEquation(seasonal: seasonal, correction: correction))" in mods
    assert '+ ML correction \\(String(format: "%.2f", correction))' not in mods
    assert 'let shown = (Double(String(format: "%.2f", raw)) ?? raw) - (Double(seasonalText) ?? seasonal)' in mods
    assert 'return v < 0 && text != "0.00" ? "−\\(text)" : text' in mods
    # The line mirrors the backend's hybrid, floor included.
    assert "MODELS[2]: max(0., base+correction)" in (ROOT / "app" / "platform" / "time_machine.py").read_text()
    assert "floored at 0 kWh" in mods

    def shown(seasonal: float, correction: float) -> str:
        raw = seasonal + correction
        c = float(f"{raw:.2f}") - float(f"{seasonal:.2f}")
        return f"{seasonal:.2f} + {'−' if c < 0 and f'{abs(c):.2f}' != '0.00' else ''}{abs(c):.2f} = {raw:.2f}"

    for seasonal, correction in [(2210.614, 102.744), (2147.77, -126.74), (2147.774, 12.636)]:
        s, rest = shown(seasonal, correction).split(" + ")
        c, total = rest.split(" = ")
        assert abs(float(s) + float(c.replace("−", "-")) - float(total)) < 1e-9


def test_counts_read_1_arrival_and_4_arrivals():
    # "4 arrival(s) found every charger busy", "1 security investigation(s) are open", "3 item(s)".
    import io
    import re
    import tokenize

    from app.wording import by_n, n_of
    assert (n_of(1, "arrival"), n_of(4, "arrival"), n_of(0, "hour")) == ("1 arrival", "4 arrivals", "0 hours")
    assert (by_n(1, "is", "are"), by_n(3, "is", "are")) == ("is", "are")
    plural = re.compile(r"[A-Za-z]\((s|es)\)(?![A-Za-z_])")
    found = set()
    for p in (ROOT / "app").rglob("*.py"):
        for tok in tokenize.generate_tokens(io.StringIO(p.read_text()).readline):
            if tok.type in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)) and plural.search(tok.string):
                found.add(p.relative_to(ROOT).as_posix())
    literal = re.compile(r'"(?:[^"\\]|\\.)*"')

    def without_interpolations(line: str) -> str:
        # Swift interpolations such as \(String(Int(s))) are code, not a plural marker.
        out, i = [], 0
        while i < len(line):
            if line.startswith("\\(", i):
                depth, i = 1, i + 2
                while i < len(line) and depth:
                    depth += {"(": 1, ")": -1}.get(line[i], 0)
                    i += 1
            else:
                out.append(line[i])
                i += 1
        return "".join(out)

    for p in IOS.rglob("*.swift"):
        for line in p.read_text().splitlines():
            if not line.strip().startswith("//"):
                if any(plural.search(s) for s in literal.findall(without_interpolations(line))):
                    found.add(p.relative_to(ROOT).as_posix())
    # Left as they are: field labels ("Serial number(s)", "input mode(s)", "meter forecast(s)") and one-off migration
    # records already written to the audit log.
    assert found <= {"app/wording.py", "app/forecasting.py", "app/ku_service.py", "app/security/migrations.py",
                     "ios/EVIntelligence/EVIntelligence/KUComponents.swift",
                     "ios/EVIntelligence/EVIntelligence/Screens/InfrastructureScreens.swift"}, found
    rec = (ROOT / "app" / "platform" / "recommendations.py").read_text()
    assert "{n_of(ap['not_served_last_24h'], 'arrival')} found every charger busy" in rec
    assert "{n_of(n, 'security investigation')} {by_n(n, 'is', 'are')} open" in rec
    assert 'func counted<T: BinaryInteger>(_ n: T, _ noun: String, _ plural: String? = nil) -> String' in _swift("DesignSystem.swift")


def test_hour_of_day_charts_stop_at_hour_23():
    # The automatic x scale ran on to about hour 30, leaving the right quarter of "Demand versus capacity" empty.
    for src in (_swift("Screens", "DecisionSupportViews.swift"), _swift("Screens", "PlatformModules.swift")):
        assert ".chartXScale(domain: -0.5...23.5)" in src
        assert ".chartXAxis { AxisMarks(values: Array(stride(from: 0, through: 21, by: 3))) }" in src


def test_time_machine_reveal_is_honest_about_missing_outcomes():
    # At the latest cutoff every target is after the end of the recorded data; revealing showed
    # "Actual: — kWh · Closest: Awaiting actual" for outcomes that can never arrive.
    mods = _swift("Screens", "PlatformModules.swift")
    assert 'Text("Closest: \\(p["winner"]?.string ?? "Awaiting actual")")' not in mods
    assert 'Text(source == "smappee" ? "Actual: not measured yet" : "Actual: none recorded for this period")' in mods
    assert 'guard source != "smappee", let end = PlatDate.parse(d["last_cutoff"]?.string) else { return 0 }' in mods
    assert ".disabled(d[\"revealed\"]?.bool == true || platform.timeMachineUpdating || (!points.isEmpty && afterData == points.count))" in mods
    assert "no outcome to reveal. Pick an earlier cutoff to score the forecasts against what happened." in mods
    # The backend's last_cutoff is the end of the recorded series (Smappee: the current hour).
    tms = (ROOT / "app" / "platform" / "time_machine_service.py").read_text()
    assert '"last_cutoff":default_origin.isoformat()' in tms
    assert 'if source == "smappee" else TM.step(max(p.end for p in per),unit,0))' in tms
    # A reveal or a new cutoff keeps the current run on screen instead of collapsing the card to a placeholder.
    store = _swift("PlatformStore.swift")
    assert 'if timeMachine.value?["source"]?.string != source { timeMachine = .loading }' in store
    assert "defer { timeMachineUpdating = false }" in store
    # The replay's assumption is labelled as one.
    assert 'Text("Assumption tested: \\(assumption)")' in mods


def test_text_fields_use_the_app_field_style():
    # `.roundedBorder` drew a black box on the navy cards ("Version name (optional)" in Tariffs).
    assert "struct DSFieldStyle: TextFieldStyle" in _swift("DesignSystem.swift")
    for p in IOS.rglob("*.swift"):
        assert ".textFieldStyle(.roundedBorder)" not in p.read_text(), p.name
    assert 'TextField("Version name (optional)", text: $draft.name).textFieldStyle(.dsField)' in _swift("Screens", "TariffViews.swift")


def test_home_revenue_caption_uses_the_currency_symbol():
    # The tile read "¥70.42" over "CNY 39.03 accruing"; Finance says "+ ¥42.63 accruing".
    ops = (ROOT / "app" / "platform" / "operations.py").read_text()
    assert "f\"+ {T.currency_symbol(cur)}{stt['today']['revenue_accruing']:,.2f} accruing\"" in ops
    assert "f\"{cur} {stt['today']['revenue_accruing']:,.2f} accruing\"" not in ops
    # The executive summary above it said "Charging revenue today CNY 238 plus CNY 8 accruing."
    assert 'f"Charging revenue today {T.currency_symbol(cur)}{(rev or 0):,.2f}"' in ops
    assert "f\" plus {T.currency_symbol(cur)}{stt['today']['revenue_accruing']:,.2f} accruing.\"" in ops
    assert 'f"{T.currency_symbol(cur)}{float(rev):,.2f} charged."' in ops
    assert "{cur} {" not in ops


def test_every_alert_category_has_its_own_advice():
    # CAPACITY, SESSIONS, OCCUPANCY, DATA and TARIFF alerts all ended in "Inspect the operational evidence."
    import re
    ops = (ROOT / "app" / "platform" / "operations.py").read_text()
    body = ops.split("def alerts(ws: str)")[1].split("\ndef ")[0]
    raised = set(re.findall(r'\badd\("[A-Z]+", "([A-Z_]+)"', body))
    advice = body.split("suggested = {")[1].split("}")[0]
    assert raised >= {"OCCUPANCY", "CAPACITY", "SESSIONS", "DATA", "TARIFF"}
    for cat in raised:
        assert f'"{cat}":' in advice, cat
    # The advice does not repeat the detail above it ("end causes are copied…" and "Set the electricity cost in
    # Finance › Electricity cost" appeared twice in one alert).
    assert "copied" not in advice
    assert body.count("Finance › Electricity cost") == 1


def test_finance_picker_and_save_caption_are_not_truncated():
    mods = _swift("Screens", "PlatformModules.swift")
    assert 'case "SOURCE_TOU": return "Imported"' in mods
    caption = mods.split('Text("Saved as a new settings version; earlier versions are kept.")')[1].split("\n")[:2]
    assert ".fixedSize(horizontal: false, vertical: true)" in "".join(caption)


def test_sustainability_forecast_co2e_and_factor_class_read_as_words_and_fixed_decimals():
    mods = _swift("Screens", "PlatformModules.swift")
    # "P10–P90 19.32–75": the upper bound lost its decimals.
    assert "PlatJSON.formatFixed((f.p90 ?? 0) * factor, digits: 2)" in mods
    # "In use: 0.5703 kg/kWh · REGIONAL_REFERENCE" showed the backend code.
    assert '\\(emissionClassText(values?["emission_factor_class"]?.string))' in mods
    assert 'case "REGIONAL_REFERENCE": return "regional reference factor"' in mods


def test_security_test_lab_says_what_it_is_and_labels_the_record_status():
    sec = _swift("Screens", "SecurityCenterView.swift")
    assert 'if startInLab { return "Controlled security scenarios on an isolated TEST stream' in sec
    demo = _swift("Screens", "SecurityDemoResearchViews.swift")
    assert '" (record status: \\(SecText.verdict(st.verdict)))"' in demo


def test_live_home_tiles_keep_one_decimal():
    # Forecast Demand read "94.7 kWh" and, a few minutes later, "80 kWh" (the formatter drops ".0").
    from app.platform.services import _kpi
    assert _kpi("k", "K", 80.0, "kWh", "b", "L", digits=1)["digits"] == 1
    assert _kpi("k", "K", 80.0, "kWh", "b", "L")["digits"] is None
    ops = (ROOT / "app" / "platform" / "operations.py").read_text()
    live = ops.split('_kpi("energy", "Energy Delivered"')[1].split("summary = [")[0]
    assert live.count("digits=1") == 3          # energy, occupancy and forecast
    assert "let digits: Int?" in _swift("PlatformModels.swift")
    assert "kpi.digits.map { PlatJSON.formatFixed(v, digits: $0) } ?? PlatJSON.format(v)" in _swift("Screens", "PlatformHomeView.swift")


def test_data_source_rows_wrap_and_tariff_rates_use_the_symbol():
    # The Data Source sheet cut "Driven by" off at "31,444 session…" and "Pricing" at "adopted scenario from…",
    # and wrote the rates as "0.3784–1.2064 CNY/kWh" where every screen says "¥0.3784/kWh".
    row = _swift("DesignSystem.swift").split("struct KeyValueRow: View {")[1].split("\n}\n")[0]
    assert ".fixedSize(horizontal: false, vertical: true)" in row
    from app.platform import tariffs as T
    tou = {"mode": "IMPORTED_TOU", "currency": "CNY", "definition": {"periods": [{"price": 0.3784}, {"price": 1.2064}]}}
    assert T.describe(tou) == "2 periods, ¥0.3784–¥1.2064/kWh (imported reference)"
    flat = {"mode": "FIXED", "currency": "CNY", "definition": {"price_per_kwh": 0.761, "service_fee_per_kwh": 0.1}}
    assert T.describe(flat) == "¥0.761/kWh + ¥0.10/kWh service fee"
    one = {"mode": "HOURLY", "currency": "CNY", "definition": {"periods": [{"price": 1.0}]}}
    assert T.describe(one) == "1 period, ¥1.00/kWh"


def test_provenance_panels_show_dates_and_identifier_lists():
    # The Data Source "Provenance and import record" showed "Latest observation 2021-12-31T23:40:47" and
    # "Imported at 2026-12-03T19:17:30.762314+04:…", and drew the post IDs 21…28 as a bar chart.
    models = _swift("PlatformModels.swift")
    assert "var jsonText: String {" in models
    assert '"ids": "IDs"' in models
    comp = _swift("Screens", "PlatformComponents.swift")
    assert ": kv.1.jsonText)" in comp.split("MetricTile(label: PlatJSON.humanize(kv.0),")[1].split("\n")[1]
    assert 'case .array(let items) where key.hasSuffix("_ids") && items.allSatisfy({ $0.double != nil }):' in comp
    assert comp.index('key.hasSuffix("_ids")') < comp.index("NumberStrip(title: title")
    assert 'Text(r[c]?.jsonText ?? "—")' in comp
    # A what-if run's occupancy per post read "0.5257" and its daily table "2022-01-01".
    assert 'asPercent: key.hasSuffix("occupancy")' in comp
    assert "asPercent && kv.1.double != nil ? Fmt.percent(kv.1.double, digits: 1) : kv.1.jsonText" in comp
    assert 'return PlatDate.text(s, style: "d MMM yyyy")' in models
    sim = (ROOT / "app" / "platform" / "simulation.py").read_text()
    assert '+ (f", multiplied by {mult:g}." if mult != 1 else "."),' in sim      # not "… × 1."
    assert '"note": ("The forecast is issued from the recorded history up to the start' in sim   # explains the gap
    # An empty object ("Rejected": {}) showed a heading with nothing under it.
    assert 'case .object(let pairs) where pairs.isEmpty:\n            KeyValueRow(label: title, value: "None")' in comp


def test_backend_sentences_write_dates_as_the_app_does():
    # Decisions evidence read "Recorded energy, last 90 days to 2021-12-31"; the screens say "31 Dec 2021".
    import re
    for p in sorted((ROOT / "app" / "platform").glob("*.py")):
        src = p.read_text()
        assert not re.search(r":%Y-%m-%d[^\"']*}", src), p.name
        assert not re.search(r'f"[^"\n]*\.date\(\)\}', src), p.name     # f"... {t.date()} ..." prints 2021-12-31
    assert 'f"Recorded energy, last 90 days to {t:%d %b %Y}: ' in (ROOT / "app" / "platform" / "services.py").read_text()


def test_time_machine_miss_heading_and_zero_net_tradeoff_are_explained():
    # "Why did it miss? 2021-12-14T00:00:00" showed the raw timestamp under headings that read "Target day 14 Dec 2021".
    assert 'Text("Why did it miss? Target day \\(PlatDate.text(miss["target"]?.string))")' in MOD
    assert 'Text("Why did it miss? \\(miss["target"]?.string' not in MOD
    # Decisions › Pricing trade-off showed the active tariff netting exactly ¥0.00 with no reason given: the price and the
    # electricity-cost estimate are the same imported schedule.
    rec = (ROOT / "app" / "platform" / "recommendations.py").read_text()
    assert "which is also the electricity-cost" in rec and 'x["cost"]["mode"] == "SOURCE_TOU" and C._is_reference(ws, x["tariff"])' in rec


def test_security_lab_inputs_write_dates_as_the_app_does():
    # Test Lab step "Input: source line 96997 · post 28 · start 2021-12-29 11:04:57" used str(datetime).
    demo = (ROOT / "app" / "security" / "demo.py").read_text()
    assert 'str(orig["start_at"])' not in demo and 'str(impl["end_at"])' not in demo
    assert '"start": f"{orig[\'start_at\']:%d %b %Y %H:%M:%S}"' in demo
