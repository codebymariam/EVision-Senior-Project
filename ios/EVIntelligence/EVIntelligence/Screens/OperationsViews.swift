import Charts
import SwiftUI

// v21.1 — Virtual Operations content for the EXISTING Activity, Finance and Forecasting screens. Same cards, typography and
// colours as v21.0; every value is read from the backend's virtual operating state (/api/v1/platform/operations, …/finance,
// …/forecast with mode=operations), which advances on the server — nothing is animated on the device.

private func money(_ v: Double?, _ cur: String) -> String {
    PlatformCurrency.money(v, cur)
}

private func minutesText(_ m: Double?) -> String {
    guard let m else { return "—" }
    let mins = Int(m.rounded())
    return mins >= 60 ? "\(mins / 60) h \(String(format: "%02d", mins % 60)) min" : "\(mins) min"
}

// MARK: - Activity

struct OpsActivityPanel: View {
    let wide: Bool
    @EnvironmentObject private var platform: PlatformStore
    @State private var detail: ChargerSelection?

    var body: some View {
        LoadView(state: platform.ops, title: "Virtual operations unavailable", retry: { Task { await platform.refreshOps() } }) { o in
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 180 : 150), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                MetricTile(label: "Active Sessions", value: "\(o.counts.charging)", caption: "of \(o.counts.chargers) chargers").dsCard()
                MetricTile(label: "Available Chargers", value: "\(o.counts.available)", tone: o.counts.available == 0 ? .warning : nil).dsCard()
                MetricTile(label: "Energy Delivered", value: PlatJSON.formatFixed(o.today.energyKwh ?? 0, digits: 1), unit: "kWh", caption: "today").dsCard()
                MetricTile(label: "Charging Revenue", value: money((o.today.revenueCompleted ?? 0) + (o.today.revenueAccruing ?? 0), o.currency),
                           caption: "completed + accruing").dsCard()
                MetricTile(label: "Sessions Completed", value: "\(o.today.sessionsCompleted)",
                           caption: o.today.notServed > 0 ? "\(counted(o.today.notServed, "arrival")) not served" : "today",
                           tone: o.today.notServed > 0 ? .warning : nil).dsCard()
            }
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack {
                    SectionHeader("Chargers", subtitle: "Virtual time \(PlatDate.text(o.clock, style: "EEE d MMM, HH:mm")) · tap a charger for its detail", symbol: "ev.charger")
                    Spacer()
                    OpsControls(o: o)
                        .frame(maxWidth: 420)
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 250 : 220), spacing: DS.Spacing.s, alignment: .top)],
                          alignment: .leading, spacing: DS.Spacing.s) {
                    ForEach(o.chargers) { c in
                        Button { detail = ChargerSelection(id: c.chargerId) } label: { ChargerCard(charger: c, currency: o.currency) }
                            .buttonStyle(.plain)
                            .accessibilityHint("Opens the charger detail")
                    }
                }
            }
            .dsCard()
            RecentSessionsTable(title: "Recently completed sessions", sessions: o.recentCompleted, currency: o.currency)
        }
        .task { if platform.ops.value == nil { await platform.refreshOps() } }
        .sheet(item: $detail) { d in OpsChargerDetailSheet(chargerId: d.id) }
    }
}

private struct ChargerCard: View {
    let charger: PlatOpsCharger
    let currency: String

    var body: some View {
        let charging = charger.status == "CHARGING"
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: DS.Spacing.xs) {
                Circle().fill(charging ? DS.Palette.teal : DS.Palette.gray.opacity(0.5)).frame(width: 9, height: 9)
                Text(charger.label).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink).lineLimit(1)
                Spacer()
                StatusBadge(text: charging ? "CHARGING" : "AVAILABLE", tone: charging ? .healthy : .neutral)
            }
            if let s = charger.session, charging {
                ProgressView(value: s.progress ?? 0).tint(DS.Palette.teal)
                HStack {
                    Text(s.sessionId).font(.caption.monospaced()).foregroundStyle(DS.Palette.inkSecondary)
                    Spacer()
                    Text("\(Int(((s.progress ?? 0) * 100).rounded())) %").font(.caption.monospacedDigit())
                }
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.s, verticalSpacing: 2) {
                    GridRow { Text("Started").foregroundStyle(DS.Palette.inkTertiary); Text(PlatDate.text(s.startAt, style: "HH:mm")) }
                    GridRow { Text("Elapsed").foregroundStyle(DS.Palette.inkTertiary); Text(minutesText(s.elapsedMinutes)) }
                    GridRow { Text("Energy").foregroundStyle(DS.Palette.inkTertiary); Text("\(PlatJSON.formatFixed(s.energyKwh ?? 0, digits: 2)) kWh") }
                    GridRow { Text("Charge").foregroundStyle(DS.Palette.inkTertiary); Text(s.charge.map { money($0, currency) } ?? "No tariff") }
                    GridRow { Text("Expected end").foregroundStyle(DS.Palette.inkTertiary); Text(PlatDate.text(s.expectedEndAt, style: "HH:mm")) }
                }
                .font(.caption)
            } else {
                Text(charger.availableSince.map { "Available since \(PlatDate.text($0, style: "HH:mm"))" } ?? "Available")
                    .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                if charger.lastSessionEndedAbnormally == true {
                    Text("Last session ended abnormally (\(charger.lastEndCause ?? "unspecified"))")
                        .font(.caption2).foregroundStyle(DS.Palette.amber).fixedSize(horizontal: false, vertical: true)
                }
            }
            if let kw = charger.ratingKw {
                Text("Listed \(PlatJSON.format(kw)) kW").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
            }
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(charging ? DS.Palette.tealSoft.opacity(0.6) : DS.Palette.surfaceMuted,
                    in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .accessibilityElement(children: .combine)
    }
}

struct RecentSessionsTable: View {
    let title: String
    let sessions: [PlatOpsSession]
    let currency: String

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader(title, symbol: "list.bullet.rectangle")
            if sessions.isEmpty {
                Text("No completed sessions yet.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                        GridRow {
                            ForEach(["Session", "Charger", "Start", "End", "Duration", "Energy", "Charge", "How it ended"], id: \.self) { h in
                                Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                            }
                        }
                        Divider()
                        ForEach(sessions) { s in
                            GridRow {
                                Text(s.sessionId).font(.caption.monospaced())
                                Text(s.chargerId ?? "—").font(.caption)
                                Text(PlatDate.text(s.startAt, style: "d MMM HH:mm")).font(.caption)
                                Text(PlatDate.text(s.completedAt, style: "HH:mm")).font(.caption)
                                Text(minutesText(s.durationMinutes)).font(.caption.monospacedDigit())
                                Text("\(PlatJSON.formatFixed(s.energyKwh ?? 0, digits: 2)) kWh").font(.caption.monospacedDigit())
                                Text(s.charge.map { money($0, currency) } ?? "—").font(.caption.monospacedDigit())
                                Text(s.endedAbnormally == true ? (s.endCause ?? "abnormal") : "normal").font(.caption)
                                    .foregroundStyle(s.endedAbnormally == true ? DS.Palette.amber : DS.Palette.inkSecondary)
                            }
                        }
                    }
                }
            }
        }
        .dsCard()
    }
}

// MARK: - Finance

struct OpsFinancePanel: View {
    let wide: Bool
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        Picker("Period", selection: $platform.opsFinancePeriod) {
            Text("Today").tag("day")
            Text("Last 7 days").tag("week")
            Text("Last 30 days").tag("month")
        }
        .pickerStyle(.segmented)
        .frame(maxWidth: 420)
        .onChange(of: platform.opsFinancePeriod) { _, _ in Task { await platform.refreshOpsFinance() } }
        LoadView(state: platform.opsFinance, title: "Finance unavailable", retry: { Task { await platform.refreshOpsFinance() } }) { f in
            let s = f.summary
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 180 : 150), spacing: DS.Spacing.m, alignment: .top)], spacing: DS.Spacing.m) {
                MetricTile(label: "Charging Revenue", value: money(s.chargingRevenue, f.currency),
                           caption: s.revenueInProgress.map { "+ \(money($0, f.currency)) accruing" }).dsCard()
                MetricTile(label: "Energy Delivered", value: PlatJSON.formatFixed(s.energyKwh ?? 0, digits: 1), unit: "kWh", caption: "\(s.sessions) sessions").dsCard()
                MetricTile(label: f.electricityCostNote?.hasPrefix("Source Tariff Estimate") == true
                           ? "Electricity Cost (est.)" : "Electricity Cost",
                           value: s.electricityCost.map { money($0, f.currency) } ?? "Not configured",
                           caption: s.electricityCost == nil ? "set it below" :
                           (f.electricityCostNote?.hasPrefix("Source Tariff Estimate") == true ? "Imported TOU reference" : "Operator assumption")).dsCard()
                MetricTile(label: "Net Operating Contribution", value: s.netOperatingContribution.map { money($0, f.currency) } ?? "—",
                           caption: "revenue − electricity cost",
                           tone: (s.netOperatingContribution ?? 0) < 0 ? .critical : nil).dsCard()
                MetricTile(label: "Service Charges", value: money(s.serviceCharges, f.currency)).dsCard()
                MetricTile(label: "Revenue per Session", value: money(s.revenuePerSession, f.currency),
                           caption: s.revenuePerKwh.map { PlatformCurrency.rate($0, f.currency) }).dsCard()
            }
            Text(f.pricing).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            if let n = f.electricityCostNote { Text(n).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            FinanceTrendChart(f: f)
            if wide {
                HStack(alignment: .top, spacing: DS.Spacing.l) {
                    byCharger(f).frame(maxWidth: .infinity)
                    VStack(spacing: DS.Spacing.l) { tariffEffects(f); freePaid(f) }.frame(maxWidth: .infinity)
                }
            } else {
                byCharger(f)
                tariffEffects(f)
                freePaid(f)
            }
            RecentSessionsTable(title: "Session charges", sessions: f.sessions, currency: f.currency)

        }
    }

    private func byCharger(_ f: PlatOpsFinance) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Revenue by charger", symbol: "ev.charger")
            Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                GridRow {
                    ForEach(["Charger", "Sessions", "Energy", "Revenue", "Per session"], id: \.self) { h in
                        Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                    }
                }
                Divider()
                ForEach(f.byCharger) { c in
                    GridRow {
                        Text(c.chargerId).font(.caption.weight(.semibold))
                        Text("\(c.sessions)").font(.caption.monospacedDigit())
                        Text("\(PlatJSON.formatFixed(c.energyKwh ?? 0, digits: 1)) kWh").font(.caption.monospacedDigit())
                        Text(money(c.revenue, f.currency)).font(.caption.monospacedDigit())
                        Text(money(c.revenuePerSession, f.currency)).font(.caption.monospacedDigit())
                    }
                }
            }
        }
        .dsCard()
    }

    private func tariffEffects(_ f: PlatOpsFinance) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Tariff effects", subtitle: "Each session is priced with the tariff active when it started", symbol: "tag")
            ForEach(Array(f.byTariff.enumerated()), id: \.offset) { _, t in
                HStack(alignment: .firstTextBaseline) {
                    Text(t.description ?? t.basis ?? "—").font(.caption).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Text("\(t.sessions) · \(money(t.revenue, f.currency)) · \(PlatformCurrency.rate(t.averagePricePerKwh, f.currency))")
                        .font(.caption.monospacedDigit())
                }
            }
            if f.byTariff.isEmpty { Text("No completed sessions in this period.").font(.caption).foregroundStyle(DS.Palette.inkSecondary) }
        }
        .dsCard()
    }

    private func freePaid(_ f: PlatOpsFinance) -> some View {
        let fp = f.freeVsPaid
        return VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Free versus paid charging", symbol: "gift")
            ShareBar(segments: [
                ShareSegment(id: "paid", label: "Paid", count: fp.paidSessions, color: DS.Palette.teal),
                ShareSegment(id: "free", label: "Free", count: fp.freeSessions, color: DS.Palette.cyan),
                ShareSegment(id: "zero", label: "No energy", count: fp.noEnergySessions ?? 0, color: DS.Palette.amber),
                ShareSegment(id: "none", label: "No tariff", count: fp.unpricedSessions, color: DS.Palette.gray),
            ])
            Text("Paid \(fp.paidSessions) (\(PlatJSON.format(fp.paidEnergyKwh ?? 0)) kWh) · Free \(fp.freeSessions) (\(PlatJSON.format(fp.freeEnergyKwh ?? 0)) kWh)"
                 + ((fp.noEnergySessions ?? 0) > 0 ? " · \(fp.noEnergySessions ?? 0) delivered no energy (not counted as free)" : ""))
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
        }
        .dsCard()
    }
}

private struct FinanceTrendChart: View {
    let f: PlatOpsFinance

    private struct P: Identifiable { let id: Int; let date: Date; let revenue: Double; let cost: Double? }

    var body: some View {
        let pts = f.trend.enumerated().compactMap { i, t -> P? in
            guard let d = PlatDate.chartDate(t.period) else { return nil }
            return P(id: i, date: d, revenue: t.revenue ?? 0, cost: t.electricityCost)
        }
        var legend = [LegendItem(label: "Charging revenue", color: DS.Palette.teal)]
        if pts.contains(where: { $0.cost != nil }) { legend.append(LegendItem(label: "Electricity cost", color: DS.Palette.amber)) }
        return ChartCard(title: f.period == "day" ? "Revenue by hour" : "Revenue by day",
                         subtitle: f.period == "day" ? "Completed sessions; the last bar is the hour in progress"
                                                     : "Completed sessions in the last \(f.period == "week" ? 7 : 30) × 24 h: the first bar is part of a day, the last is today so far",
                         badge: "\(PlatformCurrency.symbol(f.currency)) · \(f.currency)", badgeTone: .info, legend: legend) { _ in
            Chart {
                ForEach(pts) { p in
                    BarMark(x: .value("Period", p.date, unit: f.period == "day" ? .hour : .day), y: .value("Revenue", p.revenue))
                        .foregroundStyle(DS.Palette.teal)
                    if let c = p.cost {
                        // Same time unit as the bars, so each cost point sits over its own hour's (or day's) bar.
                        LineMark(x: .value("Period", p.date, unit: f.period == "day" ? .hour : .day), y: .value("Cost", c),
                                 series: .value("Series", "Cost"))
                            .foregroundStyle(DS.Palette.amber)
                    }
                }
            }
        }
    }
}

// MARK: - Forecasting

struct OpsForecastPanel: View {
    @State private var connected = false
    var chargerId: String? = nil
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        LoadView(state: chargerId == nil ? platform.opsForecast : platform.opsChargerForecast,
                 title: "Forecast unavailable", retry: { Task { await reload() } }) { f in
            let chart = PlatChart(period: "HOUR", unit: "kWh",
                                  actual: f.history.filter { $0.partial != true }.map { PlatPoint(periodStart: $0.periodStart, value: $0.value) },
                                  actualLabel: "Energy delivered",
                                  forecast: f.forecasts.map { PlatForecastPoint(target: $0.target, horizon: $0.horizon, p50: $0.p50, p10: $0.p10, p90: $0.p90,
                                                                                baseline: nil, label: "FORECAST", interval: nil, origin: $0.origin) },
                                  forecastLabel: "Forecast", simulated: nil, simulatedLabel: nil,
                                  note: "Completed virtual hours (last 48 h). +1 h (the hour in progress), +6 h and +24 h are separate target-hour forecasts; the dashed line and band only link them.")
            HStack(spacing: 4) {
                Button { connected = false } label: {
                    Text("Default").frame(maxWidth: .infinity).padding(.vertical, 7)
                        .background(connected ? Color.clear : DS.Palette.blue.opacity(0.25), in: RoundedRectangle(cornerRadius: 8))
                }.accessibilityLabel("Default forecast view").accessibilityAddTraits(connected ? [] : .isSelected)
                Button { connected = true } label: {
                    Text("Connected").frame(maxWidth: .infinity).padding(.vertical, 7)
                        .background(connected ? DS.Palette.blue.opacity(0.25) : Color.clear, in: RoundedRectangle(cornerRadius: 8))
                }.accessibilityLabel("Connected forecast view").accessibilityAddTraits(connected ? .isSelected : [])
            }.buttonStyle(.plain).font(.callout.weight(.semibold))
                .padding(4).background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
            PlatExecutiveChart(chart: chart, connected: connected)
            if connected {
                Text("Dashed segments join the same +1h, +6h and +24h targets. Intermediate values are visual connections.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader(chargerId.map { "Post \($0) forecast" } ?? "Forecast Demand",
                              subtitle: "Issued \(PlatDate.text(f.origin, style: "d MMM HH:mm")) · \(f.unit)", symbol: "target")
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                    GridRow {
                        ForEach(["Horizon", "Target hour", "P50", "P10–P90"], id: \.self) { h in
                            Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(f.forecasts, id: \.self) { p in
                        GridRow {
                            Text("+\(p.horizon) h").font(.caption.monospacedDigit())
                            Text(PlatDate.text(p.target, style: "EEE HH:mm")).font(.caption)
                            Text("\(PlatJSON.formatFixed(p.p50 ?? 0, digits: 1)) kWh").font(.caption.monospacedDigit().weight(.semibold))
                            Text("\(PlatJSON.formatFixed(p.p10 ?? 0, digits: 1))–\(PlatJSON.formatFixed(p.p90 ?? 0, digits: 1))").font(.caption.monospacedDigit())
                        }
                    }
                }
                if let r = f.levelRatio {
                    let pct = Int(((r - 1) * 100).rounded())
                    Text(pct == 0 ? "Recent demand level: in line with normal for these hours."
                                  : "Recent demand level: \(abs(pct))% \(pct > 0 ? "above" : "below") normal for these hours.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            .dsCard()
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Forecast versus outcome", subtitle: "Updated as each target hour completes", symbol: "checkmark.seal")
                if f.evaluation.isEmpty {
                    Text(chargerId == nil ? "Outcomes appear after the first target hours have passed." :
                         "Per-charger forecast is a virtual-site profile estimate; site-wide evaluation does not validate individual chargers.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                        GridRow {
                            ForEach(["Horizon", "Scored", "MAE (kWh)", "WAPE", "Bias (kWh)", "P10–P90 coverage"], id: \.self) { h in
                                Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                            }
                        }
                        Divider()
                        ForEach(f.evaluation, id: \.self) { e in
                            GridRow {
                                Text("+\(e.horizon) h").font(.caption.monospacedDigit())
                                Text("\(e.origins)").font(.caption.monospacedDigit())
                                Text(e.mae.map { PlatJSON.formatFixed($0, digits: 2) } ?? "—").font(.caption.monospacedDigit())
                                Text(Fmt.percent(e.wape)).font(.caption.monospacedDigit())
                                // actual − forecast, signed as on the KU and forecast-history screens: "−2.98", "+1.20"
                                Text(e.bias.map { ($0 < 0 ? "−" : "+") + PlatJSON.formatFixed(abs($0), digits: 2) } ?? "—").font(.caption.monospacedDigit())
                                Text(Fmt.percent(e.p10P90Coverage)).font(.caption.monospacedDigit())
                            }
                        }
                    }
                }
                BulletList(items: f.explanation)
            }
            .dsCard()
        }
        .task(id: chargerId) { await reload() }
    }

    private func reload() async {
        if let chargerId { await platform.refreshSelectedChargerForecast(chargerId) }
        else { await platform.refreshOpsForecast() }
    }
}
