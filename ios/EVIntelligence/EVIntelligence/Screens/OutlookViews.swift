import Charts
import SwiftUI

// MARK: - EV Growth & Infrastructure Outlook (v19.0) — virtual site and KU
// Long-term planning from operator-declared adoption assumptions. Separate from the hourly / monthly forecasts.

struct OutlookSectionView: View {
    @EnvironmentObject private var ops: OperationsStore
    @State private var editing: OutlookEditTarget?
    @State private var confirmDelete = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            intro
            if let msg = ops.actionMessage { WarningBanner(tone: .healthy, title: msg, message: nil) }
            if let err = ops.actionError { WarningBanner(tone: .critical, title: "Could not complete the request", message: err) }
            scenarioBar
            switch ops.evaluation {
            case .loaded(let r): OutlookResultView(result: r)
            case .loading: LoadingCard(message: "Calculating the outlook…")
            case .failed(let m): WarningBanner(tone: .critical, title: "Scenario could not be evaluated", message: m)
            case .idle:
                if ops.scenarios.value?.isEmpty ?? false { emptyState }
            }
        }
        .task(id: ops.context) { await ops.loadOutlook() }
        .sheet(item: $editing) { target in
            NavigationStack { OutlookEditorView(initial: target.payload, scenarioId: target.scenarioId) }
        }
        .confirmationDialog("Delete this scenario?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { if let id = ops.selectedScenarioId { Task { await ops.delete(id) } } }
        } message: { Text("Earlier versions stay in the audit history.") }
    }

    private var intro: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack(alignment: .top) {
                SectionHeader("EV Growth & Infrastructure Outlook",
                              subtitle: "How could more EVs change charging energy, capacity needs, cost and CO₂ over the coming years?",
                              symbol: "chart.line.uptrend.xyaxis.circle")
                StatusBadge(text: "PLANNING SCENARIOS", tone: .info)
            }
            Text("Built from your assumptions about fleet size, charging participation, sessions and energy per session, anchored to today's observed energy where possible. It does not use the short-term forecasts, which describe individual hours or months only.")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            if let c = ops.outlookContext.value {
                HStack(spacing: DS.Spacing.s) {
                    StatusBadge(text: "BASELINE: \(c.measuredBaseline.status)", tone: c.measuredBaseline.status == "MEASURED" ? .healthy : .warning)
                    if let kwh = c.measuredBaseline.annualKwh {
                        Text("\(OpsFmt.kwh(kwh)) kWh per year").font(DS.Typography.meta.monospacedDigit())
                    }
                    Spacer(minLength: 0)
                }
                if let note = c.measuredBaseline.note { Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
                if let pn = c.profileNote { Text(pn).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
            }
        }
        .dsCard()
    }

    private var scenarioBar: some View {
        let items = ops.scenarios.value ?? []
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.s) {
                if !items.isEmpty {
                    Picker("Scenario", selection: Binding(get: { ops.selectedScenarioId ?? "" }, set: { id in Task { await ops.evaluateSaved(id) } })) {
                        ForEach(items) { Text($0.isExample ? "\($0.name) (example)" : $0.name).tag($0.scenarioId) }
                    }
                    .pickerStyle(.menu)
                }
                Spacer(minLength: 0)
                Menu {
                    Button { Task { editing = OutlookEditTarget(payload: await blank(), scenarioId: nil) } } label: { Label("New scenario", systemImage: "plus") }
                    Button { Task { if let t = await ops.template() { editing = OutlookEditTarget(payload: t, scenarioId: nil) } } } label: {
                        Label("Start from example (demonstration values)", systemImage: "doc.on.doc")
                    }
                } label: { Label("New", systemImage: "plus.circle") }
                .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
                if let id = ops.selectedScenarioId, let item = items.first(where: { $0.scenarioId == id }) {
                    Button { editing = OutlookEditTarget(payload: item.payload, scenarioId: id) } label: { Label("Edit", systemImage: "pencil") }
                        .buttonStyle(.bordered)
                    Button { Task { await ops.record(id) } } label: { Label("Record", systemImage: "tray.and.arrow.down") }
                        .buttonStyle(.bordered)
                    Button(role: .destructive) { confirmDelete = true } label: { Image(systemName: "trash") }
                        .buttonStyle(.bordered)
                        .accessibilityLabel("Delete scenario")
                }
            }
            if let id = ops.selectedScenarioId, let item = items.first(where: { $0.scenarioId == id }), item.isExample {
                WarningBanner(tone: .warning, title: "Example scenario", message: "Generic demonstration values — not data about any organisation. Replace them with your own before relying on the results.")
            }
        }
    }

    private var emptyState: some View {
        EmptyStateView(symbol: "chart.line.uptrend.xyaxis", title: "No growth scenarios yet",
                       message: "Create a scenario with your own fleet and charging assumptions, or start from the clearly labelled example template.",
                       tone: .info).dsCard()
    }

    /// A genuinely blank scenario: no example numbers. The operator enters today's drivers and growth rates;
    /// only facts EVision already has are pre-filled (site setup / KU inventory capacity, observed baseline, derived profile).
    private func blank() async -> OSPayload {
        let c = ops.outlookContext.value
        let empty = OSScenario(fleetGrowthPctPerYear: nil)
        var p = OSPayload(name: "New scenario", isExample: false, horizonYears: 10, startYear: c?.defaultStartYear,
                          baseline: OSBaseline(mode: c?.measuredBaseline.annualKwh == nil ? "BOTTOM_UP" : "MEASURED"),
                          current: OSCurrent(fleetVehicles: 0, participation: 0, sessionsPerVehicleDay: 0, kwhPerSession: 0, operatingDaysPerYear: 365),
                          scenarios: OSScenarios(low: empty, base: empty, high: empty),
                          load: OSLoad(profileMode: c?.derivedProfile != nil ? "DERIVED" : "UNKNOWN"))
        p.current.source = nil
        if let d = c?.capacityDefaults {
            p.capacity = OSCapacity(existingKw: d.existingKw, existingChargers: d.existingChargers, availability: d.availability,
                                    addedChargerKw: d.addedChargerKw, maxAdditionalChargers: d.maxAdditionalChargers,
                                    electricalLimitKw: d.electricalLimitKw, baseLoadKw: d.baseLoadKw, source: d.source)
        }
        return p
    }
}

struct OutlookEditTarget: Identifiable {
    let id = UUID()
    let payload: OSPayload
    let scenarioId: String?
}

// MARK: Result

struct OutlookResultView: View {
    let result: OutlookResult
    @State private var tableScenario = "base"
    @State private var why: WhyDecisionSource?

    private var hasCapacity: Bool { result.scenarios.contains { $0.rows.contains { $0.capacityPressure != nil } } }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            decisionCard
            baselineCard
            energyChart
            if hasCapacity { pressureChart }
            costCo2Chart
            yearTable
            expansionCard
            if !result.sensitivity.isEmpty { sensitivityChart }
            assumptionsCard
        }
    }

    private var decisionCard: some View {
        let d = result.decision
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                Eyebrow(text: "Planning decision (conditional)")
                Spacer()
                StatusBadge(text: OpsFmt.decisionLabel(d.action), tone: OpsFmt.decisionTone(d.action))
            }
            if let x = d.addedChargers, d.action != "ABSTAIN" {
                Text(x == 0 ? "Keep the current chargers and monitor" : "Plan for +\(x) charger\(x == 1 ? "" : "s")")
                    .font(DS.Typography.kpiSmall)
            }
            ForEach(d.reasons, id: \.self) { r in
                HStack(alignment: .top, spacing: DS.Spacing.xs) {
                    Text("•").foregroundStyle(DS.Palette.inkTertiary)
                    Text(r).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
                }
            }
            HStack(spacing: DS.Spacing.xs) {
                if let rb = d.robustness {
                    StatusBadge(text: rb == "ROBUST" ? "SAME ANSWER IN ALL SCENARIOS" : "DEPENDS ON ASSUMPTIONS", tone: rb == "ROBUST" ? .healthy : .warning)
                }
                ForEach(d.flags, id: \.self) { f in StatusBadge(text: f.replacingOccurrences(of: "_", with: " "), tone: .warning) }
            }
            if let t = d.trigger {
                Label(t.text, systemImage: "flag").font(DS.Typography.meta).foregroundStyle(DS.Palette.tealDeep).fixedSize(horizontal: false, vertical: true)
            }
            if let y = d.procureByYear { Text("Start procurement by \(String(y)) to have chargers in place in time.").font(DS.Typography.meta) }
            if let ref = result.scenarioRef {
                Button { why = .scenario(ref.scenarioId) } label: { Label("Why this decision?", systemImage: "questionmark.bubble") }
                    .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
            } else {
                Text("Save the scenario to open “Why this decision?”.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
            Text(d.label).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            Text(result.separationNote).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
        .dsHero(tint: OpsFmt.decisionTone(d.action).soft)
        .adaptiveSheet(item: $why) { src in NavigationStack { WhyDecisionSheet(source: src) } }
    }

    private var baselineCard: some View {
        let b = result.baseline, rc = result.reconciliation
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Starting point", subtitle: b.projectionBasisLabel, symbol: "flag.checkered")
            HStack(spacing: DS.Spacing.xs) {
                StatusBadge(text: "BASELINE: \(b.status ?? "—")", tone: b.status == "MEASURED" || b.status == "DECLARED" ? .healthy : .warning)
                StatusBadge(text: rc.status.replacingOccurrences(of: "_", with: " "),
                            tone: rc.status == "RECONCILED" ? .healthy : rc.status == "MISMATCH" ? .critical : .neutral)
            }
            if let kwh = b.annualKwh { KeyValueRow(label: "Baseline annual energy", value: "\(OpsFmt.kwh(kwh)) kWh") }
            KeyValueRow(label: "Implied by your assumptions", value: "\(OpsFmt.kwh(rc.impliedAnnualKwh)) kWh")
            if let msg = rc.message { Text(msg).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            if let note = b.note { Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            if let p = result.capacity.currentPressure {
                KeyValueRow(label: "Capacity pressure today (design hour)", value: OpsFmt.pct(p))
            }
            ForEach(result.warnings, id: \.self) { WarningBanner(tone: .warning, title: $0, message: nil) }
        }
        .dsCard()
    }

    private struct YP: Identifiable { let year: Int; let series: String; let value: Double; var id: String { "\(series)\(year)" } }

    private func points(_ f: (OutlookRow) -> Double?) -> [YP] {
        result.scenarios.flatMap { p in p.rows.compactMap { r in f(r).map { YP(year: r.year, series: p.label, value: $0) } } }
    }

    private var scale: KeyValuePairs<String, Color> { ["Low": DS.Palette.local, "Baseline": DS.Palette.teal, "High": DS.Palette.amber] }

    private var energyChart: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Projected charging energy", subtitle: "kWh per year by scenario", symbol: "bolt.fill")
            Chart {
                ForEach(points { $0.annualKwh }) { p in
                    LineMark(x: .value("Year", p.year), y: .value("kWh", p.value), series: .value("Scenario", p.series))
                        .foregroundStyle(by: .value("Scenario", p.series))
                    PointMark(x: .value("Year", p.year), y: .value("kWh", p.value)).foregroundStyle(by: .value("Scenario", p.series))
                }
                if let b = result.baseline.annualKwh {
                    RuleMark(y: .value("Today", b)).foregroundStyle(DS.Palette.inkTertiary)
                        .annotation(position: .top, alignment: .leading) { Text("Today").font(.caption2).foregroundStyle(DS.Palette.inkSecondary) }
                }
            }
            .chartForegroundStyleScale(scale)
            .chartYAxisLabel("kWh per year", position: .leading)
            .frame(height: 220)
        }
        .dsCard()
    }

    private var pressureChart: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Capacity pressure in the busiest hour",
                          subtitle: "Design-hour energy ÷ hourly capacity of today's chargers · amber = your threshold · red = capacity", symbol: "gauge.with.needle")
            Chart {
                ForEach(points { $0.capacityPressure }) { p in
                    LineMark(x: .value("Year", p.year), y: .value("Pressure", p.value), series: .value("Scenario", p.series))
                        .foregroundStyle(by: .value("Scenario", p.series))
                }
                RuleMark(y: .value("Threshold", result.load.pressureThreshold)).foregroundStyle(DS.Palette.amber).lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                RuleMark(y: .value("Capacity", 1.0)).foregroundStyle(DS.Palette.red)
            }
            .chartForegroundStyleScale(scale)
            .chartYAxisLabel("Share of capacity", position: .leading)
            .frame(height: 210)
            Text("Above 100% the busiest hour cannot be fully served by today's chargers under the declared load profile.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private var costCo2Chart: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("CO₂ and electricity cost", subtitle: "\(result.financial.emissionFactorLabel ?? "") · \(result.financial.tariffLabel)", symbol: "leaf")
            Chart {
                ForEach(points { $0.co2T }) { p in
                    LineMark(x: .value("Year", p.year), y: .value("t CO₂e", p.value), series: .value("Scenario", p.series))
                        .foregroundStyle(by: .value("Scenario", p.series))
                }
            }
            .chartForegroundStyleScale(scale)
            .chartYAxisLabel("t CO₂e per year", position: .leading)
            .frame(height: 180)
            if result.financial.tariffAedPerKwh == nil {
                Text("Tariff not set — cost projections are hidden.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            Text("Demand charge: \(result.financial.demandChargeApplied ? "included (upper bound)" : "not included") — \(result.financial.demandChargeReason)")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private var yearTable: some View {
        let rows = result.scenarios.first { $0.key == tableScenario }?.rows ?? []
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Year by year", subtitle: "Units: kWh per year · kWh in the busiest hour · tonnes CO₂e", symbol: "tablecells")
            Picker("Scenario", selection: $tableScenario) {
                ForEach(result.scenarios) { Text("\($0.label) (weight \(OpsFmt.pct($0.weight)))").tag($0.key) }
            }
            .pickerStyle(.segmented)
            HStack {
                Text("Year").frame(width: 48, alignment: .leading)
                Text("Fleet").frame(width: 56, alignment: .trailing)
                Text("kWh / yr").frame(maxWidth: .infinity, alignment: .trailing)
                Text("Peak h").frame(width: 60, alignment: .trailing)
                Text("Press.").frame(width: 56, alignment: .trailing)
                Text("Util.").frame(width: 50, alignment: .trailing)
                Text("+Ch.").frame(width: 44, alignment: .trailing)
                Text("AED").frame(width: 72, alignment: .trailing)
                Text("t CO₂").frame(width: 56, alignment: .trailing)
            }
            .font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(rows) { r in
                HStack {
                    Text(String(r.year)).frame(width: 48, alignment: .leading)
                    Text(OpsFmt.kwh(r.fleetVehicles, digits: 0)).frame(width: 56, alignment: .trailing)
                    Text(OpsFmt.kwh(r.annualKwh, digits: 0)).frame(maxWidth: .infinity, alignment: .trailing)
                    Text(OpsFmt.kwh(r.designHourKwh, digits: 1)).frame(width: 60, alignment: .trailing)
                    Text(OpsFmt.pct(r.capacityPressure)).frame(width: 56, alignment: .trailing)
                        .foregroundStyle((r.capacityPressure ?? 0) > result.load.pressureThreshold ? DS.Palette.amber : DS.Palette.ink)
                    Text(OpsFmt.pct(r.utilization)).frame(width: 50, alignment: .trailing)
                    Text(r.chargersNeeded.map { "+\($0)" } ?? (r.designHourKwh == nil ? "—" : "n/a")).frame(width: 44, alignment: .trailing)
                    Text(r.costAed.map { OpsFmt.aed($0) } ?? "—").frame(width: 72, alignment: .trailing)
                    Text(String(format: "%.1f", r.co2T)).frame(width: 56, alignment: .trailing)
                }
                .font(.caption.monospacedDigit())
            }
            Text("Peak h = energy in the busiest hour (average kW over that hour). Press. = peak hour ÷ hourly capacity. Util. = annual energy ÷ capacity available in operating hours. +Ch. = extra chargers needed for the busiest hour (n/a = not possible within the electrical limit).")
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
        .dsCard()
    }

    private var expansionCard: some View {
        let e = result.expansion
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Expansion options compared", subtitle: "Present value over the horizon (AED) · conditional on your costs and scenario weights", symbol: "square.stack.3d.up")
            if e.status != "COMPUTED" {
                Text(e.reason ?? "Not available.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                HStack {
                    Text("Option").frame(width: 70, alignment: .leading)
                    Text("Capital").frame(maxWidth: .infinity, alignment: .trailing)
                    Text("Unserved (exp.)").frame(maxWidth: .infinity, alignment: .trailing)
                    Text("Worst-case tail").frame(maxWidth: .infinity, alignment: .trailing)
                    Text("Total").frame(maxWidth: .infinity, alignment: .trailing)
                }
                .font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
                ForEach(e.candidates) { c in
                    HStack {
                        HStack(spacing: 4) {
                            Text(c.addedChargers == 0 ? "Current" : "+\(c.addedChargers)")
                            if e.choice?.addedChargers == c.addedChargers { Image(systemName: "checkmark.circle.fill").foregroundStyle(DS.Palette.teal) }
                        }
                        .frame(width: 70, alignment: .leading)
                        if c.feasible {
                            Text(OpsFmt.aed(c.pvCapitalAed)).frame(maxWidth: .infinity, alignment: .trailing)
                            Text(OpsFmt.aed(c.expectedPvUnservedAed)).frame(maxWidth: .infinity, alignment: .trailing)
                            Text(OpsFmt.aed(c.cvarPvUnservedAed)).frame(maxWidth: .infinity, alignment: .trailing)
                            Text(OpsFmt.aed(c.objectiveAed)).frame(maxWidth: .infinity, alignment: .trailing).fontWeight(.semibold)
                        } else {
                            Text(c.infeasibleReason ?? "Exceeds electrical limit").foregroundStyle(DS.Palette.inkTertiary).frame(maxWidth: .infinity, alignment: .trailing)
                        }
                    }
                    .font(.caption.monospacedDigit())
                }
                if let per = e.perScenarioChoice {
                    Text("Best option if each scenario were certain: " + per.map { "\($0.label) +\($0.addedChargers)" }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                if let y = e.firstYearWithAddedCapacity { Text("New chargers counted from \(String(y)) (first full year after the lead time).").font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
                if let conv = e.convention { Text(conv).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
                if let t = e.tail, t.identicalTail { Text(t.note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            }
        }
        .dsCard()
    }

    private var sensitivityChart: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("What matters most", subtitle: "Final-year energy if each assumption is \(Int(result.sensitivity.first?.changePct ?? 20))% lower or higher (baseline scenario)", symbol: "slider.horizontal.below.rectangle")
            Chart {
                ForEach(result.sensitivity) { s in
                    BarMark(xStart: .value("Low", s.annualKwhLow), xEnd: .value("High", s.annualKwhHigh), y: .value("Assumption", s.parameter))
                        .foregroundStyle(DS.Palette.teal.opacity(0.7))
                }
                if let base = result.sensitivity.first?.annualKwhBase {
                    RuleMark(x: .value("Baseline", base)).foregroundStyle(DS.Palette.ink.opacity(0.6))
                }
            }
            .chartXAxisLabel("kWh per year")
            .frame(height: CGFloat(60 + 34 * result.sensitivity.count))
            Text("The widest bars are the assumptions most worth verifying with real data.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private var assumptionsCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionHeader("Assumptions & audit", symbol: "doc.text.magnifyingglass")
            KeyValueRow(label: "Load profile", value: result.load.profileMode == "UNKNOWN" ? "Unknown" : "\(result.load.profileMode.capitalized) · busiest hour \(result.load.peakHour.map { String(format: "%02d:00", $0) } ?? "—")")
            KeyValueRow(label: "Design-day factor", value: "\(String(format: "%.2f", result.load.designDayFactor)) (\(result.load.designDayFactorSource))")
            KeyValueRow(label: "Peak days per year", value: "\(result.load.peakDaysPerYear)")
            KeyValueRow(label: "Capacity source", value: result.capacity.source)
            KeyValueRow(label: "Operating hours per day", value: "\(result.capacity.operatingHoursPerDay)")
            KeyValueRow(label: "Tariff", value: result.financial.tariffLabel)
            KeyValueRow(label: "Emissions factor", value: result.financial.emissionFactorLabel ?? "—")
            if let ref = result.scenarioRef { KeyValueRow(label: "Scenario", value: "\(ref.name) · v\(ref.version)") }
            KeyValueRow(label: "Input checksum", value: String(result.inputChecksum.prefix(16)) + "…", mono: true)
        }
        .dsCard()
    }
}

// MARK: Editor

struct OutlookEditorView: View {
    @EnvironmentObject private var ops: OperationsStore
    @Environment(\.dismiss) private var dismiss
    @State var p: OSPayload
    let scenarioId: String?
    @State private var preview: LoadState<OutlookResult> = .idle
    @State private var profilePreset = "DAYTIME"

    init(initial: OSPayload, scenarioId: String?) {
        _p = State(initialValue: initial)
        self.scenarioId = scenarioId
    }

    private var ctx: OutlookContext? { ops.outlookContext.value }

    var body: some View {
        Form {
            Section("Scenario") {
                TextField("Name", text: $p.name)
                Stepper("Planning horizon: \(p.horizonYears) years", value: $p.horizonYears, in: 1...15)
                if p.isExample == true {
                    Text("Example values for demonstration only. Replace them with your organisation's data.").font(.caption).foregroundStyle(DS.Palette.amber)
                    Button("Mark as my own scenario (I have replaced the example values)") { p.isExample = false; p.name = p.name.replacingOccurrences(of: "Example only — replace before use", with: "My scenario") }
                }
            }
            Section {
                num("EVs using the site today", $p.current.fleetVehicles, unit: "vehicles")
                pct("Share that charge here", $p.current.participation)
                num("Sessions per vehicle per day", $p.current.sessionsPerVehicleDay, unit: "sessions")
                num("Energy per session", $p.current.kwhPerSession, unit: "kWh")
                Stepper("Operating days per year: \(p.current.operatingDaysPerYear)", value: $p.current.operatingDaysPerYear, in: 1...366)
                TextField("Source of these numbers", text: Binding(get: { p.current.source ?? "" }, set: { p.current.source = $0 }))
            } header: { Text("Today") } footer: {
                Text("These describe the EVs already charging today. Today's charging energy already includes them, so only the change is added in future years.")
            }
            Section {
                Picker("Starting energy", selection: $p.baseline.mode) {
                    Text("Use observed energy").tag("MEASURED")
                    Text("Enter a known annual figure").tag("DECLARED")
                    Text("Calculate from my assumptions only").tag("BOTTOM_UP")
                }
                if let c = ctx, p.baseline.mode == "MEASURED" {
                    Text("Observed: \(OpsFmt.kwh(c.measuredBaseline.annualKwh)) kWh per year · \(c.measuredBaseline.status)").font(.caption)
                    if c.measuredBaseline.status == "PROVISIONAL" {
                        Text("Less than a full year of data — results stay provisional and cannot recommend expansion.").font(.caption).foregroundStyle(DS.Palette.amber)
                    }
                    optPct("Share of all charging that is measured", $p.baseline.scopeShare)
                }
                if p.baseline.mode == "DECLARED" {
                    optNum("Annual charging energy", $p.baseline.declaredAnnualKwh, unit: "kWh/yr")
                    TextField("Source (required)", text: Binding(get: { p.baseline.declaredSource ?? "" }, set: { p.baseline.declaredSource = $0 }))
                }
                optPct("Allowed mismatch with your assumptions", $p.baseline.reconciliationTolerance)
            } header: { Text("Starting energy") } footer: {
                Text("If your assumptions don't explain the starting energy within the allowed mismatch, EVision shows both and does not rescale anything.")
            }
            ForEach([("Low", \OSScenarios.low), ("Baseline", \OSScenarios.base), ("High", \OSScenarios.high)], id: \.0) { item in
                Section("\(item.0) scenario") {
                    optNum("Fleet growth per year", $p.scenarios[dynamicMember: item.1].fleetGrowthPctPerYear, unit: "%")
                    optPct("Share charging here (final year)", $p.scenarios[dynamicMember: item.1].participationEnd)
                    optNum("Sessions per vehicle per day (final year)", $p.scenarios[dynamicMember: item.1].sessionsPerVehicleDayEnd, unit: "sessions")
                    optNum("Energy per session (final year)", $p.scenarios[dynamicMember: item.1].kwhPerSessionEnd, unit: "kWh")
                    TextField("Note / source", text: Binding(get: { p.scenarios[keyPath: item.1].note ?? "" }, set: { p.scenarios[keyPath: item.1].note = $0.isEmpty ? nil : $0 }))
                }
            }
            Section {
                let w = Binding(get: { p.weights ?? OSWeights(low: 0.25, base: 0.5, high: 0.25) }, set: { p.weights = $0 })
                pctD("Low", Binding(get: { w.wrappedValue.low }, set: { w.wrappedValue.low = $0 }))
                pctD("Baseline", Binding(get: { w.wrappedValue.base }, set: { w.wrappedValue.base = $0 }))
                pctD("High", Binding(get: { w.wrappedValue.high }, set: { w.wrappedValue.high = $0 }))
            } header: { Text("Scenario weights") } footer: {
                Text("Your judgement of how much each scenario should count — not probabilities. Must add up to 100%.")
            }
            Section {
                Picker("Hourly charging pattern", selection: $p.load.profileMode) {
                    if ctx?.derivedProfile != nil { Text("From observed readings").tag("DERIVED") }
                    Text("Hypothetical pattern").tag("HYPOTHETICAL")
                    Text("Unknown").tag("UNKNOWN")
                }
                if p.load.profileMode == "HYPOTHETICAL" {
                    Picker("Hypothetical pattern", selection: $profilePreset) {
                        Text("Daytime (08–18)").tag("DAYTIME")
                        Text("Evening (17–23)").tag("EVENING")
                        Text("Even through the day").tag("FLAT")
                    }
                    .onChange(of: profilePreset) { _, v in p.load.hourlyShares = OutlookEditorView.preset(v) }
                    Text("HYPOTHETICAL — an assumed pattern for conditional planning only, not measured.").font(.caption).foregroundStyle(DS.Palette.amber)
                }
                optNum("Busiest day vs average day", $p.load.designDayFactor, unit: "×")
                optInt("Busy days per year", $p.load.peakDaysPerYear)
                optPct("Capacity pressure threshold", $p.load.pressureThreshold)
            } header: { Text("Busiest hour") } footer: {
                Text("Capacity is judged on the busiest hour. Without an hourly pattern, energy, cost and CO₂ are shown but capacity results are withheld.")
            }
            Section {
                let c = Binding(get: { p.capacity ?? OSCapacity() }, set: { p.capacity = $0 })
                optNum("Existing charging power", Binding(get: { c.wrappedValue.existingKw }, set: { c.wrappedValue.existingKw = $0 }), unit: "kW")
                optInt("Existing chargers", Binding(get: { c.wrappedValue.existingChargers }, set: { c.wrappedValue.existingChargers = $0 }))
                optPct("Availability", Binding(get: { c.wrappedValue.availability }, set: { c.wrappedValue.availability = $0 }))
                optNum("Power of each added charger", Binding(get: { c.wrappedValue.addedChargerKw }, set: { c.wrappedValue.addedChargerKw = $0 }), unit: "kW")
                optInt("Most chargers to consider adding", Binding(get: { c.wrappedValue.maxAdditionalChargers }, set: { c.wrappedValue.maxAdditionalChargers = $0 }))
                optNum("Electrical limit (empty = unknown)", Binding(get: { c.wrappedValue.electricalLimitKw }, set: { c.wrappedValue.electricalLimitKw = $0 }), unit: "kW")
                optNum("Other site load", Binding(get: { c.wrappedValue.baseLoadKw }, set: { c.wrappedValue.baseLoadKw = $0 }), unit: "kW")
            } header: { Text("Charging capacity") } footer: {
                Text(ctx?.capacityDefaults?.source ?? "Operator-declared.")
            }
            Section {
                let k = Binding(get: { p.costs ?? OSCosts() }, set: { p.costs = $0 })
                optNum("Charger hardware", Binding(get: { k.wrappedValue.capexPerChargerAed }, set: { k.wrappedValue.capexPerChargerAed = $0 }), unit: "AED")
                optNum("Installation", Binding(get: { k.wrappedValue.installPerChargerAed }, set: { k.wrappedValue.installPerChargerAed = $0 }), unit: "AED")
                optNum("Maintenance per year", Binding(get: { k.wrappedValue.opexPerChargerYearAed }, set: { k.wrappedValue.opexPerChargerYearAed = $0 }), unit: "AED")
                optPct("Discount rate", Binding(get: { k.wrappedValue.discountRate }, set: { k.wrappedValue.discountRate = $0 }))
                optInt("Asset life (years)", Binding(get: { k.wrappedValue.assetLifeYears }, set: { k.wrappedValue.assetLifeYears = $0 }))
                optInt("Lead time (months)", Binding(get: { k.wrappedValue.leadTimeMonths }, set: { k.wrappedValue.leadTimeMonths = $0 }))
                optNum("Cost of energy that can't be delivered", Binding(get: { k.wrappedValue.unservedPenaltyAedPerKwh }, set: { k.wrappedValue.unservedPenaltyAedPerKwh = $0 }), unit: "AED/kWh")
            } header: { Text("Costs (for comparing expansion)") } footer: {
                Text("Leave empty if you don't have quotes — expansion options are then not compared.")
            }
            Section("Emissions") {
                optNum("Change in grid emissions factor per year", $p.emissionsChangePctPerYear, unit: "%")
            }
            Section {
                Button { Task { preview = .loading; preview = await ops.preview(clean(p)) } } label: { Label("Calculate (without saving)", systemImage: "function") }
                switch preview {
                case .loaded(let r):
                    HStack { StatusBadge(text: OpsFmt.decisionLabel(r.decision.action), tone: OpsFmt.decisionTone(r.decision.action)); Spacer() }
                    ForEach(r.decision.reasons, id: \.self) { Text($0).font(.caption) }
                    Text("Baseline scenario, \(String(r.scenarios[1].rows.last?.year ?? 0)): \(OpsFmt.kwh(r.scenarios[1].annualKwhEnd)) kWh per year").font(.caption)
                case .failed(let m): Text(m).font(.caption).foregroundStyle(DS.Palette.red)
                case .loading: ProgressView()
                case .idle: EmptyView()
                }
            }
        }
        .navigationTitle(scenarioId == nil ? "New growth scenario" : "Edit scenario")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { if await ops.save(clean(p), scenarioId: scenarioId) { dismiss() } else { preview = .failed(ops.actionError ?? "Could not save.") } } }
                    .disabled(ops.busy || p.name.isEmpty)
            }
        }
    }

    private func clean(_ x: OSPayload) -> OSPayload {
        var y = x
        if y.load.profileMode != "HYPOTHETICAL" { y.load.hourlyShares = nil }
        if y.load.profileMode == "HYPOTHETICAL" && y.load.hourlyShares == nil { y.load.hourlyShares = OutlookEditorView.preset(profilePreset) }
        if y.baseline.mode != "DECLARED" { y.baseline.declaredAnnualKwh = nil; y.baseline.declaredSource = nil }
        return y
    }

    static func preset(_ name: String) -> [Double] {
        switch name {
        case "EVENING": return (0..<24).map { (17..<23).contains($0) ? 1.0 / 6.0 : 0 }
        case "FLAT": return Array(repeating: 1.0 / 24.0, count: 24)
        default: return (0..<24).map { (8..<18).contains($0) ? 0.1 : 0 }
        }
    }

    // MARK: field helpers
    private func num(_ label: String, _ v: Binding<Double>, unit: String) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("", value: v, format: .number).multilineTextAlignment(.trailing).keyboardType(.decimalPad).frame(maxWidth: 120)
            Text(unit).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
    }

    private func optNum(_ label: String, _ v: Binding<Double?>, unit: String) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("—", value: v, format: .number).multilineTextAlignment(.trailing).keyboardType(.decimalPad).frame(maxWidth: 120)
            Text(unit).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
    }

    private func optInt(_ label: String, _ v: Binding<Int?>) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("—", value: v, format: .number).multilineTextAlignment(.trailing).keyboardType(.numberPad).frame(maxWidth: 120)
        }
    }

    private func pct(_ label: String, _ v: Binding<Double>) -> some View {
        pctD(label, v)
    }

    private func pctD(_ label: String, _ v: Binding<Double>) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("", value: Binding(get: { v.wrappedValue * 100 }, set: { v.wrappedValue = $0 / 100 }), format: .number)
                .multilineTextAlignment(.trailing).keyboardType(.decimalPad).frame(maxWidth: 90)
            Text("%").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
    }

    private func optPct(_ label: String, _ v: Binding<Double?>) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("—", value: Binding(get: { v.wrappedValue.map { $0 * 100 } }, set: { v.wrappedValue = $0.map { $0 / 100 } }), format: .number)
                .multilineTextAlignment(.trailing).keyboardType(.decimalPad).frame(maxWidth: 90)
            Text("%").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
    }
}
