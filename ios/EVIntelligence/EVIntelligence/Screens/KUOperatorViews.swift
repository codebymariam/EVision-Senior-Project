import Charts
import SwiftUI

// MARK: - v19.0 KU operator components (monthly Facilities data; nothing estimated is shown as measured)

struct KUOpsKPIs: View {
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var ku: KUStore
    @State private var showSettings = false

    var body: some View {
        Group {
            if let o = ops.kuOps.value, o.campus == ku.campus, o.available, let l = o.latest {
                let co2 = OpsFmt.co2(l.co2Kg)
                OpsKPIGrid {
                    OpsKPITile(label: "Energy · \(MonthKey.label(l.month))", value: Fmt.energy(l.kwh), unit: "kWh",
                               caption: change(l), symbol: "bolt.fill")
                    if let y = o.last12 {
                        OpsKPITile(label: y.complete ? "Last 12 months" : "Last \(y.months) months", value: Fmt.energy(y.kwh), unit: "kWh",
                                   caption: "\(MonthKey.label(y.from)) – \(MonthKey.label(y.to))", symbol: "calendar")
                    }
                    if let row = ku.selectedRow, ku.forecast.value?.available == true {
                        OpsKPITile(label: "Forecast · \(row.targetLabel)", value: Fmt.energy(row.p50Kwh), unit: "kWh",
                                   caption: "Likely \(Fmt.energyRange(row.intervalLoKwh, row.intervalHiKwh)) kWh", symbol: "chart.line.uptrend.xyaxis")
                    }
                    OpsKPITile(label: "Average utilization · \(MonthKey.label(l.month))", value: OpsFmt.pct(l.utilization),
                               caption: o.capacity.map { "of \(Fmt.energy($0.availableKw)) kW \($0.evidence == "VERIFIED" ? "metered chargers" : "mapped chargers (conditional)") — not peak use" },
                               tone: OpsFmt.utilizationTone(l.utilization), symbol: "gauge.with.dots.needle.50percent")
                    OpsKPITile(label: "Estimated CO₂e · \(MonthKey.label(l.month))", value: co2.0, unit: co2.1,
                               caption: "From charging electricity (measured monthly energy) · \(o.settings.labels.emissions)", symbol: "leaf")
                    Button { showSettings = true } label: {
                        OpsKPITile(label: "Electricity cost · \(MonthKey.label(l.month))", value: l.costAed.map { OpsFmt.aed($0) } ?? "Tariff not set",
                                   unit: l.costAed == nil ? nil : "AED", caption: l.costAed == nil ? "Tap to enter your tariff" : o.settings.labels.tariff,
                                   symbol: "banknote")
                    }
                    .buttonStyle(.plain)
                }
                if let note = o.modeNote { WarningBanner(tone: .info, title: "Replay", message: note) }
                Text("\(o.scopeLabel) · \(o.dataQuality?.coverageNote ?? "")").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                    .fixedSize(horizontal: false, vertical: true)
            } else if let err = ops.kuOps.errorMessage {
                WarningBanner(tone: .warning, title: "Operational summary unavailable", message: err)
            } else if let o = ops.kuOps.value, !o.available {
                WarningBanner(tone: .info, title: "No monthly energy yet", message: o.reason)
            } else {
                LoadingCard(message: "Loading campus summary…")
            }
        }
        .sheet(isPresented: $showSettings) { NavigationStack { OperatorSettingsSheet(isKU: true) } }
        // Replay steps change which months are visible: refresh the operator summary with the same clock.
        .task(id: "\(ku.campus)|\(ku.forecast.value?.mode ?? "")|\(ku.forecast.value?.history.last?.month ?? "")|\(ku.forecast.value?.observedAfter.count ?? 0)") {
            await ops.refreshOperations()
        }
    }

    private func change(_ l: KUOpsLatest) -> String {
        var parts: [String] = []
        if let p = l.changeVsPreviousPct { parts.append(String(format: "%+.0f%% vs previous month", p)) }
        if let y = l.changeVsLastYearPct { parts.append(String(format: "%+.0f%% vs a year earlier", y)) }
        return parts.isEmpty ? "Measured (Facilities meters)" : parts.joined(separator: " · ")
    }
}

struct KUOpsAlertsCard: View {
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        let items = (ops.kuOps.value?.recommendations ?? [])
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack {
                SectionHeader("Key alerts", subtitle: items.isEmpty ? "Nothing needs attention" : counted(items.count, "item"), symbol: "bell")
                Button("All alerts") { app.selectedTab = .alerts }.font(DS.Typography.meta)
            }
            ForEach(items.prefix(3)) { OpsRecommendationRow(rec: $0) }
        }
        .dsCard()
    }
}

struct KUCostCO2Card: View {
    enum Mode { case both, cost, co2 }
    let o: KUOperations
    let onEdit: () -> Void
    var mode: Mode = .both

    private var rows: [(Date, KUOpsMonth)] { (o.series ?? []).suffix(24).compactMap { m in MonthKey.date(m.month).map { ($0, m) } } }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(mode == .cost ? "Electricity cost" : (mode == .co2 ? "Estimated CO₂e" : "Cost & estimated CO₂e"),
                          subtitle: "Monthly estimates from measured energy", symbol: mode == .cost ? "banknote" : "leaf")
            if let y = o.last12 {
                HStack(alignment: .top) {
                    let c = OpsFmt.co2(y.co2Kg)
                    if mode != .cost {
                        MetricTile(label: "Estimated CO₂e, \(y.complete ? "last 12 months" : "last \(y.months) months")", value: c.0, unit: c.1, caption: o.settings.labels.emissions)
                    }
                    if mode != .co2 {
                        MetricTile(label: "Electricity cost, \(y.complete ? "last 12 months" : "last \(y.months) months")", value: y.costAed.map { OpsFmt.aed($0) } ?? "Tariff not set",
                                   unit: y.costAed == nil ? nil : "AED", caption: o.settings.labels.tariff)
                    }
                }
            }
            if mode == .cost {
                Text("KU charging is not billed in these sources, so no revenue or margin is shown.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            if o.co2 == nil && mode != .cost {
                Chart(rows, id: \.1.month) { r in
                    BarMark(x: .value("Month", r.0, unit: .month), y: .value("t CO₂e", (r.1.co2Kg ?? 0) / 1000)).foregroundStyle(DS.Palette.emerald)
                }
                .chartYAxisLabel("t CO₂e per month", position: .leading)
                .frame(height: 170)
            }
            Text("Demand charges are not estimated: monthly data has no peak-demand information.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            Button(action: onEdit) { Label("Edit tariff & emissions factor", systemImage: "pencil") }.buttonStyle(.bordered).tint(DS.Palette.tealDeep)
        }
        .dsCard()
        // v19.2: historical (measured monthly) / forecast months / scenario — kept separate, monthly only.
        if let co2 = o.co2, mode != .cost { CO2CategoriesView(co2: co2) }
    }
}

struct KUUtilizationCard: View {
    let o: KUOperations

    private var rows: [(Date, KUOpsMonth)] { (o.series ?? []).suffix(24).compactMap { m in MonthKey.date(m.month).map { ($0, m) } } }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Charger utilization", subtitle: o.utilizationDefinition, symbol: "gauge.with.dots.needle.50percent")
                if let c = o.capacity { StatusBadge(text: c.evidence, tone: c.evidence == "VERIFIED" ? .healthy : .warning) }
            }
            Chart(rows, id: \.1.month) { r in
                BarMark(x: .value("Month", r.0, unit: .month), y: .value("Utilization", r.1.utilization ?? 0)).foregroundStyle(DS.Palette.teal)
            }
            .chartYAxisLabel("Average utilization", position: .leading)
            .frame(height: 170)
            if let c = o.capacity {
                KeyValueRow(label: "Capacity basis", value: c.basis)
                KeyValueRow(label: "Chargers in scope", value: "\(c.coveredAssets) of \(c.listedAssets) listed")
                KeyValueRow(label: "Available power", value: "\(Fmt.energy(c.availableKw)) kW · \(c.availabilityLabel)")
                KeyValueRow(label: "Electrical limit", value: c.electricalLimitLabel)
            }
            if let y = o.last12?.averageUtilization {
                Text("12-month average: \(OpsFmt.pct(y)). Monthly averages hide peaks — busy hours can be far higher.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
    }
}
