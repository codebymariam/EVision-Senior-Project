import Charts
import SwiftUI

// v21.0 — the unified modules (Activity, Insights, Forecasting, Infrastructure, Decisions, Finance, Sustainability, Alerts,
// Settings). The same screens serve all five workspaces; what a workspace's data cannot support is explained by the server
// and shown here verbatim — never filled in.

// MARK: - Workspace deep views (existing KU / External Research screens stay reachable)

/// Opens the workspace's existing detailed screen (KU campus tools, External Research virtual site / research data) in a
/// sheet with its own Close button (those screens hide their navigation bar).
struct WorkspaceDeepLink<Destination: View>: View {
    let title: String
    let detail: String
    @ViewBuilder let destination: () -> Destination
    @State private var open = false

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: DS.Spacing.s) {
                IconChip(symbol: "square.stack.3d.up", tint: DS.Palette.teal, size: 32)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Text(detail).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                Image(systemName: "arrow.up.forward.square").font(.callout).foregroundStyle(DS.Palette.inkTertiary)
            }
            .dsCard()
        }
        .buttonStyle(.plain)
        .sheet(isPresented: $open) {
            NavigationStack { destination() }
                .overlay(alignment: .topTrailing) {
                    Button { open = false } label: {
                        Image(systemName: "xmark.circle.fill").font(.title2).foregroundStyle(DS.Palette.inkSecondary)
                            .frame(width: DS.Layout.minTouch, height: DS.Layout.minTouch)
                    }
                    .accessibilityLabel("Close")
                    .padding(DS.Spacing.s)
                }
        }
    }
}

// MARK: - Activity (virtual site · session timeline · recorded history · replay)

struct PlatformActivityView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore
    @State private var showRecorded = false
    @State private var showReplay = false

    var body: some View {
        ModuleScaffold(title: "Activity", subtitle: "Active charging sessions, charger availability and recorded history", content: { wide in
            OpsActivityPanel(wide: wide)
            RecommendationsStrip(module: "activity", tab: .activity)
            SessionTimelineCard()

            DisclosureGroup(isExpanded: $showRecorded) {
                LoadView(state: platform.historicalInsights, title: "Recorded charging history unavailable",
                         retry: { Task { await platform.refreshHistoricalInsights() } }) { v in
                    RecordedActivityCharts(data: v)
                }
            } label: {
                Label("Recorded charging history", systemImage: "clock.arrow.circlepath")
                    .font(DS.Typography.body.weight(.semibold))
            }
            .dsCard()

            DisclosureGroup(isExpanded: $showReplay) {
                Text("Step through recorded sessions on a playback clock. This does not change the virtual site or any recorded data.")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                ReplayPanel(wide: wide)
            } label: {
                Label("Historical replay", systemImage: "play.circle")
                    .font(DS.Typography.body.weight(.semibold))
            }
            .dsCard()

            if app.isKU {
                WorkspaceDeepLink(title: "KU campus activity (monthly meter records)", detail: "The KU meter and live screens.") { LiveView() }
            } else if app.isExternalResearch {
                WorkspaceDeepLink(title: "Research charging activity", detail: "Research records and virtual site analysis.") { LiveView() }
            }
        }, onRefresh: {
            await platform.refreshOps()
            await platform.refreshHistoricalInsights()
            await platform.refreshRecs("activity")
            if showReplay { await platform.refreshReplay() }
        })
        .task {
            await platform.refreshOps()
            await platform.refreshHistoricalInsights()
        }
        .onChange(of: showReplay) { _, opened in
            if opened { Task { await platform.refreshReplay() } }
        }
    }
}

/// Recorded history as charts (v21.0's content, now drawn): daily energy, monthly energy and sessions, KU monthly meter
/// readings and research daily energy. The source values stay available under "Source details".
struct RecordedActivityCharts: View {
    let data: PlatJSON
    var showDetails = true
    @State private var details = false

    private struct P: Identifiable { let id: Int; let date: Date; let v: Double; let n: Double? }

    var body: some View {
        let daily = (data["daily_energy"]?.array ?? []).enumerated().compactMap { i, r -> P? in
            guard let d = PlatDate.chartDate(r["date"]?.string) else { return nil }
            return P(id: i, date: d, v: r["energy_kwh"]?.double ?? 0, n: r["sessions"]?.double)
        }
        let monthly = (data["monthly"]?["rows"]?.array ?? []).enumerated().compactMap { i, r -> P? in
            guard let d = PlatDate.chartDate(r["month"]?.string) else { return nil }
            return P(id: i, date: d, v: r["energy_kwh"]?.double ?? 0, n: r["sessions"]?.double)
        }
        let periods = (data["periods"]?.array ?? []).enumerated().compactMap { i, r -> P? in
            guard let d = PlatDate.chartDate(r["period_start"]?.string) else { return nil }
            return P(id: i, date: d, v: r["energy_kwh"]?.double ?? 0, n: nil)
        }
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            if let l = data["as_of_label"]?.string { Text(l).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
            if !daily.isEmpty {
                ChartCard(title: "Daily energy", subtitle: "Recorded sessions, last \(daily.count) recorded days", badge: "kWh", badgeTone: .info) { _ in
                    Chart(daily) { p in
                        AreaMark(x: .value("Day", p.date, unit: .day), y: .value("kWh", p.v)).foregroundStyle(DS.Palette.teal.opacity(0.18))
                        LineMark(x: .value("Day", p.date, unit: .day), y: .value("kWh", p.v)).foregroundStyle(DS.Palette.teal)
                    }
                }
            }
            if !monthly.isEmpty {
                ChartCard(title: "Monthly energy and sessions", subtitle: "Recorded; attributed to the session end month", badge: "kWh", badgeTone: .info,
                          legend: [LegendItem(label: "Energy (kWh)", color: DS.Palette.teal), LegendItem(label: "Sessions", color: DS.Palette.blue)]) { _ in
                    Chart(monthly) { p in
                        BarMark(x: .value("Month", p.date, unit: .month), y: .value("kWh", p.v)).foregroundStyle(DS.Palette.teal)
                        if let n = p.n {
                            LineMark(x: .value("Month", p.date, unit: .month), y: .value("Sessions (scaled ×10)", n * 10))
                                .foregroundStyle(DS.Palette.blue).symbol(.circle)
                        }
                    }
                }
                Text("Sessions are drawn ×10 to share the energy axis.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
            if !periods.isEmpty && monthly.isEmpty {
                ChartCard(title: data["month_of_year"] != nil ? "Metered monthly energy" : "Recorded daily energy",
                          subtitle: data["note"]?.string, badge: "kWh", badgeTone: .info) { _ in
                    Chart(periods) { p in
                        BarMark(x: .value("Period", p.date, unit: data["month_of_year"] != nil ? .month : .day), y: .value("kWh", p.v))
                            .foregroundStyle(DS.Palette.teal)
                    }
                }
            }
            if showDetails { DisclosureGroup(isExpanded: $details) {
                JSONSectionView(title: "Recorded activity — source values", value: data,
                                hidden: ["workspace", "mode", "evidence", "as_of", "as_of_label", "daily_energy", "periods"], depth: 1)
            } label: {
                Text("Source details").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            } }
        }
    }
}

private struct ReplayPanel: View {
    let wide: Bool
    @EnvironmentObject private var platform: PlatformStore
    @State private var startText = ""

    var body: some View {
        ActionMessages()
        LoadView(state: platform.replay) { r in
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    EvidenceLabel(text: r.label ?? "HISTORICAL REPLAY — NOT LIVE")
                    Spacer()
                    if r.active { StatusBadge(text: r.status ?? "ACTIVE", tone: .warning, symbol: "play.fill") }
                }
                if r.active, let clock = r.clock {
                    Text("Replay time: \(PlatDate.text(clock, style: "d MMM yyyy, HH:mm"))")
                        .font(.title2.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    ProgressView(value: min(max(r.progress ?? 0, 0), 1))
                        .tint(DS.Palette.amber)
                    Text("Replaying \(PlatDate.text(r.start)) → \(PlatDate.text(r.end)). \(r.timeBasis ?? "")")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    Text(r.note ?? "No replay running.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
                }
                if let sp = r.sourcePeriod {
                    Text("Recorded data: \(PlatDate.text(sp.from)) – \(PlatDate.text(sp.to))").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
                controls(r)
            }
            .dsCard()
            if let series = r.series, !series.isEmpty { RevealedChart(series: series, forecasts: r.latestForecast ?? []) }
            if let raw = platform.replayRaw {
                if let act = raw["activity"] { JSONSectionView(title: "Connected at the replay clock", value: act) }
                if let ev = raw["evaluation"] { JSONSectionView(title: "Forecasts scored after their actuals were revealed", value: ev) }
            }
        }
    }

    @ViewBuilder private func controls(_ r: PlatReplay) -> some View {
        let wrap = ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) { buttons(r) }
            VStack(alignment: .leading, spacing: DS.Spacing.s) { buttons(r) }
        }
        if r.active {
            wrap
        } else {
            HStack(spacing: DS.Spacing.s) {
                TextField("Start date (YYYY-MM-DD, optional)", text: $startText)
                    .textFieldStyle(.dsField)
                    .textInputAutocapitalization(.never)
                Button {
                    let d = PlatDate.parse(startText.trimmingCharacters(in: .whitespaces))
                    Task { await platform.startReplay(at: d.map(isoDay)) }
                } label: { Label("Start replay", systemImage: "play.fill") }
                    .buttonStyle(.borderedProminent)
                    .disabled(platform.busy)
            }
            Text("Leave the date empty to start at the server's default point in the recorded data. Dates are source local time.")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
    }

    @ViewBuilder private func buttons(_ r: PlatReplay) -> some View {
        if r.period == "MONTH" {
            Button("+1 month") { Task { await platform.stepReplay(periods: 1) } }.buttonStyle(.bordered)
            Button("+3 months") { Task { await platform.stepReplay(periods: 3) } }.buttonStyle(.bordered)
        } else {
            Button("+1 hour") { Task { await platform.stepReplay(minutes: 60) } }.buttonStyle(.bordered)
            Button("+6 hours") { Task { await platform.stepReplay(minutes: 360) } }.buttonStyle(.bordered)
            Button("+1 day") { Task { await platform.stepReplay(periods: 1) } }.buttonStyle(.bordered)
            Button("+7 days") { Task { await platform.stepReplay(periods: 7) } }.buttonStyle(.bordered)
        }
        Button(role: .destructive) { Task { await platform.stopReplay() } } label: { Label("Stop", systemImage: "stop.fill") }
            .buttonStyle(.bordered)
    }

    private func isoDay(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd'T'00:00:00"
        return f.string(from: d)
    }
}

/// Revealed actuals (only periods the replay clock has passed) and the forecasts issued at the latest checkpoint.
private struct RevealedChart: View {
    let series: [PlatReplayPoint]
    let forecasts: [PlatForecastPoint]

    var body: some View {
        let chart = PlatChart(period: nil, unit: "kWh",
                              actual: series.map { PlatPoint(periodStart: $0.periodStart, value: $0.energyKwh) },
                              actualLabel: series.last?.label ?? "HISTORICAL ACTUAL (revealed)",
                              forecast: forecasts, forecastLabel: forecasts.first?.label ?? "FORECAST",
                              simulated: nil, simulatedLabel: nil,
                              note: "Only periods before the replay clock are shown. Forecasts were issued at the last checkpoint, before their actuals were known.")
        PlatExecutiveChart(chart: chart)
    }
}

struct SimulationPanel: View {
    let wide: Bool
    @EnvironmentObject private var platform: PlatformStore
    @State private var seed = 11
    @State private var days = 14
    @State private var months = 6
    @State private var multiplier = 1.0
    @State private var extraPosts = 0
    @State private var tariffId: Int? = nil

    var body: some View {
        ActionMessages()
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("New what-if scenario", subtitle: "Reproducible: the same seed and settings give the same result.", symbol: "wand.and.stars")
                Spacer()
                EvidenceLabel(text: "SIMULATED")
            }
            Stepper("Seed: \(seed)", value: $seed, in: 1...999_999)
            if platform.isSessionWorkspace {
                Stepper("Days: \(days)", value: $days, in: 1...60)
                Stepper("Hypothetical extra posts: \(extraPosts)", value: $extraPosts, in: 0...20)
            } else {
                Stepper("Months: \(months)", value: $months, in: 1...24)
            }
            HStack {
                Text("Demand multiplier: \(String(format: "%.2f", multiplier))×")
                Slider(value: $multiplier, in: 0.5...2.0, step: 0.05)
            }
            if let ts = platform.tariffs.value, !ts.versions.isEmpty {
                Picker("Scenario tariff", selection: $tariffId) {
                    Text("None (no revenue scenario)").tag(Int?.none)
                    ForEach(ts.versions) { t in Text("v\(t.version) · \(t.name)").tag(Int?.some(t.id)) }
                }
            }
            Button {
                Task {
                    await platform.runSimulation(PlatSimRequest(seed: seed, days: platform.isSessionWorkspace ? days : nil,
                                                                months: platform.isSessionWorkspace ? nil : months,
                                                                demandMultiplier: multiplier,
                                                                extraPosts: platform.isSessionWorkspace ? extraPosts : nil, tariffId: tariffId))
                }
            } label: {
                Label(platform.busy ? "Running…" : "Run what-if scenario", systemImage: "play.fill").frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(platform.busy)
            Text("Simulated values are stored separately and are never mixed with historical records or reported as measured.")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
        .task { if platform.tariffs.value == nil { await platform.refreshTariffs() } }

        LoadView(state: platform.simRuns) { list in
            if !list.runs.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("What-if scenario history", symbol: "list.bullet")
                    ForEach(list.runs.prefix(12)) { run in
                        Button { Task { await platform.loadSimRun(run.runId) } } label: {
                            HStack {
                                Text("#\(run.runId)").font(.body.monospacedDigit().weight(.semibold))
                                Text(run.kind.replacingOccurrences(of: "_", with: " ")).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                                Spacer()
                                Text(run.energyKwh.map { PlatJSON.format($0) + " kWh" } ?? "—").font(.caption.monospacedDigit())
                                Text(PlatDate.local(run.createdAt)).font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                            }
                            .frame(minHeight: 36)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        Divider()
                    }
                }
                .dsCard()
            }
        }

        if let run = platform.simRun.value {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    SectionHeader("Run #\(run.runId)", subtitle: run.model, symbol: "wand.and.stars")
                    Spacer()
                    EvidenceLabel(text: run.label)
                }
                Text("Assumptions").font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
                BulletList(items: run.assumptions)
            }
            .dsCard()
            if let s = platform.simRunRaw?["summary"] { JSONSectionView(title: "What-if scenario outcome", value: s) }
            if let ss = platform.simRunRaw?["sample_sessions"], (ss.array?.count ?? 0) > 0 {
                JSONSectionView(title: "Example scenario charging sessions", value: .object([("sessions", ss)]))
            }
            if let ev = platform.simRunRaw?["simulation_evaluation"] {
                JSONSectionView(title: "Forecast vs simulated outcome (simulation evaluation, not accuracy on real data)", value: ev)
            }
        } else if platform.simRun.isLoading {
            LoadingSkeleton().dsCard()
        }
    }
}

// MARK: - Insights (virtual site · recorded history — two local views, no global mode)

struct PlatformInsightsView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore
    @State private var view = "virtual"

    var body: some View {
        ModuleScaffold(title: "Insights", subtitle: "Demand, occupancy and session patterns — on the virtual site and in the recorded data", content: { wide in
            Picker("View", selection: $view) {
                Text("Virtual site now").tag("virtual")
                Text("Recorded history").tag("recorded")
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 420)
            RecommendationsStrip(module: "insights", tab: .insights)
            if view == "virtual" {
                LoadView(state: platform.insights, title: "Insights unavailable", retry: { Task { await platform.refreshInsights() } }) { v in
                    VirtualInsightsCharts(data: v, wide: wide)
                }
            } else {
                LoadView(state: platform.historicalInsights, title: "Recorded trends unavailable",
                         retry: { Task { await platform.refreshHistoricalInsights() } }) { v in
                    RecordedInsightsCharts(data: v, wide: wide)
                }
            }
            if app.isKU {
                WorkspaceDeepLink(title: "KU campus insights", detail: "Monthly meter analysis, coverage and evidence.") { InsightsView() }
            } else if app.isExternalResearch {
                WorkspaceDeepLink(title: "Research insights", detail: "Virtual site and research dataset analysis.") { InsightsView() }
            }
        }, onRefresh: {
            await platform.refreshInsights()
            await platform.refreshHistoricalInsights()
            await platform.refreshRecs("insights")
        })
        .task(id: platform.mode) {
            await platform.refreshInsights()
            if platform.historicalInsights.value == nil { await platform.refreshHistoricalInsights() }
        }
    }
}

private struct Cat: Identifiable { let id: Int; let name: String; let v: Double; var v2: Double? = nil }

private func barCard(_ title: String, _ subtitle: String?, unit: String, rows: [Cat], color: Color = DS.Palette.teal,
                     horizontal: Bool = false) -> some View {
    ChartCard(title: title, subtitle: subtitle, badge: unit, badgeTone: .info) { _ in
        Chart(rows) { r in
            if horizontal {
                BarMark(x: .value(unit, r.v), y: .value("Category", r.name)).foregroundStyle(color)
            } else {
                BarMark(x: .value("Category", r.name), y: .value(unit, r.v)).foregroundStyle(color)
            }
        }
    }
}

/// The virtual site's last 24 hours / 7 days: arrivals vs the usual pattern, occupancy per charger, session statistics and
/// end causes — every value from /insights?mode=operations.
struct VirtualInsightsCharts: View {
    let data: PlatJSON
    let wide: Bool

    var body: some View {
        let s = data["summary"]
        LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 170 : 140), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
            MetricTile(label: "Arrivals · 24 h", value: s?["arrivals_last_24h"]?.displayText ?? "—").dsCard()
            MetricTile(label: "Not served · 24 h", value: s?["not_served_last_24h"]?.displayText ?? "—",
                       tone: (s?["not_served_last_24h"]?.double ?? 0) > 0 ? .warning : nil).dsCard()
            MetricTile(label: "Mean occupancy · 24 h", value: Fmt.percent(s?["mean_charger_occupancy_last_24h"]?.double, digits: 0)).dsCard()
            MetricTile(label: "Busiest charger", value: s?["busiest_charger"]?.displayText ?? "—").dsCard()
            MetricTile(label: "Sessions · 7 days", value: s?["sessions_completed_last_7_days"]?.displayText ?? "—").dsCard()
        }
        if let a = data["arrivals_by_hour_last_24h"], let act = a["actual"]?.array, let exp = a["expected"]?.array {
            let rows = (0..<min(act.count, exp.count)).map { i in Cat(id: i, name: String(format: "%02d", i), v: act[i].double ?? 0, v2: exp[i].double) }
            ChartCard(title: "Arrivals by hour of day", subtitle: "Last 24 virtual hours against the usual rate for those hours",
                      badge: "arrivals", badgeTone: .info,
                      legend: [LegendItem(label: "Arrivals", color: DS.Palette.teal), LegendItem(label: "Usual (expected)", color: DS.Palette.amber)]) { _ in
                Chart(rows) { r in
                    BarMark(x: .value("Hour", r.name), y: .value("Arrivals", r.v)).foregroundStyle(DS.Palette.teal)
                    LineMark(x: .value("Hour", r.name), y: .value("Expected", r.v2 ?? 0), series: .value("S", "Expected"))
                        .foregroundStyle(DS.Palette.amber).interpolationMethod(.monotone)
                }
            }
        }
        if let occ = data["charger_occupancy_last_24h"]?.array, !occ.isEmpty {
            barCard("Charger occupancy", "Share of the last 24 virtual hours a vehicle was connected", unit: "%",
                    rows: occ.enumerated().map { i, r in Cat(id: i, name: r["charger_id"]?.string ?? "—", v: 100 * (r["occupancy"]?.double ?? 0)) })
        }
        if let st = data["session_stats_last_7_days"] {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Sessions · last 7 virtual days", subtitle: "\(st["sessions"]?.displayText ?? "—") completed sessions", symbol: "timer")
                HStack(spacing: DS.Spacing.l) {
                    MetricTile(label: "Duration P50", value: fixedStat(st["duration_minutes"]?["p50"], 1), unit: "min",
                               caption: "P10 \(fixedStat(st["duration_minutes"]?["p10"], 1)) · P90 \(fixedStat(st["duration_minutes"]?["p90"], 1))")
                    MetricTile(label: "Energy P50", value: fixedStat(st["energy_kwh"]?["p50"], 2), unit: "kWh",
                               caption: "P10 \(fixedStat(st["energy_kwh"]?["p10"], 2)) · P90 \(fixedStat(st["energy_kwh"]?["p90"], 2))")
                }
            }
            .dsCard()
        }
        if let ab = data["abnormal_endings_last_7_days"] {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Abnormal session endings", subtitle: "Last 7 virtual days \(Fmt.percent(ab["share"]?.double, digits: 0)) · recorded share \(Fmt.percent(ab["historical_share"]?.double, digits: 0))",
                              symbol: "exclamationmark.triangle")
                if let causes = ab["causes"]?.array, !causes.isEmpty {
                    Chart(Array(causes.prefix(8).enumerated()), id: \.offset) { _, c in
                        BarMark(x: .value("Sessions", c["sessions"]?.double ?? 0), y: .value("Cause", c["cause"]?.string ?? "—"))
                            .foregroundStyle(DS.Palette.amber)
                    }
                    .frame(height: CGFloat(26 * min(causes.count, 8) + 20))
                }
                if let n = ab["note"]?.string { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
            }
            .dsCard()
        }
        if let p = data["arrival_pressure"]?["note"]?.string {
            Label(p, systemImage: "info.circle").font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The recorded data (v21.0 Historical Data › Insights), drawn as charts: weekday × hour arrival heat map, hourly and weekday
/// arrivals, session statistics, monthly trend, durations, energy by post, end causes and the weather correlation.
struct RecordedInsightsCharts: View {
    let data: PlatJSON
    let wide: Bool
    @State private var details = false
    private let weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    var body: some View {
        if let l = data["as_of_label"]?.string {
            Text("\(l) · \(data["window"]?["sessions"]?.displayText ?? "") recorded sessions in the window")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        if let st = data["session_stats"] {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 170 : 140), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                MetricTile(label: "Duration P50", value: fixedStat(st["duration_minutes"]?["p50"], 1), unit: "min").dsCard()
                MetricTile(label: "Energy P50", value: fixedStat(st["energy_kwh"]?["p50"], 2), unit: "kWh").dsCard()
                MetricTile(label: "Zero-energy sessions", value: Fmt.percent(st["zero_energy_share"]?.double, digits: 0)).dsCard()
                MetricTile(label: "Average rate P50", value: fixedStat(st["average_session_rate_kw"]?["p50"], 2), unit: "kW",
                           caption: "energy ÷ connected time").dsCard()
                if let ab = data["termination"]?["abnormal_share"]?.double {
                    MetricTile(label: "Abnormal endings", value: Fmt.percent(ab, digits: 0)).dsCard()
                }
                if let r = data["weather"]?["pearson_r_temperature_vs_daily_energy"]?.double {
                    MetricTile(label: "Temperature vs energy", value: String(format: "r = %.2f", r), caption: "correlation only").dsCard()
                }
            }
        }
        if let m = data["arrivals_by_hour_weekday"]?["matrix"]?.array, !m.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("When drivers arrive", subtitle: data["arrivals_by_hour_weekday"]?["unit"]?.string ?? "Average session starts per hour",
                              symbol: "calendar")
                HeatmapGrid(rows: m.map { ($0.array ?? []).map { $0.double ?? 0 } }, rowLabels: weekdays)
            }
            .dsCard()
        }
        if wide {
            HStack(alignment: .top, spacing: DS.Spacing.l) { hourly.frame(maxWidth: .infinity); weekday.frame(maxWidth: .infinity) }
        } else {
            hourly
            weekday
        }
        if let rows = data["monthly"]?["rows"]?.array, !rows.isEmpty {
            RecordedActivityCharts(data: .object([("monthly", .object([("rows", .array(rows))]))]), showDetails: false)
        }
        if let rows = data["duration_distribution"]?.array, !rows.isEmpty {
            barCard("Session duration", "Recorded sessions by connected time", unit: "sessions",
                    rows: rows.enumerated().map { i, r in Cat(id: i, name: r["band"]?.string ?? "—", v: r["sessions"]?.double ?? 0) })
        }
        if let rows = data["posts"]?.array, !rows.isEmpty {
            barCard("Energy by charging post", "Recorded sessions in the window", unit: "kWh",
                    rows: rows.enumerated().map { i, r in Cat(id: i, name: "Post \(r["post_id"]?.displayText ?? "—")", v: r["energy_kwh"]?.double ?? 0) },
                    color: DS.Palette.cyan)
        }
        if let causes = data["termination"]?["causes"]?.array, !causes.isEmpty {
            barCard("How sessions ended", "Recorded end causes", unit: "sessions",
                    rows: causes.prefix(10).enumerated().map { i, r in Cat(id: i, name: r["cause"]?.string ?? "—", v: r["sessions"]?.double ?? 0) },
                    color: DS.Palette.amber, horizontal: true)
        }
        if let rows = data["month_of_year"]?.array, !rows.isEmpty {
            barCard("Seasonal pattern", "KU metered energy — mean by calendar month", unit: "kWh",
                    rows: rows.enumerated().map { i, r in Cat(id: i, name: monthName(Int(r["month"]?.double ?? 0)), v: r["mean_kwh"]?.double ?? 0) })
        }
        if let rows = data["hour_of_day_utc"]?.array, !rows.isEmpty {
            barCard("Research hourly demand profile", "ACN aggregate (UTC) — mean kWh by hour", unit: "kWh",
                    rows: rows.enumerated().map { i, r in Cat(id: i, name: String(format: "%02d", Int(r["hour"]?.double ?? 0)), v: r["mean_kwh"]?.double ?? 0) })
        }
        if data["periods"] != nil {
            RecordedActivityCharts(data: .object([("periods", data["periods"] ?? .null), ("month_of_year", data["month_of_year"] ?? .null),
                                                  ("note", data["note"] ?? .null)]), showDetails: false)
        }
        if let w = data["weather"]?["note"]?.string { Label(w, systemImage: "cloud.sun").font(.caption).foregroundStyle(DS.Palette.inkSecondary) }
        if let n = data["chart_note"]?.string { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
        DisclosureGroup(isExpanded: $details) {
            JSONSectionView(title: "Recorded analysis — source values", value: data,
                            hidden: ["workspace", "mode", "evidence", "as_of", "as_of_label", "arrivals_by_hour_weekday", "daily_energy"], depth: 1)
        } label: {
            Text("Source details").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
        }
        .dsCard()
    }

    @ViewBuilder private var hourly: some View {
        if let rows = data["hourly_arrivals"]?.array, !rows.isEmpty {
            barCard("Arrivals by hour", "Recorded session starts", unit: "sessions",
                    rows: rows.enumerated().map { i, r in Cat(id: i, name: String(format: "%02d", Int(r["hour"]?.double ?? 0)), v: r["sessions"]?.double ?? 0) })
        }
    }

    @ViewBuilder private var weekday: some View {
        if let rows = data["weekday_arrivals"]?.array, !rows.isEmpty {
            barCard("Arrivals by weekday", "Recorded session starts", unit: "sessions",
                    rows: rows.enumerated().map { i, r in Cat(id: i, name: weekdays[min(max(Int(r["weekday"]?.double ?? 0), 0), 6)], v: r["sessions"]?.double ?? 0) },
                    color: DS.Palette.blue)
        }
    }

    private func monthName(_ m: Int) -> String {
        let names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return (1...12).contains(m) ? names[m - 1] : "\(m)"
    }
}

/// Weekday × hour heat map with axis labels and a colour scale.
struct HeatmapGrid: View {
    let rows: [[Double]]
    let rowLabels: [String]

    var body: some View {
        let peak = max(rows.flatMap { $0 }.max() ?? 1, 0.0001)
        VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(rows.enumerated()), id: \.offset) { i, row in
                HStack(spacing: 2) {
                    Text(i < rowLabels.count ? rowLabels[i] : "").font(.caption2).foregroundStyle(DS.Palette.inkSecondary).frame(width: 30, alignment: .leading)
                    ForEach(Array(row.enumerated()), id: \.offset) { _, v in
                        RoundedRectangle(cornerRadius: 2).fill(DS.Palette.teal.opacity(0.08 + 0.92 * v / peak)).frame(height: 18)
                    }
                }
            }
            HStack {
                Text("00:00"); Spacer(); Text("06:00"); Spacer(); Text("12:00"); Spacer(); Text("18:00"); Spacer(); Text("24:00")
            }
            .font(.caption2).foregroundStyle(DS.Palette.inkTertiary).padding(.leading, 32)
            HStack(spacing: 6) {
                Text("Fewer").font(.caption2)
                LinearGradient(colors: [DS.Palette.teal.opacity(0.08), DS.Palette.teal], startPoint: .leading, endPoint: .trailing)
                    .frame(width: 120, height: 8).clipShape(Capsule())
                Text("More (peak \(PlatJSON.format(peak)))").font(.caption2)
            }
            .foregroundStyle(DS.Palette.inkTertiary)
        }
        .accessibilityLabel("Heat map of average arrivals by weekday and hour")
    }
}

// MARK: - Forecasting

struct PlatformForecastingView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore
    @State private var measure = "energy_kwh"
    @State private var selectedCharger = "SITE"
    @State private var recordedCharger = "SITE"
    @State private var recordedMeasure = "energy_kwh"
    @State private var showRecordedForecast = false

    var body: some View {
        ModuleScaffold(title: "Forecasting", subtitle: "Demand forecasts for the site and each charger — ranges, accuracy and explanations", content: { _ in
            // One consistent selector for all five logins. KU and Research can forecast virtual
            // chargers, but do not claim recorded individual charger energy in Historical mode.
            if let posts = platform.ops.value?.chargers, !posts.isEmpty {
                HStack(spacing: DS.Spacing.m) {
                    Image(systemName: "ev.charger").foregroundStyle(DS.Palette.teal)
                    Picker("Forecast scope", selection: $selectedCharger) {
                        Text("Entire site").tag("SITE")
                        ForEach(posts) { post in
                            Text(post.label).tag(post.chargerId)
                        }
                    }
                    .pickerStyle(.menu)
                    Spacer(minLength: 0)
                    if selectedCharger != "SITE" { Text("Charger forecast").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary) }
                }
                .dsCard()
            }
            if platform.isSessionWorkspace && platform.mode != .operations {
                Picker("Measure", selection: $measure) {
                    Text("Energy (kWh)").tag("energy_kwh")
                    Text("Sessions").tag("sessions")
                }
                .pickerStyle(.segmented)
            }
            if platform.mode == .operations {
                OpsForecastPanel(chargerId: selectedCharger == "SITE" ? nil : selectedCharger)
                RecommendationsStrip(module: "forecasting", tab: .forecasting)
            } else if selectedCharger == "SITE" {
                LoadView(state: measure == "sessions" ? platform.forecastSessions : platform.forecast) { f in ForecastBody(f: f) }
            } else {
                LoadView(state: platform.chargerForecast, title: "Per-charger historical forecast unavailable",
                         retry: { Task { await refreshSelection() } }) { f in ForecastBody(f: f) }
            }
            if app.isKU || app.isExternalResearch {
                ModelExplanationsCard()
            }
            if platform.mode == .operations {
                DisclosureGroup(isExpanded: $showRecordedForecast) {
                    if let posts = platform.ops.value?.chargers, !posts.isEmpty {
                        Picker("Recorded forecast scope", selection: $recordedCharger) {
                            Text("Entire site").tag("SITE")
                            ForEach(posts) { post in Text(post.label).tag(post.chargerId) }
                        }
                        .pickerStyle(.menu)
                    }
                    if platform.isSessionWorkspace {
                        Picker("Recorded forecast measure", selection: $recordedMeasure) {
                            Text("Energy (kWh)").tag("energy_kwh")
                            Text("Sessions").tag("sessions")
                        }
                        .pickerStyle(.segmented)
                    }
                    if recordedCharger == "SITE" {
                        LoadView(state: recordedMeasure == "sessions" ? platform.historicalSessionsForecast : platform.historicalForecast,
                                 title: "Recorded forecast unavailable") { f in ForecastBody(f: f) }
                    } else {
                        LoadView(state: platform.historicalChargerForecast, title: "Recorded charger forecast unavailable") { f in
                            ForecastBody(f: f)
                        }
                    }
                    if recordedCharger == "SITE", let lab = platform.historicalForecastRaw?["ku_model_lab"], !lab.isNull {
                        JSONSectionView(title: "KU Model Lab (separate monthly model)", value: lab, depth: 1)
                    }
                    Text("Recorded predictions are evaluated against actual source outcomes. Virtual-site predictions above use the separate operating clock.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                } label: {
                    Label("Recorded-data forecasts, per-charger analysis and backtesting", systemImage: "clock.arrow.circlepath")
                        .font(DS.Typography.body.weight(.semibold))
                }
                .dsCard()
                .onChange(of: showRecordedForecast) { _, opened in
                    if opened { Task { await refreshRecordedSelection() } }
                }
                .onChange(of: recordedCharger) { _, _ in
                    if showRecordedForecast { Task { await refreshRecordedSelection() } }
                }
                .onChange(of: recordedMeasure) { _, _ in
                    if showRecordedForecast { Task { await refreshRecordedSelection() } }
                }
            }
            ForecastTimeMachinePanel()
            DisclosureGroup {
                ForecastVintagesPanel()
            } label: {
                Label("Forecast revision history and accuracy over time", systemImage: "list.bullet.clipboard")
                    .font(DS.Typography.body.weight(.semibold))
            }
            .dsCard()
            if platform.mode != .operations, let lab = platform.forecastRaw?["ku_model_lab"] {
                JSONSectionView(title: "KU Model Lab (separate monthly model)", value: lab)
            }
        }, onRefresh: { await refreshSelection() })
        .task(id: "\(platform.mode.rawValue)|\(selectedCharger)|\(measure)") { await refreshSelection() }
        .onChange(of: platform.ops.value?.chargers.count) { _, _ in
            // The list is fetched when the virtual site starts; keep the selected post stable.
            if selectedCharger != "SITE" && platform.ops.value?.chargers.contains(where: { $0.chargerId == selectedCharger }) == false {
                selectedCharger = "SITE"
            }
        }
    }

    private func refreshRecordedSelection() async {
        await platform.refreshRecordedForecast(measure: recordedMeasure,
                                               chargerId: recordedCharger == "SITE" ? nil : recordedCharger)
    }

    private func refreshSelection() async {
        if platform.ops.value == nil { await platform.refreshOps() }
        if selectedCharger == "SITE" { await platform.refreshForecast() }
        else { await platform.refreshSelectedChargerForecast(selectedCharger, measure: measure) }
    }
}

/// "Why this forecast?" on the Forecasting tab. Opens the existing explanation sheets for the workspace's own model — the
/// KU Model Lab (monthly) or the Team 1 machine-learning forecaster (virtual site, hourly) — which are separate from the
/// profile forecast shown above. Session workspaces have no such model, so they get no card.
private struct ModelExplanationsCard: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var ku: KUStore
    @EnvironmentObject private var ops: OperationsStore
    @State private var siteTarget: WhyForecastTarget?
    @State private var kuExplain: KUSheetTarget?
    @State private var kuChange: KUSheetTarget?
    @State private var whyDecision: WhyDecisionSource?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            if app.isKU { kuBody } else { siteBody }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .dsCard()
        .adaptiveSheet(item: $siteTarget) { t in NavigationStack { WhyForecastSheet(target: t) } }
        .adaptiveSheet(item: $kuExplain) { t in NavigationStack { ModelExplanationSheet(targetMonth: t.month) } }
        .adaptiveSheet(item: $kuChange) { t in NavigationStack { ForecastChangeSheet(targetMonth: t.month) } }
        .adaptiveSheet(item: $whyDecision) { s in NavigationStack { WhyDecisionSheet(source: s) } }
    }

    @ViewBuilder private var siteBody: some View {
        SectionHeader("Why this forecast?", subtitle: "Team 1 machine-learning forecaster on its own simulated meter feed — a different site and model from the forecast above",
                      symbol: "questionmark.bubble")
        Text("Gradient-boosting model, one per horizon, with a calibrated 80 % range. Each explanation shows which kinds of input the model relies on, its recent accuracy, what changed since the previous forecast and whether the evidence is sufficient. It takes a few seconds to compute.")
            .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
        let forecasts = ops.siteOps.value?.forecasts ?? []
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            ForEach([1, 6, 24], id: \.self) { h in
                let f = forecasts.first { $0.horizonHours == h }
                VStack(alignment: .leading, spacing: 4) {
                    Text("In \(h) h").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                    Text(f.map { "\(OpsFmt.kwh($0.p50Kwh, digits: 2)) kWh" } ?? "—").font(.headline.monospacedDigit())
                    Button { siteTarget = WhyForecastTarget(horizon: h) } label: {
                        Label("Why?", systemImage: "questionmark.circle").font(.caption.weight(.semibold))
                    }
                    .buttonStyle(.borderless).tint(DS.Palette.tealDeep)
                    .accessibilityLabel("Why this \(h) hour forecast?")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .dsInset()
            }
        }
        Button { whyDecision = .current } label: { Label("Why this decision?", systemImage: "questionmark.bubble") }
            .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
    }

    @ViewBuilder private var kuBody: some View {
        SectionHeader("Why this forecast?", subtitle: "KU Model Lab — the monthly model for \(ku.campusName), separate from the profile forecast above",
                      symbol: "questionmark.bubble")
        if let view = ku.forecast.value, view.available, let run = view.run {
            Text("Selected model: \(run.selectedName) · \(run.nTrainingMonths) training months · vintage \(MonthKey.label(run.forecastVintage)). Explanation method: \(run.explanationMethod).")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            ForEach(view.forecast.filter { [1, 3, 6, 12].contains($0.horizonMonths) }) { row in
                HStack(spacing: DS.Spacing.s) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.targetLabel).font(.callout.weight(.semibold))
                        Text("\(Fmt.monthHorizon(row.horizonMonths)) · expected \(OpsFmt.kwh(row.p50Kwh, digits: 0)) kWh")
                            .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    Spacer(minLength: 0)
                    Button { kuExplain = KUSheetTarget(month: row.targetMonth) } label: {
                        Label("Why?", systemImage: "questionmark.circle").font(.caption.weight(.semibold))
                    }
                    .buttonStyle(.borderless).tint(DS.Palette.tealDeep)
                    .accessibilityLabel("Why this forecast for \(row.targetLabel)?")
                    // Short-history estimates have no stored Model Lab vintages to compare.
                    if !view.isShortHistory {
                        Button { kuChange = KUSheetTarget(month: row.targetMonth) } label: {
                            Label("What changed?", systemImage: "arrow.left.arrow.right").font(.caption.weight(.semibold))
                        }
                        .buttonStyle(.borderless).tint(DS.Palette.tealDeep)
                        .accessibilityLabel("Why did the forecast for \(row.targetLabel) change?")
                    }
                }
                .dsInset()
            }
        } else if let reason = ku.forecast.value?.reason ?? ku.forecast.errorMessage {
            Text(reason).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }
}

/// Gradient-boosting challenger trained on the recorded sessions: its forecasts, how it compares with the rule on the same
/// backtest days, and a per-forecast "Why?" breakdown. The rule stays the operational forecast elsewhere.
private struct MLChallengerCard: View {
    let ml: PlatMLChallenger
    let period: String
    let unit: String
    @State private var why: PlatMLForecast?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Machine-learning challenger",
                          subtitle: "Gradient boosting trained on the recorded sessions, compared with the rule on the same past days",
                          symbol: "cpu")
            if ml.available {
                if let rows = ml.comparison, !rows.isEmpty {
                    Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                        GridRow {
                            ForEach(["Horizon", "Days compared", "Rule error (MAE)", "ML error (MAE)", "Change", "Result"], id: \.self) { h in
                                Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                            }
                        }
                        Divider()
                        ForEach(rows) { c in
                            GridRow {
                                Text("+\(c.horizon) \(period == "MONTH" ? "mo" : "d")").font(.caption.monospacedDigit())
                                Text("\(c.origins)").font(.caption.monospacedDigit())
                                Text(c.maeRule.map { PlatJSON.format($0) } ?? "—").font(.caption.monospacedDigit())
                                Text(c.maeMl.map { PlatJSON.format($0) } ?? "—").font(.caption.monospacedDigit().weight(.semibold))
                                Text(c.improvementVsRule.map { String(format: "%+.0f%%", -$0 * 100) } ?? "—").font(.caption.monospacedDigit())
                                StatusBadge(text: c.mlMoreAccurate == true ? "ML MORE ACCURATE" : "RULE BETTER",
                                            tone: c.mlMoreAccurate == true ? .healthy : .neutral)
                            }
                        }
                    }
                    Text("Change = ML error relative to the rule's error (negative is better). ML counts as more accurate only when its error is at least \(Int((ml.winMargin ?? 0.02) * 100))% lower.")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                }
                if let fcs = ml.forecasts, !fcs.isEmpty {
                    Divider()
                    ForEach(fcs) { p in
                        HStack(spacing: DS.Spacing.s) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("+\(p.horizon) \(period == "MONTH" ? "mo" : "d") · \(PlatDate.text(p.target))").font(.callout.weight(.semibold))
                                Text("ML \(PlatJSON.formatFixed(p.p50, digits: 1)) \(unit)" + (p.p10 != nil && p.p90 != nil ? " (P10–P90 \(PlatJSON.formatFixed(p.p10!, digits: 1))–\(PlatJSON.formatFixed(p.p90!, digits: 1)))" : "")
                                     + (p.ruleP50.map { " · rule \(PlatJSON.formatFixed($0, digits: 1))" } ?? ""))
                                    .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                            }
                            Spacer(minLength: 0)
                            if p.explanation?.available == true {
                                Button { why = p } label: { Label("Why?", systemImage: "questionmark.circle").font(.caption.weight(.semibold)) }
                                    .buttonStyle(.borderless).tint(DS.Palette.tealDeep)
                                    .accessibilityLabel("Why this machine-learning forecast?")
                            }
                        }
                        .dsInset()
                    }
                }
                Text([ml.method, ml.statusNote].compactMap { $0 }.joined(separator: " "))
                    .font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            } else {
                Text(ml.reason ?? "The ML challenger is not available.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .dsCard()
        .adaptiveSheet(item: $why) { p in NavigationStack { MLWhySheet(forecast: p, period: period, unit: unit) } }
    }
}

private struct MLWhySheet: View {
    @Environment(\.dismiss) private var dismiss
    let forecast: PlatMLForecast
    let period: String
    let unit: String

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                if let e = forecast.explanation, e.available, let groups = e.groups {
                    VStack(alignment: .leading, spacing: DS.Spacing.s) {
                        SectionHeader("What pushed this forecast up or down",
                                      subtitle: "+\(forecast.horizon) \(period == "MONTH" ? "mo" : "d") · \(PlatDate.text(forecast.target)) · ML \(PlatJSON.format(forecast.p50)) \(unit)",
                                      symbol: "arrow.up.arrow.down")
                        Text("Starting from the model's average forecast of \(PlatJSON.format(e.averageP50 ?? 0)) \(unit) (last \(e.backgroundDays ?? 0) training days), each kind of input moved this forecast by:")
                            .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                        Chart(groups) { g in
                            BarMark(x: .value("Contribution", g.contribution), y: .value("Input group", g.label))
                                .foregroundStyle(g.contribution >= 0 ? DS.Palette.teal : DS.Palette.amber)
                            RuleMark(x: .value("No effect", 0)).foregroundStyle(DS.Palette.inkTertiary)
                        }
                        .chartXAxisLabel("Change to this forecast (\(unit)): right = up, left = down")
                        .frame(height: CGFloat(44 * groups.count + 30))
                        KeyValueRow(label: "Average forecast + contributions = model output",
                                    value: "\(PlatJSON.format(e.averageP50 ?? 0)) \(String(format: "%+.1f", groups.reduce(0) { $0 + $1.contribution })) = \(PlatJSON.format(e.modelP50 ?? 0)) \(unit)")
                        Text(e.interpretation ?? "").font(.caption).foregroundStyle(DS.Palette.amber).fixedSize(horizontal: false, vertical: true)
                        Text(e.method ?? "").font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dsCard()
                } else {
                    EmptyStateView(symbol: "questionmark.circle", title: "No explanation available", message: "This forecast has no breakdown.")
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle("Why this ML forecast?")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
    }
}

private struct ForecastBody: View {
    let f: PlatForecastView

    var body: some View {
        if f.available == false {
            EmptyStateView(symbol: "chart.line.uptrend.xyaxis", title: "Forecast unavailable", message: f.reason ?? "Not enough recorded data.")
                .dsCard()
        } else {
            let chart = PlatChart(period: f.period, unit: f.measure == "sessions" ? "sessions" : "kWh",
                                  actual: f.history.suffix(f.period == "MONTH" ? 36 : 60).map { PlatPoint(periodStart: $0.periodStart, value: $0.value) },
                                  actualLabel: f.history.last?.label ?? "HISTORICAL ACTUAL",
                                  forecast: f.forecasts, forecastLabel: f.forecasts.first?.label ?? "FORECAST", simulated: nil, simulatedLabel: nil,
                                  note: f.neverStitched)
            PlatExecutiveChart(chart: chart)
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Forecast targets", subtitle: "Origin \(PlatDate.text(f.forecastOrigin)) · \(f.targetRule ?? "")", symbol: "target")
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                    GridRow {
                        ForEach(["Horizon", "Target", "P50", "P10–P90", "Baseline", "Label"], id: \.self) { h in
                            Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(f.forecasts, id: \.self) { p in
                        GridRow {
                            Text("+\(p.horizon) \(f.period == "MONTH" ? "mo" : "d")").font(.caption.monospacedDigit())
                            Text(PlatDate.text(p.target)).font(.caption)
                            Text(p.p50.map { PlatJSON.format($0) } ?? "—").font(.caption.monospacedDigit().weight(.semibold))
                            Text("\(p.p10.map { PlatJSON.format($0) } ?? "—")–\(p.p90.map { PlatJSON.format($0) } ?? "—")").font(.caption.monospacedDigit())
                            Text(p.baseline.map { PlatJSON.format($0) } ?? "—").font(.caption.monospacedDigit())
                            EvidenceLabel(text: p.label ?? "FORECAST")
                        }
                    }
                }
                DisclosureGroup {
                    Text("Model \(f.model ?? "—") · baseline \(f.baseline ?? "—") · input through \(PlatDate.text(f.input?.through)) (\(f.input?.periods ?? 0) periods; input fingerprint \(String((f.input?.sha256 ?? "").prefix(12)))…)")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary).textSelection(.enabled)
                } label: {
                    Text("Model and input details").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            .dsCard()
            if let ev = f.evaluation {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader("Rolling backtest", subtitle: ev.method, symbol: "checkmark.seal")
                    if ev.available, let metrics = ev.metrics {
                        Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                            GridRow {
                                ForEach(["Horizon", "Origins", "MAE", "Baseline MAE", "Skill", "WAPE", "P10–P90 coverage"], id: \.self) { h in
                                    Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                                }
                            }
                            Divider()
                            ForEach(metrics, id: \.self) { m in
                                GridRow {
                                    Text("+\(m.horizon)").font(.caption.monospacedDigit())
                                    Text("\(m.origins ?? 0)").font(.caption.monospacedDigit())
                                    Text(m.mae.map { PlatJSON.format($0) } ?? "—").font(.caption.monospacedDigit())
                                    Text(m.maeBaseline.map { PlatJSON.format($0) } ?? "—").font(.caption.monospacedDigit())
                                    Text(Fmt.percent(m.skillVsBaseline)).font(.caption.monospacedDigit())
                                    Text(Fmt.percent(m.wape)).font(.caption.monospacedDigit())
                                    Text(Fmt.percent(m.p10P90Coverage)).font(.caption.monospacedDigit())
                                }
                            }
                        }
                    } else {
                        Text(ev.reason ?? "Backtest unavailable.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
                    }
                }
                .dsCard()
            }
            if let ml = f.mlChallenger {
                MLChallengerCard(ml: ml, period: f.period, unit: f.measure == "sessions" ? "sessions" : "kWh")
            }
            if let ex = f.explanation, !ex.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("How to read this", symbol: "text.book.closed")
                    BulletList(items: ex)
                }
                .dsCard()
            }
        }
    }
}

// MARK: - Infrastructure

struct ChargerSelection: Identifiable, Hashable { let id: String }

struct PlatformInfrastructureView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore
    @State private var extraPosts = 2
    @State private var days = 7
    @State private var seed = 5
    @State private var multiplier = 1.0
    @State private var rating = ""
    @State private var capacity = ""
    @State private var hardwareCost = ""
    @State private var installationCost = ""
    @State private var annualOpex = ""
    @State private var detail: ChargerSelection?
    @State private var showRecorded = false
    @State private var showAdvanced = false

    var body: some View {
        ModuleScaffold(title: "Infrastructure", subtitle: "Chargers, their use, demand against capacity, and expansion planning", content: { wide in
            LoadView(state: platform.infrastructure, title: "Infrastructure unavailable", retry: { Task { await platform.refreshInfrastructure() } }) { v in
                chargerTable(v)
                if let d = v["demand_vs_capacity"], !d.isNull { DemandCapacityChart(data: d) }
                if let n = v["capacity"]?["note"]?.string {
                    Label(n, systemImage: "bolt.badge.clock").font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            RecommendationsStrip(module: "infrastructure", tab: .infrastructure)
            DisclosureGroup(isExpanded: $showRecorded) {
                LoadView(state: platform.historicalInfrastructure, title: "Recorded assets unavailable",
                         retry: { Task { await platform.refreshHistoricalInfrastructure() } }) { v in
                    RecordedAssets(data: v)
                }
                if platform.isSessionWorkspace { ChargerDrilldownPanel() }
            } label: {
                Label("Recorded assets, occupancy and charger history", systemImage: "clock.arrow.circlepath").font(DS.Typography.body.weight(.semibold))
            }
            .dsCard()
            .onChange(of: showRecorded) { _, o in if o { Task { await platform.refreshHistoricalInfrastructure() } } }
            scenario
            DisclosureGroup {
                SavedInfrastructureRunsPanel()
            } label: {
                Label("Saved expansion scenarios", systemImage: "tray.full").font(DS.Typography.body.weight(.semibold))
            }.dsCard()
            if app.isKU {
                WorkspaceDeepLink(title: "KU infrastructure and what-if tools", detail: "Campus charger register, planner and scenario tools.") { InfrastructureView() }
            } else if app.isExternalResearch {
                WorkspaceDeepLink(title: "Virtual site infrastructure", detail: "External Research site planner.") { InfrastructureView() }
            }
        }, onRefresh: {
            await platform.refreshInfrastructure()
            await platform.refreshRecs("infrastructure")
        })
        .task(id: platform.mode) { await platform.refreshInfrastructure() }
        // Keeps the charger table in step with the live pill (both follow the same 3 s operations tick).
        .onChange(of: platform.lastOpsUpdate) { _, _ in Task { await platform.refreshInfrastructureLive() } }
        .sheet(item: $detail) { d in OpsChargerDetailSheet(chargerId: d.id) }
    }

    private func chargerTable(_ v: PlatJSON) -> some View {
        let assets = v["assets"]?.array ?? []
        // Status, last ending, counts and time come from the same live snapshot as the "Virtual site running" pill, so the
        // two always agree. Read separately, the virtual clock (minutes per real second) could pass a session's end
        // between the two reads: pill "1/8 charging", table "0 charging". The 24 h columns stay from the infrastructure read.
        let live = platform.mode == .operations ? platform.ops.value : nil
        let liveCharger = Dictionary((live?.chargers ?? []).map { ($0.chargerId, $0) }, uniquingKeysWith: { first, _ in first })
        let asOf = live.map { "Virtual time \(PlatDate.text($0.clock, style: "dd MMM yyyy HH:mm"))" } ?? (v["as_of_label"]?.string ?? "")
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Chargers", subtitle: "\(asOf) · tap a charger for its detail", symbol: "ev.charger")
                Spacer()
                if let o = live {
                    Text("\(o.counts.charging) charging · \(o.counts.available) available")
                        .font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                } else if let c = v["counts"] {
                    Text("\(c["charging"]?.displayText ?? "—") charging · \(c["available"]?.displayText ?? "—") available")
                        .font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                }
            }
            ScrollView(.horizontal, showsIndicators: false) {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 8) {
                    GridRow {
                        ForEach(["Charger", "Status", "Occupancy · 24 h", "Sessions · 24 h", "Energy · 24 h", "Rating", "Last ending", ""], id: \.self) { t in
                            Text(t).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(Array(assets.enumerated()), id: \.offset) { _, a in
                        let id = a["charger_id"]?.string ?? "—"
                        let charging = (liveCharger[id]?.status ?? a["status"]?.string) == "CHARGING"
                        let lastCause = liveCharger[id] != nil ? liveCharger[id]?.lastEndCause : a["last_end_cause"]?.string
                        GridRow {
                            Text(a["label"]?.string ?? id).font(.caption.weight(.semibold))
                            StatusBadge(text: charging ? "Charging" : "Available", tone: charging ? .healthy : .neutral)
                            OccupancyBar(value: a["occupancy_last_24h"]?.double)
                            Text(a["sessions_last_24h"]?.displayText ?? "—").font(.caption.monospacedDigit())
                            Text("\(a["energy_kwh_last_24h"]?.double.map { PlatJSON.formatFixed($0, digits: 1) } ?? "—") kWh").font(.caption.monospacedDigit())
                            Text(a["rating_kw"]?.double.map { "\(PlatJSON.format($0)) kW" } ?? "Unknown").font(.caption)
                                .foregroundStyle(a["rating_kw"]?.double == nil ? DS.Palette.inkTertiary : DS.Palette.ink)
                            Text(lastCause ?? "—").font(.caption).lineLimit(1).frame(maxWidth: 180, alignment: .leading)
                            Button { detail = ChargerSelection(id: id) } label: { Label("Detail", systemImage: "chevron.right") }
                                .buttonStyle(.bordered).font(.caption.weight(.semibold))
                        }
                    }
                }
            }
        }
        .dsCard()
    }

    @ViewBuilder private var scenario: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Expansion planning (what-if)", subtitle: "Baseline versus scenario simulation with explicit assumptions", symbol: "plus.square.on.square")
                Spacer()
                EvidenceLabel(text: "SIMULATED")
            }
            if platform.isSessionWorkspace {
                Stepper("Additional posts: \(extraPosts)", value: $extraPosts, in: 0...20)
                Stepper("Simulated days: \(days)", value: $days, in: 1...30)
                HStack {
                    Text("Demand ×\(String(format: "%.2f", multiplier))")
                    Slider(value: $multiplier, in: 0.5...2.0, step: 0.05)
                }
                DisclosureGroup("Optional assumptions — ratings, capacity, costs", isExpanded: $showAdvanced) {
                    TextField("Assumed post rating, kW (not in the data)", text: $rating).keyboardType(.decimalPad)
                    TextField("Assumed site capacity, kW (not in the data)", text: $capacity).keyboardType(.decimalPad)
                    TextField("Hardware cost per post (\(PlatformCurrency.symbol(platform.currency)))", text: $hardwareCost).keyboardType(.decimalPad)
                    TextField("Installation cost per post (\(PlatformCurrency.symbol(platform.currency)))", text: $installationCost).keyboardType(.decimalPad)
                    TextField("Annual operating cost per post (\(PlatformCurrency.symbol(platform.currency)))", text: $annualOpex).keyboardType(.decimalPad)
                    Stepper("Random seed: \(seed)", value: $seed, in: 1...999_999)
                    Text("User-entered scenario values — not supplier quotations or investment recommendations. The same seed gives the same result.")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
                .textFieldStyle(.dsField)
                Button {
                    Task {
                        await platform.runScenario(PlatScenarioRequest(seed: seed, days: days, extraPosts: extraPosts,
                                                                       assumedPostRatingKw: Double(rating), assumedSiteCapacityKw: Double(capacity),
                                                                       demandMultiplier: multiplier,
                                                                       assumedHardwareCostPerPost: Double(hardwareCost),
                                                                       assumedInstallationCostPerPost: Double(installationCost),
                                                                       assumedAnnualOpexPerPost: Double(annualOpex)))
                    }
                } label: { Label(platform.busy ? "Running…" : "Compare baseline and scenario", systemImage: "play.fill").frame(maxWidth: .infinity) }
                    .buttonStyle(.borderedProminent)
                    .disabled(platform.busy)
                ActionMessages()
            } else {
                Text(app.isKU
                     ? "Session-level planning needs session data; KU records monthly meter totals. Use the KU planning tools below or What-If in Decisions."
                     : "Session-level planning needs session records; this workspace has a research aggregate. Use What-If in Decisions or the virtual site planner below.")
                    .font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
        if let s = platform.scenario.value {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                Text("Baseline run #\(s.baselineRun) vs scenario run #\(s.scenarioRun)").font(DS.Typography.body.weight(.semibold))
                Text("Assumptions").font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
                BulletList(items: s.assumptions)
            }
            .dsCard()
            if let c = platform.scenarioRaw?["comparison"] { ScenarioComparison(value: c, note: s.note) }
            if let financial = platform.scenarioRaw?["financial_assumptions"], !financial.isNull {
                JSONSectionView(title: "Illustrative expansion costs", value: financial)
            }
        }
    }
}

/// Recorded assets of the workspace (v21.0 Historical Data › Infrastructure): per-post sessions, energy, 90-day occupancy and the
/// recorded occupancy by hour of day; KU's verified inventory; nothing invented where the source has no ratings.
private struct RecordedAssets: View {
    let data: PlatJSON

    private struct H: Identifiable { let id: Int; let v: Double }

    var body: some View {
        let assets = data["assets"]?.array ?? []
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            if assets.isEmpty {
                Text("This workspace has no recorded charger inventory (research aggregate).").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                JSONTable(title: "Recorded assets (\(assets.count))", rows: assets)
            }
            if let occ = data["occupancy_by_hour_last_90_days"]?.array, !occ.isEmpty {
                let rows = occ.enumerated().map { i, v in H(id: i, v: 100 * (v.double ?? 0)) }
                ChartCard(title: "Recorded occupancy by hour", subtitle: data["occupancy_definition"]?.string, badge: "%", badgeTone: .info) { _ in
                    Chart(rows) { r in
                        BarMark(x: .value("Hour", r.id), y: .value("Occupancy %", r.v)).foregroundStyle(DS.Palette.teal)
                        RuleMark(y: .value("Full", 100)).foregroundStyle(DS.Palette.red).lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    }
                    .chartXScale(domain: -0.5...23.5)          // hours 0–23 only (the automatic scale ran past 23)
                    .chartXAxis { AxisMarks(values: Array(stride(from: 0, through: 21, by: 3))) }
                    .chartXAxisLabel("Hour of day")
                }
            }
            if let s = data["summary"], !s.isNull { JSONSectionView(title: "Inventory summary", value: s, depth: 1) }
            if let n = data["capacity"]?["note"]?.string { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
    }
}

/// Baseline vs scenario table (each server field is a [baseline, scenario] pair).
private struct ScenarioComparison: View {
    let value: PlatJSON
    let note: String?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack { SectionHeader("Baseline vs scenario", symbol: "arrow.left.arrow.right"); Spacer(); EvidenceLabel(text: "SIMULATED") }
            Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: 6) {
                GridRow {
                    Text("Measure").font(.caption.weight(.semibold))
                    Text("Baseline").font(.caption.weight(.semibold))
                    Text("Scenario").font(.caption.weight(.semibold))
                }
                Divider()
                ForEach(Array((value.pairs ?? []).enumerated()), id: \.offset) { _, kv in
                    let cells = scenarioCells(kv.1)
                    GridRow {
                        Text(PlatJSON.humanize(kv.0)).font(.caption)
                        Text(cells.0).font(.caption.monospacedDigit())
                        Text(cells.1).font(.caption.monospacedDigit().weight(.semibold))
                    }
                }
            }
            if let note { Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }
}

// MARK: - Finance

struct PlatformFinanceView: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var scenarioTariff: Int? = nil

    var body: some View {
        ModuleScaffold(title: "Finance", subtitle: "Revenue, electricity cost and pricing — virtual operations and recorded payments kept separate", content: { wide in
            OpsFinancePanel(wide: wide)
            RecommendationsStrip(module: "finance", tab: .finance)
            if let f = platform.opsFinance.value {
                if wide {
                    HStack(alignment: .top, spacing: DS.Spacing.l) {
                        CustomerTariffCard(card: f.customerTariff, currency: f.currency).frame(maxWidth: .infinity)
                        ElectricityCostCard().frame(maxWidth: .infinity)
                    }
                } else {
                    CustomerTariffCard(card: f.customerTariff, currency: f.currency)
                    ElectricityCostCard()
                }
            }
            DisclosureGroup(isExpanded: $platform.showHistoricalFinance) {
                if let ts = platform.tariffs.value, !ts.versions.isEmpty {
                    Picker("Price the recorded sessions with", selection: $scenarioTariff) {
                        Text("Active tariff").tag(Int?.none)
                        ForEach(ts.versions) { t in Text("v\(t.version) · \(t.name) (\(t.status.lowercased()))").tag(Int?.some(t.id)) }
                    }
                    .pickerStyle(.menu)
                    .onChange(of: scenarioTariff) { _, id in Task { await platform.refreshFinance(tariffId: id) } }
                }
                LoadView(state: platform.finance, title: "Recorded finance unavailable",
                         retry: { Task { await platform.refreshFinance(tariffId: scenarioTariff) } }) { v in
                    HistoricalFinanceCurrencyCards(data: v, wide: wide)
                    if let note = v["free_charging_note"]?.string { WarningBanner(tone: .info, title: "Free charging", message: note) }
                    HistoricalFinanceDetail(data: v)
                }
            } label: {
                Label("Recorded payments and tariff scenarios", systemImage: "clock.arrow.circlepath")
                    .font(DS.Typography.body.weight(.semibold))
            }
            .dsCard()
            .onChange(of: platform.showHistoricalFinance) { _, o in if o { Task { await platform.refreshFinance(tariffId: scenarioTariff) } } }
        }, onRefresh: {
            await platform.refreshOpsFinance()
            await platform.refreshCostEditor()
            await platform.refreshRecs("finance")
            if platform.showHistoricalFinance { await platform.refreshFinance(tariffId: scenarioTariff) }
        })
        .task {
            if platform.tariffs.value == nil { await platform.refreshTariffs() }
            await platform.refreshOpsFinance()
        }
    }
}

/// The active customer price schedule (virtual today), with a link to edit it in Tariffs.
private struct CustomerTariffCard: View {
    let card: PlatTariffCard?
    let currency: String
    @EnvironmentObject private var app: AppState

    var body: some View {
        let sym = PlatformCurrency.symbol(currency)
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Customer prices", subtitle: card.map { "Version \($0.version) · \($0.effectiveText ?? "")" } ?? "No tariff active",
                              symbol: "tag")
                Spacer()
                if card?.isReferenceAdopted == true { StatusBadge(text: "Adopted scenario", tone: .warning) }
            }
            if let c = card {
                if c.mode == "FREE" {
                    Text("FREE OF CHARGE — \(sym)0/kWh").font(.headline).foregroundStyle(DS.Palette.emerald)
                }
                ScheduleTable(periods: c.today, symbol: sym)
                DayScheduleStrip(periods: c.today)
                if let fee = c.serviceFeePerKwh, fee > 0 {
                    Text("Plus service fee \(sym)\(PlatJSON.formatRate(fee))/kWh").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                if let s = c.scheduled {
                    Label("Version \(s.version) from \(PlatDate.text(s.effectiveFrom)) (virtual date): \(s.description ?? "")", systemImage: "calendar.badge.clock")
                        .font(.caption).foregroundStyle(DS.Palette.blue)
                }
            }
            Button { app.selectedTab = .tariffs } label: { Label("Edit prices in Tariffs", systemImage: "square.and.pencil") }
                .buttonStyle(.bordered).font(.caption.weight(.semibold))
        }
        .dsCard()
    }
}

/// Electricity PURCHASING cost — prefilled with what is in use (China: the imported time-of-use schedule as a reference
/// estimate), editable as a time-of-day schedule or a flat rate, saved as a new settings version with its source.
struct ElectricityCostCard: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var mode = "NONE"
    @State private var periods: [PlatTariffDraft.Period] = []
    @State private var flat: Double = 0
    @State private var source = ""
    @State private var loaded = false
    @State private var saved: String?
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Electricity cost", subtitle: "What the site pays for electricity — separate from customer prices", symbol: "bolt")
            LoadView(state: platform.costEditor, title: "Electricity cost unavailable", retry: { Task { await platform.refreshCostEditor() } }) { c in
                let sym = PlatformCurrency.symbol(c.currency)
                Picker("Basis", selection: $mode) {
                    ForEach(c.modes, id: \.self) { m in Text(title(m)).tag(m) }
                }
                .pickerStyle(.segmented)
                switch mode {
                case "SOURCE_TOU":
                    if let ref = c.referenceAvailable ? c.periods : nil {
                        ScheduleTable(periods: ref, symbol: sym)
                        DayScheduleStrip(periods: ref)
                    }
                    Text("Reference estimate from the imported Time-of-use_Price.csv (CNY/kWh) — not a verified utility bill. "
                         + "To change a rate, choose “My schedule”: it starts from these values.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                case "TOU_SCHEDULE":
                    PeriodRowsEditor(title: "Cost by time of day", periods: $periods, symbol: sym, freeLabel: "Zero")
                    sourceField
                case "FLAT":
                    HStack {
                        Text("Cost per kWh").font(DS.Typography.body)
                        Spacer()
                        MoneyField(value: $flat, symbol: sym)
                    }
                    sourceField
                default:
                    Text("Not configured — Finance shows no electricity cost or net contribution. Free customer charging does not mean free electricity.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Button { Task { await save(c) } } label: { Label("Save electricity cost", systemImage: "tray.and.arrow.down") }
                        .buttonStyle(.borderedProminent)
                        .disabled(platform.busy || !changed(c))
                    Text("Saved as a new settings version; earlier versions are kept.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                        .fixedSize(horizontal: false, vertical: true)          // it was cut off after "earlier versions ar…"
                }
                if let saved { WarningBanner(tone: .healthy, title: "Saved", message: saved) }
                if let error { WarningBanner(tone: .critical, title: "Not saved", message: error) }
                Text("In use: \(c.basis.capitalized)\(c.source.map { " · \($0)" } ?? "")").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
        .task { await platform.refreshCostEditor() }
        .onChange(of: platform.costEditor.value?.mode) { _, _ in fill(force: true) }
        .onAppear { fill(force: false) }
        .onChange(of: mode) { _, m in
            if m == "TOU_SCHEDULE" && periods.isEmpty, let c = platform.costEditor.value {
                periods = c.periods.map { PlatTariffDraft.Period(start: $0.start, end: $0.end, price: $0.price, free: $0.price == 0) }
            }
        }
    }

    private var sourceField: some View {
        TextField("Source of this cost (e.g. supply contract 2026)", text: $source).textFieldStyle(.dsField)
    }

    private func title(_ m: String) -> String {
        switch m {
        case "SOURCE_TOU": return "Imported"          // "Imported schedule" was cut to "Imported sched…" in the 4-way picker
        case "TOU_SCHEDULE": return "My schedule"
        case "FLAT": return "Flat rate"
        default: return "Not set"
        }
    }

    private func fill(force: Bool) {
        guard let c = platform.costEditor.value, force || !loaded else { return }
        mode = c.mode
        periods = c.periods.map { PlatTariffDraft.Period(start: $0.start, end: $0.end, price: $0.price, free: $0.price == 0) }
        flat = c.flat ?? 0
        source = (c.mode == "SOURCE_TOU" ? "" : (c.source ?? ""))
        loaded = true
    }

    private func changed(_ c: PlatCostEditor) -> Bool {
        if mode != c.mode { return true }
        switch mode {
        case "FLAT": return flat != (c.flat ?? 0) || source != (c.source ?? "")
        case "TOU_SCHEDULE": return periods.map { [$0.start, $0.end, String($0.free ? 0 : $0.price)] } != c.periods.map { [$0.start, $0.end, String($0.price)] } || source != (c.source ?? "")
        default: return false
        }
    }

    private func save(_ c: PlatCostEditor) async {
        var body: [String: PlatSettingValue] = ["electricity_cost_mode": .text(mode)]
        switch mode {
        case "FLAT":
            body["procurement_cost_per_kwh"] = .number(flat)
            body["procurement_cost_source"] = .text(source)
        case "TOU_SCHEDULE":
            if let p = PeriodCheck.coverageProblem(periods) { error = p; saved = nil; return }
            body["electricity_cost_periods"] = .periods(periods)
            body["procurement_cost_source"] = .text(source)
        default:
            body["procurement_cost_per_kwh"] = .null
        }
        if let e = await platform.saveSettings(body) {
            error = e; saved = nil
        } else {
            saved = "Electricity cost saved. Finance and the net contribution now use it."; error = nil
            fill(force: true)
        }
    }
}

/// A financial at-a-glance with the actual currency symbol, in addition to the
/// original v21.0 evidence/detail views below. Never converts amounts between currencies.
private struct HistoricalFinanceCurrencyCards: View {
    let data: PlatJSON
    let wide: Bool

    var body: some View {
        let currency = data["currency"]?.string ?? "CNY"
        let recorded = data["recorded"]
        let scenario = data["scenario"]
        let procurement = data["procurement"]
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Financial overview", subtitle: "\(PlatformCurrency.symbol(currency)) · \(currency) · historical records and clearly marked estimates", symbol: "banknote")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 170 : 155), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                if let paid = recorded?["actual_payments"]?.double {
                    MetricTile(label: "Recorded Payments", value: PlatformCurrency.money(paid, currency),
                               caption: "From original transactions").dsCard()
                }
                if let electricity = recorded?["electricity_charges"]?.double {
                    MetricTile(label: "Recorded Electricity Charges", value: PlatformCurrency.money(electricity, currency),
                               caption: "Customer transaction field").dsCard()
                }
                if let service = recorded?["service_charges"]?.double {
                    MetricTile(label: "Recorded Service Charges", value: PlatformCurrency.money(service, currency),
                               caption: "Original source transactions").dsCard()
                }
                if let revenue = scenario?["revenue"]?.double {
                    MetricTile(label: "Tariff Scenario Revenue", value: PlatformCurrency.money(revenue, currency),
                               caption: "What-if, not recorded payments").dsCard()
                }
                if let cost = procurement?["cost"]?.double {
                    MetricTile(label: "Electricity Cost Estimate", value: PlatformCurrency.money(cost, currency),
                               caption: procurement?["label"]?.string ?? "Estimate").dsCard()
                }
            }
            if let avg = recorded?["average_paid_per_kwh"]?.double {
                Text("Recorded average paid: \(PlatformCurrency.rate(avg, currency))")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
    }
}

/// Preserves all of the original source, TOU-scenario, procurement and window
/// details from v21.0. The symbol-bearing cards above do NOT replace the audit evidence.
private struct HistoricalFinanceDetail: View {
    let data: PlatJSON
    var body: some View {
        if let monthly = data["recorded_monthly"]?["rows"]?.array, !monthly.isEmpty {
            let rows = monthly.compactMap { r -> (date: Date, amount: Double)? in
                guard let date = PlatDate.chartDate(r["period_start"]?.string),
                      let amount = r["actual_payments"]?.double else { return nil }
                return (date: date, amount: amount)
            }
            ChartCard(title: "Recorded payment trends", subtitle: "Original monthly customer payments (CNY) — not profit",
                      badge: "¥ · CNY", badgeTone: .info) { _ in
                Chart {
                    ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                        BarMark(x: .value("Month", row.date, unit: .month),
                                y: .value("Recorded payments", row.amount))
                            .foregroundStyle(DS.Palette.teal)
                    }
                }
            }
        }
        if let posts = data["recorded_by_charger"]?["posts"]?.array, !posts.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Recorded payments by charger", subtitle: "Original transactions · CNY", symbol: "ev.charger")
                ScrollView(.horizontal, showsIndicators: false) {
                    Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                        GridRow {
                            ForEach(["Post", "Sessions", "Energy", "Payments", "Service charges"], id: \.self) { key in
                                Text(key).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                            }
                        }
                        Divider()
                        ForEach(Array(posts.enumerated()), id: \.offset) { _, post in
                            GridRow {
                                Text(post["post_id"]?.string ?? "—")
                                Text(post["sessions"]?.displayText ?? "—")
                                Text("\(post["energy_kwh"]?.displayText ?? "—") kWh")
                                Text(PlatformCurrency.money(post["actual_payments"]?.double, "CNY"))
                                Text(PlatformCurrency.money(post["service_charges"]?.double, "CNY"))
                            }.font(.caption.monospacedDigit())
                        }
                    }
                }
            }.dsCard()
        }
        if let recorded = data["recorded"] { JSONSectionView(title: "Recorded payments · source evidence", value: recorded) }
        if let scenario = data["scenario"], !scenario.isNull { JSONSectionView(title: "Tariff scenario revenue", value: scenario) }
        if let comparison = data["comparison"], (comparison.array?.count ?? 0) > 0 {
            JSONSectionView(title: "Tariff comparison", value: .object([("rows", comparison)]))
        }
        if let procurement = data["procurement"] { JSONSectionView(title: "Electricity cost basis", value: procurement) }
        if let window = data["window"] { JSONSectionView(title: "Historical reporting period", value: window) }
    }
}

// MARK: - Sustainability

struct PlatformSustainabilityView: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var showRecorded = false

    var body: some View {
        ModuleScaffold(title: "Sustainability", subtitle: "Electricity-related CO₂e of the energy delivered, with a stated emission factor", content: { wide in
            LoadView(state: platform.sustainability, title: "Sustainability unavailable", retry: { Task { await platform.refreshSustainability() } }) { v in
                let factor = v["factor"]?["kg_per_kwh"]?.double
                if let m = (v["daily"] ?? v["monthly"])?.array, !m.isEmpty {
                    EnergyAndEmissionsSummary(rows: m, factor: factor)
                    CO2Chart(rows: m, daily: v["daily"] != nil)
                }
                if let c = v["comparison"], let rows = c["rows"]?.array, !rows.isEmpty {
                    SustainabilityComparison(rows: rows, perKwhG: c["per_kwh_g"]?.double, note: c["note"]?.string)
                }
                if let factor, let next = platform.opsForecast.value?.forecasts {
                    VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                        SectionHeader("Forecast-related CO₂e", subtitle: "Forecast energy × the grid factor — a projection", symbol: "leaf")
                        ForEach(next, id: \.self) { f in
                            KeyValueRow(label: "+\(f.horizon) h (\(PlatDate.text(f.target, style: "EEE HH:mm")))",
                                        value: "\(PlatJSON.formatFixed((f.p50 ?? 0) * factor, digits: 2)) kg CO₂e  (P10–P90 \(PlatJSON.formatFixed((f.p10 ?? 0) * factor, digits: 2))–\(PlatJSON.formatFixed((f.p90 ?? 0) * factor, digits: 2)))")   // fixed decimals: the range read "19.32–75"
                        }
                        Text("Not actual or avoided emissions.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    .dsCard()
                }
                if let m = v["method"]?.string { Label(m, systemImage: "function").font(.caption).foregroundStyle(DS.Palette.inkSecondary) }
            }
            RecommendationsStrip(module: "sustainability", tab: .sustainability)
            EmissionFactorCard()
            DisclosureGroup(isExpanded: $showRecorded) {
                LoadView(state: platform.historicalSustainability, title: "Recorded emissions unavailable") { historical in
                    if let months = historical["monthly"]?.array, !months.isEmpty {
                        EnergyAndEmissionsSummary(rows: months, factor: historical["factor"]?["kg_per_kwh"]?.double)
                        CO2Chart(rows: months)
                    }
                    JSONSectionView(title: "Recorded emissions — calculation and source", value: historical,
                                    hidden: ["workspace", "mode", "monthly"], depth: 1)
                }
            } label: {
                Label("Recorded energy and emissions", systemImage: "clock.arrow.circlepath").font(DS.Typography.body.weight(.semibold))
            }
            .dsCard()
        }, onRefresh: {
            await platform.refreshSustainability()
            await platform.refreshRecs("sustainability")
        })
        .task {
            await platform.refreshSustainability()
            await platform.refreshHistoricalSustainability()
            if platform.opsForecast.value == nil { await platform.refreshOpsForecast() }
            if platform.settings.value == nil { await platform.refreshSettings() }
        }
    }
}

private struct SustainabilityComparison: View {
    let rows: [PlatJSON]
    let perKwhG: Double?
    let note: String?

    private struct R: Identifiable { let id: Int; let name: String; let kwh: Double; let co2: Double? }

    var body: some View {
        let rs = rows.enumerated().map { i, r in R(id: i, name: r["series"]?.string ?? "—", kwh: r["energy_kwh"]?.double ?? 0, co2: r["co2e_kg"]?.double) }
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Virtual site versus recorded history", subtitle: perKwhG.map { "Grid intensity \(PlatJSON.format($0)) g CO₂e per kWh" },
                          symbol: "arrow.left.arrow.right")
            Chart(rs) { r in
                BarMark(x: .value("kg CO₂e per day", r.co2 ?? r.kwh), y: .value("Series", r.name))
                    .foregroundStyle(r.id == 0 ? DS.Palette.emerald : DS.Palette.gray)
                    .annotation(position: .trailing) {
                        Text(r.co2.map { "\(PlatJSON.formatFixed($0, digits: 1)) kg · \(PlatJSON.formatFixed(r.kwh, digits: 1)) kWh" } ?? "\(PlatJSON.formatFixed(r.kwh, digits: 1)) kWh")
                            .font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                    }
            }
            .frame(height: 110)
            if let note { Text(note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }
}

/// The grid emission factor — prefilled with the saved value, editable with its source (moved here from Settings).
private struct EmissionFactorCard: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var factor: Double = 0
    @State private var source = ""
    @State private var year = ""
    @State private var loaded = false
    @State private var saved: String?
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Emission factor", subtitle: "Location-based grid factor used for every CO₂e value", symbol: "leaf.circle")
            LoadView(state: platform.settings, title: "Settings unavailable", retry: { Task { await platform.refreshSettings() } }) { v in
                let values = v["values"]
                HStack {
                    Text("kg CO₂e per kWh").font(DS.Typography.body)
                    Spacer()
                    TextField("0.000", value: $factor, format: .number.precision(.fractionLength(0...4)))
                        .keyboardType(.decimalPad).multilineTextAlignment(.trailing).monospacedDigit().frame(width: 100)
                        .padding(.horizontal, DS.Spacing.s).padding(.vertical, 6)
                        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
                }
                TextField("Source of the factor", text: $source).textFieldStyle(.dsField)
                TextField("Year", text: $year).keyboardType(.numberPad).textFieldStyle(.dsField).frame(maxWidth: 140)
                Text("In use: \(values?["emission_factor_kg_per_kwh"]?.displayText ?? "not set") kg/kWh · \(emissionClassText(values?["emission_factor_class"]?.string))")
                    .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                Button { Task { await save() } } label: { Label("Save emission factor", systemImage: "tray.and.arrow.down") }
                    .buttonStyle(.borderedProminent)
                    .disabled(platform.busy || !(0...2).contains(factor) || source.trimmingCharacters(in: .whitespaces).isEmpty)
                if let saved { WarningBanner(tone: .healthy, title: "Saved", message: saved) }
                if let error { WarningBanner(tone: .critical, title: "Not saved", message: error) }
            }
        }
        .dsCard()
        .onAppear { fill() }
        .onChange(of: platform.settings.value?["version"]?.double) { _, _ in loaded = false; fill() }
    }

    private func fill() {
        guard !loaded, let v = platform.settings.value?["values"] else { return }
        factor = v["emission_factor_kg_per_kwh"]?.double ?? 0
        source = v["emission_factor_source"]?.string ?? ""
        year = v["emission_factor_year"]?.double.map { String(Int($0)) } ?? (v["emission_factor_year"]?.string ?? "")
        loaded = true
    }

    private func save() async {
        var body: [String: PlatSettingValue] = ["emission_factor_kg_per_kwh": .number(factor), "emission_factor_source": .text(source)]
        if let y = Int(year) { body["emission_factor_year"] = .number(Double(y)) }
        if let e = await platform.saveSettings(body) { error = e; saved = nil } else { saved = "New factor saved; CO₂e values use it now."; error = nil }
    }
}

private struct CO2Chart: View {
    let rows: [PlatJSON]
    var daily = false

    private struct R: Identifiable { let id: Int; let date: Date; let kg: Double }

    var body: some View {
        let pts = rows.enumerated().compactMap { i, r -> R? in
            guard let d = PlatDate.chartDate((r["month"] ?? r["date"])?.string), let v = r["co2e_kg"]?.double else { return nil }
            return R(id: i, date: d, kg: v)
        }
        ChartCard(title: daily ? "Daily CO₂e" : "Monthly CO₂e", subtitle: daily ? "Energy delivered × emission factor; the last bar is today so far" : "Recorded energy × emission factor",
                  badge: "kg CO₂e", badgeTone: .info) { _ in
            Chart(pts) { p in
                BarMark(x: .value(daily ? "Day" : "Month", p.date, unit: daily ? .day : .month), y: .value("kg CO₂e", p.kg))
                    .foregroundStyle(DS.Palette.emerald)
            }
        }
    }
}

// MARK: - Alerts

struct PlatformAlertsView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var security: SecurityStore

    var body: some View {
        ModuleScaffold(title: "Alerts", subtitle: "Charging operations, data quality and security notifications — with what to do", content: { _ in
            LoadView(state: platform.alerts, title: "Alerts unavailable", retry: { Task { await platform.refreshAlerts() } }) { a in
                VStack(alignment: .leading, spacing: DS.Spacing.m) {
                    if a.alerts.isEmpty {
                        Label("No alerts.", systemImage: "checkmark.circle").foregroundStyle(DS.Palette.inkSecondary)
                    }
                    ForEach(a.alerts) { al in
                        ExplainedAlertRow(alert: al)
                        Divider()
                    }
                }
                .dsCard()
            }
            if security.badgeCount > 0 {
                Button { app.selectedTab = .security } label: {
                    Label("\(counted(security.badgeCount, "open security incident")) — open the Security Center", systemImage: "lock.shield")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
            DisclosureGroup {
                LoadView(state: platform.historicalAlerts, title: "Historical source notices unavailable") { h in
                    if h.alerts.isEmpty {
                        Text("No notices about the recorded data.").foregroundStyle(DS.Palette.inkSecondary)
                    }
                    ForEach(h.alerts) { al in ExplainedAlertRow(alert: al) }
                }
            } label: {
                Label("Notices about the recorded data", systemImage: "archivebox").font(DS.Typography.body.weight(.semibold))
            }.dsCard()
            .task { if platform.historicalAlerts.value == nil { await platform.refreshHistoricalAlerts() } }
            if app.isKU || app.isExternalResearch {
                WorkspaceDeepLink(title: "Workspace operational alerts", detail: "The alert list of the workspace's own tools.") { AlertsView() }
            }
        }, onRefresh: { await platform.refreshAlerts() })
        .task(id: platform.mode) { await platform.refreshAlerts() }
    }
}

/// An alert with its explanation: what happened, why it matters, what to do, the evidence class, and a link to the screen
/// that shows the underlying data.
struct ExplainedAlertRow: View {
    let alert: PlatAlert
    @EnvironmentObject private var app: AppState
    @State private var open = false

    private var target: MainTab? {
        switch alert.category {
        case "DEMAND", "FORECAST": return .forecasting
        case "OCCUPANCY", "CAPACITY": return .infrastructure
        case "OPERATIONS", "SESSIONS": return .activity
        case "FINANCE", "DATA": return .finance
        case "TARIFF": return .tariffs
        case "SECURITY": return .security
        case "DEMAND_CHANGE", "DATA_QUALITY": return .insights
        case "DATA_FRESHNESS": return .decisions
        default: return nil
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            PlatAlertRow(alert: alert)
            DisclosureGroup(isExpanded: $open) {
                VStack(alignment: .leading, spacing: 6) {
                    if let w = alert.whyItMatters, w != alert.detail {
                        KeyValueRow(label: "Why it matters", value: w)
                    }
                    if let l = alert.label { KeyValueRow(label: "Based on", value: l.capitalized) }
                    if let t = target {
                        Button { app.selectedTab = t } label: { Label("Open \(t.title)", systemImage: t.symbol) }
                            .buttonStyle(.bordered).font(.caption.weight(.semibold))
                    }
                }
                .padding(.top, 4)
            } label: {
                Text("Explanation").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            }
            .padding(.leading, 28)
        }
    }
}

// MARK: - Settings (application configuration only)

struct PlatformSettingsView: View {
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var app: AppState
    @State private var campus = "MAIN"
    @State private var homeWindow = 30
    @State private var loaded = false
    @State private var saved: String?
    @State private var error: String?

    var body: some View {
        ModuleScaffold(title: "Settings", subtitle: "Application and account", content: { _ in
            if app.isKU { CampusLoggerLink() }
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Where assumptions live now", symbol: "arrow.triangle.turn.up.right.diamond")
                linkRow("Customer prices per kWh", "Tariffs", .tariffs)
                linkRow("Electricity purchasing cost", "Finance › Electricity cost", .finance)
                linkRow("Grid emission factor", "Sustainability › Emission factor", .sustainability)
            }
            .dsCard()
            LoadView(state: platform.settings, title: "Workspace settings unavailable", retry: { Task { await platform.refreshSettings() } }) { v in
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    // Version 0 is the built-in default (nothing saved yet); "Saved as version 0" read as if something had been saved.
                    SectionHeader("Workspace", subtitle: v["is_default"]?.bool == true ? "Default settings · not saved yet"
                                                         : "Saved as version \(v["version"]?.displayText ?? "—")", symbol: "building.2")
                    KeyValueRow(label: "Workspace", value: app.organizationDisplayName)
                    KeyValueRow(label: "Currency", value: "\(PlatformCurrency.symbol(platform.currency)) · \(platform.currency)")
                    if app.isKU {
                        Picker("KU campus", selection: $campus) {
                            Text("Main Campus").tag("MAIN")
                            Text("SAN Campus").tag("SAN")
                        }
                        .pickerStyle(.segmented)
                    }
                    Stepper("Home trend window: \(homeWindow) days", value: $homeWindow, in: 7...90, step: 1)
                    Button { Task { await save() } } label: { Label("Save", systemImage: "tray.and.arrow.down") }
                        .buttonStyle(.borderedProminent)
                        .disabled(platform.busy || !changed(v["values"]))
                    if let saved { WarningBanner(tone: .healthy, title: "Saved", message: saved) }
                    if let error { WarningBanner(tone: .critical, title: "Not saved", message: error) }
                }
                .dsCard()
                .onAppear { fill(v["values"]) }
            }
            NavigationLink { SettingsView() } label: {
                Label("Server address, account and sign out", systemImage: "gearshape").frame(maxWidth: .infinity, minHeight: 44)
            }
            .buttonStyle(.bordered)
        }, onRefresh: { await platform.refreshSettings() })
        .task { await platform.refreshSettings() }
    }

    private func linkRow(_ what: String, _ whereText: String, _ tab: MainTab) -> some View {
        Button { app.selectedTab = tab } label: {
            HStack {
                Image(systemName: tab.symbol).frame(width: 24).foregroundStyle(DS.Palette.teal)
                Text(what).font(DS.Typography.body).foregroundStyle(DS.Palette.ink)
                Spacer()
                Text(whereText).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
            .frame(minHeight: 40)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func fill(_ v: PlatJSON?) {
        guard !loaded, let v else { return }
        campus = v["ku_campus"]?.string ?? "MAIN"
        homeWindow = Int(v["home_window_days"]?.double ?? 30)
        loaded = true
    }

    private func changed(_ v: PlatJSON?) -> Bool {
        (app.isKU && campus != (v?["ku_campus"]?.string ?? "MAIN")) || homeWindow != Int(v?["home_window_days"]?.double ?? 30)
    }

    private func save() async {
        var body: [String: PlatSettingValue] = ["home_window_days": .number(Double(homeWindow))]
        if app.isKU { body["ku_campus"] = .text(campus) }
        if let e = await platform.saveSettings(body) { error = e; saved = nil } else { saved = "Saved as a new version."; error = nil }
    }
}

enum PlatSettingValue: Encodable {
    case number(Double)
    case text(String)
    case periods([PlatTariffDraft.Period])
    case null
    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .number(let n): try c.encode(n)
        case .text(let s): try c.encode(s)
        case .periods(let p): try c.encode(p)
        case .null: try c.encodeNil()
        }
    }
}


// MARK: - v21.3 advanced shared operator analytics (no replacement of the existing v21 UI)

private struct ChargerDrilldownPanel: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var selected = ""

    private var chargerIds: [String] {
        let entries = platform.infrastructure.value?["assets"]?.array ?? []
        return entries.compactMap { ($0["post_id"] ?? $0["charger_id"])?.displayText }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Charger detail", subtitle: "Recorded sessions, energy and payments for one charging post", symbol: "ev.charger")
            if chargerIds.isEmpty {
                Text("Charger inventory will appear when its data source is available.")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Picker("Charging post", selection: $selected) {
                    Text("Choose charger").tag("")
                    ForEach(chargerIds, id: \.self) { c in Text(c).tag(c) }
                }.pickerStyle(.menu)
                LoadView(state: platform.chargerDetail, title: "Charger details", retry: {
                    Task { if !selected.isEmpty { await platform.refreshChargerDetail(selected) } }
                }) { d in
                    if d["available"]?.bool == true {
                        HStack(spacing: DS.Spacing.l) {
                            MetricTile(label: "Sessions · 90 days", value: d["sessions"]?.displayText ?? "—")
                            MetricTile(label: "Energy · 90 days", value: d["energy_kwh"]?.displayText ?? "—", unit: "kWh")
                            MetricTile(label: "Recorded payments", value: PlatformCurrency.money(d["recorded_payments"]?.double, platform.currency))
                        }
                        if let rows = d["daily"]?.array, !rows.isEmpty {
                            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                                SectionHeader("Daily energy", subtitle: "Recorded session end-day totals · kWh", symbol: "chart.xyaxis.line")
                                Chart(Array(rows.enumerated()), id: \.offset) { i, r in
                                    if let at = PlatDate.chartDate(r["date"]?.string) {
                                        LineMark(x: .value("Day", at), y: .value("kWh", r["energy_kwh"]?.double ?? 0))
                                            .foregroundStyle(DS.Palette.cyan)
                                    }
                                }.frame(height: 190)
                            }
                        }
                        if let recent = d["recent_sessions"] { JSONSectionView(title: "Recent recorded sessions", value: .object([("sessions", recent)])) }
                        if let note = d["note"]?.string { Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
                    } else {
                        Text(d["reason"]?.string ?? "Recorded per-charger measurements are unavailable.")
                            .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                }
            }
        }
        .dsCard()
        .onChange(of: selected) { _, id in if !id.isEmpty { Task { await platform.refreshChargerDetail(id) } } }
        .onChange(of: chargerIds) { _, ids in
            if selected.isEmpty, let first = ids.first { selected = first }
        }
        .task { if selected.isEmpty, let first = chargerIds.first { selected = first } }
    }
}

private struct SavedInfrastructureRunsPanel: View {
    @EnvironmentObject private var platform: PlatformStore
    var body: some View {
        LoadView(state: platform.scenarioHistory, title: "Saved scenarios", retry: {
            Task { await platform.refreshScenarioHistory() }
        }) { d in
            if let runs = d["runs"]?.array, !runs.isEmpty {
                ForEach(Array(runs.enumerated()), id: \.offset) { _, r in
                    VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                        Text("Run #\(r["id"]?.displayText ?? "—") · \(PlatDate.local(r["created_at"]?.string))")
                            .font(DS.Typography.body.weight(.semibold))
                        if let sum = r["summary"] { JSONSectionView(title: "Simulation outcomes", value: sum) }
                        if let params = r["params"] { JSONSectionView(title: "Saved assumptions", value: params) }
                    }.dsCard()
                }
            } else {
                Text("No saved infrastructure runs yet. Run a scenario above to create an auditable record.")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            Text("These are scenario experiments, not verified site expansion designs or cost quotations.")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .task { if platform.scenarioHistory.value == nil { await platform.refreshScenarioHistory() } }
    }
}

private struct ForecastVintagesPanel: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var horizon = 1
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Forecast explorer", subtitle: "Previously issued predictions versus observed outcomes", symbol: "chart.xyaxis.line")
                Spacer()
                Picker("Horizon", selection: $horizon) {
                    ForEach([1, 3, 6, 7, 14], id: \.self) { n in Text("+\(n)").tag(n) }
                }.pickerStyle(.menu)
            }
            LoadView(state: platform.forecastVintages, title: "Forecast revisions unavailable", retry: {
                Task { await platform.refreshForecastVintages() }
            }) { d in
                let rows = (d["rows"]?.array ?? []).filter { Int($0["horizon"]?.double ?? -1) == horizon }
                if rows.isEmpty {
                    Text("No stored forecasts for this horizon yet. Historical forecasts are stored when issued.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    Chart(Array(rows.enumerated()), id: \.offset) { _, r in
                        if let date = PlatDate.chartDate(r["target"]?.string), let pred = r["p50"]?.double {
                            LineMark(x: .value("Target", date), y: .value("Forecast", pred))
                                .foregroundStyle(DS.Palette.cyan)
                        }
                        if let date = PlatDate.chartDate(r["target"]?.string), let actual = r["actual"]?.double {
                            PointMark(x: .value("Target", date), y: .value("Observed", actual))
                                .foregroundStyle(DS.Palette.teal)
                        }
                    }.frame(height: 210)
                    JSONSectionView(title: "Issued vintages and input provenance", value: .object([("forecasts", .array(rows))]))
                }
            }
            Text("Historical actual outcomes and virtual outcomes have different evidence classes; compare like with like.")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .task { if platform.forecastVintages.value == nil { await platform.refreshForecastVintages() } }
    }
}

private struct EnergyAndEmissionsSummary: View {
    let rows: [PlatJSON]
    let factor: Double?
    var body: some View {
        let totalEnergy = rows.reduce(0.0) { $0 + ($1["energy_kwh"]?.double ?? 0) }
        // CO₂e = the energy shown here × the factor shown here, so the three tiles always agree. Adding up the rows'
        // CO₂e values instead would add up numbers that were each rounded to 0.1 kg and could be a few tenths off.
        let totalCO2 = factor.map { totalEnergy * $0 }
        HStack(spacing: DS.Spacing.m) {
            MetricTile(label: "Energy in chart", value: PlatJSON.format(totalEnergy), unit: "kWh")
            MetricTile(label: "Electricity-related CO₂e", value: totalCO2.map(PlatJSON.format) ?? "—", unit: "kg")
            MetricTile(label: "Grid emissions factor", value: factor.map(PlatJSON.format) ?? "—", unit: "kg/kWh")
        }
        .dsCard()
    }
}


// MARK: - Forecast Time Machine
private struct ForecastTimeMachinePanel: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var source = "recorded"
    @State private var cutoff = Date()
    @State private var showEvidence = false
    @State private var visibleModels: Set<String> = ["Seasonal Baseline", "Machine Learning", "Hybrid"]
    private let names = ["Seasonal Baseline", "Machine Learning", "Hybrid"]

    private func stamp(_ date: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        f.timeZone = TimeZone(secondsFromGMT: 0)
        return f.string(from: date)
    }
    private func normalized(_ date: Date, unit: String) -> String {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(secondsFromGMT: 0)!
        let component: Calendar.Component = unit == "MONTH" ? .month : unit == "HOUR" ? .hour : .day
        return stamp(c.dateInterval(of: component, for: date)?.start ?? date)
    }
    var body: some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: 16) {
                Text("Pick a past cutoff, compare models, then reveal recorded outcomes. Each run uses only evidence available at the cutoff.")
                    .font(.callout).foregroundStyle(.secondary)
                Picker("Evidence", selection: $source) {
                    Text("Recorded periods").tag("recorded")
                    if platform.workspace.value?.workspace == "OTHERCOMPANY" { Text("Measured hourly").tag("hourly") }
                    if platform.workspace.value?.workspace == "KU" { Text("Smappee hourly (UTC)").tag("smappee") }
                }.pickerStyle(.menu)
                LoadView(state: platform.timeMachine, title: "Time Machine unavailable", retry: {
                    Task { await platform.refreshTimeMachine(source: source) }
                }) { d in
                    if let first = PlatDate.parse(d["first_cutoff"]?.string), let last = PlatDate.parse(d["last_cutoff"]?.string), first <= last {
                        DatePicker("Forecast cutoff", selection: $cutoff, in: first...last,
                                   displayedComponents: d["period"]?.string == "HOUR" ? [.date, .hourAndMinute] : [.date])
                            .environment(\.timeZone, TimeZone(secondsFromGMT: 0)!)
                        Button("Forecast from this date") {
                            Task { await platform.refreshTimeMachine(cutoff: normalized(cutoff, unit: d["period"]?.string ?? "DAY"), source: source) }
                        }.buttonStyle(.borderedProminent)
                        Text("Cutoff: \(PlatDate.text(d["origin"]?.string, style: "d MMM yyyy HH:mm")) · \(scopeText(d["scope"]?.string))").font(.caption)
                    }
                    if d["available"]?.bool == true {
                        comparison(d)
                    } else {
                        Text(d["reason"]?.string ?? "Choose a cutoff with more history.").foregroundStyle(.secondary)
                    }
                }
                Button("Add sourced context or decision evidence") { showEvidence = true }
                DisclosureGroup("Forecast Journal") {
                    LoadView(state: platform.forecastJournal, title: "Journal unavailable", retry: { Task { await platform.refreshForecastJournal() } }) { j in
                        Text(j["note"]?.string ?? "").font(.caption).foregroundStyle(.secondary)
                        if let worker = j["worker"] {
                            Text("Background scoring: \(worker["state"]?.string ?? "Waiting") · last check \(worker["checked_at"]?.string ?? "—")").font(.caption.bold())
                            Text(worker["requires"]?.string ?? "").font(.caption2)
                        }
                        if (j["rows"]?.array ?? []).isEmpty { Text("No saved forecasts yet.") }
                        ForEach(Array((j["rows"]?.array ?? []).enumerated()), id: \.offset) { _, r in
                            VStack(alignment: .leading, spacing: 4) {
                                Text("\(r["model"]?.string ?? "Snapshot") · \(r["target"]?.string ?? "")").font(.callout.bold())
                                Text("Issued \(r["issued_at"]?.string ?? "") · cutoff \(r["origin"]?.string ?? "")").font(.caption2)
                                Text("\(scopeText(r["scope"]?.string)) · \(r["status"]?.string ?? "")").font(.caption)
                                Text(r["kind"]?.string ?? "Snapshot").font(.caption2)
                                Text("Expected \(number(r["expected"])) · actual \(number(r["actual"])) · error \(number(r["error"])) kWh").font(.caption)
                                if let range = r["range"]?.array, range.count == 2 {
                                    Text("P10–P90: \(number(range[0]))–\(number(range[1])) kWh").font(.caption)
                                }
                            }.padding(.vertical, 6)
                        }
                    }
                    Button("Refresh scores") { Task { await platform.refreshForecastJournal() } }
                }
                ActionMessages()
            }.padding(.top, 12)
        } label: {
            Label("Forecast Time Machine", systemImage: "clock.arrow.circlepath").font(.headline)
        }
        .dsCard()
        .sheet(isPresented: $showEvidence) {
            ForecastEvidenceEntry(source: source)
                .environmentObject(platform)
        }
        .task(id: "\(platform.workspace.value?.workspace ?? "")|\(source)") {
            await platform.refreshTimeMachine(source: source)
            if let origin = platform.timeMachine.value?["origin"]?.string, let date = PlatDate.parse(origin) { cutoff = date }
            await platform.issueCurrentTimeMachine(source: source)
            await platform.refreshForecastJournal()
            // Refresh scores while this forecasting screen is open; snapshots stay immutable.
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(60)) } catch { break }
                if Task.isCancelled { break }
                await platform.refreshForecastJournal()
            }
        }
    }
    private func number(_ value: PlatJSON?) -> String {
        value?.double.map { String(format: "%.2f", $0) } ?? "—"
    }
    /// Targets at or after the end of a recorded or measured series (its last_cutoff) can never be revealed.
    /// The live Smappee feed is different: its targets are measured as time passes.
    private func targetsAfterData(_ d: PlatJSON, _ points: [PlatJSON]) -> Int {
        guard source != "smappee", let end = PlatDate.parse(d["last_cutoff"]?.string) else { return 0 }
        return points.filter { (PlatDate.parse($0["target"]?.string) ?? .distantPast) >= end }.count
    }
    /// The backend's scope key ("recorded:", "recorded:MAIN", "smappee:SAN:<mapping>") in the picker's own words.
    private func scopeText(_ scope: String?) -> String {
        let parts = (scope ?? "").split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        let key = parts.first ?? ""
        let source = ["recorded": "Recorded periods", "hourly": "Measured hourly", "smappee": "Smappee hourly (UTC)"][key] ?? key
        let campus = parts.count > 1 ? (["MAIN": "Main Campus", "SAN": "SAN Campus"][parts[1]] ?? parts[1]) : ""
        return [source, campus].filter { !$0.isEmpty }.joined(separator: " · ")
    }
    @ViewBuilder private func comparison(_ d: PlatJSON) -> some View {
        let points = d["points"]?.array ?? []
        Text("Compare models").font(.headline)
        ForEach(names, id: \.self) { name in
            Toggle(name, isOn: Binding(get: { visibleModels.contains(name) }, set: { on in
                if on { visibleModels.insert(name) } else { visibleModels.remove(name) }
            }))
        }
        Chart {
            ForEach(Array((d["history"]?.array ?? []).enumerated()), id: \.offset) { _, p in
                if let date = PlatDate.chartDate(p["target"]?.string), let value = p["value"]?.double {
                    LineMark(x: .value("Time", date), y: .value("kWh", value), series: .value("Series", "Known readings"))
                        .foregroundStyle(by: .value("Series", "Known readings"))
                }
            }
            if let date = PlatDate.chartDate(d["origin"]?.string) {
                RuleMark(x: .value("Cutoff", date)).lineStyle(StrokeStyle(dash: [3, 3])).annotation(position: .top) { Text("Cutoff").font(.caption2) }
            }
            ForEach(Array(points.enumerated()), id: \.offset) { _, p in
                if let date = PlatDate.chartDate(p["target"]?.string) {
                    ForEach(names.filter { visibleModels.contains($0) }, id: \.self) { name in
                        if let value = p["predictions"]?[name]?.double {
                            PointMark(x: .value("Time", date), y: .value("kWh", value))
                                .foregroundStyle(by: .value("Series", name)).symbolSize(65)
                            if let range = p["ranges"]?[name]?.array, range.count == 2 {
                                RuleMark(x: .value("Time", date), yStart: .value("P10", range[0].double ?? value), yEnd: .value("P90", range[1].double ?? value))
                                    .foregroundStyle(by: .value("Series", name)).opacity(0.4)
                            }
                        }
                    }
                    if let actual = p["actual"]?.double {
                        PointMark(x: .value("Time", date), y: .value("kWh", actual)).foregroundStyle(by: .value("Series", "Revealed actual")).symbol(.diamond).symbolSize(90)
                    }
                }
            }
            if let miss = d["worst_miss"], let date = PlatDate.chartDate(miss["target"]?.string) {
                RuleMark(x: .value("Largest miss", date)).foregroundStyle(.red.opacity(0.5))
                    .annotation(position: .top) { Text("Largest miss").font(.caption2) }
            }
        }.frame(height: 260).chartYAxisLabel("kWh")
        Text("Recommended: \(d["selected_model"]?.string ?? "Seasonal Baseline")").font(.headline)
        Text(d["selection_reason"]?.string ?? "").font(.caption).foregroundStyle(.secondary)
        let afterData = targetsAfterData(d, points)
        HStack {
            Button(d["revealed"]?.bool == true ? "Actuals revealed" : "Reveal Actual") {
                Task { await platform.refreshTimeMachine(cutoff: d["origin"]?.string, reveal: true, source: source) }
            }.buttonStyle(.borderedProminent)
            .disabled(d["revealed"]?.bool == true || platform.timeMachineUpdating || (!points.isEmpty && afterData == points.count))
            Button("Save to Journal") {
                Task { await platform.saveTimeMachine(cutoff: d["origin"]?.string ?? "", source: source) }
            }.buttonStyle(.bordered).disabled(platform.busy || platform.timeMachineUpdating)
            if platform.timeMachineUpdating { ProgressView().padding(.leading, 4) }
        }
        if afterData > 0 {
            // At the latest cutoff every target lies after the end of the recorded data: revealing showed "Actual: — kWh".
            Text("The recorded data run until \(PlatDate.text(d["last_cutoff"]?.string, style: "d MMM yyyy HH:mm")), so "
                 + (afterData == points.count ? "these targets have" : "\(afterData) of these targets have")
                 + " no outcome to reveal. Pick an earlier cutoff to score the forecasts against what happened.")
                .font(.caption).foregroundStyle(.secondary)
        }
        ForEach(Array(points.enumerated()), id: \.offset) { _, p in
            VStack(alignment: .leading, spacing: 5) {
                Text(tmTarget(p["target"]?.string, period: d["period"]?.string)).font(.callout.bold())
                ForEach(names, id: \.self) { name in
                    // Units go on the forecast itself; the error is shown only once the actual has been revealed.
                    Text("\(name): \(number(p["predictions"]?[name])) kWh" + (p["errors"]?[name]?.double != nil ? " · error \(number(p["errors"]?[name])) kWh" : "")).font(.caption)
                }
                if d["revealed"]?.bool == true {
                    if p["actual"]?.double != nil {
                        Text("Actual: \(number(p["actual"])) kWh").font(.caption.bold())
                        Text("Closest: \(p["winner"]?.string ?? "—")").font(.caption.bold())
                    } else {
                        // Recorded data never arrive after their end; only the live Smappee feed is still "awaiting" an actual.
                        Text(source == "smappee" ? "Actual: not measured yet" : "Actual: none recorded for this period").font(.caption.bold())
                    }
                }
                if let terms = p["terms"], let correction = terms["correction"]?.double, let seasonal = terms["seasonal"]?.double {
                    Text(hybridEquation(seasonal: seasonal, correction: correction)).font(.caption)
                    DisclosureGroup("Why this correction?") {
                        let contributions = terms["ridge_contributions"]?.array ?? []
                        let labels = terms["features"]?.array ?? []
                        ForEach(Array(contributions.enumerated()), id: \.offset) { i, term in
                            Text("\(i < labels.count ? labels[i].string ?? "Input" : "Input"): \(number(term)) kWh").font(.caption)
                        }
                        Text(terms["note"]?.string ?? "").font(.caption2)
                    }
                }
            }
        }
        Text("How often does it win?").font(.headline)
        Text("Same historical cutoffs and targets for all three models. MAE is in kWh; win and coverage values are fractions.").font(.caption).foregroundStyle(.secondary)
        ForEach(Array((d["metrics"]?.array ?? []).enumerated()), id: \.offset) { _, m in
            Text("\(m["model"]?.string ?? ""): MAE \(number(m["mae"])) · wins \(number(m["win_rate"])) · P10–P90 coverage \(number(m["coverage"])) · \(Int(m["count"]?.double ?? 0)) targets").font(.caption)
        }
        if let miss = d["worst_miss"], !miss.isNull {
            // The target is a source-clock day ("2021-12-14T00:00:00"); written as the other target headings are ("14 Dec 2021").
            Text("Why did it miss? Target day \(PlatDate.text(miss["target"]?.string))").font(.headline)
            Text("Expected \(number(miss["expected"])) · recorded \(number(miss["actual"])) kWh").font(.callout)
            Text(miss["evidence"]?.string ?? "").font(.caption)
            ForEach(Array((miss["context"]?.array ?? []).enumerated()), id: \.offset) { _, item in
                VStack(alignment: .leading, spacing: 4) {
                    Text(item["title"]?.string ?? "Recorded context").font(.callout.bold())
                    Text(item["details"]?.string ?? "").font(.caption)
                    Text(item["source_ref"]?.string ?? "").font(.caption2).textSelection(.enabled)
                    Text(item["known_at_cutoff"]?.bool == true ? "Known at cutoff" : "Revealed afterward; excluded from forecasting inputs").font(.caption2).foregroundStyle(.secondary)
                }
            }
        }
        if let decision = d["decision"] {
            Text("Decision Replay · \(decision["action"]?.string ?? "ABSTAIN")").font(.headline)
            Text(decision["reason"]?.string ?? "").font(.caption)
            // Labelled: on its own, "Next target demand exceeds the previous 90-day daily mean." read as a finding.
            if let assumption = decision["assumption"]?.string { Text("Assumption tested: \(assumption)").font(.caption) }
            ForEach(Array((decision["missing_evidence"]?.array ?? []).enumerated()), id: \.offset) { _, item in
                Label(item.string ?? "Evidence needed", systemImage: "doc.badge.clock").font(.caption).foregroundStyle(.secondary)
            }
            ForEach(Array((decision["evidence_known_at_cutoff"]?.array ?? []).enumerated()), id: \.offset) { _, item in
                Text("Evidence: \(item["title"]?.string ?? "") · \(item["source_ref"]?.string ?? "")").font(.caption)
            }
            if let held = decision["assumption_held"]?.bool { Text(held ? "Demand assumption held." : "Demand assumption did not hold.").font(.callout.bold()) }
        }
        Text(d["note"]?.string ?? "").font(.caption2).foregroundStyle(.secondary)
    }
}


private struct ForecastEvidenceEntry: View {
    let source: String
    @EnvironmentObject private var platform: PlatformStore
    @Environment(\.dismiss) private var dismiss
    @State private var kind = "EVENT"
    @State private var title = ""
    @State private var details = ""
    @State private var reference = ""
    @State private var start = Date()
    @State private var end = Date().addingTimeInterval(3600)
    @State private var known = Date()
    @State private var verified = false
    @State private var busy = false
    @State private var error: String?

    private func stamp(_ date: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        f.timeZone = TimeZone(secondsFromGMT: 0)
        return f.string(from: date)
    }
    var body: some View {
        NavigationStack {
            Form {
                Section("Sourced evidence") {
                    Picker("Type", selection: $kind) {
                        ForEach(["EVENT", "OUTAGE", "WEATHER", "CAPACITY", "FINANCE"], id: \.self) { Text($0).tag($0) }
                    }
                    TextField("Title", text: $title)
                    TextField("Observed facts and relevant scope", text: $details, axis: .vertical).lineLimit(3...6)
                    TextField("Source URL, document or record reference", text: $reference)
                    Toggle("I verified this against the stated source", isOn: $verified)
                }
                Section("Source calendar / UTC for hourly logger data") {
                    DatePicker("Period starts", selection: $start)
                    DatePicker("Period ends", selection: $end)
                    DatePicker("Source first available", selection: $known, in: ...Date())
                    Text("The source-available time controls whether evidence can appear in Decision Replay. Records are saved to this workspace and selected campus/source. Evidence describes context; it does not prove causation or replace a capacity or financial calculation.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let error { Text(error).foregroundStyle(.red) }
                Button(busy ? "Saving…" : "Save evidence") { Task { await save() } }
                    .disabled(busy || title.isEmpty || details.isEmpty || reference.isEmpty || end <= start)
            }
            .environment(\.timeZone, TimeZone(secondsFromGMT: 0)!)
            .navigationTitle("Forecast evidence")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
    }
    private struct EvidencePayload: Encodable {
        let source: String
        let kind: String
        let title: String
        let details: String
        let source_ref: String
        let starts_at: String
        let ends_at: String
        let known_at: String
        let verified: Bool
    }
    @MainActor private func save() async {
        busy = true
        defer { busy = false }
        let body = EvidencePayload(source: source, kind: kind, title: title, details: details,
            source_ref: reference, starts_at: stamp(start), ends_at: stamp(end), known_at: stamp(known), verified: verified)
        do {
            _ = try await APIClient.shared.postData(baseURL: platform.baseURL(), path: "/api/v1/platform/forecast/evidence", body: body)
            let origin = platform.timeMachine.value?["origin"]?.string
            let revealed = platform.timeMachine.value?["revealed"]?.bool ?? false
            await platform.refreshTimeMachine(cutoff: origin, reveal: revealed, source: source)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}

/// A Time Machine target as a date, not the backend's "2021-12-31T00:00:00": "Target day 31 Dec 2021" (daily),
/// "Target month Dec 2021" (monthly) or "Target hour 31 Dec 2021 14:00" (hourly).
/// One row of Baseline vs scenario: when either side has decimals, both get one ("8,891.0" beside "9,306.1", not "8,891").
private func scenarioCells(_ pair: PlatJSON) -> (String, String) {
    let a = pair.array?.first, b = pair.array?.dropFirst().first
    let fractional = [a, b].contains { v in v?.double.map { $0.rounded() != $0 } ?? false }
    func text(_ v: PlatJSON?) -> String {
        guard let v else { return "—" }
        if fractional, let d = v.double { return PlatJSON.formatFixed(d, digits: 1) }
        return v.displayText
    }
    return (text(a), text(b))
}

private func tmTarget(_ s: String?, period: String?) -> String {
    switch period {
    case "HOUR": return "Target hour " + PlatDate.text(s, style: "d MMM yyyy HH:mm")
    case "MONTH": return "Target month " + PlatDate.text(s, style: "MMM yyyy")
    default: return "Target day " + PlatDate.text(s, style: "d MMM yyyy")
    }
}

/// One percentile with a fixed number of decimals, so P10 · P50 · P90 read alike: "0.00 · 15.09 · 35.01" (it read "0 · 15.09 · 35.01").
fileprivate func fixedStat(_ j: PlatJSON?, _ digits: Int) -> String {
    j?.double.map { PlatJSON.formatFixed($0, digits: digits) } ?? "—"
}

/// The Time Machine's hybrid line, built from the same two-decimal figures the card shows, so it adds up on screen:
/// "Hybrid = seasonal 2210.61 + ML correction 102.74" (it read 102.75 next to a hybrid of 2313.35). A negative correction
/// gets a real minus sign, and when the backend floored the hybrid at 0 kWh the line says so.
fileprivate func hybridEquation(seasonal: Double, correction: Double) -> String {
    let raw = seasonal + correction
    let seasonalText = String(format: "%.2f", seasonal)
    if raw < 0 {
        return "Hybrid = seasonal \(seasonalText) + ML correction \(minusSigned(correction)) = \(minusSigned(raw)), floored at 0 kWh"
    }
    let shown = (Double(String(format: "%.2f", raw)) ?? raw) - (Double(seasonalText) ?? seasonal)
    return "Hybrid = seasonal \(seasonalText) + ML correction \(minusSigned(shown))"
}

fileprivate func minusSigned(_ v: Double) -> String {
    let text = String(format: "%.2f", abs(v))
    return v < 0 && text != "0.00" ? "−\(text)" : text
}

/// The emission-factor class in words; the screen showed the raw code "REGIONAL_REFERENCE".
fileprivate func emissionClassText(_ code: String?) -> String {
    switch code {
    case "REGIONAL_REFERENCE": return "regional reference factor"
    case "OPERATOR_ENTERED": return "entered by the operator"
    case .some(let c) where !c.isEmpty: return c.replacingOccurrences(of: "_", with: " ").lowercased()
    default: return "class not stated"
    }
}
