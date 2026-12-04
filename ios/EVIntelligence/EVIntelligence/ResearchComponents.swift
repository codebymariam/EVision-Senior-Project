import SwiftUI

// MARK: - Context bar (dataset · site/zone · evidence mode · freshness)

struct EVisionContextBar: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        Group {
            if app.isExternalResearch {
                researchBar
            } else {
                kuBar
            }
        }
    }

    private var researchBar: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.xs) {
                Image(systemName: "building.columns")
                    .foregroundStyle(DS.Palette.teal)
                    .accessibilityHidden(true)
                Text("External Research")
                    .font(DS.Typography.body.weight(.semibold))
                    .foregroundStyle(DS.Palette.ink)
                Text("· evision_othercompany")
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkTertiary)
                Spacer(minLength: DS.Spacing.xs)
                Text(research.freshnessText)
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
            }
            if sizeClass == .regular {
                DatasetSwitcher()
                HStack(spacing: DS.Spacing.s) {
                    siteMenu
                    Spacer(minLength: DS.Spacing.s)
                    EvidenceModeBadge(mode: research.dataset.mode)
                }
            } else {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack(spacing: DS.Spacing.s) {
                        datasetMenu
                        siteMenu
                    }
                    EvidenceModeBadge(mode: research.dataset.mode)
                }
            }
        }
        .dsCard(padding: DS.Spacing.s + 2)
    }

    private var datasetMenu: some View {
        Menu {
            ForEach(ResearchDataset.allCases) { item in
                Button {
                    research.selectDataset(item)
                } label: {
                    Label(item.title, systemImage: item.symbol)
                }
            }
            if let notIncluded = research.context.value?.notIncluded, !notIncluded.isEmpty {
                Divider()
                ForEach(notIncluded) { item in
                    Text("\(item.displayName): \(item.integrationStatus)")
                }
            }
        } label: {
            SelectorChip(title: "Dataset", value: research.dataset.title, symbol: research.dataset.symbol)
        }
        .accessibilityLabel("Dataset \(research.dataset.title). Double tap to change.")
    }

    @ViewBuilder
    private var siteMenu: some View {
        switch research.dataset {
        case .acn:
            Menu {
                ForEach(research.acnReconstructions) { item in
                    Button(item.displayName) { research.setReconstruction(item.reconstruction) }
                }
            } label: {
                SelectorChip(title: "Site / reconstruction", value: research.activeSiteLabel, symbol: "mappin.and.ellipse")
            }
        case .urbanev:
            Menu {
                if let zones = research.urbanOptions.value?.zones {
                    Section("Zone") {
                        ForEach(zones, id: \.self) { zone in
                            Button(zone.replacingOccurrences(of: "UrbanEV_zone_", with: "Zone ")) {
                                research.setUrbanSelection(zone: zone)
                            }
                        }
                    }
                }
            } label: {
                SelectorChip(title: "Zone", value: research.activeSiteLabel, symbol: "square.grid.3x3")
            }
        case .simulator:
            SelectorChip(title: "Source", value: "Synthetic · profile from real ACN / Norway / UrbanEV data", symbol: "cpu", showsChevron: false)
        }
    }

    /// KU uses the same bar system with monthly semantics (campus · data · mode).
    private var kuBar: some View {
        KUWorkspaceBar()
    }
}

/// iPad: the three External Research workflows as large, always-visible
/// segments, so the app clearly revolves around them.
struct DatasetSwitcher: View {
    @EnvironmentObject private var research: ResearchStore

    private func caption(_ item: ResearchDataset) -> String {
        switch item {
        case .acn: return "Historical replay · outcomes released at available_at"
        case .urbanev: return "LOCAL vs TRANSFER vs ABSTAIN · no actuals"
        case .simulator: return "Alia simulator · forecast → trust → CVaR optimizer → decision"
        }
    }

    private var inResearch: Bool { research.dataset != .simulator }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack(spacing: DS.Spacing.xs) {
                sectionButton(title: "Virtual Charging Site", caption: caption(.simulator), symbol: "bolt.car",
                              selected: !inResearch) { research.selectDataset(.simulator) }
                sectionButton(title: "Research & Model Validation", caption: "ACN replay · UrbanEV trust study · source datasets",
                              symbol: "books.vertical", selected: inResearch) {
                    if !inResearch { research.selectDataset(.acn) }
                }
            }
            if inResearch {
                HStack(spacing: DS.Spacing.xs) {
                    ForEach([ResearchDataset.acn, .urbanev]) { item in
                        Button { research.selectDataset(item) } label: {
                            Label(item.title, systemImage: item.symbol)
                                .font(.callout.weight(item == research.dataset ? .semibold : .regular))
                        }
                        .buttonStyle(.bordered)
                        .tint(item == research.dataset ? DS.Palette.tealDeep : DS.Palette.gray)
                        .accessibilityAddTraits(item == research.dataset ? .isSelected : [])
                    }
                    Text("Norway: no Team 1 outputs supplied").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                    Spacer(minLength: 0)
                }
            }
        }
    }

    private func sectionButton(title: String, caption: String, symbol: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                Image(systemName: symbol)
                    .font(.headline)
                    .foregroundStyle(selected ? DS.Palette.surface : DS.Palette.teal)
                    .frame(width: 34, height: 34)
                    .background(selected ? DS.Palette.tealDeep : DS.Palette.tealSoft,
                                in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Text(caption).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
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
        .accessibilityLabel(title)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct SelectorChip: View {
    let title: String
    let value: String
    let symbol: String
    var showsChevron: Bool = true

    var body: some View {
        HStack(spacing: DS.Spacing.xs) {
            Image(systemName: symbol)
                .font(.subheadline)
                .foregroundStyle(DS.Palette.teal)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                Text(title)
                    .font(.caption2)
                    .foregroundStyle(DS.Palette.inkSecondary)
                Text(value)
                    .font(DS.Typography.body.weight(.semibold))
                    .foregroundStyle(DS.Palette.ink)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            if showsChevron {
                Image(systemName: "chevron.down")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .accessibilityHidden(true)
            }
        }
        .padding(.horizontal, DS.Spacing.s)
        .padding(.vertical, DS.Spacing.xs)
        .frame(minHeight: DS.Layout.minTouch)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}

// MARK: - Status strip

struct SourceStatusView: View {
    let tone: StatusTone
    let title: String
    let items: [String]

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) {
                dot
                titleText
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                    Text("·").foregroundStyle(DS.Palette.inkTertiary)
                    itemText(item).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                HStack(spacing: DS.Spacing.s) {
                    dot
                    titleText
                    Spacer(minLength: 0)
                }
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                    itemText(item).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(.horizontal, DS.Spacing.m)
        .padding(.vertical, DS.Spacing.s)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
        .accessibilityElement(children: .combine)
    }

    private var dot: some View {
        Circle().fill(tone.color).frame(width: 8, height: 8).accessibilityHidden(true)
    }

    private var titleText: some View {
        Text(title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
    }

    private func itemText(_ item: String) -> some View {
        Text(item).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
    }
}

// MARK: - Horizon picker (+1h / +6h / +24h are separate target hours)

struct HorizonPicker: View {
    let selection: Int
    let onSelect: (Int) -> Void

    var body: some View {
        HStack(spacing: DS.Spacing.xxs) {
            ForEach([1, 6, 24], id: \.self) { horizon in
                Button {
                    onSelect(horizon)
                } label: {
                    Text("+\(horizon)h")
                        .font(DS.Typography.body.weight(.semibold))
                        .monospacedDigit()
                        .frame(minWidth: 56, minHeight: 34)
                        .foregroundStyle(horizon == selection ? DS.Palette.tealDeep : DS.Palette.inkSecondary)
                        .background(horizon == selection ? DS.Palette.tealSoft : Color.clear,
                                    in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(horizon) hour ahead target hour")
                .accessibilityAddTraits(horizon == selection ? .isSelected : [])
            }
        }
        .padding(3)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}

/// Section title with the +1h / +6h / +24h selector; stacks on narrow widths.
struct HorizonSectionHeader: View {
    let title: String
    let subtitle: String
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top) {
                SectionHeader(title, subtitle: subtitle, symbol: "chart.xyaxis.line")
                HorizonPicker(selection: research.horizon) { research.setHorizon($0) }
            }
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader(title, subtitle: subtitle, symbol: "chart.xyaxis.line")
                HorizonPicker(selection: research.horizon) { research.setHorizon($0) }
            }
        }
    }
}

// MARK: - Forecast interval

struct ForecastIntervalView: View {
    let lower: Double
    let p50: Double
    let upper: Double
    var label: String = "Calibrated 80% interval"
    var monthly: Bool = false

    private func text(_ value: Double) -> String { monthly ? Fmt.energy(value) : Fmt.kwh(value) }

    private var fraction: CGFloat {
        let span = upper - lower
        guard span > 0 else { return 0.5 }
        return CGFloat(min(max((p50 - lower) / span, 0), 1))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Text(label)
                .font(DS.Typography.meta)
                .foregroundStyle(DS.Palette.inkSecondary)
            HStack(spacing: DS.Spacing.s) {
                Text(text(lower)).font(DS.Typography.meta.monospacedDigit()).foregroundStyle(DS.Palette.ink)
                GeometryReader { geometry in
                    ZStack(alignment: .leading) {
                        Capsule().fill(DS.Palette.tealSoft).frame(height: 6)
                        Capsule().fill(DS.Palette.forecast.opacity(0.35)).frame(height: 6)
                        Circle()
                            .fill(DS.Palette.forecast)
                            .overlay(Circle().stroke(DS.Palette.surface, lineWidth: 2))
                            .frame(width: 14, height: 14)
                            .offset(x: max(0, min(geometry.size.width - 14, geometry.size.width * fraction - 7)))
                    }
                    .frame(height: 14)
                    .frame(maxHeight: .infinity)
                }
                .frame(height: 16)
                Text(text(upper)).font(DS.Typography.meta.monospacedDigit()).foregroundStyle(DS.Palette.ink)
                Text("kWh").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(label) \(text(lower)) to \(text(upper)) kilowatt hours, median \(text(p50))")
    }
}

// MARK: - Forecast hero card

struct ForecastHeroCard: View {
    let horizonLabel: String
    let targetText: String
    let issuedText: String?
    let p50: Double
    let lower: Double?
    let upper: Double?
    var intervalLabel: String = "Calibrated 80% interval"
    var sourceText: String
    var rawP10: Double? = nil
    var rawP90: Double? = nil
    var emissionsText: String? = nil
    var staleNote: String? = nil
    var horizonPicker: AnyView? = nil
    /// Monthly (KU) semantics: grouped kWh, "P50 expected energy in the target month".
    var monthly: Bool = false
    var p50Caption: String? = nil
    var modelBadge: AnyView? = nil
    var explainTitle: String = "Why this forecast?"
    var onExplain: (() -> Void)? = nil

    @State var showRaw = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack(alignment: .center) {
                Label("Forecast", systemImage: "chart.line.uptrend.xyaxis")
                    .font(DS.Typography.section)
                    .foregroundStyle(DS.Palette.ink)
                Spacer()
                if let horizonPicker { horizonPicker }
            }
            if let staleNote {
                WarningBanner(tone: .warning, title: "Not a fresh forecast", message: staleNote)
            }
            HStack(alignment: .lastTextBaseline, spacing: DS.Spacing.l) {
                VStack(alignment: .leading, spacing: 2) {
                    ValueWithUnit(value: monthly ? Fmt.energy(p50) : Fmt.kwh(p50), unit: "kWh", font: DS.Typography.hero, color: DS.Palette.ink)
                    Text(p50Caption ?? (monthly ? "P50 expected energy in the target month" : "P50 expected energy in one target hour"))
                        .font(DS.Typography.meta)
                        .foregroundStyle(DS.Palette.inkSecondary)
                }
                Spacer(minLength: DS.Spacing.s)
                VStack(alignment: .trailing, spacing: 2) {
                    Text(horizonLabel)
                        .font(DS.Typography.body.weight(.semibold))
                        .foregroundStyle(DS.Palette.tealDeep)
                    Text("Target \(targetText)")
                        .font(DS.Typography.meta)
                        .foregroundStyle(DS.Palette.ink)
                    if let issuedText {
                        Text("Issued \(issuedText)")
                            .font(DS.Typography.meta)
                            .foregroundStyle(DS.Palette.inkSecondary)
                    }
                }
            }
            if let lower, let upper {
                ForecastIntervalView(lower: lower, p50: p50, upper: upper, label: intervalLabel, monthly: monthly)
            } else {
                Text("No calibrated interval for this forecast")
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
            }
            if modelBadge != nil || onExplain != nil {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: DS.Spacing.s) {
                        if let modelBadge { modelBadge }
                        Spacer(minLength: DS.Spacing.xs)
                        explainButton
                    }
                    VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                        if let modelBadge { modelBadge }
                        explainButton
                    }
                }
            }
            HStack(spacing: DS.Spacing.s) {
                StatusBadge(text: sourceText, tone: .info, symbol: "cpu")
                if let emissionsText {
                    StatusBadge(text: emissionsText, tone: .neutral, symbol: "leaf")
                }
                Spacer(minLength: 0)
                if rawP10 != nil || rawP90 != nil {
                    Button(showRaw ? "Hide raw P10 / P90" : "Raw P10 / P90") {
                        withAnimation(.easeInOut(duration: 0.2)) { showRaw.toggle() }
                    }
                    .font(DS.Typography.meta.weight(.semibold))
                    .tint(DS.Palette.teal)
                }
            }
            if showRaw {
                HStack(spacing: DS.Spacing.l) {
                    MetricTile(label: "Raw P10 (model quantile)", value: Fmt.kwh(rawP10, digits: 2), unit: "kWh")
                    MetricTile(label: "Raw P90 (model quantile)", value: Fmt.kwh(rawP90, digits: 2), unit: "kWh")
                }
                .dsInset()
                Text("Raw quantiles are not the calibrated interval.")
                    .font(.caption)
                    .foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsHero()
    }

    @ViewBuilder
    private var explainButton: some View {
        if let onExplain {
            Button(action: onExplain) {
                Label(explainTitle, systemImage: "questionmark.bubble")
                    .font(DS.Typography.body.weight(.semibold))
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.model)
        }
    }
}

// MARK: - Actual vs forecast

struct ActualVsForecastCard: View {
    let forecastP50: Double
    let observedLabel: String
    let outcomeStatus: String
    let actual: Double?
    let error: Double?
    let availableText: String?
    let targetText: String

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                Text("Actual vs forecast").font(DS.Typography.section)
                Spacer()
                Text("Target \(targetText)").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            HStack(alignment: .top, spacing: DS.Spacing.l) {
                MetricTile(label: "Forecast P50", value: Fmt.kwh(forecastP50, digits: 2), unit: "kWh")
                if let actual {
                    MetricTile(label: observedLabel, value: Fmt.kwh(actual, digits: 2), unit: "kWh")
                } else {
                    VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                        Text(observedLabel).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        Label(lockedTitle, systemImage: "lock.fill")
                            .font(DS.Typography.body.weight(.semibold))
                            .foregroundStyle(DS.Palette.inkSecondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                if let error {
                    MetricTile(label: "Absolute error", value: Fmt.kwh(abs(error), digits: 2), unit: "kWh",
                               caption: "Observed − forecast \(Fmt.signed(error)) kWh")
                }
            }
            if actual == nil {
                Text("Outcome has not yet become available in this replay. It is withheld by the server until its availability time.")
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .dsInset()
            } else if let actual {
                ComparisonBars(forecast: forecastP50, actual: actual, actualLabel: observedLabel)
            }
        }
        .dsCard()
    }

    private var lockedTitle: String {
        if let availableText { return "Locked until \(availableText)" }
        return outcomeStatus == "NOT_YET_AVAILABLE" ? "Not yet available" : "Unavailable"
    }
}

struct ComparisonBars: View {
    let forecast: Double
    let actual: Double
    let actualLabel: String

    var body: some View {
        let maxValue = max(forecast, actual, 0.0001)
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            bar(label: "Forecast", value: forecast, maxValue: maxValue, color: DS.Palette.forecast)
            bar(label: actualLabel, value: actual, maxValue: maxValue, color: DS.Palette.observed)
        }
    }

    private func bar(label: String, value: Double, maxValue: Double, color: Color) -> some View {
        HStack(spacing: DS.Spacing.s) {
            Text(label).font(.caption).foregroundStyle(DS.Palette.inkSecondary).frame(minWidth: 96, alignment: .leading)
            GeometryReader { geometry in
                Capsule().fill(color.opacity(0.85))
                    .frame(width: max(4, geometry.size.width * CGFloat(value / maxValue)), height: 8)
                    .frame(maxHeight: .infinity)
            }
            .frame(height: 10)
            Text("\(Fmt.kwh(value, digits: 2)) kWh").font(.caption.monospacedDigit()).fixedSize().frame(minWidth: 72, alignment: .trailing)
        }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - ACN replay timeline

struct ReplayTimeline: View {
    let state: ReplayState
    let busy: Bool
    let onAction: (String, ResearchStore.ControlValue) -> Void

    @State var dragValue: Double?

    private var progress: Double {
        guard state.totalSteps > 0 else { return 0 }
        return Double(state.stepIndex) / Double(state.totalSteps)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Eyebrow(text: "Replay time · America/Los_Angeles")
                    Text(TimeDisplay.format(state.replayClock, zone: TimeDisplay.acnZone))
                        .font(DS.Typography.kpi)
                        .monospacedDigit()
                        .contentTransition(.numericText())
                }
                Spacer()
                StatusBadge(text: state.finished ? "REPLAY COMPLETE" : (state.isPlaying ? "PLAYING" : "PAUSED"),
                            tone: state.isPlaying ? .healthy : .neutral,
                            symbol: state.isPlaying ? "play.fill" : "pause.fill")
            }
            timelineTrack
            Slider(
                value: Binding(
                    get: { dragValue ?? Double(state.stepIndex) },
                    set: { dragValue = $0 }
                ),
                in: 0...Double(max(state.totalSteps, 1)),
                step: 1,
                onEditingChanged: { editing in
                    if !editing, let value = dragValue {
                        onAction("seek", .int(Int(value)))
                        dragValue = nil
                    }
                }
            )
            .tint(DS.Palette.teal)
            .accessibilityLabel("Replay position")
            .accessibilityValue("Hour \(state.stepIndex) of \(state.totalSteps)")
            HStack {
                Text(TimeDisplay.format(state.start, zone: TimeDisplay.acnZone, style: .dayTime))
                Spacer()
                Text("Hour \(dragValue.map { Int($0) } ?? state.stepIndex) of \(state.totalSteps)")
                Spacer()
                Text(TimeDisplay.format(state.end, zone: TimeDisplay.acnZone, style: .dayTime))
            }
            .font(.caption.monospacedDigit())
            .foregroundStyle(DS.Palette.inkSecondary)
            controls
        }
        .dsCard()
    }

    private var timelineTrack: some View {
        GeometryReader { geometry in
            let revealedWidth = geometry.size.width * CGFloat(progress)
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 3)
                    .fill(DS.Palette.surfaceMuted)
                    .overlay(
                        HatchPattern()
                            .stroke(DS.Palette.border, lineWidth: 1)
                            .clipShape(RoundedRectangle(cornerRadius: 3))
                    )
                RoundedRectangle(cornerRadius: 3)
                    .fill(DS.Palette.teal.opacity(0.55))
                    .frame(width: max(2, revealedWidth))
            }
        }
        .frame(height: 10)
        .accessibilityHidden(true)
        .overlay(alignment: .bottomLeading) {
            HStack {
                Text("Revealed")
                Spacer()
                Text("Hidden future")
            }
            .font(.caption2)
            .foregroundStyle(DS.Palette.inkTertiary)
            .offset(y: 14)
        }
        .padding(.bottom, 12)
    }

    private var controls: some View {
        HStack(spacing: DS.Spacing.s) {
            controlButton("Previous hour", symbol: "backward.end.fill") { onAction("previous", .none) }
            Button {
                onAction(state.isPlaying ? "pause" : "play", .none)
            } label: {
                Label(state.isPlaying ? "Pause" : "Play", systemImage: state.isPlaying ? "pause.fill" : "play.fill")
                    .font(DS.Typography.body.weight(.semibold))
                    .frame(minWidth: 96, minHeight: DS.Layout.minTouch)
            }
            .buttonStyle(.borderedProminent)
            .tint(DS.Palette.teal)
            controlButton("Next hour", symbol: "forward.end.fill", title: "Next hour") { onAction("next", .none) }
            controlButton("Reset", symbol: "arrow.counterclockwise") { onAction("reset", .none) }
            Spacer(minLength: DS.Spacing.s)
            Menu {
                ForEach(state.allowedSpeeds, id: \.self) { speed in
                    Button("\(Int(speed))× · \(Int(speed)) replay h/s") { onAction("speed", .double(speed)) }
                }
            } label: {
                SelectorChip(title: "Speed", value: "\(Int(state.speedHoursPerSecond))×", symbol: "gauge.with.dots.needle.33percent")
            }
        }
        .disabled(busy)
    }

    private func controlButton(_ accessibility: String, symbol: String, title: String? = nil, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Group {
                if let title {
                    Label(title, systemImage: symbol)
                } else {
                    Image(systemName: symbol)
                }
            }
            .font(DS.Typography.body.weight(.semibold))
            .frame(minWidth: DS.Layout.minTouch, minHeight: DS.Layout.minTouch)
        }
        .buttonStyle(.bordered)
        .tint(DS.Palette.tealDeep)
        .accessibilityLabel(accessibility)
    }
}

/// Diagonal hatching for the not-yet-revealed part of the replay timeline.
struct HatchPattern: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        var x = rect.minX - rect.height
        while x < rect.maxX {
            path.move(to: CGPoint(x: x, y: rect.maxY))
            path.addLine(to: CGPoint(x: x + rect.height, y: rect.minY))
            x += 6
        }
        return path
    }
}

// MARK: - Forecast-source trust vs infrastructure decision
//
// Forecast trust = indigo, capsule-shaped action, left accent rule.
// Infrastructure decision = teal header band, square action tile, evidence badge.
// The two must never look like the same kind of decision.

struct TrustDecisionCard: View {
    let action: String
    let status: String?
    var compact: Bool = false

    private var symbol: String {
        switch action.uppercased() {
        case "TRANSFER": return "arrow.triangle.branch"
        case "LOCAL": return "scope"
        case "ABSTAIN": return "hand.raised"
        default: return "minus.circle"
        }
    }

    private var headline: String {
        switch action.uppercased() {
        case "TRANSFER": return "TRANSFER"
        case "LOCAL": return "LOCAL"
        case "ABSTAIN": return "ABSTAIN"
        default: return "UNAVAILABLE"
        }
    }

    private var meaning: String {
        switch action.uppercased() {
        case "TRANSFER": return "The trust gate trusts the transferred (source-site) forecast for this case."
        case "LOCAL": return "The trust gate trusts the locally trained forecast for this case."
        case "ABSTAIN": return "The trust gate trusts neither forecast. No P50 or interval is used downstream."
        default: return "No trust evaluation exists for this data. UNAVAILABLE is not ABSTAIN."
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            Rectangle()
                .fill(DS.Palette.trust)
                .frame(width: 4)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack(spacing: DS.Spacing.xs) {
                    Image(systemName: "point.3.connected.trianglepath.dotted")
                        .foregroundStyle(DS.Palette.trust)
                        .accessibilityHidden(true)
                    Eyebrow(text: "Forecast source trust")
                    Spacer(minLength: DS.Spacing.xs)
                }
                HStack(spacing: DS.Spacing.xs) {
                    Image(systemName: symbol).font(.subheadline.weight(.bold))
                    Text(headline).font(DS.Typography.kpiSmall).tracking(0.4)
                }
                .foregroundStyle(action.uppercased() == "ABSTAIN" ? DS.Palette.amber : DS.Palette.trust)
                .padding(.horizontal, DS.Spacing.m)
                .padding(.vertical, DS.Spacing.xs)
                .background(DS.Palette.surface, in: Capsule())
                .overlay(Capsule().strokeBorder(DS.Palette.trust.opacity(0.35), lineWidth: 1))
                Text(meaning)
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                if let status, !status.isEmpty, !compact {
                    Text(status)
                        .font(DS.Typography.meta)
                        .foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !compact {
                    Text("A validation rule exported with the forecasts — not a probability that the selected source is correct, and not an infrastructure decision.")
                        .font(.caption)
                        .foregroundStyle(DS.Palette.inkTertiary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(DS.Spacing.m)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.trustSoft, in: RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous))
        .clipShape(RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous).strokeBorder(DS.Palette.trust.opacity(0.22)))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Forecast source trust: \(headline). \(meaning)")
    }
}

struct LocalTransferComparison: View {
    let record: UrbanEvRecord

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            SectionHeader("Forecast source comparison", subtitle: record.taskSemantics.label, symbol: "arrow.left.arrow.right")
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                candidate(record.candidates.local, color: DS.Palette.local)
                candidate(record.candidates.transfer, color: DS.Palette.transfer)
            }
            Image(systemName: "arrow.down")
                .font(.headline)
                .foregroundStyle(DS.Palette.inkTertiary)
                .frame(maxWidth: .infinity)
                .accessibilityHidden(true)
            TrustDecisionCard(action: record.gate.trustAction, status: record.gate.status)
            if let fallback = record.gate.fallback {
                WarningBanner(tone: .neutral, title: "\(fallback.source) \(Fmt.kwh(fallback.p50Kwh)) kWh — UNTRUSTED FALLBACK",
                              message: fallback.label)
            }
        }
        .dsContainer()
    }

    private func isSelected(_ source: String) -> Bool { record.gate.selectedSource == source }

    private func candidate(_ item: UrbanEvCandidate, color: Color) -> some View {
        let selected = isSelected(item.source)
        let abstained = record.gate.trustAction == "ABSTAIN"
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack {
                Text(item.source)
                    .font(DS.Typography.micro)
                    .tracking(0.8)
                    .foregroundStyle(color)
                Spacer()
                if selected {
                    Label("Selected", systemImage: "checkmark.circle.fill")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(DS.Palette.teal)
                } else if abstained {
                    Text("Not trusted").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            ValueWithUnit(value: Fmt.kwh(item.p50Kwh), unit: "kWh", font: DS.Typography.kpi,
                          color: selected || abstained ? DS.Palette.ink : DS.Palette.inkSecondary)
            Text("Fixed planning interval \(Fmt.range(item.fixedIntervalLowerKwh, item.fixedIntervalUpperKwh)) kWh")
                .font(.caption)
                .foregroundStyle(DS.Palette.inkSecondary)
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(selected ? DS.Palette.tealSoft.opacity(0.6) : DS.Palette.surfaceMuted,
                    in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
            .strokeBorder(selected ? DS.Palette.teal : Color.clear, lineWidth: 1.5))
        .opacity(selected || abstained || record.gate.selectedSource == nil ? 1 : 0.62)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(item.source) P50 \(Fmt.kwh(item.p50Kwh)) kilowatt hours\(selected ? ", selected by the trust gate" : "")")
    }
}

// MARK: - Team 2 infrastructure decision — different structure and iconography

/// Plain-language meaning of an infrastructure evidence class.
enum InfrastructureEvidenceText {
    static func explain(_ status: String) -> String {
        switch status.uppercased() {
        case "VERIFIED": return "VERIFIED inventory from a documented source. Feeder limits and costs may still be UNKNOWN."
        case "SCENARIO": return "SCENARIO — an assumed research configuration, not the real infrastructure of any site."
        default: return "UNKNOWN — required infrastructure inputs are missing, so no decision can be verified."
        }
    }
}

struct InfrastructureDecisionCard: View {
    let run: DecisionRun?
    let emptyMessage: String
    var onPlan: (() -> Void)? = nil

    private func tone(_ action: String) -> StatusTone {
        switch action.uppercased() {
        case "INVEST": return .healthy
        case "MONITOR": return .warning
        default: return .neutral
        }
    }

    private func symbol(_ action: String) -> String {
        switch action.uppercased() {
        case "INVEST": return "ev.charger.fill"
        case "MONITOR": return "binoculars.fill"
        default: return "pause.rectangle.fill"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                if let run {
                    decision(run)
                } else {
                    VStack(alignment: .leading, spacing: DS.Spacing.s) {
                        Text("No planning run")
                            .font(DS.Typography.kpiSmall)
                            .foregroundStyle(DS.Palette.inkSecondary)
                        Text(emptyMessage)
                            .font(DS.Typography.meta)
                            .foregroundStyle(DS.Palette.inkSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                        if let onPlan {
                            Button(action: onPlan) {
                                Label("Create planning scenario", systemImage: "slider.horizontal.3")
                            }
                            .buttonStyle(.bordered)
                            .tint(DS.Palette.tealDeep)
                        }
                    }
                }
            }
            .padding(DS.Spacing.l)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous))
        .clipShape(RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous).strokeBorder(DS.Palette.teal.opacity(0.28), lineWidth: 1))
    }

    private var header: some View {
        HStack(spacing: DS.Spacing.xs) {
            Image(systemName: "building.2.fill")
                .foregroundStyle(DS.Palette.tealDeep)
                .accessibilityHidden(true)
            Eyebrow(text: "Infrastructure decision")
            Spacer(minLength: DS.Spacing.xs)
        }
        .padding(.horizontal, DS.Spacing.l)
        .padding(.vertical, DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.tealSoft)
    }

    @ViewBuilder
    private func decision(_ run: DecisionRun) -> some View {
        let actionTone = tone(run.infrastructureAction)
        HStack(alignment: .center, spacing: DS.Spacing.s) {
            Image(systemName: symbol(run.infrastructureAction))
                .font(.title2.weight(.semibold))
                .foregroundStyle(actionTone.color)
                .frame(width: 52, height: 52)
                .background(actionTone.soft, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(run.infrastructureAction)
                    .font(DS.Typography.kpi)
                    .foregroundStyle(DS.Palette.ink)
                Text(run.actionRuleId.replacingOccurrences(of: "_", with: " "))
                    .font(DS.Typography.micro)
                    .foregroundStyle(DS.Palette.inkSecondary)
            }
            Spacer(minLength: 0)
        }
        if run.resultLabel.uppercased().contains("CONDITIONAL") {
            WarningBanner(tone: .warning, title: "Conditional research result",
                          message: "\(run.resultLabel). This is not a charger requirement for any real site.")
        } else {
            Text(run.resultLabel).font(DS.Typography.micro).foregroundStyle(DS.Palette.amber)
        }
        Text(run.actionReason)
            .font(DS.Typography.body)
            .foregroundStyle(DS.Palette.ink)
            .fixedSize(horizontal: false, vertical: true)
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            HStack(spacing: DS.Spacing.xs) {
                Text("Infrastructure evidence").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                InfrastructureEvidenceBadge(status: run.infrastructureEvidenceType)
            }
            Text(InfrastructureEvidenceText.explain(run.infrastructureEvidenceType))
                .font(.caption)
                .foregroundStyle(DS.Palette.inkSecondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: DS.Spacing.xs) {
            GridRow {
                Text("Planning method").foregroundStyle(DS.Palette.inkSecondary)
                Text(run.optimizerMethod.uppercased()).fontWeight(.semibold)
            }
            GridRow {
                Text("Upstream forecast trust").foregroundStyle(DS.Palette.inkSecondary)
                Text(run.trustAction).fontWeight(.semibold).foregroundStyle(DS.Palette.trust)
            }
            GridRow {
                Text("Scenario").foregroundStyle(DS.Palette.inkSecondary)
                Text(run.planningScenarioId).font(DS.Typography.mono).lineLimit(1).truncationMode(.middle)
            }
        }
        .font(DS.Typography.meta)
        if let selected = run.result(run.optimizerMethod) {
            let current = selected.selectedTotalChargers - selected.selectedAddedChargers
            ChargerCapacityVisual(current: current, added: run.infrastructureAction == "INVEST" ? selected.selectedAddedChargers : 0,
                                  diagnosticAdded: run.infrastructureAction == "INVEST" ? 0 : selected.selectedAddedChargers,
                                  evidence: run.infrastructureEvidenceType)
        }
    }
}

struct ChargerCapacityVisual: View {
    let current: Int
    let added: Int
    var diagnosticAdded: Int = 0
    var evidence: String = "SCENARIO"
    private let maxShown = 18

    private var currentLabel: String {
        evidence.uppercased() == "VERIFIED" ? "Listed units" : "In scenario (assumed)"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            row(label: currentLabel, count: current)
            if added > 0 {
                row(label: "Candidate in this scenario", count: current, extra: added)
            } else if diagnosticAdded > 0 {
                row(label: "Diagnostic only — not recommended", count: current, extra: diagnosticAdded, diagnostic: true)
            }
        }
        .dsInset()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(currentLabel): \(current) chargers\(added > 0 ? ", candidate in this scenario adds \(added)" : "")\(diagnosticAdded > 0 ? ", diagnostic plan adds \(diagnosticAdded), not recommended" : ""). \(evidence) evidence.")
    }

    private func row(label: String, count: Int, extra: Int = 0, diagnostic: Bool = false) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) {
                Text(label)
                    .font(.caption)
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .frame(minWidth: 110, alignment: .leading)
                icons(count: count, extra: extra, diagnostic: diagnostic)
                Spacer(minLength: 0)
                total(count + extra)
            }
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text(label).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    Spacer(minLength: 0)
                    total(count + extra)
                }
                icons(count: count, extra: extra, diagnostic: diagnostic)
            }
        }
    }

    private func icons(count: Int, extra: Int, diagnostic: Bool) -> some View {
        HStack(spacing: 3) {
            ForEach(0..<min(count, maxShown), id: \.self) { _ in
                Image(systemName: "ev.charger.fill").font(.caption).foregroundStyle(DS.Palette.teal)
            }
            if extra > 0 {
                Text("+").font(.caption.weight(.bold)).foregroundStyle(DS.Palette.inkSecondary)
                ForEach(0..<min(extra, maxShown), id: \.self) { _ in
                    Image(systemName: "ev.charger")
                        .font(.caption)
                        .foregroundStyle(diagnostic ? DS.Palette.gray : DS.Palette.amber)
                }
            }
            if count > maxShown || extra > maxShown {
                Text("…").font(.caption)
            }
        }
        .accessibilityHidden(true)
    }

    private func total(_ value: Int) -> some View {
        Text(evidence.uppercased() == "VERIFIED" ? "\(value) listed" : "\(value) in scenario")
            .font(.caption.monospacedDigit().weight(.semibold))
            .foregroundStyle(DS.Palette.ink)
    }
}

// MARK: - Team 1 historical scenario demonstration

struct ScenarioDemonstrationCard: View {
    let detail: ScenarioEpisodeDetail

    private func tone(_ action: String) -> StatusTone {
        switch action {
        case "INVEST": return .healthy
        case "ALREADY_INVESTED": return .info
        default: return .warning
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                EvidenceModeBadge(mode: .historicalScenario)
                Spacer()
                Text(detail.scenarioEpisodeId).font(DS.Typography.mono).foregroundStyle(DS.Palette.inkSecondary)
            }
            Text("HISTORICAL SCENARIO DEMONSTRATION")
                .font(DS.Typography.section)
            Text("Source: \(detail.source). Not \(detail.not.joined(separator: ", not ")).")
                .font(DS.Typography.meta)
                .foregroundStyle(DS.Palette.inkSecondary)
                .fixedSize(horizontal: false, vertical: true)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: DS.Spacing.xs) {
                    ForEach(detail.events) { event in
                        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                            Text(String(event.sourceClockTime.prefix(10)))
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(DS.Palette.inkSecondary)
                            StatusBadge(text: event.historicalAction.replacingOccurrences(of: "_", with: " "), tone: tone(event.historicalAction))
                            Text("Gate \(event.joinedForecast?.gateAction ?? "—")")
                                .font(.caption2)
                                .foregroundStyle(DS.Palette.inkTertiary)
                        }
                        .padding(DS.Spacing.xs)
                        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control - 2, style: .continuous))
                    }
                }
            }
            Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: DS.Spacing.xxs) {
                GridRow {
                    Text("Capacity proxy").foregroundStyle(DS.Palette.inkSecondary)
                    Text("\(detail.parameters.capacityPercentile.map { "P\($0)" } ?? "P—") · \(Fmt.kwh(detail.parameters.capacityProxyKwh)) kWh/h (proxy)")
                }
                GridRow {
                    Text("Installation cost").foregroundStyle(DS.Palette.inkSecondary)
                    Text("\(Fmt.number(detail.parameters.installationCostNormalizedUnits, digits: 1)) normalized units")
                }
                GridRow {
                    Text("Lead time · risk").foregroundStyle(DS.Palette.inkSecondary)
                    Text("\(detail.parameters.leadDays.map { "\($0) d" } ?? "— d") · \(detail.parameters.forecastRisk ?? "—") · \(detail.parameters.forecastTask)")
                }
            }
            .font(DS.Typography.meta)
            if let note = detail.parameters.capacityNote {
                Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .padding(DS.Spacing.l)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(DS.Palette.graySoft.opacity(0.6), in: RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous)
            .strokeBorder(DS.Palette.border, style: StrokeStyle(lineWidth: 1, dash: [5, 3])))
    }
}

// MARK: - Alerts

struct AlertRow: View {
    let severity: String
    let title: String
    let detail: String
    let timestamp: String?
    let source: String
    let status: String

    private var tone: StatusTone {
        switch severity.uppercased() {
        case "CRITICAL", "HIGH": return .critical
        case "MEDIUM": return .warning
        default: return .neutral
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: tone.symbol)
                .foregroundStyle(tone.color)
                .frame(width: 32, height: 32)
                .background(tone.soft, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                HStack(spacing: DS.Spacing.xs) {
                    Text(title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Spacer(minLength: DS.Spacing.xs)
                    StatusBadge(text: severity.uppercased(), tone: tone)
                }
                Text(detail)
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: DS.Spacing.s) {
                    Label(source, systemImage: "tag").lineLimit(1)
                    if let timestamp {
                        Label(TimeDisplay.relative(timestamp), systemImage: "clock")
                    }
                    Label(status, systemImage: "circle.dashed")
                }
                .font(.caption)
                .foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .padding(.vertical, DS.Spacing.xs)
        .accessibilityElement(children: .combine)
    }
}
