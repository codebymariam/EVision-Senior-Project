import Charts
import SwiftUI

// MARK: - Evidence ladder: VERIFIED → ESTIMATED → SCENARIO → UNKNOWN → UNAVAILABLE

enum EvidenceLevel {
    static func tone(_ level: String) -> StatusTone {
        switch level.uppercased() {
        case "VERIFIED", "MEASURED": return .healthy
        case "ESTIMATED", "INFERRED", "ALLOCATED": return .info
        case "SCENARIO": return .warning
        default: return .neutral
        }
    }

    static func symbol(_ level: String) -> String {
        switch level.uppercased() {
        case "VERIFIED", "MEASURED": return "checkmark.seal.fill"
        case "ESTIMATED", "INFERRED", "ALLOCATED": return "function"
        case "SCENARIO": return "flask.fill"
        case "UNKNOWN": return "questionmark.diamond.fill"
        default: return "nosign"
        }
    }
}

struct EvidenceLevelBadge: View {
    let level: String

    var body: some View {
        StatusBadge(text: level.uppercased(), tone: EvidenceLevel.tone(level), symbol: EvidenceLevel.symbol(level))
            .accessibilityLabel("Evidence \(level)")
    }
}

/// Compact legend; tap for the meaning of each rung.
struct EvidenceLadderStrip: View {
    @State private var showSheet = false
    private let levels = ["VERIFIED", "ESTIMATED", "SCENARIO", "UNKNOWN", "UNAVAILABLE"]

    var body: some View {
        Button { showSheet = true } label: {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.xxs) { items }
                ScrollView(.horizontal, showsIndicators: false) { HStack(spacing: DS.Spacing.xxs) { items } }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Evidence ladder: verified, estimated, scenario, unknown, unavailable. Opens explanations.")
        .sheet(isPresented: $showSheet) { NavigationStack { EvidenceLadderSheet() } }
    }

    @ViewBuilder
    private var items: some View {
        Text("Evidence").font(.caption2.weight(.heavy)).foregroundStyle(DS.Palette.inkTertiary)
        ForEach(levels, id: \.self) { level in
            EvidenceLevelBadge(level: level)
            if level != levels.last {
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        Image(systemName: "info.circle").font(.caption).foregroundStyle(DS.Palette.teal)
    }
}

struct EvidenceLadderSheet: View {
    @Environment(\.dismiss) private var dismiss
    private let rungs: [(String, String)] = [
        ("VERIFIED", "Measured or source-confirmed: facilities meter readings and the asset spreadsheets."),
        ("ESTIMATED", "Statistical inference from available evidence: forecasts, energy inferred for unmetered chargers, allocations of shared meters."),
        ("SCENARIO", "Result of declared assumptions you can edit: What-If, concurrency, occupancy, electrical and cost sensitivity."),
        ("UNKNOWN", "A required fact is genuinely unknown (feeder rating, port count, installed cost)."),
        ("UNAVAILABLE", "No defensible calculation or scenario exists. EVision uses this only as a last resort."),
    ]

    var body: some View {
        List {
            Section {
                Text("EVision always tries the best available evidence first: verified → estimated → scenario. Every non-verified number shows its label and its assumptions.")
                    .font(DS.Typography.meta)
            }
            ForEach(rungs, id: \.0) { rung in
                VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                    EvidenceLevelBadge(level: rung.0)
                    Text(rung.1).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                }
                .padding(.vertical, 2)
            }
        }
        .navigationTitle("Evidence ladder")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
    }
}

// MARK: - Evidence quality (HIGH / MEDIUM / LOW — transparent rules, not a probability)

struct EvidenceQualityBadge: View {
    let quality: KUEvidenceQuality
    @State private var show = false

    private var tone: StatusTone {
        switch quality.level {
        case "HIGH": return .healthy
        case "MEDIUM": return .info
        case "LOW": return .warning
        default: return .neutral
        }
    }

    var body: some View {
        Button { show = true } label: {
            StatusBadge(text: "EVIDENCE \(quality.level)", tone: tone, symbol: "questionmark.circle")
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Evidence quality \(quality.level). Opens why.")
        .sheet(isPresented: $show) { NavigationStack { EvidenceQualitySheet(quality: quality) } }
    }
}

struct EvidenceQualitySheet: View {
    let quality: KUEvidenceQuality
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        List {
            Section {
                Text(quality.summary).font(DS.Typography.body.weight(.semibold))
                Text("A categorical score from the rules below. It is not a probability that the forecast is correct.")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            Section("Factors") {
                ForEach(quality.factors) { factor in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Image(systemName: factor.points >= factor.max && factor.max > 0 ? "checkmark.circle.fill" : "circle.dashed")
                                .foregroundStyle(factor.points >= factor.max && factor.max > 0 ? DS.Palette.teal : DS.Palette.inkTertiary)
                            Text(factor.factor).font(DS.Typography.meta.weight(.semibold))
                            Spacer()
                            Text("\(factor.points)/\(factor.max)").font(.caption.monospacedDigit())
                        }
                        Text(factor.detail).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        Text("Rule: \(factor.rule)").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                }
            }
        }
        .navigationTitle("Why is evidence \(quality.level)?")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
    }
}

// MARK: - Forecast level: Campus / Meter / Charger

struct ForecastLevelPicker: View {
    @EnvironmentObject private var ku: KUStore
    @State private var detailAsset: KUSheetTarget?

    private var items: [KUScopeItem] { ku.scopes.value?.scopes ?? [] }

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            Text("Forecast level").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            levelMenu("CAMPUS", "Campus", symbol: "building.2")
            levelMenu("METER", "Meter", symbol: "gauge.with.dots.needle.33percent")
            levelMenu("CHARGER", "Charger", symbol: "ev.charger")
            Spacer(minLength: 0)
        }
        .sheet(item: $detailAsset) { target in NavigationStack { AssetDetailView(assetId: target.month) } }
    }

    private func levelMenu(_ level: String, _ title: String, symbol: String) -> some View {
        let selected = ku.scopeLevel == level
        let options = items.filter { $0.level == level }
        return Menu {
            ForEach(options) { item in
                Button {
                    if item.hasForecast {
                        ku.selectScope(item.scope)
                    } else if let asset = item.assetId {
                        detailAsset = KUSheetTarget(month: asset)
                    }
                } label: {
                    Label("\(item.label) · \(kindText(item))", systemImage: item.hasForecast ? "chart.line.uptrend.xyaxis" : "function")
                }
            }
        } label: {
            Label(selected ? (ku.scopeItem.map { shortLabel($0) } ?? title) : title, systemImage: symbol)
                .font(DS.Typography.meta.weight(.semibold))
                .lineLimit(1)
                .padding(.horizontal, DS.Spacing.s)
                .frame(minHeight: 32)
                .foregroundStyle(selected ? DS.Palette.tealDeep : DS.Palette.inkSecondary)
                .background(selected ? DS.Palette.tealSoft : DS.Palette.surfaceMuted,
                            in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
        }
        .disabled(options.isEmpty)
        .accessibilityLabel("\(title) level forecast")
    }

    private func shortLabel(_ item: KUScopeItem) -> String {
        switch item.level {
        case "METER": return "Meter \(item.meterId?.suffix(6) ?? "")"
        case "CHARGER": return "Charger \(item.assetId?.split(separator: "-").last.map(String.init) ?? "")"
        default: return "Campus"
        }
    }

    private func kindText(_ item: KUScopeItem) -> String {
        switch item.forecastKind {
        case "MODEL_LAB": return "Model Lab"
        case "SHORT_HISTORY": return "short-history estimate"
        case "ALLOCATED": return "allocated estimate"
        case "INFERRED": return "inferred estimate"
        default: return "unavailable"
        }
    }
}

// MARK: - Data coverage + measured vs estimated campus totals

struct DataCoverageCard: View {
    let coverage: KUCoverage
    var compact: Bool = false
    var onMeterAction: (() -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Data coverage", subtitle: "How much campus EV demand is observed vs estimated", symbol: "chart.bar.xaxis")
                Spacer()
            }
            assetBar
            if let latest = coverage.latest {
                energyBar(latest)
                totals(latest)
            } else {
                Text(coverage.reason ?? "No measured month is visible yet.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            if !compact, let next = coverage.nextForecast { nextBlock(next) }
            if !compact, coverage.history.count >= 3 { historyChart }
            if coverage.assets.unmetered > 0 {
                Text("To raise coverage: install meters on the \(counted(coverage.assets.unmetered, "unmetered charger")).")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }

    private var assetBar: some View {
        let a = coverage.assets
        let metered = a.meteredDirect + a.sharedMeter
        return VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            HStack {
                Text("Listed assets").font(.caption.weight(.semibold))
                Spacer()
                EvidenceLevelBadge(level: "VERIFIED")
            }
            SegmentBar(segments: [(Double(a.meteredDirect), DS.Palette.teal), (Double(a.sharedMeter), DS.Palette.blue), (Double(a.unmetered), DS.Palette.graySoft)])
            Text("\(metered)/\(a.total) metered (\(a.meteredDirect) charger meters\(a.sharedMeter > 0 ? ", \(a.sharedMeter) on shared feeder meters" : "")) · \(a.unmetered)/\(a.total) unmetered · listed kW metered \(Fmt.percent(coverage.listedKw.shareMetered))")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func energyBar(_ latest: KUCoverageLatest) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            HStack {
                Text("Energy, \(latest.monthLabel) (expected case)").font(.caption.weight(.semibold))
                Spacer()
                Text("Measured \(Fmt.percent(latest.coverage.measuredShare)) · Inferred \(Fmt.percent(latest.coverage.inferredShare))")
                    .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
            }
            SegmentBar(segments: [(latest.measuredKwh, DS.Palette.teal), (latest.inferredUnmetered.expectedKwh, DS.Palette.blue.opacity(0.55))])
            HStack(spacing: DS.Spacing.s) {
                legendDot(DS.Palette.teal, "Measured (VERIFIED)")
                legendDot(DS.Palette.blue.opacity(0.55), "Inferred (ESTIMATED)")
            }
        }
    }

    private func totals(_ latest: KUCoverageLatest) -> some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            MetricTile(label: "Measured", value: Fmt.energy(latest.measuredKwh), unit: "kWh", caption: "VERIFIED meters")
            MetricTile(label: "Unmetered (inferred)", value: Fmt.energyRange(latest.inferredUnmetered.lowKwh, latest.inferredUnmetered.highKwh), unit: "kWh",
                       caption: "ESTIMATED · expected \(Fmt.energy(latest.inferredUnmetered.expectedKwh))")
            MetricTile(label: "Full campus (estimated)", value: Fmt.energyRange(latest.estimatedFullLowKwh, latest.estimatedFullHighKwh), unit: "kWh",
                       caption: "ESTIMATED · expected \(Fmt.energy(latest.estimatedFullExpectedKwh))")
        }
    }

    private func nextBlock(_ next: KUCoverageNext) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            Text("Next month · \(next.targetLabel)").font(.caption.weight(.semibold))
            KeyValueRow(label: "Metered forecast P50 (ESTIMATED)", value: "\(Fmt.energy(next.meteredP50Kwh)) kWh · \(next.meteredMethod.lowercased())")
            KeyValueRow(label: "Estimated full campus", value: "\(Fmt.energyRange(next.estimatedFullLowKwh, next.estimatedFullHighKwh)) kWh (expected \(Fmt.energy(next.estimatedFullP50Kwh)))")
            Text(next.rangeNote).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
    }

    private var historyChart: some View {
        Chart {
            ForEach(coverage.history) { item in
                if let date = MonthKey.date(item.month) {
                    AreaMark(x: .value("Month", date, unit: .month),
                             yStart: .value("Low", item.measuredKwh + item.inferredLowKwh),
                             yEnd: .value("High", item.measuredKwh + item.inferredHighKwh))
                        .foregroundStyle(DS.Palette.blue.opacity(0.14))
                    LineMark(x: .value("Month", date, unit: .month), y: .value("kWh", item.measuredKwh), series: .value("Series", "Measured"))
                        .foregroundStyle(DS.Palette.teal)
                    LineMark(x: .value("Month", date, unit: .month), y: .value("kWh", item.estimatedFullExpectedKwh), series: .value("Series", "Estimated full campus"))
                        .foregroundStyle(DS.Palette.blue)
                        .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 3]))
                }
            }
        }
        .chartYAxisLabel("Energy (kWh)", position: .leading)
        .dsChartFrame(compact: true)
        .accessibilityLabel("Measured monthly energy and estimated full-campus energy band for the last \(coverage.history.count) months")
    }

    private func legendDot(_ color: Color, _ text: String) -> some View {
        HStack(spacing: 4) {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(text).font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
        }
    }
}

struct SegmentBar: View {
    let segments: [(Double, Color)]

    var body: some View {
        GeometryReader { geo in
            let total = max(segments.reduce(0) { $0 + max($1.0, 0) }, 0.0001)
            HStack(spacing: 2) {
                ForEach(Array(segments.enumerated()), id: \.offset) { item in
                    let width = geo.size.width * max(item.element.0, 0) / total
                    RoundedRectangle(cornerRadius: 3).fill(item.element.1).frame(width: max(width - 2, 0))
                }
            }
        }
        .frame(height: 12)
        .accessibilityHidden(true)
    }
}

// MARK: - KU FORECAST SOURCE (short history: LOCAL / TRANSFER / ABSTAIN)

struct ShortHistorySourceCard: View {
    let view: KUForecastView
    var onScenarioTools: (() -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("KU forecast source", subtitle: view.methodClass ?? "Short-history estimate", symbol: "arrow.triangle.branch")
                Spacer()
                StatusBadge(text: view.forecastSource ?? "—", tone: view.forecastSource == "ABSTAIN" ? .warning : .info, symbol: "arrow.triangle.branch")
            }
            Text("Too few months for the full Model Lab, so EVision compares short-history LOCAL models with a TRANSFER from Main Campus's seasonal pattern on rolling validation, and abstains if neither is defensible. This is not a fully validated forecast.")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            ForEach(view.sourceReasons ?? [], id: \.self) { reason in
                Label(reason, systemImage: "smallcircle.filled.circle").font(.caption).foregroundStyle(DS.Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let fallback = view.scenarioFallback {
                VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                    HStack {
                        Text(fallback.label).font(DS.Typography.meta.weight(.semibold))
                        Spacer()
                        EvidenceLevelBadge(level: fallback.evidence)
                    }
                    Text("\(Fmt.energyRange(fallback.lowKwh, fallback.highKwh)) kWh · median \(Fmt.energy(fallback.medianKwh)) kWh (\(MonthKey.label(fallback.months.first)) – \(MonthKey.label(fallback.months.last)))")
                        .font(DS.Typography.meta.monospacedDigit())
                }
                .padding(DS.Spacing.s)
                .background(DS.Palette.amberSoft, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            }
            if let onScenarioTools {
                Button(action: onScenarioTools) { Label("Run scenario tools", systemImage: "flask") }
                    .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
            }
        }
        .dsCard()
    }
}

// MARK: - Hierarchy: campus ↔ meters (bottom-up / reconciled)

struct HierarchyCard: View {
    let hierarchy: KUHierarchy

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Campus ↔ meter forecasts", subtitle: hierarchy.method, symbol: "point.3.connected.trianglepath.dotted")
            if !hierarchy.available {
                Text(hierarchy.reason ?? "Unavailable").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                if let explanation = hierarchy.explanation {
                    Text(explanation).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.s, verticalSpacing: 4) {
                    GridRow {
                        Text("Target").font(.caption.weight(.semibold))
                        Text("Campus model").font(.caption.weight(.semibold))
                        Text("Sum of meters").font(.caption.weight(.semibold))
                        Text("Reconciled").font(.caption.weight(.semibold))
                    }
                    ForEach(hierarchy.rows.prefix(6)) { row in
                        GridRow {
                            Text(row.targetLabel).font(.caption)
                            Text(Fmt.energy(row.baseCampusKwh)).font(.caption.monospacedDigit())
                            Text(Fmt.energy(row.bottomUpKwh)).font(.caption.monospacedDigit())
                            Text(Fmt.energy(row.reconciledCampusKwh)).font(.caption.monospacedDigit().weight(.semibold))
                        }
                    }
                }
                Divider()
                Text("Selected model per meter (\(hierarchy.distinctModels) different)").font(.caption.weight(.semibold))
                ForEach(hierarchy.meters, id: \.self) { meter in
                    if let model = hierarchy.meterModels[meter] {
                        HStack {
                            Text(meter).font(.caption.monospaced())
                            Spacer()
                            Text(model.model).font(.caption).foregroundStyle(DS.Palette.model)
                        }
                    }
                }
            }
            ForEach(hierarchy.notes, id: \.self) { note in
                Text(note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }
}

// MARK: - Digital twin (planning layer)

struct DigitalTwinCard: View {
    let twin: KUTwin
    @State private var detail: KUSheetTarget?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Infrastructure model", subtitle: "Verified assets · metering · energy evidence (tap for detail)", symbol: "square.grid.3x3")
            ForEach(twin.assets) { asset in
                Button { detail = KUSheetTarget(month: asset.assetId) } label: { row(asset) }
                    .buttonStyle(.plain)
                Divider()
            }
            Text(twin.note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
        .adaptiveSheet(item: $detail) { target in NavigationStack { AssetDetailView(assetId: target.month) } }
    }

    private func row(_ asset: KUTwinAsset) -> some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: asset.metering == "UNMETERED" ? "ev.charger.slash" : "ev.charger.fill")
                .foregroundStyle(asset.metering == "UNMETERED" ? DS.Palette.inkTertiary : DS.Palette.teal)
                .frame(width: 22)
            VStack(alignment: .leading, spacing: 2) {
                Text("\(asset.assetId.split(separator: "-").last.map(String.init) ?? asset.assetId) · \(asset.make ?? "—") · \(Fmt.energy(asset.listedKw)) kW listed")
                    .font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Text("\(asset.location ?? asset.building ?? "") · \(asset.metering) · ports UNKNOWN")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            Spacer(minLength: DS.Spacing.xs)
            VStack(alignment: .trailing, spacing: 2) {
                if let latest = asset.latest {
                    Text(latestText(latest)).font(.caption.monospacedDigit())
                    EvidenceLevelBadge(level: latest.evidence)
                } else {
                    Text("Not in service yet").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private func latestText(_ e: KUTwinEnergy) -> String {
        if let kwh = e.kwh { return "\(Fmt.energy(kwh)) kWh" }
        return "\(Fmt.energyRange(e.lowKwh, e.highKwh)) kWh"
    }
}

// MARK: - Charger / meter detail

struct AssetDetailView: View {
    let assetId: String
    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss
    @State private var detail: LoadState<KUAssetDetail> = .loading
    @State private var forecast: LoadState<KUForecastView> = .idle
    @State private var lab: LoadState<KUModelLab> = .idle

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                if let value = detail.value {
                    header(value)
                    if value.metering == "UNMETERED" { inferredSection(value) } else { meteredSection(value) }
                    infrastructure(value)
                    improve(value)
                } else if let error = detail.errorMessage {
                    EmptyStateView(symbol: "exclamationmark.triangle", title: "Asset detail unavailable", message: error, tone: .critical)
                } else {
                    LoadingCard(message: "Loading \(assetId)…")
                }
            }
            .padding()
        }
        .background(DS.Palette.background)
        .navigationTitle(assetId)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task { await load() }
    }

    private func load() async {
        detail = await ku.assetDetail(assetId)
        if let scope = detail.value?.forecastScope {
            forecast = await ku.forecastFor(scope: scope)
            if forecast.value?.available == true { lab = await ku.modelLabFor(scope: scope) }
        }
    }

    private func header(_ d: KUAssetDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            Text("\(d.asset.make ?? "—") — \(d.asset.building ?? "") \(d.asset.location ?? "")").font(DS.Typography.section)
            HStack(spacing: DS.Spacing.xs) {
                StatusBadge(text: "VERIFIED ASSET", tone: .healthy, symbol: "checkmark.seal.fill")
                StatusBadge(text: d.metering, tone: d.metering == "METERED" ? .healthy : (d.metering == "UNMETERED" ? .neutral : .info), symbol: "gauge.with.dots.needle.33percent")
                if let q = d.evidenceQuality { StatusBadge(text: "CONFIDENCE \(q)", tone: q == "HIGH" ? .healthy : (q == "MEDIUM" ? .info : .warning)) }
            }
            if let note = d.inServiceNote { Text(note).font(.caption).foregroundStyle(DS.Palette.inkTertiary) }
        }
        .dsCard()
    }

    @ViewBuilder
    private func meteredSection(_ d: KUAssetDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader(d.metering == "METERED" ? "Measured monthly energy" : "Meter-level energy", subtitle: d.historyLabel, symbol: "bolt.fill")
                Spacer()
                EvidenceLevelBadge(level: "VERIFIED")
            }
            if let allocation = d.allocation {
                WarningBanner(tone: .info, title: "\(allocation.label): \(Fmt.percent(allocation.share)) of the meter", message: allocation.method)
            }
            forecastChart(d)
            if let latest = d.latest {
                KeyValueRow(label: "Latest month (\(MonthKey.label(latest.month)))", value: "\(Fmt.energy(latest.central)) kWh · \(latest.label)")
            }
            if let next = d.next, let central = next.central {
                KeyValueRow(label: "Next month (\(MonthKey.label(next.month)))", value: "\(Fmt.energy(central)) kWh (\(Fmt.energyRange(next.lower, next.upper))) · \(next.label ?? "")")
            }
            if let util = d.utilisation {
                KeyValueRow(label: "Utilisation (\(util.evidence))", value: "\(Fmt.percent(util.value, digits: 1)) — \(util.definition)")
            }
        }
        .dsCard()
        if let lab = lab.value, let selected = lab.selected {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Selected model", subtitle: lab.methodClass ?? "Model Lab · this scope only", symbol: "function")
                ForecastModelBadge(name: selected.name, family: selected.family, hybridWon: selected.hybridWonValidation)
                Text(selected.whySelected.summary).font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
                ForEach(selected.whySelected.evidence, id: \.self) { line in
                    Label(line, systemImage: "checkmark").font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                if let v = selected.validation {
                    HStack {
                        MetricTile(label: "Validation MAE", value: Fmt.energy(v.mae), unit: "kWh")
                        MetricTile(label: "Validation sMAPE", value: v.smape.map { String(format: "%.1f%%", $0) } ?? "—")
                        MetricTile(label: "Models tested", value: "\(lab.candidatesEvaluated ?? lab.leaderboard.count)")
                    }
                }
            }
            .dsCard()
        }
    }

    @ViewBuilder
    private func forecastChart(_ d: KUAssetDetail) -> some View {
        if let view = forecast.value, view.available {
            KUForecastChartCard(view: view, title: "History, forecast and revealed months")
            if let q = view.evidenceQuality { EvidenceQualityBadge(quality: q) }
        } else if !d.history.isEmpty {
            Chart(d.history) { item in
                if let date = MonthKey.date(item.month) {
                    LineMark(x: .value("Month", date, unit: .month), y: .value("kWh", item.kwh), series: .value("Meter", item.meter ?? "meter"))
                        .foregroundStyle(DS.Palette.observed)
                }
            }
            .chartYAxisLabel("Energy (kWh)", position: .leading)
            .dsChartFrame(compact: true)
            if let reason = forecast.value?.reason ?? forecast.errorMessage {
                Text(reason).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func inferredSection(_ d: KUAssetDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Estimated monthly energy", subtitle: d.inferredDetail?.evidenceSource ?? "INFERRED", symbol: "function")
                Spacer()
                EvidenceLevelBadge(level: "ESTIMATED")
            }
            if let inf = d.inferredDetail, inf.available {
                let months = (d.estimateMonths ?? []).compactMap { $0 }
                ForEach(months, id: \.month) { m in
                    HStack {
                        Text(MonthKey.label(m.month)).font(DS.Typography.meta).frame(minWidth: 80, alignment: .leading)
                        Spacer()
                        Text("Low \(Fmt.energy(m.lowKwh)) · Expected \(Fmt.energy(m.expectedKwh)) · High \(Fmt.energy(m.highKwh)) kWh")
                            .font(.caption.monospacedDigit())
                    }
                }
                KeyValueRow(label: "Estimation method", value: inf.comparableMethod == "SAME_LISTED_KW" ? "Comparable KU assets (same listed kW)" : "Comparable KU assets (pooled)")
                Text(inf.method ?? "").font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                KeyValueRow(label: "Utilisation factor P10 / P50 / P90", value: "\(Fmt.percent(inf.ufP10, digits: 1)) / \(Fmt.percent(inf.ufP50, digits: 1)) / \(Fmt.percent(inf.ufP90, digits: 1))")
                KeyValueRow(label: "Comparable samples", value: "\(inf.nSamples ?? 0) asset-months · \(inf.referenceWindow?.map { MonthKey.label($0) }.joined(separator: " – ") ?? "")")
                KeyValueRow(label: "Confidence", value: inf.confidence ?? "—")
                ForEach(inf.confidenceRules ?? []) { rule in
                    Label(rule.rule, systemImage: rule.met ? "checkmark.circle.fill" : "circle.dashed")
                        .font(.caption).foregroundStyle(rule.met ? DS.Palette.teal : DS.Palette.inkTertiary)
                }
                ForEach(inf.caveats ?? [], id: \.self) { caveat in
                    Label(caveat, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(DS.Palette.amber).fixedSize(horizontal: false, vertical: true)
                }
                Text("Never labelled measured or actual. The listed kW is not assumed to run continuously.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            } else {
                Text(d.inferredDetail?.reason ?? "No defensible estimate.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    private func infrastructure(_ d: KUAssetDetail) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionHeader("Infrastructure information", subtitle: "KU INFRASTRUCTURE — VERIFIED INVENTORY", symbol: "ev.charger")
            KeyValueRow(label: "Description", value: d.asset.assetDescription ?? "—")
            KeyValueRow(label: "Make / model", value: "\(d.asset.make ?? "—") \(d.asset.model ?? "")")
            KeyValueRow(label: "Rated power (listed)", value: "\(Fmt.energy(d.asset.listedKw)) kW (\(d.asset.listedKwRaw ?? "—"))")
            if let load = d.asset.loadSettingKw { KeyValueRow(label: "Load setting", value: "\(d.asset.loadSetting ?? "") \(Fmt.energy(load)) kW") }
            KeyValueRow(label: "Meter", value: d.asset.meterNo ?? (d.meters.isEmpty ? "No meter" : d.meters.joined(separator: ", ")))
            KeyValueRow(label: "Ports", value: "UNKNOWN (not stated in the facilities source)")
            if let serials = d.asset.serialNumbers, !serials.isEmpty { KeyValueRow(label: "Serial numbers", value: serials.joined(separator: ", "), mono: true) }
            ForEach(d.asset.dataQualityNotes ?? [], id: \.self) { note in
                Text(note).font(.caption).foregroundStyle(DS.Palette.amber).padding(.top, 4).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }

    private func improve(_ d: KUAssetDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("What would improve this?", subtitle: nil, symbol: "lightbulb")
            ForEach(d.improve, id: \.self) { item in
                Label(item, systemImage: "arrow.right.circle").font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }
}

// MARK: - Recommendation (decision + why + next actions + what is verified/estimated/scenario/unknown)

struct RecommendationCard: View {
    let rec: KURecommendation
    var compact: Bool = false
    var onWhatIf: (() -> Void)? = nil
    var onScenarioTools: (() -> Void)? = nil
    @State private var expanded = false

    private var tone: StatusTone {
        if rec.action == "ABSTAIN" { return .neutral }
        return rec.priority == "HIGH" ? .critical : .warning
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                Eyebrow(text: "Infrastructure decision")
                Spacer()
                StatusBadge(text: rec.evidenceClass, tone: .warning, symbol: "flask.fill")
            }
            Text(rec.displayAction).font(DS.Typography.kpi).foregroundStyle(tone.color)
            ForEach(rec.signals, id: \.self) { signal in
                Label(signal, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(DS.Palette.red).fixedSize(horizontal: false, vertical: true)
            }
            Text("Why this decision?").font(DS.Typography.meta.weight(.semibold))
            ForEach(Array(rec.reasons.prefix(compact && !expanded ? 3 : rec.reasons.count)), id: \.self) { reason in
                Label(reason, systemImage: "smallcircle.filled.circle").font(.caption).fixedSize(horizontal: false, vertical: true)
            }
            Text("Suggested next actions").font(DS.Typography.meta.weight(.semibold))
            ForEach(Array(rec.nextActions.prefix(compact && !expanded ? 3 : rec.nextActions.count))) { item in
                Text("\(item.step). \(item.action)").font(.caption).fixedSize(horizontal: false, vertical: true)
            }
            if !compact || expanded {
                Text(rec.whyNotInvest).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                WhatIsGrid(whatIs: rec.whatIs)
            }
            HStack {
                if compact {
                    Button(expanded ? "Less" : "More") { expanded.toggle() }.buttonStyle(.bordered)
                }
                if let onWhatIf {
                    Button(action: onWhatIf) { Label("Run What-If Analysis", systemImage: "slider.horizontal.3") }
                        .buttonStyle(.borderedProminent).tint(DS.Palette.tealDeep)
                }
                if let onScenarioTools {
                    Button(action: onScenarioTools) { Label("Scenario tools", systemImage: "flask") }
                        .buttonStyle(.bordered).tint(DS.Palette.tealDeep)
                }
            }
        }
        .dsCard()
    }
}

struct WhatIsGrid: View {
    let whatIs: KUWhatIs

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            block("VERIFIED", whatIs.verified)
            block("ESTIMATED", whatIs.estimated)
            block("SCENARIO", whatIs.scenario)
            block("UNKNOWN", whatIs.unknown)
        }
    }

    private func block(_ level: String, _ items: [String]) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            EvidenceLevelBadge(level: level)
            ForEach(items, id: \.self) { item in
                Text("• \(item)").font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
