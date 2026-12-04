import Charts
import SwiftUI

// MARK: - Why this forecast? (model-appropriate explanation; never fake SHAP)

struct ModelExplanationSheet: View {
    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss
    let targetMonth: String
    var modelKey: String? = nil
    @State private var state: LoadState<KUExplanation> = .loading

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                switch state {
                case .loaded(let value) where value.available:
                    content(value)
                case .loaded(let value):
                    EmptyStateView(symbol: "questionmark.circle", title: "Explanation unavailable",
                                   message: value.reason ?? "No explanation exists for this target month.")
                case .failed(let message):
                    EmptyStateView(symbol: "wifi.exclamationmark", title: "Explanation unavailable", message: message, tone: .critical)
                default:
                    LoadingCard(message: "Loading the model explanation…")
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Why this forecast?")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task { state = await ku.explain(target: targetMonth, model: modelKey) }
    }

    @ViewBuilder
    private func content(_ value: KUExplanation) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                ForecastModelBadge(name: value.modelName ?? "Model", family: value.family, hybridWon: value.family == "ENSEMBLE")
                Spacer(minLength: 0)
                StatusBadge(text: "MODEL EXPLANATION", tone: .info, symbol: "function")
            }
            HStack(alignment: .lastTextBaseline, spacing: DS.Spacing.l) {
                VStack(alignment: .leading, spacing: 2) {
                    ValueWithUnit(value: Fmt.energy(value.p50Kwh), unit: "kWh", font: DS.Typography.hero)
                    Text("P50 for \(MonthKey.label(value.targetMonth)) · \(Fmt.monthHorizon(value.horizonMonths ?? 1)) from vintage \(MonthKey.label(value.forecastVintage))")
                        .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                }
                Spacer()
                MetricTile(label: "Empirical 80% interval", value: Fmt.energyRange(value.intervalLoKwh, value.intervalHiKwh), unit: "kWh")
            }
            HStack(spacing: DS.Spacing.xs) {
                Image(systemName: "info.circle").foregroundStyle(DS.Palette.model)
                Text("Explanation method: \(value.explanationMethod ?? "Unavailable")").font(DS.Typography.body.weight(.semibold))
            }
            .dsInset(.info)
        }
        .dsHero(tint: DS.Palette.modelSoft)

        if let components = value.components, !components.isEmpty {
            ContributionBars(components: components, total: value.p50Kwh ?? 0, exact: value.componentsExact ?? false)
        }

        if let forecasts = value.componentForecasts, !forecasts.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Hybrid ensemble components", subtitle: "Each model's own forecast × its validation weight", symbol: "square.stack.3d.up")
                ForEach(forecasts) { item in
                    HStack {
                        Text(item.name).font(DS.Typography.meta)
                        Spacer()
                        Text("\(Fmt.energy(item.p50Kwh)) kWh × \(Fmt.percent(item.weight))").font(DS.Typography.meta.monospacedDigit())
                    }
                }
                if let weights = value.weights { HybridWeightsView(weights: weights, won: true) }
            }
            .dsCard()
        }

        if let why = value.whySelected {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Why this model?", subtitle: why.objective, symbol: "wand.and.stars")
                Text(why.summary).font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
                ForEach(why.evidence, id: \.self) { item in
                    Label(item, systemImage: "checkmark.circle").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .dsCard()
        }

        if let params = value.paramsDisplay, !params.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                SectionHeader("Fitted parameters", symbol: "slider.horizontal.below.rectangle")
                ForEach(params) { item in KeyValueRow(label: item.name, value: item.value, mono: true) }
            }
            .dsCard()
        }

        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            ForEach(value.notes ?? [], id: \.self) { note in
                Text(note).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
            Label(value.shap == true ? "SHAP values computed." : (value.shapNote ?? "SHAP not computed."), systemImage: "nosign")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            Text("This explains why demand is forecast at this value. Why EVision recommends INVEST / MONITOR / ABSTAIN is a separate decision explanation.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            if let run = value.forecastRunId {
                KeyValueRow(label: "Forecast run", value: run, mono: true)
            }
        }
    }
}

/// Horizontal contribution bars. Components are exact additive terms of the P50.
struct ContributionBars: View {
    let components: [KUComponent]
    let total: Double
    let exact: Bool

    private var scale: Double { max(components.map { abs($0.kwh) }.max() ?? 1, 1) }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("What makes up the P50", subtitle: exact ? "Terms add up exactly to the P50" : "Terms differ from the P50 because the forecast was clipped at 0 kWh", symbol: "chart.bar.xaxis")
            ForEach(components) { item in
                HStack(spacing: DS.Spacing.s) {
                    Text(item.name).font(DS.Typography.meta).frame(minWidth: 170, alignment: .leading).lineLimit(2)
                    GeometryReader { geometry in
                        let width = geometry.size.width * CGFloat(abs(item.kwh) / scale)
                        HStack(spacing: 0) {
                            if item.kwh < 0 { Spacer(minLength: 0) }
                            RoundedRectangle(cornerRadius: 3)
                                .fill(item.kwh >= 0 ? DS.Palette.model.opacity(0.75) : DS.Palette.amber.opacity(0.75))
                                .frame(width: max(2, width), height: 12)
                            if item.kwh >= 0 { Spacer(minLength: 0) }
                        }
                        .frame(maxHeight: .infinity)
                    }
                    .frame(height: 14)
                    Text("\(Fmt.signedEnergy(item.kwh)) kWh").font(DS.Typography.meta.monospacedDigit()).frame(minWidth: 90, alignment: .trailing)
                }
                .accessibilityElement(children: .combine)
            }
            Divider()
            HStack {
                Text("Forecast P50").font(DS.Typography.body.weight(.semibold))
                Spacer()
                Text("\(Fmt.energy(total)) kWh").font(DS.Typography.body.monospacedDigit().weight(.semibold))
            }
        }
        .dsCard()
    }
}

// MARK: - Why did the forecast change? (two REAL stored vintages)

struct ForecastChangeSheet: View {
    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss
    let targetMonth: String
    @State private var change: LoadState<KUForecastChange> = .loading
    @State private var trace: LoadState<KUVintageTrace> = .loading

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                switch change {
                case .loaded(let value) where value.available:
                    summary(value)
                case .loaded(let value):
                    EmptyStateView(symbol: "arrow.triangle.2.circlepath", title: "No earlier vintage to compare",
                                   message: value.reason ?? "Forecast change needs two stored vintages.")
                case .failed(let message):
                    EmptyStateView(symbol: "wifi.exclamationmark", title: "Unavailable", message: message, tone: .critical)
                default:
                    LoadingCard(message: "Comparing forecast vintages…")
                }
                if let value = trace.value {
                    ForecastVintageComparison(trace: value)
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 860)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Why did the forecast change?")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task {
            change = await ku.forecastChange(target: targetMonth)
            trace = await ku.vintageTrace(target: targetMonth)
        }
    }

    @ViewBuilder
    private func summary(_ value: KUForecastChange) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            Eyebrow(text: "Target \(MonthKey.label(value.targetMonth))")
            HStack(alignment: .lastTextBaseline, spacing: DS.Spacing.s) {
                Text(Fmt.energy(value.previousP50Kwh)).font(DS.Typography.kpi).foregroundStyle(DS.Palette.inkSecondary)
                Image(systemName: "arrow.right").foregroundStyle(DS.Palette.inkTertiary)
                ValueWithUnit(value: Fmt.energy(value.currentP50Kwh), unit: "kWh", font: DS.Typography.hero)
                Spacer()
                StatusBadge(text: "\(Fmt.signedEnergy(value.changeKwh)) kWh\(value.changePct.map { String(format: " (%+.1f%%)", $0) } ?? "")",
                            tone: (value.changeKwh ?? 0) >= 0 ? .info : .warning)
            }
            Text("Vintage \(MonthKey.label(value.previousVintage)) (\(value.previousModel ?? "—")) → vintage \(MonthKey.label(value.currentVintage)) (\(value.currentModel ?? "—"))")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            if let main = value.mainReason {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Main reason").font(DS.Typography.meta.weight(.semibold))
                    Text(main).font(DS.Typography.body).fixedSize(horizontal: false, vertical: true)
                }
                .dsInset(.info)
            }
            ForEach(value.evidence ?? [], id: \.self) { item in
                Label(item, systemImage: "smallcircle.filled.circle").font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
            }
            if value.modelChanged == true {
                WarningBanner(tone: .warning, title: "Selected model changed", message: "\(value.previousModel ?? "—") → \(value.currentModel ?? "—") after re-running rolling validation with the newly revealed month.")
            }
            Text(value.explanationMethod ?? "").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsHero()
    }
}

struct ForecastVintageComparison: View {
    let trace: KUVintageTrace

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Compare forecast vintages", subtitle: "Forecast for \(trace.targetLabel) as issued at each cutoff", symbol: "clock.arrow.2.circlepath")
            if trace.points.count < 2 {
                Text("Only \(trace.points.count) stored vintage forecasts \(trace.targetLabel). Step the replay forward in Rolling reforecast mode to create more.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
            if !trace.points.isEmpty {
                Chart {
                    ForEach(trace.points) { point in
                        if let date = MonthKey.date(point.forecastVintage) {
                            if let low = point.intervalLoKwh, let high = point.intervalHiKwh {
                                RuleMark(x: .value("Vintage", date), yStart: .value("Low", low), yEnd: .value("High", high))
                                    .foregroundStyle(DS.Palette.band)
                                    .lineStyle(StrokeStyle(lineWidth: 6, lineCap: .round))
                            }
                            LineMark(x: .value("Vintage", date), y: .value("P50", point.p50Kwh))
                                .foregroundStyle(DS.Palette.forecast)
                            PointMark(x: .value("Vintage", date), y: .value("P50", point.p50Kwh))
                                .foregroundStyle(DS.Palette.forecast)
                                .symbol(.diamond)
                        }
                    }
                }
                .chartYAxisLabel("Energy (kWh)", position: .leading)
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 6)) { value in
                        AxisGridLine().foregroundStyle(DS.Palette.hairline)
                        AxisValueLabel {
                            if let date = value.as(Date.self) { Text(MonthKey.short(date)).font(.caption2) }
                        }
                    }
                }
                .dsChartFrame(compact: true)
                ForEach(trace.points) { point in
                    HStack {
                        Text("Vintage \(MonthKey.label(point.forecastVintage))").font(DS.Typography.meta)
                        Text(point.model).font(.caption).foregroundStyle(DS.Palette.inkTertiary).lineLimit(1)
                        Spacer()
                        Text("\(Fmt.energy(point.p50Kwh)) kWh").font(DS.Typography.meta.monospacedDigit())
                        Text(point.changeFromPreviousKwh.map { Fmt.signedEnergy($0) } ?? "—")
                            .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary).frame(minWidth: 70, alignment: .trailing)
                    }
                }
            }
            Text(trace.note).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
        .dsCard()
    }
}

// MARK: - What-If Analysis (scenario copy; verified inventory is read-only)

struct WhatIfAnalysisView: View {
    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss

    @State private var changes: [KUChange] = []
    @State private var addType: String = ""
    @State private var addCount = 1
    @State private var removeAsset: String = ""
    @State private var targetMonth: String = ""
    @State private var growthPct = 0.0
    @State private var availability = 0.95
    @State private var cvarAlpha = 0.90
    @State private var peakHours = 4.0
    @State private var peakShare = 0.5
    @State private var operatingDays = 22
    @State private var capacityBasis = "LISTED_KW"
    @State private var costText = ""
    @State private var penaltyText = ""
    @State private var limitText = ""
    @State private var name = ""
    @State private var result: LoadState<KUWhatIfResult> = .idle
    @State private var showCompare = false
    @State private var fullCampus = false
    @State private var upgradeAsset: String = ""
    @State private var upgradeType: String = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                PurposePathView(highlight: .whatIf)
                if let options = ku.whatIfOptions.value {
                    if options.available {
                        builder(options)
                        resultSection
                    } else {
                        EmptyStateView(symbol: "slider.horizontal.3", title: "What-If unavailable",
                                       message: options.reason ?? "A validated demand forecast is required.")
                            .dsCard()
                    }
                } else if let error = ku.whatIfOptions.errorMessage {
                    EmptyStateView(symbol: "wifi.exclamationmark", title: "What-If unavailable", message: error, tone: .critical).dsCard()
                } else {
                    LoadingCard(message: "Loading What-If options…")
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 980)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("What-If Analysis · \(ku.campusName)")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button { showCompare = true } label: { Label("Compare", systemImage: "square.split.2x1") }
            }
            ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
        }
        .adaptiveSheet(isPresented: $showCompare) { NavigationStack { ScenarioComparisonView() } }
        .onAppear {
            if targetMonth.isEmpty, let first = ku.whatIfOptions.value?.targetMonths.first { targetMonth = first }
            if addType.isEmpty, let first = ku.whatIfOptions.value?.chargerTypes.first { addType = first.typeId }
            if removeAsset.isEmpty, let first = ku.whatIfOptions.value?.assetsInScope.first { removeAsset = first.assetId }
            if upgradeAsset.isEmpty, let first = ku.whatIfOptions.value?.assetsInScope.first { upgradeAsset = first.assetId }
            if upgradeType.isEmpty, let best = ku.whatIfOptions.value?.chargerTypes.max(by: { ($0.listedKw ?? 0) < ($1.listedKw ?? 0) }) { upgradeType = best.typeId }
        }
    }

    // MARK: Builder

    @ViewBuilder
    private func builder(_ options: KUWhatIfOptions) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Current verified inventory (read-only)", subtitle: "Assets covered by the metered demand series", symbol: "lock.fill")
                InfrastructureEvidenceBadge(status: "VERIFIED")
            }
            if (ku.coverage.value?.assets.unmetered ?? 0) > 0 {
                Toggle(isOn: $fullCampus) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Plan for the estimated full campus").font(DS.Typography.meta.weight(.semibold))
                        Text(fullCampus ? "Demand = metered forecast + INFERRED unmetered chargers (ESTIMATED); capacity = all \(ku.coverage.value?.assets.total ?? 0) listed assets"
                                        : "Demand = metered forecast; capacity = the \(options.assetsInScope.count) metered assets")
                            .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                .tint(DS.Palette.teal)
            }
            ScenarioChargerVisual(currentCount: fullCampus ? (ku.coverage.value?.assets.total ?? options.assetsInScope.count) : options.assetsInScope.count, added: changes.filter { $0.action == "add" }.reduce(0) { $0 + ($1.count ?? 0) },
                                  removed: changes.filter { $0.action == "remove" }.count)
            Text("Port count per asset is UNKNOWN, so icons are listed assets/stations, not connectors.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()

        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                SectionHeader("What-If scenario (a copy)", subtitle: "Changes apply only to this hypothetical scenario", symbol: "flask")
                InfrastructureEvidenceBadge(status: "SCENARIO")
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.s) { addControls(options); Spacer(minLength: 0) }
                VStack(alignment: .leading, spacing: DS.Spacing.s) { addControls(options) }
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.s) { removeControls(options); Spacer(minLength: 0) }
                VStack(alignment: .leading, spacing: DS.Spacing.s) { removeControls(options) }
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.s) { upgradeControls(options); Spacer(minLength: 0) }
                VStack(alignment: .leading, spacing: DS.Spacing.s) { upgradeControls(options) }
            }
            if !changes.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                    ForEach(changes) { change in
                        HStack {
                            Image(systemName: change.action == "add" ? "plus.circle.fill" : (change.action == "upgrade" ? "arrow.up.circle.fill" : "minus.circle.fill"))
                                .foregroundStyle(change.action == "add" ? DS.Palette.amber : DS.Palette.gray)
                            Text(describe(change, options)).font(DS.Typography.meta)
                            Spacer()
                            Button { changes.removeAll { $0 == change } } label: { Image(systemName: "xmark.circle") }
                                .accessibilityLabel("Undo this change")
                        }
                    }
                }
                .dsInset()
            }
        }
        .dsCard()

        assumptionsCard(options)
    }

    private func addControls(_ options: KUWhatIfOptions) -> some View {
        Group {
            Picker("Charger type", selection: $addType) {
                ForEach(options.chargerTypes) { type in Text(type.title).tag(type.typeId) }
            }
            .pickerStyle(.menu)
            Stepper("× \(addCount)", value: $addCount, in: 1...10).fixedSize()
            Button {
                changes.append(KUChange(action: "add", typeId: addType, count: addCount))
            } label: {
                Label("Add charger", systemImage: "plus")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.amber)
            .disabled(addType.isEmpty)
        }
    }

    private func removeControls(_ options: KUWhatIfOptions) -> some View {
        Group {
            Picker("Asset", selection: $removeAsset) {
                ForEach(options.assetsInScope) { asset in
                    Text("\(asset.assetId) · \(asset.make ?? "") · \(Fmt.energy(asset.listedKw)) kW").tag(asset.assetId)
                }
            }
            .pickerStyle(.menu)
            Button {
                if !changes.contains(where: { $0.action == "remove" && $0.assetId == removeAsset }) {
                    changes.append(KUChange(action: "remove", assetId: removeAsset))
                }
            } label: {
                Label("Remove charger (scenario only)", systemImage: "minus")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.gray)
            .disabled(removeAsset.isEmpty)
        }
    }

    private func upgradeControls(_ options: KUWhatIfOptions) -> some View {
        Group {
            Picker("Upgrade asset", selection: $upgradeAsset) {
                ForEach(options.assetsInScope) { asset in Text("\(asset.assetId) · \(Fmt.energy(asset.listedKw)) kW").tag(asset.assetId) }
            }
            .pickerStyle(.menu)
            Picker("To type", selection: $upgradeType) {
                ForEach(options.chargerTypes) { type in Text(type.title).tag(type.typeId) }
            }
            .pickerStyle(.menu)
            Button {
                changes.removeAll { $0.action == "upgrade" && $0.assetId == upgradeAsset }
                changes.append(KUChange(action: "upgrade", typeId: upgradeType, assetId: upgradeAsset))
            } label: {
                Label("Upgrade rating (scenario only)", systemImage: "arrow.up.circle")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.blue)
            .disabled(upgradeAsset.isEmpty || upgradeType.isEmpty)
        }
    }

    private func describe(_ change: KUChange, _ options: KUWhatIfOptions) -> String {
        if change.action == "upgrade" {
            let type = options.chargerTypes.first { $0.typeId == change.typeId }
            return "Upgrade \(change.assetId ?? "") to \(type?.title ?? change.typeId ?? "type") (scenario only)"
        }
        if change.action == "add" {
            let type = options.chargerTypes.first { $0.typeId == change.typeId }
            return "Add \(change.count ?? 1) × \(type?.title ?? change.typeId ?? "type")"
        }
        return "Remove \(change.assetId ?? "") from the scenario (the real asset is unchanged)"
    }

    private func assumptionsCard(_ options: KUWhatIfOptions) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            SectionHeader("Declared assumptions", subtitle: "Monthly kWh cannot show simultaneity — these assumptions turn it into a peak-window proxy", symbol: "slider.horizontal.below.square.filled.and.square")
            Picker("Target month", selection: $targetMonth) {
                ForEach(options.targetMonths, id: \.self) { month in Text(MonthKey.label(month)).tag(month) }
            }
            .pickerStyle(.menu)
            sliderRow("Demand growth", value: $growthPct, range: -50...300, step: 5, text: String(format: "%+.0f%%", growthPct))
            sliderRow("Assumed availability", value: $availability, range: 0.5...1, step: 0.05, text: Fmt.percent(availability))
            sliderRow("Peak-window share of daily energy", value: $peakShare, range: 0.1...1, step: 0.05, text: Fmt.percent(peakShare))
            Stepper("Peak window: \(Fmt.number(peakHours, digits: 1)) h/day", value: $peakHours, in: 1...12, step: 0.5)
            Stepper("Operating days: \(operatingDays)/month", value: $operatingDays, in: 10...31)
            VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                Text("Risk tolerance (CVaR tail)").font(DS.Typography.meta)
                Picker("Risk tolerance", selection: $cvarAlpha) {
                    Text("CVaR 80%").tag(0.80)
                    Text("CVaR 90%").tag(0.90)
                    Text("CVaR 95%").tag(0.95)
                }
                .pickerStyle(.segmented)
            }
            if ku.inventory.value?.summary.loadSettingAvailable == true {
                Picker("Capacity basis", selection: $capacityBasis) {
                    Text("Listed kW").tag("LISTED_KW")
                    Text("Load-setting kW").tag("LOAD_SETTING_KW")
                }
                .pickerStyle(.segmented)
            }
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                HStack {
                    Text("Cost evidence").font(DS.Typography.meta.weight(.semibold))
                    StatusBadge(text: costValue == nil ? "UNKNOWN" : "SENSITIVITY COST", tone: costValue == nil ? .neutral : .warning)
                }
                TextField("Assumed installed cost per added charger (AED) — optional", text: $costText)
                    .keyboardType(.decimalPad)
                    .padding(DS.Spacing.s)
                    .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                TextField("Penalty per unserved kWh (AED) — optional, sensitivity only", text: $penaltyText)
                    .keyboardType(.decimalPad)
                    .padding(DS.Spacing.s)
                    .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                TextField("Electrical limit (kW) — leave empty to keep UNKNOWN", text: $limitText)
                    .keyboardType(.decimalPad)
                    .padding(DS.Spacing.s)
                    .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                Text("EVision never invents charger prices or feeder limits. Entered values are labelled SENSITIVITY COST / USER ASSUMPTION in the result and the export.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            TextField("Scenario name (optional)", text: $name)
                .padding(DS.Spacing.s)
                .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            HStack {
                Button {
                    Task { await run(save: false) }
                } label: {
                    Label("Run What-If", systemImage: "play.fill").frame(minHeight: DS.Layout.minTouch)
                }
                .buttonStyle(.borderedProminent)
                .tint(DS.Palette.tealDeep)
                Button {
                    Task { await run(save: true) }
                } label: {
                    Label("Run & save scenario", systemImage: "tray.and.arrow.down").frame(minHeight: DS.Layout.minTouch)
                }
                .buttonStyle(.bordered)
                .tint(DS.Palette.tealDeep)
                Spacer()
                if result.isLoading { ProgressView() }
            }
        }
        .dsCard()
    }

    private func sliderRow(_ title: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double, text: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(title).font(DS.Typography.meta)
                Spacer()
                Text(text).font(DS.Typography.meta.monospacedDigit().weight(.semibold))
            }
            Slider(value: value, in: range, step: step).tint(DS.Palette.teal)
        }
    }

    private var costValue: Double? { Double(costText.replacingOccurrences(of: ",", with: "")) }

    private func run(save: Bool) async {
        var assumptions: [String: KUValue] = [
            "growth_pct": .number(growthPct), "availability": .number(availability), "cvar_alpha": .number(cvarAlpha),
            "peak_window_hours": .number(peakHours), "peak_window_share": .number(peakShare),
            "operating_days_per_month": .number(Double(operatingDays)), "capacity_basis": .string(capacityBasis),
        ]
        if let cost = costValue { assumptions["cost_per_added_asset_aed"] = .number(cost) }
        if let penalty = Double(penaltyText.replacingOccurrences(of: ",", with: "")) { assumptions["penalty_per_unserved_kwh_aed"] = .number(penalty) }
        if let limit = Double(limitText.replacingOccurrences(of: ",", with: "")) { assumptions["electrical_limit_kw"] = .number(limit) }
        result = .loading
        result = await ku.runWhatIf(target: targetMonth.isEmpty ? nil : targetMonth, changes: changes, assumptions: assumptions,
                                   name: name.isEmpty ? nil : name, save: save,
                                   demandScope: fullCampus ? "FULL_CAMPUS_ESTIMATED" : "METERED")
    }

    @ViewBuilder
    private var resultSection: some View {
        switch result {
        case .loaded(let value): ScenarioResultCard(result: value)
        case .failed(let message): WarningBanner(tone: .critical, title: "What-If not run", message: message)
        default: EmptyView()
        }
    }
}

/// Listed assets as icons: current verified (filled), added in scenario (outlined, amber), removed (crossed).
struct ScenarioChargerVisual: View {
    let currentCount: Int
    let added: Int
    let removed: Int
    private let maxShown = 20

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            row("Current verified", kept: currentCount, removed: 0, added: 0)
            if added > 0 || removed > 0 {
                row("Scenario", kept: max(0, currentCount - removed), removed: removed, added: added)
            }
        }
        .dsInset()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Current verified \(currentCount) listed assets. Scenario: \(currentCount - removed + added) listed assets, \(added) added, \(removed) removed.")
    }

    private func row(_ label: String, kept: Int, removed: Int, added: Int) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) {
                Text(label).font(.caption).foregroundStyle(DS.Palette.inkSecondary).frame(minWidth: 110, alignment: .leading)
                icons(kept: kept, removed: removed, added: added)
                Spacer(minLength: 0)
                Text("\(kept + added) listed assets").font(.caption.monospacedDigit().weight(.semibold))
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("\(label): \(kept + added) listed assets").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                icons(kept: kept, removed: removed, added: added)
            }
        }
    }

    private func icons(kept: Int, removed: Int, added: Int) -> some View {
        HStack(spacing: 3) {
            ForEach(0..<min(kept, maxShown), id: \.self) { _ in
                Image(systemName: "ev.charger.fill").font(.caption).foregroundStyle(DS.Palette.teal)
            }
            ForEach(0..<min(removed, maxShown), id: \.self) { _ in
                Image(systemName: "ev.charger.slash").font(.caption).foregroundStyle(DS.Palette.gray)
            }
            if added > 0 {
                Text("+").font(.caption.weight(.bold)).foregroundStyle(DS.Palette.inkSecondary)
                ForEach(0..<min(added, maxShown), id: \.self) { _ in
                    Image(systemName: "ev.charger").font(.caption).foregroundStyle(DS.Palette.amber)
                }
            }
        }
        .accessibilityHidden(true)
    }
}

struct ScenarioResultCard: View {
    let result: KUWhatIfResult

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Eyebrow(text: "What-If result")
                    Text(result.name).font(DS.Typography.section)
                }
                Spacer()
                StatusBadge(text: result.evidenceClass, tone: .warning, symbol: "exclamationmark.triangle")
            }
            if let scopeLabel = result.demandScopeLabel {
                HStack {
                    Text(scopeLabel).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                    Spacer()
                    EvidenceLevelBadge(level: result.demandScope == "FULL_CAMPUS_ESTIMATED" ? "ESTIMATED" : "VERIFIED")
                }
            }
            if result.status == "UNAVAILABLE" {
                WarningBanner(tone: .neutral, title: "ABSTAIN", message: result.reason)
            } else {
                table
                costBlock
                HStack(spacing: DS.Spacing.s) {
                    Text("Decision impact").font(DS.Typography.body.weight(.semibold))
                    Text(result.decision.impact).font(DS.Typography.kpiSmall).foregroundStyle(DS.Palette.tealDeep)
                }
                if let source = result.forecastSource {
                    Text("Demand: \(source.model) vintage \(MonthKey.label(source.vintage)), target \(MonthKey.label(source.targetMonth)) — \(source.scenarioMethod).")
                        .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                }
                DecisionExplanationCard(action: result.decision.scenario, explanation: result.decision.scenarioExplanation,
                                        forecastSource: result.forecastSource, compact: true)
            }
            Text(result.limitation).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup("Assumptions and provenance") {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(result.assumptions) { item in
                        KeyValueRow(label: item.label, value: "\(item.value.display) · \(item.classification ?? "")")
                    }
                    KeyValueRow(label: "Planning method", value: result.planningMethod)
                    KeyValueRow(label: "Scenario ID", value: result.scenarioId, mono: true)
                    KeyValueRow(label: "Base inventory", value: result.baseInventory.scopeNote)
                }
                .padding(.top, DS.Spacing.xs)
            }
            .font(DS.Typography.meta)
        }
        .dsContainer()
    }

    private var table: some View {
        Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: DS.Spacing.xs) {
            GridRow {
                Text("").gridColumnAlignment(.leading)
                Text("Current").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                Text("Scenario").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let c = result.current, let s = result.scenario {
                gridRow("Listed assets (in scope)", "\(c.assetCount)", "\(s.assetCount)")
                gridRow("Listed nominal capacity", "\(Fmt.energy(c.listedKwTotal)) kW", "\(Fmt.energy(s.listedKwTotal)) kW")
                gridRow("Deliverable (× availability)", "\(Fmt.energy(c.deliverableKw)) kW", "\(Fmt.energy(s.deliverableKw)) kW")
                gridRow("Peak-window utilization proxy", Fmt.percent(c.utilizationProxyP50), Fmt.percent(s.utilizationProxyP50))
                gridRow("Expected shortfall proxy", "\(Fmt.energy(c.expectedShortfallKwh)) kWh", "\(Fmt.energy(s.expectedShortfallKwh)) kWh")
                gridRow("Tail risk CVaR\(Int(c.cvarAlpha * 100))", "\(Fmt.energy(c.cvarShortfallKwh)) kWh", "\(Fmt.energy(s.cvarShortfallKwh)) kWh")
                gridRow("Electrical limit", c.electricalLimitCheck, s.electricalLimitCheck)
                gridRow("Planning status", result.decision.current, result.decision.scenario)
            }
        }
        .font(DS.Typography.meta)
        .dsInset()
    }

    private func gridRow(_ label: String, _ current: String, _ scenario: String) -> some View {
        GridRow {
            Text(label).foregroundStyle(DS.Palette.inkSecondary)
            Text(current).monospacedDigit()
            Text(scenario).monospacedDigit().fontWeight(current == scenario ? .regular : .semibold)
        }
    }

    @ViewBuilder
    private var costBlock: some View {
        if let cost = result.cost {
            HStack(alignment: .top, spacing: DS.Spacing.l) {
                MetricTile(label: "Added capital cost", value: cost.addedCapitalAed.map { Fmt.aed($0) } ?? "UNKNOWN",
                           caption: cost.evidence, tone: cost.addedCapitalAed == nil ? .neutral : .warning)
                if let perKwh = cost.costPerKwhCvarReductionAed {
                    MetricTile(label: "Cost per kWh of CVaR reduction", value: Fmt.aed(perKwh), caption: "SENSITIVITY")
                }
                if let objective = cost.objectiveScenarioAed {
                    MetricTile(label: "Objective (capital + penalty × CVaR)", value: Fmt.aed(objective),
                               caption: "current \(Fmt.aed(cost.objectiveCurrentAed))")
                }
            }
            if let note = cost.note {
                Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

// MARK: - Scenario comparison (saved scenarios)

struct ScenarioComparisonView: View {
    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss
    @State private var selected: Set<String> = []

    private var all: [KUWhatIfResult] { ku.scenarios.value ?? [] }
    private var chosen: [KUWhatIfResult] { all.filter { selected.contains($0.scenarioId) } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                if all.isEmpty {
                    EmptyStateView(symbol: "tray", title: "No saved scenarios",
                                   message: "Use “Run & save scenario” in What-If Analysis. Scenarios are not run automatically.")
                        .dsCard()
                } else {
                    VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                        SectionHeader("Saved scenarios", subtitle: "Select up to 4 to compare", symbol: "checklist")
                        ForEach(all) { item in
                            Button {
                                if selected.contains(item.scenarioId) { selected.remove(item.scenarioId) } else if selected.count < 4 { selected.insert(item.scenarioId) }
                            } label: {
                                HStack {
                                    Image(systemName: selected.contains(item.scenarioId) ? "checkmark.square.fill" : "square")
                                        .foregroundStyle(DS.Palette.teal)
                                    Text(item.name).font(DS.Typography.meta)
                                    Spacer()
                                    Text(item.decision.impact).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                                }
                                .frame(minHeight: DS.Layout.minTouch)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .dsCard()
                    if !chosen.isEmpty { comparison }
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 1000)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Compare scenarios")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
    }

    private var comparison: some View {
        ScrollView(.horizontal, showsIndicators: true) {
            Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: DS.Spacing.xs) {
                GridRow {
                    Text("")
                    ForEach(chosen) { item in Text(item.name).font(.caption.weight(.semibold)).frame(minWidth: 140, alignment: .leading) }
                }
                metric("Listed assets") { "\($0.scenario?.assetCount ?? 0)" }
                metric("Listed kW") { "\(Fmt.energy($0.scenario?.listedKwTotal)) kW" }
                metric("Growth assumption") { item in item.assumptions.first { $0.key == "growth_pct" }?.value.display.appending("%") ?? "—" }
                metric("CVaR level") { item in item.assumptions.first { $0.key == "cvar_alpha" }?.value.display ?? "—" }
                metric("Utilization proxy") { Fmt.percent($0.scenario?.utilizationProxyP50) }
                metric("CVaR shortfall proxy") { "\(Fmt.energy($0.scenario?.cvarShortfallKwh)) kWh" }
                metric("Added capital") { item in item.cost?.addedCapitalAed.map { Fmt.aed($0) } ?? (item.cost?.evidence ?? "—") }
                metric("Decision impact") { $0.decision.impact }
                metric("Evidence") { $0.evidenceClass }
            }
            .font(DS.Typography.meta)
            .padding(DS.Spacing.m)
        }
        .dsCard(padding: 0)
    }

    private func metric(_ label: String, _ value: @escaping (KUWhatIfResult) -> String) -> some View {
        GridRow {
            Text(label).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(chosen) { item in Text(value(item)).monospacedDigit() }
        }
    }
}
