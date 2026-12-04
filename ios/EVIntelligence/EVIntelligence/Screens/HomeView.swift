import SwiftUI

/// Home answers: what data am I looking at, how current/trustworthy is it,
/// what does Team 1 predict, and is there a valid infrastructure decision?
struct HomeView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        Group {
            if app.isMall {
                MallHomeView()
            } else if app.isExternalResearch && research.dataset == .simulator {
                SiteOpsHomeView()
            } else if app.isExternalResearch {
                ResearchHomeView()
            } else {
                KUHomeView()
            }
        }
        .toolbar(.hidden, for: .navigationBar)
    }
}

// MARK: - Shared screen scaffold

struct ScreenScaffold<Content: View>: View {
    let title: String
    let subtitle: String
    @ViewBuilder let content: (Bool) -> Content
    var onRefresh: (() async -> Void)? = nil
    /// Optional institution logo (asset name) shown at the trailing edge of the header.
    var headerLogo: String? = nil
    @EnvironmentObject private var app: AppState
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        GeometryReader { geometry in
            let wide = geometry.size.width >= DS.Layout.wideBreakpoint
            ScrollView {
                VStack(alignment: .leading, spacing: DS.Spacing.l) {
                    HStack(alignment: .center, spacing: DS.Spacing.m) {
                        VStack(alignment: .leading, spacing: 4) {
                            if sizeClass == .compact {              // the sidebar already names the workspace on iPad
                                Text(app.organizationDisplayName.uppercased())
                                    .font(DS.Typography.micro)
                                    .tracking(1.0)
                                    .foregroundStyle(app.workspaceTint)
                            }
                            Text(title).font(.system(.title, design: .default).weight(.bold)).foregroundStyle(DS.Palette.ink)
                            Text(subtitle).font(DS.Typography.screenSubtitle).foregroundStyle(DS.Palette.inkSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer(minLength: DS.Spacing.m)
                        if wide {
                            VStack(alignment: .trailing, spacing: 6) {
                                if let t = app.lastUpdatedAt {
                                    Text("Updated \(t.formatted(date: .omitted, time: .shortened))")
                                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                                }
                            }
                        }
                        if let headerLogo {
                            Image(headerLogo)
                                .resizable()
                                .scaledToFit()
                                .frame(height: wide ? 44 : 34)
                                .padding(.horizontal, DS.Spacing.s)
                                .padding(.vertical, 6)
                                .background(.white, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
                                .accessibilityLabel("Khalifa University")
                        }
                    }
                    if !app.isOnline, let error = app.lastError {
                        WarningBanner(tone: .critical, title: "Backend unreachable",
                                      message: "\(error) — check that EVision is running on the Mac and that the server URL in Settings is http://<MAC_LAN_IP>:8000 (127.0.0.1 only works in the iOS Simulator). Values below are not refreshed and nothing is shown as zero.")
                    }
                    content(wide)
                }
                .padding(.horizontal, wide ? DS.Spacing.xl : DS.Spacing.m)
                .padding(.top, DS.Spacing.l)
                .padding(.bottom, DS.Spacing.xxl)
                .frame(maxWidth: DS.Layout.maxContentWidth)
                .frame(maxWidth: .infinity)
            }
            .refreshable {
                if let onRefresh { await onRefresh() }
            }
        }
        .background(DS.Palette.background.ignoresSafeArea())
    }
}

/// Two columns on wide layouts (iPad landscape), stacked otherwise.
struct AdaptiveColumns<Primary: View, Secondary: View>: View {
    let wide: Bool
    @ViewBuilder let primary: () -> Primary
    @ViewBuilder let secondary: () -> Secondary

    var body: some View {
        if wide {
            HStack(alignment: .top, spacing: DS.Spacing.l) {
                VStack(spacing: DS.Spacing.l) { primary() }
                    .frame(maxWidth: .infinity)
                VStack(spacing: DS.Spacing.l) { secondary() }
                    .frame(maxWidth: .infinity)
            }
        } else {
            VStack(spacing: DS.Spacing.l) {
                primary()
                secondary()
            }
        }
    }
}

// MARK: - External Research Home

struct ResearchHomeView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore
    @State private var showPlanning = false
    @State private var showEvidence = false

    var body: some View {
        ScreenScaffold(title: "Research & Model Validation", subtitle: "External Research · source datasets and Team 1 experiments", content: { wide in
            EVisionContextBar()
            ResearchValidationIntro()
            statusStrip
            AdaptiveColumns(wide: wide) {
                hero
                forecastSection
                trendSection
                if research.dataset == .acn { acnActualSection }
                if research.dataset == .simulator { simulatorActualSection }
            } secondary: {
                trustSection
                decisionSection
                systemSection
            }
        }, onRefresh: { await research.refresh(full: true) })
        .sheet(isPresented: $showPlanning) {
            NavigationStack { ResearchPlanningView() }
        }
        .adaptiveSheet(isPresented: $showEvidence) {
            NavigationStack { EvidenceSheet() }
        }
    }

    // MARK: Status strip

    private var openSecurityAlerts: Int { app.alerts.filter { $0.status != "RESOLVED" }.count }

    private var alertItem: String {
        if app.alertsLoadError != nil { return "Alerts unavailable" }
        if app.alertsLoadedAt == nil { return "Alerts loading" }
        return openSecurityAlerts == 0 ? "No active security alerts" : counted(openSecurityAlerts, "open security alert")
    }

    @ViewBuilder
    private var statusStrip: some View {
        switch research.dataset {
        case .acn:
            let state = research.acnFrame.value?.state
            SourceStatusView(
                tone: research.acnFrame.errorMessage == nil ? .info : .critical,
                title: research.acnFrame.errorMessage == nil ? (state?.isPlaying == true ? "Replay playing" : "Replay ready") : "Replay unavailable",
                items: [state.map { "Replay \(TimeDisplay.format($0.replayClock, zone: TimeDisplay.acnZone, style: .dayTime)) PT" } ?? "—", alertItem]
            )
        case .urbanev:
            SourceStatusView(
                tone: research.urbanRecord.errorMessage == nil ? .info : .critical,
                title: research.urbanRecord.errorMessage == nil ? "Trust study loaded" : "Trust study unavailable",
                items: ["Source clock · timezone unverified", alertItem]
            )
        case .simulator:
            let summary = research.simulatorSummary.value
            SourceStatusView(
                tone: summary == nil ? .critical : ((summary?.isStale ?? true) ? .warning : .healthy),
                title: summary == nil ? "Simulator unavailable" : ((summary?.isStale ?? true) ? "Simulator stale" : "Simulator updating"),
                items: [
                    "Last forecast update \(TimeDisplay.relative(summary?.service.lastSuccessfulUpdateAt))",
                    summary?.quarantinedCount.map { "\($0) quarantined" } ?? "Quarantine count unavailable",
                    alertItem,
                ]
            )
        }
    }

    // MARK: Hero

    @ViewBuilder
    private var hero: some View {
        switch research.dataset {
        case .acn: acnHero
        case .urbanev: urbanHero
        case .simulator: simulatorHero
        }
    }

    private var acnHero: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                EvidenceModeBadge(mode: .replayedExternal)
                Spacer()
                Text("ACN · \(research.activeSiteLabel)").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let frame = research.acnFrame.value {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Replay time").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                    Text(TimeDisplay.format(frame.state.replayClock, zone: TimeDisplay.acnZone))
                        .font(DS.Typography.kpi).monospacedDigit()
                        .contentTransition(.numericText())
                }
                HStack(alignment: .top) {
                    if let observation = frame.latestKnownObservation {
                        MetricTile(label: "Latest revealed energy", value: Fmt.kwh(observation.energyKwh, digits: 2), unit: "kWh",
                                   caption: "Hour ending \(TimeDisplay.format(observation.hourEnding, zone: TimeDisplay.acnZone, style: .time)) · replayed actual")
                    } else {
                        MetricTile(label: "Latest revealed energy", value: "None yet", caption: "No outcome has been released at this replay time")
                    }
                    if let next = frame.slot(1)?.current {
                        MetricTile(label: "Next target hour", value: TimeDisplay.format(next.targetEnd, zone: TimeDisplay.acnZone, style: .time),
                                   caption: "+1h forecast pending")
                    }
                }
            } else if let error = research.acnFrame.errorMessage {
                EmptyStateView(symbol: "externaldrive.badge.exclamationmark", title: "ACN replay unavailable", message: error, tone: .critical)
            } else {
                LoadingCard(message: "Loading ACN replay…")
            }
        }
        .dsContainer()
    }

    private var urbanHero: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                StatusBadge(text: "URBANEV TRUST STUDY", tone: .info, symbol: "arrow.triangle.branch")
                Spacer()
                Text(research.activeSiteLabel).font(DS.Typography.meta.weight(.semibold))
            }
            if let options = research.urbanOptions.value {
                HStack(alignment: .top, spacing: DS.Spacing.l) {
                    VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                        Text("Available target history").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        Picker("History", selection: Binding(
                            get: { research.urbanHistory },
                            set: { research.setUrbanSelection(history: $0) }
                        )) {
                            ForEach(options.historyDays, id: \.self) { days in
                                Text("\(days) days").tag(days)
                            }
                        }
                        .pickerStyle(.segmented)
                        .frame(maxWidth: 220)
                    }
                    if let record = research.urbanRecord.value {
                        MetricTile(label: "Trust action", value: record.gate.trustAction,
                                   caption: record.gate.selectedSource.map { "Using \($0) forecast" } ?? "No trusted forecast")
                    }
                }
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    Text("Forecast task").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                    Picker("Task", selection: Binding(
                        get: { research.urbanTask },
                        set: { research.setUrbanSelection(task: $0) }
                    )) {
                        ForEach(options.tasks) { task in
                            Text(task.task).tag(task.task)
                        }
                    }
                    .pickerStyle(.segmented)
                    if let task = options.tasks.first(where: { $0.task == research.urbanTask }) {
                        Text(task.meaning).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                    }
                }
                OriginStepper()
                if let note = options.historyDaysNote {
                    Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
            } else if let error = research.urbanOptions.errorMessage {
                EmptyStateView(symbol: "externaldrive.badge.exclamationmark", title: "UrbanEV unavailable", message: error, tone: .critical)
            } else {
                LoadingCard(message: "Loading UrbanEV trust study…")
            }
        }
        .dsContainer()
    }

    private var simulatorHero: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            EvidenceModeBadge(mode: .simulatedLive)
            if let summary = research.simulatorSummary.value {
                if let reading = summary.latestReading {
                    HStack(alignment: .top, spacing: DS.Spacing.l) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Latest completed simulated hour").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                            Text("ending \(TimeDisplay.format(reading.timestampHour, zone: TimeDisplay.simulatorZone, style: .dayTime))")
                                .font(DS.Typography.body.weight(.semibold))
                            ValueWithUnit(value: Fmt.kwh(reading.energyKwh, digits: 2), unit: "kWh", font: DS.Typography.hero)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: DS.Spacing.xs) {
                            StatusBadge(text: "SERVICE \(summary.service.serviceStatus)",
                                        tone: summary.isStale ? .warning : .healthy,
                                        symbol: summary.isStale ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                            Text("Updated \(TimeDisplay.relative(summary.service.lastSuccessfulUpdateAt))")
                                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                            Text("Simulated device · not physical infrastructure")
                                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                        }
                    }
                    if let warning = summary.warning {
                        WarningBanner(tone: .warning, title: "Simulator attention needed", message: warning)
                    }
                } else {
                    EmptyStateView(symbol: "waveform.path.ecg", title: "No accepted simulated hour",
                                   message: "No simulated hour has been accepted yet. Start EVision on the Mac with EVision.command (it starts the simulator service), or run: python simulator/team1_simulator_service.py --organization OTHERCOMPANY")
                }
            } else if let error = research.simulatorSummary.errorMessage {
                EmptyStateView(symbol: "bolt.horizontal.circle", title: "Simulator unavailable", message: error, tone: .critical)
            } else {
                LoadingCard(message: "Connecting to the simulator stream…")
            }
        }
        .dsContainer()
    }

    // MARK: Forecast

    private var horizonPicker: AnyView {
        AnyView(HorizonPicker(selection: research.horizon) { research.setHorizon($0) })
    }

    @ViewBuilder
    private var forecastSection: some View {
        switch research.dataset {
        case .acn:
            if let record = research.acnFrame.value?.slot(research.horizon)?.current {
                ForecastHeroCard(
                    horizonLabel: horizonTitle(record.horizonHours),
                    targetText: TimeDisplay.format(record.targetEnd, zone: TimeDisplay.acnZone, style: .dayTime) + " PT (hour ending)",
                    issuedText: TimeDisplay.format(record.issuedAt, zone: TimeDisplay.acnZone, style: .dayTime) + " PT",
                    p50: record.p50Kwh, lower: record.interval80LowerKwh, upper: record.interval80UpperKwh,
                    sourceText: "FORECAST · ACN_PROXY_V1",
                    rawP10: record.rawQuantiles?.p10Kwh, rawP90: record.rawQuantiles?.p90Kwh,
                    emissionsText: record.emissionsProxy?.p50KgCo2.map { "\(Fmt.kwh($0, digits: 2)) kg CO₂e · HYPOTHETICAL (UAE factor on US data)" },
                    horizonPicker: horizonPicker,
                    explainTitle: "Why this forecast? · Evidence",
                    onExplain: { showEvidence = true }
                )
            } else if research.acnFrame.value != nil {
                EmptyStateView(symbol: "clock", title: "No forecast issued yet", message: "No \(Fmt.horizon(research.horizon)) forecast has been issued at this replay time.")
                    .dsCard()
            }
        case .urbanev:
            if let record = research.urbanRecord.value {
                if let selected = record.gate.selected {
                    ForecastHeroCard(
                        horizonLabel: record.taskSemantics.label,
                        targetText: "\(record.targetEndSourceClock) (source clock)",
                        issuedText: "\(record.originSourceClock) (origin)",
                        p50: selected.p50Kwh, lower: selected.intervalLowerKwh, upper: selected.intervalUpperKwh,
                        intervalLabel: selected.intervalKind ?? "Fixed planning interval",
                        sourceText: "FORECAST · \(record.gate.selectedSource ?? "")",
                        rawP10: record.gate.selectedSource == "TRANSFER" ? record.candidates.transfer.rawQuantiles?.p10Kwh : record.candidates.local.rawQuantiles?.p10Kwh,
                        rawP90: record.gate.selectedSource == "TRANSFER" ? record.candidates.transfer.rawQuantiles?.p90Kwh : record.candidates.local.rawQuantiles?.p90Kwh,
                        explainTitle: "Why this forecast? · Evidence",
                        onExplain: { showEvidence = true }
                    )
                } else {
                    VStack(alignment: .leading, spacing: DS.Spacing.s) {
                        Label("Forecast", systemImage: "chart.line.uptrend.xyaxis").font(DS.Typography.section)
                        WarningBanner(tone: .warning, title: "INSUFFICIENT FORECAST CONFIDENCE — MONITOR / REVIEW",
                                      message: record.gate.status)
                        Text("No trusted P50 or interval is shown for this case; the rejected models' intervals are not reused.")
                            .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    .dsContainer()
                }
            }
        case .simulator:
            if let summary = research.simulatorSummary.value,
               let forecast = summary.latestForecasts.first(where: { $0.horizonHours == research.horizon }) {
                ForecastHeroCard(
                    horizonLabel: horizonTitle(forecast.horizonHours),
                    targetText: TimeDisplay.format(forecast.targetHourEnd, zone: TimeDisplay.simulatorZone, style: .dayTime) + " (hour ending)",
                    issuedText: TimeDisplay.format(forecast.issuedAt, zone: TimeDisplay.simulatorZone, style: .dayTime),
                    p50: forecast.p50Kwh, lower: forecast.interval80LowerKwh, upper: forecast.interval80UpperKwh,
                    sourceText: "\(forecast.modelVersion) · run \(forecast.modelRunId.suffix(6))",
                    rawP10: forecast.p10Kwh, rawP90: forecast.p90Kwh,
                    emissionsText: "\(Fmt.kwh(forecast.emissionsProxy.p50KgCo2, digits: 2)) kg CO₂e · SIMULATED ESTIMATE",
                    staleNote: summary.forecastMatchesLatestReading && !summary.isStale ? nil
                        : "This forecast was issued for origin \(TimeDisplay.format(forecast.origin, zone: TimeDisplay.simulatorZone, style: .dayTime)); it is not shown as newly generated.",
                    horizonPicker: horizonPicker,
                    explainTitle: "Why this forecast? · Evidence",
                    onExplain: { showEvidence = true }
                )
            } else if research.simulatorSummary.value != nil {
                EmptyStateView(symbol: "chart.line.uptrend.xyaxis", title: "No forecast published",
                               message: "The simulator service has not published a forecast batch for this stream.", tone: .warning)
                    .dsCard()
            }
        }
    }

    private func horizonTitle(_ hours: Int) -> String {
        hours == 24 ? "24h-ahead target hour" : "+\(hours)h target hour"
    }

    // MARK: Mini trend (Home): simplified, no research metrics

    @ViewBuilder
    private var trendSection: some View {
        switch research.dataset {
        case .acn:
            if let series = research.acnSeries.value {
                ForecastTrendCard(
                    observed: acnObserved(series), forecasts: acnForecasts(series),
                    now: DateParser.parse(series.replayClock), observedLabel: "Replayed actual",
                    nowLabel: "Replay time", modeText: "REPLAYED EXTERNAL", horizonLabel: horizonTitle(series.horizonHours),
                    zone: TimeDisplay.acnZone, onOpenAnalysis: { app.selectedTab = .insights }
                )
            }
        case .simulator:
            if let series = research.simulatorSeries.value {
                ForecastTrendCard(
                    observed: simulatorObserved(series), forecasts: simulatorForecasts(series),
                    now: series.simulatedNow.flatMap(DateParser.parse), observedLabel: "Simulated observed",
                    nowLabel: "Simulated time", modeText: "SIMULATED DATA",
                    horizonLabel: horizonTitle(series.horizonHours ?? research.horizon),
                    zone: TimeDisplay.simulatorZone, onOpenAnalysis: { app.selectedTab = .insights }
                )
            }
        case .urbanev:
            // The UrbanEV handoff has no outcome labels, so there is no
            // forecast-vs-observed trend to draw; nothing is invented.
            EmptyView()
        }
    }

    // MARK: Actual vs forecast

    @ViewBuilder
    private var acnActualSection: some View {
        if let frame = research.acnFrame.value {
            let tracked = frame.trackedForecast ?? frame.slot(research.horizon)?.current
            if let record = tracked {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    ActualVsForecastCard(
                        forecastP50: record.p50Kwh, observedLabel: "Replayed actual",
                        outcomeStatus: record.outcome.status, actual: record.outcome.actualKwh, error: record.outcome.errorKwh,
                        availableText: record.outcome.availableAt.map { TimeDisplay.format($0, zone: TimeDisplay.acnZone, style: .dayTime) + " PT" },
                        targetText: TimeDisplay.format(record.targetEnd, zone: TimeDisplay.acnZone, style: .dayTime)
                    )
                    HStack {
                        if frame.trackedForecast == nil {
                            Button {
                                Task { await research.replay("track", value: .string(record.recordId)) }
                            } label: {
                                Label("Track this forecast", systemImage: "pin")
                            }
                        } else {
                            Button {
                                Task { await research.replay("track", value: .none) }
                            } label: {
                                Label("Stop tracking", systemImage: "pin.slash")
                            }
                        }
                        Spacer()
                        Button {
                            Task { await research.replay("next") }
                        } label: {
                            Label("Next hour", systemImage: "forward.end.fill")
                        }
                    }
                    .buttonStyle(.bordered)
                    .tint(DS.Palette.tealDeep)
                }
            }
        }
    }

    @ViewBuilder
    private var simulatorActualSection: some View {
        if let series = research.simulatorSeries.value,
           let point = series.forecastPoints.last(where: { $0.matched }) {
            ActualVsForecastCard(
                forecastP50: point.p50, observedLabel: "Simulated observed", outcomeStatus: "RELEASED",
                actual: point.observed, error: point.error, availableText: nil,
                targetText: TimeDisplay.format(point.targetHourEnd, zone: TimeDisplay.simulatorZone, style: .dayTime)
            )
        }
    }

    // MARK: Trust and decision

    @ViewBuilder
    private var trustSection: some View {
        switch research.dataset {
        case .acn:
            TrustDecisionCard(action: "UNAVAILABLE",
                              status: research.acnFrame.value?.decisions.note ?? "Transfer was not evaluated on ACN rows. UNAVAILABLE is not ABSTAIN.")
        case .urbanev:
            if let record = research.urbanRecord.value {
                LocalTransferComparison(record: record)
            } else if research.urbanRecord.isLoading || research.urbanRecord.value == nil {
                LoadingCard(message: "Loading LOCAL vs TRANSFER…")
            }
        case .simulator:
            TrustDecisionCard(action: "UNAVAILABLE",
                              status: "The simulator forecast has no TRANSFER / LOCAL / ABSTAIN evaluation (NOT EVALUATED). No UrbanEV gate is attached to simulated readings.")
        }
    }

    private var matchingRun: DecisionRun? {
        let runs = [research.latestRun].compactMap { $0 } + (research.planningRuns.value ?? [])
        switch research.dataset {
        case .acn:
            return nil
        case .urbanev:
            return runs.first { $0.matchesUrbanEV(zone: research.urbanZone, history: research.urbanHistory,
                                                   task: research.urbanTask, origin: research.currentOrigin) }
        case .simulator:
            return runs.first { $0.datasetId == "SIMULATOR" && $0.taskOrHorizon == "h\(research.horizon)" }
        }
    }

    @ViewBuilder
    private var decisionSection: some View {
        switch research.dataset {
        case .acn:
            InfrastructureDecisionCard(
                run: nil,
                emptyMessage: "ACN transfer and investment decisions are UNAVAILABLE in the research data, so EVision does not plan on ACN."
            )
        case .urbanev, .simulator:
            VStack(spacing: DS.Spacing.s) {
                InfrastructureDecisionCard(
                    run: matchingRun,
                    emptyMessage: "A forecast alone is not an infrastructure decision. Create a planning scenario with explicit SCENARIO assumptions.",
                    onPlan: { showPlanning = true }
                )
                if matchingRun != nil {
                    Button {
                        showPlanning = true
                    } label: {
                        Label("View planning evidence / new scenario", systemImage: "doc.text.magnifyingglass")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .tint(DS.Palette.tealDeep)
                }
            }
        }
    }

    private var systemSection: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("System status", symbol: "server.rack")
            if let context = research.context.value {
                KeyValueRow(label: "Tenant", value: "\(context.tenantDisplayName) · \(context.database)")
                if let run = context.latestImport {
                    KeyValueRow(label: "Research data import", value: run.status)
                    KeyValueRow(label: "Import run", value: run.importRunId, mono: true)
                    KeyValueRow(label: "Package checksums", value: run.packageChecksumsMatch == true ? "Match manifest" : "Not verified")
                    if let discrepancies = run.discrepancies, !discrepancies.isEmpty {
                        WarningBanner(tone: .warning, title: "Count discrepancies reported",
                                      message: discrepancies.map { "\($0.stream): documented \($0.documented), file \($0.actualRowsInFile)" }.joined(separator: "; "))
                    }
                } else {
                    WarningBanner(tone: .warning, title: "Research data not imported", message: "Run scripts/import_team1_handoff.py on the Mac.")
                }
                ForEach(context.notIncluded) { item in
                    KeyValueRow(label: item.displayName, value: item.integrationStatus)
                }
            } else if let error = research.context.errorMessage {
                WarningBanner(tone: .critical, title: "Backend connection failed", message: error)
            }
            Button {
                showEvidence = true
            } label: {
                Label("Evidence & audit", systemImage: "checkmark.shield")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.tealDeep)
        }
        .dsCard()
    }

    // MARK: Chart adapters

    private func acnObserved(_ series: AcnSeries) -> [ChartObservation] {
        series.observed.compactMap { item in
            DateParser.parse(item.targetEnd).map { ChartObservation(date: $0, value: item.actualKwh) }
        }
    }

    private func acnForecasts(_ series: AcnSeries) -> [ChartForecast] {
        series.forecastPoints.compactMap { point in
            guard let target = DateParser.parse(point.targetEnd) else { return nil }
            return ChartForecast(id: point.recordId, target: target, issued: DateParser.parse(point.issuedAt), p50: point.p50Kwh,
                                 lower: point.interval80LowerKwh, upper: point.interval80UpperKwh, observed: point.actualKwh,
                                 observedStatus: point.actualStatus, error: point.errorKwh, isFuture: point.isFutureTarget)
        }
    }

    private func simulatorObserved(_ series: SimulatorSeries) -> [ChartObservation] {
        series.observed.compactMap { item in
            DateParser.parse(item.timestampHour).map { ChartObservation(date: $0, value: item.energyKwh) }
        }
    }

    private func simulatorForecasts(_ series: SimulatorSeries) -> [ChartForecast] {
        series.forecastPoints.compactMap { point in
            guard let target = DateParser.parse(point.targetHourEnd) else { return nil }
            return ChartForecast(id: "\(point.forecastId ?? 0)-\(point.targetHourEnd)", target: target, issued: DateParser.parse(point.issuedAt),
                                 p50: point.p50, lower: point.lower, upper: point.upper, observed: point.observed,
                                 observedStatus: point.matched ? "RELEASED" : "NOT_YET_AVAILABLE", error: point.error,
                                 isFuture: point.isFutureTarget)
        }
    }
}

/// Step through UrbanEV forecast origins (source clock, never converted).
struct OriginStepper: View {
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            Button { research.stepOrigin(-24) } label: { Image(systemName: "chevron.backward.2") }
                .accessibilityLabel("Back one day")
            Button { research.stepOrigin(-1) } label: { Image(systemName: "chevron.backward") }
                .accessibilityLabel("Previous origin hour")
            VStack(spacing: 0) {
                Text("Forecast origin (source clock)").font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                Text(research.currentOrigin ?? "—").font(DS.Typography.body.monospacedDigit().weight(.semibold))
            }
            .frame(maxWidth: .infinity)
            Button { research.stepOrigin(1) } label: { Image(systemName: "chevron.forward") }
                .accessibilityLabel("Next origin hour")
            Button { research.stepOrigin(24) } label: { Image(systemName: "chevron.forward.2") }
                .accessibilityLabel("Forward one day")
        }
        .buttonStyle(.bordered)
        .tint(DS.Palette.tealDeep)
        .dsInset()
    }
}
