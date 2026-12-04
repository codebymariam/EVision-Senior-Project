import Charts
import SwiftUI

// MARK: - v19.2 operator explanations: "Why this forecast?", "Why this decision?" and Estimated CO₂e categories.
// Plain language first; technical details in a collapsible section. Only evidence the backend derives is shown:
// no SHAP values, no per-forecast feature contributions, no causal claims.

private let xZone = TimeDisplay.simulatorZone

private struct XSection<Content: View>: View {
    let title: String
    let symbol: String
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Label(title, systemImage: symbol).font(DS.Typography.section)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .dsCard()
    }
}

private struct Bullets: View {
    let items: [String]
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(items, id: \.self) { t in
                HStack(alignment: .top, spacing: 6) {
                    Text("•").foregroundStyle(DS.Palette.inkTertiary)
                    Text(t).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

func evidenceTone(_ level: String) -> StatusTone {
    switch level {
    case "ADEQUATE": return .healthy
    case "LIMITED": return .warning
    default: return .critical
    }
}

// MARK: Why this forecast? (virtual site)

struct WhyForecastTarget: Identifiable, Hashable {
    let horizon: Int
    var forecastId: Int? = nil
    var id: String { "\(horizon)-\(forecastId ?? -1)" }
}

struct WhyForecastSheet: View {
    @EnvironmentObject private var site: SiteStore
    @Environment(\.dismiss) private var dismiss
    let target: WhyForecastTarget
    /// v20.0: another workspace (the Mall) supplies its own loader; nil = the virtual site.
    var loader: ((WhyForecastTarget) async -> LoadState<ForecastExplanation>)? = nil
    var badgeText: String? = nil
    @State private var state: LoadState<ForecastExplanation> = .loading
    @State private var showTechnical = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                switch state {
                case .loaded(let x) where x.available:
                    content(x)
                case .loaded(let x):
                    EmptyStateView(symbol: "questionmark.circle", title: "No explanation available", message: x.reason ?? "")
                case .failed(let m):
                    EmptyStateView(symbol: "wifi.exclamationmark", title: "Explanation unavailable", message: m, tone: .critical)
                default:
                    LoadingCard(message: "Collecting the evidence for this forecast…")
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle("Why this forecast?")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task(id: target) {
            state = .loading
            if let loader {
                state = await loader(target)
            } else {
                state = await site.explainForecast(horizon: target.horizon, forecastId: target.forecastId)
            }
        }
    }

    @ViewBuilder private func content(_ x: ForecastExplanation) -> some View {
        HStack(spacing: DS.Spacing.xs) {
            if let badgeText { StatusBadge(text: badgeText, tone: .warning, symbol: "cpu") } else { SimulatedSiteBadge() }
            if let e = x.evidence { StatusBadge(text: "EVIDENCE: \(e.level)", tone: evidenceTone(e.level), symbol: "checkmark.seal") }
            Spacer()
        }
        XSection(title: "In short", symbol: "text.bubble") { Bullets(items: x.plainSummary ?? []) }
        if let f = x.forecast { forecastSection(f) }
        if let p = x.performance { performanceSection(p) }
        if let c = x.change { changeSection(c) }
        if let i = x.inputs { inputsSection(i, data: x.data) }
        if let c = x.contributions { contributionsSection(c) }
        if let imp = x.importance { importanceSection(imp) }
        if let e = x.evidence {
            XSection(title: "Is the evidence sufficient?", symbol: "checkmark.seal") {
                StatusBadge(text: e.level, tone: evidenceTone(e.level))
                Bullets(items: e.reasons)
                Text(e.rule).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        DisclosureGroup(isExpanded: $showTechnical) { technical(x) } label: {
            Label("Technical details (for researchers)", systemImage: "wrench.and.screwdriver").font(DS.Typography.meta.weight(.semibold))
        }
        .padding(DS.Spacing.s)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func forecastSection(_ f: XFForecast) -> some View {
        XSection(title: "The forecast", symbol: "chart.line.uptrend.xyaxis") {
            HStack(spacing: DS.Spacing.s) {
                MetricTile(label: "Expected (P50)", value: OpsFmt.kwh(f.p50Kwh, digits: 2), unit: "kWh")
                MetricTile(label: "Likely range (80 %)", value: "\(OpsFmt.kwh(f.lowerKwh, digits: 2))–\(OpsFmt.kwh(f.upperKwh, digits: 2))", unit: "kWh")
                MetricTile(label: "Horizon", value: "+\(f.horizonHours) h", caption: "one target hour")
            }
            KeyValueRow(label: "Target hour", value: "Hour ending \(TimeDisplay.format(f.targetHourEnd, zone: xZone, style: .dayTime))")
            KeyValueRow(label: "Issued after the reading of", value: TimeDisplay.format(f.origin, zone: xZone, style: .dayTime))
            KeyValueRow(label: "Generated (computer time)", value: TimeDisplay.format(f.issuedAt, zone: xZone, style: .dateTime))
            Text(f.unit + ". " + f.intervalKind + ".").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
    }

    private func performanceSection(_ p: XFPerformance) -> some View {
        XSection(title: "Recent accuracy at +\(p.horizonHours) h (last 14 simulated days)", symbol: "target") {
            if p.recent.n == 0 {
                Text("No scored forecasts yet at this horizon.").font(.callout).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                HStack(spacing: DS.Spacing.s) {
                    MetricTile(label: "Average error (MAE)", value: OpsFmt.kwh(p.recent.maeKwh, digits: 2), unit: "kWh", caption: "\(p.recent.n) scored hours")
                    MetricTile(label: "Inside the 80 % range", value: OpsFmt.pct(p.recent.coverage80), caption: "target 80 %")
                    MetricTile(label: "Same hour yesterday (baseline)", value: OpsFmt.kwh(p.recent.seasonal24MaeKwh, digits: 2), unit: "kWh", caption: "MAE of the simple baseline")
                }
            }
            if let a = p.trust.action {
                KeyValueRow(label: "Adapted trust rule", value: a)
                if let r = p.trust.reason { Text(r).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            }
        }
    }

    private func changeSection(_ c: XFChange) -> some View {
        XSection(title: "How it changed after new readings", symbol: "arrow.triangle.2.circlepath") {
            Text(c.summary ?? "").font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
            if let p = c.previous, let d = c.changeKwh {
                HStack(spacing: DS.Spacing.s) {
                    MetricTile(label: "Earlier (+\(p.horizonHours) h)", value: OpsFmt.kwh(p.p50Kwh, digits: 2), unit: "kWh",
                               caption: "after the \(TimeDisplay.format(p.origin, zone: xZone, style: .time)) reading")
                    MetricTile(label: "Change", value: String(format: "%+.2f", d), unit: "kWh",
                               caption: c.intervalWidthChangeKwh.map { String(format: "range width %+.2f kWh", $0) })
                    MetricTile(label: "New readings used", value: "\(c.newReadingsCount ?? 0)",
                               caption: (c.missingInBetween ?? 0) > 0 ? "\(counted(c.missingInBetween ?? 0, "hour")) missing" : "none missing")
                }
                if let rs = c.newReadings, !rs.isEmpty {
                    Text(rs.suffix(8).map { r in "\(TimeDisplay.format(r.t, zone: xZone, style: .time)) " + (r.kwh.map { OpsFmt.kwh($0, digits: 2) } ?? "missing") }.joined(separator: " · "))
                        .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            if let l = c.limits { Text(l).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
    }

    private func inputsSection(_ i: XFInputs, data: XFData?) -> some View {
        XSection(title: "What information the model uses", symbol: "list.bullet.rectangle") {
            Bullets(items: i.whatTheModelUses)
            Divider()
            Text("Observed values around this forecast (for orientation):").font(.caption.weight(.semibold))
            ForEach(i.contextValues) { v in
                KeyValueRow(label: v.label, value: v.kwh.map { "\(OpsFmt.kwh($0, digits: 2)) kWh" } ?? "missing")
            }
            if let w = data?.inputWindow {
                KeyValueRow(label: "Missing hours in the 168-hour input window", value: "\(w.missingHours) (longest gap \(w.longestGapHours) h)")
                Text(w.missingRule).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            Text(i.contextNote).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private func contributionsSection(_ c: XFContributions) -> some View {
        XSection(title: "What pushed this forecast up or down", symbol: "arrow.up.arrow.down") {
            if c.available, let groups = c.groups {
                Text("Starting from the model's average forecast of \(OpsFmt.kwh(c.averageP50Kwh, digits: 2)) kWh (\(c.heldOutHours ?? 0) held-out simulated hours), each kind of input moved this forecast by:")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                Chart(groups) { g in
                    BarMark(x: .value("Contribution (kWh)", g.contributionKwh), y: .value("Input group", g.label))
                        .foregroundStyle(g.contributionKwh >= 0 ? DS.Palette.teal : DS.Palette.amber)
                    RuleMark(x: .value("No effect", 0)).foregroundStyle(DS.Palette.inkTertiary)
                }
                .chartXAxisLabel("Change to this forecast (kWh): right = up, left = down")
                .frame(height: CGFloat(44 * groups.count + 30))
                KeyValueRow(label: "Average forecast + contributions = this forecast",
                            value: "\(OpsFmt.kwh(c.averageP50Kwh, digits: 2)) \(String(format: "%+.2f", groups.reduce(0) { $0 + $1.contributionKwh })) = \(OpsFmt.kwh(c.modelP50Kwh, digits: 2)) kWh")
                if let note = c.note { Text(note).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
                Text(c.interpretation ?? "").font(.caption).foregroundStyle(DS.Palette.amber).fixedSize(horizontal: false, vertical: true)
                Text(c.method ?? "").font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            } else {
                Text("The breakdown of this forecast is not available: \(c.reason ?? "unknown reason").")
                    .font(.callout).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder private func importanceSection(_ imp: XFImportance) -> some View {
        XSection(title: "What this model relies on (in general)", symbol: "chart.bar.xaxis") {
            if imp.available, let groups = imp.groups {
                Text("How much larger the average error becomes when one kind of input is scrambled (\(imp.heldOutHours ?? 0) held-out simulated hours, baseline error \(OpsFmt.kwh(imp.baselineMaeKwh, digits: 2)) kWh):")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                Chart(groups) { g in
                    BarMark(x: .value("Error increase (kWh)", max(0, g.maeIncreaseKwh)), y: .value("Input group", g.label))
                        .foregroundStyle(DS.Palette.blue)
                }
                .chartXAxisLabel("Increase in average error (kWh)")
                .frame(height: CGFloat(44 * groups.count + 30))
                Text(imp.interpretation ?? "").font(.caption).foregroundStyle(DS.Palette.amber).fixedSize(horizontal: false, vertical: true)
                Text(imp.method ?? "").font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            } else {
                Text("Model-level importance is not available for this forecast: \(imp.reason ?? "unknown reason").")
                    .font(.callout).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                Text("The evidence above (inputs, accuracy, change) is still valid.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
    }

    @ViewBuilder private func technical(_ x: ForecastExplanation) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            if let m = x.model {
                KeyValueRow(label: "Model", value: m.label ?? m.name ?? "—")
                KeyValueRow(label: "Version · run", value: "\(m.version ?? "—") · \(m.runId ?? "—")", mono: true)
                KeyValueRow(label: "Trained on readings up to", value: TimeDisplay.format(m.trainingOrigin, zone: xZone, style: .dayTime))
                Text(m.method).font(.caption).fixedSize(horizontal: false, vertical: true)
                if let u = m.updatePolicy { Text("\(u.reforecast) \(u.retraining) \(u.preservation)").font(.caption).fixedSize(horizontal: false, vertical: true) }
            }
            if let d = x.data {
                KeyValueRow(label: "Dataset", value: d.dataset)
                KeyValueRow(label: "History from", value: TimeDisplay.format(d.historyStart, zone: xZone, style: .dateTime))
                KeyValueRow(label: "Input window", value: "\(TimeDisplay.format(d.inputWindow.from, zone: xZone, style: .dayTime)) – \(TimeDisplay.format(d.inputWindow.to, zone: xZone, style: .dayTime))")
            }
            if let f = x.forecast {
                KeyValueRow(label: "Raw P10 / P50 / P90", value: "\(OpsFmt.kwh(f.p10Kwh, digits: 3)) / \(OpsFmt.kwh(f.p50Kwh, digits: 3)) / \(OpsFmt.kwh(f.p90Kwh, digits: 3)) kWh", mono: true)
                KeyValueRow(label: "Forecast id", value: "\(f.forecastId)", mono: true)
            }
            if let c = x.contributions, c.available, let g = c.groups {
                ForEach(g) { KeyValueRow(label: "Shapley · \($0.label)", value: String(format: "%+.4f kWh", $0.contributionKwh), mono: true) }
                if let n = c.notProvided { Text(n).font(.caption2) }
            }
            if let imp = x.importance, imp.available, let g = imp.groups {
                ForEach(g) { KeyValueRow(label: $0.label, value: String(format: "+%.3f ± %.3f kWh", $0.maeIncreaseKwh, $0.maeIncreaseSdKwh), mono: true) }
                if let n = imp.notProvided { Text(n).font(.caption2) }
            }
            if let np = x.notProvided { Text("Not provided: " + np.joined(separator: " · ")).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
        }
        .padding(.top, DS.Spacing.xs)
    }
}

// MARK: Why this decision?

enum WhyDecisionSource: Identifiable, Hashable {
    case current            // site: short-term + saved outlook; KU: saved outlook
    case scenario(String)   // one saved outlook scenario
    var id: String {
        switch self {
        case .current: return "current"
        case .scenario(let s): return "scenario-\(s)"
        }
    }
}

struct WhyDecisionSheet: View {
    @EnvironmentObject private var ops: OperationsStore
    @Environment(\.dismiss) private var dismiss
    let source: WhyDecisionSource
    @State private var all: LoadState<DecisionExplanations> = .loading
    @State private var single: LoadState<DecisionExplanation> = .loading

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                switch source {
                case .current: currentBody
                case .scenario: scenarioBody
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle("Why this decision?")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task(id: source) {
            switch source {
            case .current: all = await ops.explainDecision()
            case .scenario(let id): single = await ops.explainScenario(id)
            }
        }
    }

    @ViewBuilder private var currentBody: some View {
        switch all {
        case .loaded(let x):
            if let s = x.shortTerm {
                Text("Short-term status (next hours)").font(DS.Typography.section)
                DecisionExplanationView(exp: s)
            } else if let n = x.shortTermNote {
                WarningBanner(tone: .info, title: "No short-term (hourly) status", message: n)
            }
            Text("Long-term planning (EV growth outlook)").font(DS.Typography.section).padding(.top, DS.Spacing.s)
            DecisionExplanationView(exp: x.outlook)
        case .failed(let m):
            EmptyStateView(symbol: "wifi.exclamationmark", title: "Explanation unavailable", message: m, tone: .critical)
        default:
            LoadingCard(message: "Collecting the evidence for this decision…")
        }
    }

    @ViewBuilder private var scenarioBody: some View {
        switch single {
        case .loaded(let x): DecisionExplanationView(exp: x)
        case .failed(let m): EmptyStateView(symbol: "wifi.exclamationmark", title: "Explanation unavailable", message: m, tone: .critical)
        default: LoadingCard(message: "Collecting the evidence for this decision…")
        }
    }
}

struct DecisionExplanationView: View {
    let exp: DecisionExplanation
    @State private var showDetails = false

    var body: some View {
        if !exp.isAvailable {
            WarningBanner(tone: .info, title: "No decision to explain", message: exp.reason ?? (exp.plainSummary ?? []).joined(separator: " "))
        } else {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                HStack {
                    StatusBadge(text: exp.actionLabel ?? exp.action ?? "—", tone: OpsFmt.decisionTone(exp.action ?? ""))
                    if exp.isExample == true { StatusBadge(text: "EXAMPLE SCENARIO", tone: .warning) }
                    if let n = exp.scenarioName { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary) }
                    Spacer()
                }
                XSection(title: "In short", symbol: "text.bubble") { Bullets(items: (exp.plainSummary ?? []).filter { !$0.isEmpty }) }
                if let d = exp.demandUsed { demand(d) }
                if let c = exp.capacity { capacity(c) }
                if let a = exp.approachesCapacity {
                    XSection(title: "Does demand approach capacity?", symbol: "gauge.with.dots.needle.67percent") {
                        Text(a).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
                    }
                }
                XSection(title: "Assumptions & uncertainty", symbol: "questionmark.diamond") {
                    Bullets(items: (exp.assumptions ?? []) + [exp.uncertainty].compactMap { $0 })
                }
                if let cs = exp.constraints, !cs.isEmpty {
                    XSection(title: "Constraints that affected the result", symbol: "exclamationmark.triangle") { Bullets(items: cs) }
                }
                if let w = exp.why, !w.isEmpty {
                    XSection(title: "Why this result", symbol: "checklist") { Text(w).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true) }
                }
                if let ch = exp.whatWouldChangeIt, !ch.isEmpty {
                    XSection(title: "What would change it", symbol: "arrow.uturn.forward") { Bullets(items: ch) }
                }
                if let s = exp.evidenceStrength {
                    Text(s).font(.caption).foregroundStyle(DS.Palette.amber).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func demand(_ d: XDDemand) -> some View {
        XSection(title: "Demand used", symbol: "bolt") {
            if let t = d.description { Text(t).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            ForEach(d.rows ?? []) { r in
                KeyValueRow(label: "+\(r.horizonHours) h · \(TimeDisplay.format(r.targetHourEnd, zone: xZone, style: .dayTime))",
                            value: "\(OpsFmt.kwh(r.p50Kwh, digits: 2)) kWh (up to \(OpsFmt.kwh(r.upperKwh, digits: 2))) · \(OpsFmt.pct(r.utilizationP50)) of capacity")
            }
            if let b = d.baseline {
                KeyValueRow(label: "Baseline (\(b.status.lowercased()))", value: b.annualKwh.map { "\(OpsFmt.kwh($0)) kWh/year" } ?? "—")
                if let n = b.note { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            }
            if let e = d.endOfHorizonAnnualKwh, let y = d.endYear {
                KeyValueRow(label: "Projected in \(String(y)) (low / baseline / high)",
                            value: "\(OpsFmt.kwh(e.low)) / \(OpsFmt.kwh(e.base)) / \(OpsFmt.kwh(e.high)) kWh")
            }
        }
    }

    private func capacity(_ c: XDCapacity) -> some View {
        XSection(title: "Charging capacity & utilization", symbol: "ev.charger") {
            if let h = c.hourlyCapacityKwh { KeyValueRow(label: "Capacity per hour", value: "\(OpsFmt.kwh(h, digits: 2)) kWh") }
            if let k = c.usableKw ?? c.availableKw { KeyValueRow(label: "Available charging power", value: "\(OpsFmt.kwh(k, digits: 1)) kW") }
            if let p = c.currentPressure { KeyValueRow(label: "Busiest hour today vs capacity", value: OpsFmt.pct(p)) }
            KeyValueRow(label: "Electrical limit", value: c.electricalHeadroomKw.map { "\(OpsFmt.kwh($0)) kW headroom" }
                        ?? ((c.electricalLimitApplied ?? false) ? "applied" : "not entered (UNKNOWN)"))
            ForEach(c.notes ?? [], id: \.self) { Text($0).font(.caption).foregroundStyle(DS.Palette.amber) }
            if let s = c.source { Text(s).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
        }
    }
}

// MARK: Estimated CO₂e from EV charging electricity

/// Historical, forecast and scenario CO₂e kept visibly separate. `hourly` = virtual site (+ hourly trend), else KU monthly.
struct CO2CategoriesView: View {
    let co2: OpsCO2
    var recentHours: [OpsHourPoint] = []
    var onEdit: (() -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            header
            if co2.forecast.targetHours != nil { hourlyTrend }
            historical
            forecast
            scenario
            limitations
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader(co2.title, subtitle: co2.formula, symbol: "leaf")
            let f = co2.factor
            KeyValueRow(label: "Grid emissions factor", value: "\(f.valueKgPerKwh.map { String(format: "%.3f", $0) } ?? "—") \(f.unit)")
            KeyValueRow(label: "Source · year", value: "\(f.source ?? "—") · \(f.year.map(String.init) ?? "year not stated")")
            KeyValueRow(label: "Evidence", value: f.evidenceLabel)
            KeyValueRow(label: "Configurable", value: f.configurable ? "Yes — \(f.configureWhere)" : "No")
            Text(f.appliesTo).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            if !f.realTime { Text("Annual reference value — not real-time grid carbon intensity.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
            if let onEdit { Button(action: onEdit) { Label("Edit factor", systemImage: "pencil") }.buttonStyle(.bordered).tint(DS.Palette.tealDeep) }
        }
        .dsCard()
    }

    /// kg CO₂e per hour: historical hours (solid, gaps kept) and the separate forecast target hours (points with range).
    @ViewBuilder private var hourlyTrend: some View {
        let ef = co2.factor.valueKgPerKwh ?? 0
        let hist = co2HistoryPoints(recentHours, ef: ef)
        let fc = (co2.forecast.targetHours ?? []).compactMap { f in DateParser.parse(f.targetHourEnd).map { (date: $0, f: f) } }
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("CO₂e trend — historical vs forecast", subtitle: "kg CO₂e in each hour · solid = historical estimate · points = forecast target hours", symbol: "chart.xyaxis.line")
            Chart {
                ForEach(hist) { p in
                    LineMark(x: .value("Hour", p.date), y: .value("Historical kg", p.kg), series: .value("Run", "h-\(p.run)"))
                        .foregroundStyle(DS.Palette.emerald)
                }
                ForEach(fc, id: \.date) { x in
                    RuleMark(x: .value("Target", x.date), yStart: .value("Low", x.f.co2KgLower ?? 0), yEnd: .value("High", x.f.co2KgUpper ?? 0))
                        .foregroundStyle(DS.Palette.blue.opacity(0.45)).lineStyle(StrokeStyle(lineWidth: 5, lineCap: .round))
                    PointMark(x: .value("Target", x.date), y: .value("Forecast kg", x.f.co2KgP50 ?? 0))
                        .foregroundStyle(DS.Palette.blue).symbolSize(70)
                        .annotation(position: .top) { Text("+\(x.f.horizonHours) h").font(.caption2) }
                }
            }
            .chartYAxisLabel("kg CO₂e per hour", position: .leading)
            .frame(height: 200)
            HStack(spacing: DS.Spacing.s) {
                Label("Historical estimate (simulated energy)", systemImage: "line.diagonal").font(.caption2).foregroundStyle(DS.Palette.emerald)
                Label("Forecast target hour (P50, 80 % range)", systemImage: "circle.fill").font(.caption2).foregroundStyle(DS.Palette.blue)
            }
            Text("The +1 h, +6 h and +24 h points are separate hours; they are not joined or added.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    @ViewBuilder private var historical: some View {
        let h = co2.historical
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("1 · " + h.label, subtitle: h.basis, symbol: "clock.arrow.circlepath")
            if let t = h.totals {
                HStack(spacing: DS.Spacing.s) {
                    co2Tile("Today", t.today)
                    co2Tile("Last 24 h", t.last24h)
                    co2Tile("Last 7 days", t.last7d)
                    co2Tile("Month to date", t.monthToDate)
                }
            }
            if let days = h.daily, !days.isEmpty {
                let pts = days.compactMap { d in opsDayDate(d.date).map { (date: $0, d: d) } }
                Chart(pts, id: \.date) { x in
                    BarMark(x: .value("Day", x.date, unit: .day), y: .value("kg CO₂e", x.d.co2Kg ?? 0))
                        .foregroundStyle(x.d.complete ? DS.Palette.emerald : DS.Palette.emerald.opacity(0.35))
                }
                .chartYAxisLabel(h.unit, position: .leading)
                .frame(height: 170)
                Text("Lighter bars = incomplete days.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
            if let months = h.monthly, !months.isEmpty {
                monthlyChart(months)
            }
        }
        .dsCard()
    }

    @ViewBuilder private func monthlyChart(_ months: [CO2Month]) -> some View {
        let hist = months.compactMap { m in MonthKey.date(m.month).map { (date: $0, kg: m.co2Kg ?? 0) } }
        let fc = (co2.forecast.months ?? []).compactMap { m in MonthKey.date(m.targetMonth).map { (date: $0, m: m) } }
        Chart {
            ForEach(hist, id: \.date) { x in
                BarMark(x: .value("Month", x.date, unit: .month), y: .value("t CO₂e", x.kg / 1000))
                    .foregroundStyle(DS.Palette.emerald)
            }
            ForEach(fc, id: \.date) { x in
                BarMark(x: .value("Month", x.date, unit: .month), y: .value("t CO₂e", (x.m.co2KgP50 ?? 0) / 1000))
                    .foregroundStyle(DS.Palette.blue.opacity(0.45))
                RuleMark(x: .value("Month", x.date, unit: .month), yStart: .value("Low", (x.m.co2KgLower ?? 0) / 1000), yEnd: .value("High", (x.m.co2KgUpper ?? 0) / 1000))
                    .foregroundStyle(DS.Palette.blue)
            }
        }
        .chartYAxisLabel("tonnes CO₂e per month", position: .leading)
        .frame(height: 200)
        HStack(spacing: DS.Spacing.s) {
            Label("Historical estimate (measured monthly energy)", systemImage: "square.fill").font(.caption2).foregroundStyle(DS.Palette.emerald)
            Label("Forecast months (P50, 80 % interval)", systemImage: "square.fill").font(.caption2).foregroundStyle(DS.Palette.blue)
        }
    }

    @ViewBuilder private var forecast: some View {
        let f = co2.forecast
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("2 · " + f.label, subtitle: f.basis, symbol: "chart.line.uptrend.xyaxis")
            ForEach(f.targetHours ?? []) { t in
                KeyValueRow(label: "+\(t.horizonHours) h · hour ending \(TimeDisplay.format(t.targetHourEnd, zone: xZone, style: .dayTime))",
                            value: "\(OpsFmt.kwh(t.co2KgP50, digits: 2)) kg (\(OpsFmt.kwh(t.co2KgLower, digits: 2))–\(OpsFmt.kwh(t.co2KgUpper, digits: 2)))")
            }
            ForEach((f.months ?? []).prefix(6)) { m in
                KeyValueRow(label: MonthKey.label(m.targetMonth), value: "\(OpsFmt.kwh((m.co2KgP50 ?? 0) / 1000, digits: 2)) t (\(OpsFmt.kwh((m.co2KgLower ?? 0) / 1000, digits: 2))–\(OpsFmt.kwh((m.co2KgUpper ?? 0) / 1000, digits: 2)))")
            }
            if (f.targetHours ?? []).isEmpty && (f.months ?? []).isEmpty {
                Text(f.note ?? "No forecast available.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else if let n = f.note {
                Text(n).font(.caption).foregroundStyle(DS.Palette.amber)
            }
            Text("Unit: \(f.unit).").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    @ViewBuilder private var scenario: some View {
        let s = co2.scenario
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("3 · " + s.label, subtitle: s.basis, symbol: "chart.line.uptrend.xyaxis.circle")
            if s.available, let years = s.years {
                Chart {
                    ForEach(years) { y in
                        LineMark(x: .value("Year", y.year), y: .value("t", y.lowT ?? 0), series: .value("Scenario", "Low")).foregroundStyle(by: .value("Scenario", "Low"))
                        LineMark(x: .value("Year", y.year), y: .value("t", y.baseT ?? 0), series: .value("Scenario", "Baseline")).foregroundStyle(by: .value("Scenario", "Baseline"))
                        LineMark(x: .value("Year", y.year), y: .value("t", y.highT ?? 0), series: .value("Scenario", "High")).foregroundStyle(by: .value("Scenario", "High"))
                    }
                }
                .chartForegroundStyleScale(["Low": DS.Palette.gray, "Baseline": DS.Palette.tealDeep, "High": DS.Palette.amber])
                .chartYAxisLabel(s.unit, position: .leading)
                .frame(height: 180)
                Text("Scenario: \(s.scenarioName ?? "—"). Projections follow your assumptions; they are not forecasts or measurements.")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Text(s.reason ?? "No saved scenario.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    private var limitations: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("What this estimate is not", subtitle: nil, symbol: "exclamationmark.circle")
            Bullets(items: co2.limitations)
        }
        .dsCard()
    }

    private func co2Tile(_ label: String, _ t: CO2Total?) -> some View {
        let c = OpsFmt.co2(t?.co2Kg)
        return MetricTile(label: label, value: c.0, unit: c.1, caption: t?.kwh.map { "\(OpsFmt.kwh($0)) kWh" })
    }
}

struct CO2HourPoint: Identifiable {
    let date: Date
    let kg: Double
    let run: Int
    var id: Date { date }
}

/// Historical CO₂e per hour from recent hours; a new line run starts after any missing hour (no bridging).
func co2HistoryPoints(_ hours: [OpsHourPoint], ef: Double) -> [CO2HourPoint] {
    var out: [CO2HourPoint] = []
    var run = 0
    var last: Date?
    for h in hours {
        guard let d = DateParser.parse(h.hourEndingUtc) else { continue }
        if let l = last, d.timeIntervalSince(l) <= 3600.5 {} else { run += 1 }
        last = d
        out.append(CO2HourPoint(date: d, kg: h.kwh * ef, run: run))
    }
    return out
}
