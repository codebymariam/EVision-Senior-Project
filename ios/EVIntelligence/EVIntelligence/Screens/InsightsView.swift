import Charts
import SwiftUI

/// Insights answers: why does the forecast/decision look this way, and how did it perform?
struct InsightsView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        Group {
            if app.isMall {
                MallInsightsView()
            } else if app.isExternalResearch && research.dataset == .simulator {
                SiteOpsInsightsView()
            } else if app.isExternalResearch {
                ResearchInsightsView()
            } else {
                KUInsightsView()
            }
        }
        .toolbar(.hidden, for: .navigationBar)
    }
}

struct ResearchInsightsView: View {
    @EnvironmentObject private var research: ResearchStore
    @State private var showPlanning = false
    @State private var showEvidence = false

    var body: some View {
        ScreenScaffold(title: "Insights", subtitle: "Forecast performance · uncertainty · trust · planning · evidence", content: { wide in
            EVisionContextBar()
            switch research.dataset {
            case .acn: acnInsights(wide: wide)
            case .urbanev: urbanInsights(wide: wide)
            case .simulator: simulatorInsights(wide: wide)
            }
            AdvancedToolsCard(showEvidence: $showEvidence)
        }, onRefresh: { await research.refresh(full: true) })
        .sheet(isPresented: $showPlanning) { NavigationStack { ResearchPlanningView() } }
        .adaptiveSheet(isPresented: $showEvidence) { NavigationStack { EvidenceSheet() } }
    }

    // MARK: ACN

    @ViewBuilder
    private func acnInsights(wide: Bool) -> some View {
        performanceCard(
            title: "Forecast performance — replayed actual vs forecast",
            chart: AnyView(acnChart),
            evaluation: research.acnEvaluation.value,
            evaluationError: research.acnEvaluation.errorMessage
        )
        AdaptiveColumns(wide: wide) {
            uncertaintyCard
            if let total = research.acnEvaluation.value?.emissionsProxyTotal {
                emissionsCard(total)
            }
        } secondary: {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Replay timing rule", symbol: "clock.badge.checkmark")
                Text("A forecast is visible once issued_at ≤ replay clock. Its outcome is released only when replay clock ≥ available_at (the end of the target hour). The server enforces this; the app never receives a hidden outcome.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                Text("Outcomes are reconstructed reference readings (HELD-OUT / REPLAYED ACTUAL DATA), not meter truth, not synthetic, and not live KU data.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            .dsCard()
            TrustDecisionCard(action: "UNAVAILABLE", status: "ACN transfer and investment actions were not evaluated in the research data. Null means UNAVAILABLE, not ABSTAIN.", compact: false)
            OfflineAcnEvaluationCard(reconstruction: research.acnReconstruction)
        }
    }

    private var acnChart: some View {
        Group {
            if let series = research.acnSeries.value {
                ForecastObservedChart(
                    observed: series.observed.compactMap { item in DateParser.parse(item.targetEnd).map { ChartObservation(date: $0, value: item.actualKwh) } },
                    forecasts: series.forecastPoints.compactMap { point in
                        DateParser.parse(point.targetEnd).map { target in
                            ChartForecast(id: point.recordId, target: target, issued: DateParser.parse(point.issuedAt), p50: point.p50Kwh,
                                          lower: point.interval80LowerKwh, upper: point.interval80UpperKwh, observed: point.actualKwh,
                                          observedStatus: point.actualStatus, error: point.errorKwh, isFuture: point.isFutureTarget)
                        }
                    },
                    now: DateParser.parse(series.replayClock), observedLabel: "Replayed actual", forecastLabel: "Forecast P50",
                    nowLabel: "Replay time", modeText: "REPLAYED EXTERNAL", horizonLabel: Fmt.horizon(series.horizonHours), zone: TimeDisplay.acnZone
                )
            } else if let error = research.acnSeries.errorMessage {
                WarningBanner(tone: .critical, title: "Series unavailable", message: error)
            } else {
                ProgressView()
            }
        }
    }

    private var uncertaintyCard: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Uncertainty", subtitle: "Calibrated 80% interval vs raw model quantiles", symbol: "arrow.left.and.right")
            if let frame = research.acnFrame.value {
                ForEach([1, 6, 24], id: \.self) { horizon in
                    if let record = frame.slot(horizon)?.current {
                        HStack {
                            Text(horizon == 24 ? "24h-ahead target hour" : "+\(horizon)h target hour")
                                .font(DS.Typography.meta.weight(.semibold))
                                .frame(minWidth: 130, alignment: .leading)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Calibrated \(Fmt.range(record.interval80LowerKwh, record.interval80UpperKwh, digits: 2)) kWh")
                                Text("Raw P10–P90 \(Fmt.range(record.rawQuantiles?.p10Kwh, record.rawQuantiles?.p90Kwh, digits: 2)) kWh")
                                    .foregroundStyle(DS.Palette.inkTertiary)
                            }
                            .font(DS.Typography.meta)
                        }
                    }
                }
            }
            Text("Each horizon is a different single target hour. They are never summed or joined into one trajectory.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private func emissionsCard(_ total: EmissionsTotal) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Hypothetical CO₂e from charging electricity", subtitle: total.label, symbol: "leaf")
            HStack {
                MetricTile(label: "Forecast P50 energy, issued so far", value: Fmt.kwh(total.p50EnergyKwh), unit: "kWh",
                           caption: "\(total.uniqueTargetHours) unique +\(total.horizonHours ?? research.horizon)h target hours")
                MetricTile(label: "Hypothetical CO₂e", value: Fmt.kwh(total.p50Co2ProxyKg), unit: "kg",
                           caption: "UAE factor 0.243 kg CO₂e/kWh (EWEC 2024) — not California's grid")
            }
            Text("HYPOTHETICAL: ACN is a US (California) dataset; the only factor supplied is the UAE grid reference, so this shows what the same energy would emit on the UAE grid. Not ACN's real emissions. One horizon only; no aggregate 80% interval. Not live carbon intensity, not saved or avoided emissions.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    // MARK: UrbanEV

    @ViewBuilder
    private func urbanInsights(wide: Bool) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("LOCAL vs TRANSFER over forecast origins", subtitle: research.urbanSeries.value?.taskSemantics.label, symbol: "arrow.triangle.branch")
                if let options = research.urbanOptions.value {
                    Picker("Task", selection: Binding(get: { research.urbanTask }, set: { research.setUrbanSelection(task: $0) })) {
                        ForEach(options.tasks) { task in Text(task.task).tag(task.task) }
                    }
                    .pickerStyle(.segmented)
                    .frame(maxWidth: 360)
                }
            }
            WarningBanner(tone: .info, title: "Forecast-only view — no observed values",
                          message: "The UrbanEV data contains LOCAL and TRANSFER forecasts and the trust-gate action, but no outcome labels. No actual-vs-predicted graph or error is drawn for UrbanEV.")
            if let series = research.urbanSeries.value {
                UrbanSourceChart(series: series, selectedOrigin: research.currentOrigin) { origin in
                    if let index = research.urbanOptions.value?.origins.firstIndex(of: origin) { research.setOriginIndex(index) }
                }
                Text(series.outcomeNote).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            } else if let error = research.urbanSeries.errorMessage {
                WarningBanner(tone: .critical, title: "Series unavailable", message: error)
            } else {
                ProgressView()
            }
        }
        .dsCard()
        AdaptiveColumns(wide: wide) {
            if let record = research.urbanRecord.value { LocalTransferComparison(record: record) }
            gateDistribution
            UrbanOfflineCard()
        } secondary: {
            scenarioSection
            planningSection
        }
    }

    private var gateDistribution: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Gate action distribution", subtitle: "\(research.activeSiteLabel) · \(research.urbanHistory) d history · all origins", symbol: "chart.bar")
            if let summary = research.gateSummary.value {
                ForEach(["h1", "h6", "h24", "peak24", "peak48"], id: \.self) { task in
                    if let counts = summary.byTask[task] {
                        GateBar(task: task, counts: counts)
                    }
                }
                Text(summary.ruleNote).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                WarningBanner(tone: .warning, title: "Known limitation", message: summary.limitation)
            } else {
                ProgressView()
            }
        }
        .dsCard()
    }

    private var scenarioSection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Historical planning scenarios", subtitle: "HISTORICAL SCENARIO DEMONSTRATION — separate from EVision planning runs", symbol: "archivebox")
            if let list = research.episodes.value {
                Text(list.label).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                Menu {
                    ForEach(list.episodes.prefix(80)) { episode in
                        Button("\(episode.scenarioEpisodeId) · \(String(episode.startSourceClock.prefix(10))) · \(episode.capacityPercentile.map { "P\($0)" } ?? "P—") · cost \(Fmt.number(episode.installationCostNormalizedUnits, digits: 1))\(episode.actions["INVEST", default: 0] > 0 ? " · INVEST" : "")") {
                            research.selectEpisode(episode.scenarioEpisodeId)
                        }
                    }
                } label: {
                    SelectorChip(title: "Scenario episode", value: research.selectedEpisodeId ?? "Choose an episode", symbol: "list.number")
                }
                if let detail = research.episodeDetail.value {
                    ScenarioDemonstrationCard(detail: detail)
                } else if research.episodeDetail.isLoading {
                    ProgressView()
                }
            } else if let error = research.episodes.errorMessage {
                WarningBanner(tone: .critical, title: "Scenarios unavailable", message: error)
            }
        }
        .dsCard()
    }

    // MARK: Simulator

    @ViewBuilder
    private func simulatorInsights(wide: Bool) -> some View {
        performanceCard(
            title: "Forecast performance — simulated observed vs forecast",
            chart: AnyView(simulatorChart),
            evaluation: research.simulatorSeries.value?.evaluation,
            evaluationError: research.simulatorSeries.errorMessage
        )
        AdaptiveColumns(wide: wide) {
            simulatorHealth
            simulatorEmissions
        } secondary: {
            TrustDecisionCard(action: "UNAVAILABLE", status: "No TRANSFER / LOCAL / ABSTAIN evaluation exists for the simulator feed (NOT EVALUATED).")
            planningSection
        }
    }

    private var simulatorChart: some View {
        Group {
            if let series = research.simulatorSeries.value {
                ForecastObservedChart(
                    observed: series.observed.compactMap { item in DateParser.parse(item.timestampHour).map { ChartObservation(date: $0, value: item.energyKwh) } },
                    forecasts: series.forecastPoints.compactMap { point in
                        DateParser.parse(point.targetHourEnd).map { target in
                            ChartForecast(id: "\(point.forecastId ?? 0)-\(point.targetHourEnd)", target: target, issued: DateParser.parse(point.issuedAt),
                                          p50: point.p50, lower: point.lower, upper: point.upper, observed: point.observed,
                                          observedStatus: point.matched ? "RELEASED" : "NOT_YET_AVAILABLE", error: point.error, isFuture: point.isFutureTarget)
                        }
                    },
                    now: series.simulatedNow.flatMap(DateParser.parse), observedLabel: "Simulated observed", forecastLabel: "Forecast P50",
                    nowLabel: "Simulated time", modeText: "SIMULATED DATA", horizonLabel: Fmt.horizon(series.horizonHours ?? research.horizon),
                    zone: TimeDisplay.simulatorZone
                )
            } else if let error = research.simulatorSeries.errorMessage {
                WarningBanner(tone: .critical, title: "Series unavailable", message: error)
            } else {
                ProgressView()
            }
        }
    }

    private var simulatorHealth: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Simulator service health", symbol: "waveform.path.ecg")
            if let summary = research.simulatorSummary.value {
                KeyValueRow(label: "Service status", value: summary.service.serviceStatus)
                KeyValueRow(label: "Last successful update", value: TimeDisplay.relative(summary.service.lastSuccessfulUpdateAt))
                KeyValueRow(label: "Stale after", value: "\(summary.staleAfterSeconds) s")
                KeyValueRow(label: "Model", value: "\(Fmt.simulatorModel(summary.service.modelName)) \(summary.service.modelVersion ?? "")")
                KeyValueRow(label: "Model run", value: summary.service.modelRunId ?? "—", mono: true)
                KeyValueRow(label: "Last retrain", value: TimeDisplay.relative(summary.service.lastTrainedAt))
                KeyValueRow(label: "Simulated hours / forecasts", value: "\(summary.readingsCount) / \(summary.forecastsCount)")
                if let error = summary.service.lastError {
                    WarningBanner(tone: .critical, title: "Last service error", message: error)
                }
            } else {
                ProgressView()
            }
        }
        .dsCard()
    }

    private var simulatorEmissions: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Simulated emissions proxy", subtitle: research.simulatorSummary.value?.emissionsLabel, symbol: "leaf")
            if let forecasts = research.simulatorSummary.value?.latestForecasts {
                ForEach(forecasts) { forecast in
                    KeyValueRow(label: forecast.horizonHours == 24 ? "24h-ahead target hour" : "+\(forecast.horizonHours)h target hour",
                                value: "\(Fmt.kwh(forecast.emissionsProxy.p50KgCo2, digits: 2)) kg (\(Fmt.range(forecast.emissionsProxy.interval80LowerKgCo2, forecast.emissionsProxy.interval80UpperKgCo2, digits: 2)))")
                }
                Text("Per target hour only. Horizons are not added together.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
    }

    // MARK: Shared sections

    private func performanceCard(title: String, chart: AnyView, evaluation: ForecastEvaluation?, evaluationError: String?) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top) {
                    SectionHeader(title, subtitle: "Points are joined by exact target hour and horizon", symbol: "chart.xyaxis.line")
                    HorizonPicker(selection: research.horizon) { research.setHorizon($0) }
                }
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader(title, subtitle: "Points are joined by exact target hour and horizon", symbol: "chart.xyaxis.line")
                    HorizonPicker(selection: research.horizon) { research.setHorizon($0) }
                }
            }
            Text("+1h, +6h and +24h are separate target hours. Each is plotted at its own target timestamp and compared only with the observation for that same hour — the horizons are never joined into one line.")
                .font(.caption)
                .foregroundStyle(DS.Palette.inkTertiary)
                .fixedSize(horizontal: false, vertical: true)
            chart
            if let evaluation {
                if evaluation.isAvailable {
                    HStack(spacing: DS.Spacing.l) {
                        MetricTile(label: "MAE", value: Fmt.number(evaluation.maeKwh), unit: "kWh")
                        MetricTile(label: "RMSE", value: Fmt.number(evaluation.rmseKwh), unit: "kWh")
                        MetricTile(label: "sMAPE", value: Fmt.number(evaluation.smapePercent, digits: 1), unit: "%")
                        MetricTile(label: "80% interval coverage", value: Fmt.percent(evaluation.interval80Coverage), caption: "n = \(evaluation.nMatched)")
                    }
                    .dsInset()
                } else {
                    WarningBanner(tone: .neutral, title: "Aggregate metrics withheld",
                                  message: "\(counted(evaluation.nMatched, "matched pair")); at least \(evaluation.minPairsRequired) are required before MAE / RMSE / coverage are shown.")
                }
                if let note = evaluation.note {
                    Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
            } else if let evaluationError {
                WarningBanner(tone: .critical, title: "Evaluation unavailable", message: evaluationError)
            }
        }
        .dsContainer()
    }

    private var planningSection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Planning runs", subtitle: "New infrastructure decisions with their own scenario IDs", symbol: "bolt.badge.checkmark")
            switch research.planningRuns {
            case .loaded(let runs) where runs.isEmpty:
                Text("No planning run for this dataset yet.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            case .loaded(let runs):
                ForEach(runs.prefix(6)) { run in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(run.infrastructureAction) · \(run.optimizerMethod.uppercased())").font(DS.Typography.body.weight(.semibold))
                            Text("\(Fmt.source(run.siteOrZone)) · \(run.taskOrHorizon) · trust \(run.trustAction)").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        }
                        Spacer()
                        InfrastructureEvidenceBadge(status: run.infrastructureEvidenceType)
                    }
                    .padding(.vertical, 2)
                }
            case .failed(let message):
                WarningBanner(tone: .critical, title: "Planning runs unavailable", message: message)
            default:
                ProgressView()
            }
            Button {
                showPlanning = true
            } label: {
                Label("Open planner", systemImage: "slider.horizontal.3")
            }
            .buttonStyle(.borderedProminent)
            .tint(DS.Palette.tealDeep)
        }
        .dsCard()
    }
}

// MARK: - UrbanEV source chart (no outcomes in this export)

struct UrbanSourceChart: View {
    let series: UrbanEvSeries
    let selectedOrigin: String?
    let onSelect: (String) -> Void
    @State var selectedDate: Date?

    private struct Row: Identifiable {
        let id: String
        let date: Date
        let local: Double?
        let transfer: Double?
        let gate: String
    }

    private var rows: [Row] {
        series.points.compactMap { point in
            TimeDisplay.sourceClock(point.originSourceClock).map {
                Row(id: point.originSourceClock, date: $0, local: point.localP50Kwh, transfer: point.transferP50Kwh, gate: point.gateAction)
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.m) {
                Label("LOCAL P50", systemImage: "circle.fill").foregroundStyle(DS.Palette.local)
                Label("TRANSFER P50", systemImage: "circle.fill").foregroundStyle(DS.Palette.transfer)
                Label("ABSTAIN origin", systemImage: "square.fill").foregroundStyle(DS.Palette.amber.opacity(0.5))
                Spacer()
                Text("x-axis: forecast origin, source clock (TZ unverified)").foregroundStyle(DS.Palette.inkTertiary)
            }
            .font(.caption)
            Chart {
                ForEach(rows.filter { $0.gate == "ABSTAIN" }) { row in
                    RectangleMark(
                        xStart: .value("Origin", row.date),
                        xEnd: .value("Origin end", row.date.addingTimeInterval(3600))
                    )
                    .foregroundStyle(DS.Palette.amber.opacity(0.12))
                }
                ForEach(rows) { row in
                    if let local = row.local {
                        LineMark(x: .value("Origin", row.date), y: .value("kWh", local), series: .value("Source", "LOCAL"))
                            .foregroundStyle(DS.Palette.local)
                            .lineStyle(StrokeStyle(lineWidth: 1.5))
                    }
                    if let transfer = row.transfer {
                        LineMark(x: .value("Origin", row.date), y: .value("kWh", transfer), series: .value("Source", "TRANSFER"))
                            .foregroundStyle(DS.Palette.transfer)
                            .lineStyle(StrokeStyle(lineWidth: 1.5))
                    }
                }
                if let selectedOrigin, let date = TimeDisplay.sourceClock(selectedOrigin) {
                    RuleMark(x: .value("Selected origin", date))
                        .foregroundStyle(DS.Palette.ink.opacity(0.6))
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                }
            }
            .chartXSelection(value: $selectedDate)
            .chartYAxisLabel("kWh", position: .leading)
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 6)) { value in
                    AxisGridLine().foregroundStyle(DS.Palette.hairline)
                    AxisValueLabel {
                        if let date = value.as(Date.self) {
                            Text(TimeDisplay.format(date, zone: TimeZone(secondsFromGMT: 0) ?? .current, style: .dayTime)).font(.caption2)
                        }
                    }
                }
            }
            .dsChartFrame()
            .onChange(of: selectedDate) { _, newValue in
                guard let newValue,
                      let nearest = rows.min(by: { abs($0.date.timeIntervalSince(newValue)) < abs($1.date.timeIntervalSince(newValue)) }) else { return }
                onSelect(nearest.id)
            }
        }
    }
}

struct GateBar: View {
    let task: String
    let counts: [String: Int]

    var body: some View {
        let transfer = counts["TRANSFER", default: 0]
        let local = counts["LOCAL", default: 0]
        let abstain = counts["ABSTAIN", default: 0]
        let total = max(1, transfer + local + abstain)
        HStack(spacing: DS.Spacing.s) {
            Text(task).font(DS.Typography.meta.monospaced()).fixedSize().frame(minWidth: 56, alignment: .leading)
            GeometryReader { geometry in
                HStack(spacing: 1) {
                    Rectangle().fill(DS.Palette.transfer).frame(width: geometry.size.width * CGFloat(transfer) / CGFloat(total))
                    Rectangle().fill(DS.Palette.local).frame(width: geometry.size.width * CGFloat(local) / CGFloat(total))
                    Rectangle().fill(DS.Palette.amber.opacity(0.7)).frame(width: geometry.size.width * CGFloat(abstain) / CGFloat(total))
                }
                .clipShape(RoundedRectangle(cornerRadius: 3))
            }
            .frame(height: 12)
            Text("T \(transfer) · L \(local) · A \(abstain)").font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                .fixedSize()
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(task): TRANSFER \(transfer), LOCAL \(local), ABSTAIN \(abstain)")
    }
}

// MARK: - Offline evaluation cards (Team 1 retrospective audit only)

struct OfflineAcnEvaluationCard: View {
    let reconstruction: String
    @State var rows: [[String: String]] = []
    @State var error: String?

    var body: some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                if let error {
                    Text(error).font(.caption).foregroundStyle(DS.Palette.red)
                }
                ForEach(Array(rows.prefix(18).enumerated()), id: \.offset) { item in
                    let row = item.element
                    HStack {
                        Text("\(row["model"] ?? "") · h\(row["horizon"] ?? "")").font(.caption).lineLimit(1)
                        Spacer()
                        Text("MAE \(row["MAE_kWh"].flatMap { Double($0) }.map { Fmt.number($0) } ?? "—") · cov \(row["calibrated_coverage"].flatMap { Double($0) }.map { Fmt.percent($0) } ?? "—")")
                            .font(.caption.monospacedDigit())
                    }
                }
            }
            .padding(.top, DS.Spacing.xs)
        } label: {
            HStack {
                EvidenceModeBadge(mode: .offlineEvaluation)
                Text("Retrospective metrics (as reported)").font(DS.Typography.meta)
            }
        }
        .dsCard()
        .task(id: reconstruction) { await load() }
    }

    private func load() async {
        let base = UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
        do {
            let result = try await APIClient.shared.get(
                OfflineEvaluation.self, baseURL: base, path: "/api/v1/research/acn/offline-evaluation",
                query: [URLQueryItem(name: "reconstruction", value: reconstruction)]
            )
            rows = result.metrics ?? []
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }
}

struct UrbanOfflineCard: View {
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                if let rows = research.urbanOffline.value?.rows {
                    ForEach(Array(rows.filter { ($0["method"] ?? "").contains("LOCAL") || ($0["method"] ?? "").contains("TRANSFER") || ($0["method"] ?? "").hasPrefix("Seasonal") }.prefix(14).enumerated()), id: \.offset) { item in
                        let row = item.element
                        HStack {
                            Text("\(row["method"] ?? "") \(row["interval"].map { $0 == "none" ? "" : "· \($0)" } ?? "")").font(.caption).lineLimit(1)
                            Spacer()
                            Text("MAE \(row["MAE_kWh"].flatMap { Double($0) }.map { Fmt.number($0) } ?? "—") · cov \(row["coverage"].flatMap { Double($0) }.map { Fmt.percent($0) } ?? "—")")
                                .font(.caption.monospacedDigit())
                        }
                    }
                } else {
                    Text("Offline metrics unavailable").font(.caption)
                }
            }
            .padding(.top, DS.Spacing.xs)
        } label: {
            HStack {
                EvidenceModeBadge(mode: .offlineEvaluation)
                Text("UrbanEV retrospective metrics (no per-hour outcomes)").font(DS.Typography.meta)
            }
        }
        .dsCard()
    }
}

// MARK: - Advanced tools

struct AdvancedToolsCard: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore
    @Binding var showEvidence: Bool
    @State var exportURLs: [URL] = []
    @State var exportError: String?
    @State var exporting = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Advanced", subtitle: "Evidence, diagnostics and export", symbol: "wrench.and.screwdriver")
            Button { showEvidence = true } label: { row("Evidence & audit", "checkmark.shield", "Forecast Evidence Passport and provenance") }
                .buttonStyle(.plain)
            if app.isExternalResearch {
                NavigationLink { Team1SimulatorView() } label: { row("Simulator diagnostics", "stethoscope", "Raw simulator stream view") }
                    .buttonStyle(.plain)
                HStack {
                    row("Export research run", "square.and.arrow.up", "JSON bundle + CSV of planning decision runs")
                    if exporting {
                        ProgressView()
                    } else if exportURLs.isEmpty {
                        Button("Prepare") { Task { await prepareExport() } }.buttonStyle(.bordered)
                    } else {
                        ShareLink(items: exportURLs) { Label("Share", systemImage: "square.and.arrow.up") }
                            .buttonStyle(.borderedProminent)
                            .tint(DS.Palette.tealDeep)
                    }
                }
                if let exportError {
                    Text(exportError).font(.caption).foregroundStyle(DS.Palette.red)
                }
            } else {
                NavigationLink { EvidenceView() } label: { row("Legacy decision passport", "doc.text.magnifyingglass", "Legacy optimizer provenance") }
                    .buttonStyle(.plain)
                NavigationLink { PlannerView() } label: { row("Legacy planner", "slider.horizontal.3", "Illustrative CVaR controls (legacy forecast contract)") }
                    .buttonStyle(.plain)
            }
            NavigationLink { SyntheticDatasetView() } label: { row("Bundled synthetic workbook", "tablecells", "On-device DEMO dataset — not backend data") }
                .buttonStyle(.plain)
        }
        .dsCard()
    }

    private func prepareExport() async {
        exporting = true
        defer { exporting = false }
        do {
            exportURLs = try await research.exportFiles()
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
