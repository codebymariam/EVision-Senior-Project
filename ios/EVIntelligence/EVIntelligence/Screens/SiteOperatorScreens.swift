import Charts
import SwiftUI

// MARK: - v19.0 virtual charging site — operator experience (Home / Live / Insights / Alerts)
// Data come from the virtual site's simulated source; a single "SIMULATED SITE" badge labels them.
// Research diagnostics (trust rule, model performance, one-hour CVaR demo, provenance) live in Settings → Research & Validation.

private let zone = TimeDisplay.simulatorZone

/// A local (Asia/Dubai) calendar day at noon, for daily bar charts.
func opsDayDate(_ day: String) -> Date? {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = TimeDisplay.simulatorZone
    f.dateFormat = "yyyy-MM-dd HH:mm"
    return f.date(from: day + " 12:00")
}

/// v20.0: Insights are grouped (Demand · Forecasting · Chargers · Finance · Sustainability · Planning).
/// Site setup moved to the Infrastructure tab so equipment is shown in one place only.
enum SiteInsightsSection: String, CaseIterable, Identifiable {
    case trends = "Demand"
    case forecasts = "Forecasting"
    case capacity = "Chargers"
    case finance = "Finance"
    case sustainability = "Sustainability"
    case outlook = "Planning"
    var id: String { rawValue }
    var group: InsightGroup {
        switch self {
        case .trends: return .demand
        case .forecasts: return .forecasting
        case .capacity: return .chargers
        case .finance: return .finance
        case .sustainability: return .sustainability
        case .outlook: return .planning
        }
    }
    static func from(_ g: InsightGroup) -> SiteInsightsSection { allCases.first { $0.group == g } ?? .trends }
}

private struct SiteHeader: View {
    @EnvironmentObject private var site: SiteStore
    let ops: SiteOperations?

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            SimulatedSiteBadge()
            if let c = site.control {
                StatusBadge(text: c.isPlaying ? "RECEIVING READINGS" : "PAUSED", tone: c.isPlaying ? .healthy : .neutral,
                            symbol: c.isPlaying ? "dot.radiowaves.left.and.right" : "pause.fill")
                Text("Site clock \(TimeDisplay.format(c.simulatedClock, zone: zone, style: .dayTime))")
                    .font(DS.Typography.meta.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
            }
            Spacer(minLength: DS.Spacing.xs)
            if let c = site.control {
                Menu {
                    Button(c.isPlaying ? "Pause" : "Play") { Task { c.isPlaying ? await site.pause() : await site.play() } }
                    Button("Advance 1 hour") { Task { await site.step(1) } }
                    Button("Advance 6 hours") { Task { await site.step(6) } }
                } label: {
                    Label("Data source", systemImage: "slider.horizontal.3").font(DS.Typography.meta)
                }
                .accessibilityLabel("Simulated data source controls")
            }
        }
    }
}

// MARK: Home

struct SiteOpsHomeView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var site: SiteStore
    @AppStorage("siteInsightsSection") private var insightsSection = SiteInsightsSection.trends.rawValue
    @State private var showSettings = false
    @State private var whyForecast: WhyForecastTarget?
    @State private var whyDecision: WhyDecisionSource?

    var body: some View {
        ScreenScaffold(title: "Home", subtitle: "Charging site overview", content: { wide in
            SiteHeader(ops: ops.siteOps.value)
            if let o = ops.siteOps.value {
                if !o.available {
                    EmptyStateView(symbol: "bolt.horizontal.circle", title: "No readings yet", message: o.reason ?? "", tone: .warning).dsCard()
                } else if let e = o.energy, let cap = o.capacity, let u = o.utilization {
                    kpis(o, e, cap, u)
                    AdaptiveColumns(wide: wide) {
                        summaryCard(o)
                        SiteForecastHomeCard(onOpenLive: { app.selectedTab = .activity }, onExplain: { whyForecast = WhyForecastTarget(horizon: 1) })
                        if let dvc = o.demandVsCapacity { OpsDemandCapacityChart(dvc: dvc, forecasts: o.forecasts ?? []) }
                    } secondary: {
                        alertsCard(o)
                        planningCard(o)
                        OpsOutlookTile(summary: o.outlook) { insightsSection = SiteInsightsSection.outlook.rawValue; app.selectedTab = .insights }
                    }
                }
            } else if let err = ops.siteOps.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Site data unavailable", message: err, tone: .critical).dsCard()
            } else {
                LoadingCard(message: "Loading site overview…")
            }
        }, onRefresh: { await ops.refreshOperations(); await site.refreshLive() })
        .task { await ops.refreshOperations() }
        .sheet(isPresented: $showSettings) { NavigationStack { OperatorSettingsSheet(isKU: false) } }
        .adaptiveSheet(item: $whyForecast) { t in NavigationStack { WhyForecastSheet(target: t) } }
        .adaptiveSheet(item: $whyDecision) { s in NavigationStack { WhyDecisionSheet(source: s) } }
    }

    @ViewBuilder
    private func kpis(_ o: SiteOperations, _ e: OpsEnergy, _ cap: OpsCapacity, _ u: OpsUtilization) -> some View {
        let next = o.forecasts?.first { $0.horizonHours == 1 }
        let co2 = OpsFmt.co2(e.today.co2Kg)
        OpsKPIGrid {
            OpsKPITile(label: "Energy today", value: OpsFmt.kwh(e.todayKwh), unit: "kWh",
                       caption: "\(e.todayHours) h so far · \(e.todayLocalDate)", symbol: "bolt.fill")
            OpsKPITile(label: "Last 7 days", value: OpsFmt.kwh(e.last7dKwh), unit: "kWh",
                       caption: "\(OpsFmt.kwh(e.monthToDateKwh)) kWh in \(e.monthLabel)", symbol: "calendar")
            OpsKPITile(label: "Expected next hour", value: OpsFmt.kwh(next?.p50Kwh, digits: 2), unit: "kWh",
                       caption: next.map { "Likely \(OpsFmt.kwh($0.lowerKwh, digits: 2))–\(OpsFmt.kwh($0.upperKwh, digits: 2)) kWh" } ?? "No forecast yet",
                       symbol: "chart.line.uptrend.xyaxis")
            OpsKPITile(label: "Capacity use (last hour)", value: OpsFmt.pct(u.latestHour), unit: nil,
                       caption: "of \(OpsFmt.kwh(cap.hourlyCapacityKwh, digits: 2)) kWh/h available", tone: OpsFmt.utilizationTone(u.latestHour),
                       symbol: "gauge.with.dots.needle.50percent")
            Button { insightsSection = SiteInsightsSection.sustainability.rawValue; app.selectedTab = .insights } label: {
                OpsKPITile(label: "Estimated CO₂e today", value: co2.0, unit: co2.1,
                           caption: "From charging electricity (simulated energy) · \(o.settings.labels.emissions)", symbol: "leaf")
            }
            .buttonStyle(.plain)
            Button { showSettings = true } label: {
                OpsKPITile(label: "Electricity cost today", value: e.today.costAed.map { OpsFmt.aed($0) } ?? "Tariff not set",
                           unit: e.today.costAed == nil ? nil : "AED", caption: e.today.costAed == nil ? "Tap to enter your tariff" : o.settings.labels.tariff,
                           symbol: "banknote")
            }
            .buttonStyle(.plain)
        }
    }

    private func summaryCard(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Operational summary", subtitle: "Generated from the latest readings", symbol: "text.alignleft")
            ForEach(o.summary ?? [], id: \.self) { line in
                HStack(alignment: .top, spacing: DS.Spacing.xs) {
                    Circle().fill(DS.Palette.teal).frame(width: 6, height: 6).padding(.top, 6)
                    Text(line).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
                }
            }
            if let u = o.utilization?.last7d, let bands = u.hoursAtOrAbove {
                OpsUtilizationBar(value: u.value, label: "Average utilization, last 7 days (\(o.utilization?.windowLabel ?? ""))")
                Text(bands.map { "\(OpsFmt.pct($0.share)) of hours ≥ \(OpsFmt.pct($0.threshold))" }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
    }

    private func alertsCard(_ o: SiteOperations) -> some View {
        let items = (o.recommendations ?? []).sorted { rank($0.severity) < rank($1.severity) }
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack {
                SectionHeader("Key alerts", subtitle: items.isEmpty ? "Nothing needs attention" : counted(items.count, "item"), symbol: "bell")
                Button("All alerts") { app.selectedTab = .alerts }.font(DS.Typography.meta)
            }
            ForEach(items.prefix(3)) { OpsRecommendationRow(rec: $0) }
        }
        .dsCard()
    }

    private func planningCard(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Infrastructure", subtitle: "Short-term status", symbol: "ev.charger")
            HStack {
                StatusBadge(text: o.planning?.action == "MONITOR" ? "MONITOR" : "REVIEW DATA", tone: o.planning?.action == "MONITOR" ? .healthy : .neutral)
                if let cap = o.capacity {
                    Text("\(cap.chargers) chargers · \(OpsFmt.kwh(cap.availableKw, digits: 1)) kW available").font(DS.Typography.meta)
                }
                Spacer()
            }
            Text(o.planningNote).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            Button { whyDecision = .current } label: { Label("Why this decision?", systemImage: "questionmark.bubble") }
                .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
        }
        .dsCard()
    }

    private func rank(_ s: String) -> Int { s == "CRITICAL" ? 0 : s == "WARNING" ? 1 : 2 }
}

// MARK: Live

struct SiteOpsLiveView: View {
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var site: SiteStore
    @State private var showControls = false
    @State private var whyForecast: WhyForecastTarget?

    var body: some View {
        ScreenScaffold(title: "Live", subtitle: "Incoming readings, forecasts and capacity", content: { wide in
            SiteHeader(ops: ops.siteOps.value)
            DisclosureGroup(isExpanded: $showControls) {
                SiteClockBar()
            } label: {
                Label("Simulated data source controls", systemImage: "slider.horizontal.3").font(DS.Typography.meta.weight(.semibold))
            }
            .padding(DS.Spacing.s)
            .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            if let o = ops.siteOps.value, o.available {
                forecastCards(o)
                SiteForecastHistoryCard(onExplain: { whyForecast = WhyForecastTarget(horizon: $0) })
                if let h = site.history.value, h.available {
                    AdaptiveColumns(wide: wide) {
                        LatestReadingCheckCard(history: h, onExplain: { whyForecast = WhyForecastTarget(horizon: $0) })
                    } secondary: {
                        RevisionExplorerCard(history: h)
                    }
                }
                AdaptiveColumns(wide: wide) {
                    if let dvc = o.demandVsCapacity { OpsDemandCapacityChart(dvc: dvc, forecasts: o.forecasts ?? [], title: "Last 48 hours vs capacity") }
                } secondary: {
                    utilizationCard(o)
                    incoming(o)
                    dataStatus(o)
                }
            } else if let err = ops.siteOps.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Live data unavailable", message: err, tone: .critical).dsCard()
            } else {
                LoadingCard(message: "Loading live data…")
            }
        }, onRefresh: { await ops.refreshOperations(); await site.refreshLive() })
        .task { await ops.refreshOperations() }
        .adaptiveSheet(item: $whyForecast) { t in NavigationStack { WhyForecastSheet(target: t) } }
    }

    private func forecastCards(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecasts", subtitle: "Energy expected in one specific hour — each horizon is separate, never a total", symbol: "chart.line.uptrend.xyaxis")
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                ForEach(o.forecasts ?? []) { f in
                    VStack(alignment: .leading, spacing: 4) {
                        Text("In \(f.horizonHours) h").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        Text("\(OpsFmt.kwh(f.p50Kwh, digits: 2)) kWh").font(.title3.weight(.semibold).monospacedDigit())
                        Text("Likely \(OpsFmt.kwh(f.lowerKwh, digits: 2))–\(OpsFmt.kwh(f.upperKwh, digits: 2))").font(.caption.monospacedDigit())
                        OpsUtilizationBar(value: f.utilizationP50, label: "Capacity use")
                        StatusBadge(text: riskLabel(f.risk), tone: f.risk == "WITHIN_CAPACITY" ? .healthy : .warning)
                        Text("Hour ending \(TimeDisplay.format(f.targetHourEnd, zone: zone, style: .dayTime))").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                        Button { whyForecast = WhyForecastTarget(horizon: f.horizonHours) } label: {
                            Label("Why?", systemImage: "questionmark.circle").font(.caption.weight(.semibold))
                        }
                        .buttonStyle(.borderless).tint(DS.Palette.tealDeep)
                        .accessibilityLabel("Why this \(f.horizonHours) hour forecast?")
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dsInset()
                }
            }
            if let r = o.forecastReliability?.h1 {
                Text("Next-hour reliability: \(r.inside) of the last \(r.n) actual hours fell inside the likely range (\(OpsFmt.pct(r.share)); target 80%).")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    private func riskLabel(_ r: String) -> String {
        switch r {
        case "WITHIN_CAPACITY": return "WITHIN CAPACITY"
        case "UPPER_BOUND_EXCEEDS_CAPACITY": return "MAY EXCEED CAPACITY"
        default: return "LIKELY ABOVE CAPACITY"
        }
    }

    private func utilizationCard(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Charging capacity & utilization", subtitle: o.utilization?.windowLabel, symbol: "gauge.with.dots.needle.50percent")
            if let cap = o.capacity, let u = o.utilization {
                KeyValueRow(label: "Chargers", value: "\(cap.chargers) × \(OpsFmt.kwh(cap.perChargerKw)) kW")
                KeyValueRow(label: "Available per hour", value: "\(OpsFmt.kwh(cap.hourlyCapacityKwh, digits: 2)) kWh (availability \(OpsFmt.pct(cap.availability)))")
                KeyValueRow(label: "Electrical limit", value: cap.electricalLimitKw.map { "\(OpsFmt.kwh($0)) kW" } ?? "Not entered")
                OpsUtilizationBar(value: u.latestHour, label: "Latest hour")
                OpsUtilizationBar(value: u.last24h.value, label: "Last 24 h")
                OpsUtilizationBar(value: u.last7d.value, label: "Last 7 days")
                Text(u.definition).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                ForEach(cap.notes, id: \.self) { Text($0).font(.caption).foregroundStyle(DS.Palette.amber) }
            }
        }
        .dsCard()
    }

    private func incoming(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Incoming readings", subtitle: "Newest first · validated and stored once per hour", symbol: "tray.and.arrow.down")
            ForEach((o.demandVsCapacity?.hours ?? []).suffix(10).reversed()) { h in
                HStack {
                    Text(TimeDisplay.format(h.hourEndingUtc, zone: zone, style: .dayTime)).font(.callout.monospacedDigit())
                    Spacer()
                    Text("\(OpsFmt.kwh(h.kwh, digits: 2)) kWh").font(.callout.monospacedDigit())
                    StatusBadge(text: h.kind == "SIMULATED_LIVE" ? "NEW" : "EARLIER", tone: h.kind == "SIMULATED_LIVE" ? .healthy : .neutral)
                }
            }
            Text("NEW = generated since the data source started · EARLIER = the site's prior history (also simulated).")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private func dataStatus(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Data status", subtitle: nil, symbol: "checkmark.shield")
            if let dq = o.dataQuality {
                KeyValueRow(label: "Feed", value: dq.feedStatus)
                KeyValueRow(label: "Last update", value: TimeDisplay.relative(dq.lastUpdate))
                KeyValueRow(label: "Coverage, last 7 days", value: OpsFmt.pct(dq.coverageLast7Days))
                KeyValueRow(label: "Rejected readings (recent)", value: "\(dq.quarantinedRecent)")
                if !dq.recentGaps.isEmpty {
                    Text("\(counted(dq.recentGaps.map(\.missingHours).reduce(0, +), "missing hour")) recently — never filled with zeros.")
                        .font(.caption).foregroundStyle(DS.Palette.amber)
                }
            }
        }
        .dsCard()
    }
}

// MARK: Insights

struct SiteOpsInsightsView: View {
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var site: SiteStore
    @AppStorage("siteInsightsSection") private var section = SiteInsightsSection.trends.rawValue
    @State private var showSettings = false
    @State private var showConfig = false
    @State private var whyForecast: WhyForecastTarget?

    private var current: SiteInsightsSection { SiteInsightsSection(rawValue: section) ?? .trends }

    var body: some View {
        ScreenScaffold(title: "Insights", subtitle: "Demand, capacity, sustainability and planning", content: { wide in
            SiteHeader(ops: ops.siteOps.value)
            GroupTabBar(tabs: InsightGroup.allCases.map { GroupTab(id: $0, title: $0.title, symbol: $0.symbol) },
                        selection: Binding(get: { current.group }, set: { section = SiteInsightsSection.from($0).rawValue }))
            if current == .outlook {
                OutlookSectionView()
            } else if let o = ops.siteOps.value, o.available {
                switch current {
                case .trends: trends(o, wide: wide)
                case .forecasts: forecasts(wide: wide)
                case .capacity: capacity(o, wide: wide)
                case .finance: finance(o)
                case .sustainability: sustainability(o)
                case .outlook: EmptyView()
                }
            } else if let err = ops.siteOps.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Insights unavailable", message: err, tone: .critical).dsCard()
            } else {
                LoadingCard(message: "Loading insights…")
            }
        }, onRefresh: { await ops.refreshOperations() })
        .task { await ops.refreshOperations() }
        .sheet(isPresented: $showSettings) { NavigationStack { OperatorSettingsSheet(isKU: false) } }
        .sheet(isPresented: $showConfig) { NavigationStack { SiteConfigSheet() } }
        .adaptiveSheet(item: $whyForecast) { t in NavigationStack { WhyForecastSheet(target: t) } }
    }

    /// v19.2: detailed forecast performance — accuracy over time, per-horizon comparison with simple baselines, revisions.
    @ViewBuilder
    private func forecasts(wide: Bool) -> some View {
        ForecastAccuracyCard()
        AdaptiveColumns(wide: wide) {
            horizonTable
        } secondary: {
            if let h = site.history.value, h.available { RevisionExplorerCard(history: h) }
        }
    }

    private var horizonTable: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("By horizon — last 14 simulated days", subtitle: "Each horizon predicts ONE target hour; compared with simple baselines on the same hours", symbol: "tablecells")
            if let p = site.performance.value {
                ForEach([1, 6, 24], id: \.self) { h in
                    if let hp = p.horizons[String(h)] {
                        let s = hp.last14Days
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text("+\(h) h").font(.callout.weight(.semibold))
                                Spacer()
                                Button { whyForecast = WhyForecastTarget(horizon: h) } label: { Label("Why this forecast?", systemImage: "questionmark.circle") }
                                    .font(.caption).buttonStyle(.borderless)
                            }
                            Text("MAE \(OpsFmt.kwh(s.maeKwh, digits: 2)) kWh · RMSE \(OpsFmt.kwh(s.rmseKwh, digits: 2)) · inside 80 % range \(OpsFmt.pct(s.coverage80)) · \(s.n) scored")
                                .font(.caption.monospacedDigit())
                            Text("Baselines: same hour yesterday \(OpsFmt.kwh(s.seasonal24MaeKwh, digits: 2)) · same hour last week \(OpsFmt.kwh(s.seasonal168MaeKwh, digits: 2)) kWh MAE")
                                .font(.caption2.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                        }
                        .dsInset()
                    }
                }
                Text(p.metricsNote).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            } else {
                LoadingCard(message: "Loading model performance…").task { await site.refreshInsights() }
            }
        }
        .dsCard()
    }

    @ViewBuilder
    private func trends(_ o: SiteOperations, wide: Bool) -> some View {
        let days = (o.daily ?? []).compactMap { d in opsDayDate(d.date).map { (date: $0, d: d) } }
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Daily energy", subtitle: "Last 30 days · lighter bars are incomplete days", symbol: "chart.bar")
            Chart(days, id: \.d.date) { x in
                BarMark(x: .value("Day", x.date, unit: .day), y: .value("kWh", x.d.kwh))
                    .foregroundStyle(x.d.complete ? DS.Palette.teal : DS.Palette.teal.opacity(0.35))
            }
            .chartYAxisLabel("kWh per day", position: .leading)
            .frame(height: 200)
        }
        .dsCard()
        if let p = o.profiles {
            AdaptiveColumns(wide: wide) {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader("Typical hour-of-day pattern", subtitle: p.basis, symbol: "clock")
                    Chart {
                        ForEach(p.hourOfDay.filter { $0.p10Kwh != nil }) { h in
                            AreaMark(x: .value("Hour", h.hour), yStart: .value("P10", h.p10Kwh ?? 0), yEnd: .value("P90", h.p90Kwh ?? 0))
                                .foregroundStyle(DS.Palette.teal.opacity(0.15))
                        }
                        ForEach(p.hourOfDay.filter { $0.meanKwh != nil }) { h in
                            LineMark(x: .value("Hour", h.hour), y: .value("Average", h.meanKwh ?? 0)).foregroundStyle(DS.Palette.teal)
                        }
                    }
                    .chartXAxisLabel("Local hour")
                    .chartYAxisLabel("kWh per hour", position: .leading)
                    .frame(height: 190)
                    if let peak = p.hourOfDay.max(by: { ($0.meanKwh ?? 0) < ($1.meanKwh ?? 0) }) {
                        Text("Busiest time on average: \(String(format: "%02d:00", peak.hour))–\(String(format: "%02d:00", (peak.hour + 1) % 24)). Band = 10th–90th percentile.")
                            .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                }
                .dsCard()
            } secondary: {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader("By day of week", subtitle: "Average energy per complete day", symbol: "calendar")
                    Chart(p.weekday.filter { $0.meanDailyKwh != nil }) { d in
                        BarMark(x: .value("Day", d.label), y: .value("kWh", d.meanDailyKwh ?? 0)).foregroundStyle(DS.Palette.teal)
                    }
                    .chartYAxisLabel("kWh per day", position: .leading)
                    .frame(height: 190)
                }
                .dsCard()
            }
        }
    }

    @ViewBuilder
    private func capacity(_ o: SiteOperations, wide: Bool) -> some View {
        if let dvc = o.demandVsCapacity { OpsDemandCapacityChart(dvc: dvc, forecasts: o.forecasts ?? []) }
        if let u = o.utilization, let cap = o.capacity {
            AdaptiveColumns(wide: wide) {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader("Utilization", subtitle: u.windowLabel, symbol: "gauge.with.dots.needle.50percent")
                    OpsUtilizationBar(value: u.last24h.value, label: "Last 24 h")
                    OpsUtilizationBar(value: u.last7d.value, label: "Last 7 days")
                    OpsUtilizationBar(value: u.last7d.peakHourUtilization, label: "Busiest hour, last 7 days")
                    ForEach(u.last7d.hoursAtOrAbove ?? []) { b in
                        KeyValueRow(label: "Hours at or above \(OpsFmt.pct(b.threshold))", value: OpsFmt.pct(b.share))
                    }
                    if let s = u.last7d.shareOutsideWindow, s > 0 {
                        Text("\(OpsFmt.pct(s)) of energy was delivered outside operating hours.").font(.caption).foregroundStyle(DS.Palette.amber)
                    }
                    Text(u.definition).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
                .dsCard()
            } secondary: {
                VStack(alignment: .leading, spacing: 0) {
                    SectionHeader("Available capacity", subtitle: cap.source, symbol: "bolt.car")
                    KeyValueRow(label: "Chargers", value: "\(cap.chargers)")
                    KeyValueRow(label: "Power per charger", value: "\(OpsFmt.kwh(cap.perChargerKw)) kW")
                    KeyValueRow(label: "Availability", value: OpsFmt.pct(cap.availability))
                    KeyValueRow(label: "Available charging power", value: "\(OpsFmt.kwh(cap.availableKw)) kW")
                    KeyValueRow(label: "Electrical limit", value: cap.electricalLimitKw.map { "\(OpsFmt.kwh($0)) kW" } ?? "Not entered")
                    KeyValueRow(label: "Other site load", value: cap.baseLoadKw.map { "\(OpsFmt.kwh($0)) kW" } ?? "Not entered")
                    KeyValueRow(label: "Capacity per hour", value: "\(OpsFmt.kwh(cap.hourlyCapacityKwh, digits: 2)) kWh")
                    ForEach(cap.notes, id: \.self) { Text($0).font(.caption).foregroundStyle(DS.Palette.amber).padding(.top, 4) }
                    Button { showConfig = true } label: { Label("Edit site setup", systemImage: "slider.horizontal.3") }
                        .buttonStyle(.bordered).tint(DS.Palette.tealDeep).padding(.top, DS.Spacing.s)
                }
                .dsCard()
            }
        }
    }

    @ViewBuilder
    private func sustainability(_ o: SiteOperations) -> some View {
        if let co2 = o.co2 {
            CO2CategoriesView(co2: co2, recentHours: o.demandVsCapacity?.hours ?? [], onEdit: { showSettings = true })
        } else {
            EmptyStateView(symbol: "leaf", title: "CO₂e not available", message: "No emissions estimate was returned for this site.").dsCard()
        }
    }

    @ViewBuilder
    private func finance(_ o: SiteOperations) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Electricity cost", subtitle: "Cost of the simulated charging energy at your tariff — the virtual site has no revenue data", symbol: "banknote")
            KeyValueRow(label: "Electricity cost today", value: o.energy?.today.costAed.map { "AED \(OpsFmt.aed($0))" } ?? "Tariff not set")
            KeyValueRow(label: "Tariff", value: o.settings.labels.tariff)
            KeyValueRow(label: "Demand charge", value: o.settings.labels.demandCharge)
            if let dc = o.demandCharge {
                KeyValueRow(label: "Demand charge this month", value: dc.applied ? "AED \(OpsFmt.aed(dc.aed))" : "Not applied")
                Text(dc.reason).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            Button { showSettings = true } label: { Label("Edit costs, emissions & hours", systemImage: "pencil") }
                .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
        }
        .dsCard()
    }

}

// MARK: Alerts

struct SiteOpsAlertsView: View {
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var site: SiteStore
    @EnvironmentObject private var app: AppState
    @AppStorage("siteInsightsSection") private var insightsSection = SiteInsightsSection.trends.rawValue
    @State private var whyDecision: WhyDecisionSource?

    var body: some View {
        ScreenScaffold(title: "Alerts", subtitle: "Operational and infrastructure risks, with suggested actions", content: { _ in
            SiteHeader(ops: ops.siteOps.value)
            if let o = ops.siteOps.value {
                let recs = o.recommendations ?? []
                if recs.isEmpty {
                    EmptyStateView(symbol: "checkmark.circle", title: "Nothing needs attention", message: "No operational or data issues right now.", tone: .healthy).dsCard()
                }
                ForEach(["CRITICAL", "WARNING", "INFO"], id: \.self) { sev in
                    let items = recs.filter { $0.severity == sev }
                    if !items.isEmpty {
                        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                            SectionHeader(sev == "INFO" ? "Information" : sev.capitalized, subtitle: counted(items.count, "item"), symbol: OpsFmt.tone(sev).symbol)
                            ForEach(items) { OpsRecommendationRow(rec: $0) }
                        }
                        .dsCard()
                    }
                }
                planning(o)
                unusual(o)
            } else if let err = ops.siteOps.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Alerts unavailable", message: err, tone: .critical).dsCard()
            } else {
                LoadingCard(message: "Loading alerts…")
            }
            systemAlerts
        }, onRefresh: { await ops.refreshOperations(); await site.refreshLive() })
        .task { await ops.refreshOperations() }
        .adaptiveSheet(item: $whyDecision) { s in NavigationStack { WhyDecisionSheet(source: s) } }
    }

    @ViewBuilder
    private func planning(_ o: SiteOperations) -> some View {
        if let s = o.outlook, s.error == nil {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Long-term planning", subtitle: "From your saved EV growth scenario (conditional)", symbol: "chart.line.uptrend.xyaxis.circle")
                OpsRecommendationRow(rec: OpsRecommendation(
                    severity: s.decision == "EXPAND_CONDITIONAL" ? "WARNING" : "INFO", category: "PLANNING",
                    title: "Outlook: \(OpsFmt.decisionLabel(s.decision))",
                    reason: s.pressureThresholdYear.map { "The baseline scenario passes \(OpsFmt.pct(s.pressureThreshold)) of capacity in \(String($0))." }
                        ?? "The baseline scenario stays below the capacity threshold, or capacity cannot be assessed yet.",
                    action: "Review the scenario in Insights → EV growth outlook."))
                HStack {
                    Button("Open outlook") { insightsSection = SiteInsightsSection.outlook.rawValue; app.selectedTab = .insights }
                    Button("Why this decision?") { whyDecision = .current }
                }
                .font(DS.Typography.meta)
            }
            .dsCard()
        }
    }

    @ViewBuilder
    private func unusual(_ o: SiteOperations) -> some View {
        if let ab = o.abnormal, !(ab.unusualHours.isEmpty && ab.outsideForecastRange.isEmpty) {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Abnormal consumption, last 7 days", subtitle: ab.definition, symbol: "waveform.path.ecg")
                ForEach(ab.unusualHours.suffix(8).reversed()) { h in
                    KeyValueRow(label: TimeDisplay.format(h.hourEndingUtc, zone: zone, style: .dayTime),
                                value: "\(OpsFmt.kwh(h.kwh, digits: 2)) kWh vs usual \(OpsFmt.kwh(h.usualKwh, digits: 2)) (\(h.direction.lowercased()))")
                }
                if !ab.outsideForecastRange.isEmpty {
                    Text("\(counted(ab.outsideForecastRange.count, "hour")) fell outside the next-hour likely range.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            .dsCard()
        }
    }

    @ViewBuilder
    private var systemAlerts: some View {
        let items = (site.alerts.value ?? []).filter { ["FEED", "DATA", "FORECAST"].contains($0.category) }
        if !items.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Data feed & system", subtitle: "Technical messages from the data pipeline", symbol: "server.rack")
                ForEach(items) { a in
                    WarningBanner(tone: OpsFmt.tone(a.severity), title: a.title, message: a.detail)
                }
            }
            .dsCard()
        }
    }
}
