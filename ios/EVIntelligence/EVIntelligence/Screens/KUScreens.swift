import Charts
import SwiftUI

// MARK: - KU Home: Demand → Forecast → Infrastructure → Decision

struct KUHomeView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var ku: KUStore
    @EnvironmentObject private var ops: OperationsStore
    @AppStorage("kuInsightsGroup") private var kuInsightsGroup = InsightGroup.demand.rawValue
    @State private var explainTarget: KUSheetTarget?
    @State private var showWhatIf = false
    @State private var showTools = false

    var body: some View {
        ScreenScaffold(title: "Home", subtitle: "Khalifa University — \(ku.campusName) · EV charging overview", content: { wide in
            KUWorkspaceBar()
            statusStrip
            KUOpsKPIs()
            if let note = ku.forecast.value?.replayNote {
                WarningBanner(tone: .warning, title: "Short-history replay", message: note)
            }
            if let view = ku.forecast.value, view.isShortHistory {
                ShortHistorySourceCard(view: view, onScenarioTools: { showTools = true })
            } else if forecastUnavailable, let reason = ku.forecast.value?.reason {
                WarningBanner(tone: .info, title: "Demand forecast: Unavailable", message: reason)
            }
            AdaptiveColumns(wide: wide) {
                demandSection
                if let coverage = ku.coverage.value { DataCoverageCard(coverage: coverage, compact: true) }
                forecastSection
            } secondary: {
                KUOpsAlertsCard()
                infrastructureSection
                decisionSection
                OpsOutlookTile(summary: ops.kuOps.value?.outlook) { kuInsightsGroup = InsightGroup.planning.rawValue; app.selectedTab = .insights }
            }
        }, onRefresh: { await ku.refresh(full: true); await ops.refreshOperations() })
        .adaptiveSheet(item: $explainTarget) { target in
            NavigationStack { ModelExplanationSheet(targetMonth: target.month) }
        }
        .adaptiveSheet(isPresented: $showWhatIf) { NavigationStack { WhatIfAnalysisView() } }
        .adaptiveSheet(isPresented: $showTools) { NavigationStack { ScenarioToolsView() } }
        .task { if ku.context.value == nil { await ku.refresh(full: true) } }
    }

    private var forecastUnavailable: Bool { ku.forecast.value.map { !$0.available } ?? false }

    private var statusStrip: some View {
        SourceStatusView(
            tone: ku.forecast.errorMessage != nil ? .critical : .healthy,
            title: ku.forecast.errorMessage != nil ? "KU data unavailable" : (ku.forecast.value?.sourceLabel ?? "Loading KU data"),
            items: [
                ku.campusInfo.map { "\($0.data.months) complete months · \($0.data.scopeLabel)" } ?? "—",
                ku.campusInfo?.data.lastMonth.map { "Latest month \(MonthKey.label($0))" } ?? "No monthly data",
                "Monthly facilities data — no real-time KU telemetry",
            ]
        )
    }

    @ViewBuilder
    private var demandSection: some View {
        if let view = ku.forecast.value {
            DemandTrendCard(view: view) { app.selectedTab = .insights }
        } else if let error = ku.forecast.errorMessage {
            EmptyStateView(symbol: "externaldrive.badge.exclamationmark", title: "KU monthly data unavailable", message: error, tone: .critical).dsCard()
        } else {
            LoadingCard(message: "Loading KU monthly energy…")
        }
    }

    @ViewBuilder
    private var forecastSection: some View {
        if let view = ku.forecast.value, view.available, let run = view.run {
            if let row = ku.selectedRow {
                ForecastHeroCard(
                    horizonLabel: Fmt.monthHorizon(row.horizonMonths),
                    targetText: row.targetLabel,
                    issuedText: "vintage \(MonthKey.label(run.forecastVintage))",
                    p50: row.p50Kwh, lower: row.intervalLoKwh, upper: row.intervalHiKwh,
                    intervalLabel: view.isShortHistory ? "Widened short-history range (not calibrated)" : "Empirical 80% interval (rolling validation errors)",
                    sourceText: view.isShortHistory ? "KU FORECAST · \(view.methodClass ?? "SHORT-HISTORY ESTIMATE") · \(run.nTrainingMonths) months · ESTIMATED"
                                                    : "KU FORECAST · \(run.nTrainingMonths) training months · ESTIMATED",
                    horizonPicker: AnyView(MonthHorizonPicker()),
                    monthly: true,
                    modelBadge: AnyView(ForecastModelBadge(name: run.selectedName, family: run.family, hybridWon: run.hybridWon,
                                                           caption: view.isShortHistory ? "SHORT-HISTORY · SOURCE \(view.forecastSource ?? "—")" : "FORECAST MODEL · AUTO BEST")),
                    explainTitle: "Why?",
                    onExplain: { explainTarget = KUSheetTarget(month: row.targetMonth) }
                )
            } else {
                EmptyStateView(symbol: "calendar", title: "No forecast for this horizon", message: "Choose another target month.").dsCard()
            }
            if let quality = view.evidenceQuality {
                HStack { EvidenceQualityBadge(quality: quality); Spacer() }
            }
        } else if ku.forecast.value != nil {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                Label("Forecast", systemImage: "chart.line.uptrend.xyaxis").font(DS.Typography.section)
                Text("Demand forecast").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                Text("Unavailable").font(DS.Typography.kpi).foregroundStyle(DS.Palette.inkSecondary)
                Text(ku.forecast.value?.reason ?? "").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                Text("Infrastructure inventory is still shown. EVision never invents monthly energy.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                Button { showTools = true } label: { Label("Use scenario tools instead", systemImage: "flask") }
                    .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
            }
            .dsContainer()
        }
    }

    @ViewBuilder
    private var infrastructureSection: some View {
        if let summary = ku.campusInfo?.inventory {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack(alignment: .top) {
                    SectionHeader("Infrastructure", subtitle: "KU INFRASTRUCTURE — VERIFIED INVENTORY", symbol: "ev.charger")
                    InfrastructureEvidenceBadge(status: "VERIFIED")
                }
                HStack(alignment: .top) {
                    MetricTile(label: "Verified listed assets", value: "\(summary.listedAssets)", caption: "\(summary.meteredAssets) metered · ports UNKNOWN")
                    MetricTile(label: "Listed kW (sum)", value: Fmt.energy(summary.listedKwTotal), unit: "kW", caption: "nameplate, not feeder rating")
                }
                KeyValueRow(label: "Electrical limit", value: summary.electricalLimitEvidence)
                KeyValueRow(label: "Cost evidence", value: summary.costEvidence)
                Button { app.selectedTab = .insights } label: { Label("View inventory", systemImage: "list.bullet.rectangle") }
                    .buttonStyle(.bordered)
                    .tint(DS.Palette.tealDeep)
            }
            .dsCard()
        }
    }

    @ViewBuilder
    private var decisionSection: some View {
        if let rec = ku.recommendation.value {
            RecommendationCard(rec: rec, compact: true, onWhatIf: forecastUnavailable ? nil : { showWhatIf = true },
                               onScenarioTools: { showTools = true })
        } else if let decision = ku.decision.value {
            DecisionExplanationCard(action: decision.action, explanation: decision.explanation, reason: decision.reason,
                                    forecastSource: decision.forecastSource, compact: true,
                                    onWhatIf: forecastUnavailable ? nil : { showWhatIf = true })
        } else if let error = ku.decision.errorMessage {
            WarningBanner(tone: .critical, title: "Decision unavailable", message: error)
        }
    }
}

struct KUSheetTarget: Identifiable, Hashable {
    let month: String
    var model: String? = nil
    var id: String { "\(month)-\(model ?? "")" }
}

// MARK: - KU Live → "KU Monthly Monitoring" (no real-time telemetry implied)

struct KULiveView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var ku: KUStore

    var body: some View {
        ScreenScaffold(title: "KU Monthly Monitoring", subtitle: subtitle, content: { wide in
            KUWorkspaceBar()
            if let view = ku.forecast.value {
                if view.mode == "REPLAY" || view.mode == "SIMULATED_FUTURE" {
                    KUReplayControlCard(view: view)
                } else {
                    latestCard(view)
                    if view.available {
                        WarningBanner(tone: .info, title: "Want to test the forecast honestly?",
                                      message: "Switch Mode to Replay: choose a cutoff, the later months are hidden server-side, and each “Next month” reveals one replayed actual against the frozen (or rolling) forecast.")
                    }
                }
                AdaptiveColumns(wide: wide) {
                    KUForecastChartCard(view: view, title: view.mode == "HISTORICAL" ? "Monthly energy and forecast" : "Forecast vs revealed months")
                } secondary: {
                    monthTable(view)
                }
            } else if let error = ku.forecast.errorMessage {
                EmptyStateView(symbol: "wifi.exclamationmark", title: "KU monthly data unavailable", message: error, tone: .critical).dsCard()
            } else {
                LoadingCard(message: "Loading KU monthly data…")
            }
            legacyTelemetry
        }, onRefresh: { await ku.refresh(full: false) })
        .task { if ku.context.value == nil { await ku.refresh(full: true) } }
    }

    private var subtitle: String {
        switch ku.mode {
        case .historical: return "Latest KU monthly data · KU MONTHLY MEASURED"
        case .replay: return "KU MONTHLY HISTORICAL REPLAY — later months hidden until revealed"
        case .simulated: return "KU SIMULATED FUTURE — synthetic months for testing, never measured"
        }
    }

    private func latestCard(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                EvidenceModeBadge(mode: .kuMonthlyMeasured)
                Spacer()
                Text(view.scopeLabel).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let last = view.history.last {
                Text("Latest measured month · \(MonthKey.label(last.month))").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                ValueWithUnit(value: Fmt.energy(last.kwh), unit: "kWh", font: DS.Typography.hero)
                HStack(alignment: .top) {
                    let previous = view.history.dropLast().last
                    MetricTile(label: "Previous month", value: Fmt.energy(previous?.kwh), unit: "kWh", caption: MonthKey.label(previous?.month))
                    let lastYear = view.history.first { $0.month == yearBefore(last.month) }
                    MetricTile(label: "Same month last year", value: Fmt.energy(lastYear?.kwh), unit: lastYear == nil ? nil : "kWh",
                               caption: lastYear == nil ? "Not in the series" : MonthKey.label(lastYear?.month))
                }
                Text("Monthly totals from facilities meter readings. There is no real-time charger telemetry for KU; nothing here is LIVE.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            } else {
                EmptyStateView(symbol: "calendar.badge.exclamationmark", title: "No monthly energy series",
                               message: view.reason ?? "No historical monthly energy series has been imported.")
            }
        }
        .dsContainer()
    }

    private func yearBefore(_ month: String) -> String {
        let parts = month.split(separator: "-")
        guard parts.count == 2, let year = Int(parts[0]) else { return month }
        return "\(year - 1)-\(parts[1])"
    }

    private func monthTable(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Months", subtitle: "Newest first · each row keeps its source label", symbol: "list.bullet")
            ForEach(view.observedAfter.reversed()) { item in
                TimelineRow(time: MonthKey.label(item.month), value: "\(Fmt.energy(item.kwh)) kWh", badge: item.label.uppercased(),
                            tone: item.kind == "SIMULATED_OBSERVED" ? .warning : .info)
            }
            ForEach(view.history.suffix(18).reversed()) { item in
                TimelineRow(time: MonthKey.label(item.month), value: "\(Fmt.energy(item.kwh)) kWh", badge: "MEASURED", tone: .healthy)
            }
            if !view.excludedMonths.isEmpty {
                Divider()
                Text("Excluded (not imputed)").font(DS.Typography.meta.weight(.semibold))
                ForEach(view.excludedMonths) { item in
                    TimelineRow(time: MonthKey.label(item.month), value: item.flags.joined(separator: ", ").replacingOccurrences(of: "_", with: " ").lowercased(),
                                badge: item.reason.replacingOccurrences(of: "_", with: " "), tone: .neutral)
                }
            }
        }
        .dsCard()
    }

    private var legacyTelemetry: some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                Text("Readings posted to the legacy ingestion API keep their declared source mode (badge on each row). They are diagnostics only and are not used by the KU monthly forecast.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                if app.measurements.isEmpty {
                    Text("No accepted reading.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    ForEach(app.measurements.prefix(15)) { item in
                        TimelineRow(time: DateParser.shortDate(item.timestamp), value: "\(Fmt.kwh(item.powerKw)) kW",
                                    badge: DataModeKind.from(item.dataMode).rawValue, tone: DataModeKind.from(item.dataMode).tone)
                    }
                }
            }
            .padding(.top, DS.Spacing.xs)
        } label: {
            Label("Legacy telemetry ingestion (diagnostics)", systemImage: "antenna.radiowaves.left.and.right")
                .font(DS.Typography.meta.weight(.semibold))
        }
        .dsCard()
    }
}

// MARK: - KU Insights — the analytical center

enum KUInsightSection: String, CaseIterable, Identifiable {
    case all = "All"
    case demand = "Demand trends"
    case coverage = "Coverage"
    case performance = "Forecast vs actual"
    case uncertainty = "Uncertainty"
    case utilization = "Utilization"
    case sustainability = "Cost & CO₂"
    case outlook = "EV growth outlook"
    case infrastructure = "Infrastructure"
    case hierarchy = "Meters & chargers"
    case scenarios = "Scenario tools"
    case whatIf = "What-If"
    case decision = "Decision support"
    // Research & Validation (Settings) only
    case modelLab = "Model Lab"
    case explain = "Explain forecast"
    case change = "Forecast change"
    case transfer = "Transfer & data scarcity"
    case provenance = "Provenance"
    var id: String { rawValue }

    static let research: Set<KUInsightSection> = [.modelLab, .explain, .change, .transfer, .provenance]

    /// v20.0 operator grouping. Inventory and meters live in the Infrastructure tab (each asset is shown once).
    var group: InsightGroup? {
        switch self {
        case .demand, .coverage: return .demand
        case .performance, .uncertainty: return .forecasting
        case .utilization: return .chargers
        case .sustainability: return .sustainability
        case .outlook, .scenarios, .whatIf, .decision: return .planning
        default: return nil
        }
    }
    static func cases(research: Bool) -> [KUInsightSection] {
        allCases.filter { $0 == .all || (research ? Self.research.contains($0) : !Self.research.contains($0)) }
    }
}

struct KUInsightsView: View {
    @EnvironmentObject private var ku: KUStore
    @EnvironmentObject private var ops: OperationsStore
    /// false = operator Insights tab; true = Research & Validation (model diagnostics, provenance, transfer study).
    var researchMode: Bool = false
    @AppStorage("kuInsightsSection") private var storedSection = KUInsightSection.all.rawValue
    @AppStorage("kuInsightsGroup") private var storedGroup = InsightGroup.demand.rawValue
    @State private var researchSection: KUInsightSection = .all
    private var group: InsightGroup { InsightGroup(rawValue: storedGroup) ?? .demand }
    @State private var showSettings = false
    private var section: KUInsightSection {
        get { researchMode ? researchSection : (KUInsightSection(rawValue: storedSection).flatMap { KUInsightSection.research.contains($0) ? nil : $0 } ?? .all) }
    }
    @State private var explainTarget: KUSheetTarget?
    @State private var changeTarget: KUSheetTarget?
    @State private var showWhatIf = false
    @State private var showCompare = false
    @State private var showEvidence = false
    @State private var showTools = false

    var body: some View {
        ScreenScaffold(title: researchMode ? "Research & Validation" : "Insights",
                       subtitle: researchMode ? "\(ku.campusName) · model diagnostics, provenance and transfer research"
                                              : "\(ku.campusName) · demand, capacity, sustainability and planning", content: { wide in
            KUWorkspaceBar()
            if researchMode {
                sectionPicker
            } else {
                GroupTabBar(tabs: InsightGroup.allCases.map { GroupTab(id: $0, title: $0.title, symbol: $0.symbol) },
                            selection: Binding(get: { group }, set: { storedGroup = $0.rawValue }))
            }
            if !researchMode && group == .planning {
                OutlookSectionView()
            }
            if !researchMode && group == .finance, let o = ops.kuOps.value, o.campus == ku.campus, o.available {
                KUCostCO2Card(o: o, onEdit: { showSettings = true }, mode: .cost)
            } else if !researchMode && group == .finance {
                LoadingSkeleton(rows: 2)
            }
            if let view = ku.forecast.value {
                content(view, wide: wide)
            } else if let error = ku.forecast.errorMessage {
                EmptyStateView(symbol: "wifi.exclamationmark", title: "KU data unavailable", message: error, tone: .critical).dsCard()
            } else {
                LoadingCard(message: "Loading KU Insights…")
            }
            if show(.transfer) { KUTransferSummaryCard() }
            if researchMode { KUAdvancedCard(showEvidence: $showEvidence) }
        }, onRefresh: { await ku.refresh(full: true); await ops.refreshOperations() })
        .sheet(isPresented: $showSettings) { NavigationStack { OperatorSettingsSheet(isKU: true) } }
        .adaptiveSheet(item: $explainTarget) { target in NavigationStack { ModelExplanationSheet(targetMonth: target.month, modelKey: target.model) } }
        .adaptiveSheet(item: $changeTarget) { target in NavigationStack { ForecastChangeSheet(targetMonth: target.month) } }
        .adaptiveSheet(isPresented: $showWhatIf) { NavigationStack { WhatIfAnalysisView() } }
        .adaptiveSheet(isPresented: $showCompare) { NavigationStack { ScenarioComparisonView() } }
        .sheet(isPresented: $showEvidence) { NavigationStack { EvidenceView() } }
        .adaptiveSheet(isPresented: $showTools) { NavigationStack { ScenarioToolsView() } }
        .task { if ku.context.value == nil { await ku.refresh(full: true) } }
    }

    private var sectionPicker: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: DS.Spacing.xxs) {
                ForEach(KUInsightSection.cases(research: researchMode)) { item in
                    Button { if researchMode { researchSection = item } else { storedSection = item.rawValue } } label: {
                        Text(item.rawValue)
                            .font(DS.Typography.meta.weight(.semibold))
                            .padding(.horizontal, DS.Spacing.s)
                            .frame(minHeight: 34)
                            .foregroundStyle(section == item ? DS.Palette.tealDeep : DS.Palette.inkSecondary)
                            .background(section == item ? DS.Palette.tealSoft : DS.Palette.surface,
                                        in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(section == item ? .isSelected : [])
                }
            }
        }
    }

    private func show(_ item: KUInsightSection) -> Bool {
        if !researchMode { return item.group == group }
        return KUInsightSection.research.contains(item) && (section == .all || section == item)
    }

    @ViewBuilder
    private func content(_ view: KUForecastView, wide: Bool) -> some View {
        if show(.demand) { demandHistory(view) }
        if let o = ops.kuOps.value, o.campus == ku.campus, o.available {
            if show(.utilization) { KUUtilizationCard(o: o) }
            if show(.sustainability) { KUCostCO2Card(o: o, onEdit: { showSettings = true }, mode: .co2) }
        }
        if show(.coverage), let coverage = ku.coverage.value { DataCoverageCard(coverage: coverage) }
        if researchMode || group == .demand || group == .forecasting {
            if view.isShortHistory {
                ShortHistorySourceCard(view: view, onScenarioTools: { showTools = true })
            } else if !view.available {
                WarningBanner(tone: .info, title: "Demand forecast: Unavailable", message: view.reason)
            }
            if let note = view.scopeNote { WarningBanner(tone: .info, title: "Scope note", message: note) }
            if let note = view.replayNote { WarningBanner(tone: .warning, title: "Short-history replay", message: note) }
        }
        if !researchMode && group == .chargers {
            InfrastructureLinkCard(text: "Listed charging assets, their meters and the SAN asset-list reconciliation are in the Infrastructure tab (each asset shown once).")
        }
        if view.available {
            if show(.performance) {
                if view.mode != "HISTORICAL" { KUReplayControlCard(view: view) }
                KUForecastChartCard(view: view)
                if let quality = view.evidenceQuality {
                    HStack {
                        EvidenceQualityBadge(quality: quality)
                        Text(quality.summary).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        Spacer(minLength: 0)
                    }
                }
                pairsCard(view)
            }
            if show(.modelLab) {
                if let lab = ku.modelLab.value { ModelLeaderboardView(lab: lab) } else if let error = ku.modelLab.errorMessage {
                    WarningBanner(tone: .critical, title: "Model Lab unavailable", message: error)
                }
            }
            AdaptiveColumns(wide: wide) {
                if show(.explain) { explainCard(view) }
                if show(.uncertainty) { uncertaintyCard(view) }
            } secondary: {
                if show(.change) { changeCard(view) }
            }
        }
        if show(.infrastructure) {
            if let inventory = ku.inventory.value {
                InfrastructureInventoryCard(inventory: inventory, coveredAssetIds: Set(ku.whatIfOptions.value?.assetsInScope.map(\.assetId) ?? []))
            } else if let error = ku.inventory.errorMessage {
                WarningBanner(tone: .critical, title: "Inventory unavailable", message: error)
            }
        }
        if show(.hierarchy) {
            if let hierarchy = ku.hierarchy.value { HierarchyCard(hierarchy: hierarchy) }
            if let twin = ku.twin.value { DigitalTwinCard(twin: twin) }
        }
        if show(.scenarios) { scenarioToolsCard }
        AdaptiveColumns(wide: wide) {
            if show(.whatIf) { whatIfCard(view) }
        } secondary: {
            if show(.decision) {
                if let rec = ku.recommendation.value {
                    RecommendationCard(rec: rec, onWhatIf: view.available ? { showWhatIf = true } : nil, onScenarioTools: { showTools = true })
                }
                if let decision = ku.decision.value {
                    DecisionExplanationCard(action: decision.action, explanation: decision.explanation, reason: decision.reason,
                                            forecastSource: decision.forecastSource)
                }
            }
        }
        if show(.provenance) { provenanceCard(view) }
    }

    private var scenarioToolsCard: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Scenario tools", subtitle: "No dead ends: estimate what monthly data cannot measure · SCENARIO", symbol: "flask")
            Text("Concurrency proxy · occupancy / utilisation · electrical-capacity sensitivity · cost sensitivity for +1 / +2 / +4 chargers. Every assumption is editable and every result is labelled SCENARIO.")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            Button { showTools = true } label: { Label("Open scenario tools", systemImage: "flask") }
                .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
        }
        .dsCard()
    }

    private func demandHistory(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Demand history", subtitle: "\(view.scopeLabel) · every measured month", symbol: "bolt.fill")
                EvidenceModeBadge(mode: .kuMonthlyMeasured)
            }
            if view.history.isEmpty {
                Text(view.reason ?? "No monthly series.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Chart(view.history) { item in
                    if let date = MonthKey.date(item.month) {
                        BarMark(x: .value("Month", date, unit: .month), y: .value("kWh", item.kwh))
                            .foregroundStyle(DS.Palette.observed.opacity(0.75))
                    }
                }
                .chartYAxisLabel("Energy (kWh)", position: .leading)
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 8)) { value in
                        AxisGridLine().foregroundStyle(DS.Palette.hairline)
                        AxisValueLabel { if let date = value.as(Date.self) { Text(MonthKey.short(date)).font(.caption2) } }
                    }
                }
                .dsChartFrame(compact: true)
                if !view.excludedMonths.isEmpty {
                    Text("Excluded months (incomplete meter coverage, not imputed): \(view.excludedMonths.map { MonthKey.label($0.month) }.joined(separator: ", ")).")
                        .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                }
                if ku.campus == "MAIN" && ku.scope == "CAMPUS" {
                    Text("Campus measurements and private inventory are excluded from this public distribution.")
                        .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .dsCard()
    }

    @ViewBuilder
    private func pairsCard(_ view: KUForecastView) -> some View {
        if !view.pairs.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Actual vs predicted, per month", subtitle: "\(view.observedAfterLabel) vs Forecast P50 at the same target month", symbol: "arrow.left.arrow.right")
                ForEach(view.pairs) { pair in
                    HStack {
                        Text(MonthKey.label(pair.targetMonth)).font(DS.Typography.meta).frame(minWidth: 80, alignment: .leading)
                        Text("Forecast \(Fmt.energy(pair.forecastP50Kwh))").font(.caption.monospacedDigit())
                        Text("\(view.observedAfterLabel) \(Fmt.energy(pair.observedKwh))").font(.caption.monospacedDigit())
                        Spacer()
                        Text("\(Fmt.signedEnergy(pair.errorKwh)) kWh").font(.caption.monospacedDigit().weight(.semibold))
                        if let inside = pair.insideInterval {
                            StatusBadge(text: inside ? "IN 80%" : "OUTSIDE", tone: inside ? .healthy : .warning)
                        }
                    }
                }
            }
            .dsCard()
        }
    }

    private func explainCard(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Explain forecast", subtitle: view.run?.explanationMethod, symbol: "lightbulb")
            if let run = view.run {
                ForecastModelBadge(name: run.selectedName, family: run.family, hybridWon: run.hybridWon)
                Text(run.whySelected).font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
                HStack {
                    MonthHorizonPicker()
                    Spacer(minLength: 0)
                }
                if let row = ku.selectedRow, let components = row.components, !components.isEmpty {
                    ContributionBars(components: components, total: row.p50Kwh, exact: true)
                }
                Button {
                    if let row = ku.selectedRow { explainTarget = KUSheetTarget(month: row.targetMonth) }
                } label: {
                    Label("Why this forecast? — full explanation", systemImage: "questionmark.bubble")
                }
                .buttonStyle(.borderedProminent)
                .tint(DS.Palette.model)
                Text("No SHAP: no tree/ML model is trained on this short monthly history, so SHAP values do not exist and are never shown.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }

    private func changeCard(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecast change", subtitle: "Compare stored forecast vintages", symbol: "arrow.triangle.2.circlepath")
            if view.mode == "REPLAY" && view.forecastMode == "ROLLING" {
                if let previous = view.previousForecast, let row = ku.selectedRow,
                   let old = previous.rows.first(where: { $0.targetMonth == row.targetMonth }) {
                    HStack(alignment: .lastTextBaseline) {
                        Text("\(Fmt.energy(old.p50Kwh)) → \(Fmt.energy(row.p50Kwh)) kWh").font(DS.Typography.kpiSmall).monospacedDigit()
                        Spacer()
                        StatusBadge(text: "\(Fmt.signedEnergy(row.p50Kwh - old.p50Kwh)) kWh", tone: .info)
                    }
                    Text("\(row.targetLabel): \(MonthKey.label(previous.vintage)) vintage (\(previous.model)) → \(MonthKey.label(view.run?.forecastVintage)) vintage (\(view.run?.selectedName ?? "—")).")
                        .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                } else {
                    Text("Press Next month to create the next vintage; the previous one stays stored.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                }
            } else {
                Text("Forecast change is shown in Replay → Rolling reforecast: each revealed month retrains and re-selects the model and stores a new vintage. Fixed-origin evaluation never changes its forecast.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
            Button {
                if let row = ku.selectedRow { changeTarget = KUSheetTarget(month: row.targetMonth) }
            } label: {
                Label("Why did this forecast change?", systemImage: "questionmark.circle")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.model)
            .disabled(ku.selectedRow == nil)
        }
        .dsCard()
    }

    private func uncertaintyCard(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Uncertainty", subtitle: "Empirical 80% interval per target month", symbol: "arrow.left.and.right")
            ForEach(view.forecast.filter { [1, 3, 6, 12].contains($0.horizonMonths) }) { row in
                HStack {
                    Text("\(Fmt.monthHorizon(row.horizonMonths)) · \(row.targetLabel)").font(DS.Typography.meta.weight(.semibold)).frame(minWidth: 150, alignment: .leading)
                    Spacer()
                    Text("\(Fmt.energyRange(row.intervalLoKwh, row.intervalHiKwh)) kWh").font(DS.Typography.meta.monospacedDigit())
                }
            }
            if let run = view.run {
                Text(run.intervalMethod).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                if let coverage = run.validation?.intervalCoverage {
                    Text("Validation coverage of the selected model: \(Fmt.percent(coverage)) over \(run.validation?.nIntervals ?? 0) outcomes (target 80%).")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
        }
        .dsCard()
    }

    private func whatIfCard(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("What-If Analysis", subtitle: "Add / remove chargers on a scenario copy · CONDITIONAL", symbol: "slider.horizontal.3")
            let saved = ku.scenarios.value ?? []
            if saved.isEmpty {
                Text("No saved scenarios yet.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                ForEach(saved.suffix(5)) { item in
                    HStack {
                        Text(item.name).font(DS.Typography.meta)
                        Spacer()
                        Text(item.decision.impact).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.tealDeep)
                    }
                }
            }
            HStack {
                Button { showWhatIf = true } label: { Label("Run What-If Analysis", systemImage: "slider.horizontal.3") }
                    .buttonStyle(.borderedProminent)
                    .tint(DS.Palette.tealDeep)
                    .disabled(!view.available)
                Button { showCompare = true } label: { Label("Compare scenarios", systemImage: "square.split.2x1") }
                    .buttonStyle(.bordered)
                    .tint(DS.Palette.tealDeep)
                    .disabled(saved.isEmpty)
            }
        }
        .dsCard()
    }

    private func provenanceCard(_ view: KUForecastView) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionHeader("Provenance", subtitle: "Forecast run and data versions", symbol: "doc.text.magnifyingglass")
            if let run = view.run {
                KeyValueRow(label: "Forecast run ID", value: run.forecastRunId, mono: true)
                KeyValueRow(label: "Forecast vintage (cutoff)", value: MonthKey.label(run.forecastVintage))
                KeyValueRow(label: "Training window", value: "\(MonthKey.label(run.trainingStart)) – \(MonthKey.label(run.trainingEnd)) (\(run.nTrainingMonths) months)")
                KeyValueRow(label: "Selected model", value: run.selectedName)
                KeyValueRow(label: "Candidates evaluated", value: "\(run.candidatesEvaluated ?? 0)")
                KeyValueRow(label: "Created", value: run.createdAt ?? "—", mono: true)
            }
            if let lab = ku.modelLab.value {
                KeyValueRow(label: "Data source version", value: lab.dataSourceVersion, mono: true)
                KeyValueRow(label: "Lab version / config", value: "\(lab.labVersion) · \(lab.configHash)", mono: true)
            }
            if let inventory = ku.inventory.value {
                KeyValueRow(label: "Inventory source", value: inventory.sourceFile)
                KeyValueRow(label: "Inventory SHA-256", value: String(inventory.sourceSha256.prefix(16)) + "…", mono: true)
            }
            KeyValueRow(label: "Scope", value: view.scopeLabel)
        }
        .dsCard()
    }
}

// MARK: - KU advanced tools (export, legacy, demo)

struct KUAdvancedCard: View {
    @EnvironmentObject private var ku: KUStore
    @Binding var showEvidence: Bool
    @State private var exportURLs: [URL] = []
    @State private var exportError: String?
    @State private var exporting = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Advanced", subtitle: "Research exports and legacy tools", symbol: "wrench.and.screwdriver")
            HStack {
                row("Export KU research files", "square.and.arrow.up", "Model-selection CSV · What-If CSV · forecast-run provenance JSON")
                if exporting {
                    ProgressView()
                } else if exportURLs.isEmpty {
                    Button("Prepare") { Task { await prepare() } }.buttonStyle(.bordered)
                } else {
                    ShareLink(items: exportURLs) { Label("Share", systemImage: "square.and.arrow.up") }
                        .buttonStyle(.borderedProminent)
                        .tint(DS.Palette.tealDeep)
                }
            }
            if let exportError { Text(exportError).font(.caption).foregroundStyle(DS.Palette.red) }
            NavigationLink { PlannerView() } label: { row("Legacy planner", "slider.horizontal.3", "v17 illustrative CVaR controls (legacy hourly-total contract)") }
                .buttonStyle(.plain)
            Button { showEvidence = true } label: { row("Legacy decision passport", "doc.text.magnifyingglass", "Legacy optimizer provenance") }
                .buttonStyle(.plain)
            NavigationLink { SyntheticDatasetView() } label: { row("Bundled synthetic workbook", "tablecells", "DEMO / SYNTHETIC — not KU data") }
                .buttonStyle(.plain)
        }
        .dsCard()
    }

    private func prepare() async {
        exporting = true
        defer { exporting = false }
        do {
            exportURLs = try await ku.exportFiles()
            exportError = nil
        } catch {
            exportError = error.localizedDescription
        }
    }

    private func row(_ title: String, _ symbol: String, _ subtitle: String) -> some View {
        HStack(spacing: DS.Spacing.s) {
            Image(systemName: symbol)
                .foregroundStyle(DS.Palette.teal)
                .frame(width: 34, height: 34)
                .background(DS.Palette.tealSoft, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Text(subtitle).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            Spacer()
        }
        .frame(minHeight: DS.Layout.minTouch)
        .contentShape(Rectangle())
    }
}
