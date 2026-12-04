import SwiftUI

/// Routes the Alerts tab: the virtual charging site has its own alert feed.
struct AlertsView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        if app.isMall {
            MallAlertsView()
        } else if app.isExternalResearch && research.dataset == .simulator {
            SiteOpsAlertsView()
        } else {
            WorkspaceAlertsView()
        }
    }
}

/// Alerts centre (KU and External Research): operational, security, data-quality and planning events, each with severity,
/// what it means, a suggested action and its status. Active, resolved and simulated-test events are kept apart.
/// A "0" is only shown when the backend answered successfully.
struct WorkspaceAlertsView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore
    @EnvironmentObject private var ku: KUStore
    @EnvironmentObject private var ops: OperationsStore
    @State private var category = "ALL"
    @State private var status = "ACTIVE"

    struct UnifiedAlert: Identifiable {
        let id: String
        let category: String      // OPERATIONAL | SECURITY | DATA_QUALITY | PLANNING
        let severity: String
        let title: String
        let detail: String
        let action: String
        let timestamp: String?
        let source: String
        let status: String        // ACTIVE | RESOLVED | TEST
    }

    private static func canonical(_ raw: String) -> String {
        switch raw.lowercased() {
        case "security": return "SECURITY"
        case "data quality": return "DATA_QUALITY"
        case "planning": return "PLANNING"
        default: return "OPERATIONAL"      // forecasting, system, operations
        }
    }

    private static func statusOf(_ raw: String?, text: String) -> String {
        if text.contains("ACCEPTANCE_TEST") || text.lowercased().contains("acceptance test") { return "TEST" }
        return (raw ?? "OPEN").uppercased() == "RESOLVED" ? "RESOLVED" : "ACTIVE"
    }

    private static func suggestedAction(_ category: String, _ title: String) -> String {
        switch category {
        case "SECURITY": return "Inspect the quarantined payload and confirm the device identity before restoring ingestion. Quarantined data is never used for forecasts."
        case "DATA_QUALITY": return "Check the source record with the data owner (e.g. KU Facilities). EVision keeps the value as recorded and never fills it in."
        case "PLANNING": return "Review the assumption in Insights → Planning; decisions stay conditional until it is confirmed."
        default: return title.lowercased().contains("forecast") ? "Use the monthly history or scenario tools until enough data exists for a forecast."
            : "Check that the data source and the EVision backend are running; see Research & Validation for details."
        }
    }

    private var securityAlerts: [UnifiedAlert] {
        app.alerts.map { alert -> UnifiedAlert in
            let type = alert.alertType ?? "SECURITY_EVENT"
            // Simulator validation alerts are data-quality events; others are security events.
            let category = type.hasPrefix("SIMULATOR_") ? "DATA_QUALITY" : "SECURITY"
            let detail = alert.description ?? ""
            return UnifiedAlert(
                id: "security-\(alert.id)", category: category, severity: alert.severity ?? "HIGH",
                title: type.replacingOccurrences(of: "_", with: " ").capitalized,
                detail: detail, action: Self.suggestedAction(category, type), timestamp: alert.timestamp,
                source: Fmt.source(alert.deviceId ?? alert.siteId ?? app.siteId),
                status: Self.statusOf(alert.status, text: detail + (alert.deviceId ?? ""))
            )
        }
    }

    private var systemAlerts: [UnifiedAlert] {
        let source = app.isExternalResearch ? research.systemAlerts.value : ku.alerts.value
        guard let list = source else { return [] }
        return list.alerts.map { item -> UnifiedAlert in
            let cat = Self.canonical(item.category)
            return UnifiedAlert(id: "system-\(item.key)", category: cat, severity: item.severity, title: item.title,
                                detail: item.detail, action: Self.suggestedAction(cat, item.title), timestamp: item.timestamp,
                                source: item.dataset, status: Self.statusOf(item.status, text: item.detail))
        }
    }

    private var allAlerts: [UnifiedAlert] { systemAlerts + securityAlerts }

    private var backendFailed: Bool {
        app.alertsLoadError != nil || (app.isExternalResearch && research.systemAlerts.errorMessage != nil)
            || (!app.isExternalResearch && ku.alerts.errorMessage != nil)
    }

    private let categories: [(String, String, String)] = [("ALL", "All", "square.grid.2x2"), ("OPERATIONAL", "Operational", "gearshape.2"),
                                                          ("SECURITY", "Security", "lock.shield"), ("DATA_QUALITY", "Data quality", "waveform.badge.exclamationmark"),
                                                          ("PLANNING", "Planning", "map")]

    var body: some View {
        ScreenScaffold(title: "Alerts", subtitle: app.isExternalResearch ? "Failures, quarantined data, stale sources and security events"
                       : "KU data quality, forecasting limits, planning unknowns and security events", content: { wide in
            summary(wide: wide)
            if !app.isExternalResearch, let recs = ops.kuOps.value?.recommendations, !recs.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Operational recommendations", subtitle: "What needs attention, why, and what to do", symbol: "lightbulb")
                    ForEach(recs) { OpsRecommendationRow(rec: $0) }
                }
                .dsCard()
            }
            GroupTabBar(tabs: categories.map { GroupTab(id: $0.0, title: $0.1 + count($0.0), symbol: $0.2) }, selection: $category)
            Picker("Status", selection: $status) {
                Text("Active").tag("ACTIVE")
                Text("Resolved").tag("RESOLVED")
                Text("Test events").tag("TEST")
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 420)
            if backendFailed {
                EmptyStateView(
                    symbol: "wifi.exclamationmark",
                    title: "Alerts unavailable",
                    message: "Backend connection failed: \(app.alertsLoadError ?? research.systemAlerts.errorMessage ?? ku.alerts.errorMessage ?? "unknown error"). The alert list is not shown as empty because it could not be loaded.",
                    tone: .critical
                )
                .dsCard()
            }
            let items = allAlerts.filter { (category == "ALL" || $0.category == category) && $0.status == status }
            if !backendFailed && items.isEmpty && app.alertsLoadedAt != nil {
                EmptyStateView(symbol: status == "ACTIVE" ? "checkmark.shield" : "tray",
                               title: status == "ACTIVE" ? "Nothing needs attention here" : "No events",
                               message: status == "TEST" ? "Events injected by acceptance tests appear here, never as live alerts." : "The backend reported no matching alerts for this workspace.",
                               tone: status == "ACTIVE" ? .healthy : .neutral)
                    .dsCard()
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 420 : 300), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                ForEach(items) { a in
                    MallAlertCard(alert: MallAlert(id: a.id, category: a.category, severity: severityWord(a.severity), status: a.status, title: a.title,
                                                   explanation: a.detail.isEmpty ? "No further detail was provided." : a.detail, action: a.action,
                                                   at: a.timestamp, chargerId: nil, dataKind: a.source))
                }
            }
            quarantinedSection
        }, onRefresh: {
            await app.refreshAll()
            if app.isExternalResearch { await research.refresh(full: false) } else { await ku.refresh(full: false); await ops.refreshOperations() }
        })
        .toolbar(.hidden, for: .navigationBar)
    }

    private func severityWord(_ s: String) -> String {
        switch s.uppercased() {
        case "CRITICAL", "HIGH": return "CRITICAL"
        case "MEDIUM", "WARNING": return "WARNING"
        default: return "INFO"
        }
    }

    private func count(_ cat: String) -> String {
        let n = allAlerts.filter { (cat == "ALL" || $0.category == cat) && $0.status == "ACTIVE" }.count
        return n > 0 ? " · \(n)" : ""
    }

    private func summary(wide: Bool) -> some View {
        let active = allAlerts.filter { $0.status == "ACTIVE" }
        let simulatorQuarantine = research.simulatorQuarantine.value
        let quarantinedCount: Int? = app.quarantineLoadError == nil ? app.quarantine.count + (simulatorQuarantine?.count ?? 0) : nil
        let loaded = !backendFailed && app.alertsLoadedAt != nil
        return KPIGrid(minWidth: 170) {
            KPICard(title: "Active alerts", value: loaded ? "\(active.count)" : "—", symbol: "bell.badge.fill",
                    tint: active.isEmpty ? DS.Palette.emerald : DS.Palette.amber, caption: backendFailed ? "Could not load" : nil)
            KPICard(title: "High / critical", value: loaded ? "\(active.filter { severityWord($0.severity) == "CRITICAL" }.count)" : "—",
                    symbol: "xmark.octagon.fill", tint: DS.Palette.red)
            KPICard(title: "Quarantined readings", value: quarantinedCount.map { "\($0)" } ?? "—", symbol: "shield.lefthalf.filled.slash",
                    tint: DS.Palette.violet, caption: quarantinedCount == nil ? "Could not load" : "Excluded from trusted data")
            KPICard(title: "Last security check", value: app.alertsLoadedAt.map { $0.formatted(date: .omitted, time: .shortened) } ?? "—",
                    symbol: "clock", tint: DS.Palette.gray)
        }
    }

    @ViewBuilder
    private var quarantinedSection: some View {
        let legacy = app.quarantine
        let simulated = research.simulatorQuarantine.value ?? []
        if !legacy.isEmpty || (!simulated.isEmpty && app.isExternalResearch) {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Quarantined readings", subtitle: "Kept separate from accepted data; never used for forecasts or planning", symbol: "shield.lefthalf.filled.slash")
                ForEach(legacy.prefix(10)) { item in
                    TimelineRow(time: DateParser.shortDate(item.timestamp), value: "\(Fmt.kwh(item.powerKw)) kW · \(item.deviceId.map { Fmt.source($0) } ?? "")",
                                badge: (item.reason ?? "QUARANTINED").components(separatedBy: ",").first ?? "QUARANTINED", tone: .critical)
                }
                if app.isExternalResearch {
                    ForEach(simulated.prefix(10)) { item in
                        TimelineRow(time: item.timestamp ?? "—", value: item.energyKwh.map { "\(Fmt.kwh($0, digits: 2)) kWh" } ?? "invalid value",
                                    badge: item.reasons.first?.replacingOccurrences(of: "_", with: " ") ?? "QUARANTINED", tone: .critical)
                    }
                }
            }
            .dsCard()
        }
    }
}
