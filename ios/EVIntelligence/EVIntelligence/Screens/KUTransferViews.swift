import SwiftUI
import Charts

// MARK: - KU Insights → Transfer learning & data scarcity (v18.5)
// Read-only research evidence (E1–E4) served by /api/v1/ku/transfer-research/*.
// Nothing here changes a KU forecast; SAN's production method is untouched.

private enum TRStyle {
    static func familyColor(_ family: String) -> Color {
        switch family {
        case "LOCAL": return DS.Palette.local
        case "TRANSFER": return DS.Palette.transfer
        default: return DS.Palette.gray
        }
    }
    static func rae(_ v: Double?) -> String { v.map { String(format: "%.3f", $0) } ?? "—" }
    static func signedPct(_ v: Double) -> String { String(format: "%+.1f %%", v * 100) }
    static func ci(_ lo: Double, _ hi: Double) -> String { String(format: "[%+.3f, %+.3f]", lo, hi) }
    static func short(_ sha: String) -> String { String(sha.prefix(12)) + "…" }
}

extension KUTRText {
    static func verdict(_ raw: String) -> (String, StatusTone) {
        switch raw {
        case "TRANSFER_BETTER": return ("TRANSFER BETTER", .healthy)
        case "TRANSFER_WORSE": return ("TRANSFER WORSE", .critical)
        default: return ("INCONCLUSIVE", .neutral)
        }
    }

    static func decisionTone(_ raw: String) -> StatusTone {
        switch raw {
        case "TRANSFER": return .healthy
        case "LOCAL": return .info
        default: return .warning
        }
    }
}

// MARK: Insights summary card

struct KUTransferSummaryCard: View {
    @EnvironmentObject private var ku: KUStore
    @State private var showFull = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Transfer learning & data scarcity",
                              subtitle: "Can Main's history improve SAN forecasts? · E1–E4 research evidence", symbol: "arrow.triangle.branch")
                StatusBadge(text: "READ-ONLY RESEARCH", tone: .info, symbol: "lock.fill")
            }
            switch ku.transferOverview {
            case .loaded(let o):
                KUTRIntegrityBadgeRow(integrity: o.integrity)
                Text(o.headline).font(DS.Typography.body.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                KUTRBudgetChips(rows: o.ruleByBudget)
                if o.campus == "SAN" {
                    ForEach(o.sanAggregates) { row in
                        HStack {
                            Text(row.label).font(DS.Typography.meta.weight(.semibold))
                            Spacer()
                            Text("Frozen rule RAE \(TRStyle.rae(row.frozenRae))").font(.caption.monospacedDigit())
                            Text("· best in hindsight \(KUTRText.method(row.bestRetrospective)) \(TRStyle.rae(row.bestRetrospectiveRae))")
                                .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    WarningBanner(tone: .warning, title: "SAN feeder scope unverified", message: o.scopeNote)
                }
                Text(o.campusNote).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                WarningBanner(tone: .info, title: "Production forecast unchanged", message: o.productionNote)
            case .failed(let message):
                WarningBanner(tone: .critical, title: "Research evidence unavailable", message: message)
            default:
                HStack { ProgressView(); Text("Loading research evidence…").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary) }
            }
            Button { showFull = true } label: { Label("Open transfer & data-scarcity analysis", systemImage: "chart.bar.doc.horizontal") }
                .buttonStyle(.borderedProminent)
                .tint(DS.Palette.tealDeep)
                .disabled(ku.transferOverview.value == nil)
        }
        .dsCard()
        .task(id: ku.campus) { await ku.loadTransferOverview() }
        .sheet(isPresented: $showFull) { NavigationStack { KUTransferResearchView() } }
    }
}

struct KUTRIntegrityBadgeRow: View {
    let integrity: KUTRIntegrity
    var body: some View {
        HStack(spacing: DS.Spacing.xs) {
            StatusBadge(text: integrity.verified ? "ARTIFACTS VERIFIED" : "INTEGRITY MISMATCH",
                        tone: integrity.verified ? .healthy : .critical,
                        symbol: integrity.verified ? "checkmark.seal.fill" : "exclamationmark.triangle.fill")
            Text(integrity.summary).font(.caption).foregroundStyle(DS.Palette.inkSecondary).lineLimit(2)
            Spacer(minLength: 0)
        }
    }
}

struct KUTRBudgetChips: View {
    let rows: [KUTRBudgetDecision]
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            Eyebrow(text: "Frozen acceptance rule by training budget")
            HStack(spacing: DS.Spacing.xs) {
                ForEach(rows) { row in
                    StatusBadge(text: "\(row.budgetMonths) mo · \(row.decision)", tone: KUTRText.decisionTone(row.decision))
                }
            }
        }
    }
}

// MARK: Full analysis

enum KUTRTab: String, CaseIterable, Identifiable {
    case overview = "Overview"
    case main = "Main · E1"
    case norway = "Norway · E2"
    case rule = "Frozen rule · E4"
    case san = "SAN · E3"
    case provenance = "Provenance"
    var id: String { rawValue }
}

struct KUTransferResearchView: View {
    @EnvironmentObject private var ku: KUStore
    @Environment(\.dismiss) private var dismiss
    @State private var tab: KUTRTab = .overview

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                Picker("Section", selection: $tab) {
                    ForEach(KUTRTab.allCases) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                content
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: DS.Layout.maxContentWidth)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle("Transfer & data scarcity")
        .toolbar {
            ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
        }
        .refreshable { await ku.loadTransferResearch(force: true) }
        .task {
            if ku.campus == "SAN" { tab = .san }
            await ku.loadTransferResearch()
        }
    }

    @ViewBuilder
    private var content: some View {
        switch tab {
        case .overview:
            state(ku.transferOverview) { KUTROverviewSection(overview: $0) }
        case .main:
            state(ku.transferMain) { KUTRExperimentSection(experiment: $0) }
        case .norway:
            state(ku.transferNorway) { KUTRExperimentSection(experiment: $0) }
        case .rule:
            state(ku.transferRule) { KUTRRuleSection(rule: $0) }
        case .san:
            state(ku.transferSan) { KUTRSanSection(san: $0) }
        case .provenance:
            state(ku.transferProvenance) { KUTRProvenanceSection(provenance: $0) }
        }
    }

    @ViewBuilder
    private func state<T, V: View>(_ load: LoadState<T>, @ViewBuilder _ make: (T) -> V) -> some View {
        if let value = load.value {
            make(value)
        } else if let error = load.errorMessage {
            EmptyStateView(symbol: "wifi.exclamationmark", title: "Research evidence unavailable", message: error, tone: .critical).dsCard()
        } else {
            LoadingCard(message: "Loading research evidence…")
        }
    }
}

// MARK: Overview

struct KUTROverviewSection: View {
    let overview: KUTROverview

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    Eyebrow(text: overview.label)
                    Spacer()
                    StatusBadge(text: overview.transferJustified ? "TRANSFER SUPPORTED" : "TRANSFER NOT JUSTIFIED",
                                tone: overview.transferJustified ? .healthy : .warning)
                }
                Text(overview.headline).font(DS.Typography.kpiSmall).fixedSize(horizontal: false, vertical: true)
                KUTRIntegrityBadgeRow(integrity: overview.integrity)
                KUTRBudgetChips(rows: overview.ruleByBudget)
            }
            .dsHero()

            KUTRRetroCard(text: overview.retrospectiveVsProspective)

            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Experiments", subtitle: "Reproducible IDs derived from artifact hashes", symbol: "testtube.2")
                ForEach(overview.experiments) { e in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            StatusBadge(text: e.code, tone: .info)
                            Text(e.title).font(DS.Typography.body.weight(.semibold))
                            Spacer()
                            Text(e.id).font(DS.Typography.mono).foregroundStyle(DS.Palette.inkSecondary).textSelection(.enabled)
                        }
                        Text(e.dataset).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        HStack(spacing: DS.Spacing.s) {
                            if let n = e.nSites { Text("\(n) sites / series").font(.caption) }
                            if let n = e.nPairs { Text("\(n) forecast pairs").font(.caption) }
                            Text(e.role).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                            Spacer()
                            Text(TimeDisplay.relative(e.generatedAt)).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                        }
                    }
                    .padding(.vertical, DS.Spacing.xxs)
                    Divider()
                }
            }
            .dsCard()

            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("SAN in one view", subtitle: "Frozen choice vs best retrospective (lower RAE is better)", symbol: "building.2")
                ForEach(overview.sanAggregates) { row in
                    HStack(spacing: DS.Spacing.m) {
                        Text(row.label).font(DS.Typography.meta.weight(.semibold)).frame(minWidth: 180, alignment: .leading)
                        MetricTile(label: "Frozen rule", value: TRStyle.rae(row.frozenRae), caption: "prospective")
                        MetricTile(label: "Best local (hindsight)", value: TRStyle.rae(row.bestLocalRae), caption: KUTRText.method(row.bestLocal))
                        MetricTile(label: "Best any (hindsight)", value: TRStyle.rae(row.bestRetrospectiveRae), caption: KUTRText.method(row.bestRetrospective))
                    }
                }
                WarningBanner(tone: .warning, title: "SAN feeder scope unverified", message: overview.scopeNote)
                WarningBanner(tone: .neutral, title: "Excluded feeder", message: overview.ruwaisNote)
                WarningBanner(tone: .info, title: "Production forecast unchanged", message: overview.productionNote)
            }
            .dsCard()

            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Limitations", subtitle: "Read before citing these results", symbol: "exclamationmark.bubble")
                ForEach(overview.limitations, id: \.self) { item in
                    HStack(alignment: .top, spacing: DS.Spacing.xs) {
                        Text("•").foregroundStyle(DS.Palette.inkTertiary)
                        Text(item).font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .dsCard()
        }
    }
}

struct KUTRRetroCard: View {
    let text: String
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Retrospective best ≠ prospective decision", symbol: "clock.arrow.circlepath")
            Text(text).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
        }
        .dsCard()
    }
}

// MARK: E1 / E2

struct KUTRExperimentSection: View {
    let experiment: KUTRExperiment
    @State private var budget: Int = 3

    private var current: KUTRBudgetResult? { experiment.budgets.first { $0.budgetMonths == budget } ?? experiment.budgets.first }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    SectionHeader("\(experiment.code) · \(experiment.title)", subtitle: experiment.dataset, symbol: "testtube.2")
                    Text(experiment.id).font(DS.Typography.mono).foregroundStyle(DS.Palette.inkSecondary).textSelection(.enabled)
                }
                Text(experiment.protocol).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                Text(experiment.metricNote).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            .dsCard()

            KUTRDeltaAcrossBudgets(budgets: experiment.budgets)

            Picker("Training budget", selection: $budget) {
                ForEach(experiment.budgets) { Text("\($0.budgetMonths) months revealed").tag($0.budgetMonths) }
            }
            .pickerStyle(.segmented)

            if let b = current {
                KUTRErrorByMethodChart(budget: b)
                KUTRMethodTable(budget: b)
                KUTRNegativeTransferTable(budget: b)
                KUTRCoverageChart(budget: b)
            }
            if !experiment.periodSplit.isEmpty {
                KUTRPeriodSplitCard(rows: experiment.periodSplit.filter { $0.budgetMonths == budget })
            }
            VStack(alignment: .leading, spacing: 0) {
                SectionHeader("Sites", subtitle: "Each site is treated in turn as a pseudo-new site", symbol: "mappin.and.ellipse")
                ForEach(experiment.sites) { s in
                    KeyValueRow(label: s.site, value: "\(MonthKey.label(s.first)) – \(MonthKey.label(s.last)) · \(s.months) months", mono: false)
                }
            }
            .dsCard()
        }
        .onAppear { if let first = experiment.budgets.first, !experiment.budgets.contains(where: { $0.budgetMonths == budget }) { budget = first.budgetMonths } }
    }
}

private struct DeltaPoint: Identifiable {
    let budget: String
    let method: String
    let diff: Double
    let lo: Double
    let hi: Double
    var id: String { budget + method }
}

struct KUTRDeltaAcrossBudgets: View {
    let budgets: [KUTRBudgetResult]

    private var points: [DeltaPoint] {
        budgets.flatMap { b in
            b.transferVsBestLocal.filter { $0.method != "level_shrink_per_kw" }.map {
                DeltaPoint(budget: "\(b.budgetMonths) mo", method: KUTRText.method($0.method), diff: $0.meanRaeDiff, lo: $0.ciLo, hi: $0.ciHi)
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Transfer vs best local method", subtitle: "Mean ΔRAE with 95 % cluster-bootstrap CI · below zero = transfer better", symbol: "plusminus")
            Chart {
                RuleMark(y: .value("No difference", 0.0))
                    .foregroundStyle(DS.Palette.inkTertiary)
                ForEach(points) { p in
                    RuleMark(x: .value("Budget", p.budget), yStart: .value("CI low", p.lo), yEnd: .value("CI high", p.hi))
                        .foregroundStyle(by: .value("Method", p.method))
                        .position(by: .value("Method", p.method))
                    PointMark(x: .value("Budget", p.budget), y: .value("ΔRAE", p.diff))
                        .foregroundStyle(by: .value("Method", p.method))
                        .position(by: .value("Method", p.method))
                }
            }
            .chartYAxisLabel("ΔRAE vs best local", position: .leading)
            .dsChartFrame()
            Text("A CI that crosses zero is inconclusive. The exploratory per-kW method is listed in the tables only.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }
}

struct KUTRErrorByMethodChart: View {
    let budget: KUTRBudgetResult
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecast error by method", subtitle: "Mean RAE at \(budget.budgetMonths) months revealed · best local: \(budget.bestLocalLabel)", symbol: "chart.bar")
            Chart(budget.methods) { m in
                BarMark(x: .value("Method", KUTRText.method(m.key)), y: .value("Mean RAE", m.meanRae))
                    .foregroundStyle(by: .value("Family", KUTRText.family(m.family)))
                    .annotation(position: .top) {
                        Text(m.isBestLocal ? "best local" : String(format: "%.3f", m.meanRae))
                            .font(.caption2).foregroundStyle(m.isBestLocal ? DS.Palette.tealDeep : DS.Palette.inkSecondary)
                    }
            }
            .chartForegroundStyleScale(["Local": DS.Palette.local, "Transfer": DS.Palette.transfer, "Exploratory": DS.Palette.gray])
            .chartYAxisLabel("Mean RAE", position: .leading)
            .dsChartFrame()
        }
        .dsCard()
    }
}

struct KUTRMethodTable: View {
    let budget: KUTRBudgetResult
    @State private var expanded: String?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Comparison table", subtitle: "MAE in kWh per month · sMAPE · RAE · 80 % interval coverage", symbol: "tablecells")
            HStack {
                Text("Method").frame(maxWidth: .infinity, alignment: .leading)
                Text("MAE kWh").frame(width: 80, alignment: .trailing)
                Text("sMAPE").frame(width: 64, alignment: .trailing)
                Text("RAE").frame(width: 60, alignment: .trailing)
                Text("Cov. 80 %").frame(width: 80, alignment: .trailing)
                Text("Pairs").frame(width: 56, alignment: .trailing)
            }
            .font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(budget.methods) { m in
                VStack(alignment: .leading, spacing: 2) {
                    Button { expanded = expanded == m.key ? nil : m.key } label: {
                        HStack {
                            HStack(spacing: DS.Spacing.xxs) {
                                Circle().fill(TRStyle.familyColor(m.family)).frame(width: 8, height: 8)
                                Text(m.label).lineLimit(1)
                                if m.isBestLocal { StatusBadge(text: "BEST LOCAL", tone: .healthy) }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            Text(String(format: "%.1f", m.maeKwh)).frame(width: 80, alignment: .trailing)
                            Text(String(format: "%.1f", m.smape)).frame(width: 64, alignment: .trailing)
                            Text(TRStyle.rae(m.meanRae)).frame(width: 60, alignment: .trailing)
                            Text(m.coverage80.map { Fmt.percent($0) } ?? "—").frame(width: 80, alignment: .trailing)
                            Text("\(m.nPairs)").frame(width: 56, alignment: .trailing)
                        }
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(DS.Palette.ink)
                    }
                    .buttonStyle(.plain)
                    if expanded == m.key {
                        ForEach(m.bands) { band in
                            HStack {
                                Text("Horizon \(band.band) mo").frame(maxWidth: .infinity, alignment: .leading)
                                Text(String(format: "%.1f", band.maeKwh)).frame(width: 80, alignment: .trailing)
                                Text(String(format: "%.1f", band.smape)).frame(width: 64, alignment: .trailing)
                                Text(TRStyle.rae(band.meanRae)).frame(width: 60, alignment: .trailing)
                                Text(band.coverage80.map { Fmt.percent($0) } ?? "—").frame(width: 80, alignment: .trailing)
                                Text("\(band.n)").frame(width: 56, alignment: .trailing)
                            }
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(DS.Palette.inkSecondary)
                            .padding(.leading, DS.Spacing.m)
                        }
                        Text("\(m.nSites) sites · \(m.nOrigins) site-origins · \(m.nWithInterval) pairs with an interval")
                            .font(.caption2).foregroundStyle(DS.Palette.inkTertiary).padding(.leading, DS.Spacing.m)
                    }
                }
                Divider()
            }
            Text("Tap a row for the horizon breakdown. Coverage counts only pairs with ≥ 20 matured errors from other sites.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }
}

struct KUTRNegativeTransferTable: View {
    let budget: KUTRBudgetResult
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Negative transfer & paired comparison",
                          subtitle: "Against \(budget.bestLocalLabel) on identical cases · share of cases and sites where transfer was worse", symbol: "arrow.down.right.circle")
            ForEach(budget.transferVsBestLocal) { p in
                let v = KUTRText.verdict(p.verdict)
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(p.methodLabel).font(DS.Typography.meta.weight(.semibold))
                        Spacer()
                        StatusBadge(text: v.0, tone: v.1)
                    }
                    HStack(spacing: DS.Spacing.m) {
                        Text("Δ \(TRStyle.signedPct(p.relativeChange))").font(.caption.monospacedDigit())
                        Text("CI \(TRStyle.ci(p.ciLo, p.ciHi))").font(.caption.monospacedDigit())
                        Text("worse cases \(Fmt.percent(p.caseWorseShare))").font(.caption.monospacedDigit())
                        Text("worse sites \(Fmt.percent(p.siteWorseShare))").font(.caption.monospacedDigit())
                        Text("Wilcoxon p \(p.wilcoxonP.map { String(format: "%.3f", $0) } ?? "—")").font(.caption.monospacedDigit())
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(DS.Palette.inkSecondary)
                }
                Divider()
            }
            Text("Negative transfer = transfer error larger than the best local method's. With 6–7 sites the site-level tests are approximate.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
        .dsCard()
    }
}

struct KUTRCoverageChart: View {
    let budget: KUTRBudgetResult
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Interval coverage", subtitle: "Share of actuals inside the 80 % interval · target line at 80 %", symbol: "scope")
            Chart {
                RuleMark(y: .value("Target", 0.8)).foregroundStyle(DS.Palette.amber)
                ForEach(budget.methods.filter { $0.coverage80 != nil }) { m in
                    BarMark(x: .value("Method", KUTRText.method(m.key)), y: .value("Coverage", m.coverage80 ?? 0))
                        .foregroundStyle(TRStyle.familyColor(m.family).opacity(0.8))
                }
            }
            .chartYScale(domain: 0.0...1.0)
            .chartYAxisLabel("Coverage", position: .leading)
            .dsChartFrame(compact: true)
            if budget.methods.contains(where: { $0.coverage80 == nil }) {
                Text("Methods without a bar had fewer than 20 matured errors from other sites, so no interval was formed.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
    }
}

private struct SplitPoint: Identifiable {
    let period: String
    let method: String
    let rae: Double
    var id: String { period + method }
}

struct KUTRPeriodSplitCard: View {
    let rows: [KUTRPeriodSplit]
    private let shown = ["naive", "mean", "ses", "transfer_profile", "shrinkage_transfer", "pooled_ridge"]
    private var points: [SplitPoint] {
        rows.flatMap { r in r.values.filter { shown.contains($0.method) }.map { SplitPoint(period: r.period, method: KUTRText.method($0.method), rae: $0.meanRae) } }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Coverage changes", subtitle: "Campus-specific evaluation results are excluded from the public distribution.", symbol: "calendar.badge.exclamationmark")
            Chart(points) { p in
                BarMark(x: .value("Method", p.method), y: .value("Mean RAE", p.rae))
                    .foregroundStyle(by: .value("Period", p.period))
                    .position(by: .value("Period", p.period))
            }
            .chartYAxisLabel("Mean RAE", position: .leading)
            .dsChartFrame(compact: true)
            Text("Reported for transparency; the frozen rule uses the pooled (pre-declared) comparison.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }
}

// MARK: E4 frozen rule

private struct RulePoint: Identifiable {
    let budget: String
    let dataset: String
    let change: Double
    var id: String { budget + dataset }
}

struct KUTRRuleSection: View {
    let rule: KUTRRule

    private var points: [RulePoint] {
        rule.budgets.flatMap { b in b.evidence.map { RulePoint(budget: "\(b.budgetMonths) mo", dataset: $0.dataset, change: $0.relativeChange) } }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    SectionHeader("Frozen transfer acceptance rule", subtitle: "\(rule.ruleVersion) · frozen \(TimeDisplay.relative(rule.frozenAt)) · before any SAN result", symbol: "lock.doc")
                    Text(rule.id).font(DS.Typography.mono).foregroundStyle(DS.Palette.inkSecondary).textSelection(.enabled)
                }
                ForEach(rule.definition) { d in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(d.name).font(DS.Typography.meta.weight(.semibold))
                        Text(d.text).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Text("Candidate transfer methods: " + rule.candidateMethods.map(\.label).joined(separator: " · "))
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                Text(rule.separationNote).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            .dsCard()

            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Evidence behind each decision", subtitle: "Relative change of the rule's transfer candidate vs best local · required: ≤ \(Int(rule.marginRelative * -100)) % in BOTH datasets with CI below zero", symbol: "chart.bar.xaxis")
                Chart {
                    RuleMark(y: .value("Required", -rule.marginRelative)).foregroundStyle(DS.Palette.amber)
                    RuleMark(y: .value("No difference", 0.0)).foregroundStyle(DS.Palette.inkTertiary)
                    ForEach(points) { p in
                        BarMark(x: .value("Budget", p.budget), y: .value("Relative change", p.change))
                            .foregroundStyle(by: .value("Dataset", p.dataset))
                            .position(by: .value("Dataset", p.dataset))
                    }
                }
                .chartForegroundStyleScale(["E1": DS.Palette.local, "E2": DS.Palette.blue])
                .chartYAxisLabel("Relative change in RAE", position: .leading)
                .dsChartFrame(compact: true)
            }
            .dsCard()

            ForEach(rule.budgets) { b in
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HStack {
                        Text("\(b.budgetMonths) months revealed").font(DS.Typography.section)
                        StatusBadge(text: b.decision, tone: KUTRText.decisionTone(b.decision))
                        if let label = b.methodLabel { Text(label).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary) }
                        Spacer()
                        StatusBadge(text: b.intervalsReliable ? "INTERVALS RELIABLE" : "INTERVALS UNRELIABLE", tone: b.intervalsReliable ? .healthy : .warning)
                    }
                    Text(b.explanation).font(DS.Typography.meta).fixedSize(horizontal: false, vertical: true)
                    ForEach(b.evidence) { e in
                        HStack(spacing: DS.Spacing.m) {
                            Text(e.dataset).font(.caption.weight(.semibold)).frame(width: 28, alignment: .leading)
                            Text(KUTRText.method(e.transferMethod)).font(.caption).frame(minWidth: 150, alignment: .leading)
                            Text("vs \(KUTRText.method(e.bestLocal))").font(.caption)
                            Text(TRStyle.signedPct(e.relativeChange)).font(.caption.monospacedDigit())
                            Text("CI \(TRStyle.ci(e.ciLo, e.ciHi))").font(.caption.monospacedDigit())
                            Spacer(minLength: 0)
                            StatusBadge(text: e.transferAccepted ? "ACCEPTED" : "NOT ACCEPTED", tone: e.transferAccepted ? .healthy : .neutral)
                            if e.everyTransferCiWorse { StatusBadge(text: "ALL TRANSFER WORSE", tone: .critical) }
                        }
                    }
                    Text("Coverage of the chosen method: E1 \(b.coverageE1.map { Fmt.percent($0) } ?? "—") · E2 \(b.coverageE2.map { Fmt.percent($0) } ?? "—") (reliable if 70–90 %).")
                        .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
                .dsCard()
            }

            KUTRRetroCard(text: rule.retrospectiveVsProspective)

            VStack(alignment: .leading, spacing: 0) {
                SectionHeader("Lock", symbol: "number")
                KeyValueRow(label: "Rule SHA-256", value: TRStyle.short(rule.ruleSha256), mono: true)
                KeyValueRow(label: "Config SHA-256", value: TRStyle.short(rule.configSha256), mono: true)
                KeyValueRow(label: "Frozen at", value: rule.frozenAt, mono: true)
            }
            .dsCard()
        }
    }
}

// MARK: E3 SAN

struct KUTRSanSection: View {
    let san: KUTRSan
    @State private var feeder: String?

    private var aggregates: [KUTRSanSeries] { san.series.filter(\.isAggregate) }
    private var feeders: [KUTRSanSeries] { san.series.filter { !$0.isAggregate } }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    SectionHeader("E3 · SAN comparison", subtitle: san.design, symbol: "building.2")
                    Text(san.id).font(DS.Typography.mono).foregroundStyle(DS.Palette.inkSecondary).textSelection(.enabled)
                }
                WarningBanner(tone: .warning, title: "Measurement scope unverified", message: san.scope)
                WarningBanner(tone: .neutral, title: "Excluded feeder", message: san.ruwaisNote)
                WarningBanner(tone: .info, title: "Production forecast unchanged", message: san.productionNote)
                Text(san.originalRecordsNote).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            .dsCard()

            KUTRRetroCard(text: san.retrospectiveVsProspective)

            Text("Sensitivity: all five feeders vs Excluded feeder excluded").font(DS.Typography.section)
            ForEach(aggregates) { s in KUTRSanSeriesCard(series: s) }

            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Individual feeders", subtitle: "Each feeder evaluated on its own · flags shown as recorded", symbol: "bolt.horizontal")
                Picker("Feeder", selection: Binding(get: { feeder ?? feeders.first?.site ?? "" }, set: { feeder = $0 })) {
                    ForEach(feeders) { Text($0.label).tag($0.site) }
                }
                .pickerStyle(.segmented)
            }
            .dsCard()
            if let s = feeders.first(where: { $0.site == (feeder ?? feeders.first?.site) }) {
                KUTRSanSeriesCard(series: s)
            }
        }
    }
}

private struct TrackPoint: Identifiable {
    let month: Date
    let series: String
    let kwh: Double
    var id: String { "\(series)|\(month.timeIntervalSince1970)" }
}

struct KUTRSanSeriesCard: View {
    let series: KUTRSanSeries

    private var frozenMethod: String? { series.frozenRule.methods.first }

    private var track: [TrackPoint] {
        var out: [TrackPoint] = []
        for p in series.h1Track {
            guard let date = MonthKey.date(p.targetMonth) else { continue }
            out.append(TrackPoint(month: date, series: "Actual", kwh: p.actualKwh))
            if let f = p.forecasts.first(where: { $0.method == frozenMethod }) {
                out.append(TrackPoint(month: date, series: "Frozen rule (\(KUTRText.method(f.method)))", kwh: f.kwh))
            }
            if series.bestRetrospective.method != frozenMethod,
               let f = p.forecasts.first(where: { $0.method == series.bestRetrospective.method }) {
                out.append(TrackPoint(month: date, series: "Best in hindsight (\(KUTRText.method(f.method)))", kwh: f.kwh))
            }
        }
        return out
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader(series.label, subtitle: series.includesRuwais ? "Includes Excluded feeder" : "Excluded feeder excluded", symbol: series.isAggregate ? "sum" : "bolt")
                StatusBadge(text: "SCOPE UNVERIFIED", tone: .warning)
            }
            HStack(spacing: DS.Spacing.m) {
                MetricTile(label: "Frozen rule RAE", value: TRStyle.rae(series.frozenRule.meanRae),
                           caption: "\(series.frozenRule.methods.map { KUTRText.method($0) }.joined(separator: ", ")) · \(series.frozenRule.nPairs) pairs")
                MetricTile(label: "Frozen rule MAE", value: Fmt.energy(series.frozenRule.maeKwh), unit: "kWh")
                MetricTile(label: "Coverage (frozen q)", value: series.frozenRule.coverage80.map { Fmt.percent($0) } ?? "—")
                MetricTile(label: "Best in hindsight", value: TRStyle.rae(series.bestRetrospective.meanRae), caption: KUTRText.method(series.bestRetrospective.method))
            }
            if !track.isEmpty {
                Chart(track) { p in
                    LineMark(x: .value("Month", p.month, unit: .month), y: .value("kWh", p.kwh), series: .value("Series", p.series))
                        .foregroundStyle(by: .value("Series", p.series))
                    PointMark(x: .value("Month", p.month, unit: .month), y: .value("kWh", p.kwh))
                        .foregroundStyle(by: .value("Series", p.series))
                }
                .chartYAxisLabel("Energy (kWh per month)", position: .leading)
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 6)) { value in
                        AxisGridLine().foregroundStyle(DS.Palette.hairline)
                        AxisValueLabel { if let date = value.as(Date.self) { Text(MonthKey.short(date)).font(.caption2) } }
                    }
                }
                .dsChartFrame(compact: true)
                Text("One-month-ahead forecasts at each origin (6–10 months revealed). Feeder energy, not verified EV-only energy.")
                    .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            HStack {
                Text("Method").frame(maxWidth: .infinity, alignment: .leading)
                Text("MAE kWh").frame(width: 80, alignment: .trailing)
                Text("sMAPE").frame(width: 64, alignment: .trailing)
                Text("RAE").frame(width: 60, alignment: .trailing)
                Text("Cov.").frame(width: 56, alignment: .trailing)
            }
            .font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(series.methods) { m in
                HStack {
                    HStack(spacing: DS.Spacing.xxs) {
                        Circle().fill(TRStyle.familyColor(m.family)).frame(width: 8, height: 8)
                        Text(m.label).lineLimit(1)
                        if m.key == frozenMethod { StatusBadge(text: "FROZEN CHOICE", tone: .info) }
                        if m.key == series.bestRetrospective.method { StatusBadge(text: "BEST IN HINDSIGHT", tone: .neutral) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Text(String(format: "%.1f", m.maeKwh)).frame(width: 80, alignment: .trailing)
                    Text(String(format: "%.1f", m.smape)).frame(width: 64, alignment: .trailing)
                    Text(TRStyle.rae(m.meanRae)).frame(width: 60, alignment: .trailing)
                    Text(m.coverage80.map { Fmt.percent($0) } ?? "—").frame(width: 56, alignment: .trailing)
                }
                .font(.caption.monospacedDigit())
            }
            Divider()
            VStack(alignment: .leading, spacing: 2) {
                Text("Transfer vs best local in hindsight (\(KUTRText.method(series.bestLocalInHindsight)))").font(DS.Typography.meta.weight(.semibold))
                ForEach(series.transferVsBestLocal) { p in
                    Text("\(p.methodLabel): ΔRAE \(String(format: "%+.3f", p.meanRaeDiff)) · worse on \(p.worsePairs) of \(p.n) pairs")
                        .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            VStack(alignment: .leading, spacing: 2) {
                Text("Production method (existing short-history selector)").font(DS.Typography.meta.weight(.semibold))
                Text("Statuses: " + series.production.statuses.map { "\($0.name) \($0.n)" }.joined(separator: " · ")
                     + (series.production.sources.isEmpty ? "" : " · sources: " + series.production.sources.map { "\($0.name) \($0.n)" }.joined(separator: " · ")))
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                if let pvr = series.productionVsRule {
                    Text("Same \(pvr.n) pairs: production MAE \(Fmt.energy(pvr.productionMae)) vs frozen rule MAE \(Fmt.energy(pvr.ruleMae)) kWh — too few pairs to conclude.")
                        .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    Text("No pairs where both produced a forecast (production needs ≥ 9 months or abstained).")
                        .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            if !series.flags.isEmpty {
                ForEach(series.flags) { f in
                    WarningBanner(tone: .neutral, title: "Research flag · \(counted(f.months.count, "month"))",
                                  message: "\(f.flag) — \(f.months.map { MonthKey.label($0) }.joined(separator: ", "))")
                }
            }
        }
        .dsCard()
    }
}

// MARK: Provenance

struct KUTRProvenanceSection: View {
    let provenance: KUTRProvenance

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Integrity", subtitle: provenance.integrity.summary, symbol: "checkmark.seal")
                ForEach(provenance.integrity.checks) { c in
                    HStack(alignment: .top) {
                        Image(systemName: c.ok ? "checkmark.circle.fill" : "xmark.octagon.fill")
                            .foregroundStyle(c.ok ? DS.Palette.teal : DS.Palette.red)
                        VStack(alignment: .leading, spacing: 0) {
                            Text(c.name).font(DS.Typography.meta)
                            Text(c.detail).font(DS.Typography.mono).foregroundStyle(DS.Palette.inkTertiary)
                        }
                        Spacer(minLength: 0)
                    }
                }
            }
            .dsCard()

            VStack(alignment: .leading, spacing: 0) {
                SectionHeader("Experiment IDs & configuration", symbol: "number")
                ForEach(provenance.experimentIds) { KeyValueRow(label: $0.code, value: $0.id, mono: true) }
                KeyValueRow(label: "Config version", value: provenance.configVersion)
                KeyValueRow(label: "Declared", value: provenance.configDeclaredOn)
                KeyValueRow(label: "Config SHA-256", value: TRStyle.short(provenance.configSha256), mono: true)
                KeyValueRow(label: "Rule SHA-256", value: TRStyle.short(provenance.ruleSha256), mono: true)
                KeyValueRow(label: "Rule frozen at", value: provenance.frozenAt, mono: true)
                ForEach(provenance.settings) { KeyValueRow(label: $0.name, value: $0.value) }
            }
            .dsCard()

            VStack(alignment: .leading, spacing: 0) {
                SectionHeader("Source datasets", subtitle: "Read-only inputs; \(provenance.nExclusions) month-level exclusions recorded", symbol: "tray.full")
                ForEach(provenance.inputs) { KeyValueRow(label: $0.path, value: TRStyle.short($0.sha256), mono: true) }
                ForEach(provenance.derived) { KeyValueRow(label: $0.path, value: TRStyle.short($0.sha256), mono: true) }
                ForEach(provenance.exclusionsSample) { e in
                    Text("\(e.dataset) · \(e.site) · \(e.month): \(e.reason)").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            .dsCard()

            VStack(alignment: .leading, spacing: 0) {
                SectionHeader("Artifact files", symbol: "doc.on.doc")
                ForEach(provenance.files) { f in
                    KeyValueRow(label: f.path + (f.rows.map { " (\($0) rows)" } ?? ""),
                                value: "\(TRStyle.short(f.sha256)) · \(TimeDisplay.relative(f.modifiedAt))", mono: true)
                }
            }
            .dsCard()

            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Reproduce", subtitle: provenance.databaseNote, symbol: "terminal")
                ForEach(provenance.reproduce, id: \.self) { cmd in
                    Text(cmd).font(DS.Typography.mono).textSelection(.enabled)
                }
            }
            .dsCard()
        }
    }
}
