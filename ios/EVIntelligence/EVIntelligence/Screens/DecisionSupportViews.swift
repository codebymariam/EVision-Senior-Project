import Charts
import SwiftUI

// v21.5 — decision support at two connected levels, plus the virtual charger detail and the session timeline.
//
// 1. RecommendationsStrip: the recommendations of ONE module, shown beside its data — only when the server's evidence threshold
//    is met (an empty strip shows nothing). Each card opens the full analysis in Decisions.
// 2. PlatformDecisionsView: the Decisions hub — the same recommendation objects (same ids and evidence), prioritised, with the
//    investment decision (MONITOR / ABSTAIN safeguards), charger-level optimisation, pricing trade-offs, what-if scenarios,
//    risks and the decision history. "Back to …" returns to the module the user came from.

extension MainTab {
    init?(module: String) {
        switch module {
        case "home": self = .home
        case "activity": self = .activity
        case "insights": self = .insights
        case "forecasting": self = .forecasting
        case "infrastructure": self = .infrastructure
        case "decisions": self = .decisions
        case "tariffs": self = .tariffs
        case "finance": self = .finance
        case "sustainability": self = .sustainability
        case "security": self = .security
        case "alerts": self = .alerts
        default: return nil
        }
    }
}

enum RecStyle {
    static func tone(_ priority: String) -> StatusTone {
        switch priority {
        case "HIGH": return .critical
        case "MEDIUM": return .warning
        default: return .info
        }
    }

    static func statusTone(_ s: String) -> StatusTone {
        switch s {
        case "DONE": return .healthy
        case "ACKNOWLEDGED": return .info
        case "DISMISSED": return .neutral
        default: return .warning
        }
    }

    static func basisText(_ b: String) -> String {
        switch b {
        case "VIRTUAL OPERATIONS": return "Virtual site data"
        case "CONFIGURATION": return "Your configuration"
        case "SECURITY": return "Security records"
        case "HISTORICAL": return "Recorded data"
        default: return b.capitalized
        }
    }
}

// MARK: - Level 1: contextual recommendations inside a module

struct RecommendationsStrip: View {
    let module: String
    let tab: MainTab
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        let items = (platform.recs[module] ?? []).filter { $0.status != "DISMISSED" && $0.status != "DONE" }
        Group {
            if !items.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack {
                        SectionHeader(items.count == 1 ? "Recommendation" : "Recommendations",
                                      subtitle: "Based on the data on this screen", symbol: "sparkles")
                        Spacer()
                        Button { app.selectedTab = .decisions } label: {
                            Label("All in Decisions", systemImage: "arrow.triangle.branch")
                        }
                        .font(DS.Typography.meta.weight(.semibold))
                    }
                    ForEach(items) { r in
                        RecCard(rec: r, compact: true, onOpen: { platform.openInDecisions(r, from: tab, app: app) })
                    }
                }
                .dsCard()
            }
        }
        // Refreshes a strip that is already showing; the first load comes from ModuleContent (an empty Group never runs .task).
        .task { await platform.refreshRecs(module) }
    }
}

struct RecCard: View {
    let rec: PlatRec
    var compact = false
    var highlighted = false
    var onOpen: (() -> Void)? = nil
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var app: AppState
    @State private var showEvidence = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.xs) {
                StatusBadge(text: rec.priority, tone: RecStyle.tone(rec.priority))
                Text(rec.title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                if rec.status != "OPEN" { StatusBadge(text: rec.status.capitalized, tone: RecStyle.statusTone(rec.status)) }
            }
            Text(rec.why).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            Label(rec.action, systemImage: "arrow.forward.circle")
                .font(.caption.weight(.medium)).foregroundStyle(DS.Palette.teal).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup(isExpanded: $showEvidence) {
                VStack(alignment: .leading, spacing: 4) {
                    BulletList(items: rec.evidence)
                    Text("Uncertainty: \(rec.uncertainty)").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                        .fixedSize(horizontal: false, vertical: true)
                    Text("Basis: \(RecStyle.basisText(rec.basis))\(rec.scope == "SITE" ? "" : " · charger \(rec.scope)")")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
                .padding(.top, 4)
            } label: {
                Text("Evidence").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            }
            HStack(spacing: DS.Spacing.s) {
                if let onOpen {
                    Button(action: onOpen) { Label("Full analysis in Decisions", systemImage: "arrow.up.right.square") }
                        .buttonStyle(.bordered)
                } else {
                    ForEach(rec.links, id: \.self) { l in
                        if let t = MainTab(module: l.module) {
                            Button { app.selectedTab = t } label: { Label("Open \(l.title)", systemImage: t.symbol) }
                                .buttonStyle(.bordered)
                        }
                    }
                }
                Spacer(minLength: 0)
                if !compact { statusMenu }
            }
            .font(.caption.weight(.semibold))
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(highlighted ? DS.Palette.tealSoft : DS.Palette.surfaceMuted,
                    in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
            .strokeBorder(highlighted ? DS.Palette.teal : Color.clear, lineWidth: 1.5))
    }

    private var statusMenu: some View {
        Menu {
            Button("Acknowledge") { Task { await platform.setRecStatus(rec.id, "ACKNOWLEDGED") } }
            Button("Mark done") { Task { await platform.setRecStatus(rec.id, "DONE") } }
            Button("Dismiss") { Task { await platform.setRecStatus(rec.id, "DISMISSED") } }
            if rec.status != "OPEN" { Button("Reopen") { Task { await platform.setRecStatus(rec.id, "OPEN") } } }
        } label: {
            Label("Status", systemImage: "checklist")
        }
        .buttonStyle(.bordered)
    }
}

// MARK: - Level 2: the Decisions hub

struct PlatformDecisionsView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore
    @State private var filter = "ALL"
    @State private var showWhatIf = false
    @State private var showHistory = false

    private let filters: [(String, String)] = [("ALL", "All"), ("OPERATIONAL", "Operations"), ("CAPACITY", "Capacity"),
                                               ("MAINTENANCE", "Maintenance"), ("DEMAND", "Demand"), ("PRICING", "Pricing"),
                                               ("FINANCIAL", "Finance"), ("SUSTAINABILITY", "Sustainability"), ("SECURITY", "Security")]

    var body: some View {
        ModuleScaffold(title: "Decisions", subtitle: "Every recommendation with its evidence, trade-offs and safeguards", content: { wide in
            ActionMessages()
            if let back = platform.decisionsReturnTab {
                Button {
                    platform.decisionsReturnTab = nil
                    platform.focusedRec = nil
                    app.selectedTab = back
                } label: { Label("Back to \(back.title)", systemImage: "chevron.backward") }
                    .buttonStyle(.bordered)
            }
            LoadView(state: platform.hub, title: "Decisions unavailable", retry: { Task { await platform.refreshHub() } }) { h in
                if let id = platform.focusedRec, let r = h.recommendations.first(where: { $0.id == id }) {
                    VStack(alignment: .leading, spacing: DS.Spacing.s) {
                        SectionHeader("Opened from \(r.moduleTitle)", subtitle: "The same recommendation and evidence as on that screen",
                                      symbol: "scope")
                        RecCard(rec: r, highlighted: true)
                    }
                    .dsCard()
                } else if platform.focusedRec != nil {
                    WarningBanner(tone: .info, title: "No longer active",
                                  message: "That recommendation's evidence threshold is no longer met, so it is not shown now.")
                }
                overview(h, wide: wide)
                recommendations(h)
                // Full width, one above the other: side by side, the seven-column charger table
                // did not fit half the screen and its last column (Role) was cut off.
                chargers(h)
                tradeoffs(h)
                DisclosureGroup(isExpanded: $showWhatIf) {
                    Text("What-if analysis changes hypothetical demand, pricing or infrastructure. Forecasting predicts demand; "
                         + "what-if results are scenarios and never count as measured forecast accuracy or investment evidence.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    SimulationPanel(wide: wide)
                } label: {
                    Label("What-if scenarios and comparisons", systemImage: "slider.horizontal.3").font(DS.Typography.body.weight(.semibold))
                }
                .dsCard()
                .onChange(of: showWhatIf) { _, opened in if opened { Task { await platform.refreshSimRuns() } } }
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Risks and uncertainty", symbol: "exclamationmark.triangle")
                    BulletList(items: h.risks)
                    Divider()
                    SectionHeader("Safeguards", symbol: "shield.lefthalf.filled")
                    BulletList(items: h.safeguards)
                }
                .dsCard()
                DisclosureGroup(isExpanded: $showHistory) {
                    if h.history.isEmpty {
                        Text("No decisions or status changes recorded yet.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    ForEach(Array(h.history.enumerated()), id: \.offset) { _, e in
                        HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                            Text(PlatDate.local(e.at)).font(.caption2.monospacedDigit()).foregroundStyle(DS.Palette.inkTertiary)
                                .frame(width: 130, alignment: .leading)
                            Text(e.kind.capitalized).font(DS.Typography.micro).foregroundStyle(DS.Palette.teal).frame(width: 150, alignment: .leading)
                            Text(e.title + (e.note.map { " — \($0)" } ?? "")).font(.caption).foregroundStyle(DS.Palette.ink)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                } label: {
                    Label("Decision history (\(h.history.count))", systemImage: "clock.arrow.circlepath").font(DS.Typography.body.weight(.semibold))
                }
                .dsCard()
            }
            if app.isKU {
                WorkspaceDeepLink(title: "KU decision tools", detail: "Campus decision passport, what-if and planner.") { ScenarioToolsView() }
            } else if app.isExternalResearch {
                WorkspaceDeepLink(title: "Research planning", detail: "Decision runs on the research datasets.") { ResearchPlanningView() }
            }
        }, onRefresh: { await platform.refreshHub() })
        .task { await platform.refreshHub() }
        .onDisappear { platform.focusedRec = nil }
    }

    @ViewBuilder private func overview(_ h: PlatHub, wide: Bool) -> some View {
        let tiles = LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 170 : 140), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
            MetricTile(label: "High priority", value: "\(h.counts["HIGH"] ?? 0)", tone: (h.counts["HIGH"] ?? 0) > 0 ? .critical : nil).dsCard()
            MetricTile(label: "Medium priority", value: "\(h.counts["MEDIUM"] ?? 0)").dsCard()
            MetricTile(label: "Low priority", value: "\(h.counts["LOW"] ?? 0)").dsCard()
            MetricTile(label: "Operations", value: h.operations.action, caption: h.operations.title).dsCard()
        }
        tiles
        DecisionCenterCard(decision: h.investment, eyebrow: "Investment decision")
    }

    @ViewBuilder private func recommendations(_ h: PlatHub) -> some View {
        let shown = h.recommendations.filter { filter == "ALL" || $0.kind == filter }
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Prioritised actions", subtitle: h.asOfLabel, symbol: "list.number")
                Spacer()
                Picker("Show", selection: $filter) {
                    ForEach(filters, id: \.0) { f in Text(f.1).tag(f.0) }
                }
                .pickerStyle(.menu)
            }
            if shown.isEmpty {
                Text(h.recommendations.isEmpty
                     ? "No action is needed: no rule's evidence threshold is met right now."
                     : "Nothing in this category.")
                    .font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(shown) { r in RecCard(rec: r, highlighted: r.id == platform.focusedRec) }
        }
        .dsCard()
    }

    private func chargers(_ h: PlatHub) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Charger optimisation", subtitle: "Last 24 h occupancy · last 7 days use", symbol: "ev.charger")
            ScrollView(.horizontal, showsIndicators: false) {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                    GridRow {
                        ForEach(["Charger", "Occupancy", "Sessions", "Energy", "Revenue", "Abnormal", "Role"], id: \.self) { t in
                            Text(t).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(h.chargers) { c in
                        GridRow {
                            Text(c.chargerId).font(.caption.weight(.semibold))
                            OccupancyBar(value: c.occupancyDay)
                            Text("\(c.sessionsWeek)").font(.caption.monospacedDigit())
                            Text("\(PlatJSON.formatFixed(c.energyKwhWeek ?? 0, digits: 1)) kWh").font(.caption.monospacedDigit())
                            Text(PlatformCurrency.money(c.revenueWeek, h.currency)).font(.caption.monospacedDigit())
                            Text(Fmt.percent(c.abnormalShareWeek)).font(.caption.monospacedDigit())
                            StatusBadge(text: c.role, tone: c.role == "High use" ? .warning : (c.role == "Under-used" ? .info : .neutral))
                        }
                    }
                }
            }
        }
        .dsCard()
    }

    private func tradeoffs(_ h: PlatHub) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Pricing trade-off", subtitle: "Same virtual sessions, last 7 days", symbol: "scalemass")
            if h.tradeoffs.isEmpty {
                Text("No completed virtual sessions yet.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                    GridRow {
                        ForEach(["Option", "Revenue", "Electricity", "Net", "Per kWh"], id: \.self) { t in
                            Text(t).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(h.tradeoffs, id: \.self) { t in
                        GridRow {
                            Text(t.option).font(.caption.weight(.semibold))
                            Text(PlatformCurrency.money(t.revenue, h.currency)).font(.caption.monospacedDigit())
                            Text(t.electricityCost.map { PlatformCurrency.money($0, h.currency) } ?? "Not set").font(.caption.monospacedDigit())
                            Text(t.net.map { PlatformCurrency.money($0, h.currency) } ?? "—").font(.caption.monospacedDigit())
                                .foregroundStyle((t.net ?? 0) < 0 ? DS.Palette.red : DS.Palette.ink)
                            Text(PlatformCurrency.rate(t.revenuePerKwh, h.currency)).font(.caption.monospacedDigit())
                        }
                    }
                }
            }
            if let n = h.tradeoffNote { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            Button { app.selectedTab = .tariffs } label: { Label("Open Tariffs", systemImage: MainTab.tariffs.symbol) }
                .buttonStyle(.bordered).font(.caption.weight(.semibold))
        }
        .dsCard()
    }
}

struct OccupancyBar: View {
    let value: Double?

    var body: some View {
        HStack(spacing: 6) {
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    Capsule().fill(DS.Palette.graySoft)
                    Capsule().fill((value ?? 0) >= 0.8 ? DS.Palette.amber : DS.Palette.teal)
                        .frame(width: g.size.width * CGFloat(min(max(value ?? 0, 0), 1)))
                }
            }
            .frame(width: 60, height: 6)
            Text(Fmt.percent(value, digits: 0)).font(.caption.monospacedDigit())
        }
        .accessibilityLabel("Occupancy \(Fmt.percent(value, digits: 0))")
    }
}

// MARK: - Virtual charger detail (Activity and Infrastructure)

struct OpsChargerDetailSheet: View {
    let chargerId: String
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var app: AppState
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: DS.Spacing.l) {
                    LoadView(state: platform.opsChargerDetail, title: "Charger unavailable",
                             retry: { Task { await platform.refreshOpsCharger(chargerId) } }) { d in
                        if d.chargerId == chargerId { content(d) } else { LoadingSkeleton(rows: 4).dsCard() }
                    }
                    if platform.isSessionWorkspace {
                        RecordedChargerHistory(chargerId: chargerId)
                    }
                    let mine = (platform.recs["infrastructure"] ?? []).filter { $0.scope == chargerId }
                    ForEach(mine) { r in
                        RecCard(rec: r, compact: true, onOpen: { dismiss(); platform.openInDecisions(r, from: .infrastructure, app: app) })
                    }
                }
                .padding(DS.Spacing.l)
            }
            .background(DS.Palette.background.ignoresSafeArea())
            .navigationTitle("Charger \(chargerId)")
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .task(id: chargerId) {
            await platform.refreshOpsCharger(chargerId)
            if platform.recs["infrastructure"] == nil { await platform.refreshRecs("infrastructure") }
        }
    }

    @ViewBuilder private func content(_ d: PlatOpsChargerDetail) -> some View {
        let charging = d.status == "CHARGING"
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                StatusBadge(text: charging ? "Charging" : "Available", tone: charging ? .healthy : .neutral)
                Text(d.labelText).font(.title3.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Spacer()
                Text("Virtual time \(PlatDate.text(d.clock, style: "EEE d MMM, HH:mm"))").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            if let s = d.session, charging {
                ProgressView(value: s.progress ?? 0).tint(DS.Palette.teal)
                Text("\(s.sessionId) · started \(PlatDate.text(s.startAt, style: "HH:mm")) · \(PlatJSON.formatFixed(s.energyKwh ?? 0, digits: 2)) kWh so far · "
                     + "\(s.charge.map { PlatformCurrency.money($0, d.currency) } ?? "not priced") · expected end \(PlatDate.text(s.expectedEndAt, style: "HH:mm"))")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else if let since = d.availableSince {
                Text("Available since \(PlatDate.text(since, style: "HH:mm"))").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            Text(d.ratingKw.map { "Listed rating \(PlatJSON.format($0)) kW" } ?? (d.ratingNote ?? "Rating not in the data"))
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsHero()
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
            MetricTile(label: "Occupancy · 24 h", value: Fmt.percent(d.occupancyDay, digits: 0)).dsCard()
            // "Today" counts completed sessions (Home: "sessions completed today"); the one in progress is in the line above and
            // accruing here. Labelled "Sessions today", a post charging since 01:30 read "0 · ¥0" with nothing to explain it.
            MetricTile(label: "Completed today", value: "\(d.today.sessions)", caption: "\(PlatJSON.formatFixed(d.today.energyKwh ?? 0, digits: 2)) kWh").dsCard()
            MetricTile(label: "Revenue · completed today", value: PlatformCurrency.money(d.today.revenue, d.currency),
                       caption: charging ? d.session?.charge.map { "+ \(PlatformCurrency.money($0, d.currency)) accruing" } : nil).dsCard()
            MetricTile(label: "Sessions · 7 days", value: "\(d.last7Days.sessions)",
                       caption: d.last7Days.medianDurationMinutes.map { "median \(Int($0)) min" }).dsCard()
            MetricTile(label: "Abnormal endings · 7 days", value: Fmt.percent(d.last7Days.abnormalShare, digits: 0)).dsCard()
        }
        ChargerHourlyChart(points: d.hourlyEnergyDay, forecast: d.forecast)
        if !d.last7Days.endCauses.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Abnormal endings by cause", subtitle: "Last 7 virtual days · causes copied from recorded sessions", symbol: "exclamationmark.triangle")
                Chart(d.last7Days.endCauses, id: \.cause) { c in
                    BarMark(x: .value("Sessions", c.sessions), y: .value("Cause", c.cause)).foregroundStyle(DS.Palette.amber)
                }
                .frame(height: CGFloat(28 * min(d.last7Days.endCauses.count, 8) + 20))
            }
            .dsCard()
        }
        RecentSessionsTable(title: "Sessions on this charger (last 7 days)", sessions: d.recentSessions, currency: d.currency)
        if let n = d.note { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
    }
}

private struct ChargerHourlyChart: View {
    let points: [PlatOpsHourPoint]
    let forecast: [PlatOpsForecastPoint]

    private struct P: Identifiable { let id: Int; let date: Date; let v: Double }

    var body: some View {
        let pts = points.enumerated().compactMap { i, p -> P? in
            // The hour in progress is not a full hour of energy; its +1 h forecast stands in for it.
            guard p.partial != true, let d = PlatDate.chartDate(p.periodStart) else { return nil }
            return P(id: i, date: d, v: p.value ?? 0)
        }
        let fc = forecast.enumerated().compactMap { i, f -> (Int, Date, Double, Double?, Double?)? in
            guard let d = PlatDate.chartDate(f.target), let p = f.p50 else { return nil }
            return (i, d, p, f.p10, f.p90)
        }
        ChartCard(title: "Energy by hour", subtitle: "Completed virtual hours (last 24 h); forecast hours are separate points",
                  badge: "kWh", badgeTone: .info,
                  legend: [LegendItem(label: "Energy delivered", color: DS.Palette.teal), LegendItem(label: "Forecast P50 · P10–P90", color: DS.Palette.blue)]) { _ in
            Chart {
                ForEach(pts) { p in
                    BarMark(x: .value("Hour", p.date, unit: .hour), y: .value("kWh", p.v)).foregroundStyle(DS.Palette.teal)
                }
                ForEach(fc, id: \.0) { f in
                    if let lo = f.3, let hi = f.4 {
                        RuleMark(x: .value("Target", f.1), yStart: .value("P10", lo), yEnd: .value("P90", hi))
                            .foregroundStyle(DS.Palette.blue.opacity(0.45)).lineStyle(StrokeStyle(lineWidth: 6))
                    }
                    PointMark(x: .value("Target", f.1), y: .value("P50", f.2)).foregroundStyle(DS.Palette.blue)
                }
            }
        }
    }
}

/// The recorded history of the same post (Mall / Bus Station / Government Agency) — 90-day sessions, daily energy, payments.
struct RecordedChargerHistory: View {
    let chargerId: String
    @EnvironmentObject private var platform: PlatformStore
    @State private var open = false

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            LoadView(state: platform.chargerDetail, title: "Recorded history unavailable",
                     retry: { Task { await platform.refreshChargerDetail(chargerId) } }) { d in
                if d["available"]?.bool == true {
                    HStack(spacing: DS.Spacing.l) {
                        MetricTile(label: "Sessions · 90 days", value: d["sessions"]?.displayText ?? "—")
                        MetricTile(label: "Energy · 90 days", value: d["energy_kwh"]?.displayText ?? "—", unit: "kWh")
                        MetricTile(label: "Recorded payments", value: PlatformCurrency.money(d["recorded_payments"]?.double, platform.currency))
                    }
                    if let rows = d["daily"]?.array, !rows.isEmpty {
                        Chart(Array(rows.enumerated()), id: \.offset) { _, r in
                            if let at = PlatDate.chartDate(r["date"]?.string) {
                                LineMark(x: .value("Day", at), y: .value("kWh", r["energy_kwh"]?.double ?? 0)).foregroundStyle(DS.Palette.cyan)
                            }
                        }
                        .frame(height: 170)
                    }
                    if let recent = d["recent_sessions"] { JSONSectionView(title: "Recent recorded sessions", value: .object([("sessions", recent)]), depth: 1) }
                } else {
                    Text(d["reason"]?.string ?? "Recorded per-charger measurements are unavailable.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
        } label: {
            Label("Recorded history of this post (last 90 recorded days)", systemImage: "clock.arrow.circlepath")
                .font(DS.Typography.body.weight(.semibold))
        }
        .dsCard()
        .onChange(of: open) { _, o in if o { Task { await platform.refreshChargerDetail(chargerId) } } }
    }
}

// MARK: - Charging-session timeline (Gantt)

struct SessionTimelineCard: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var hours = 12
    @State private var selected: String?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Session timeline", subtitle: "Each bar is one charging session", symbol: "chart.bar.doc.horizontal")
                Spacer()
                Picker("Window", selection: $hours) {
                    Text("6 h").tag(6); Text("12 h").tag(12); Text("24 h").tag(24); Text("48 h").tag(48)
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 240)
            }
            LoadView(state: platform.timeline, title: "Timeline unavailable", retry: { Task { await platform.refreshTimeline(hours: hours) } }) { t in
                TimelineChart(t: t)
                    .frame(height: CGFloat(max(t.chargers.count, 1) * 30 + 40))
                HStack(spacing: DS.Spacing.m) {
                    Label("Charging normally", systemImage: "square.fill").foregroundStyle(DS.Palette.teal)
                    Label("Ended abnormally", systemImage: "square.fill").foregroundStyle(DS.Palette.amber)
                    Label("In progress", systemImage: "square.fill").foregroundStyle(DS.Palette.cyan)
                    if !t.notServed.isEmpty {
                        Label("\(counted(t.notServed.count, "arrival")) not served", systemImage: "xmark.circle.fill").foregroundStyle(DS.Palette.red)
                    }
                }
                .font(.caption2)
                if let n = t.note { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            }
        }
        .dsCard()
        .task(id: hours) { await platform.refreshTimeline(hours: hours) }
        // Same 3 s tick as the charger cards and sessions table above it, so its "now" edge keeps up with them.
        .onChange(of: platform.lastOpsUpdate) { _, _ in Task { await platform.refreshTimelineLive(hours: hours) } }
    }
}

private struct TimelineChart: View {
    let t: PlatTimeline

    private struct Bar: Identifiable { let id: String; let charger: String; let a: Date; let b: Date; let color: Color }

    var body: some View {
        let bars = t.sessions.compactMap { s -> Bar? in
            guard let c = s.chargerId, let a = PlatDate.chartDate(s.barStart), let b = PlatDate.chartDate(s.barEnd) else { return nil }
            let color = s.status == "ACTIVE" ? DS.Palette.cyan : (s.endedAbnormally == true ? DS.Palette.amber : DS.Palette.teal)
            return Bar(id: s.sessionId, charger: c, a: a, b: max(b, a.addingTimeInterval(60)), color: color)
        }
        let misses = t.notServed.compactMap { m -> (String, Date)? in
            guard let d = PlatDate.chartDate(m.arrivalAt) else { return nil }
            return (m.preferredCharger ?? t.chargers.first ?? "—", d)
        }
        Chart {
            ForEach(bars) { b in
                BarMark(xStart: .value("Start", b.a), xEnd: .value("End", b.b), y: .value("Charger", b.charger), height: 18)
                    .foregroundStyle(b.color)
            }
            ForEach(Array(misses.enumerated()), id: \.offset) { _, m in
                PointMark(x: .value("Arrival", m.1), y: .value("Charger", m.0))
                    .symbol(.cross).foregroundStyle(DS.Palette.red)
            }
        }
        .chartXScale(domain: (PlatDate.chartDate(t.from) ?? Date())...(PlatDate.chartDate(t.to) ?? Date()))
        // One row per charger in the backend's order (21…28). Left to the chart, rows came in order of first session
        // (24, 26, 25, …) and a charger without a session in the window had no row at all.
        .chartYScale(domain: t.chargers)
        .accessibilityLabel("Session timeline: \(bars.count) sessions on \(t.chargers.count) chargers")
    }
}

// MARK: - Demand versus capacity (chargers in use by hour of day)

struct DemandCapacityChart: View {
    let data: PlatJSON

    private struct H: Identifiable { let id: Int; let mean: Double; let peak: Double; let miss: Double }

    var body: some View {
        let cap = data["chargers"]?.double ?? 0
        let rows = (data["hours"]?.array ?? []).compactMap { r -> H? in
            guard let h = r["hour"]?.double else { return nil }
            return H(id: Int(h), mean: r["mean_in_use"]?.double ?? 0, peak: r["peak_in_use"]?.double ?? 0, miss: r["not_served"]?.double ?? 0)
        }
        // The red marker and its number were not in the legend, so a viewer could not tell what the number counted.
        let missed = rows.contains { $0.miss > 0 } ? [LegendItem(label: "Red number = arrivals not served (every charger busy)", color: DS.Palette.red)] : []
        ChartCard(title: "Demand versus capacity", subtitle: data["note"]?.string, badge: "chargers", badgeTone: .info,
                  legend: [LegendItem(label: "Average in use", color: DS.Palette.teal),
                           LegendItem(label: "Peak in use", color: DS.Palette.blue),
                           LegendItem(label: "Chargers available (\(Int(cap)))", color: DS.Palette.red, dashed: true)] + missed) { _ in
            Chart {
                ForEach(rows) { r in
                    BarMark(x: .value("Hour", r.id), y: .value("Average in use", r.mean)).foregroundStyle(DS.Palette.teal)
                    PointMark(x: .value("Hour", r.id), y: .value("Peak in use", r.peak)).foregroundStyle(DS.Palette.blue)
                    if r.miss > 0 {
                        PointMark(x: .value("Hour", r.id), y: .value("Peak in use", cap))
                            .symbol(.cross).foregroundStyle(DS.Palette.red)
                            .annotation(position: .top) { Text("\(Int(r.miss))").font(.caption2).foregroundStyle(DS.Palette.red) }
                    }
                }
                RuleMark(y: .value("Chargers", cap)).foregroundStyle(DS.Palette.red).lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 4]))
            }
            // Hours 0–23 only: the automatic scale ran on to about 30, leaving the right quarter of the chart empty.
            .chartXScale(domain: -0.5...23.5)
            .chartXAxis { AxisMarks(values: Array(stride(from: 0, through: 21, by: 3))) }
            .chartXAxisLabel("Hour of day")
            .chartYAxisLabel("Chargers in use")
        }
    }
}
