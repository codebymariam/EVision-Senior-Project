import Charts
import SwiftUI

// MARK: - Mall Use Case (Simulated): shared pieces
//
// Every number on these screens comes from /api/v1/mall/* and is SIMULATED (fictional facility, fictional prices).
// kWh in one hour equals the average kW over that hour; instantaneous peaks are labelled kW.

let mallZone = TimeDisplay.simulatorZone

enum MallFmt {
    static func aed(_ v: Double?) -> String { v == nil ? "—" : "AED " + OpsFmt.aed(v) }
    static func time(_ iso: String?) -> String { TimeDisplay.format(iso, zone: mallZone, style: .time) }
    static func dayTime(_ iso: String?) -> String { TimeDisplay.format(iso, zone: mallZone, style: .dayTime) }
    static func minutes(_ v: Double?) -> String {
        guard let v, v.isFinite else { return "—" }
        return v >= 90 ? String(format: "%.1f h", v / 60) : String(format: "%.0f min", v)
    }

    static func tone(_ group: MallStatusGroup) -> StatusTone {
        switch group {
        case .active: return .info
        case .available: return .healthy
        case .unavailable: return .warning
        case .offline: return .critical
        }
    }

    static func color(_ group: MallStatusGroup) -> Color {
        switch group {
        case .active: return DS.Palette.blue
        case .available: return DS.Palette.emerald
        case .unavailable: return DS.Palette.amber
        case .offline: return DS.Palette.red
        }
    }

    static func severityTone(_ s: String) -> StatusTone {
        switch s.uppercased() {
        case "CRITICAL": return .critical
        case "WARNING": return .warning
        default: return .info
        }
    }
}

/// Slim, always-visible label: nothing in this workspace is real.
struct MallSimulatedBanner: View {
    var compact = false

    var body: some View {
        HStack(spacing: DS.Spacing.xs) {
            Image(systemName: "cpu").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.violet)
            Text(compact ? "SIMULATED · fictional facility" : "SIMULATED — fictional commercial charging facility. Not a real mall, not real hardware; prices and costs are example values.")
                .font(.caption.weight(.medium))
                .foregroundStyle(DS.Palette.inkSecondary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, DS.Spacing.s)
        .padding(.vertical, 8)
        .background(DS.Palette.violetSoft, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.violet.opacity(0.25)))
        .accessibilityElement(children: .combine)
    }
}

/// Simulated clock + service state in one line.
struct MallClockStrip: View {
    let overview: MallOverview

    var body: some View {
        let c = overview.control
        let playing = c?.status == "PLAYING"
        HStack(spacing: DS.Spacing.s) {
            Image(systemName: "clock").foregroundStyle(DS.Palette.cyan)
            VStack(alignment: .leading, spacing: 1) {
                Text("Simulated clock · \(TimeDisplay.format(overview.clock, zone: mallZone, style: .dateTime)) (UAE)")
                    .font(.subheadline.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Text("\(c?.historyHours ?? 0) h generated history · \(c?.liveHours ?? 0) h live · \(Int(c?.secondsPerHour ?? 0)) s per simulated hour")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            Spacer(minLength: 0)
            LivePill(text: playing ? "Running" : (c?.status.capitalized ?? "—"), tone: playing ? .healthy : .warning, live: playing)
            if let s = overview.service?.status, s != "RUNNING" {
                LivePill(text: "Simulator \(s.lowercased())", tone: s == "ERROR" ? .critical : .warning)
            }
        }
        .padding(DS.Spacing.s)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous).strokeBorder(DS.Palette.hairline))
    }
}

// MARK: - Home (command centre)

struct MallHomeView: View {
    @EnvironmentObject private var mall: MallStore
    @EnvironmentObject private var app: AppState
    @State private var detail: MallChargerRef?
    @State private var why: WhyForecastTarget?
    @State private var whyDecision = false

    var body: some View {
        ScreenScaffold(title: "Command centre", subtitle: "Energy, chargers, money, forecast and alerts at a glance", content: { wide in
            MallSimulatedBanner(compact: wide)
            switch mall.overview {
            case .loaded(let o) where o.available:
                content(o, wide: wide)
            case .loaded(let o):
                EmptyStateView(symbol: "hourglass", title: "Simulation starting", message: o.reason ?? "The simulator is generating the history.")
                    .dsCard()
            case .failed(let m):
                PanelState(loading: false, error: m, title: "Mall data unavailable", retry: { Task { await mall.refreshLive() } })
            default:
                LoadingSkeleton(rows: 4)
            }
        }, onRefresh: { await mall.refreshLive() })
        .adaptiveSheet(item: $detail) { ref in NavigationStack { MallChargerDetailSheet(chargerId: ref.id) } }
        .adaptiveSheet(item: $why) { t in
            NavigationStack {
                WhyForecastSheet(target: t, loader: { target in await mall.explainForecast(target: "SITE", horizon: target.horizon, forecastId: target.forecastId) },
                                 badgeText: "SIMULATED MALL")
            }
        }
        .adaptiveSheet(isPresented: $whyDecision) { NavigationStack { MallWhyDecisionSheet() } }
    }

    @ViewBuilder private func content(_ o: MallOverview, wide: Bool) -> some View {
        MallClockStrip(overview: o)
        kpis(o)
        AdaptiveColumns(wide: wide) {
            MallDemandCapacityCard(overview: o)
        } secondary: {
            MallAvailabilityCard(overview: o, onSelect: { detail = MallChargerRef(id: $0) })
        }
        AdaptiveColumns(wide: wide) {
            MallForecastTilesCard(batch: o.forecast, onExplain: { why = WhyForecastTarget(horizon: $0) }, onDecision: { whyDecision = true })
        } secondary: {
            MallAlertsPreviewCard(alerts: o.alertsTop ?? [], counts: o.alertCounts ?? [:], onOpen: { app.selectedTab = .alerts })
        }
        shortcuts
    }

    private func kpis(_ o: MallOverview) -> some View {
        let k = o.kpis
        let days = o.trendDays ?? []
        let co2 = o.co2?.historical.totals?.today
        let co2Text = OpsFmt.co2(co2?.co2Kg)
        return KPIGrid(minWidth: 210) {
            KPICard(title: "Energy delivered today", value: OpsFmt.kwh(k?.todayMetered?.kwh), unit: "kWh", symbol: "bolt.fill",
                    tint: DS.Palette.teal, caption: meteredCaption(k?.todayMetered), trend: days.map(\.energyKwh),
                    action: { app.selectedTab = .insights })
            KPICard(title: "Revenue today", value: MallFmt.aed(k?.today?.revenueAed), symbol: "banknote.fill", tint: DS.Palette.emerald,
                    caption: "Gross margin \(MallFmt.aed(k?.today?.grossMarginAed)) · not profit", trend: days.map(\.revenueAed),
                    action: { app.selectedTab = .insights })
            KPICard(title: "Electricity cost today", value: MallFmt.aed(k?.today?.electricityCostAed), symbol: "powerplug.fill",
                    tint: DS.Palette.amber, caption: "\(OpsFmt.kwh(k?.today?.energySoldKwh)) kWh sold × purchase tariff")
            KPICard(title: "Sessions today", value: k?.today.map { "\($0.sessions)" } ?? "—", symbol: "car.fill", tint: DS.Palette.blue,
                    caption: "Avg \(OpsFmt.kwh(k?.today?.avgSessionKwh)) kWh · \(MallFmt.minutes(k?.today?.avgConnectedMinutes)) plugged in",
                    trend: days.map { $0.sessions.map(Double.init) })
            KPICard(title: "Utilization (7 days)", value: OpsFmt.pct(k?.utilizationWeek?.timeOccupancy), symbol: "gauge.with.dots.needle.67percent",
                    tint: DS.Palette.cyan, caption: "Plugged-in time · energy use \(OpsFmt.pct(k?.utilizationWeek?.energyUtilization))")
            KPICard(title: "Site demand (last hour)", value: OpsFmt.kwh(k?.currentSiteKw), unit: "kW avg", symbol: "waveform.path.ecg",
                    tint: DS.Palette.violet, caption: "Peak \(OpsFmt.kwh(k?.currentPeakKw)) kW · limit \(OpsFmt.kwh(o.demandVsCapacity?.limitKw, digits: 0)) kW")
            KPICard(title: "Lost demand (7 days)", value: OpsFmt.pct(k?.lostDemandShareWeek), symbol: "person.fill.xmark",
                    tint: (k?.lostDemandShareWeek ?? 0) >= 0.05 ? DS.Palette.red : DS.Palette.gray,
                    caption: "Drivers who left because all suitable chargers were busy", action: { app.selectedTab = .insights })
            KPICard(title: "Estimated CO₂e today", value: co2Text.0, unit: co2Text.1, symbol: "leaf.fill", tint: DS.Palette.emerald,
                    caption: "Charging electricity × hypothetical factor", badge: "HYPOTHETICAL", badgeTone: .warning)
        }
    }

    private func meteredCaption(_ m: MallMetered?) -> String {
        guard let m else { return "Metered charger readings" }
        let missing = m.missingReadings ?? 0
        return "\(m.hours ?? 0) h metered" + (missing > 0 ? " · \(counted(missing, "reading")) missing (not zero)" : "")
    }

    private var shortcuts: some View {
        HStack(spacing: DS.Spacing.s) {
            shortcut("Live operations", "dot.radiowaves.left.and.right") { app.selectedTab = .activity }
            shortcut("Finance", "chart.bar.xaxis") { app.selectedTab = .insights }
            shortcut("Chargers", "ev.charger") { app.selectedTab = .infrastructure }
            shortcut("Why this decision?", "questionmark.bubble") { whyDecision = true }
        }
    }

    private func shortcut(_ title: String, _ symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 6) {
                Image(systemName: symbol).font(.title3).foregroundStyle(DS.Palette.teal)
                Text(title).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.ink).multilineTextAlignment(.center)
            }
            .frame(maxWidth: .infinity, minHeight: 72)
            .dsCard(padding: DS.Spacing.s)
        }
        .buttonStyle(PressableCardStyle())
    }
}

struct MallChargerRef: Identifiable, Hashable { let id: String }

// MARK: Demand vs capacity chart

private struct MallCapPoint: Identifiable {
    let date: Date
    let kwh: Double?
    let peak: Double?
    var id: Date { date }
}

struct MallDemandCapacityCard: View {
    let overview: MallOverview

    private var points: [MallCapPoint] {
        (overview.demandVsCapacity?.hours ?? []).compactMap { h in
            DateParser.parse(h.t).map { MallCapPoint(date: $0, kwh: h.kwh, peak: h.peakKw) }
        }
    }

    var body: some View {
        let limit = overview.demandVsCapacity?.limitKw ?? 150
        ChartCard(title: "Demand vs capacity", subtitle: "Last 48 simulated hours · bars = energy per hour (kWh = average kW), dots = 5-min peak kW",
                  badge: "SIMULATED", legend: [LegendItem(label: "Energy per hour (kWh)", color: DS.Palette.teal),
                                               LegendItem(label: "Peak power (kW)", color: DS.Palette.cyan),
                                               LegendItem(label: "Shared site limit \(Int(limit)) kW (illustrative)", color: DS.Palette.red, dashed: true)]) { full in
            MallDemandCapacityChart(points: points, limit: limit, full: full)
        }
    }
}

private struct MallDemandCapacityChart: View {
    let points: [MallCapPoint]
    let limit: Double
    let full: Bool
    @State private var selected: Date?

    var body: some View {
        Chart {
            ForEach(points) { p in
                if let v = p.kwh {
                    BarMark(x: .value("Hour", p.date, unit: .hour), y: .value("kWh", v))
                        .foregroundStyle(LinearGradient(colors: [DS.Palette.teal, DS.Palette.teal.opacity(0.55)], startPoint: .top, endPoint: .bottom))
                        .cornerRadius(2)
                } else {
                    RectangleMark(x: .value("Hour", p.date, unit: .hour), yStart: .value("lo", 0), yEnd: .value("hi", limit))
                        .foregroundStyle(DS.Palette.gray.opacity(0.10))
                }
            }
            ForEach(points.filter { ($0.peak ?? 0) > 0 }) { p in
                PointMark(x: .value("Hour", p.date, unit: .hour), y: .value("Peak kW", p.peak ?? 0))
                    .foregroundStyle(DS.Palette.cyan)
                    .symbolSize(full ? 30 : 16)
            }
            RuleMark(y: .value("Limit", limit))
                .foregroundStyle(DS.Palette.red)
                .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 4]))
            if let s = selected {
                RuleMark(x: .value("Selected", s, unit: .hour)).foregroundStyle(DS.Palette.inkTertiary.opacity(0.5))
            }
        }
        .chartYAxisLabel("kW · kWh per hour")
        .chartXAxis {
            AxisMarks(values: .stride(by: .hour, count: full ? 4 : 8)) { _ in
                AxisGridLine().foregroundStyle(DS.Palette.hairline)
                AxisValueLabel(format: Date.FormatStyle(timeZone: mallZone).hour(.twoDigits(amPM: .omitted)).minute())
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading) { _ in
                AxisGridLine().foregroundStyle(DS.Palette.hairline)
                AxisValueLabel()
            }
        }
        .chartXSelection(value: $selected)
        .overlay(alignment: .topTrailing) { inspector }
        .accessibilityLabel("Hourly simulated energy bars with peak power dots and the 150 kilowatt shared limit as a dashed line")
    }

    @ViewBuilder private var inspector: some View {
        if let s = selected, let p = points.min(by: { abs($0.date.timeIntervalSince(s)) < abs($1.date.timeIntervalSince(s)) }) {
            VStack(alignment: .trailing, spacing: 2) {
                Text("Hour ending \(TimeDisplay.format(p.date, zone: mallZone, style: .dayTime))").font(.caption2.weight(.semibold))
                Text(p.kwh.map { "\(OpsFmt.kwh($0, digits: 1)) kWh" } ?? "Reading missing (not zero)").font(.caption2.monospacedDigit())
                Text("Peak \(OpsFmt.kwh(p.peak, digits: 1)) kW").font(.caption2.monospacedDigit())
            }
            .padding(6)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .padding(4)
        }
    }
}

// MARK: Charger availability

struct MallAvailabilityCard: View {
    let overview: MallOverview
    let onSelect: (String) -> Void

    var body: some View {
        let counts = overview.statusCounts ?? [:]
        let total = max(1, (overview.chargers ?? []).count)
        let usable = (counts["ACTIVE"] ?? 0) + (counts["AVAILABLE"] ?? 0)
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            SectionHeader("Charger availability", subtitle: "Six simulated chargers · one connector each", symbol: "ev.charger")
            HStack(spacing: DS.Spacing.l) {
                RingGauge(fraction: Double(usable) / Double(total), centerText: "\(usable)/\(total)", caption: "in service", tint: DS.Palette.emerald)
                ShareBar(segments: MallStatusGroup.allCases.map {
                    ShareSegment(id: $0.rawValue, label: $0.title, count: counts[$0.rawValue] ?? 0, color: MallFmt.color($0))
                })
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 120), spacing: DS.Spacing.xs, alignment: .top)], spacing: DS.Spacing.xs) {
                ForEach(overview.chargers ?? []) { c in
                    let g = MallStatusGroup.of(c.statusGroup)
                    Button { onSelect(c.chargerId) } label: {
                        HStack(spacing: 6) {
                            Circle().fill(MallFmt.color(g)).frame(width: 8, height: 8)
                            VStack(alignment: .leading, spacing: 0) {
                                Text(c.chargerId).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                                Text("\(c.typeLabel) \(Int(c.ratedKw)) kW · \(g.title)").font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                            }
                            Spacer(minLength: 0)
                        }
                        .padding(8)
                        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    }
                    .buttonStyle(PressableCardStyle())
                    .accessibilityLabel("\(c.chargerId), \(c.typeLabel) \(Int(c.ratedKw)) kilowatt, \(g.title)")
                }
            }
        }
        .dsCard()
    }
}

// MARK: Forecast tiles (+1 / +6 / +24 h — three separate target hours)

struct MallForecastTilesCard: View {
    let batch: MallForecastBatch?
    let onExplain: (Int) -> Void
    let onDecision: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Short-term forecast · site", subtitle: "Three separate target hours — never added together", symbol: "chart.line.uptrend.xyaxis")
                Button(action: onDecision) { Label("Why this decision?", systemImage: "questionmark.bubble") }
                    .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
            }
            if let b = batch, b.available, let fs = b.forecasts, !fs.isEmpty {
                HStack(spacing: DS.Spacing.s) {
                    ForEach(fs.sorted { $0.horizonHours < $1.horizonHours }) { f in
                        Button { onExplain(f.horizonHours) } label: { tile(f) }
                            .buttonStyle(PressableCardStyle())
                            .accessibilityHint("Explains this forecast")
                    }
                }
                Text("Issued after the \(MallFmt.time(b.origin)) reading" + ((b.matchesLatestHour ?? true) ? "." : " — the update for the newest hour is still running."))
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            } else {
                Text(batch?.note ?? batch?.reason ?? "No forecast available yet.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    private func tile(_ f: MallForecast) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("+\(f.horizonHours) h").font(.caption.weight(.bold)).foregroundStyle(DS.Palette.cyan)
                Spacer()
                Image(systemName: "questionmark.circle").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            ValueWithUnit(value: OpsFmt.kwh(f.p50Kwh), unit: "kWh", font: DS.Typography.kpiSmall)
            Text("80 %: \(OpsFmt.kwh(f.interval80LowerKwh))–\(OpsFmt.kwh(f.interval80UpperKwh))").font(.caption2.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
            Text("Hour ending \(MallFmt.time(f.targetHourEnd))").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            if let r = f.derived?.revenueAedP50 {
                Text("≈ \(MallFmt.aed(r)) revenue (P50)").font(.caption2).foregroundStyle(DS.Palette.emerald)
            }
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}

// MARK: Alerts preview

struct MallAlertsPreviewCard: View {
    let alerts: [MallAlert]
    let counts: [String: Int]
    let onOpen: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Alerts", subtitle: "Active and recent simulated events", symbol: "bell.badge")
                Button("View all", action: onOpen).font(DS.Typography.meta.weight(.semibold))
            }
            HStack(spacing: DS.Spacing.xs) {
                StatusBadge(text: "\(counts["CRITICAL"] ?? 0) CRITICAL", tone: .critical)
                StatusBadge(text: "\(counts["WARNING"] ?? 0) WARNING", tone: .warning)
                StatusBadge(text: "\(counts["INFO"] ?? 0) INFO", tone: .info)
            }
            if alerts.isEmpty {
                Text("No active alerts.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(alerts.prefix(3)) { a in
                HStack(alignment: .top, spacing: DS.Spacing.s) {
                    Image(systemName: MallFmt.severityTone(a.severity).symbol).foregroundStyle(MallFmt.severityTone(a.severity).color)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(a.title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                        Text(a.action).font(.caption).foregroundStyle(DS.Palette.inkSecondary).lineLimit(2)
                    }
                    Spacer(minLength: 0)
                    Text(MallFmt.time(a.at)).font(.caption2.monospacedDigit()).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
        }
        .dsCard()
    }
}

// MARK: - Live (operations centre)

struct MallLiveView: View {
    @EnvironmentObject private var mall: MallStore
    @State private var detail: MallChargerRef?
    @State private var why: WhyForecastTarget?
    @State private var confirmReset = false

    var body: some View {
        ScreenScaffold(title: "Live operations", subtitle: "Chargers, sessions and site demand as the simulated clock advances", content: { wide in
            MallSimulatedBanner(compact: true)
            if let o = mall.overview.value, o.available {
                controls(o)
                siteNow(o, wide: wide)
                chargerGrid(o)
                AdaptiveColumns(wide: wide) {
                    MallForecastHistoryCard(onExplain: { why = WhyForecastTarget(horizon: $0) })
                } secondary: {
                    VStack(spacing: DS.Spacing.m) {
                        if let h = mall.history.value, h.available { LatestReadingCheckCard(history: h, onExplain: { why = WhyForecastTarget(horizon: $0) }) }
                        MallChargerEnergyCard(chargers: o.chargers ?? [])
                    }
                }
            } else {
                PanelState(loading: mall.overview.value == nil && mall.overview.errorMessage == nil, error: mall.overview.errorMessage,
                           title: "Mall data unavailable", retry: { Task { await mall.refreshLive() } })
            }
        }, onRefresh: { await mall.refreshLive() })
        .adaptiveSheet(item: $detail) { ref in NavigationStack { MallChargerDetailSheet(chargerId: ref.id) } }
        .adaptiveSheet(item: $why) { t in
            NavigationStack {
                WhyForecastSheet(target: t, loader: { target in await mall.explainForecast(target: mall.historyTarget, horizon: target.horizon, forecastId: target.forecastId) },
                                 badgeText: "SIMULATED MALL")
            }
        }
        .confirmationDialog("Reset the live simulation?", isPresented: $confirmReset, titleVisibility: .visible) {
            Button("Reset live hours", role: .destructive) { Task { await mall.resetSimulation() } }
        } message: {
            Text("Removes the live simulated hours and returns to the end of the generated history. The generated history, settings and KU / External Research data are not touched.")
        }
    }

    private func controls(_ o: MallOverview) -> some View {
        let c = o.control
        let playing = c?.status == "PLAYING"
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            MallClockStrip(overview: o)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.s) { controlButtons(playing: playing, c: c) }
                VStack(alignment: .leading, spacing: DS.Spacing.s) { controlButtons(playing: playing, c: c) }
            }
            if let e = mall.actionError { Text(e).font(.caption).foregroundStyle(DS.Palette.red) }
        }
    }

    @ViewBuilder private func controlButtons(playing: Bool, c: MallControl?) -> some View {
        Button { Task { playing ? await mall.pause() : await mall.play() } } label: {
            Label(playing ? "Pause" : "Play", systemImage: playing ? "pause.fill" : "play.fill").frame(minWidth: 90)
        }
        .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
        Button { Task { await mall.step(1) } } label: { Label("+1 hour", systemImage: "forward.frame.fill") }
            .buttonStyle(.bordered).disabled(playing)
        Menu {
            ForEach([1.0, 2.0, 5.0, 10.0, 30.0, 60.0], id: \.self) { s in
                Button("\(Int(s)) s per simulated hour") { Task { await mall.setSpeed(s) } }
            }
        } label: {
            Label("Speed: \(Int(c?.secondsPerHour ?? 5)) s/h", systemImage: "speedometer")
        }
        .buttonStyle(.bordered)
        Button(role: .destructive) { confirmReset = true } label: { Label("Reset live hours", systemImage: "arrow.counterclockwise") }
            .buttonStyle(.bordered)
        if mall.busy { ProgressView() }
    }

    private func siteNow(_ o: MallOverview, wide: Bool) -> some View {
        let k = o.kpis
        return KPIGrid(minWidth: 180) {
            KPICard(title: "Site demand (last hour)", value: OpsFmt.kwh(k?.currentSiteKw), unit: "kW avg", symbol: "waveform.path.ecg", tint: DS.Palette.violet,
                    caption: "Peak \(OpsFmt.kwh(k?.currentPeakKw)) kW of \(OpsFmt.kwh(o.demandVsCapacity?.limitKw, digits: 0)) kW limit")
            KPICard(title: "Active sessions", value: k?.activeSessions.map { "\($0)" } ?? "—", symbol: "bolt.car.fill", tint: DS.Palette.blue,
                    caption: k?.queueNow.map { "\($0) waiting in queue" } ?? "Queue length reported each hour")
            KPICard(title: "Energy today", value: OpsFmt.kwh(k?.todayMetered?.kwh), unit: "kWh", symbol: "bolt.fill", tint: DS.Palette.teal,
                    caption: "From hourly charger meter readings")
            KPICard(title: "Revenue today", value: MallFmt.aed(k?.today?.revenueAed), symbol: "banknote.fill", tint: DS.Palette.emerald,
                    caption: "\(k?.today?.sessions ?? 0) completed sessions")
        }
    }

    private func chargerGrid(_ o: MallOverview) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Chargers", subtitle: "Tap a charger for sessions, hourly energy and its own forecasts", symbol: "ev.charger")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 250), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                ForEach(o.chargers ?? []) { c in
                    Button { detail = MallChargerRef(id: c.chargerId) } label: { MallChargerCard(charger: c) }
                        .buttonStyle(PressableCardStyle())
                }
            }
        }
    }
}

/// One live charger card: status, active session progress, last hour and today.
struct MallChargerCard: View {
    let charger: MallCharger

    var body: some View {
        let g = MallStatusGroup.of(charger.statusGroup)
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.s) {
                IconChip(symbol: charger.kind == "DC" ? "bolt.fill" : "powerplug.fill", tint: charger.kind == "DC" ? DS.Palette.violet : DS.Palette.teal, size: 32)
                VStack(alignment: .leading, spacing: 0) {
                    Text(charger.chargerId).font(.headline).foregroundStyle(DS.Palette.ink)
                    Text("\(charger.typeLabel) · \(Int(charger.ratedKw)) kW · \(charger.connectorIds?.first ?? "1 connector")")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                Spacer(minLength: 0)
                LivePill(text: g.title, tone: MallFmt.tone(g), live: g == .active)
            }
            if let s = charger.activeSession {
                sessionProgress(s)
            } else if let reason = charger.statusReason {
                Text(reason).font(.caption).foregroundStyle(DS.Palette.inkSecondary).lineLimit(2)
            } else {
                Text("No vehicle connected").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            HStack(spacing: DS.Spacing.m) {
                mini("Last hour", charger.lastHourReadingMissing == true ? "missing" : "\(OpsFmt.kwh(charger.lastHourKwh)) kWh")
                mini("Today", "\(OpsFmt.kwh(charger.energyTodayKwh)) kWh")
                mini("Revenue", MallFmt.aed(charger.revenueTodayAed))
            }
        }
        .dsCard()
        .overlay(alignment: .leading) {
            RoundedRectangle(cornerRadius: 2).fill(MallFmt.color(g)).frame(width: 3).padding(.vertical, DS.Spacing.m)
        }
        .accessibilityElement(children: .combine)
    }

    private func sessionProgress(_ s: MallSession) -> some View {
        let frac = min(1, max(0, (s.energyKwh ?? 0) / max(0.1, s.requestedKwh ?? 1)))
        return VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("Session \(s.sessionId.suffix(9))").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Spacer()
                Text("\(OpsFmt.kwh(s.energyKwh)) / \(OpsFmt.kwh(s.requestedKwh)) kWh").font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
            }
            ProgressView(value: frac).tint(DS.Palette.blue)
            Text("Connected \(MallFmt.time(s.connectedAt)) · avg \(OpsFmt.kwh(s.avgPowerKw)) kW while charging")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
    }

    private func mini(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label).font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            Text(value).font(.caption.weight(.semibold).monospacedDigit()).foregroundStyle(DS.Palette.ink).lineLimit(1).minimumScaleFactor(0.8)
        }
    }
}

/// Energy per charger today (metered).
struct MallChargerEnergyCard: View {
    let chargers: [MallCharger]

    var body: some View {
        ChartCard(title: "Energy per charger today", subtitle: "Metered kWh since local midnight", badge: "SIMULATED") { full in
            Chart(chargers) { c in
                BarMark(x: .value("kWh", c.energyTodayKwh ?? 0), y: .value("Charger", c.chargerId))
                    .foregroundStyle(c.kind == "DC" ? DS.Palette.violet : DS.Palette.teal)
                    .cornerRadius(4)
                    .annotation(position: .trailing) {
                        Text(OpsFmt.kwh(c.energyTodayKwh)).font(.caption2.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                    }
            }
            .chartXAxisLabel("kWh")
        }
    }
}

// MARK: Forecast history (site or one charger)

struct MallForecastHistoryCard: View {
    @EnvironmentObject private var mall: MallStore
    var onExplain: ((Int) -> Void)? = nil
    @State private var selected: Date?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Actual vs forecast", subtitle: "kWh in each hour · forecasts issued \(mall.historyHorizon) h ahead · UAE time", symbol: "chart.xyaxis.line")
            controls
            switch mall.history {
            case .loaded(let h) where h.available:
                FHFreshnessStrip(history: h)
                FHChart(data: FHPlotData(h), selected: $selected)
                    .dsChartFrame()
                FHLegend(horizon: mall.historyHorizon)
                accuracy(h)
                TechnicalDetails(title: "How forecasts are updated") {
                    if let p = h.updatePolicy { BulletList(items: [p.reforecast, p.retraining, p.preservation]) }
                    if let c = h.conventions { BulletList(items: [c.unit, c.horizons, c.missing, c.scoring]) }
                }
            case .loaded(let h):
                EmptyStateView(symbol: "chart.xyaxis.line", title: "No readings yet", message: h.reason ?? "")
            case .failed(let m):
                WarningBanner(tone: .critical, title: "Forecast history unavailable", message: m)
            default:
                LoadingSkeleton(rows: 3).task { await mall.refreshHistory() }
            }
        }
        .dsCard()
    }

    private var controls: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) { targetMenu; windowPicker; horizonPicker; explain }
            VStack(alignment: .leading, spacing: DS.Spacing.xs) { HStack { targetMenu; explain }; HStack { windowPicker; horizonPicker } }
        }
    }

    private var targetMenu: some View {
        Menu {
            ForEach(mall.chargerTargets, id: \.self) { t in
                Button(t == "SITE" ? "Whole site" : t) { mall.historyTarget = t }
            }
        } label: {
            Label(mall.historyTarget == "SITE" ? "Whole site" : mall.historyTarget, systemImage: "scope")
                .font(DS.Typography.meta.weight(.semibold))
        }
        .buttonStyle(.bordered)
        .accessibilityLabel("Forecast target")
    }

    private var windowPicker: some View {
        Picker("Window", selection: $mall.historyWindow) {
            Text("24 h").tag("24h")
            Text("7 d").tag("7d")
            Text("30 d").tag("30d")
        }
        .pickerStyle(.segmented)
        .frame(maxWidth: 200)
    }

    private var horizonPicker: some View {
        Picker("Horizon", selection: $mall.historyHorizon) {
            Text("+1 h").tag(1)
            Text("+6 h").tag(6)
            Text("+24 h").tag(24)
        }
        .pickerStyle(.segmented)
        .frame(maxWidth: 200)
    }

    @ViewBuilder private var explain: some View {
        if let onExplain {
            Button { onExplain(mall.historyHorizon) } label: { Label("Why?", systemImage: "questionmark.bubble") }
                .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
        }
    }

    @ViewBuilder private func accuracy(_ h: SiteForecastHistory) -> some View {
        if let a = h.accuracy, a.recentScored.n > 0 {
            let r = a.recentScored
            HStack(spacing: DS.Spacing.m) {
                MetricTile(label: "MAE", value: OpsFmt.kwh(r.maeKwh, digits: 2), unit: "kWh")
                MetricTile(label: "RMSE", value: OpsFmt.kwh(r.rmseKwh, digits: 2), unit: "kWh")
                MetricTile(label: "Inside 80 % range", value: OpsFmt.pct(r.coverage80), caption: "target 80 %")
                MetricTile(label: "Scored hours", value: "\(r.n)")
            }
            .dsInset()
        }
    }
}

// MARK: - Charger detail

struct MallChargerDetailSheet: View {
    @EnvironmentObject private var mall: MallStore
    @Environment(\.dismiss) private var dismiss
    let chargerId: String
    @State private var state: LoadState<MallChargerDetail> = .loading

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                switch state {
                case .loaded(let d): content(d)
                case .failed(let m): EmptyStateView(symbol: "wifi.exclamationmark", title: "Charger unavailable", message: m, tone: .critical)
                default: LoadingSkeleton(rows: 4)
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 900)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle(chargerId)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task { state = await mall.chargerDetail(chargerId) }
    }

    @ViewBuilder private func content(_ d: MallChargerDetail) -> some View {
        let g = MallStatusGroup.of(d.statusGroup)
        HStack(spacing: DS.Spacing.m) {
            IconChip(symbol: d.kind == "DC" ? "bolt.fill" : "powerplug.fill", tint: d.kind == "DC" ? DS.Palette.violet : DS.Palette.teal, size: 48)
            VStack(alignment: .leading, spacing: 2) {
                Text(d.chargerId).font(.title2.weight(.bold)).foregroundStyle(DS.Palette.ink)
                Text("\(d.typeLabel) · \(Int(d.ratedKw)) kW rated · \(d.connectors ?? 1) connector (\(d.connectorIds?.joined(separator: ", ") ?? "—"))")
                    .font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            Spacer()
            LivePill(text: g.title, tone: MallFmt.tone(g), live: g == .active)
        }
        StatusBadge(text: d.evidence ?? "SIMULATION ASSUMPTION", tone: .warning, symbol: "cpu")
        if let n = d.note { Text(n).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
        KPIGrid(minWidth: 170) {
            KPICard(title: "Energy today", value: OpsFmt.kwh(d.energyTodayKwh), unit: "kWh", symbol: "bolt.fill")
            KPICard(title: "Sessions today", value: d.sessionsToday.map { "\($0)" } ?? "—", symbol: "car.fill", tint: DS.Palette.blue)
            KPICard(title: "Revenue (7 days)", value: MallFmt.aed(d.revenueWeekAed), symbol: "banknote.fill", tint: DS.Palette.emerald)
            KPICard(title: "Plugged-in share (7 days)", value: OpsFmt.pct(d.utilizationWeek?.timeOccupancy), symbol: "gauge.with.dots.needle.50percent",
                    tint: DS.Palette.cyan, caption: "Energy use \(OpsFmt.pct(d.utilizationWeek?.energyUtilization)) of rating")
        }
        MallHourlyBarsCard(title: "Hourly energy (last 48 h)", hours: d.hourly ?? [], rated: d.ratedKw)
        if let f = d.forecasts, f.available { chargerForecasts(f) }
        if let s = d.activeSession { sessionCard(s, title: "Active session") }
        sessions(d.recentSessions ?? [])
        if let ev = d.statusEvents, !ev.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Availability events", subtitle: "Faults (offline) and planned maintenance (unavailable)", symbol: "wrench.and.screwdriver")
                ForEach(ev) { e in
                    HStack {
                        StatusBadge(text: e.status, tone: e.status == "OFFLINE" ? .critical : .warning)
                        Text("\(MallFmt.dayTime(e.start)) → \(MallFmt.time(e.end))").font(.caption.monospacedDigit())
                        Spacer()
                        Text(e.reason ?? "").font(.caption).foregroundStyle(DS.Palette.inkSecondary).lineLimit(1)
                    }
                }
            }
            .dsCard()
        }
        if let l = d.lifetime {
            HStack(spacing: DS.Spacing.l) {
                MetricTile(label: "Sessions (whole simulation)", value: l.sessions.map { "\($0)" } ?? "—")
                MetricTile(label: "Energy", value: OpsFmt.kwh(l.energyKwh), unit: "kWh")
                MetricTile(label: "Revenue", value: MallFmt.aed(l.revenueAed))
            }
            .dsCard()
        }
    }

    private func chargerForecasts(_ f: MallForecastBatch) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecasts for this charger", subtitle: "Issued after the \(MallFmt.time(f.origin)) reading · three separate target hours", symbol: "chart.line.uptrend.xyaxis")
            HStack(spacing: DS.Spacing.s) {
                ForEach((f.forecasts ?? []).sorted { $0.horizonHours < $1.horizonHours }) { x in
                    VStack(alignment: .leading, spacing: 2) {
                        Text("+\(x.horizonHours) h · ending \(MallFmt.time(x.targetHourEnd))").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.cyan)
                        ValueWithUnit(value: OpsFmt.kwh(x.p50Kwh, digits: 2), unit: "kWh", font: DS.Typography.kpiSmall)
                        Text("80 %: \(OpsFmt.kwh(x.interval80LowerKwh, digits: 2))–\(OpsFmt.kwh(x.interval80UpperKwh, digits: 2))").font(.caption2.monospacedDigit())
                            .foregroundStyle(DS.Palette.inkSecondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dsInset()
                }
            }
        }
        .dsCard()
    }

    private func sessions(_ list: [MallSession]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Recent sessions", subtitle: "Arrival → charging → departure; energy is only delivered while charging", symbol: "list.bullet.rectangle")
            if list.isEmpty { Text("No sessions yet.").font(.caption).foregroundStyle(DS.Palette.inkSecondary) }
            ForEach(list.prefix(12)) { s in
                MallSessionRow(session: s)
                if s.id != list.prefix(12).last?.id { Divider() }
            }
        }
        .dsCard()
    }

    private func sessionCard(_ s: MallSession, title: String) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader(title, symbol: "bolt.car")
            MallSessionRow(session: s)
        }
        .dsCard()
    }
}

/// Hourly kWh bars; missing readings are shown as grey "missing" marks, never as zero.
struct MallHourlyBarsCard: View {
    let title: String
    let hours: [MallHourPoint]
    let rated: Double

    private struct P: Identifiable { let date: Date; let kwh: Double?; var id: Date { date } }

    var body: some View {
        let pts = hours.compactMap { h in DateParser.parse(h.t).map { P(date: $0, kwh: h.kwh) } }
        ChartCard(title: title, subtitle: "kWh in each hour (= average kW) · rating \(Int(rated)) kW", badge: "SIMULATED",
                  legend: [LegendItem(label: "Energy per hour", color: DS.Palette.teal), LegendItem(label: "Missing reading", color: DS.Palette.gray, band: true)]) { full in
            Chart {
                ForEach(pts) { p in
                    if let v = p.kwh {
                        BarMark(x: .value("Hour", p.date, unit: .hour), y: .value("kWh", v))
                            .foregroundStyle(DS.Palette.teal)
                            .cornerRadius(2)
                    } else {
                        RectangleMark(x: .value("Hour", p.date, unit: .hour), yStart: .value("lo", 0), yEnd: .value("hi", rated))
                            .foregroundStyle(DS.Palette.gray.opacity(0.15))
                    }
                }
            }
            .chartYAxisLabel("kWh")
            .chartXAxis {
                AxisMarks(values: .stride(by: .hour, count: full ? 4 : 8)) { _ in
                    AxisGridLine().foregroundStyle(DS.Palette.hairline)
                    AxisValueLabel(format: Date.FormatStyle(timeZone: mallZone).hour(.twoDigits(amPM: .omitted)).minute())
                }
            }
        }
    }
}

/// One session with its timeline (arrival, charging, idle) and bill.
struct MallSessionRow: View {
    let session: MallSession

    var body: some View {
        let s = session
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(s.sessionId).font(.caption.monospaced()).foregroundStyle(DS.Palette.ink)
                StatusBadge(text: s.status.replacingOccurrences(of: "_", with: " "), tone: s.status == "INTERRUPTED" ? .critical : (s.status == "ACTIVE" ? .info : .neutral))
                Spacer()
                Text("\(OpsFmt.kwh(s.energyKwh, digits: 2)) kWh · \(MallFmt.aed(s.billedAed))").font(.caption.weight(.semibold).monospacedDigit())
            }
            timeline
            Text("Arrived \(MallFmt.time(s.arrivalAt)) · waited \(MallFmt.minutes(s.queueWaitMinutes)) · charged \(MallFmt.minutes(s.chargingMinutes)) at avg \(OpsFmt.kwh(s.avgPowerKw)) kW (max feasible \(OpsFmt.kwh(s.maxFeasibleKw, digits: 0)) kW) · idle \(MallFmt.minutes(s.idleMinutes))" + (s.departureAt != nil ? " · left \(MallFmt.time(s.departureAt))" : ""))
                .font(.caption2).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            if let r = s.interruptionReason { Text("Interrupted: \(r)").font(.caption2).foregroundStyle(DS.Palette.red) }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }

    /// Proportional bar: waiting (grey) · charging (teal) · plugged-in idle (violet).
    private var timeline: some View {
        let wait = max(0, session.queueWaitMinutes ?? 0)
        let charge = max(0, session.chargingMinutes ?? 0)
        let idle = max(0, session.idleMinutes ?? 0)
        let total = max(1, wait + charge + idle)
        return GeometryReader { geo in
            HStack(spacing: 2) {
                if wait > 0 { RoundedRectangle(cornerRadius: 2).fill(DS.Palette.gray.opacity(0.5)).frame(width: geo.size.width * wait / total) }
                RoundedRectangle(cornerRadius: 2).fill(DS.Palette.teal).frame(width: max(2, geo.size.width * charge / total))
                if idle > 0 { RoundedRectangle(cornerRadius: 2).fill(DS.Palette.violet.opacity(0.6)).frame(width: geo.size.width * idle / total) }
                Spacer(minLength: 0)
            }
        }
        .frame(height: 6)
        .accessibilityLabel("Waiting \(Int(wait)) minutes, charging \(Int(charge)) minutes, idle \(Int(idle)) minutes")
    }
}

// MARK: - Why this decision? (Mall)

struct MallWhyDecisionSheet: View {
    @EnvironmentObject private var mall: MallStore
    @Environment(\.dismiss) private var dismiss
    @State private var state: LoadState<MallDecisionExplanations> = .loading

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                MallSimulatedBanner()
                switch state {
                case .loaded(let x):
                    if let s = x.shortTerm {
                        Text("Short-term status (next hours)").font(DS.Typography.section)
                        DecisionExplanationView(exp: s)
                    }
                    if let e = x.expansion {
                        Text("Infrastructure expansion (6 → 8 → 10 chargers)").font(DS.Typography.section).padding(.top, DS.Spacing.s)
                        if e.isAvailable { DecisionExplanationView(exp: e) } else {
                            WarningBanner(tone: .info, title: "No expansion decision yet", message: e.reason)
                        }
                    }
                    Text("EV growth outlook (saved scenario)").font(DS.Typography.section).padding(.top, DS.Spacing.s)
                    if let o = x.outlook, o.isAvailable { DecisionExplanationView(exp: o) } else {
                        WarningBanner(tone: .info, title: "No saved EV growth scenario", message: x.outlook?.reason ?? "Create one in Insights → Planning.")
                    }
                case .failed(let m):
                    EmptyStateView(symbol: "wifi.exclamationmark", title: "Explanation unavailable", message: m, tone: .critical)
                default:
                    LoadingSkeleton(rows: 4)
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle("Why this decision?")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task { state = await mall.explainDecision() }
    }
}
