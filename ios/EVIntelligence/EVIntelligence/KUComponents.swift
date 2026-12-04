import Charts
import SwiftUI

extension KUChargerType {
    var title: String {
        "\(make ?? "Unknown make")\(model.map { " \($0)" } ?? "") · \(Fmt.energy(listedKw)) kW listed"
    }
}

// MARK: - KU workspace bar (campus · data · mode) — same visual system as External Research

struct KUWorkspaceBar: View {
    @EnvironmentObject private var ku: KUStore
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.xs) {
                Image(systemName: "building.2").foregroundStyle(DS.Palette.teal).accessibilityHidden(true)
                Text("Khalifa University").font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Text("· evision_ku (protected)").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary)
                Spacer(minLength: DS.Spacing.xs)
                Text(ku.freshnessText).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            if sizeClass == .regular {
                CampusSwitcher()
                HStack(spacing: DS.Spacing.s) {
                    dataMenu
                    KUModePicker()
                    Spacer(minLength: DS.Spacing.s)
                    EvidenceModeBadge(mode: ku.mode.dataMode)
                }
            } else {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack(spacing: DS.Spacing.s) {
                        campusMenu
                        dataMenu
                    }
                    KUModePicker()
                    EvidenceModeBadge(mode: ku.mode.dataMode)
                }
            }
            ForecastLevelPicker()
            EvidenceLadderStrip()
            if let error = ku.actionError {
                WarningBanner(tone: .warning, title: "Request not applied", message: error)
            }
        }
        .dsCard(padding: DS.Spacing.s + 2)
    }

    private var campusMenu: some View {
        Menu {
            ForEach(ku.context.value?.campuses ?? []) { item in
                Button(item.campusName) { ku.selectCampus(item.campus) }
            }
        } label: {
            SelectorChip(title: "Campus", value: ku.campusName, symbol: "mappin.and.ellipse")
        }
    }

    private var dataMenu: some View {
        Menu {
            Section("Available") {
                Button {
                } label: {
                    Label("Monthly EV Energy · \(ku.campusInfo?.data.scopeLabel ?? "")", systemImage: "calendar")
                }
            }
            Section("Not available for KU") {
                Text("Hourly / real-time charger telemetry")
                Text("Session-level logs")
            }
        } label: {
            SelectorChip(title: "Data", value: "Monthly EV Energy", symbol: "calendar")
        }
    }
}

/// iPad: Main / SAN as large tiles that state what each campus can support.
struct CampusSwitcher: View {
    @EnvironmentObject private var ku: KUStore

    private func caption(_ campus: KUCampus) -> String {
        let assets = "\(campus.inventory.listedAssets) listed assets"
        if campus.forecastKind == "SHORT_HISTORY" {
            return "\(assets) · \(campus.data.months) months · short-history estimate"
        }
        if campus.forecastAvailable {
            return "\(assets) · \(campus.data.months) months metered"
        }
        return "\(assets) · demand forecast unavailable"
    }

    var body: some View {
        HStack(spacing: DS.Spacing.xs) {
            ForEach(ku.context.value?.campuses ?? []) { item in
                let selected = item.campus == ku.campus
                Button {
                    ku.selectCampus(item.campus)
                } label: {
                    HStack(alignment: .top, spacing: DS.Spacing.s) {
                        Image(systemName: item.campus == "SAN" ? "building.columns" : "building.2.crop.circle")
                            .font(.headline)
                            .foregroundStyle(selected ? DS.Palette.surface : DS.Palette.teal)
                            .frame(width: 34, height: 34)
                            .background(selected ? DS.Palette.tealDeep : DS.Palette.tealSoft,
                                        in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.campusName).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                            Text(caption(item)).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(DS.Spacing.s)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(selected ? DS.Palette.surface : DS.Palette.surfaceMuted,
                                in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                        .strokeBorder(selected ? DS.Palette.teal : Color.clear, lineWidth: 1.5))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(item.campusName). \(caption(item))")
                .accessibilityAddTraits(selected ? .isSelected : [])
            }
        }
    }
}

/// Historical / Replay / Scenario. Disabled modes say why.
struct KUModePicker: View {
    @EnvironmentObject private var ku: KUStore

    private var available: [String] { ku.campusInfo?.modesAvailable ?? ["HISTORICAL"] }

    var body: some View {
        HStack(spacing: DS.Spacing.xxs) {
            ForEach(KUMode.allCases) { mode in
                let enabled = available.contains(mode.rawValue)
                let selected = ku.mode == mode
                Button {
                    Task { await ku.setMode(mode) }
                } label: {
                    Label(mode.title, systemImage: mode.symbol)
                        .font(DS.Typography.body.weight(.semibold))
                        .frame(minHeight: 34)
                        .padding(.horizontal, DS.Spacing.s)
                        .foregroundStyle(selected ? DS.Palette.tealDeep : (enabled ? DS.Palette.inkSecondary : DS.Palette.inkTertiary))
                        .background(selected ? DS.Palette.tealSoft : Color.clear,
                                    in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
                }
                .buttonStyle(.plain)
                .disabled(!enabled || ku.busy)
                .accessibilityLabel("\(mode.title) mode. \(enabled ? mode.caption : "Unavailable: no forecastable monthly series")")
                .accessibilityAddTraits(selected ? .isSelected : [])
            }
        }
        .padding(3)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}

// MARK: - Purpose path (Demand → Forecast → Infrastructure → What-If → Decision)

enum PurposeStage: Int, CaseIterable, Identifiable {
    case demand, forecast, infrastructure, whatIf, decision

    var id: Int { rawValue }

    var title: String {
        switch self {
        case .demand: return "Demand"
        case .forecast: return "Forecast"
        case .infrastructure: return "Infrastructure"
        case .whatIf: return "What-If"
        case .decision: return "Decision"
        }
    }

    var question: String {
        switch self {
        case .demand: return "What happened?"
        case .forecast: return "What next · how sure?"
        case .infrastructure: return "What do we have?"
        case .whatIf: return "Add / remove capacity"
        case .decision: return "Invest · Monitor · Abstain"
        }
    }

    var symbol: String {
        switch self {
        case .demand: return "bolt.fill"
        case .forecast: return "chart.line.uptrend.xyaxis"
        case .infrastructure: return "ev.charger"
        case .whatIf: return "slider.horizontal.3"
        case .decision: return "checkmark.seal"
        }
    }
}

struct PurposePathView: View {
    var highlight: PurposeStage? = nil
    var unavailable: Set<PurposeStage> = []

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.xxs) { items(showQuestion: true) }
            HStack(spacing: DS.Spacing.xxs) { items(showQuestion: false) }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: DS.Spacing.xxs) { items(showQuestion: false) }
            }
        }
        .padding(.horizontal, DS.Spacing.s)
        .padding(.vertical, DS.Spacing.xs)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("EVision decision path: Demand, Forecast, Infrastructure, What-If, Decision")
    }

    @ViewBuilder
    private func items(showQuestion: Bool) -> some View {
        ForEach(PurposeStage.allCases) { stage in
            let active = stage == highlight
            let off = unavailable.contains(stage)
            HStack(spacing: DS.Spacing.xxs) {
                Image(systemName: stage.symbol)
                    .font(.caption.weight(.bold))
                    .foregroundStyle(active ? DS.Palette.surface : (off ? DS.Palette.inkTertiary : DS.Palette.teal))
                    .frame(width: 22, height: 22)
                    .background(active ? DS.Palette.tealDeep : (off ? DS.Palette.graySoft : DS.Palette.tealSoft), in: Circle())
                VStack(alignment: .leading, spacing: 0) {
                    Text(stage.title).font(.caption.weight(.semibold)).foregroundStyle(off ? DS.Palette.inkTertiary : DS.Palette.ink)
                    if showQuestion {
                        Text(off ? "Unavailable" : stage.question).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).lineLimit(1)
                    }
                }
            }
            .fixedSize()
            if stage != .decision {
                Image(systemName: "chevron.right").font(.caption2.weight(.bold)).foregroundStyle(DS.Palette.inkTertiary)
                    .frame(maxWidth: showQuestion ? .infinity : nil)
            }
        }
    }
}

// MARK: - Monthly horizon picker (Next month / +3 / +6 / +12) — never hours

struct MonthHorizonPicker: View {
    @EnvironmentObject private var ku: KUStore

    var body: some View {
        HStack(spacing: DS.Spacing.xxs) {
            ForEach(ku.horizons) { item in
                let available = ku.forecast.value?.forecast.contains { $0.horizonMonths == item.months } ?? false
                Button {
                    ku.horizon = item.months
                } label: {
                    Text(item.label)
                        .font(DS.Typography.body.weight(.semibold))
                        .frame(minWidth: 64, minHeight: 34)
                        .padding(.horizontal, 4)
                        .foregroundStyle(item.months == ku.horizon ? DS.Palette.tealDeep : DS.Palette.inkSecondary)
                        .background(item.months == ku.horizon ? DS.Palette.tealSoft : Color.clear,
                                    in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
                }
                .buttonStyle(.plain)
                .disabled(!available)
                .accessibilityLabel("\(item.label) target month")
                .accessibilityAddTraits(item.months == ku.horizon ? .isSelected : [])
            }
        }
        .padding(3)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}

// MARK: - Forecast MODEL badge (third concept: not Team 1 trust, not Team 2 decision)

struct ForecastModelBadge: View {
    let name: String
    var family: String? = nil
    var hybridWon: Bool = false
    var caption: String = "FORECAST MODEL · AUTO BEST"

    var body: some View {
        HStack(spacing: DS.Spacing.xs) {
            Image(systemName: hybridWon ? "square.stack.3d.up.fill" : "function")
                .font(.caption.weight(.bold))
                .foregroundStyle(DS.Palette.model)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                Text(caption).font(.caption2.weight(.heavy)).tracking(0.5).foregroundStyle(DS.Palette.model)
                Text(name).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink).lineLimit(2)
            }
        }
        .padding(.horizontal, DS.Spacing.s)
        .padding(.vertical, DS.Spacing.xs)
        .background(DS.Palette.modelSoft, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous)
            .strokeBorder(DS.Palette.model.opacity(0.35), style: StrokeStyle(lineWidth: 1, dash: [4, 2])))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(caption.capitalized): \(name)")
    }
}

// MARK: - Chart adapters

enum KUChartData {
    static func observations(_ values: [KUMonthValue]) -> [ChartObservation] {
        values.compactMap { item in MonthKey.date(item.month).map { ChartObservation(date: $0, value: item.kwh) } }
    }

    static func forecasts(_ view: KUForecastView) -> [ChartForecast] {
        let pairs = Dictionary(uniqueKeysWithValues: view.pairs.map { ($0.targetMonth, $0) })
        let vintage = view.run.flatMap { MonthKey.date($0.forecastVintage) }
        return view.forecast.compactMap { row in
            guard let target = MonthKey.date(row.targetMonth) else { return nil }
            let pair = pairs[row.targetMonth]
            return ChartForecast(id: row.targetMonth, target: target, issued: vintage, p50: row.p50Kwh,
                                 lower: row.intervalLoKwh, upper: row.intervalHiKwh, observed: pair?.observedKwh,
                                 observedStatus: pair == nil ? "NOT_YET_AVAILABLE" : "RELEASED", error: pair?.errorKwh,
                                 isFuture: pair == nil)
        }
    }

    static func line(_ rows: [KUForecastRow]) -> [ChartObservation] {
        rows.compactMap { row in MonthKey.date(row.targetMonth).map { ChartObservation(date: $0, value: row.p50Kwh) } }
    }

    static func boundary(_ view: KUForecastView) -> Date? {
        view.run.flatMap { MonthKey.date($0.forecastVintage) }
    }
}

// MARK: - Demand trend (Home mini chart)

struct DemandTrendCard: View {
    let view: KUForecastView
    let onOpenAnalysis: () -> Void

    private var recentHistory: [KUMonthValue] { Array(view.history.suffix(24)) }

    private var last12: Double? {
        let values = view.history.suffix(12).map(\.kwh)
        return values.count == 12 ? values.reduce(0, +) : nil
    }

    private var previous12: Double? {
        guard view.history.count >= 24 else { return nil }
        let values = view.history.suffix(24).prefix(12).map(\.kwh)
        return values.reduce(0, +)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .firstTextBaseline) {
                SectionHeader("Demand trend", subtitle: "\(view.scopeLabel) · monthly kWh", symbol: "bolt.fill")
                EvidenceModeBadge(mode: DataModeKind.from(view.sourceLabel))
            }
            if view.history.isEmpty {
                EmptyStateView(symbol: "calendar.badge.exclamationmark", title: "No monthly energy series",
                               message: view.reason ?? "No historical monthly energy series has been imported.")
            } else {
                ForecastObservedChart(
                    observed: KUChartData.observations(recentHistory),
                    forecasts: view.available ? KUChartData.forecasts(view) : [],
                    now: view.available ? KUChartData.boundary(view) : nil,
                    observedLabel: "Measured", forecastLabel: "Forecast P50", nowLabel: "Forecast origin",
                    modeText: view.sourceLabel, horizonLabel: "monthly", zone: TimeZone(secondsFromGMT: 0) ?? .current,
                    compact: true, unit: .month,
                    secondaryObserved: KUChartData.observations(view.observedAfter), secondaryObservedLabel: view.observedAfterLabel
                )
                HStack(spacing: DS.Spacing.m) {
                    Label("Measured", systemImage: "circle.fill").foregroundStyle(DS.Palette.observed)
                    if !view.observedAfter.isEmpty {
                        Label(view.observedAfterLabel, systemImage: "square.fill").foregroundStyle(DS.Palette.observedAfter)
                    }
                    if view.available {
                        Label("Forecast P50", systemImage: "diamond.fill").foregroundStyle(DS.Palette.forecast)
                    }
                }
                .font(.caption)
                HStack(alignment: .top) {
                    MetricTile(label: "Latest month", value: Fmt.energy(view.history.last?.kwh), unit: "kWh",
                               caption: MonthKey.label(view.history.last?.month))
                    MetricTile(label: "Last 12 months", value: Fmt.energy(last12), unit: "kWh",
                               caption: changeText)
                }
            }
            Button(action: onOpenAnalysis) {
                Label("View forecast analysis", systemImage: "arrow.right.circle")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.tealDeep)
        }
        .dsCard()
    }

    private var changeText: String {
        guard let last12, let previous12, previous12 > 0 else { return "Needs 24 months for a year-on-year change" }
        let change = (last12 - previous12) / previous12
        return "\(Fmt.signed(change * 100, digits: 1))% vs previous 12 months"
    }
}

// MARK: - Full forecast-vs-actual (Insights)

struct KUForecastChartCard: View {
    @EnvironmentObject private var ku: KUStore
    let view: KUForecastView
    var title: String = "Forecast performance"

    private var comparisons: [ChartComparisonSeries] {
        var out: [ChartComparisonSeries] = []
        if let compare = ku.compare.value {
            let colors = [DS.Palette.compareA, DS.Palette.compareB]
            for (index, series) in compare.series.filter({ !$0.selected }).prefix(2).enumerated() {
                out.append(ChartComparisonSeries(id: series.key, label: series.name, points: KUChartData.line(series.rows), color: colors[index]))
            }
        } else if let previous = view.previousForecast {
            out.append(ChartComparisonSeries(id: "previous", label: "Previous forecast · \(MonthKey.label(previous.vintage)) vintage",
                                             points: KUChartData.line(previous.rows), color: DS.Palette.vintage))
        }
        return out
    }

    private var observedAfterSubtitle: String {
        switch view.mode {
        case "REPLAY": return "Replayed actual months appear only when the replay clock reaches them; the hidden future is never sent to the app."
        case "SIMULATED_FUTURE": return "Simulated observed months are synthetic (KU SIMULATED FUTURE), never measured, and never used for training."
        default: return "All measured months are shown; the forecast starts after the last measured month."
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top) {
                    SectionHeader(title, subtitle: "Monthly kWh · x-axis: months · joined by exact target month", symbol: "chart.xyaxis.line")
                    EvidenceModeBadge(mode: DataModeKind.from(view.sourceLabel))
                }
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader(title, subtitle: "Monthly kWh · joined by exact target month", symbol: "chart.xyaxis.line")
                    EvidenceModeBadge(mode: DataModeKind.from(view.sourceLabel))
                }
            }
            Text(observedAfterSubtitle).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            ForecastObservedChart(
                observed: KUChartData.observations(view.history),
                forecasts: KUChartData.forecasts(view),
                now: KUChartData.boundary(view),
                observedLabel: "Measured", forecastLabel: "Forecast P50",
                nowLabel: view.mode == "REPLAY" ? "Cutoff" : "Forecast origin",
                modeText: view.sourceLabel, horizonLabel: "monthly targets", zone: TimeZone(secondsFromGMT: 0) ?? .current,
                unit: .month,
                secondaryObserved: KUChartData.observations(view.observedAfter), secondaryObservedLabel: view.observedAfterLabel,
                comparisons: comparisons,
                bandLabel: "Empirical 80% interval (validation errors)"
            )
            metrics
        }
        .dsContainer()
    }

    @ViewBuilder
    private var metrics: some View {
        if let metrics = view.metrics {
            if metrics.shown == true {
                HStack(spacing: DS.Spacing.l) {
                    MetricTile(label: "MAE", value: Fmt.energy(metrics.mae), unit: "kWh")
                    MetricTile(label: "RMSE", value: Fmt.energy(metrics.rmse), unit: "kWh")
                    if metrics.smape != nil {
                        MetricTile(label: "sMAPE", value: Fmt.number(metrics.smape, digits: 1), unit: "%")
                    }
                    MetricTile(label: "80% interval coverage", value: Fmt.percent(metrics.intervalCoverage), caption: "n = \(metrics.nPairs ?? 0) months")
                }
                .dsInset()
            } else {
                WarningBanner(tone: .neutral, title: "Aggregate metrics withheld",
                              message: metrics.note ?? "Not enough matched months yet. Per-month errors are shown on tap.")
            }
        }
    }
}

// MARK: - Replay / simulated-future control (KU Monthly Monitoring)

struct KUReplayControlCard: View {
    @EnvironmentObject private var ku: KUStore
    let view: KUForecastView

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Eyebrow(text: view.mode == "REPLAY" ? "KU monthly historical replay" : "KU simulated future")
                    Text(view.replay?.clockLabel ?? "Clock unavailable")
                        .font(DS.Typography.kpi).monospacedDigit().contentTransition(.numericText())
                }
                Spacer()
                EvidenceModeBadge(mode: DataModeKind.from(view.sourceLabel))
            }
            if view.mode == "REPLAY" { replaySettings } else { simulatedNote }
            if let replay = view.replay { progress(replay) }
            controls
        }
        .dsCard()
    }

    private var replaySettings: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) { cutoffMenu; forecastModePicker; Spacer(minLength: 0) }
            VStack(alignment: .leading, spacing: DS.Spacing.s) { cutoffMenu; forecastModePicker }
        }
    }

    private var cutoffMenu: some View {
        Menu {
            ForEach(ku.replayCutoffs.reversed(), id: \.self) { month in
                Button(MonthKey.label(month)) { Task { await ku.setCutoff(month) } }
            }
        } label: {
            SelectorChip(title: "Cutoff (later months hidden)", value: MonthKey.label(view.replay?.cutoff), symbol: "scissors")
        }
        .disabled(ku.busy)
    }

    private var forecastModePicker: some View {
        HStack(spacing: DS.Spacing.xxs) {
            modeButton("Fixed-origin evaluation", value: "FIXED_ORIGIN", symbol: "pin")
            modeButton("Rolling reforecast", value: "ROLLING", symbol: "arrow.triangle.2.circlepath")
        }
        .padding(3)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }

    private func modeButton(_ title: String, value: String, symbol: String) -> some View {
        let selected = view.forecastMode == value
        return Button {
            Task { await ku.setForecastMode(value) }
        } label: {
            Label(title, systemImage: symbol)
                .font(DS.Typography.meta.weight(.semibold))
                .frame(minHeight: 34)
                .padding(.horizontal, DS.Spacing.s)
                .foregroundStyle(selected ? DS.Palette.tealDeep : DS.Palette.inkSecondary)
                .background(selected ? DS.Palette.tealSoft : Color.clear, in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
        }
        .buttonStyle(.plain)
        .disabled(ku.busy)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var simulatedNote: some View {
        WarningBanner(tone: .warning, title: "KU SIMULATED FUTURE — synthetic months",
                      message: "Each step reveals one SIMULATED month generated from the latest vintage's P50 plus a resampled validation error (seeded). It is labelled “Simulated observed”, stored apart from measured data, and never used to retrain. Rolling reforecast is disabled in this mode.")
    }

    private func progress(_ replay: KUReplayInfo) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            GeometryReader { geometry in
                let fraction = replay.maxReveal > 0 ? CGFloat(replay.revealedCount) / CGFloat(replay.maxReveal) : 0
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 3).fill(DS.Palette.surfaceMuted)
                        .overlay(HatchPattern().stroke(DS.Palette.border, lineWidth: 1).clipShape(RoundedRectangle(cornerRadius: 3)))
                    RoundedRectangle(cornerRadius: 3).fill(DS.Palette.teal.opacity(0.55)).frame(width: max(2, geometry.size.width * fraction))
                }
            }
            .frame(height: 10)
            .accessibilityHidden(true)
            HStack {
                Text("\(replay.revealedCount) of \(replay.maxReveal) months revealed")
                Spacer()
                Text(replay.nextMonth.map { "Next: \(MonthKey.label($0))" } ?? "All hold-out months revealed")
            }
            .font(.caption.monospacedDigit())
            .foregroundStyle(DS.Palette.inkSecondary)
        }
        .accessibilityElement(children: .combine)
    }

    private var controls: some View {
        HStack(spacing: DS.Spacing.s) {
            Button {
                Task { await ku.back() }
            } label: {
                Image(systemName: "backward.end.fill").frame(minWidth: DS.Layout.minTouch, minHeight: DS.Layout.minTouch)
            }
            .buttonStyle(.bordered)
            .disabled(!(view.replay?.canStepBack ?? false) || ku.busy)
            .accessibilityLabel("Previous month")
            Button {
                Task { await ku.step() }
            } label: {
                Label("Next month", systemImage: "forward.end.fill")
                    .font(DS.Typography.body.weight(.semibold))
                    .frame(minWidth: 120, minHeight: DS.Layout.minTouch)
            }
            .buttonStyle(.borderedProminent)
            .tint(DS.Palette.teal)
            .disabled(!(view.replay?.canStepForward ?? false) || ku.busy)
            Button {
                Task { await ku.resetReplay() }
            } label: {
                Label("Exit to historical", systemImage: "arrow.counterclockwise").frame(minHeight: DS.Layout.minTouch)
            }
            .buttonStyle(.bordered)
            .disabled(ku.busy)
            Spacer(minLength: 0)
            if ku.busy { ProgressView() }
        }
        .tint(DS.Palette.tealDeep)
    }
}

// MARK: - Model leaderboard (Insights › Model Lab)

struct ModelLeaderboardView: View {
    @EnvironmentObject private var ku: KUStore
    let lab: KUModelLab
    @State private var expanded: String?
    @State private var showSkipped = false

    private var ranked: [KUCandidate] { lab.leaderboard.filter { $0.rank != nil }.sorted { ($0.rank ?? 0) < ($1.rank ?? 0) } }
    private var notRanked: [KUCandidate] { lab.leaderboard.filter { $0.rank == nil } }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top) {
                    SectionHeader("Model Lab · leaderboard", subtitle: "Rolling-origin validation on training months only (vintage \(MonthKey.label(lab.forecastVintage)))", symbol: "list.number")
                    StatusBadge(text: "AUTO BEST", tone: .info, symbol: "wand.and.stars")
                }
                SectionHeader("Model Lab · leaderboard", subtitle: "Rolling-origin validation, training months only", symbol: "list.number")
            }
            if let selected = lab.selected {
                selectedSummary(selected)
            }
            header
            ForEach(ranked) { row in
                candidateRow(row)
                if row.id != ranked.last?.id { Divider() }
            }
            DisclosureGroup(isExpanded: $showSkipped) {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    ForEach(notRanked) { row in
                        HStack(alignment: .top) {
                            StatusBadge(text: row.status == "SKIPPED" ? "SKIPPED" : "FAILED / INELIGIBLE", tone: row.status == "SKIPPED" ? .neutral : .warning)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(row.name).font(DS.Typography.meta.weight(.semibold))
                                Text(row.reason ?? "No reason recorded").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                    ForEach(extraSkipped) { item in
                        HStack(alignment: .top) {
                            StatusBadge(text: "NOT TRAINED", tone: .neutral)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.name).font(DS.Typography.meta.weight(.semibold))
                                Text(item.reason ?? "").font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
                .padding(.top, DS.Spacing.xs)
            } label: {
                Text("\(notRanked.count + extraSkipped.count) candidates skipped, failed or not trained — with reasons")
                    .font(DS.Typography.meta.weight(.semibold))
            }
            if let design = lab.validationDesign {
                Text("\(design.method): \(design.nFolds) origins (\(design.warmupFolds) warm-up for interval/hybrid calibration, \(design.scoringFolds) scored), horizons 1–\(design.maxHorizon) months, earliest fold trains on \(design.firstFoldTrainingMonths) months. Hold-out months after the cutoff are never used.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }

    private var extraSkipped: [KUSkipped] {
        let keys = Set(lab.leaderboard.map(\.key))
        return (lab.candidatesSkipped ?? []).filter { !keys.contains($0.key) }
    }

    private func selectedSummary(_ selected: KUSelected) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack {
                ForecastModelBadge(name: selected.name, family: selected.family, hybridWon: selected.hybridWonValidation)
                Spacer(minLength: 0)
            }
            Text("Why selected").font(DS.Typography.meta.weight(.semibold))
            Text(selected.whySelected.summary).font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
            ForEach(selected.whySelected.evidence, id: \.self) { item in
                Label(item, systemImage: "checkmark.circle").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let hybrid = lab.hybrid, !hybrid.finalWeights.isEmpty {
                HybridWeightsView(weights: hybrid.finalWeights, won: hybrid.won)
            }
        }
        .dsInset(.info)
    }

    private var header: some View {
        HStack {
            Text("#").frame(width: 24, alignment: .leading)
            Text("Model")
            Spacer()
            Text("MAE kWh").frame(minWidth: 70, alignment: .trailing)
            Text("sMAPE").frame(minWidth: 56, alignment: .trailing)
            Text("Coverage").frame(minWidth: 64, alignment: .trailing)
        }
        .font(.caption2.weight(.semibold))
        .foregroundStyle(DS.Palette.inkTertiary)
    }

    private func candidateRow(_ row: KUCandidate) -> some View {
        let isOpen = expanded == row.key
        let inCompare = ku.compareKeys.contains(row.key)
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Button {
                withAnimation(.easeInOut(duration: 0.18)) { expanded = isOpen ? nil : row.key }
            } label: {
                HStack {
                    Text("\(row.rank ?? 0)").font(DS.Typography.meta.monospacedDigit()).frame(width: 24, alignment: .leading)
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(spacing: DS.Spacing.xxs) {
                            Text(row.name).font(DS.Typography.meta.weight(row.selected == true ? .bold : .regular)).foregroundStyle(DS.Palette.ink)
                            if row.selected == true { StatusBadge(text: "SELECTED", tone: .info) }
                        }
                        Text(row.family.replacingOccurrences(of: "_", with: " ").lowercased()).font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    Spacer()
                    Text(Fmt.energy(row.validation?.mae)).frame(minWidth: 70, alignment: .trailing)
                    Text(row.validation?.smape.map { String(format: "%.1f%%", $0) } ?? "—").frame(minWidth: 56, alignment: .trailing)
                    Text(Fmt.percent(row.validation?.intervalCoverage)).frame(minWidth: 64, alignment: .trailing)
                }
                .font(DS.Typography.meta.monospacedDigit())
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if isOpen {
                VStack(alignment: .leading, spacing: 2) {
                    KeyValueRow(label: "RMSE", value: "\(Fmt.energy(row.validation?.rmse)) kWh")
                    KeyValueRow(label: "Bias (actual − forecast)", value: "\(Fmt.signedEnergy(row.validation?.bias)) kWh")
                    KeyValueRow(label: "80% interval mean width", value: "\(Fmt.energy(row.validation?.intervalMeanWidth)) kWh")
                    KeyValueRow(label: "Validation pairs", value: "\(row.validation?.nPairs ?? 0)")
                    KeyValueRow(label: "Fold-to-fold MAE variation", value: Fmt.number(row.validation?.foldMaeCv))
                    KeyValueRow(label: "Convergence warnings", value: "\(row.convergenceWarningFolds ?? 0) folds")
                    KeyValueRow(label: "Explanation method", value: row.explanationMethod ?? "—")
                    if let description = row.description, !description.isEmpty {
                        Text(description).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    if row.selected != true {
                        Button {
                            var keys = ku.compareKeys.filter { $0 != row.key }
                            if !inCompare { keys.append(row.key) }
                            ku.setCompare(Array(keys.suffix(2)))
                        } label: {
                            Label(inCompare ? "Remove from chart" : "Compare on chart (max 2)", systemImage: inCompare ? "minus.circle" : "plus.circle")
                        }
                        .buttonStyle(.bordered)
                        .tint(DS.Palette.model)
                        .font(DS.Typography.meta)
                    }
                }
                .dsInset()
            }
        }
    }
}

struct HybridWeightsView: View {
    let weights: [KUWeight]
    let won: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            Text(won ? "Hybrid components (selected — won validation)" : "Hybrid candidate components (not selected — did not win validation)")
                .font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(weights) { item in
                HStack(spacing: DS.Spacing.s) {
                    Text(item.name).font(.caption).lineLimit(1).frame(minWidth: 120, alignment: .leading)
                    GeometryReader { geometry in
                        Capsule().fill(DS.Palette.model.opacity(0.7))
                            .frame(width: max(3, geometry.size.width * CGFloat(item.weight)), height: 7)
                            .frame(maxHeight: .infinity)
                    }
                    .frame(height: 9)
                    Text(Fmt.percent(item.weight)).font(.caption.monospacedDigit()).frame(minWidth: 40, alignment: .trailing)
                }
                .accessibilityElement(children: .combine)
            }
            Text("Weights ∝ 1 / validation MAE, chosen without hold-out months.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
    }
}

// MARK: - Verified inventory

struct InfrastructureInventoryCard: View {
    let inventory: KUInventory
    var coveredAssetIds: Set<String> = []
    var compact: Bool = false
    @State private var selectedAsset: KUAsset?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Infrastructure", subtitle: inventory.sourceLabel, symbol: "ev.charger")
                InfrastructureEvidenceBadge(status: inventory.evidence)
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), spacing: DS.Spacing.m, alignment: .topLeading)], alignment: .leading, spacing: DS.Spacing.s) {
                MetricTile(label: "Listed charging assets", value: "\(inventory.summary.listedAssets)", caption: "stations as listed — not ports")
                MetricTile(label: "Metered assets", value: "\(inventory.summary.meteredAssets)", caption: inventory.campus == "SAN" ? "SAN is metered per feeder" : "\(inventory.summary.unmeteredAssets) without a meter")
                MetricTile(label: "Listed kW (sum)", value: Fmt.energy(inventory.summary.listedKwTotal), unit: "kW", caption: "nameplate sum, not a feeder rating")
                if inventory.summary.loadSettingAvailable {
                    MetricTile(label: "Load-setting kW (sum)", value: Fmt.energy(inventory.summary.loadSettingKwTotal), unit: "kW", caption: "as configured in the spec text")
                }
                MetricTile(label: "Ports / connectors", value: "UNKNOWN", caption: "not stated by facilities", tone: .neutral)
                MetricTile(label: "Electrical limit", value: inventory.summary.electricalLimitEvidence, caption: "feeder / transformer", tone: .neutral)
                MetricTile(label: "Cost evidence", value: inventory.summary.costEvidence, caption: "no quotation supplied", tone: .neutral)
            }
            if !compact {
                assetGrid
                Text("“Dual” / “2 Chargers” wording is preserved but never converted into two full-rated ports; listed kW is used exactly as written. Source: \(inventory.sourceFile) (\(inventory.sourceOwner)). Read-only — What-If works on copies.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
        .sheet(item: $selectedAsset) { asset in
            NavigationStack { AssetDetailSheet(asset: asset) }
        }
    }

    private var assetGrid: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: DS.Spacing.xs, alignment: .top)], spacing: DS.Spacing.xs) {
            ForEach(inventory.assets) { asset in
                Button { selectedAsset = asset } label: { assetTile(asset) }
                    .buttonStyle(.plain)
            }
        }
    }

    private func assetTile(_ asset: KUAsset) -> some View {
        let inScope = coveredAssetIds.contains(asset.assetId)
        return VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: DS.Spacing.xxs) {
                Image(systemName: "ev.charger.fill").foregroundStyle(DS.Palette.teal)
                Text(asset.assetId.replacingOccurrences(of: "KU-\(asset.campus)-", with: "")).font(.caption.weight(.bold))
                Spacer(minLength: 0)
                Text("\(Fmt.energy(asset.listedKw)) kW").font(.caption.monospacedDigit().weight(.semibold))
            }
            Text(asset.make ?? "Make not listed").font(.caption2).foregroundStyle(DS.Palette.inkSecondary).lineLimit(1)
            Text([asset.building, asset.location].compactMap { $0 }.joined(separator: " · ")).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).lineLimit(1)
            HStack(spacing: 3) {
                StatusBadge(text: asset.metered ? "METERED" : (asset.campus == "SAN" ? "FEEDER" : "NO METER"), tone: asset.metered ? .healthy : .neutral)
                if inScope { StatusBadge(text: "IN DEMAND SCOPE", tone: .info) }
            }
        }
        .padding(DS.Spacing.xs)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control - 2, style: .continuous))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(asset.assetId), \(asset.make ?? ""), \(Fmt.energy(asset.listedKw)) kilowatts listed, \(asset.metered ? "metered" : "not metered")")
    }
}

struct AssetDetailSheet: View {
    let asset: KUAsset
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                HStack {
                    InfrastructureEvidenceBadge(status: asset.evidence)
                    Text("LISTED CHARGING ASSET").font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
                }
                Text(asset.assetDescription).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
                VStack(alignment: .leading, spacing: 0) {
                    KeyValueRow(label: "Building / location", value: [asset.building, asset.location].compactMap { $0 }.joined(separator: " · "))
                    KeyValueRow(label: "Make", value: asset.make ?? "Not listed")
                    KeyValueRow(label: "Model", value: asset.model ?? "Not in source")
                    KeyValueRow(label: "Listed kW (as written)", value: asset.listedKwRaw ?? "—")
                    if let load = asset.loadSetting {
                        KeyValueRow(label: "Load setting", value: "\(load), \(Fmt.energy(asset.loadSettingKw)) kW")
                    }
                    KeyValueRow(label: "Meter", value: asset.meterNo ?? (asset.meterNote ?? "No meter"))
                    KeyValueRow(label: "Serial number(s)", value: asset.serialNumbers.isEmpty ? "Not in source / NA" : asset.serialNumbers.joined(separator: ", "), mono: true)
                    KeyValueRow(label: "Ports", value: "\(asset.portCountEvidence)\(asset.sourceChargerCountText.map { " (label says “\($0)”)" } ?? "")")
                    KeyValueRow(label: "Source row", value: "\(asset.sourceRow)")
                }
                .dsInset()
                if let spec = asset.technicalSpecification {
                    Text("Technical specification").font(DS.Typography.meta.weight(.semibold))
                    Text(spec).font(DS.Typography.mono).dsInset()
                }
                if let snapshot = asset.lastMonthConsumptionSnapshot, snapshot.raw != nil {
                    WarningBanner(tone: .info, title: "Latest facilities-provided consumption snapshot: \(snapshot.raw ?? "")", message: snapshot.note)
                }
                if let note = asset.portCountNote {
                    Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
                ForEach(asset.dataQualityNotes, id: \.self) { note in
                    WarningBanner(tone: .warning, title: "Source note", message: note)
                }
            }
            .padding(DS.Spacing.l)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle(asset.assetId)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
    }
}

// MARK: - Decision explanation (Team 2 identity, separate from the model explanation)

struct DecisionExplanationCard: View {
    let action: String
    let explanation: KUDecisionExplanation?
    var reason: String? = nil
    var forecastSource: KUForecastSource? = nil
    var compact: Bool = false
    var onWhatIf: (() -> Void)? = nil
    @State private var expanded = false

    private var tone: StatusTone {
        switch action.uppercased() {
        case "INVEST": return .healthy
        case "MONITOR": return .warning
        default: return .neutral
        }
    }

    private var symbol: String {
        switch action.uppercased() {
        case "INVEST": return "ev.charger.fill"
        case "MONITOR": return "binoculars.fill"
        default: return "pause.rectangle.fill"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: DS.Spacing.xs) {
                Image(systemName: "building.2.fill").foregroundStyle(DS.Palette.tealDeep).accessibilityHidden(true)
                Eyebrow(text: "Infrastructure decision")
                Spacer(minLength: DS.Spacing.xs)
            }
            .padding(.horizontal, DS.Spacing.l)
            .padding(.vertical, DS.Spacing.s)
            .background(DS.Palette.tealSoft)
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                HStack(spacing: DS.Spacing.s) {
                    Image(systemName: symbol)
                        .font(.title2.weight(.semibold))
                        .foregroundStyle(tone.color)
                        .frame(width: 52, height: 52)
                        .background(tone.soft, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(action).font(DS.Typography.kpi).foregroundStyle(DS.Palette.ink)
                        Text(forecastSource.map { "For \(MonthKey.label($0.targetMonth)) · vintage \(MonthKey.label($0.vintage))" } ?? "Monthly planning check")
                            .font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    Spacer(minLength: 0)
                }
                WarningBanner(tone: .warning, title: "Conditional research result",
                              message: "Monthly kWh cannot prove an exact charger requirement. This is a planning check under declared assumptions, not a sizing decision.")
                if let explanation {
                    Text("Why this decision?").font(DS.Typography.body.weight(.semibold))
                    let shown = compact && !expanded ? Array(explanation.why.prefix(3)) : explanation.why
                    ForEach(shown, id: \.self) { item in
                        Label(item, systemImage: "smallcircle.filled.circle")
                            .font(DS.Typography.meta).foregroundStyle(DS.Palette.ink)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if compact && explanation.why.count > 3 {
                        Button(expanded ? "Show less" : "Show all \(explanation.why.count) reasons") {
                            withAnimation(.easeInOut(duration: 0.2)) { expanded.toggle() }
                        }
                        .font(DS.Typography.meta.weight(.semibold))
                        .tint(DS.Palette.tealDeep)
                    }
                    if !compact || expanded {
                        Text("Next evidence needed").font(DS.Typography.body.weight(.semibold))
                        ForEach(explanation.nextEvidenceNeeded, id: \.self) { item in
                            Label(item, systemImage: "arrow.right.circle").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    } else if let first = explanation.nextEvidenceNeeded.first {
                        Label("Next evidence needed: \(first)", systemImage: "arrow.right.circle")
                            .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    }
                } else if let reason {
                    Text(reason).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                Text("Decision explanation — separate from the forecast-model explanation.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                if let onWhatIf {
                    Button(action: onWhatIf) {
                        Label("Run What-If Analysis", systemImage: "slider.horizontal.3").frame(maxWidth: .infinity, minHeight: DS.Layout.minTouch)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(DS.Palette.tealDeep)
                }
            }
            .padding(DS.Spacing.l)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous))
        .clipShape(RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous).strokeBorder(DS.Palette.teal.opacity(0.28), lineWidth: 1))
    }
}

// MARK: - Forecast → Infrastructure → What-If → Decision, in one place

struct ConnectedEvidenceCard: View {
    let view: KUForecastView?
    let decision: KUDecision?
    let inventory: KUInventorySummary?
    let latestScenario: KUWhatIfResult?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("How the evidence connects", symbol: "point.topleft.down.curvedto.point.bottomright.up")
            row("Forecast says", forecastText, symbol: "chart.line.uptrend.xyaxis")
            row("Infrastructure says", infrastructureText, symbol: "ev.charger")
            row("What-If says", whatIfText, symbol: "slider.horizontal.3")
            row("Decision says", decisionText, symbol: "checkmark.seal")
        }
        .dsCard()
    }

    private var forecastText: String {
        guard let view, view.available, let next = view.forecast.first else { return view?.reason ?? "No validated forecast." }
        let latest = view.history.last?.kwh
        let direction: String
        if let latest { direction = next.p50Kwh > latest ? "above" : "below" } else { direction = "vs" }
        return "\(MonthKey.label(next.targetMonth)) P50 \(Fmt.energy(next.p50Kwh)) kWh (80%: \(Fmt.energyRange(next.intervalLoKwh, next.intervalHiKwh))), \(direction) the latest month \(Fmt.energy(latest)) kWh."
    }

    private var infrastructureText: String {
        guard let inventory else { return "Inventory unavailable." }
        return "\(inventory.listedAssets) VERIFIED listed assets (\(inventory.meteredAssets) metered), \(Fmt.energy(inventory.listedKwTotal)) kW listed; ports and electrical limit UNKNOWN."
    }

    private var whatIfText: String {
        guard let scenario = latestScenario, let comparison = scenario.comparison else {
            return "No saved scenario yet — run What-If to test adding or removing chargers."
        }
        return "“\(scenario.name)”: CVaR shortfall proxy \(Fmt.energy(comparison.cvarShortfallKwh.first)) → \(Fmt.energy(comparison.cvarShortfallKwh.last)) kWh/month under declared assumptions."
    }

    private var decisionText: String {
        guard let decision else { return "Unavailable." }
        return "\(decision.action) — \(decision.evidenceClass.lowercased())."
    }

    private func row(_ title: String, _ text: String, symbol: String) -> some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: symbol).foregroundStyle(DS.Palette.teal).frame(width: 22)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(DS.Typography.meta.weight(.semibold))
                Text(text).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }
}
