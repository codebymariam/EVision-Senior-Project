import Charts
import SwiftUI

// MARK: - v19.0 operator components shared by the virtual site and KU screens

enum OpsFmt {
    static func kwh(_ v: Double?, digits: Int = 1) -> String {
        guard let v, v.isFinite else { return "—" }
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        f.maximumFractionDigits = v >= 1000 ? 0 : digits
        f.minimumFractionDigits = v >= 1000 ? 0 : min(digits, 1)
        return f.string(from: NSNumber(value: v)) ?? String(format: "%.1f", v)
    }

    /// kg below 1 t, tonnes above.
    static func co2(_ kg: Double?) -> (String, String) {
        guard let kg, kg.isFinite else { return ("—", "kg CO₂e") }
        return kg >= 1000 ? (String(format: "%.2f", kg / 1000), "t CO₂e") : (String(format: kg >= 100 ? "%.0f" : "%.1f", kg), "kg CO₂e")
    }

    static func aed(_ v: Double?) -> String {
        guard let v, v.isFinite else { return "—" }
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        f.maximumFractionDigits = v >= 100 ? 0 : 2
        return f.string(from: NSNumber(value: v)) ?? String(format: "%.2f", v)
    }

    static func pct(_ v: Double?) -> String {
        guard let v, v.isFinite else { return "—" }
        return String(format: "%.0f%%", v * 100)
    }

    static func tone(_ severity: String) -> StatusTone {
        switch severity {
        case "CRITICAL": return .critical
        case "WARNING": return .warning
        default: return .info
        }
    }

    static func utilizationTone(_ v: Double?) -> StatusTone {
        guard let v else { return .neutral }
        if v >= 0.9 { return .critical }
        if v >= 0.7 { return .warning }
        return .healthy
    }

    static func decisionTone(_ action: String?) -> StatusTone {
        switch action {
        case "EXPAND_CONDITIONAL": return .warning
        case "MONITOR": return .healthy
        default: return .neutral
        }
    }

    static func decisionLabel(_ action: String?) -> String {
        switch action {
        case "EXPAND_CONDITIONAL": return "EXPAND · CONDITIONAL"
        case "MONITOR": return "MONITOR"
        case "ABSTAIN": return "NOT ENOUGH INFORMATION"
        default: return action ?? "—"
        }
    }
}

/// Unobtrusive data-source label for the virtual site.
struct SimulatedSiteBadge: View {
    var body: some View {
        StatusBadge(text: "SIMULATED SITE", tone: .info, symbol: "cpu")
            .accessibilityLabel("Simulated site: readings come from a simulated data source")
    }
}

struct OpsKPITile: View {
    let label: String
    let value: String
    var unit: String? = nil
    var caption: String? = nil
    var tone: StatusTone? = nil
    var symbol: String? = nil

    /// v20: same visual language as KPICard (icon chip, large value, muted caption) for KU and the virtual site.
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.xs) {
                IconChip(symbol: symbol ?? "circle.grid.2x2", tint: tone?.color ?? DS.Palette.teal, size: 28)
                Text(label).font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                    .lineLimit(2).minimumScaleFactor(0.85)
                Spacer(minLength: 0)
            }
            ValueWithUnit(value: value, unit: unit, font: DS.Typography.kpi, color: tone?.color ?? DS.Palette.ink)
            if let caption {
                Text(caption).font(.caption).foregroundStyle(DS.Palette.inkTertiary).lineLimit(3).fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, minHeight: 112, alignment: .topLeading)
        .dsCard(padding: DS.Spacing.m)
        .accessibilityElement(children: .combine)
    }
}

struct OpsKPIGrid<Content: View>: View {
    @ViewBuilder let content: () -> Content
    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 200), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) { content() }
    }
}

struct OpsRecommendationRow: View {
    let rec: OpsRecommendation

    var body: some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: OpsFmt.tone(rec.severity).symbol)
                .foregroundStyle(OpsFmt.tone(rec.severity).color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(rec.title).font(DS.Typography.body.weight(.semibold))
                    Spacer(minLength: DS.Spacing.xs)
                    StatusBadge(text: rec.category, tone: OpsFmt.tone(rec.severity))
                }
                Text(rec.reason).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                Label(rec.action, systemImage: "arrow.turn.down.right")
                    .font(DS.Typography.meta.weight(.medium)).foregroundStyle(DS.Palette.tealDeep).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(OpsFmt.tone(rec.severity).soft.opacity(0.55), in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .accessibilityElement(children: .combine)
    }
}

struct OpsUtilizationBar: View {
    let value: Double?
    var label: String = "Utilization"

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            HStack {
                Text(label).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                Spacer()
                Text(OpsFmt.pct(value)).font(DS.Typography.meta.weight(.semibold).monospacedDigit())
                    .foregroundStyle(OpsFmt.utilizationTone(value).color)
            }
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    Capsule().fill(DS.Palette.surfaceMuted)
                    Capsule().fill(OpsFmt.utilizationTone(value).color)
                        .frame(width: g.size.width * CGFloat(min(1.0, max(0.0, value ?? 0))))
                }
            }
            .frame(height: 8)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(label) \(OpsFmt.pct(value))")
    }
}

// MARK: Demand vs capacity (virtual site, hourly)

struct OpsDemandCapacityChart: View {
    let dvc: OpsDemandVsCapacity
    let forecasts: [OpsForecast]
    var title: String = "Demand vs available capacity"

    private struct Pt: Identifiable { let id: Date; let kwh: Double; let series: String }

    private var points: [Pt] {
        dvc.hours.compactMap { h in
            DateParser.parse(h.hourEndingUtc).map { Pt(id: $0, kwh: h.kwh, series: h.kind == "SIMULATED_LIVE" ? "New readings" : "Earlier readings") }
        }
    }

    private var targets: [(Date, OpsForecast)] {
        forecasts.compactMap { f in DateParser.parse(f.targetHourEnd).map { ($0, f) } }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(title, subtitle: "kWh per hour · dashed line = available capacity per hour · blue = forecast for each target hour with its likely range",
                          symbol: "gauge.with.needle")
            Chart {
                ForEach(points) { p in
                    LineMark(x: .value("Hour", p.id), y: .value("kWh", p.kwh), series: .value("Series", p.series))
                        .foregroundStyle(by: .value("Series", p.series))
                        .interpolationMethod(.monotone)
                }
                RuleMark(y: .value("Capacity", dvc.capacityKwhPerHour))
                    .foregroundStyle(DS.Palette.amber)
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 4]))
                    .annotation(position: .top, alignment: .leading) {
                        Text("Capacity \(OpsFmt.kwh(dvc.capacityKwhPerHour, digits: 2)) kWh/h").font(.caption2).foregroundStyle(DS.Palette.amber)
                    }
                ForEach(targets, id: \.0) { t in
                    RuleMark(x: .value("Target hour", t.0), yStart: .value("Lower", t.1.lowerKwh), yEnd: .value("Upper", t.1.upperKwh))
                        .foregroundStyle(DS.Palette.blue.opacity(0.5))
                        .lineStyle(StrokeStyle(lineWidth: 6, lineCap: .round))
                }
                ForEach(targets, id: \.0) { t in
                    PointMark(x: .value("Target hour", t.0), y: .value("Expected", t.1.p50Kwh))
                        .foregroundStyle(DS.Palette.blue)
                        .symbolSize(55)
                        .annotation(position: .top) { Text("in \(t.1.horizonHours) h").font(.caption2).foregroundStyle(DS.Palette.blue) }
                }
            }
            .chartForegroundStyleScale(["Earlier readings": DS.Palette.gray, "New readings": DS.Palette.teal])
            .chartYAxisLabel("kWh per hour", position: .leading)
            .frame(height: 230)
            Text("Each forecast covers one hour only; the three forecasts are not joined into a daily total.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }
}

// MARK: Operator settings

struct OperatorSettingsSheet: View {
    @EnvironmentObject private var ops: OperationsStore
    @Environment(\.dismiss) private var dismiss
    let isKU: Bool
    @State private var v: OperatorSettingsValues?
    @State private var tariffText = ""
    @State private var demandText = ""
    @State private var availabilityText = ""
    @State private var error: String?

    private let bases: [(String, String)] = [("HOURLY_AVERAGE_KW", "Hourly average (kW)"), ("SUBHOURLY_30MIN", "30-minute peak"),
                                             ("SUBHOURLY_15MIN", "15-minute peak"), ("OTHER", "Other / unknown")]

    var body: some View {
        Form {
            if v != nil {
                Section {
                    TextField("Not set", text: $tariffText).keyboardType(.decimalPad)
                    TextField("Source (e.g. utility contract 2026)", text: Binding(get: { v?.tariffSource ?? "" }, set: { v?.tariffSource = $0.isEmpty ? nil : $0 }))
                } header: { Text("Electricity tariff (AED per kWh)") } footer: {
                    Text("Cost estimates stay hidden (“Tariff not set”) until you enter your tariff.")
                }
                Section {
                    Stepper(value: Binding(get: { v?.emissionFactorKgPerKwh ?? 0.243 }, set: { v?.emissionFactorKgPerKwh = $0 }), in: 0...2, step: 0.001) {
                        Text("\(String(format: "%.3f", v?.emissionFactorKgPerKwh ?? 0)) kg CO₂e per kWh")
                    }
                    TextField("Year", value: Binding(get: { v?.emissionFactorYear }, set: { v?.emissionFactorYear = $0 }), format: .number)
                        .keyboardType(.numberPad)
                    TextField("Source", text: Binding(get: { v?.emissionFactorSource ?? "" }, set: { v?.emissionFactorSource = $0 }))
                } header: { Text("Emissions factor") } footer: {
                    Text("Default 0.243 kg CO₂e/kWh: a dated 2024 grid reference (documented estimate), not a verified current factor for every site. Edit it if you have a better source.")
                }
                Section {
                    Picker("Opens", selection: Binding(get: { v?.operatingStartHour ?? 0 }, set: { v?.operatingStartHour = $0 })) {
                        ForEach(0..<24, id: \.self) { Text(String(format: "%02d:00", $0)).tag($0) }
                    }
                    Picker("Closes", selection: Binding(get: { v?.operatingEndHour ?? 24 }, set: { v?.operatingEndHour = $0 })) {
                        ForEach(1...24, id: \.self) { Text($0 == 24 ? "24:00" : String(format: "%02d:00", $0)).tag($0) }
                    }
                } header: { Text("Operating hours (local)") } footer: {
                    Text("Utilization is energy delivered in operating hours ÷ (available capacity × operating hours). 00:00–24:00 means all day.")
                }
                Section {
                    TextField("Not set", text: $demandText).keyboardType(.decimalPad)
                    Picker("Peak measured as", selection: Binding(get: { v?.demandChargeBasis ?? "" }, set: { v?.demandChargeBasis = $0.isEmpty ? nil : $0 })) {
                        Text("Not set").tag("")
                        ForEach(bases, id: \.0) { Text($0.1).tag($0.0) }
                    }
                } header: { Text("Demand charge (AED per kW per month)") } footer: {
                    Text("Applied only when your utility measures peak demand on the same basis as EVision's estimate (hourly average). Otherwise it is shown as not applied.")
                }
                if isKU {
                    Section {
                        TextField("Not declared (nameplate)", text: $availabilityText).keyboardType(.decimalPad)
                    } header: { Text("Charger availability (0–1)") } footer: {
                        Text("Share of the time chargers are working. Leave empty to use nameplate capacity.")
                    }
                }
                if let error { Section { Text(error).foregroundStyle(DS.Palette.red) } }
            } else {
                ProgressView()
            }
        }
        .navigationTitle("Costs, emissions & hours")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { await save() } }.disabled(v == nil || ops.busy)
            }
        }
        .task {
            if let s = ops.settings.value?.values { load(s) }
        }
    }

    private func load(_ s: OperatorSettingsValues) {
        v = s
        tariffText = s.tariffAedPerKwh.map { String($0) } ?? ""
        demandText = s.demandChargeAedPerKwMonth.map { String($0) } ?? ""
        availabilityText = s.availability.map { String($0) } ?? ""
    }

    private func parse(_ t: String) -> (Bool, Double?) {
        let x = t.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
        if x.isEmpty { return (true, nil) }
        guard let d = Double(x) else { return (false, nil) }
        return (true, d)
    }

    private func save() async {
        guard var values = v else { return }
        let t = parse(tariffText), d = parse(demandText), a = parse(availabilityText)
        guard t.0, d.0, a.0 else { error = "Enter numbers only (use a dot for decimals)."; return }
        values.tariffAedPerKwh = t.1
        values.demandChargeAedPerKwMonth = d.1
        values.availability = isKU ? a.1 : values.availability
        if await ops.saveSettings(values) { dismiss() } else { error = ops.actionError }
    }
}

// MARK: Outlook tile (Home)

struct OpsOutlookTile: View {
    let summary: OpsOutlookSummary?
    let onOpen: () -> Void
    @State private var why: WhyDecisionSource?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("EV growth outlook", subtitle: summary.map { "\($0.name) · operator-declared scenario" } ?? "No saved scenario", symbol: "chart.line.uptrend.xyaxis.circle")
            if let s = summary {
                if let e = s.error {
                    Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.red)
                } else {
                    HStack {
                        StatusBadge(text: OpsFmt.decisionLabel(s.decision), tone: OpsFmt.decisionTone(s.decision))
                        if s.baselineStatus == "PROVISIONAL" { StatusBadge(text: "PROVISIONAL BASELINE", tone: .warning) }
                        Spacer()
                    }
                    if let y = s.pressureThresholdYear, let t = s.pressureThreshold {
                        Text("Baseline scenario passes \(OpsFmt.pct(t)) of charging capacity in \(String(y)).").font(DS.Typography.meta)
                    } else if s.pressureThreshold != nil {
                        Text("Baseline scenario stays below the capacity threshold over the planning horizon (or no load profile is set).").font(DS.Typography.meta)
                    }
                    if let e = s.annualKwhEnd, let y = s.endYear {
                        Text("Projected \(OpsFmt.kwh(e)) kWh in \(String(y)) (baseline scenario).").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    Text("Conditional on your assumptions — not a validated investment recommendation.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            } else {
                Text("Explore how EV adoption could change future charging demand and capacity needs.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            HStack {
                Button(action: onOpen) { Label(summary == nil ? "Create a growth scenario" : "Open outlook", systemImage: "arrow.right.circle") }
                    .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
                if let s = summary, s.error == nil {
                    Button { why = .scenario(s.scenarioId) } label: { Label("Why this decision?", systemImage: "questionmark.bubble") }
                        .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
                }
            }
        }
        .dsCard()
        .adaptiveSheet(item: $why) { src in NavigationStack { WhyDecisionSheet(source: src) } }
    }
}
