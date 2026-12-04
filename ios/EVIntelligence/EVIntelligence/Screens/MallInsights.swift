import Charts
import SwiftUI

// MARK: - Mall Insights (Demand · Forecasting · Chargers · Finance · Sustainability · Planning)

struct MallInsightsView: View {
    @EnvironmentObject private var mall: MallStore
    @AppStorage("mallInsightsGroup") private var storedGroup = InsightGroup.demand.rawValue
    @State private var why: WhyForecastTarget?
    @State private var whyDecision = false
    @State private var showSettings = false
    private var group: InsightGroup { InsightGroup(rawValue: storedGroup) ?? .demand }

    var body: some View {
        ScreenScaffold(title: "Insights", subtitle: "Simulated demand, forecasts, chargers, money, emissions and planning", content: { wide in
            MallSimulatedBanner(compact: true)
            GroupTabBar(tabs: InsightGroup.allCases.map { GroupTab(id: $0, title: $0.title, symbol: $0.symbol) },
                        selection: Binding(get: { group }, set: { storedGroup = $0.rawValue }))
            switch group {
            case .demand: MallDemandSection(wide: wide)
            case .forecasting: forecasting(wide: wide)
            case .chargers: MallChargersSection(wide: wide)
            case .finance: MallFinanceSection(wide: wide, onEdit: { showSettings = true })
            case .sustainability: sustainability
            case .planning: MallPlanningSection(wide: wide, onWhy: { whyDecision = true })
            }
        }, onRefresh: { await mall.refreshAnalytics(); await mall.refreshFinance() })
        .task { await load() }
        .adaptiveSheet(item: $why) { t in
            NavigationStack {
                WhyForecastSheet(target: t, loader: { target in await mall.explainForecast(target: mall.historyTarget, horizon: target.horizon, forecastId: target.forecastId) },
                                 badgeText: "SIMULATED MALL")
            }
        }
        .adaptiveSheet(isPresented: $whyDecision) { NavigationStack { MallWhyDecisionSheet() } }
        .sheet(isPresented: $showSettings) { NavigationStack { Form { MallSettingsSection() }.navigationTitle("Prices, costs & emissions") } }
    }

    private func load() async {
        if mall.demand.value == nil || mall.sessions.value == nil { await mall.refreshAnalytics() }
        if mall.finance.value == nil { await mall.refreshFinance() }
    }

    @ViewBuilder private func forecasting(wide: Bool) -> some View {
        MallForecastHistoryCard(onExplain: { why = WhyForecastTarget(horizon: $0) })
        if let h = mall.history.value, h.available {
            AdaptiveColumns(wide: wide) {
                LatestReadingCheckCard(history: h, onExplain: { why = WhyForecastTarget(horizon: $0) })
            } secondary: {
                accuracyOverTime(h)
            }
        }
    }

    @ViewBuilder private func accuracyOverTime(_ h: SiteForecastHistory) -> some View {
        let pts = (h.accuracy?.overTime ?? []).compactMap { p in DateParser.parse(p.t).map { (date: $0, p: p) } }
        ChartCard(title: "Accuracy over time", subtitle: "Rolling mean absolute error of +\(mall.historyHorizon) h forecasts (kWh)", badge: "SIMULATED") { _ in
            Chart(pts, id: \.date) { x in
                LineMark(x: .value("Hour", x.date), y: .value("MAE kWh", x.p.rollingMaeKwh))
                    .foregroundStyle(DS.Palette.cyan)
                    .interpolationMethod(.monotone)
            }
            .chartYAxisLabel("kWh")
        }
    }

    @ViewBuilder private var sustainability: some View {
        if let co2 = mall.co2.value ?? mall.overview.value?.co2 {
            CO2CategoriesView(co2: co2, onEdit: { showSettings = true })
        } else {
            PanelState(loading: mall.co2.errorMessage == nil, error: mall.co2.errorMessage, title: "CO₂e unavailable")
        }
    }
}

// MARK: Demand

struct MallDemandSection: View {
    @EnvironmentObject private var mall: MallStore
    let wide: Bool

    private struct DayPt: Identifiable { let date: Date; let kwh: Double; let complete: Bool; var id: Date { date } }

    var body: some View {
        if let d = mall.demand.value {
            let days = d.daily.compactMap { x -> DayPt? in
                guard let v = x.kwh, let dt = opsDayDate(x.date) else { return nil }
                return DayPt(date: dt, kwh: v, complete: x.complete ?? true)
            }
            ChartCard(title: "Daily energy", subtitle: "Metered kWh per local day · faded bars = incomplete day (missing readings or today)", badge: "SIMULATED",
                      legend: [LegendItem(label: "Complete day", color: DS.Palette.teal), LegendItem(label: "Incomplete day", color: DS.Palette.teal.opacity(0.35))]) { full in
                Chart(days) { p in
                    BarMark(x: .value("Day", p.date, unit: .day), y: .value("kWh", p.kwh))
                        .foregroundStyle(p.complete ? DS.Palette.teal : DS.Palette.teal.opacity(0.35))
                        .cornerRadius(2)
                }
                .chartYAxisLabel("kWh per day")
                .chartXAxis {
                    AxisMarks(values: .stride(by: .day, count: full ? 7 : 14)) { _ in
                        AxisGridLine().foregroundStyle(DS.Palette.hairline)
                        AxisValueLabel(format: .dateTime.day().month(.abbreviated))
                    }
                }
            }
            AdaptiveColumns(wide: wide) {
                hourProfile(d)
            } secondary: {
                weekdays(d)
            }
            if let b = d.basis { Text(b).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
        } else {
            PanelState(loading: mall.demand.errorMessage == nil, error: mall.demand.errorMessage, title: "Demand unavailable",
                       retry: { Task { await mall.refreshAnalytics() } })
        }
    }

    private func hourProfile(_ d: MallDemand) -> some View {
        ChartCard(title: "Typical day", subtitle: "Mean kWh per local hour with the P10–P90 band — shopping-hour peaks", badge: "SIMULATED",
                  legend: [LegendItem(label: "Mean", color: DS.Palette.blue), LegendItem(label: "P10–P90", color: DS.Palette.blue, band: true)]) { _ in
            Chart(d.hourOfDay) { h in
                AreaMark(x: .value("Hour", h.hour), yStart: .value("P10", h.p10Kwh ?? 0), yEnd: .value("P90", h.p90Kwh ?? 0))
                    .foregroundStyle(DS.Palette.blue.opacity(0.18))
                LineMark(x: .value("Hour", h.hour), y: .value("Mean kWh", h.meanKwh ?? 0))
                    .foregroundStyle(DS.Palette.blue)
                    .interpolationMethod(.monotone)
            }
            .chartXScale(domain: 0...23)
            .chartXAxisLabel("Local hour (UAE)")
            .chartYAxisLabel("kWh")
        }
    }

    private func weekdays(_ d: MallDemand) -> some View {
        ChartCard(title: "By weekday", subtitle: "Mean daily kWh (complete days only)", badge: "SIMULATED") { _ in
            Chart(d.weekday) { w in
                BarMark(x: .value("Day", w.label), y: .value("kWh", w.meanDailyKwh ?? 0))
                    .foregroundStyle(w.weekday >= 4 ? DS.Palette.violet : DS.Palette.teal)
                    .cornerRadius(4)
            }
            .chartYAxisLabel("kWh per day")
        }
    }
}

// MARK: Chargers & sessions

struct MallChargersSection: View {
    @EnvironmentObject private var mall: MallStore
    let wide: Bool

    var body: some View {
        if let f = mall.finance.value {
            comparison(f.perChargerLastThirtyDays)
        }
        if let s = mall.sessions.value {
            sessionStats(s)
            AdaptiveColumns(wide: wide) {
                histogram("Energy per session", s.energyHistogram ?? [], unit: "kWh", color: DS.Palette.teal)
            } secondary: {
                histogram("Plugged-in time", s.connectedMinutesHistogram ?? [], unit: "min", color: DS.Palette.violet)
            }
        } else {
            PanelState(loading: mall.sessions.errorMessage == nil, error: mall.sessions.errorMessage, title: "Sessions unavailable",
                       retry: { Task { await mall.refreshAnalytics() } })
        }
        if let list = mall.recentSessions.value?.sessions, !list.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Latest sessions", subtitle: "Arrival → charging → departure; grey = waiting, teal = charging, violet = idle while plugged in", symbol: "list.bullet.rectangle")
                ForEach(list.prefix(15)) { s in
                    HStack(alignment: .top, spacing: DS.Spacing.s) {
                        Text(s.chargerId).font(.caption.weight(.bold)).foregroundStyle(DS.Palette.teal).frame(width: 64, alignment: .leading)
                        MallSessionRow(session: s)
                    }
                    if s.id != list.prefix(15).last?.id { Divider() }
                }
            }
            .dsCard()
        }
    }

    private func comparison(_ rows: [MallChargerFinance]) -> some View {
        ChartCard(title: "Charger comparison (last 30 days)", subtitle: "Energy sold per charger · labels show sessions and plugged-in share", badge: "SIMULATED",
                  legend: [LegendItem(label: "AC 22 kW", color: DS.Palette.teal), LegendItem(label: "DC Fast 60 kW", color: DS.Palette.violet)]) { _ in
            Chart(rows) { r in
                BarMark(x: .value("kWh", r.energySoldKwh ?? 0), y: .value("Charger", r.chargerId))
                    .foregroundStyle(r.typeLabel == "AC" ? DS.Palette.teal : DS.Palette.violet)
                    .cornerRadius(4)
                    .annotation(position: .trailing) {
                        Text("\(r.sessions) sessions · \(OpsFmt.pct(r.utilization?.timeOccupancy))")
                            .font(.caption2.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                    }
            }
            .chartXAxisLabel("kWh sold")
        }
    }

    private func sessionStats(_ s: MallSessionAnalytics) -> some View {
        let ac = s.byKind?["AC"]
        let dc = s.byKind?["DC"]
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Sessions (last \(s.windowDays) days)", subtitle: "\(s.arrivals) arriving drivers · \(s.completedOrEnded) finished sessions", symbol: "car.2")
            KPIGrid(minWidth: 170) {
                KPICard(title: "AC sessions", value: ac.map { "\($0.sessions)" } ?? "—", symbol: "powerplug.fill", tint: DS.Palette.teal,
                        caption: "Avg \(OpsFmt.kwh(ac?.avgKwh)) kWh · \(OpsFmt.kwh(ac?.avgPowerKw)) kW · \(MallFmt.minutes(ac?.avgConnectedMinutes)) plugged in")
                KPICard(title: "DC sessions", value: dc.map { "\($0.sessions)" } ?? "—", symbol: "bolt.fill", tint: DS.Palette.violet,
                        caption: "Avg \(OpsFmt.kwh(dc?.avgKwh)) kWh · \(OpsFmt.kwh(dc?.avgPowerKw)) kW · \(MallFmt.minutes(dc?.avgConnectedMinutes)) plugged in")
                KPICard(title: "Lost demand", value: OpsFmt.pct(s.unserved?.shareOfArrivals), symbol: "person.fill.xmark", tint: DS.Palette.red,
                        caption: "\(s.unserved?.count ?? 0) drivers · \(OpsFmt.kwh(s.unserved?.requestedKwh, digits: 0)) kWh wanted · AC \(s.unserved?.byKind?["AC"] ?? 0) / DC \(s.unserved?.byKind?["DC"] ?? 0)")
                KPICard(title: "Idle while plugged in", value: OpsFmt.pct(s.idleShare), symbol: "hourglass", tint: DS.Palette.amber,
                        caption: "Share of plugged-in time with no charging")
                KPICard(title: "Drivers who queued", value: OpsFmt.pct(s.queueWait?.shareWaited), symbol: "person.3.sequence.fill", tint: DS.Palette.blue,
                        caption: "P90 wait \(MallFmt.minutes(s.queueWait?.p90Minutes))")
                KPICard(title: "Interrupted", value: "\(s.statusCounts?["INTERRUPTED"] ?? 0)", symbol: "exclamationmark.triangle.fill", tint: DS.Palette.amber,
                        caption: "By simulated faults or maintenance")
            }
        }
    }

    private func histogram(_ title: String, _ bins: [MallHistBin], unit: String, color: Color) -> some View {
        ChartCard(title: title, subtitle: "Number of sessions per \(unit) range", badge: "SIMULATED") { _ in
            Chart(bins) { b in
                BarMark(x: .value("Range", b.to.map { "\(Int(b.from))–\(Int($0))" } ?? "\(Int(b.from))+"), y: .value("Sessions", b.count))
                    .foregroundStyle(color)
                    .cornerRadius(3)
            }
            .chartXAxisLabel(unit)
            .chartYAxisLabel("Sessions")
        }
    }
}

// MARK: Finance

struct MallFinanceSection: View {
    @EnvironmentObject private var mall: MallStore
    let wide: Bool
    let onEdit: () -> Void

    private struct Pt: Identifiable { let id: String; let date: Date; let series: String; let aed: Double }

    var body: some View {
        if let f = mall.finance.value {
            totals(f.totals)
            Picker("Period", selection: $mall.financePeriod) {
                Text("Daily").tag("day")
                Text("Weekly").tag("week")
                Text("Monthly").tag("month")
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 360)
            trend(f)
            AdaptiveColumns(wide: wide) {
                perCharger(f.perChargerLastThirtyDays)
            } secondary: {
                definitions(f)
            }
        } else {
            PanelState(loading: mall.finance.errorMessage == nil, error: mall.finance.errorMessage, title: "Finance unavailable",
                       retry: { Task { await mall.refreshFinance() } })
        }
    }

    private func totals(_ t: MallFinanceTotals) -> some View {
        KPIGrid(minWidth: 200) {
            moneyCard("Today", t.today, symbol: "sun.max.fill")
            moneyCard("Last 7 days", t.lastSevenDays, symbol: "calendar")
            moneyCard("Last 30 days", t.lastThirtyDays, symbol: "calendar.badge.clock")
            moneyCard("Month to date", t.monthToDate, symbol: "calendar.circle")
        }
    }

    private func moneyCard(_ title: String, _ m: MallMoney?, symbol: String) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack(spacing: DS.Spacing.xs) {
                IconChip(symbol: symbol, tint: DS.Palette.emerald, size: 28)
                Text(title).font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            }
            ValueWithUnit(value: MallFmt.aed(m?.revenueAed), unit: "revenue", font: DS.Typography.kpiSmall)
            KeyValueRow(label: "Electricity cost", value: MallFmt.aed(m?.electricityCostAed))
            KeyValueRow(label: "Gross margin (not profit)", value: "\(MallFmt.aed(m?.grossMarginAed)) · \(OpsFmt.pct(m?.grossMarginPct))")
            if let op = m?.operatingResultAed { KeyValueRow(label: "Operating result (configured costs)", value: MallFmt.aed(op)) }
            Text("\(m?.sessions ?? 0) sessions · \(OpsFmt.kwh(m?.energySoldKwh, digits: 0)) kWh sold · \(MallFmt.aed(m?.avgRevenuePerSessionAed)) per session")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private func trend(_ f: MallFinance) -> some View {
        let pts: [Pt] = f.buckets.suffix(f.period == "day" ? 45 : 26).flatMap { b -> [Pt] in
            guard let d = DateParser.parse(b.start) else { return [] }
            return [Pt(id: b.start + "r", date: d, series: "Revenue", aed: b.revenueAed ?? 0),
                    Pt(id: b.start + "c", date: d, series: "Electricity cost", aed: b.electricityCostAed ?? 0)]
        }
        let unit: Calendar.Component = f.period == "day" ? .day : (f.period == "week" ? .weekOfYear : .month)
        return ChartCard(title: "Revenue and electricity cost", subtitle: "Per \(f.period) · sessions counted when they end · gross margin = the gap between the bars",
                         badge: "EXAMPLE PRICES",
                         legend: [LegendItem(label: "Revenue", color: DS.Palette.emerald), LegendItem(label: "Electricity cost", color: DS.Palette.amber)]) { _ in
            Chart(pts) { p in
                BarMark(x: .value("Period", p.date, unit: unit), y: .value("AED", p.aed))
                    .foregroundStyle(by: .value("Series", p.series))
                    .position(by: .value("Series", p.series))
                    .cornerRadius(2)
            }
            .chartForegroundStyleScale(["Revenue": DS.Palette.emerald, "Electricity cost": DS.Palette.amber])
            .chartLegend(.hidden)
            .chartYAxisLabel("AED")
        }
    }

    private func perCharger(_ rows: [MallChargerFinance]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Revenue per charger (30 days)", symbol: "ev.charger")
            ForEach(rows) { r in
                HStack {
                    Text(r.chargerId).font(.callout.weight(.semibold)).frame(width: 80, alignment: .leading)
                    Text(r.typeLabel).font(.caption).foregroundStyle(DS.Palette.inkSecondary).frame(width: 60, alignment: .leading)
                    Spacer()
                    VStack(alignment: .trailing, spacing: 0) {
                        Text(MallFmt.aed(r.revenueAed)).font(.callout.monospacedDigit())
                        Text("margin \(MallFmt.aed(r.grossMarginAed)) · \(r.sessions) sessions").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                }
                .frame(minHeight: 36)
            }
        }
        .dsCard()
    }

    private func definitions(_ f: MallFinance) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Prices and definitions", subtitle: f.evidence, symbol: "info.circle")
            KeyValueRow(label: "Customer price", value: "AED \(Fmt.number(f.prices.customerPriceAedPerKwh, digits: 2))/kWh")
            KeyValueRow(label: "Purchase tariff", value: "AED \(Fmt.number(f.prices.purchaseTariffAedPerKwh, digits: 2))/kWh")
            KeyValueRow(label: "Session fee", value: (f.prices.sessionFeeAed ?? 0) > 0 ? MallFmt.aed(f.prices.sessionFeeAed) : "None")
            KeyValueRow(label: "Demand charge", value: f.prices.demandChargeAedPerKwMonth.map { "AED \(Fmt.number($0, digits: 2))/kW-month" } ?? "Not configured")
            KeyValueRow(label: "O&M", value: f.prices.omCostAedPerChargerMonth.map { "AED \(OpsFmt.aed($0))/charger-month" } ?? "Not configured")
            Button(action: onEdit) { Label("Edit example prices & costs", systemImage: "pencil") }
                .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
            TechnicalDetails(title: "How revenue, cost and margin are calculated") {
                BulletList(items: [f.definitions.revenue, f.definitions.electricityCost, f.definitions.grossMargin,
                                   f.definitions.operatingResult, f.definitions.recognition])
            }
        }
        .dsCard()
    }
}

// MARK: Planning

struct MallPlanningSection: View {
    @EnvironmentObject private var mall: MallStore
    let wide: Bool
    let onWhy: () -> Void

    var body: some View {
        if let c = mall.capacity.value { capacity(c) }
        switch mall.expansion {
        case .loaded(let e): expansion(e)
        case .failed(let m): PanelState(loading: false, error: m, title: "Expansion scenarios unavailable", retry: { Task { await mall.refreshExpansion() } })
        default: LoadingCard(message: "Replaying 14 simulated days for 6, 8 and 10 chargers…").task { await mall.refreshExpansion() }
        }
        OutlookSectionView()
    }

    private struct ConcPt: Identifiable { let n: Int; let hours: Int; var id: Int { n } }

    private func capacity(_ c: MallCapacity) -> some View {
        let conc = (c.maxConcurrencyHours ?? [:]).compactMap { k, v in Int(k).map { ConcPt(n: $0, hours: v) } }.sorted { $0.n < $1.n }
        return AdaptiveColumns(wide: wide) {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Capacity (last \(c.windowDays) days)", subtitle: "Shared 150 kW limit (illustrative)", symbol: "bolt.trianglebadge.exclamationmark")
                HStack(spacing: DS.Spacing.l) {
                    MetricTile(label: "Hours ≥ 90 % of limit", value: "\(c.hoursAtOrAboveNinetyPct ?? 0)")
                    MetricTile(label: "Hours limit binding", value: "\(c.hoursLimitBinding ?? 0)")
                    MetricTile(label: "Curtailed energy", value: OpsFmt.kwh(c.curtailedKwh), unit: "kWh")
                }
                TechnicalDetails { BulletList(items: c.notes ?? []) }
            }
            .dsCard()
        } secondary: {
            ChartCard(title: "Simultaneous charging", subtitle: "Hours by the most sessions charging at once", badge: "SIMULATED") { _ in
                Chart(conc) { p in
                    BarMark(x: .value("Sessions charging", "\(p.n)"), y: .value("Hours", p.hours))
                        .foregroundStyle(p.n >= 5 ? DS.Palette.amber : DS.Palette.cyan)
                        .cornerRadius(3)
                }
                .chartXAxisLabel("Sessions charging at the same time")
                .chartYAxisLabel("Hours")
            }
        }
    }

    @ViewBuilder private func expansion(_ e: MallExpansion) -> some View {
        let d = e.decision
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Expansion: 6 → 8 → 10 chargers", subtitle: e.label, symbol: "plus.square.on.square")
                StatusBadge(text: OpsFmt.decisionLabel(d.action) + " · " + (d.label ?? "CONDITIONAL"), tone: OpsFmt.decisionTone(d.action))
            }
            if let s = d.summary { Text(s).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true) }
            if let t = d.trigger?.text { Text(t).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            Button(action: onWhy) { Label("Why this decision?", systemImage: "questionmark.bubble") }
                .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
            if let cands = e.candidates { scenarioTable(cands, growth: e.growthMultipliers ?? [1.0, 1.25, 1.5]) }
            TechnicalDetails(title: "Method, assumptions and limits") {
                if let w = e.window { Text("\(w.days)-day window ending \(MallFmt.dayTime(w.end)) (+\(w.warmupDays ?? 1) warm-up day). \(w.method ?? "")") }
                BulletList(items: (e.notes ?? []) + (d.flags ?? []).map { "Flag: \($0.replacingOccurrences(of: "_", with: " "))" })
            }
        }
        .dsCard()
    }

    private func scenarioTable(_ cands: [MallCandidate], growth: [Double]) -> some View {
        ScrollView(.horizontal, showsIndicators: true) {
            Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                GridRow {
                    Text("Option").font(.caption.weight(.semibold))
                    Text("Annual cost").font(.caption.weight(.semibold))
                    ForEach(growth, id: \.self) { g in
                        Text("Demand ×\(String(format: "%.2f", g))").font(.caption.weight(.semibold))
                    }
                }
                .foregroundStyle(DS.Palette.inkTertiary)
                ForEach(cands) { c in
                    GridRow {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(c.label).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                            Text(c.key).font(.caption2.monospaced()).foregroundStyle(DS.Palette.inkTertiary)
                        }
                        Text(c.key == "C0" ? "—" : MallFmt.aed(c.cost?.totalAedPerYear)).font(.caption.monospacedDigit())
                        ForEach(c.byGrowth) { r in
                            VStack(alignment: .leading, spacing: 1) {
                                Text("Lost \(OpsFmt.pct(r.lostShare)) · \(r.hoursLimitBinding ?? 0) h at limit").font(.caption2.monospacedDigit())
                                if c.key != "C0" {
                                    Text("Net \(MallFmt.aed(r.incrementalNetBenefitAedPerYear))/yr")
                                        .font(.caption2.weight(.semibold).monospacedDigit())
                                        .foregroundStyle((r.incrementalNetBenefitAedPerYear ?? 0) > 0 ? DS.Palette.emerald : DS.Palette.red)
                                }
                            }
                        }
                    }
                }
            }
            .padding(.vertical, DS.Spacing.xs)
        }
    }
}

// MARK: - Mall alerts centre

struct MallAlertsView: View {
    @EnvironmentObject private var mall: MallStore
    @State private var category = "ALL"
    @State private var status = "ACTIVE"

    private let categories: [(String, String, String)] = [("ALL", "All", "square.grid.2x2"), ("OPERATIONAL", "Operational", "ev.charger"),
                                                          ("SECURITY", "Security", "lock.shield"), ("DATA_QUALITY", "Data quality", "waveform.badge.exclamationmark"),
                                                          ("PLANNING", "Planning", "map")]

    var body: some View {
        ScreenScaffold(title: "Alerts", subtitle: "What needs attention, why, and what to do", content: { wide in
            MallSimulatedBanner(compact: true)
            if let list = mall.alerts.value {
                summary(list)
                GroupTabBar(tabs: categories.map { GroupTab(id: $0.0, title: $0.1 + count(list, $0.0), symbol: $0.2) }, selection: $category)
                Picker("Status", selection: $status) {
                    Text("Active").tag("ACTIVE")
                    Text("Recent (resolved)").tag("RESOLVED")
                    Text("Test events").tag("TEST")
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 480)
                let items = list.alerts.filter { (category == "ALL" || $0.category == category) && $0.status == status }
                if items.isEmpty {
                    EmptyStateView(symbol: status == "ACTIVE" ? "checkmark.shield" : "tray", title: status == "ACTIVE" ? "Nothing needs attention" : "No events",
                                   message: list.statuses?[status] ?? "", tone: status == "ACTIVE" ? .healthy : .neutral)
                        .dsCard()
                } else {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 420 : 300), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                        ForEach(items) { MallAlertCard(alert: $0, categoryText: list.categories?[$0.category]) }
                    }
                }
            } else {
                PanelState(loading: mall.alerts.errorMessage == nil, error: mall.alerts.errorMessage, title: "Alerts unavailable",
                           retry: { Task { await mall.refreshLive() } })
            }
        }, onRefresh: { await mall.refreshLive() })
    }

    private func count(_ list: MallAlertList, _ cat: String) -> String {
        let n = list.alerts.filter { (cat == "ALL" || $0.category == cat) && $0.status == "ACTIVE" }.count
        return n > 0 ? " · \(n)" : ""
    }

    private func summary(_ list: MallAlertList) -> some View {
        let active = list.alerts.filter { $0.status == "ACTIVE" }
        return KPIGrid(minWidth: 170) {
            KPICard(title: "Active", value: "\(active.count)", symbol: "bell.badge.fill", tint: active.isEmpty ? DS.Palette.emerald : DS.Palette.amber)
            KPICard(title: "Critical", value: "\(active.filter { $0.severity == "CRITICAL" }.count)", symbol: "xmark.octagon.fill", tint: DS.Palette.red)
            KPICard(title: "Recent (resolved)", value: "\(list.alerts.filter { $0.status == "RESOLVED" }.count)", symbol: "clock.arrow.circlepath", tint: DS.Palette.gray)
            KPICard(title: "Test events", value: "\(list.alerts.filter { $0.status == "TEST" }.count)", symbol: "testtube.2", tint: DS.Palette.violet,
                    caption: "Injected by acceptance tests — not real incidents")
        }
    }
}

struct MallAlertCard: View {
    let alert: MallAlert
    var categoryText: String? = nil

    var body: some View {
        let tone = MallFmt.severityTone(alert.severity)
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                Image(systemName: tone.symbol).font(.title3).foregroundStyle(tone.color)
                VStack(alignment: .leading, spacing: 2) {
                    Text(alert.title).font(.headline).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                    Text("\(alert.category.replacingOccurrences(of: "_", with: " ").capitalized)\(alert.chargerId.map { " · \($0)" } ?? "") · \(MallFmt.dayTime(alert.at))")
                        .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
                Spacer(minLength: 0)
                StatusBadge(text: alert.severity, tone: tone)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("What it means").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                Text(alert.explanation).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: 4) {
                Label("Recommended action", systemImage: "arrow.turn.down.right").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.teal)
                Text(alert.action).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            }
            .dsInset()
            HStack {
                StatusBadge(text: alert.status == "TEST" ? "TEST EVENT" : alert.status, tone: alert.status == "ACTIVE" ? .warning : (alert.status == "TEST" ? .info : .neutral))
                StatusBadge(text: alert.dataKind ?? "SIMULATED", tone: .neutral)
                Spacer()
            }
        }
        .dsCard()
        .overlay(alignment: .leading) { RoundedRectangle(cornerRadius: 2).fill(tone.color).frame(width: 3).padding(.vertical, DS.Spacing.m) }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Settings (example prices, costs, limit, emissions)

struct MallSettingsSection: View {
    @EnvironmentObject private var mall: MallStore
    @State private var draft: MallSettingsValues?
    @State private var saved = false

    var body: some View {
        Section {
            if let d = Binding($draft) {
                number("Customer price (AED/kWh)", d.customerPriceAedPerKwh)
                number("Purchase tariff (AED/kWh)", d.purchaseTariffAedPerKwh)
                number("Session fee (AED)", d.sessionFeeAed)
                optional("Demand charge (AED/kW-month)", d.demandChargeAedPerKwMonth)
                optional("O&M (AED/charger-month)", d.omCostAedPerChargerMonth)
                optional("Other fixed costs (AED/month)", d.otherFixedCostAedPerMonth)
                number("Shared site limit (kW)", d.siteLimitKw)
                number("Emissions factor (kg CO₂e/kWh)", d.emissionFactorKgPerKwh)
                Button {
                    Task { if let v = draft { saved = await mall.saveSettings(v) } }
                } label: {
                    HStack { Text("Save new version"); Spacer(); if mall.busy { ProgressView() } else if saved { Image(systemName: "checkmark") } }
                }
                if let e = mall.actionError { Text(e).font(.caption).foregroundStyle(DS.Palette.red) }
            } else if let e = mall.settings.errorMessage {
                Text(e).font(.caption).foregroundStyle(DS.Palette.red)
            } else {
                ProgressView()
            }
        } header: {
            Text("Mall · prices, costs & emissions (example values)")
        } footer: {
            Text("All values are fictional examples for the simulated mall. Each save creates a new version; sessions keep the price they were billed at. Demand charges and operating costs apply only when entered. The emissions factor is a hypothetical assumption.")
        }
        .task {
            if mall.settings.value == nil { await mall.refreshSettings() }
            draft = mall.settings.value?.values
        }
        .onChange(of: mall.settings.value?.version) { _, _ in draft = mall.settings.value?.values }
    }

    private func number(_ label: String, _ value: Binding<Double>) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField(label, value: value, format: .number)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: 120)
        }
    }

    private func optional(_ label: String, _ value: Binding<Double?>) -> some View {
        HStack {
            Toggle(label, isOn: Binding(get: { value.wrappedValue != nil }, set: { value.wrappedValue = $0 ? (value.wrappedValue ?? 0) : nil }))
            if value.wrappedValue != nil {
                TextField(label, value: Binding(get: { value.wrappedValue ?? 0 }, set: { value.wrappedValue = $0 }), format: .number)
                    .keyboardType(.decimalPad)
                    .multilineTextAlignment(.trailing)
                    .frame(maxWidth: 100)
            }
        }
    }
}
