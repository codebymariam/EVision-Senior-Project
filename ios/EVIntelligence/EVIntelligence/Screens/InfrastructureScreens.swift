import Charts
import SwiftUI

// MARK: - Insight groups (shared by KU, the virtual site and the Mall)

enum InsightGroup: String, CaseIterable, Identifiable, Hashable {
    case demand, forecasting, chargers, finance, sustainability, planning
    var id: String { rawValue }

    var title: String {
        switch self {
        case .demand: return "Demand"
        case .forecasting: return "Forecasting"
        case .chargers: return "Chargers"
        case .finance: return "Finance"
        case .sustainability: return "Sustainability"
        case .planning: return "Planning"
        }
    }

    var symbol: String {
        switch self {
        case .demand: return "chart.bar.fill"
        case .forecasting: return "chart.line.uptrend.xyaxis"
        case .chargers: return "ev.charger"
        case .finance: return "banknote"
        case .sustainability: return "leaf"
        case .planning: return "map"
        }
    }
}

struct InfrastructureLinkCard: View {
    let text: String
    @EnvironmentObject private var app: AppState

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            IconChip(symbol: "ev.charger", tint: DS.Palette.teal)
            Text(text).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("Open Infrastructure") { app.selectedTab = .infrastructure }
                .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
        }
        .dsCard()
    }
}

// MARK: - Infrastructure tab (routes per workspace)

struct InfrastructureView: View {
    @EnvironmentObject private var app: AppState

    var body: some View {
        Group {
            if app.isMall {
                MallInfrastructureView()
            } else if app.isExternalResearch {
                SiteInfrastructureView()
            } else {
                KUInfrastructureScreen()
            }
        }
        .toolbar(.hidden, for: .navigationBar)
    }
}

// MARK: - KU: listed assets, meters, verification (models in InfrastructureModels.swift)

struct KUInfrastructureScreen: View {
    @EnvironmentObject private var ku: KUStore
    @State private var state: LoadState<KUAssetInfrastructure> = .loading
    @State private var view = 0
    @State private var selected: KUInfraAsset?

    var body: some View {
        ScreenScaffold(title: "Infrastructure", subtitle: "\(ku.campusName) · listed charging assets, meters and capacity evidence", content: { wide in
            CampusSwitcher()
            switch state {
            case .loaded(let d): content(d, wide: wide)
            case .failed(let m): PanelState(loading: false, error: m, title: "Infrastructure unavailable", retry: { Task { await load() } })
            default: LoadingSkeleton(rows: 4)
            }
        }, onRefresh: { await load() }, headerLogo: "KULogo")
        .task(id: ku.campus) { await load() }
        .adaptiveSheet(item: $selected) { a in
            NavigationStack { KUAssetDetailSheet(asset: a, meters: state.value?.meters ?? [], verification: state.value?.meterVerification) }
        }
    }

    private func load() async {
        do {
            let data = try await APIClient.shared.getData(baseURL: UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000",
                                                          path: "/api/v1/ku/infrastructure", query: [URLQueryItem(name: "campus", value: ku.campus)])
            state = .loaded(try KUDecoder.decoder.decode(KUAssetInfrastructure.self, from: data))
        } catch {
            if state.value == nil { state = .failed((error as? LocalizedError)?.errorDescription ?? error.localizedDescription) }
        }
    }

    @ViewBuilder private func content(_ d: KUAssetInfrastructure, wide: Bool) -> some View {
        KPIGrid(minWidth: 180) {
            KPICard(title: "Listed charging assets", value: "\(d.summary.listedAssets)", symbol: "ev.charger", tint: DS.Palette.teal,
                    caption: "Physical assets in the Facilities asset sheet", badge: "VERIFIED", badgeTone: .healthy)
            KPICard(title: "With their own meter", value: "\(d.summary.individuallyMetered)", symbol: "gauge.with.needle", tint: DS.Palette.blue,
                    caption: d.campus == "MAIN" ? "Monthly readings, meter : asset = 1 : 1" : "No charger-level meters on this campus")
            KPICard(title: "Without individual metering", value: "\(d.summary.notIndividuallyMetered)", symbol: "questionmark.circle", tint: DS.Palette.amber,
                    caption: d.campus == "MAIN" ? "Energy not measured per asset" : "Measured only on shared feeder meters")
            KPICard(title: "Listed nameplate (sum)", value: OpsFmt.kwh(d.summary.listedKwTotal, digits: 0), unit: "kW", symbol: "bolt.badge.clock",
                    tint: DS.Palette.violet, caption: "Not a verified electrical capacity")
        }
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("What this campus has", symbol: "info.circle")
            BulletList(items: d.plainSummary)
        }
        .dsCard()
        Picker("View", selection: $view) {
            Text("Charging assets (\(d.assets.count))").tag(0)
            Text("Meters (\(d.meters.count)) · technical").tag(1)
        }
        .pickerStyle(.segmented)
        if view == 0 {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 300 : 260), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                ForEach(d.assets) { a in
                    Button { selected = a } label: { KUAssetCard(asset: a) }.buttonStyle(PressableCardStyle())
                }
            }
        } else {
            metersTable(d)
        }
        if let v = d.meterVerification { verificationCard(v) }
        if let r = d.assetListReconciliation { KUReconciliationCard(rec: r) }
        if let notes = d.capacityNotes, !notes.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Capacity — what is and is not known", symbol: "bolt.trianglebadge.exclamationmark")
                BulletList(items: notes)
                KeyValueRow(label: "Electrical limit", value: d.summary.electricalLimit ?? "UNKNOWN")
            }
            .dsCard()
        }
    }

    private func metersTable(_ d: KUAssetInfrastructure) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader(d.campus == "MAIN" ? "Charger meters" : "Feeder meters",
                          subtitle: d.campus == "MAIN" ? "Measuring devices — not additional chargers. Each belongs to one listed asset." :
                            "Shared feeders mapped to buildings by name — not charger-level", symbol: "gauge.with.needle")
            ForEach(d.meters) { m in
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        Text(m.meterId).font(.callout.monospaced().weight(.semibold)).foregroundStyle(DS.Palette.ink)
                        StatusBadge(text: m.kind, tone: .info)
                        Spacer()
                        Text("\(m.months ?? 0) months · \(m.firstMonth ?? "—") → \(m.lastMonth ?? "—")").font(.caption.monospacedDigit())
                            .foregroundStyle(DS.Palette.inkSecondary)
                    }
                    Text("\(m.assetIds.count == 1 ? "Linked asset" : "Linked assets"): \(m.assetIds.isEmpty ? "none" : m.assetIds.joined(separator: ", ")) · total \(OpsFmt.kwh(m.totalKwh, digits: 0)) kWh · latest month \(OpsFmt.kwh(m.latestKwh, digits: 0)) kWh")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    if let l = m.link { Text(l).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
                }
                .padding(.vertical, 4)
                if m.id != d.meters.last?.id { Divider() }
            }
        }
        .dsCard()
    }

    private func verificationCard(_ v: KUMeterVerification) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack {
                SectionHeader("Meter ↔ charger relationship", subtitle: "Checked against the two Facilities workbooks, not assumed", symbol: "checkmark.seal")
                StatusBadge(text: v.relationship == "ONE_TO_ONE" ? "VERIFIED 1 : 1" : "NOT VERIFIED", tone: v.relationship == "ONE_TO_ONE" ? .healthy : .warning)
            }
            Text(v.method).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            ForEach(v.links) { l in
                HStack(spacing: DS.Spacing.s) {
                    Image(systemName: l.appearsOnceInEachSheet && l.locationMatches && l.kwMatches ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .foregroundStyle(l.appearsOnceInEachSheet && l.locationMatches && l.kwMatches ? DS.Palette.emerald : DS.Palette.amber)
                    Text(l.meterNo).font(.caption.monospaced())
                    Image(systemName: "arrow.right").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    Text(l.assetId ?? "—").font(.caption.weight(.semibold))
                    Spacer()
                    Text("\(l.locationAssetSheet ?? "—") · \(l.kwAssetSheet ?? "—")").font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            if let n = v.note { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            TechnicalDetails(title: "Source files") {
                ForEach(v.sources) { f in Text("\(f.file) · sha256 \(String((f.sha256 ?? "").prefix(12)))…").font(.caption2.monospaced()) }
            }
        }
        .dsCard()
    }
}

struct KUAssetCard: View {
    let asset: KUInfraAsset

    var body: some View {
        let metered = asset.metering == "METERED"
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.s) {
                IconChip(symbol: "ev.charger", tint: metered ? DS.Palette.teal : DS.Palette.gray, size: 32)
                VStack(alignment: .leading, spacing: 0) {
                    Text(asset.assetId).font(.headline).foregroundStyle(DS.Palette.ink)
                    Text("\(asset.make ?? "—") · \(asset.listedKwRaw ?? "—") listed").font(.caption).foregroundStyle(DS.Palette.inkSecondary).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            Text("\(asset.building ?? "—") · \(asset.location ?? "—")").font(.caption).foregroundStyle(DS.Palette.inkSecondary).lineLimit(1)
            HStack(spacing: DS.Spacing.xs) {
                StatusBadge(text: asset.metering, tone: metered ? .healthy : (asset.metering.contains("SHARED") ? .info : .neutral))
                if asset.labelMentionsDual == true { StatusBadge(text: "LABEL: \(asset.labelText ?? "DUAL")", tone: .neutral) }
            }
            if metered, let m = asset.meterIds.first {
                Text("Meter \(m) · latest \(asset.latest?.month ?? "—"): \(OpsFmt.kwh(asset.latest?.kwh, digits: 0)) kWh").font(.caption.monospacedDigit())
                    .foregroundStyle(DS.Palette.ink)
            } else {
                Text("No individual reading — energy not measured for this asset").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .dsCard()
        .accessibilityElement(children: .combine)
    }
}

struct KUAssetDetailSheet: View {
    let asset: KUInfraAsset
    let meters: [KUInfraMeter]
    let verification: KUMeterVerification?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Listed asset (as written in the Facilities sheet)", symbol: "doc.text")
                    KeyValueRow(label: "Asset", value: asset.assetId, mono: true)
                    KeyValueRow(label: "Make / model", value: [asset.make, asset.model].compactMap { $0 }.joined(separator: " · "))
                    KeyValueRow(label: "Building / location", value: "\(asset.building ?? "—") · \(asset.location ?? "—")")
                    KeyValueRow(label: "Listed power (verbatim)", value: asset.listedKwRaw ?? "—")
                    if let l = asset.loadSettingKw { KeyValueRow(label: "Load setting", value: "\(OpsFmt.kwh(l, digits: 0)) kW") }
                    KeyValueRow(label: "Label text", value: asset.labelText ?? "—")
                    KeyValueRow(label: "Ports / connectors", value: asset.ports ?? "UNKNOWN")
                    if let n = asset.portsNote { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
                    if let sn = asset.serialNumbers, !sn.isEmpty { KeyValueRow(label: "Serial number(s)", value: sn.joined(separator: ", "), mono: true) }
                    KeyValueRow(label: "Source row", value: asset.sourceRow.map { "\($0)" } ?? "—")
                    if let d = asset.description { Text(d).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
                }
                .dsCard()
                meterSection
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Energy", symbol: "bolt")
                    if let l = asset.latest {
                        KeyValueRow(label: "Latest month \(l.month ?? "")", value: l.kwh.map { "\(OpsFmt.kwh($0, digits: 0)) kWh · \(l.label ?? "")" } ??
                                    "\(OpsFmt.kwh(l.lowKwh, digits: 0))–\(OpsFmt.kwh(l.highKwh, digits: 0)) kWh · \(l.label ?? "ESTIMATED")")
                    }
                    if let n = asset.next {
                        KeyValueRow(label: "Next month \(n.month ?? "")", value: "\(OpsFmt.kwh(n.expectedKwh ?? n.kwh, digits: 0)) kWh expected · \(n.label ?? "")")
                    }
                    if let u = asset.utilisation {
                        KeyValueRow(label: "Utilisation", value: "\(OpsFmt.pct(u.value)) · \(u.evidence ?? "")")
                        if let d = u.definition { Text(d).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
                    }
                }
                .dsCard()
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 820)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle(asset.assetId)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
    }

    @ViewBuilder private var meterSection: some View {
        let mine = meters.filter { asset.meterIds.contains($0.meterId) }
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Meter", subtitle: asset.metering, symbol: "gauge.with.needle")
            if mine.isEmpty {
                Text(asset.metering == "NOT INDIVIDUALLY METERED" ? "This asset has no meter of its own; its energy is not measured individually."
                     : "No meter is linked to this asset.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(mine) { m in
                KeyValueRow(label: "Meter number", value: m.meterId, mono: true)
                KeyValueRow(label: "Readings", value: "\(m.months ?? 0) months · \(m.firstMonth ?? "—") → \(m.lastMonth ?? "—")")
                KeyValueRow(label: "Total measured", value: "\(OpsFmt.kwh(m.totalKwh, digits: 0)) kWh")
                if let link = verification?.links.first(where: { $0.meterNo == m.meterId }) {
                    KeyValueRow(label: "Verification", value: link.appearsOnceInEachSheet && link.locationMatches && link.kwMatches ? "1 : 1 — same location and kW in both sheets" : "Check: mismatch")
                    KeyValueRow(label: "Meter-sheet model", value: link.modelMeterSheet ?? "—")
                }
                if m.assetIds.count > 1 { Text("Shared meter — energy cannot be split between assets.").font(.caption).foregroundStyle(DS.Palette.amber) }
            }
        }
        .dsCard()
    }
}

struct KUReconciliationCard: View {
    let rec: KUAssetListReconciliation

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader(rec.title, symbol: "list.bullet.clipboard")
                StatusBadge(text: rec.status.replacingOccurrences(of: "_", with: " "), tone: .warning)
            }
            Text(rec.conclusion).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            if let units = rec.onlyInEarlierList, !units.isEmpty {
                Text("Only in the earlier list (not added to EVision):").font(DS.Typography.meta.weight(.semibold))
                ForEach(units) { u in
                    Text("\(u.kfuAssetId ?? "—") · \(u.building ?? "—") · \(u.make ?? "") \(u.model ?? "") · serial \(u.serial ?? "—") · \(u.loadSetting ?? "")")
                        .font(.caption.monospaced()).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            if let m = rec.matched { Text(m).font(.caption).foregroundStyle(DS.Palette.inkSecondary) }
            TechnicalDetails(title: "Other differences and ruled-out explanations") {
                BulletList(items: (rec.otherDifferences ?? []) + (rec.notTheExplanation ?? []))
                if let d = rec.extractedOn { Text("Extracted \(d)").font(.caption2) }
            }
        }
        .dsCard()
    }
}

// MARK: - Virtual site (External Research)

struct SiteInfrastructureView: View {
    @EnvironmentObject private var site: SiteStore
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var research: ResearchStore
    @State private var showConfig = false
    @State private var showSettings = false

    var body: some View {
        ScreenScaffold(title: "Infrastructure", subtitle: "Virtual charging site setup — operator-declared values", content: { _ in
            if research.dataset != .simulator {
                WarningBanner(tone: .info, title: "Research datasets have no site setup", message: "ACN replay and UrbanEV are studied in Research & Validation; the virtual site setup is shown here.")
            }
            if let c = site.config.value {
                SiteInfrastructureCard(config: c, onEdit: { showConfig = true })
            } else if let e = site.config.errorMessage {
                PanelState(loading: false, error: e, title: "Site setup unavailable", retry: { Task { await site.refreshInsights() } })
            } else {
                LoadingSkeleton(rows: 3).task { await site.refreshInsights() }
            }
            if let o = ops.siteOps.value {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Costs, emissions & operating hours", subtitle: nil, symbol: "gearshape")
                    KeyValueRow(label: "Tariff", value: o.settings.labels.tariff)
                    KeyValueRow(label: "Emissions factor", value: o.settings.labels.emissions)
                    KeyValueRow(label: "Operating hours", value: o.settings.labels.operatingWindow)
                    KeyValueRow(label: "Demand charge", value: o.settings.labels.demandCharge)
                    Button { showSettings = true } label: { Label("Edit", systemImage: "pencil") }.buttonStyle(.bordered).tint(DS.Palette.tealDeep)
                }
                .dsCard()
            }
        }, onRefresh: { await site.refreshInsights(); await ops.refreshOperations() })
        .sheet(isPresented: $showConfig) { NavigationStack { SiteConfigSheet() } }
        .sheet(isPresented: $showSettings) { NavigationStack { OperatorSettingsSheet(isKU: false) } }
    }
}

// MARK: - Mall: chargers, connectors, meters, capacity

struct MallInfrastructureView: View {
    @EnvironmentObject private var mall: MallStore
    @State private var detail: MallChargerRef?

    var body: some View {
        ScreenScaffold(title: "Infrastructure", subtitle: "Six fictional chargers, their connectors, meters and the shared site limit", content: { wide in
            MallSimulatedBanner(compact: true)
            if let list = mall.chargers.value ?? mall.overview.value.flatMap({ o in o.chargers.map { MallChargerList(label: o.label, clock: o.clock, siteLimitKw: o.demandVsCapacity?.limitKw, nameplateKw: o.demandVsCapacity?.nameplateKw, chargers: $0) } }) {
                summary(list)
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Equipment register", subtitle: "One row per physical charger · one connector and one (simulated) meter each", symbol: "list.bullet.rectangle")
                    header
                    ForEach(list.chargers) { c in
                        Button { detail = MallChargerRef(id: c.chargerId) } label: { row(c) }.buttonStyle(.plain)
                        if c.id != list.chargers.last?.id { Divider() }
                    }
                }
                .dsCard()
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Capacity assumptions", symbol: "bolt.trianglebadge.exclamationmark")
                    BulletList(items: [
                        "Nameplate total \(OpsFmt.kwh(list.nameplateKw, digits: 0)) kW = 4 × 22 kW AC + 2 × 60 kW DC (simulation assumption).",
                        "Shared site limit \(OpsFmt.kwh(list.siteLimitKw, digits: 0)) kW (illustrative, editable in Settings). When chargers together ask for more, every session is scaled down proportionally.",
                        "Each charger has one connector and one simulated meter; the meter reports kWh per hour and is not an extra charger.",
                        "No hardware is connected. A real charge-point management system could replace the simulator through the same ingest contract."
                    ])
                }
                .dsCard()
            } else {
                PanelState(loading: true, error: mall.chargers.errorMessage, title: "Chargers unavailable")
            }
        }, onRefresh: { await mall.refreshAnalytics() })
        .task { if mall.chargers.value == nil { await mall.refreshAnalytics() } }
        .adaptiveSheet(item: $detail) { ref in NavigationStack { MallChargerDetailSheet(chargerId: ref.id) } }
    }

    private func summary(_ list: MallChargerList) -> some View {
        KPIGrid(minWidth: 170) {
            KPICard(title: "Physical chargers", value: "\(list.chargers.count)", symbol: "ev.charger", tint: DS.Palette.teal, caption: "4 AC · 2 DC Fast", badge: "SIMULATED")
            KPICard(title: "Connectors", value: "\(list.chargers.reduce(0) { $0 + ($1.connectors ?? 1) })", symbol: "powerplug", tint: DS.Palette.blue, caption: "One per charger")
            KPICard(title: "Meters", value: "\(list.chargers.count)", symbol: "gauge.with.needle", tint: DS.Palette.cyan, caption: "One per charger (hourly kWh)")
            KPICard(title: "Nameplate vs limit", value: "\(OpsFmt.kwh(list.nameplateKw, digits: 0)) / \(OpsFmt.kwh(list.siteLimitKw, digits: 0))", unit: "kW",
                    symbol: "bolt.badge.clock", tint: DS.Palette.violet, caption: "Illustrative assumptions")
        }
    }

    private var header: some View {
        HStack {
            Text("Charger").frame(width: 90, alignment: .leading)
            Text("Type").frame(width: 80, alignment: .leading)
            Text("Rated").frame(width: 60, alignment: .trailing)
            Text("Connector").frame(maxWidth: .infinity, alignment: .leading).padding(.leading, DS.Spacing.s)
            Text("Status").frame(width: 110, alignment: .trailing)
        }
        .font(.caption.weight(.semibold))
        .foregroundStyle(DS.Palette.inkTertiary)
    }

    private func row(_ c: MallCharger) -> some View {
        let g = MallStatusGroup.of(c.statusGroup)
        return HStack {
            Text(c.chargerId).font(.callout.weight(.semibold)).frame(width: 90, alignment: .leading)
            Text(c.typeLabel).font(.callout).frame(width: 80, alignment: .leading)
            Text("\(Int(c.ratedKw)) kW").font(.callout.monospacedDigit()).frame(width: 60, alignment: .trailing)
            Text(c.connectorIds?.joined(separator: ", ") ?? "—").font(.caption.monospaced()).frame(maxWidth: .infinity, alignment: .leading).padding(.leading, DS.Spacing.s)
            LivePill(text: g.title, tone: MallFmt.tone(g), live: g == .active).frame(width: 110, alignment: .trailing)
        }
        .foregroundStyle(DS.Palette.ink)
        .frame(minHeight: 40)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}
