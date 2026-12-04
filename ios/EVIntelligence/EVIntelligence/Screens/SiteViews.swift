import Charts
import SwiftUI

// MARK: - Virtual EV Charging Site — Alia Simulator (External Research main workflow)
// Virtual site → incoming simulated hour → Team 1 forecast → uncertainty & trust → target-hour capacity awareness.
// v18.4.1: no stitched 24-hour day, no annual INVEST; the CVaR optimizer is a labelled one-hour research demonstration.
// Every reading is SIMULATED; nothing here is a physical measurement or KU data.

private let siteZone = TimeDisplay.simulatorZone

private func siteDate(_ iso: String?) -> Date? { iso.flatMap { DateParser.parse($0) } }
private func kwh(_ v: Double?, _ digits: Int = 2) -> String { v.map { String(format: "%.\(digits)f", $0) } ?? "—" }
/// Cost units: one-hour evaluation periods produce small numbers, so keep 3 decimals below 100.
private func money(_ v: Double) -> String {
    let f = NumberFormatter()
    f.numberStyle = .decimal
    f.maximumFractionDigits = abs(v) < 100 ? 3 : 0
    f.minimumFractionDigits = abs(v) < 100 && v != 0 ? 2 : 0
    return f.string(from: NSNumber(value: v)) ?? String(format: "%.3f", v)
}

func siteActionTone(_ action: String) -> StatusTone {
    switch action {
    case "INVEST": return .warning
    case "MONITOR": return .healthy
    default: return .neutral
    }
}

func siteTrustTone(_ action: String) -> StatusTone {
    switch action {
    case "LOCAL": return .healthy
    case "ABSTAIN": return .warning
    default: return .neutral
    }
}

private func alertTone(_ severity: String) -> StatusTone {
    switch severity {
    case "CRITICAL": return .critical
    case "WARNING": return .warning
    default: return .info
    }
}

// MARK: - Shared pieces

struct SiteLabelStrip: View {
    var body: some View {
        WarningBanner(tone: .info, title: "SIMULATED DATA — virtual charging site",
                      message: "Readings come from Alia's generator, not a physical charger, sensor or KU meter. Forecasts, trust and capacity analysis below are research results on synthetic data.")
    }
}

struct SiteClockBar: View {
    @EnvironmentObject private var site: SiteStore
    @State private var confirmReset = false

    var body: some View {
        if let c = site.control {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack(spacing: DS.Spacing.s) {
                    StatusBadge(text: c.isPlaying ? "PLAYING" : "PAUSED", tone: c.isPlaying ? .healthy : .neutral,
                                symbol: c.isPlaying ? "play.fill" : "pause.fill")
                    VStack(alignment: .leading, spacing: 0) {
                        Text("Simulated clock").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        Text(TimeDisplay.format(c.simulatedClock, zone: siteZone, style: .dateTime))
                            .font(DS.Typography.body.weight(.semibold).monospacedDigit())
                    }
                    Spacer(minLength: DS.Spacing.s)
                    Text("\(c.historyHours) history h · \(c.liveHours) live h")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                HStack(spacing: DS.Spacing.xs) {
                    Button {
                        Task { c.isPlaying ? await site.pause() : await site.play() }
                    } label: {
                        Label(c.isPlaying ? "Pause" : "Play", systemImage: c.isPlaying ? "pause.fill" : "play.fill")
                    }
                    .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
                    Button { Task { await site.step(1) } } label: { Label("Step 1 h", systemImage: "forward.frame") }
                        .buttonStyle(.bordered)
                    Button { Task { await site.step(6) } } label: { Text("+6 h") }
                        .buttonStyle(.bordered)
                    Menu {
                        ForEach(c.speeds, id: \.self) { s in
                            Button(speedLabel(s)) { Task { await site.setSpeed(s) } }
                        }
                    } label: {
                        Label(speedLabel(c.secondsPerHour), systemImage: "speedometer")
                    }
                    .buttonStyle(.bordered)
                    Spacer(minLength: 0)
                    Button(role: .destructive) { confirmReset = true } label: { Label("Reset", systemImage: "arrow.counterclockwise") }
                        .buttonStyle(.bordered)
                }
                .disabled(site.busy)
                if c.pendingSteps > 0 {
                    Text("\(counted(c.pendingSteps, "stepped hour")) pending…").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                if let error = site.actionError {
                    Text(error).font(.caption).foregroundStyle(DS.Palette.red)
                }
            }
            .dsCard()
            .confirmationDialog("Reset the simulation?", isPresented: $confirmReset, titleVisibility: .visible) {
                Button("Reset live part", role: .destructive) { Task { await site.resetSimulation() } }
            } message: {
                Text("Removes every LIVE simulated hour and its forecasts and rewinds to the end of the synthetic history (\(c.historyHours) hours kept). The same readings are regenerated, because the generator is deterministic.")
            }
        }
    }

    private func speedLabel(_ s: Double) -> String {
        if s >= 3600 { return "Real time (1 h = 1 h)" }
        if s >= 60 { return "1 h every \(Int(s / 60)) min" }
        return "1 h every \(s == s.rounded() ? String(Int(s)) : String(format: "%.1f", s)) s"
    }
}

struct SiteForecastTiles: View {
    let forecasts: [SiteForecast]

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Predicted demand", subtitle: "Energy in ONE target hour (kWh). +24 h is the 24th hour ahead, not next-day total.", symbol: "chart.line.uptrend.xyaxis")
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                ForEach(forecasts) { f in
                    VStack(alignment: .leading, spacing: 4) {
                        Text("+\(f.horizonHours) h").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        Text("\(kwh(f.p50Kwh)) kWh").font(.title3.weight(.semibold).monospacedDigit())
                        Text("80%: \(kwh(f.interval80LowerKwh))–\(kwh(f.interval80UpperKwh))").font(.caption.monospacedDigit())
                        Text("hour ending \(TimeDisplay.format(f.targetHourEnd, zone: siteZone, style: .dayTime))")
                            .font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dsInset()
                }
            }
            if let f = forecasts.first {
                Text("\(f.displayModel) · \(f.modelVersion) · issued \(TimeDisplay.format(f.issuedAt, zone: siteZone, style: .dayTime)) at origin \(TimeDisplay.format(f.origin, zone: siteZone, style: .dayTime))")
                    .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
    }
}

struct SiteDemandChart: View {
    let timeline: SiteTimeline
    var showHours: Int = 96

    private struct Pt: Identifiable { let id: Date; let kwh: Double; let series: String }

    private var points: [Pt] {
        timeline.points.suffix(showHours).compactMap { p in
            siteDate(p.t).map { Pt(id: $0, kwh: p.kwh, series: p.isLive ? "Live simulated hours" : "Synthetic history") }
        }
    }

    private var targets: [(Date, SiteForecast)] {
        timeline.targetHours.compactMap { f in siteDate(f.targetHourEnd).map { ($0, f) } }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Demand — synthetic history, live simulated hours and forecast target hours",
                          subtitle: "Grey = synthetic history (loaded once) · teal = hours generated live · blue = the three separate target hours (+1, +6, +24 h) with their 80% intervals — not a continuous forecast",
                          symbol: "waveform.path.ecg")
            Chart {
                ForEach(points) { p in
                    LineMark(x: .value("Hour", p.id), y: .value("kWh", p.kwh), series: .value("Series", p.series))
                        .foregroundStyle(by: .value("Series", p.series))
                        .interpolationMethod(.monotone)
                }
                ForEach(targets, id: \.0) { t in
                    RuleMark(x: .value("Target hour", t.0), yStart: .value("Lower", t.1.interval80LowerKwh), yEnd: .value("Upper", t.1.interval80UpperKwh))
                        .foregroundStyle(DS.Palette.blue.opacity(0.55))
                        .lineStyle(StrokeStyle(lineWidth: 6, lineCap: .round))
                }
                ForEach(targets, id: \.0) { t in
                    PointMark(x: .value("Target hour", t.0), y: .value("P50", t.1.p50Kwh))
                        .foregroundStyle(DS.Palette.blue)
                        .symbolSize(60)
                        .annotation(position: .top) { Text("+\(t.1.horizonHours) h").font(.caption2).foregroundStyle(DS.Palette.blue) }
                }
                if let live = siteDate(timeline.liveStart), let first = points.first?.id, live >= first {
                    RuleMark(x: .value("Live start", live))
                        .foregroundStyle(DS.Palette.amber)
                        .annotation(position: .top, alignment: .leading) {
                            Text("Live updates start").font(.caption2).foregroundStyle(DS.Palette.amber)
                        }
                }
                if let now = siteDate(timeline.simulatedClock) {
                    RuleMark(x: .value("Now", now))
                        .foregroundStyle(DS.Palette.ink.opacity(0.5))
                        .annotation(position: .top, alignment: .trailing) {
                            Text("Now").font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                        }
                }
            }
            .chartForegroundStyleScale(["Synthetic history": DS.Palette.gray, "Live simulated hours": DS.Palette.teal])
            .chartYAxisLabel("kWh per hour")
            .frame(height: 240)
            .accessibilityLabel("Demand chart: synthetic history in grey, live simulated hours in teal, and three separate forecast target hours")
            if let note = timeline.targetHoursNote {
                Text(note).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }
}

struct SiteTrustCard: View {
    let trust: SiteTrust

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Forecast trust", subtitle: trust.label, symbol: "checkmark.shield")
                Spacer()
                StatusBadge(text: trust.overall, tone: siteTrustTone(trust.overall))
            }
            Text(trust.overallReason).font(.callout)
            HStack(spacing: DS.Spacing.s) {
                ForEach(["1", "6", "24"], id: \.self) { h in
                    if let v = trust.horizons[h] {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("+\(h) h").font(.caption.weight(.semibold))
                            StatusBadge(text: v.action, tone: siteTrustTone(v.action))
                            Text("model \(kwh(v.modelMaeKwh, 3)) · baseline \(kwh(v.bestBaselineMaeKwh, 3)) kWh MAE")
                                .font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                            Text("\(v.nPairs) matured").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .dsInset()
                    }
                }
            }
            Text("TRANSFER: \(trust.transfer.action.replacingOccurrences(of: "_", with: " ")) — \(trust.transfer.reason)")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
        .dsCard()
    }
}

struct SiteInfrastructureCard: View {
    let config: SiteConfig
    var onEdit: (() -> Void)? = nil

    var body: some View {
        let v = config.values
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Site capacity assumptions", subtitle: "ILLUSTRATIVE — user-declared, not verified infrastructure", symbol: "bolt.car")
                Spacer()
                if let onEdit { Button("Edit", action: onEdit).buttonStyle(.bordered) }
            }
            KeyValueRow(label: "Chargers / ports", value: "\(counted(v.chargers, "charger")) × \(counted(v.portsPerCharger, "port"))")
            KeyValueRow(label: "Power", value: "\(kwh(v.chargerKw, 1)) kW per charger · \(kwh(v.portKw, 1)) kW per port → \(kwh(config.perChargerKw, 1)) kW usable")
            KeyValueRow(label: "Availability", value: String(format: "%.0f%% (applied to charger power only)", v.availability * 100))
            KeyValueRow(label: "Electrical limit F", value: v.electricalLimitKw.map { "\(kwh($0, 1)) kW (declared)" } ?? "UNKNOWN — not applied")
            KeyValueRow(label: "Base site load B", value: v.baseLoadKw.map { "\(kwh($0, 1)) kW (declared)" } ?? "UNKNOWN")
            KeyValueRow(label: "Hourly capacity", value: "\(kwh(config.hourlyCapacityKwh)) kWh per hour = min(a·P·n, F − B) × 1 h")
            ForEach(config.capacityNotes ?? [], id: \.self) { Text("• \($0)").font(.caption).foregroundStyle(DS.Palette.amber) }
        }
        .dsCard()
    }
}

private func riskTone(_ risk: String) -> StatusTone {
    switch risk {
    case "WITHIN_CAPACITY": return .healthy
    case "UPPER_BOUND_EXCEEDS_CAPACITY": return .warning
    default: return .critical
    }
}

private func riskText(_ risk: String) -> String {
    switch risk {
    case "WITHIN_CAPACITY": return "Within capacity"
    case "UPPER_BOUND_EXCEEDS_CAPACITY": return "Upper bound exceeds capacity"
    case "CAPACITY_SHORT_AT_P50": return "Short at P50"
    case "CAPACITY_SHORT_AT_LOWER_BOUND": return "Short even at lower bound"
    default: return risk.replacingOccurrences(of: "_", with: " ").capitalized
    }
}

/// Operational output of the virtual site: target-hour capacity awareness (MONITOR / ABSTAIN, never INVEST).
struct SiteAwarenessCard: View {
    let awareness: SiteAwareness
    var onDetails: (() -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Target-hour capacity awareness", subtitle: awareness.label ?? "Not an investment recommendation", symbol: "gauge.with.dots.needle.33percent")
                Spacer()
                StatusBadge(text: awareness.action, tone: awareness.action == "MONITOR" ? .healthy : .neutral)
            }
            if let mapping = awareness.trustToAction {
                Text(mapping).font(.callout.weight(.semibold)).foregroundStyle(DS.Palette.ink)
            }
            Text(awareness.reason).font(.callout).fixedSize(horizontal: false, vertical: true)
            ForEach(awareness.targetHours ?? []) { t in
                HStack(alignment: .firstTextBaseline) {
                    Text("+\(t.horizonHours) h").font(.callout.weight(.semibold)).frame(width: 44, alignment: .leading)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("P50 \(kwh(t.p50Kwh)) kWh · 80% \(kwh(t.interval80LowerKwh))–\(kwh(t.interval80UpperKwh)) · capacity \(kwh(t.capacityKwh))")
                            .font(.caption.monospacedDigit())
                        Text("hour ending \(TimeDisplay.format(t.targetHourEnd, zone: siteZone, style: .dayTime))")
                            .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    Spacer()
                    StatusBadge(text: riskText(t.risk), tone: riskTone(t.risk))
                }
                .dsInset()
            }
            if let withheld = awareness.withheld {
                WarningBanner(tone: .info, title: "Full-day / annual recommendation withheld", message: withheld)
            }
            ForEach(awareness.capacity?.notes ?? [], id: \.self) { Text("• \($0)").font(.caption).foregroundStyle(DS.Palette.amber) }
            if let onDetails {
                Button("Details and research demonstration", action: onDetails).buttonStyle(.bordered)
            }
        }
        .dsCard()
    }
}

/// Clearly labelled, non-operational output of the CVaR optimizer for ONE target hour.
struct SiteResearchDemoCard: View {
    let demo: SiteResearchDemo

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Research demonstration · +\(demo.horizonHours) h target hour", subtitle: nil, symbol: "flask")
                Spacer()
                StatusBadge(text: "NON-OPERATIONAL", tone: .info)
            }
            WarningBanner(tone: .info, title: "Hypothetical — not a recommendation", message: demo.label)
            if let reason = demo.reason { Text(reason).font(.callout).fixedSize(horizontal: false, vertical: true) }
            if let choice = demo.hypotheticalChoice {
                KeyValueRow(label: "Hypothetical CVaR choice", value: "\(choice.totalChargers) chargers (+\(choice.addedChargers)) for this one hour")
            }
            if let c = demo.comparisonToCurrent {
                KeyValueRow(label: "Objective current → chosen", value: "\(money(c.objectiveCurrent)) → \(money(c.objectiveSelected))")
            }
            if let tail = demo.tail {
                Text(tail.note).font(.caption).foregroundStyle(tail.identicalTail ? DS.Palette.amber : DS.Palette.inkSecondary)
            }
            KeyValueRow(label: "Evaluation period", value: demo.evaluationPeriod)
            Text(demo.costConvention).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            Text("Forecast trust (context only, does not gate a demonstration): \(demo.trust.action)")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(demo.warnings, id: \.self) { Text("• \($0)").font(.caption).foregroundStyle(DS.Palette.amber) }
        }
        .dsCard()
    }
}

// MARK: - Home

struct SiteHomeView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var site: SiteStore
    @State private var showConfig = false

    var body: some View {
        ScreenScaffold(title: "Virtual EV Charging Site", subtitle: "Alia Simulator · External Research · SIMULATED DATA", content: { wide in
            EVisionContextBar()
            SiteLabelStrip()
            SiteClockBar()
            if let o = site.overview.value {
                if !o.available {
                    EmptyStateView(symbol: "bolt.horizontal.circle", title: "Simulator not started", message: o.reason ?? "", tone: .warning)
                } else {
                    AdaptiveColumns(wide: wide) {
                        latestCard(o)
                        if let f = o.forecasts, !f.isEmpty { SiteForecastTiles(forecasts: f) }
                        if let t = site.timeline.value { SiteDemandChart(timeline: t) }
                    } secondary: {
                        if let a = o.awareness { SiteAwarenessCard(awareness: a, onDetails: { app.selectedTab = .insights }) }
                        if let t = o.trust { SiteTrustCard(trust: t) }
                        if let c = o.config { SiteInfrastructureCard(config: c, onEdit: { showConfig = true }) }
                        serviceCard(o)
                    }
                }
            } else if let error = site.overview.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Virtual site unavailable", message: error, tone: .critical)
            } else {
                LoadingCard(message: "Connecting to the virtual charging site…")
            }
        }, onRefresh: { await site.refreshLive() })
        .sheet(isPresented: $showConfig) { NavigationStack { SiteConfigSheet() } }
    }

    private func latestCard(_ o: SiteOverview) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Last completed simulated hour", subtitle: nil, symbol: "clock")
            if let l = o.latest {
                HStack(alignment: .firstTextBaseline) {
                    Text("\(kwh(l.kwh)) kWh").font(.largeTitle.weight(.semibold).monospacedDigit())
                    Spacer()
                    StatusBadge(text: l.kind == "SIMULATED_LIVE" ? "SIMULATED · LIVE" : "SIMULATED · HISTORY",
                                tone: l.kind == "SIMULATED_LIVE" ? .healthy : .neutral)
                }
                Text("Hour ending \(TimeDisplay.format(l.t, zone: siteZone, style: .dateTime)) (Asia/Dubai profile clock)")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    private func serviceCard(_ o: SiteOverview) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Pipeline status", subtitle: "Simulated hour → validation → forecast → trust → target-hour capacity awareness", symbol: "gearshape.2")
            KeyValueRow(label: "Forecast service", value: o.service?.status ?? "—")
            KeyValueRow(label: "Model", value: "\(o.modelLabel ?? o.service?.modelName ?? "—") · \(o.service?.modelVersion ?? "")")
            KeyValueRow(label: "Last trained", value: TimeDisplay.relative(o.service?.lastTrainedAt))
            KeyValueRow(label: "Last update", value: TimeDisplay.relative(o.service?.lastSuccessfulUpdateAt))
            if let counts = o.alertCounts {
                KeyValueRow(label: "Alerts", value: "\(counts["CRITICAL"] ?? 0) critical · \(counts["WARNING"] ?? 0) warning · \(counts["INFO"] ?? 0) info")
            }
            if let error = o.service?.lastError, o.service?.status == "ERROR" {
                WarningBanner(tone: .critical, title: "Forecast failure", message: error)
            }
        }
        .dsCard()
    }
}

// MARK: - Live

struct SiteLiveView: View {
    @EnvironmentObject private var site: SiteStore

    var body: some View {
        ScreenScaffold(title: "Live", subtitle: "Virtual charging site · continuous simulated hourly readings", content: { wide in
            EVisionContextBar()
            SiteClockBar()
            if let t = site.timeline.value {
                SiteDemandChart(timeline: t, showHours: 168)
                AdaptiveColumns(wide: wide) {
                    forecastVsActual(t)
                } secondary: {
                    incoming(t)
                    feedStatus
                }
            } else if let error = site.timeline.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Timeline unavailable", message: error, tone: .critical)
            } else {
                LoadingCard(message: "Loading the simulation timeline…")
            }
        }, onRefresh: { await site.refreshLive() })
    }

    private func forecastVsActual(_ t: SiteTimeline) -> some View {
        let pairs = t.pairsH1.suffix(72).compactMap { p in siteDate(p.targetHourEnd).map { (d: $0, p: p) } }
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecast vs actual (+1 h)", subtitle: "Each dot is a simulated hour compared with the forecast issued one hour earlier", symbol: "scope")
            if pairs.isEmpty {
                Text("No matured +1 h forecasts yet — press Play or Step.").font(.callout).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Chart {
                    ForEach(pairs, id: \.d) { x in
                        AreaMark(x: .value("Hour", x.d), yStart: .value("Lower", x.p.lower), yEnd: .value("Upper", x.p.upper))
                            .foregroundStyle(DS.Palette.blue.opacity(0.15))
                    }
                    ForEach(pairs, id: \.d) { x in
                        LineMark(x: .value("Hour", x.d), y: .value("P50", x.p.p50Kwh)).foregroundStyle(DS.Palette.blue)
                    }
                    ForEach(pairs, id: \.d) { x in
                        PointMark(x: .value("Hour", x.d), y: .value("Actual", x.p.actualKwh))
                            .foregroundStyle(x.p.inside ? DS.Palette.teal : DS.Palette.red)
                            .symbolSize(18)
                    }
                }
                .chartYAxisLabel("kWh")
                .frame(height: 200)
                let inside = pairs.filter { $0.p.inside }.count
                Text("\(inside) of \(pairs.count) actual hours inside the 80% interval (red = outside).")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    private func incoming(_ t: SiteTimeline) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Incoming observations", subtitle: "Validated and stored once per hour (duplicates ignored, invalid values quarantined)", symbol: "tray.and.arrow.down")
            ForEach(t.points.suffix(8).reversed()) { p in
                HStack {
                    Text(TimeDisplay.format(p.t, zone: siteZone, style: .dayTime)).font(.callout.monospacedDigit())
                    Spacer()
                    Text("\(kwh(p.kwh)) kWh").font(.callout.monospacedDigit())
                    StatusBadge(text: p.isLive ? "LIVE · ACCEPTED" : "HISTORY", tone: p.isLive ? .healthy : .neutral)
                }
            }
        }
        .dsCard()
    }

    private var feedStatus: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Feed & validation warnings", subtitle: nil, symbol: "exclamationmark.bubble")
            let items = (site.alerts.value ?? []).filter { ["FEED", "DATA", "FORECAST"].contains($0.category) }
            if items.isEmpty {
                Text("No feed or validation warnings.").font(.callout).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(items.prefix(6)) { a in
                WarningBanner(tone: alertTone(a.severity), title: a.title, message: a.detail)
            }
        }
        .dsCard()
    }
}

// MARK: - Insights

struct SiteInsightsView: View {
    @EnvironmentObject private var site: SiteStore
    @State private var section = "Forecasting"
    private let sections = ["Forecasting", "Trust", "Target hours", "Research demo", "Audit & provenance"]

    var body: some View {
        ScreenScaffold(title: "Insights", subtitle: "Virtual charging site · forecasting, trust, target-hour capacity and research demonstrations", content: { _ in
            EVisionContextBar()
            Picker("Section", selection: $section) {
                ForEach(sections, id: \.self) { Text($0).tag($0) }
            }
            .pickerStyle(.segmented)
            switch section {
            case "Trust": trustSection
            case "Target hours": targetHoursSection
            case "Research demo": SiteResearchDemoPanel()
            case "Audit & provenance": auditSection
            default: forecastingSection
            }
        }, onRefresh: { await site.refreshInsights() })
        .task { await site.refreshInsights() }
    }

    @ViewBuilder private var forecastingSection: some View {
        if let p = site.performance.value {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Forecasting model and performance", subtitle: p.target, symbol: "function")
                KeyValueRow(label: "Model", value: "\(p.model.label ?? p.model.name ?? "—") · \(p.model.version ?? "—")")
                KeyValueRow(label: "Run", value: p.model.runId ?? "—", mono: true)
                KeyValueRow(label: "Last trained", value: TimeDisplay.relative(p.model.lastTrainedAt))
                Text(p.metricsNote).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            .dsCard()
            ForEach(["1", "6", "24"], id: \.self) { h in
                if let hp = p.horizons[h] { horizonCard(h, hp) }
            }
            Text(p.baselinesNote).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        } else {
            LoadingCard(message: "Loading forecast performance…")
        }
    }

    private func horizonCard(_ h: String, _ hp: SiteHorizonPerformance) -> some View {
        let s = hp.last14Days
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("+\(h) h — last 14 simulated days", subtitle: "\(s.n) matured forecasts (\(hp.all.n) in total)", symbol: "chart.bar")
            HStack(spacing: DS.Spacing.s) {
                MetricTile(label: "MAE", value: kwh(s.maeKwh, 3), unit: "kWh")
                MetricTile(label: "RMSE", value: kwh(s.rmseKwh, 3), unit: "kWh")
                MetricTile(label: "80% coverage", value: s.coverage80.map { String(format: "%.0f%%", $0 * 100) } ?? "—",
                           caption: "nominal 80%")
            }
            KeyValueRow(label: "Seasonal24 baseline MAE", value: "\(kwh(s.seasonal24MaeKwh, 3)) kWh")
            KeyValueRow(label: "Seasonal168 baseline MAE", value: "\(kwh(s.seasonal168MaeKwh, 3)) kWh")
            KeyValueRow(label: "Mean interval width", value: "\(kwh(s.meanWidthKwh)) kWh · bias \(kwh(s.biasKwh, 3)) kWh")
            let errs = hp.recentPairs.compactMap { p in siteDate(p.targetHourEnd).map { (d: $0, e: p.actualKwh - p.p50Kwh) } }
            if !errs.isEmpty {
                Chart {
                    ForEach(errs, id: \.d) { x in
                        BarMark(x: .value("Hour", x.d), y: .value("Error", x.e))
                            .foregroundStyle(x.e >= 0 ? DS.Palette.teal : DS.Palette.amber)
                    }
                    RuleMark(y: .value("Zero", 0)).foregroundStyle(DS.Palette.inkTertiary)
                }
                .chartYAxisLabel("actual − P50 (kWh)")
                .frame(height: 120)
            }
        }
        .dsCard()
    }

    @ViewBuilder private var trustSection: some View {
        if let t = site.trust.value {
            SiteTrustCard(trust: t)
            if let a = site.awareness.value, let mapping = a.trustToAction {
                WarningBanner(tone: .info, title: "Trust result vs site action", message: "\(mapping). Trust is a forecast-confidence result; the action is what the site does with it.")
            }
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Rules applied", subtitle: "Team 1's gate rule, adapted to the simulator's own matured forecasts", symbol: "list.bullet.rectangle")
                ForEach(t.rules ?? [], id: \.self) { Text("• \($0)").font(.callout) }
                ForEach(["1", "6", "24"], id: \.self) { h in
                    if let v = t.horizons[h] { KeyValueRow(label: "+\(h) h", value: v.reason) }
                }
            }
            .dsCard()
        } else {
            LoadingCard(message: "Evaluating forecast trust…")
        }
    }

    @ViewBuilder private var targetHoursSection: some View {
        if let a = site.awareness.value {
            SiteAwarenessCard(awareness: a)
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Assumptions", subtitle: a.scenarioId, symbol: "info.circle")
                ForEach(a.assumptions ?? [], id: \.self) { Text("• \($0)").font(.caption) }
            }
            .dsCard()
        } else if let error = site.awareness.errorMessage {
            EmptyStateView(symbol: "exclamationmark.triangle", title: "Target-hour analysis unavailable", message: error, tone: .warning)
        } else {
            LoadingCard(message: "Analysing target hours…")
        }
    }

    @ViewBuilder private var auditSection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Audit records", subtitle: "Operational awareness runs and research demonstrations, each with scenario ID, configuration and input checksum", symbol: "doc.text.magnifyingglass")
                Spacer()
                Button("Record awareness run") { Task { await site.recordAwareness() } }.buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
            }
            if let d = site.decisions.value {
                if d.isEmpty { Text("No recorded runs yet.").font(.callout).foregroundStyle(DS.Palette.inkSecondary) }
                ForEach(d.prefix(20)) { r in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            StatusBadge(text: modeLabel(r), tone: r.operational == true ? .healthy : .neutral)
                            StatusBadge(text: r.action, tone: .neutral)
                            Text("trust \(r.trustAction)").font(.caption)
                            Spacer()
                            Text(TimeDisplay.format(r.simulatedClock, zone: siteZone, style: .dayTime)).font(.caption.monospacedDigit())
                        }
                        Text("\(r.scenarioId) · checksum \(String(r.inputChecksum.prefix(12)))\(r.supersededByReset ? " · before a reset" : "")")
                            .font(.caption2.monospaced()).foregroundStyle(DS.Palette.inkTertiary)
                        if let note = r.note { Text(note).font(.caption2).foregroundStyle(DS.Palette.amber) }
                    }
                    .dsInset()
                }
            }
        }
        .dsCard()
        if let p = site.provenance.value {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Evidence and model provenance", subtitle: p.dataLabel, symbol: "checkmark.seal")
                KeyValueRow(label: "Generator", value: p.generator.name)
                KeyValueRow(label: "Formula", value: p.generator.formula)
                KeyValueRow(label: "Profile derivation", value: p.generator.derivation)
                KeyValueRow(label: "History", value: p.generator.history)
                KeyValueRow(label: "Determinism", value: p.generator.determinism)
                KeyValueRow(label: "Forecast model", value: "\(p.forecasting.model) · \(p.forecasting.version)")
                KeyValueRow(label: "What it is", value: p.forecasting.whatItIs)
                KeyValueRow(label: "Not yet", value: p.forecasting.notYet)
                KeyValueRow(label: "Trust", value: p.trust)
                KeyValueRow(label: "Planning", value: p.optimizer)
                KeyValueRow(label: "Separation", value: p.separation)
            }
            .dsCard()
        }
    }

    private func modeLabel(_ r: SiteDecision) -> String {
        switch r.mode {
        case "TARGET_HOUR_AWARENESS": return "AWARENESS"
        case "RESEARCH_DEMONSTRATION": return "RESEARCH DEMO"
        default: return "LEGACY v18.4"
        }
    }
}

struct SiteCandidatesTable: View {
    let demo: SiteResearchDemo

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Alternatives considered (one target hour)", subtitle: "Objective = K(x) + E[Q] + λ·CVaR, costs aligned to one hour (illustrative cost units)", symbol: "tablecells")
            ForEach(demo.candidates ?? []) { c in
                let chosen = demo.hypotheticalChoice?.addedChargers == c.addedChargers
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text("+\(c.addedChargers) → \(c.totalChargers) chargers").font(.callout.weight(chosen ? .semibold : .regular))
                        if chosen { StatusBadge(text: "HYPOTHETICAL CHOICE", tone: .info) }
                        if !c.feasible { StatusBadge(text: "INFEASIBLE", tone: .critical) }
                        Spacer()
                        Text(money(c.objectiveCvar)).font(.callout.monospacedDigit())
                    }
                    Text("capacity \(kwh(c.hourlyCapacityKwh)) kWh/h · K(x) \(money(c.capitalCost + c.opexCost)) · E[Q] \(money(c.expectedRecourse)) · CVaR \(money(c.cvarRecourse))")
                        .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                    if let high = c.scenarios["high"] {
                        Text("upper-bound scenario: \(kwh(high.demandKwh)) kWh demand, \(kwh(high.unservedKwh)) kWh unserved")
                            .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    if let why = c.infeasibleReason { Text(why).font(.caption2).foregroundStyle(DS.Palette.red) }
                }
                .dsInset(chosen ? .info : nil)
            }
            if let m = demo.methods {
                Text("Deterministic (P50) → +\(m["deterministic"].flatMap { $0 }?.addedChargers ?? 0) · Stochastic (expected) → +\(m["stochastic"].flatMap { $0 }?.addedChargers ?? 0) · CVaR → +\(m["cvar"].flatMap { $0 }?.addedChargers ?? 0)")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let s = demo.sensitivity, !s.isEmpty {
                Divider()
                Text("Sensitivity (one assumption changed at a time)").font(.callout.weight(.semibold))
                ForEach(s) { v in
                    HStack(alignment: .firstTextBaseline) {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(v.variant).font(.callout)
                            if let note = v.note { Text(note).font(.caption2).foregroundStyle(DS.Palette.amber) }
                        }
                        Spacer()
                        Text(v.addedChargers.map { "+\($0)" } ?? "infeasible").font(.callout.monospacedDigit())
                    }
                }
            }
        }
        .dsCard()
    }
}

// MARK: - Configuration editor, research demo, config sheet

struct SiteConfigEditor: View {
    @Binding var values: SiteConfigValues
    @State private var limitKnown = false
    @State private var baseKnown = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            Stepper("Chargers: \(values.chargers)", value: $values.chargers, in: 0...50)
            Stepper("Ports per charger: \(values.portsPerCharger)", value: $values.portsPerCharger, in: 1...4)
            slider("Charger power", $values.chargerKw, 3.7...150, step: 0.1, unit: "kW")
            slider("Port power", $values.portKw, 3.7...150, step: 0.1, unit: "kW")
            slider("Availability (charger power only)", $values.availability, 0.3...1.0, step: 0.01, unit: "", percent: true)
            Toggle("Electrical limit F known", isOn: $limitKnown)
                .onChange(of: limitKnown) { _, known in values.electricalLimitKw = known ? (values.electricalLimitKw ?? 50) : nil }
            if limitKnown {
                slider("Electrical limit F", Binding(get: { values.electricalLimitKw ?? 50 }, set: { values.electricalLimitKw = $0 }), 5...1000, step: 1, unit: "kW")
            }
            Toggle("Base site load B known", isOn: $baseKnown)
                .onChange(of: baseKnown) { _, known in values.baseLoadKw = known ? (values.baseLoadKw ?? 0) : nil }
            if baseKnown {
                slider("Base site load B", Binding(get: { values.baseLoadKw ?? 0 }, set: { values.baseLoadKw = $0 }), 0...1000, step: 1, unit: "kW")
            }
            Stepper("Max chargers to add: \(values.maxAdditionalChargers)", value: $values.maxAdditionalChargers, in: 0...20)
            Divider()
            slider("Hardware per charger", $values.capexPerCharger, 0...100000, step: 100, unit: values.costUnit)
            slider("Installation per charger", $values.installationPerCharger, 0...100000, step: 100, unit: values.costUnit)
            slider("Opex per charger per year", $values.opexPerChargerYear, 0...20000, step: 50, unit: values.costUnit)
            Stepper("Asset life L: \(values.planningYears) years", value: $values.planningYears, in: 1...40)
            slider("Discount rate r", $values.discountRate, 0...0.15, step: 0.005, unit: "", percent: true)
            Divider()
            slider("Unserved-energy penalty", $values.unservedPenaltyPerKwh, 0...20, step: 0.1, unit: "per kWh")
            slider("Overload penalty", $values.overloadPenaltyPerEvent, 0...200, step: 1, unit: "per shortfall hour")
            slider("Risk weight λ", $values.riskWeight, 0...5, step: 0.1, unit: "")
            Picker("CVaR tail α", selection: $values.cvarAlpha) {
                Text("0.80").tag(0.8); Text("0.90").tag(0.9); Text("0.95").tag(0.95)
            }
            .pickerStyle(.segmented)
            Picker("Scenario weights", selection: $values.scenarioWeights) {
                Text("0.2 / 0.6 / 0.2").tag("legacy_0.2_0.6_0.2")
                Text("0.3 / 0.4 / 0.3").tag("swanson_0.3_0.4_0.3")
            }
            .pickerStyle(.segmented)
        }
        .onAppear {
            limitKnown = values.electricalLimitKw != nil
            baseKnown = values.baseLoadKw != nil
        }
    }

    private func slider(_ label: String, _ value: Binding<Double>, _ range: ClosedRange<Double>, step: Double, unit: String, percent: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(label).font(.callout)
                Spacer()
                Text(percent ? String(format: "%.1f%%", value.wrappedValue * 100) : "\(String(format: step < 1 ? "%.2f" : "%.0f", value.wrappedValue)) \(unit)")
                    .font(.callout.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
            }
            Slider(value: value, in: range, step: step)
        }
    }
}

struct SiteResearchDemoPanel: View {
    @EnvironmentObject private var site: SiteStore
    @State private var values: SiteConfigValues?
    @State private var horizon = 1

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            WarningBanner(tone: .info, title: "Research demonstration only",
                          message: "Runs the CVaR optimizer for ONE forecast target hour with the assumptions below. It is hypothetical and non-operational; the site's operational output stays the target-hour capacity awareness (MONITOR / ABSTAIN).")
            if values != nil {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    Picker("Target hour", selection: $horizon) {
                        Text("+1 h").tag(1); Text("+6 h").tag(6); Text("+24 h").tag(24)
                    }
                    .pickerStyle(.segmented)
                    SiteConfigEditor(values: Binding(get: { values! }, set: { values = $0 }))
                    HStack {
                        Button("Run demonstration") { if let v = values { Task { await site.runResearchDemo(horizon: horizon, values: v) } } }
                            .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
                        Button("Run and record") { if let v = values { Task { await site.runResearchDemo(horizon: horizon, values: v, record: true) } } }
                            .buttonStyle(.bordered)
                        Button("Save as site configuration") { if let v = values { Task { _ = await site.saveConfig(v) } } }
                            .buttonStyle(.bordered)
                        Button("Revert") { values = site.config.value?.values }.buttonStyle(.bordered)
                    }
                }
                .dsCard()
                if let d = site.demo.value {
                    SiteResearchDemoCard(demo: d)
                    if d.candidates != nil { SiteCandidatesTable(demo: d) }
                } else if let e = site.demo.errorMessage {
                    WarningBanner(tone: .critical, title: "Demonstration rejected", message: e)
                }
            } else {
                LoadingCard(message: "Loading the site configuration…")
            }
        }
        .onAppear { if values == nil { values = site.config.value?.values } }
        .onChange(of: site.config.value) { _, cfg in if values == nil { values = cfg?.values } }
    }
}

struct SiteConfigSheet: View {
    @EnvironmentObject private var site: SiteStore
    @Environment(\.dismiss) private var dismiss
    @State private var values: SiteConfigValues?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                WarningBanner(tone: .info, title: "Illustrative assumptions",
                              message: "These describe a virtual site for research. They are not verified infrastructure, prices or electrical ratings.")
                if values != nil {
                    SiteConfigEditor(values: Binding(get: { values! }, set: { values = $0 }))
                } else {
                    LoadingCard(message: "Loading…")
                }
                if let e = site.actionError { Text(e).font(.caption).foregroundStyle(DS.Palette.red) }
            }
            .padding()
        }
        .navigationTitle("Site configuration")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") {
                    guard let v = values else { return }
                    Task { if await site.saveConfig(v) { dismiss() } }
                }
            }
        }
        .task {
            if site.config.value == nil { await site.refreshInsights() }
            values = site.config.value?.values ?? site.overview.value?.config?.values
        }
    }
}

// MARK: - Alerts

struct SiteAlertsView: View {
    @EnvironmentObject private var site: SiteStore

    var body: some View {
        ScreenScaffold(title: "Alerts", subtitle: "Virtual charging site · data, feed, forecast, capacity and planning alerts", content: { _ in
            EVisionContextBar()
            if let alerts = site.alerts.value {
                if alerts.isEmpty {
                    EmptyStateView(symbol: "checkmark.circle", title: "No alerts", message: "The simulated feed, forecasts and planning checks have nothing to report.", tone: .healthy)
                }
                ForEach(["CRITICAL", "WARNING", "INFO"], id: \.self) { sev in
                    let items = alerts.filter { $0.severity == sev }
                    if !items.isEmpty {
                        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                            SectionHeader(sev.capitalized, subtitle: counted(items.count, "alert"), symbol: nil)
                            ForEach(items) { a in
                                WarningBanner(tone: alertTone(a.severity), title: "\(a.category) · \(a.title)", message: a.detail)
                            }
                        }
                        .dsCard()
                    }
                }
            } else if let error = site.alerts.errorMessage {
                EmptyStateView(symbol: "exclamationmark.triangle", title: "Alerts unavailable", message: error, tone: .critical)
            } else {
                LoadingCard(message: "Loading alerts…")
            }
        }, onRefresh: { await site.refreshLive() })
    }
}

// MARK: - Research & Model Validation intro (secondary section)

struct ResearchValidationIntro: View {
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Research & Model Validation", subtitle: "Source datasets and Team 1's historical experiments — kept separate from the virtual site", symbol: "books.vertical")
            Text("ACN (Caltech): historical replay of Team 1's forecasts against reconstructed hourly references.").font(.callout)
            Text("UrbanEV (Shenzhen): Team 1's TRANSFER / LOCAL / ABSTAIN trust-gate study and Monitor/Invest scenario episodes. These decisions are never attached to the simulator.").font(.callout)
            Text("Norway: no Team 1 prediction outputs were supplied, so Norway has no forecasts here.").font(.callout)
            Text("Simulator derivation: Alia's daily/weekly profile was informed by the team's ACN, Norway and UrbanEV analysis; its 24 hourly factors are typed into the generator and no fitting code was supplied.")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
        .dsCard()
    }
}
