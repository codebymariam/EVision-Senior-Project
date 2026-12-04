import SwiftUI

/// Scenario tools that replace dead ends: concurrency, occupancy, electrical capacity and
/// cost sensitivity. Every result is SCENARIO evidence with editable assumptions.
struct ScenarioToolsView: View {
    enum Tool: String, CaseIterable, Identifiable {
        case concurrency = "Concurrency"
        case occupancy = "Occupancy"
        case electrical = "Electrical"
        case cost = "Cost (+1/+2/+4)"
        var id: String { rawValue }
    }

    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss
    @State var tool: Tool = .concurrency
    @State private var fullCampus = true
    @State private var values: [String: String] = [:]
    @State private var concurrency: LoadState<KUConcurrency> = .idle
    @State private var occupancy: LoadState<KUOccupancy> = .idle
    @State private var electrical: LoadState<KUElectrical> = .idle
    @State private var costs: LoadState<KUCostBatch> = .idle
    @State private var assumedKw = ""
    @State private var typeId: String?
    @State private var hardware = ""
    @State private var installation = ""
    @State private var upgrade = ""
    @State private var maintenance = ""

    private var basis: String { fullCampus && (ku.coverage.value?.assets.unmetered ?? 0) > 0 ? "FULL_CAMPUS_ESTIMATED" : "METERED" }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                Picker("Tool", selection: $tool) {
                    ForEach(Tool.allCases) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                WarningBanner(tone: .warning, title: "SCENARIO — assumption-driven",
                              message: "Monthly kWh cannot measure concurrency, occupancy or feeder load. These tools apply an explicit session model you can edit; results are never measurements.")
                if (ku.coverage.value?.assets.unmetered ?? 0) > 0 {
                    Toggle(isOn: $fullCampus) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Use estimated full-campus demand").font(DS.Typography.meta.weight(.semibold))
                            Text(fullCampus ? "Metered forecast + INFERRED unmetered chargers, all listed assets" : "Metered demand and metered assets only")
                                .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    .tint(DS.Palette.teal)
                }
                switch tool {
                case .concurrency: concurrencySection
                case .occupancy: occupancySection
                case .electrical: electricalSection
                case .cost: costSection
                }
            }
            .padding()
        }
        .background(DS.Palette.background)
        .navigationTitle("Scenario tools")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .onAppear { if typeId == nil { typeId = ku.whatIfOptions.value?.chargerTypes.first?.typeId } }
    }

    // MARK: Assumption editor

    private func assumptionFields(_ rows: [KUScenarioAssumption]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Text("Assumptions (editable)").font(DS.Typography.meta.weight(.semibold))
            ForEach(rows) { row in
                HStack {
                    VStack(alignment: .leading, spacing: 0) {
                        Text(row.label).font(.caption)
                        Text(row.classification).font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    Spacer()
                    TextField(KUValue.number(row.value).display, text: binding(row.key))
                        .keyboardType(.decimalPad)
                        .multilineTextAlignment(.trailing)
                        .frame(maxWidth: 90)
                        .textFieldStyle(.dsField)
                }
            }
        }
    }

    private func binding(_ key: String) -> Binding<String> {
        Binding(get: { values[key] ?? "" }, set: { values[key] = $0 })
    }

    private var parsedAssumptions: [String: Double]? {
        var out: [String: Double] = [:]
        for (key, text) in values {
            if let value = Double(text.replacingOccurrences(of: ",", with: ".")), value > 0 { out[key] = value }
        }
        return out.isEmpty ? nil : out
    }

    // MARK: Concurrency

    private var concurrencySection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            Button { Task { concurrency = .loading; concurrency = await ku.concurrency(basis: basis, assumptions: parsedAssumptions) } } label: {
                Label("Run concurrency scenario", systemImage: "play.fill")
            }
            .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
            if let result = concurrency.value {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack { Text(result.label).font(DS.Typography.section); Spacer(); EvidenceLevelBadge(level: result.evidence) }
                    Text(result.not).font(.caption).foregroundStyle(DS.Palette.red)
                    caseTable(cases: result.cases, rows: [
                        ("Sessions / day", { String(format: "%.1f", $0.sessionsPerDay) }),
                        ("Average simultaneous", { String(format: "%.1f", $0.averageSimultaneous) }),
                        ("Busiest moment (chargers)", { "\($0.peakSimultaneousChargers)" }),
                        ("\(result.powerLabel) (kW)", { Fmt.energy($0.scenarioPeakPowerKw) }),
                    ])
                    Text("Compared with \(result.listedAssets) listed assets — \(result.portsNote)").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    Text(result.method).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                    if let basis = result.demandBasis { Text("Demand: \(basis)").font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
                    assumptionFields(result.assumptions)
                }
                .dsCard()
            } else if let error = concurrency.errorMessage {
                WarningBanner(tone: .critical, title: "Scenario not run", message: error)
            }
        }
    }

    private func caseTable(cases: [String: KUConcCase], rows: [(String, (KUConcCase) -> String)]) -> some View {
        Grid(alignment: .leading, horizontalSpacing: DS.Spacing.s, verticalSpacing: 4) {
            GridRow {
                Text("").font(.caption)
                Text("Low").font(.caption.weight(.semibold))
                Text("Expected").font(.caption.weight(.semibold))
                Text("High").font(.caption.weight(.semibold))
            }
            ForEach(rows.indices, id: \.self) { i in
                GridRow {
                    Text(rows[i].0).font(.caption)
                    Text(cases["low"].map(rows[i].1) ?? "—").font(.caption.monospacedDigit())
                    Text(cases["expected"].map(rows[i].1) ?? "—").font(.caption.monospacedDigit())
                    Text(cases["high"].map(rows[i].1) ?? "—").font(.caption.monospacedDigit())
                }
            }
        }
    }

    // MARK: Occupancy

    private var occupancySection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            Button { Task { occupancy = .loading; occupancy = await ku.occupancy(basis: basis, assumptions: parsedAssumptions) } } label: {
                Label("Estimate occupancy scenario", systemImage: "play.fill")
            }
            .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
            if let result = occupancy.value {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack { Text(result.label).font(DS.Typography.section); Spacer(); EvidenceLevelBadge(level: result.evidence) }
                    Grid(alignment: .leading, horizontalSpacing: DS.Spacing.s, verticalSpacing: 4) {
                        GridRow {
                            Text("").font(.caption)
                            Text("Low").font(.caption.weight(.semibold))
                            Text("Expected").font(.caption.weight(.semibold))
                            Text("High").font(.caption.weight(.semibold))
                        }
                        occRow("Sessions / month", result) { String(format: "%.0f", $0.sessionsPerMonth) }
                        occRow("Occupied charger-hours", result) { String(format: "%.0f", $0.occupiedChargerHours) }
                        occRow("Utilisation", result) { Fmt.percent($0.utilisation) }
                    }
                    if let warning = result.consistencyWarning {
                        WarningBanner(tone: .warning, title: "Assumptions look inconsistent", message: warning)
                    }
                    Text(result.method).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                    assumptionFields(result.assumptions)
                }
                .dsCard()
            } else if let error = occupancy.errorMessage {
                WarningBanner(tone: .critical, title: "Scenario not run", message: error)
            }
        }
    }

    private func occRow(_ title: String, _ result: KUOccupancy, _ text: @escaping (KUOccCase) -> String) -> some View {
        GridRow {
            Text(title).font(.caption)
            Text(result.cases["low"].map(text) ?? "—").font(.caption.monospacedDigit())
            Text(result.cases["expected"].map(text) ?? "—").font(.caption.monospacedDigit())
            Text(result.cases["high"].map(text) ?? "—").font(.caption.monospacedDigit())
        }
    }

    // MARK: Electrical

    private var electricalSection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                Text("Assumed available EV capacity (kW, optional)").font(.caption)
                Spacer()
                TextField("e.g. 200", text: $assumedKw).keyboardType(.decimalPad).frame(maxWidth: 100).textFieldStyle(.dsField)
            }
            Button { Task { electrical = .loading; electrical = await ku.electrical(basis: basis, assumedKw: Double(assumedKw)) } } label: {
                Label("Run electrical-capacity sensitivity", systemImage: "play.fill")
            }
            .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
            if let result = electrical.value {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack { Text(result.label).font(DS.Typography.section); Spacer(); EvidenceLevelBadge(level: result.evidence) }
                    KeyValueRow(label: "Verified feeder / transformer limit", value: result.verifiedLimitEvidence)
                    Text(result.note).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    ForEach(result.cases) { item in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text("\(item.name) · \(Fmt.energy(item.availableKw)) kW").font(DS.Typography.meta.weight(.semibold))
                                Spacer()
                                StatusBadge(text: item.status["high"] ?? "—", tone: item.status["high"] == "EXCEEDS" ? .critical : .healthy)
                            }
                            Text(item.basis).font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                            Text("Headroom vs scenario peak power: low \(Fmt.energy(item.headroomKw["low"])) · expected \(Fmt.energy(item.headroomKw["expected"])) · high \(Fmt.energy(item.headroomKw["high"])) kW")
                                .font(.caption.monospacedDigit())
                        }
                        Divider()
                    }
                }
                .dsCard()
            } else if let error = electrical.errorMessage {
                WarningBanner(tone: .critical, title: "Scenario not run", message: error)
            }
        }
    }

    // MARK: Cost sensitivity (+1 / +2 / +4)

    private var costSection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            if let types = ku.whatIfOptions.value?.chargerTypes, !types.isEmpty {
                Picker("Charger type", selection: Binding(get: { typeId ?? types[0].typeId }, set: { typeId = $0 })) {
                    ForEach(types) { Text($0.title).tag($0.typeId) }
                }
            }
            costField("Hardware per charger (AED)", $hardware)
            costField("Installation per charger (AED)", $installation)
            costField("Electrical upgrade per charger (AED)", $upgrade)
            costField("Annual maintenance per charger (AED/yr)", $maintenance)
            Button {
                Task {
                    costs = .loading
                    var c: [String: Double] = [:]
                    if let v = Double(hardware) { c["hardware_aed"] = v }
                    if let v = Double(installation) { c["installation_aed"] = v }
                    if let v = Double(upgrade) { c["electrical_upgrade_aed"] = v }
                    if let v = Double(maintenance) { c["annual_maintenance_aed"] = v }
                    costs = await ku.costBatch(typeId: typeId, counts: [1, 2, 4], costs: c, demandScope: basis)
                }
            } label: { Label("Compare +1 / +2 / +4 chargers", systemImage: "play.fill") }
            .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
            if let result = costs.value {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack { Text(result.label).font(DS.Typography.section); Spacer(); EvidenceLevelBadge(level: result.evidence) }
                    ForEach(result.rows) { row in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text("+\(row.added) charger\(row.added > 1 ? "s" : "")").font(DS.Typography.meta.weight(.semibold))
                                Spacer()
                                Text(row.decisionImpact ?? "—").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.tealDeep)
                            }
                            Text("Capital: \(row.cost.capitalAed.map { "AED " + Fmt.energy($0) } ?? "UNKNOWN (enter costs)") · lifecycle \(row.cost.lifecycleAed.map { "AED " + Fmt.energy($0) } ?? "—")")
                                .font(.caption.monospacedDigit())
                            Text("CVaR shortfall \(Fmt.energy(row.cvarCurrentKwh)) → \(Fmt.energy(row.cvarScenarioKwh)) kWh · utilisation \(Fmt.percent(row.utilisationCurrent)) → \(Fmt.percent(row.utilisationScenario))")
                                .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                            if let perKwh = row.costPerKwhCvarReductionAed {
                                Text("AED \(Fmt.energy(perKwh)) per kWh of tail-shortfall reduction").font(.caption2)
                            }
                        }
                        Divider()
                    }
                    Text(result.note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                }
                .dsCard()
            } else if let error = costs.errorMessage {
                WarningBanner(tone: .critical, title: "Scenario not run", message: error)
            }
        }
    }

    private func costField(_ title: String, _ text: Binding<String>) -> some View {
        HStack {
            Text(title).font(.caption)
            Spacer()
            TextField("UNKNOWN", text: text).keyboardType(.decimalPad).frame(maxWidth: 110).textFieldStyle(.dsField)
        }
    }
}
