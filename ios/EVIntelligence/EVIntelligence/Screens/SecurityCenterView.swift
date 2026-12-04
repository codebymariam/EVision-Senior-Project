import Charts
import SwiftUI

/// v21.0 EVision Security Center — identical in all five workspaces.
///
/// Grouped navigation (no clipped tab strip):
///   Monitor         — Overview · Incidents · Analytics
///   Investigate     — Quarantine · Forecast Integrity · Audit Trail
///   Test & Research — Security Test Lab · Research & Validation (only this workspace's own evidence; ACN results only in
///                     External Research)
///
/// Every number comes from /api/v1/security/*; the backend scopes each answer to the signed-in workspace. Operational
/// counts never include Test Lab data, and research results are never mixed with operational metrics.
struct SecurityCenterView: View {
    /// The "Security Test Lab" module opens the same screen on Test & Research → Security Test Lab.
    var startInLab = false
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var sec: SecurityStore
    @State private var group: SecGroup = .monitor
    @State private var monitor: MonitorSection = .overview
    @State private var investigate: InvestigateSection = .quarantine
    @State private var testResearch: TestResearchSection = .lab
    @State private var openEvent: SecEventID?
    @State private var didApplyStart = false

    enum SecGroup: String, Hashable { case monitor, investigate, testResearch }
    enum MonitorSection: String, Hashable, CaseIterable { case overview, incidents, analytics }
    enum InvestigateSection: String, Hashable, CaseIterable { case quarantine, integrity, audit }
    enum TestResearchSection: String, Hashable, CaseIterable { case lab, research }

    private var groups: [GroupTab<SecGroup>] {
        [
            GroupTab(id: .monitor, title: "Monitor" + (sec.badgeCount > 0 ? " · \(sec.badgeCount)" : ""), symbol: "shield.lefthalf.filled"),
            GroupTab(id: .investigate, title: "Investigate", symbol: "magnifyingglass"),
            GroupTab(id: .testResearch, title: "Test & Research", symbol: "testtube.2"),
        ]
    }

    var body: some View {
        ScreenScaffold(title: startInLab ? "Security Test Lab" : "EVision Security Center", subtitle: subtitle, content: { wide in
            SecWorkspaceStrip()
            if !startInLab { RecommendationsStrip(module: "security", tab: .security) }
            GroupTabBar(tabs: groups, selection: $group)
            subsectionPicker
            if let err = sec.actionError, sec.overview.value == nil, sec.badge == nil {
                WarningBanner(tone: .critical, title: "Security data unavailable", message: err)
            }
            content(wide: wide)
        }, onRefresh: { await refresh() })
        .toolbar(.hidden, for: .navigationBar)
        .task(id: refreshKey) {
            if startInLab && !didApplyStart { didApplyStart = true; group = .testResearch; testResearch = .lab }
            await refresh()
        }
        .sheet(item: $openEvent) { e in NavigationStack { SecEventDetailView(eventId: e.id) } }
        .onChange(of: app.organizationCode) { _, _ in group = startInLab ? .testResearch : .monitor; monitor = .overview }
    }

    private var subtitle: String {
        // The Test Lab page carried the Security Center's subtitle ("…audit for this workspace's historical charging sessions").
        if startInLab { return "Controlled security scenarios on an isolated TEST stream: what was prevented, flagged or missed" }
        switch app.organizationCode {
        case "KU": return "Access, API security, data provenance, validation and audit for KU's historical records"
        case "OTHERCOMPANY": return "Research datasets, the ACN Security Test Lab and Security Research & Validation"
        default: return "Access, import integrity, data provenance and audit for this workspace's historical charging sessions"
        }
    }

    private var refreshKey: String { "\(group)-\(monitor)-\(investigate)-\(testResearch)-\(app.organizationCode)" }

    @ViewBuilder private var subsectionPicker: some View {
        switch group {
        case .monitor:
            Picker("Monitor", selection: $monitor) {
                Text("Overview").tag(MonitorSection.overview)
                Text(sec.badgeCount > 0 ? "Incidents (\(sec.badgeCount))" : "Incidents").tag(MonitorSection.incidents)
                Text("Analytics").tag(MonitorSection.analytics)
            }
            .pickerStyle(.segmented)
            .controlSize(.large)
        case .investigate:
            Picker("Investigate", selection: $investigate) {
                Text("Quarantine").tag(InvestigateSection.quarantine)
                Text("Forecast Integrity").tag(InvestigateSection.integrity)
                Text("Audit Trail").tag(InvestigateSection.audit)
            }
            .pickerStyle(.segmented)
            .controlSize(.large)
        case .testResearch:
            Picker("Test & Research", selection: $testResearch) {
                Text("Security Test Lab").tag(TestResearchSection.lab)
                Text("Research & Validation").tag(TestResearchSection.research)
            }
            .pickerStyle(.segmented)
            .controlSize(.large)
        }
    }

    @ViewBuilder private func content(wide: Bool) -> some View {
        switch group {
        case .monitor:
            switch monitor {
            case .overview: SecOverviewPanel(wide: wide, goIncidents: { monitor = .incidents },
                                             goQuarantine: { group = .investigate; investigate = .quarantine },
                                             goIntegrity: { group = .investigate; investigate = .integrity }, open: { openEvent = SecEventID(id: $0) })
            case .incidents: SecIncidentsPanel(wide: wide, open: { openEvent = SecEventID(id: $0) })
            case .analytics: SecAnalyticsPanel(wide: wide)
            }
        case .investigate:
            switch investigate {
            case .quarantine: SecQuarantinePanel(wide: wide, open: { openEvent = SecEventID(id: $0) })
            case .integrity: SecIntegrityPanel(wide: wide)
            case .audit: SecAuditPanel(wide: wide, open: { openEvent = SecEventID(id: $0) })
            }
        case .testResearch:
            switch testResearch {
            case .lab: SecLabPanel(wide: wide)
            case .research: SecResearchPanel(wide: wide)
            }
        }
    }

    private func refresh() async {
        await sec.refreshBadge()
        switch group {
        case .monitor:
            switch monitor {
            case .overview: await sec.refreshOverview(); await sec.refreshDevices(); await sec.refreshGate()
            case .incidents: await sec.refreshIncidents(); await sec.refreshAdvisories()
            case .analytics: await sec.refreshAnalytics()
            }
        case .investigate:
            switch investigate {
            case .quarantine: await sec.refreshQuarantine()
            case .integrity: await sec.refreshIntegrity()
            case .audit: await sec.refreshEvents()
            }
        case .testResearch:
            if testResearch == .research { await sec.refreshResearch() } else { await sec.refreshLab() }
        }
    }
}

// MARK: - Shared bits

enum SecUI {
    static func tone(severity: String?) -> StatusTone {
        switch (severity ?? "").uppercased() {
        case "CRITICAL", "HIGH": return .critical
        case "MEDIUM": return .warning
        case "LOW": return .info
        default: return .neutral
        }
    }

    static func tone(verdict: String) -> StatusTone {
        switch verdict.uppercased() {
        case "ACCEPTED", "PASSED", "VERIFIED", "ALLOW": return .healthy
        case "ACCEPTED_FLAGGED", "FLAGGED", "ABSTAIN", "NOT YET VERIFIED": return .warning
        case "QUARANTINED", "FAILED", "MISMATCH", "REJECTED": return .critical
        case "DUPLICATE": return .info
        default: return .neutral
        }
    }

    /// Overview answer / layer status: ok | warn | critical | info
    static func tone(status: String?) -> StatusTone {
        switch status {
        case "ok": return .healthy
        case "warn": return .warning
        case "critical": return .critical
        case "info": return .info
        default: return .neutral
        }
    }

    static func tone(investigation: String?) -> StatusTone {
        switch investigation {
        case "OPEN": return .warning
        case "REVIEWED", "RESOLVED": return .healthy
        default: return .neutral
        }
    }

    static func tone(incidentClass: String?) -> StatusTone {
        switch incidentClass {
        case "VIOLATION": return .critical
        case "ADVISORY": return .warning
        case "ACCESS": return .info
        default: return .neutral
        }
    }

    /// Test Lab outcome categories.
    static func tone(category: String?) -> StatusTone {
        let c = category ?? ""
        if c.hasPrefix("PREVENTED") { return .healthy }
        if c.hasPrefix("DETECTED") { return .warning }
        if c.hasPrefix("MISSED") { return .critical }
        if c.hasPrefix("FALSE ALARM") { return .warning }
        if c.hasPrefix("VALID") || c.hasPrefix("ACCEPTED") || c.hasPrefix("DUPLICATE") { return .info }
        return .neutral
    }

    static func symbol(status: String?) -> String {
        switch status {
        case "ok": return "checkmark.circle.fill"
        case "warn": return "exclamationmark.triangle.fill"
        case "critical": return "xmark.octagon.fill"
        default: return "info.circle.fill"
        }
    }

    static func time(_ iso: String?) -> String {
        guard let iso, !iso.isEmpty else { return "—" }
        return TimeDisplay.format(iso, zone: .current, style: .dayTime)
    }

    /// Simulated or historical source timestamps are shown in UTC exactly as stored (never shifted or rewritten).
    static func sourceTime(_ iso: String?) -> String {
        guard let iso, !iso.isEmpty else { return "—" }
        return TimeDisplay.format(iso, zone: TimeZone(identifier: "UTC") ?? .current, style: .dayTime) + " UTC"
    }

    /// A TEST packet's measurement hour is stored in UTC. When the lab's time basis states the source offset
    /// (e.g. "TEST packets assume UTC+8"), the source local hour is shown first, with the stored UTC hour after it.
    static func labHour(_ iso: String?, basis: String?) -> String {
        if let basis, let m = basis.range(of: #"UTC\+(\d{1,2})"#, options: .regularExpression),
           let hours = Int(basis[m].dropFirst(4)), let zone = TimeZone(secondsFromGMT: hours * 3600),
           let iso, !iso.isEmpty {
            return TimeDisplay.format(iso, zone: zone, style: .dayTime) + " source local (" + sourceTime(iso) + ")"
        }
        return (SecText.timeBasis(basis) ?? "hour") + " " + sourceTime(iso)
    }

    static func int(_ v: Int) -> String {
        let f = NumberFormatter()
        f.numberStyle = .decimal
        return f.string(from: NSNumber(value: v)) ?? "\(v)"
    }

    static func kwh(_ v: Double?) -> String {
        guard let v, v.isFinite else { return "—" }
        return String(format: "%.2f kWh", v)
    }

    static func pct(_ v: Double?, digits: Int = 1) -> String {
        guard let v, v.isFinite else { return "—" }
        return String(format: "%.\(digits)f %%", v * 100)
    }

    static func parse(_ iso: String) -> Date? {
        let f = ISO8601DateFormatter()
        if let d = f.date(from: iso) { return d }
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: iso)
    }

    static func seriesColor(_ key: String) -> Color {
        switch key {
        case "integrity": return DS.Palette.red
        case "authentication": return DS.Palette.violet
        case "replay": return DS.Palette.blue
        case "timestamp": return DS.Palette.cyan
        case "physical": return DS.Palette.amber
        case "schema": return DS.Palette.gray
        case "ingest": return DS.Palette.tealDeep
        case "advisory": return DS.Palette.compareA
        case "access": return DS.Palette.trust
        case "accepted": return DS.Palette.teal
        case "flagged": return DS.Palette.amber
        case "quarantined": return DS.Palette.red
        case "duplicate": return DS.Palette.gray
        default: return DS.Palette.inkTertiary
        }
    }
}

/// Larger, readable status pill for the Security Center (footnote size instead of caption2).
struct SecPill: View {
    let text: String
    var tone: StatusTone = .neutral
    var symbol: String? = nil

    var body: some View {
        HStack(spacing: 5) {
            if let symbol { Image(systemName: symbol).font(.footnote.weight(.semibold)).accessibilityHidden(true) }
            Text(text).font(.footnote.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.85)
        }
        .foregroundStyle(tone.color)
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(tone.soft, in: Capsule())
        .accessibilityElement(children: .combine)
        .accessibilityLabel(text)
    }
}

struct SecVerdictBadge: View {
    let verdict: String
    var body: some View { SecPill(text: SecText.verdict(verdict), tone: SecUI.tone(verdict: verdict)) }
}

struct SecEventID: Identifiable { let id: Int }

/// Workspace scope strip: which data this screen can show, and whether it is simulated or real.
struct SecWorkspaceStrip: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var sec: SecurityStore

    var body: some View {
        HStack(alignment: .center, spacing: DS.Spacing.s) {
            Image(systemName: "building.2.crop.circle").font(.title3).foregroundStyle(DS.Palette.cyan)
            VStack(alignment: .leading, spacing: 2) {
                Text("Only this workspace's security records are shown").font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Text("The workspace comes from your sign-in, not from the app.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: DS.Spacing.s)
            SecPill(text: nature.0, tone: nature.1, symbol: nature.2)
        }
        .padding(DS.Spacing.s)
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
    }

    private var nature: (String, StatusTone, String) {
        if app.isSessionWorkspace { return ("Recorded sessions", .healthy, "clock.arrow.circlepath") }
        if app.isKU { return ("KU records", .healthy, "building.columns") }
        return ("Research data", .info, "books.vertical")
    }
}

/// Reporting-period selector shared by Overview and Analytics.
struct SecPeriodPicker: View {
    @Binding var period: String
    var body: some View {
        Picker("Reporting period", selection: $period) {
            Text("24 hours").tag("24h"); Text("7 days").tag("7d"); Text("30 days").tag("30d"); Text("90 days").tag("90d")
        }
        .pickerStyle(.segmented)
        .controlSize(.large)
        .frame(maxWidth: 480)
    }
}

/// Labelled timestamps: "Recorded at" (when EVision logged it) and the charging time of the reading itself.
struct SecTimeRows: View {
    let recordedAt: String?
    let measurementTime: String?
    let timeBasis: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            KeyValueRow(label: "Recorded at", value: SecUI.time(recordedAt))
            if let m = measurementTime {
                KeyValueRow(label: SecText.timeBasis(timeBasis) ?? "Charging time", value: SecUI.sourceTime(m))
            }
        }
    }
}

struct SecEventRow: View {
    let event: SecEvent

    var body: some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            IconChip(symbol: symbol, tint: SecUI.tone(verdict: event.verdict).color, size: 36)
            VStack(alignment: .leading, spacing: 5) {
                FlowRow {
                    SecVerdictBadge(verdict: event.verdict)
                    SecPill(text: SecText.incidentClass(event.incidentClass), tone: SecUI.tone(incidentClass: event.incidentClass))
                    SecPill(text: event.severity, tone: SecUI.tone(severity: event.severity))
                    if event.isTest { SecPill(text: "TEST", tone: .neutral, symbol: "testtube.2") }
                    if let inv = event.investigation, inv == "OPEN" || inv == "REVIEWED" || inv == "RESOLVED" {
                        SecPill(text: "Investigation · \(inv.capitalized)", tone: SecUI.tone(investigation: inv))
                    }
                }
                Text(event.summary ?? event.eventType)
                    .font(DS.Typography.body)
                    .foregroundStyle(DS.Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                Text([event.source, event.channelLabel ?? SecText.channel(event.channel), event.reasonLabel].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: DS.Spacing.s) {
                    Text("Recorded \(SecUI.time(event.recordedAt ?? event.at))")
                    if let m = event.measurementTime {
                        Text("· \(SecText.timeBasis(event.timeBasis) ?? "Charging time") \(SecUI.sourceTime(m))")
                    }
                }
                .font(.footnote.monospacedDigit())
                .foregroundStyle(DS.Palette.inkTertiary)
                .fixedSize(horizontal: false, vertical: true)
                if !event.reasons.isEmpty {
                    Text(event.reasons.joined(separator: " · "))
                        .font(.footnote.monospaced())
                        .foregroundStyle(SecUI.tone(verdict: event.verdict).color)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").font(.footnote.weight(.bold)).foregroundStyle(DS.Palette.inkTertiary)
        }
        .padding(.vertical, 6)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var symbol: String {
        switch event.channel {
        case "auth": return "person.badge.key"
        case "forecast_integrity": return "checkmark.seal"
        case "mall_ingest": return "cart"
        case "demo": return "testtube.2"
        default:
            return event.status == "quarantined" ? "xmark.shield" : (event.status == "flagged" ? "exclamationmark.shield" : "checkmark.shield")
        }
    }
}

// MARK: - Monitor · Overview

struct SecOverviewPanel: View {
    let wide: Bool
    let goIncidents: () -> Void
    let goQuarantine: () -> Void
    let goIntegrity: () -> Void
    let open: (Int) -> Void
    @EnvironmentObject private var sec: SecurityStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        SecPeriodPicker(period: $sec.period)
        if let o = sec.overview.value {
            status(o)
            answers(o)
            metrics(o)
            if let inc = o.openIncidents, !inc.isEmpty { openIncidents(inc) }
            if app.isKU { kuExplanation(o) }
            if let fi = o.latestForecastInput { latestForecast(fi) }
            badgeRule(o.badge)
            devicesAndGate
            Text("Reporting period: \(o.periodLabel)\(o.periodStart.map { " (since \(SecUI.time($0)))" } ?? "") · generated \(SecUI.time(o.generatedAt)). "
                 + "Test Lab records are kept apart: \(o.testCounts.events) Test Lab events and \(o.testCounts.demoRuns ?? 0) lab runs, never counted above.")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        } else {
            PanelState(loading: sec.overview.errorMessage == nil, error: sec.overview.errorMessage, title: "Security Center unavailable",
                       retry: { Task { await sec.refreshOverview() } })
        }
    }

    private func status(_ o: SecOverview) -> some View {
        let active = o.monitoring.status == "ACTIVE"
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.s) {
                IconChip(symbol: active ? "lock.shield.fill" : "lock.slash", tint: active ? DS.Palette.emerald : DS.Palette.red, size: 48)
                VStack(alignment: .leading, spacing: 3) {
                    Text(active ? "Security monitoring is running" : "Security monitoring is unavailable")
                        .font(.title2.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Text(o.monitoring.error ?? [o.monitoring.engine, o.monitoring.policyVersion.map { "policy \($0)" }].compactMap { $0 }.joined(separator: " · "))
                        .font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                LivePill(text: active ? "Monitoring" : "Offline", tone: active ? .healthy : .critical, live: active)
            }
            FlowRow {
                if let n = o.dataNature { SecPill(text: n, tone: .info, symbol: "info.circle") }
                SecPill(text: "Statistical detection: \(o.monitoring.statisticalMode?.capitalized ?? "—")", tone: .info, symbol: "waveform.path.ecg")
                SecPill(text: "24-Hour Trust Gate: \((o.monitoring.gateMode ?? "—").replacingOccurrences(of: "_", with: " ").lowercased())", tone: .neutral, symbol: "clock.badge.checkmark")
            }
            Text("Last security event \(TimeDisplay.relative(o.monitoring.lastEventAt))")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsHero(tint: active ? DS.Palette.tealSoft : DS.Palette.redSoft)
    }

    /// The seven decision questions, answered from authorized records of this workspace.
    private func answers(_ o: SecOverview) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("At a glance", subtitle: "Seven questions, answered for \(o.periodLabel.lowercased())", symbol: "checklist")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 420 : 300), spacing: DS.Spacing.s, alignment: .top)], alignment: .leading, spacing: DS.Spacing.s) {
                ForEach(o.answers) { a in
                    if navigable(a.key) {
                        Button { action(for: a.key) } label: { answerRow(a) }
                            .buttonStyle(.plain)
                    } else {
                        // Not a disabled button: a disabled button dims its label, so these answers looked unavailable.
                        answerRow(a)
                    }
                }
            }
        }
        .dsCard()
    }

    private func answerRow(_ a: SecAnswer) -> some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: SecUI.symbol(status: a.status)).font(.title3).foregroundStyle(SecUI.tone(status: a.status).color)
            VStack(alignment: .leading, spacing: 3) {
                Text(a.question).font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                Text(a.answer).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                if let d = a.detail, !d.isEmpty {
                    Text(d).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            if navigable(a.key) { Image(systemName: "chevron.right").font(.footnote.weight(.bold)).foregroundStyle(DS.Palette.inkTertiary) }
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(SecUI.tone(status: a.status).soft.opacity(a.key == "next" ? 1 : 0.55),
                    in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .accessibilityElement(children: .combine)
    }

    private func navigable(_ key: String) -> Bool { ["serious", "rejected", "anomalies", "forecasts", "next"].contains(key) }

    private func action(for key: String) {
        switch key {
        case "serious", "anomalies", "next": goIncidents()
        case "rejected": goQuarantine()
        case "forecasts": goIntegrity()
        default: break
        }
    }

    private func metrics(_ o: SecOverview) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Key figures", subtitle: "Operational records of this workspace only · \(o.periodLabel.lowercased())", symbol: "number")
            KPIGrid(minWidth: wide ? 220 : 160) {
                ForEach(o.metrics) { m in
                    MetricTile(label: m.label, value: SecUI.int(m.value), caption: m.definition, tone: tone(metric: m))
                }
            }
        }
        .dsCard()
    }

    private func tone(metric m: SecMetric) -> StatusTone? {
        guard m.value > 0 else { return nil }
        switch m.key {
        case "rejected", "authfail", "open": return .critical
        case "anomalies", "logins": return .warning
        case "accepted": return .healthy
        default: return nil
        }
    }

    private func openIncidents(_ list: [SecOpenIncident]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Open investigations", subtitle: "Rejected readings or failed checks that nobody has reviewed yet", symbol: "exclamationmark.triangle")
                Spacer()
                Button("All incidents", action: goIncidents).buttonStyle(.bordered)
            }
            ForEach(list.prefix(5)) { i in
                Button { if let first = i.events.first { open(first) } } label: {
                    HStack(alignment: .top, spacing: DS.Spacing.s) {
                        SecPill(text: i.severity, tone: SecUI.tone(severity: i.severity))
                        VStack(alignment: .leading, spacing: 2) {
                            Text(i.summary ?? i.incidentKey).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                            Text("\(i.source ?? "—") · \(counted(i.events.count, "linked record")) · recorded \(SecUI.time(i.latestAt))")
                                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        }
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.right").font(.footnote.weight(.bold)).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                Divider()
            }
        }
        .dsCard()
    }

    private func kuExplanation(_ o: SecOverview) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("How KU data are protected", symbol: "building.columns")
            BulletList(items: [
                "Access: every KU screen and API call requires a signed-in KU account; other workspaces cannot read KU records.",
                "API security: measurement uploads are authenticated by session and validated (non-negative, plausible, well-formed) before storage; rejected uploads are quarantined and audited.",
                "Provenance: KU charging data are historical imports. They were not produced by a signing charging logger, so they carry no per-reading device signature. This is a property of the source, not a security failure.",
                "No KU charging logger exists yet. When one is installed it can be registered as a signed device like the Mall chargers.",
                "The Security Test Lab never touches KU data — no attack is ever injected into KU records.",
            ])
            if let p = o.dataProvenance { Text(p).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }

    private func latestForecast(_ fi: SecForecastInput) -> some View {
        Button(action: goIntegrity) {
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                IconChip(symbol: "checkmark.seal", tint: DS.Palette.teal, size: 40)
                VStack(alignment: .leading, spacing: 3) {
                    Text(fi.isTest == true ? "Latest forecast inputs (Security Test Lab · TEST)" : "Latest forecast inputs")
                        .font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Text("\(fi.chargerOrSite ?? fi.target) · Forecast origin \(SecUI.sourceTime(fi.origin)) · \(fi.hoursSigned) signed, \(fi.hoursUnsigned) unsigned, \(fi.hoursMissing) missing, \(fi.hoursQuarantined) quarantined, \(fi.hoursFlagged ?? 0) flagged")
                        .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                SecPill(text: fi.verificationStatus ?? "NOT YET VERIFIED", tone: SecUI.tone(verdict: fi.verificationStatus ?? "NOT YET VERIFIED"))
            }
            .dsCard()
        }
        .buttonStyle(PressableCardStyle())
    }

    private func badgeRule(_ b: SecBadge) -> some View {
        TechnicalDetails(title: "How the Security badge is counted (\(b.count) open)") {
            Text(b.rule ?? "").fixedSize(horizontal: false, vertical: true)
            KeyValueRow(label: "Open investigations (in the badge)", value: "\(b.openInvestigations ?? b.count)")
            KeyValueRow(label: "Advisory anomalies awaiting review (not in the badge)", value: "\(b.advisoryOpen ?? 0)")
            Text("An advisory anomaly is an unusual but authentic value. It is never called a confirmed attack.")
        }
        .dsCard()
    }

    @ViewBuilder private var devicesAndGate: some View {
        TechnicalDetails(title: "Registered devices and the 24-Hour Trust Gate") {
            if let d = sec.devices.value {
                if d.devices.isEmpty {
                    Text("No signing device is registered for this workspace.")
                }
                ForEach(d.devices) { dev in
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(dev.deviceId).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                            Text([dev.role ?? dev.purpose, dev.dataOrigin, dev.maxEnergyKwh.map { "limit \(String(format: "%g", $0)) kWh/h" }].compactMap { $0 }.joined(separator: " · "))
                                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            SecPill(text: dev.revoked ? "REVOKED" : "ACTIVE", tone: dev.revoked ? .critical : .healthy)
                            Text("\(dev.acceptedRecords) accepted").font(.footnote.monospacedDigit()).foregroundStyle(DS.Palette.inkTertiary)
                        }
                    }
                }
                Text("Device signing keys and tokens stay on the server; this app never receives them.")
            }
            if let g = sec.gate.value {
                Divider()
                Text("24-Hour Trust Gate — report only (it never blocks a forecast)").font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                if g.available, let streams = g.streams {
                    Text("\(g.allow ?? 0) of \(g.total ?? streams.count) streams would be allowed")
                    ForEach(streams) { s in
                        KeyValueRow(label: s.chargerId ?? s.deviceId ?? "—", value: "\(s.status) · \(s.acceptedHours)/\(s.requiredHours) h")
                    }
                    if let e = g.explanation { Text(e).fixedSize(horizontal: false, vertical: true) }
                } else {
                    Text(g.reason ?? "Not available").fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .dsCard()
    }
}

// MARK: - Monitor · Incidents

struct SecIncidentsPanel: View {
    let wide: Bool
    let open: (Int) -> Void
    @EnvironmentObject private var sec: SecurityStore

    var body: some View {
        Picker("Investigation status", selection: $sec.incidentStatus) {
            Text("Open").tag("open"); Text("Reviewed / resolved").tag("resolved"); Text("All").tag("all")
        }
        .pickerStyle(.segmented)
        .controlSize(.large)
        .frame(maxWidth: 520)
        legend
        if let list = sec.incidents.value {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Violations", subtitle: "\(counted(list.total, "incident")) — a measurement or packet was rejected, or a forecast-input check failed. Linked layers of one reading are grouped into one incident.",
                              symbol: "xmark.shield")
                if list.incidents.isEmpty {
                    EmptyStateView(symbol: "checkmark.shield", title: sec.incidentStatus == "open" ? "No open violation" : "No incident",
                                   message: "Nothing in this list needs action.", tone: .healthy)
                }
                ForEach(list.incidents) { i in
                    Button { if let e = i.events.first { open(e.id) } } label: { incidentCard(i) }
                        .buttonStyle(.plain)
                    Divider()
                }
            }
            .dsCard()
        } else {
            PanelState(loading: sec.incidents.errorMessage == nil, error: sec.incidents.errorMessage, title: "Incidents unavailable",
                       retry: { Task { await sec.refreshIncidents() } })
        }
        advisories
    }

    private var legend: some View {
        FlowRow {
            SecPill(text: "Violation — rejected, needs investigation", tone: .critical, symbol: "xmark.octagon.fill")
            SecPill(text: "Advisory — unusual but accepted, not a confirmed attack", tone: .warning, symbol: "exclamationmark.triangle.fill")
            SecPill(text: "Test Lab events are never listed here", tone: .neutral, symbol: "testtube.2")
        }
    }

    private func incidentCard(_ i: SecIncident) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            FlowRow {
                SecPill(text: i.severity, tone: SecUI.tone(severity: i.severity))
                SecPill(text: "Investigation · \(i.investigation.capitalized)", tone: SecUI.tone(investigation: i.investigation))
                if let r = i.reasonLabel, !r.isEmpty { SecPill(text: r, tone: .critical) }
                if i.events.count > 1 { SecPill(text: "\(i.events.count) linked layers", tone: .info, symbol: "link") }
            }
            Text(i.summary ?? i.incidentKey).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            Text("Source: \(i.source ?? "—")").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            SecTimeRows(recordedAt: i.firstRecordedAt, measurementTime: i.measurementTime, timeBasis: i.timeBasis)
            Text(i.reasons.joined(separator: " · ")).font(.footnote.monospaced()).foregroundStyle(DS.Palette.red)
            Text("Open to see evidence and mark it reviewed or resolved (applies to every linked layer).")
                .font(.footnote).foregroundStyle(DS.Palette.inkTertiary)
        }
        .padding(.vertical, 6)
        .contentShape(Rectangle())
    }

    @ViewBuilder private var advisories: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Advisory anomalies awaiting review",
                          subtitle: "Authentic, signed values that looked unusual. They were accepted and used; a person should check them. Not counted in the badge.",
                          symbol: "exclamationmark.triangle")
            if let list = sec.advisories.value {
                if list.events.isEmpty {
                    Text("None awaiting review.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
                }
                ForEach(list.events) { e in
                    Button { open(e.id) } label: { SecEventRow(event: e) }.buttonStyle(.plain)
                    Divider()
                }
                if list.total > list.events.count {
                    Text("Showing \(list.events.count) of \(list.total). Use Investigate › Audit Trail for the full list.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary)
                }
            } else {
                PanelState(loading: sec.advisories.errorMessage == nil, error: sec.advisories.errorMessage, title: "Advisory anomalies unavailable")
            }
        }
        .dsCard()
    }
}

// MARK: - Event detail (shared by Incidents, Quarantine, Audit Trail)

struct SecEventDetailView: View {
    let eventId: Int
    @EnvironmentObject private var sec: SecurityStore
    @Environment(\.dismiss) private var dismiss
    @State private var detail: SecEventDetail?
    @State private var error: String?
    @State private var note = ""
    @State private var saving = false
    @State private var showRaw = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.m) {
                if let d = detail {
                    header(d)
                    if let p = d.pipeline, !p.isEmpty { pipeline(p) }
                    if !d.checks.isEmpty { checks(d) }
                    if !d.advisoryItems.isEmpty { advisory(d) }
                    if let rel = d.relatedEvents, !rel.isEmpty { related(d, rel) }
                    evidence(d)
                    raw(d)
                    if d.requiresReview && !d.isTest { review(d) }
                } else if let error {
                    EmptyStateView(symbol: "exclamationmark.triangle", title: "Event unavailable", message: error, tone: .critical).dsCard()
                } else {
                    LoadingCard(message: "Loading event…")
                }
            }
            .padding(DS.Spacing.m)
            .frame(maxWidth: 900)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Security event #\(eventId)")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task { await load() }
    }

    private func load() async {
        switch await sec.eventDetail(eventId) {
        case .success(let d): detail = d; note = ""
        case .failure(let e): error = (e as? LocalizedError)?.errorDescription ?? e.localizedDescription
        }
    }

    private func header(_ d: SecEventDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            FlowRow {
                SecVerdictBadge(verdict: d.verdict)
                SecPill(text: SecText.incidentClass(d.incidentClass), tone: SecUI.tone(incidentClass: d.incidentClass))
                SecPill(text: d.severity, tone: SecUI.tone(severity: d.severity))
                SecPill(text: d.channelLabel ?? SecText.channel(d.channel), tone: .info)
                if d.isTest { SecPill(text: "TEST\(d.demoRunId.map { " · lab run #\($0)" } ?? "")", tone: .neutral, symbol: "testtube.2") }
            }
            Text(d.summary ?? d.eventType).font(.title3.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                .fixedSize(horizontal: false, vertical: true)
            if d.incidentClass == "ADVISORY" {
                Text("This value was unusual for this charger and time, but it was authentic and passed every rule, so it was accepted. It is not a confirmed attack.")
                    .font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
            KeyValueRow(label: "Source", value: d.source ?? "—")
            KeyValueRow(label: "Detected by", value: d.detectionMethod ?? "—")
            KeyValueRow(label: "Action taken", value: d.actionTaken ?? "—")
            KeyValueRow(label: "Investigation", value: d.investigation ?? d.reviewStatus)
            SecTimeRows(recordedAt: d.recordedAt ?? d.at, measurementTime: d.measurementTime, timeBasis: d.timeBasis)
            if let a = d.attribution { Text("Workspace attribution: \(a)").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary) }
        }
        .dsHero(tint: SecUI.tone(verdict: d.verdict).soft)
    }

    private func pipeline(_ stages: [SecPipelineStage]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("What the EVGuard Security Engine checked", subtitle: "Incoming data → authentication and integrity → validation → verdict → action", symbol: "arrow.triangle.branch")
            ForEach(stages) { s in
                HStack {
                    Text(s.stage).font(DS.Typography.body)
                    Spacer()
                    let r = s.result ?? "—"
                    SecPill(text: r, tone: r.hasPrefix("FAILED") ? .critical : r.hasPrefix("PASSED") ? .healthy : r.hasPrefix("FLAGGED") ? .warning
                            : SecUI.tone(verdict: r.replacingOccurrences(of: " ", with: "_")))
                }
            }
        }
        .dsCard()
    }

    private func checks(_ d: SecEventDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Why", subtitle: "Each rule that failed and what it means", symbol: "questionmark.circle")
            ForEach(d.checks) { c in
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        Text(c.code).font(.footnote.monospaced().weight(.semibold)).foregroundStyle(DS.Palette.red)
                        Spacer()
                        Text(c.check).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    Text(c.explanation).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                }
                .dsInset()
            }
        }
        .dsCard()
    }

    private func advisory(_ d: SecEventDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Statistical detector (advisory only)", subtitle: "A flag asks for a review; automatic statistical rejection is not validated, so the value was kept",
                          symbol: "waveform.path.ecg")
            ForEach(d.advisoryItems) { a in
                KeyValueRow(label: a.detector ?? (a.code ?? "detector"),
                            value: a.score.map { String(format: "score %.3f vs threshold %.3f", $0, a.threshold ?? .nan) } ?? (a.code ?? "—"))
            }
        }
        .dsCard()
    }

    private func related(_ d: SecEventDetail, _ rel: [SecEvent]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Linked layers of the same reading", subtitle: d.relationship, symbol: "link")
            ForEach(rel) { e in
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("#\(e.id) · \(e.channelLabel ?? SecText.channel(e.channel))").font(DS.Typography.body.weight(.semibold))
                        Text(e.summary ?? e.eventType).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer()
                    SecVerdictBadge(verdict: e.verdict)
                }
            }
        }
        .dsCard()
    }

    private func evidence(_ d: SecEventDetail) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            SectionHeader("Evidence", subtitle: "Whitelisted fields only — no token, signature, key or password is stored or shown", symbol: "doc.text.magnifyingglass")
            KeyValueRow(label: "Device", value: d.deviceId ?? "—", mono: true)
            KeyValueRow(label: "Stream", value: d.streamId ?? "—", mono: true)
            KeyValueRow(label: "Message id", value: d.messageId ?? "—", mono: true)
            KeyValueRow(label: "Site", value: d.siteId ?? "—")
            KeyValueRow(label: "Energy", value: SecUI.kwh(d.energyKwh))
            KeyValueRow(label: "Trust (policy value, not a probability)", value: d.trustScore.map { String(format: "%.0f", $0) } ?? "—")
            KeyValueRow(label: "Data origin", value: d.dataOrigin ?? "—")
            KeyValueRow(label: "Record", value: d.recordId ?? "—", mono: true)
            KeyValueRow(label: "Policy", value: d.policyVersion ?? "—")
        }
        .dsCard()
    }

    private func raw(_ d: SecEventDetail) -> some View {
        TechnicalDetails(title: "Raw view (stored \(d.record?.kind ?? "evidence") fields)") {
            if d.packetFields.isEmpty { Text("No stored packet for this event.") }
            ForEach(d.packetFields) { f in KeyValueRow(label: f.name, value: f.value, mono: true) }
            KeyValueRow(label: "event_type", value: d.eventType, mono: true)
            KeyValueRow(label: "status", value: d.status, mono: true)
            KeyValueRow(label: "reasons", value: d.reasons.joined(separator: ","), mono: true)
            KeyValueRow(label: "incident_key", value: d.incidentKey ?? "—", mono: true)
        }
        .dsCard()
    }

    private func review(_ d: SecEventDetail) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Investigation", subtitle: "Current status: \(d.reviewStatus.capitalized)", symbol: "person.fill.checkmark")
            TextField("Note (optional)", text: $note, axis: .vertical)
                .textFieldStyle(.dsField)
            HStack {
                Button("Mark reviewed") { save("REVIEWED") }.buttonStyle(.bordered)
                Button("Resolve") { save("RESOLVED") }.buttonStyle(.borderedProminent).tint(DS.Palette.teal)
                if d.reviewStatus != "OPEN" { Button("Re-open") { save("OPEN") }.buttonStyle(.bordered) }
            }
            .controlSize(.large)
            .disabled(saving)
            Text("The decision is recorded in the Security Audit Trail and applied to every linked layer of this reading. Reviewing never releases a quarantined value back into forecasts.")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
        .dsCard()
    }

    private func save(_ status: String) {
        saving = true
        Task {
            _ = await sec.review(eventId, status: status, note: note)
            await load()
            saving = false
        }
    }
}

// MARK: - Monitor · Quarantine

struct SecQuarantinePanel: View {
    let wide: Bool
    let open: (Int) -> Void
    @EnvironmentObject private var sec: SecurityStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        Picker("Scope", selection: $sec.quarantineScope) {
            Text("Operational").tag("operational")
            Text("Security Test Lab").tag("test")
            Text("All").tag("all")
        }
        .pickerStyle(.segmented)
        .controlSize(.large)
        .frame(maxWidth: 520)
        if let q = sec.quarantine.value {
            WarningBanner(tone: .info, title: "Quarantined values are kept as evidence and never used",
                          message: (q.note ?? "") + (q.releasePolicy == "NO_RELEASE" ? " Release policy: no value is released; the only path back is a new signed reading that passes every check, and every review decision is audited." : ""))
            if q.items.isEmpty {
                EmptyStateView(symbol: "checkmark.shield", title: "Quarantine is empty", message: "No reading was rejected in this scope.", tone: .healthy).dsCard()
            } else {
                Text(counted(q.total, "quarantined reading")).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 460 : 320), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                    ForEach(q.items) { item in
                        Button { if let e = item.layers.first?.eventId { open(e) } } label: { card(item) }
                            .buttonStyle(PressableCardStyle())
                    }
                }
            }
        } else {
            PanelState(loading: sec.quarantine.errorMessage == nil, error: sec.quarantine.errorMessage, title: "Quarantine unavailable",
                       retry: { Task { await sec.refreshQuarantine() } })
        }
    }

    private func card(_ i: SecQuarantineItem) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            FlowRow {
                SecPill(text: i.severity ?? "MEDIUM", tone: SecUI.tone(severity: i.severity))
                SecPill(text: "Status · \((i.investigation ?? "—").capitalized)", tone: SecUI.tone(investigation: i.investigation))
                if i.isTest { SecPill(text: "TEST\(i.demoRunId.map { " · run #\($0)" } ?? "")", tone: .neutral, symbol: "testtube.2") }
            }
            Text(i.source ?? i.deviceId ?? "Unknown source").font(.title3.weight(.semibold)).foregroundStyle(DS.Palette.ink)
            KeyValueRow(label: "Energy (as sent)", value: SecUI.kwh(i.energyKwh))
            SecTimeRows(recordedAt: i.recordedAt, measurementTime: i.measurementTime, timeBasis: i.timeBasis)
            KeyValueRow(label: "Action", value: i.actionTaken ?? "Quarantined")
            ForEach(i.checks) { c in
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(c.code) · \(c.check)").font(.footnote.monospaced().weight(.semibold)).foregroundStyle(DS.Palette.red)
                    Text(c.explanation).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            if i.layers.count > 1 {
                Text("One incident, \(i.layers.count) layers: " + i.layers.map { $0.channelLabel ?? SecText.channel($0.channel) }.joined(separator: " → "))
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.blue).fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .dsCard()
    }
}

// MARK: - Monitor · Analytics

struct SecAnalyticsPanel: View {
    let wide: Bool
    @EnvironmentObject private var sec: SecurityStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        HStack(spacing: DS.Spacing.m) {
            SecPeriodPicker(period: $sec.period)
            if true {
                Picker("Data", selection: $sec.analyticsScope) {
                    Text("Operational").tag("operational"); Text("Test Lab").tag("test")
                }
                .pickerStyle(.segmented)
                .controlSize(.large)
                .frame(maxWidth: 280)
            }
        }
        if sec.analyticsScope == "test" {
            WarningBanner(tone: .neutral, title: "Security Test Lab data", message: "These charts show TEST records from controlled lab runs, not operational activity.")
        }
        incidents
        activity
    }

    @ViewBuilder private var incidents: some View {
        if let a = sec.incidentAnalytics.value {
            let shown = a.series.filter { $0.total > 0 }
            ChartCard(title: "Security Incidents", subtitle: "\(a.total) in \(a.periodLabel.lowercased()) · per \(a.bin) · \(a.note ?? "")",
                      legend: shown.map { LegendItem(label: "\($0.label) (\($0.total))", color: SecUI.seriesColor($0.key)) }) { _ in
                if shown.isEmpty {
                    Text("No security incident in this period").font(DS.Typography.body).foregroundStyle(DS.Palette.inkTertiary)
                } else {
                    SecBinnedChart(bins: a.bins, series: shown, hourly: a.bin == "hour", yLabel: "Incidents")
                }
            }
            if wide {
                HStack(alignment: .top, spacing: DS.Spacing.m) { reasons(a).frame(maxWidth: .infinity); severity(a).frame(maxWidth: .infinity) }
            } else {
                reasons(a); severity(a)
            }
        } else {
            PanelState(loading: sec.incidentAnalytics.errorMessage == nil, error: sec.incidentAnalytics.errorMessage, title: "Incident analytics unavailable",
                       retry: { Task { await sec.refreshAnalytics() } })
        }
    }

    private func reasons(_ a: SecIncidentAnalytics) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Most frequent reasons", symbol: "tag")
            if a.reasonCodes.isEmpty {
                Text("No rejected or flagged reading in this period.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(a.reasonCodes.prefix(8)) { r in
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(r.code).font(.footnote.monospaced().weight(.semibold)).foregroundStyle(DS.Palette.ink)
                        Spacer()
                        Text("\(r.count)").font(.body.monospacedDigit().weight(.semibold))
                    }
                    if let e = r.explanation { Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
                }
                .dsInset()
            }
        }
        .dsCard()
    }

    private func severity(_ a: SecIncidentAnalytics) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("By severity", symbol: "exclamationmark.triangle")
            ForEach(a.severity) { s in KeyValueRow(label: s.severity.capitalized, value: "\(s.count)") }
            Divider()
            KeyValueRow(label: "Open investigations", value: "\(a.openInvestigations ?? 0)")
            KeyValueRow(label: "Advisory anomalies awaiting review", value: "\(a.advisoryOpen ?? 0)")
        }
        .dsCard()
    }

    @ViewBuilder private var activity: some View {
        if let a = sec.activityAnalytics.value {
            let shown = a.series.filter { $0.total > 0 }
            ChartCard(title: "Charging Data Security Activity",
                      subtitle: "\(SecUI.int(a.processedTotal)) readings processed · \(a.periodLabel.lowercased())" + (a.perHourAverage.map { String(format: " · %.1f per hour on average", $0) } ?? ""),
                      legend: shown.map { LegendItem(label: "\($0.label) (\(SecUI.int($0.total)))", color: SecUI.seriesColor($0.key)) }) { _ in
                if shown.isEmpty {
                    Text(a.note ?? "No signed readings in this period").font(DS.Typography.body).foregroundStyle(DS.Palette.inkTertiary)
                        .multilineTextAlignment(.center).padding()
                } else {
                    SecBinnedChart(bins: a.bins, series: shown, hourly: a.bin == "hour", yLabel: "Readings")
                }
            }
            if let n = a.note, !(a.series.allSatisfy { $0.total == 0 }) {
                Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            if !a.devices.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader("Per charger", subtitle: "Signed readings by device in this period", symbol: "ev.charger")
                    Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                        GridRow {
                            Text("Charger").fontWeight(.semibold); Text("Accepted").fontWeight(.semibold); Text("Flagged").fontWeight(.semibold)
                            Text("Rejected").fontWeight(.semibold); Text("Retries").fontWeight(.semibold); Text("Last seen").fontWeight(.semibold)
                        }
                        .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        ForEach(a.devices) { d in
                            GridRow {
                                Text(d.source ?? d.deviceId).font(.body.weight(.semibold))
                                Text("\(d.accepted)").monospacedDigit()
                                Text("\(d.flagged)").monospacedDigit().foregroundStyle(d.flagged > 0 ? DS.Palette.amber : DS.Palette.ink)
                                Text("\(d.rejected)").monospacedDigit().foregroundStyle(d.rejected > 0 ? DS.Palette.red : DS.Palette.ink)
                                Text("\(d.duplicates)").monospacedDigit()
                                Text(SecUI.time(d.lastSeen)).font(DS.Typography.meta)
                            }
                            .font(.body)
                        }
                    }
                }
                .dsCard()
            }
            if let m = a.mallReadings {
                VStack(alignment: .leading, spacing: 2) {
                    SectionHeader("Mall readings received (simulated hours)", symbol: "cart")
                    KeyValueRow(label: "Simulated hours received", value: "\(m.simulatedHoursReceived ?? 0)")
                    KeyValueRow(label: "Readings expected / stored", value: "\(m.readingsExpected ?? 0) / \(m.readingsStored ?? 0)")
                    KeyValueRow(label: "Missing (meter did not report)", value: "\(m.readingsMissing ?? 0)")
                    KeyValueRow(label: "Rejected at ingest", value: "\(m.readingsRejectedAtIngest ?? 0)")
                    if let n = m.note { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
                }
                .dsCard()
            }
        } else {
            PanelState(loading: sec.activityAnalytics.errorMessage == nil, error: sec.activityAnalytics.errorMessage, title: "Activity unavailable",
                       retry: { Task { await sec.refreshAnalytics() } })
        }
    }
}

/// Stacked bars per time bin with readable axis labels (footnote size, limited tick count).
struct SecBinnedChart: View {
    let bins: [String]
    let series: [SecSeries]
    let hourly: Bool
    let yLabel: String

    private struct Point: Identifiable {
        let id: String
        let date: Date
        let key: String
        let value: Int
    }

    private var points: [Point] {
        var out: [Point] = []
        for s in series {
            for (i, b) in bins.enumerated() where i < s.counts.count && s.counts[i] > 0 {
                if let d = SecUI.parse(b) { out.append(Point(id: s.key + b, date: d, key: s.key, value: s.counts[i])) }
            }
        }
        return out
    }

    var body: some View {
        Chart(points) { p in
            BarMark(x: .value("Time", p.date), y: .value(yLabel, p.value))
                .foregroundStyle(SecUI.seriesColor(p.key))
        }
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: hourly ? 6 : 7)) { _ in
                AxisGridLine()
                AxisValueLabel(format: hourly ? Date.FormatStyle().hour() : Date.FormatStyle().day().month(.abbreviated), centered: false)
                    .font(.footnote)
            }
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                AxisGridLine()
                AxisValueLabel().font(.footnote)
            }
        }
        .chartYAxisLabel(yLabel)
        .frame(minHeight: 240)
    }
}
