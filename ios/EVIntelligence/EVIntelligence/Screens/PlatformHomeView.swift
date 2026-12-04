import SwiftUI

/// v21.0 — the 60-second Executive Home, identical in all five workspaces.
///
/// Order: mode statement → executive summary → 4–5 KPIs → Decision Center (what · why · do · evidence) → critical alerts →
/// "Since your last visit" → one chart (recorded, forecast and simulated series kept visually distinct).
/// Every value is from /api/v1/platform/home for the chosen mode; nothing is calculated on the device.
struct PlatformHomeView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        ModuleScaffold(title: "Executive overview", subtitle: "What happened, what to expect and what to do — in about a minute", content: { wide in
            if app.isKU { CampusLoggerLink() }
            LoadView(state: platform.home, title: "Home unavailable", retry: { Task { await platform.refreshHome() } }) { h in
                ExecutiveSummaryCard(home: h)
                if !h.kpis.isEmpty {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 200 : 160), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                        ForEach(h.kpis) { k in ExecutiveKPI(kpi: k) }
                    }
                }
                if let o = h.operations { ActiveSessionsPreview(preview: o) }
                if wide {
                    HStack(alignment: .top, spacing: DS.Spacing.l) {
                        HomeDecisionCard(home: h)
                            .frame(maxWidth: .infinity)
                        VStack(spacing: DS.Spacing.l) {
                            CriticalAlertsCard(alerts: h.alerts)
                            SinceLastVisitCard(since: h.sinceLastVisit)
                        }
                        .frame(maxWidth: .infinity)
                    }
                } else {
                    HomeDecisionCard(home: h)
                    CriticalAlertsCard(alerts: h.alerts)
                    SinceLastVisitCard(since: h.sinceLastVisit)
                }
                if let c = h.chart {
                    PlatExecutiveChart(chart: c)
                } else if platform.mode == .replay {
                    EmptyStateView(symbol: "play.circle", title: "No replay running",
                                   message: "Start a historical replay in Activity. Values are revealed only as the replay clock passes them.",
                                   actionTitle: "Open Activity", action: { app.selectedTab = .activity })
                        .dsCard()
                } else if platform.mode == .securityTest {
                    EmptyStateView(symbol: "testtube.2", title: "Security test results are isolated",
                                   message: "Open the Security Test Lab to run scenarios. No historical record is modified.",
                                   actionTitle: "Open Security Test Lab", action: { app.selectedTab = .securityLab })
                        .dsCard()
                }
                if let g = h.generatedAt {
                    Text("Generated \(PlatDate.local(g)) · \(h.asOfLabel ?? h.modeLabel)")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
        }, onRefresh: { await platform.refreshHome(recordVisit: false) }, liveSnapshot: platform.home.value?.operations)
        .task { if platform.home.value == nil { await platform.refreshHome() } }
    }
}

private struct ExecutiveSummaryCard: View {
    let home: PlatHome

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .firstTextBaseline) {
                Eyebrow(text: "Executive summary")
                Spacer()
                if let a = home.asOfLabel { StatusBadge(text: a, tone: .neutral, symbol: "calendar") }
            }
            ForEach(Array(home.summary.enumerated()), id: \.offset) { i, line in
                HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                    Text("\(i + 1)").font(.caption.weight(.bold)).foregroundStyle(DS.Palette.teal).frame(width: 16)
                    Text(line).font(i == 0 ? .title3.weight(.semibold) : DS.Typography.body)
                        .foregroundStyle(i == 0 ? DS.Palette.ink : DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            if home.summary.isEmpty {
                Text(home.modeText).font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsHero()
    }
}

private struct ExecutiveKPI: View {
    let kpi: PlatKPI
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Text(kpi.label).font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary).lineLimit(2)
            // A tile in a currency is money: "¥474.20" as on Activity and Finance, not "474.2 CNY".
            if let v = kpi.value, let u = kpi.unit, PlatformCurrency.isCode(u) {
                ValueWithUnit(value: PlatformCurrency.money(v, u), unit: nil, font: DS.Typography.kpi)
            } else {
                ValueWithUnit(value: kpi.value.map { v in kpi.digits.map { PlatJSON.formatFixed(v, digits: $0) } ?? PlatJSON.format(v) } ?? "Unavailable",
                              unit: kpi.value == nil ? nil : kpi.unit,
                              font: DS.Typography.kpi)
            }
            if platform.showsLabel(kpi.evidence), let e = kpi.evidence { EvidenceLabel(text: e) }
            if let n = kpi.note { Text(n).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            if let b = kpi.basis { Text(b).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).lineLimit(2) }
        }
        .dsCard()
        .accessibilityElement(children: .combine)
    }
}

/// What · why · do · evidence. MONITOR and ABSTAIN are first-class outcomes (shown, never hidden).
struct DecisionCenterCard: View {
    let decision: PlatDecision
    var eyebrow = "Decision Center"
    @EnvironmentObject private var platform: PlatformStore

    private var tone: StatusTone {
        switch decision.action.uppercased() {
        case "INVEST", "EXPAND": return .healthy
        case "ABSTAIN": return .warning
        case "MONITOR": return .info
        default: return .neutral
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .center, spacing: DS.Spacing.s) {
                Eyebrow(text: eyebrow)
                Spacer()
                if platform.showsLabel(decision.label), let l = decision.label { EvidenceLabel(text: l) }
            }
            HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                StatusBadge(text: decision.action, tone: tone, symbol: tone.symbol)
                Text(decision.title).font(.headline).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            }
            row("What", decision.what, "eye")
            row("Why", decision.why, "questionmark.circle")
            row("Do", decision.do, "checkmark.circle")
            if let ev = decision.evidence, !ev.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Evidence").font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
                    BulletList(items: ev)
                }
            }
            if let s = decision.safeguards, !s.isEmpty {
                Label(s, systemImage: "shield.lefthalf.filled")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    .dsInset(.info)
            }
        }
        .dsCard()
    }

    @ViewBuilder private func row(_ title: String, _ text: String?, _ symbol: String) -> some View {
        if let text, !text.isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                Label(title, systemImage: symbol).font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.teal)
                    .frame(width: 74, alignment: .leading)
                Text(text).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// v21.5 Home Decision Center: the most important recommendations (the same items as in Decisions), the operational status and
/// the investment decision (MONITOR / ABSTAIN), each one tap away from its full analysis.
struct HomeDecisionCard: View {
    let home: PlatHome
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        let d = home.decision
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                Eyebrow(text: "Decision Center")
                Spacer()
                Button { app.selectedTab = .decisions } label: { Label("Open Decisions", systemImage: "arrow.triangle.branch") }
                    .font(DS.Typography.meta.weight(.semibold))
            }
            HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                StatusBadge(text: d.action, tone: .info, symbol: StatusTone.info.symbol)
                Text(d.title).font(.headline).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            }
            if let w = d.what { Text(w).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            if let recs = home.recommendations, !recs.isEmpty {
                Text("Top recommendations").font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
                ForEach(recs) { r in
                    Button { platform.openInDecisions(r, from: .home, app: app) } label: {
                        HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                            StatusBadge(text: r.priority, tone: RecStyle.tone(r.priority))
                            VStack(alignment: .leading, spacing: 2) {
                                Text(r.title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                                    .multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                                Text("\(r.moduleTitle) · \(r.action)").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                                    .multilineTextAlignment(.leading).lineLimit(2)
                            }
                            Spacer(minLength: 0)
                            Image(systemName: "chevron.right").font(.caption2.weight(.bold)).foregroundStyle(DS.Palette.inkTertiary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            } else {
                Label("No action needed — no recommendation's evidence threshold is met.", systemImage: "checkmark.circle")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let inv = home.investment {
                Label("Investment: \(inv.action) — \(inv.title)", systemImage: "shield.lefthalf.filled")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    .dsInset(inv.action == "ABSTAIN" ? .warning : .info)
            }
        }
        .dsCard()
    }
}

struct CriticalAlertsCard: View {
    let alerts: [PlatAlert]
    @EnvironmentObject private var app: AppState

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                Eyebrow(text: "Critical alerts")
                Spacer()
                Button("All alerts") { app.selectedTab = .alerts }.font(DS.Typography.meta.weight(.semibold))
            }
            if alerts.isEmpty {
                Label("No alerts for this mode.", systemImage: "checkmark.circle").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(alerts.prefix(4)) { a in PlatAlertRow(alert: a) }
        }
        .dsCard()
    }
}

struct PlatAlertRow: View {
    let alert: PlatAlert
    @EnvironmentObject private var platform: PlatformStore

    var tone: StatusTone {
        switch alert.severity.uppercased() {
        case "CRITICAL": return .critical
        case "WARNING": return .warning
        default: return .info
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: tone.symbol).foregroundStyle(tone.color).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(alert.title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                if let d = alert.detail { Text(d).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
                if let next = alert.suggestedAction {
                    Text("Recommended action: \(next)").font(.caption.weight(.medium))
                        .foregroundStyle(DS.Palette.teal).fixedSize(horizontal: false, vertical: true)
                }
                HStack(spacing: DS.Spacing.xs) {
                    StatusBadge(text: alert.severity, tone: tone)
                    StatusBadge(text: alert.category.replacingOccurrences(of: "_", with: " "), tone: .neutral)
                    if platform.showsLabel(alert.label), let l = alert.label { EvidenceLabel(text: l) }
                }
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// Changes recorded for this workspace since the signed-in account's previous visit (stored per account and workspace on
/// the server).
struct SinceLastVisitCard: View {
    let since: PlatSinceVisit?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                Eyebrow(text: "Since your last visit")
                Spacer()
                if let s = since {
                    Text(s.firstVisit ? "First visit" : "Previous visit \(PlatDate.local(s.previousVisitAt))")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            if let s = since, !s.changes.isEmpty {
                ForEach(s.changes.prefix(5)) { c in
                    HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                        Text(c.kind.replacingOccurrences(of: "_", with: " ")).font(DS.Typography.micro)
                            .foregroundStyle(DS.Palette.teal).frame(width: 118, alignment: .leading)
                        Text(c.summary).font(.caption).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                    }
                }
                if s.changes.count > 5 {
                    Text("+ \(s.changes.count - 5) more").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            } else {
                Text("No changes since your previous visit.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }
}

/// v21.1 — compact Active Sessions strip on Home (one chip per charger; tap to open Activity). Same card style as the rest of Home.
struct ActiveSessionsPreview: View {
    let preview: PlatOpsPreview
    @EnvironmentObject private var app: AppState

    var body: some View {
        Button { app.selectedTab = .activity } label: {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    Eyebrow(text: "Active sessions")
                    Spacer()
                    Text("\(preview.counts.charging) charging · \(preview.counts.available) available")
                        .font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Image(systemName: "chevron.right").font(.caption2.weight(.bold)).foregroundStyle(DS.Palette.inkTertiary)
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: DS.Spacing.xs, alignment: .top)], spacing: DS.Spacing.xs) {
                    ForEach(preview.chargers) { c in ChargerChip(charger: c) }
                }
            }
            .dsCard()
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Active sessions: \(preview.counts.charging) of \(preview.counts.chargers) chargers charging. Opens Activity.")
    }
}

private struct ChargerChip: View {
    let charger: PlatOpsChargerBrief

    var body: some View {
        let charging = charger.status == "CHARGING"
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 4) {
                Circle().fill(charging ? DS.Palette.teal : DS.Palette.gray.opacity(0.5)).frame(width: 7, height: 7)
                Text(charger.chargerId).font(.caption.weight(.semibold).monospacedDigit()).lineLimit(1).minimumScaleFactor(0.7)
            }
            ProgressView(value: charging ? (charger.progress ?? 0) : 0).tint(DS.Palette.teal)
            Text(charging ? "\(PlatJSON.formatFixed(charger.energyKwh ?? 0, digits: 2)) kWh" : "Available")
                .font(.caption2).foregroundStyle(charging ? DS.Palette.ink : DS.Palette.inkTertiary)
        }
        .padding(DS.Spacing.xs)
        .background(charging ? DS.Palette.tealSoft : DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}
