import Charts
import SwiftUI

// MARK: - v19.2 virtual site: observed demand vs forecasts, revisions and accuracy over time (SIMULATED data)
// Every value is "kWh in the hour ENDING at t" (shown in Asia/Dubai time). Missing hours are drawn as gaps with an
// amber marker — never as zero and never bridged by a line. +1/+6/+24 h stay separate target hours.

private let fhZone = TimeDisplay.simulatorZone

// MARK: Freshness strip (last reading, last forecast update, stale / missing indicators)

struct FHFreshnessStrip: View {
    let history: SiteForecastHistory

    var body: some View {
        let f = history.freshness
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: DS.Spacing.xs) {
                SimulatedSiteBadge()
                if let f {
                    StatusBadge(text: f.stale ? "STALE" : "UP TO DATE", tone: f.stale ? .warning : .healthy,
                                symbol: f.stale ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                }
                if let n = history.missingCount, n > 0 {
                    StatusBadge(text: "\(n) MISSING HOUR\(n == 1 ? "" : "S")", tone: .warning, symbol: "questionmark.square.dashed")
                }
                Spacer(minLength: 0)
            }
            if let f {
                Text("Last reading: hour ending \(TimeDisplay.format(f.lastReadingT, zone: fhZone, style: .dayTime)) (site clock) · received \(TimeDisplay.relative(f.lastReadingReceivedAt))")
                    .font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                Text(f.forecastMatchesLatestReading
                     ? "Forecasts updated after that reading · issued \(TimeDisplay.relative(f.lastForecastIssuedAt))"
                     : "Forecast not yet updated for the newest reading (last update after the \(TimeDisplay.format(f.lastForecastOrigin, zone: fhZone, style: .time)) reading)")
                    .font(.caption.monospacedDigit()).foregroundStyle(f.forecastMatchesLatestReading ? DS.Palette.inkSecondary : DS.Palette.amber)
                ForEach(f.staleReasons, id: \.self) { Text($0).font(.caption).foregroundStyle(DS.Palette.amber) }
            }
        }
    }
}

// MARK: Legend

private struct FHLegendItem: View {
    let color: Color
    let label: String
    var dashed = false
    var dot = false
    var band = false

    var body: some View {
        HStack(spacing: 4) {
            if band {
                RoundedRectangle(cornerRadius: 2).fill(color.opacity(0.18)).frame(width: 16, height: 10)
            } else if dot {
                Circle().fill(color).frame(width: 8, height: 8)
            } else if dashed {
                HStack(spacing: 2) { ForEach(0..<3, id: \.self) { _ in Rectangle().fill(color).frame(width: 4, height: 2) } }
                    .frame(width: 16)
            } else {
                Rectangle().fill(color).frame(width: 16, height: 2.5)
            }
            Text(label).font(.caption2).foregroundStyle(DS.Palette.inkSecondary)
        }
    }
}

struct FHLegend: View {
    let horizon: Int
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) { items }
            VStack(alignment: .leading, spacing: 4) { items }
        }
    }

    @ViewBuilder private var items: some View {
        FHLegendItem(color: DS.Palette.teal, label: "Actual (simulated)")
        FHLegendItem(color: DS.Palette.blue, label: "Earlier +\(horizon) h forecast (P50)", dashed: true)
        FHLegendItem(color: DS.Palette.blue, label: "80 % range", band: true)
        FHLegendItem(color: DS.Palette.blue, label: "Updated forecast", dot: true)
        FHLegendItem(color: DS.Palette.red, label: "Actual outside range", dot: true)
        FHLegendItem(color: DS.Palette.amber, label: "Missing hour", band: true)
    }
}

// MARK: Main chart card (Live)

struct SiteForecastHistoryCard: View {
    @EnvironmentObject private var site: SiteStore
    var compact = false
    var onExplain: ((Int) -> Void)? = nil
    @State private var selected: Date?

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Demand: actual vs forecast",
                          subtitle: "kWh in each hour · forecasts issued \(site.historyHorizon) h ahead · times in UAE time",
                          symbol: "chart.xyaxis.line")
            controls
            switch site.history {
            case .loaded(let h) where h.available:
                FHFreshnessStrip(history: h)
                chart(h)
                FHLegend(horizon: site.historyHorizon)
                inspector(h)
                accuracyLine(h)
                notes(h)
            case .loaded(let h):
                EmptyStateView(symbol: "chart.xyaxis.line", title: "No readings yet", message: h.reason ?? "")
            case .failed(let m):
                WarningBanner(tone: .critical, title: "Forecast history unavailable", message: m)
            default:
                LoadingCard(message: "Loading readings and forecasts…").task { await site.refreshHistory() }
            }
        }
        .dsCard()
    }

    private var controls: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: DS.Spacing.s) { windowPicker; horizonPicker; explainButton }
            VStack(alignment: .leading, spacing: DS.Spacing.xs) { HStack { windowPicker; explainButton }; horizonPicker }
        }
    }

    private var windowPicker: some View {
        Picker("Time window", selection: $site.historyWindow) {
            Text("24 h").tag("24h")
            Text("7 days").tag("7d")
            Text("30 days").tag("30d")
        }
        .pickerStyle(.segmented)
        .frame(maxWidth: 260)
        .accessibilityLabel("Time window")
    }

    private var horizonPicker: some View {
        Picker("Forecast horizon", selection: $site.historyHorizon) {
            Text("+1 h").tag(1)
            Text("+6 h").tag(6)
            Text("+24 h").tag(24)
        }
        .pickerStyle(.segmented)
        .frame(maxWidth: 220)
        .accessibilityLabel("Forecast horizon shown")
    }

    @ViewBuilder private var explainButton: some View {
        if let onExplain {
            Button { onExplain(site.historyHorizon) } label: { Label("Why this forecast?", systemImage: "questionmark.bubble") }
                .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
        }
    }

    private func chart(_ h: SiteForecastHistory) -> some View {
        let data = FHPlotData(h)
        return FHChart(data: data, selected: $selected, compact: compact)
            .frame(height: compact ? 180 : 300)
            .accessibilityLabel("Simulated actual demand per hour in teal with gaps for missing hours, earlier forecasts dashed blue with their 80 percent range, and the newest forecasts as blue points")
    }

    @ViewBuilder private func inspector(_ h: SiteForecastHistory) -> some View {
        let data = FHPlotData(h)
        if let sel = selected, let hour = data.nearestHour(to: sel) {
            let slot = data.slotsByDate[hour]
            let f = data.forecastByDate[hour]
            VStack(alignment: .leading, spacing: 4) {
                Text("Hour ending \(TimeDisplay.format(hour, zone: fhZone, style: .dayTime))").font(.caption.weight(.semibold))
                if let slot {
                    if let v = slot.kwh, !slot.isMissing {
                        Text("Actual: \(OpsFmt.kwh(v, digits: 2)) kWh").font(.caption.monospacedDigit())
                    } else {
                        Text("Actual: MISSING — no reading was received (not zero)").font(.caption).foregroundStyle(DS.Palette.amber)
                    }
                } else if hour > (data.clock ?? hour) {
                    Text("Actual: not yet (future hour)").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                if let f {
                    Text("Forecast (+\(f.horizonHours) h, issued after the \(TimeDisplay.format(f.origin, zone: fhZone, style: .time)) reading): \(OpsFmt.kwh(f.p50Kwh, digits: 2)) kWh · range \(OpsFmt.kwh(f.lowerKwh, digits: 2))–\(OpsFmt.kwh(f.upperKwh, digits: 2))")
                        .font(.caption.monospacedDigit())
                    if let e = f.errorKwh {
                        Text("Error (actual − forecast): \(String(format: "%+.2f", e)) kWh · \(f.inside == true ? "inside" : "outside") the 80 % range")
                            .font(.caption.monospacedDigit()).foregroundStyle(f.inside == true ? DS.Palette.inkSecondary : DS.Palette.red)
                    } else if f.status == "ACTUAL_MISSING" {
                        Text("Not scored: the actual reading is missing.").font(.caption).foregroundStyle(DS.Palette.amber)
                    }
                } else {
                    Text("No +\(site.historyHorizon) h forecast targeted this hour.").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            .padding(DS.Spacing.xs)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control))
        } else if !compact {
            Text("Touch and drag on the chart to inspect an hour.").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
    }

    @ViewBuilder private func accuracyLine(_ h: SiteForecastHistory) -> some View {
        if let a = h.accuracy {
            let r = a.recentScored
            if r.n > 0 {
                Text("+\(site.historyHorizon) h accuracy, last \(r.n) scored hours: MAE \(OpsFmt.kwh(r.maeKwh, digits: 2)) kWh · RMSE \(OpsFmt.kwh(r.rmseKwh, digits: 2)) kWh · \(OpsFmt.pct(r.coverage80)) inside the 80 % range (target 80 %).")
                    .font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.ink)
            }
            if a.unscoredMissingActual > 0 {
                Text("\(counted(a.unscoredMissingActual, "forecast")) in this window could not be scored because the actual reading is missing.")
                    .font(.caption).foregroundStyle(DS.Palette.amber)
            }
        }
    }

    @ViewBuilder private func notes(_ h: SiteForecastHistory) -> some View {
        if !compact {
            VStack(alignment: .leading, spacing: 2) {
                if let w = h.window, !w.fullyCovered {
                    Text("Only part of this window has readings.").font(.caption2).foregroundStyle(DS.Palette.amber)
                }
                if let c = h.conventions { Text(c.horizons + ". " + c.missing + ".").font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
                if let p = h.updatePolicy { Text(p.reforecast + " " + p.retraining).font(.caption2).foregroundStyle(DS.Palette.inkTertiary) }
            }
            .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The chart itself. Observed line series are split at missing hours (no interpolation across gaps).
struct FHChart: View {
    let data: FHPlotData
    @Binding var selected: Date?
    var compact = false

    var body: some View {
        Chart {
            missingMarks
            bandMarks
            forecastLines
            observedMarks
            outsideMarks
            pendingMarks
            clockMark
            selectionMark
        }
        .chartXScale(domain: data.domain ?? Date().addingTimeInterval(-86400)...Date())
        .chartYAxisLabel("kWh in the hour", position: .leading)
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: compact ? 4 : 6)) { value in
                AxisGridLine().foregroundStyle(DS.Palette.hairline)
                AxisValueLabel {
                    if let d = value.as(Date.self) { Text(TimeDisplay.format(d, zone: fhZone, style: .dayTime)).font(.caption2) }
                }
            }
        }
        .chartLegend(.hidden)
        .chartXSelection(value: $selected)
    }

    @ChartContentBuilder private var missingMarks: some ChartContent {
        ForEach(data.missing) { m in
            RectangleMark(xStart: .value("Missing from", m.start), xEnd: .value("Missing to", m.end))
                .foregroundStyle(DS.Palette.amber.opacity(0.16))
        }
    }

    @ChartContentBuilder private var bandMarks: some ChartContent {
        ForEach(data.past + data.pending) { p in
            AreaMark(x: .value("Hour", p.date), yStart: .value("Lower", p.forecast.lowerKwh),
                     yEnd: .value("Upper", p.forecast.upperKwh), series: .value("Range run", "band-\(p.run)"))
                .foregroundStyle(DS.Palette.blue.opacity(0.12))
        }
    }

    @ChartContentBuilder private var forecastLines: some ChartContent {
        ForEach(data.past) { p in
            LineMark(x: .value("Hour", p.date), y: .value("Earlier forecast", p.forecast.p50Kwh), series: .value("Forecast run", "fc-\(p.run)"))
                .foregroundStyle(DS.Palette.blue)
                .lineStyle(StrokeStyle(lineWidth: 1.8, dash: [4, 3]))
        }
    }

    @ChartContentBuilder private var observedMarks: some ChartContent {
        ForEach(data.observed) { o in
            LineMark(x: .value("Hour", o.date), y: .value("Actual", o.kwh), series: .value("Observed run", "obs-\(o.run)"))
                .foregroundStyle(DS.Palette.teal)
                .lineStyle(StrokeStyle(lineWidth: 2.5))
        }
        ForEach(data.singletons) { o in
            PointMark(x: .value("Hour", o.date), y: .value("Actual", o.kwh)).foregroundStyle(DS.Palette.teal).symbolSize(24)
        }
    }

    @ChartContentBuilder private var outsideMarks: some ChartContent {
        ForEach(data.outside) { p in
            PointMark(x: .value("Hour", p.date), y: .value("Outside range", p.forecast.actualKwh ?? 0))
                .foregroundStyle(DS.Palette.red).symbolSize(compact ? 18 : 30)
        }
    }

    @ChartContentBuilder private var pendingMarks: some ChartContent {
        ForEach(data.pending) { p in
            RuleMark(x: .value("Target", p.date), yStart: .value("Lower", p.forecast.lowerKwh), yEnd: .value("Upper", p.forecast.upperKwh))
                .foregroundStyle(DS.Palette.blue.opacity(0.55))
                .lineStyle(StrokeStyle(lineWidth: 5, lineCap: .round))
            PointMark(x: .value("Target", p.date), y: .value("Updated forecast", p.forecast.p50Kwh))
                .foregroundStyle(DS.Palette.blue).symbolSize(90)
        }
    }

    @ChartContentBuilder private var clockMark: some ChartContent {
        if let c = data.clock {
            RuleMark(x: .value("Latest reading", c))
                .foregroundStyle(DS.Palette.inkTertiary)
                .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
        }
    }

    @ChartContentBuilder private var selectionMark: some ChartContent {
        if let s = selected, let h = data.nearestHour(to: s) {
            RuleMark(x: .value("Selected", h)).foregroundStyle(DS.Palette.ink.opacity(0.35))
        }
    }
}

// MARK: Latest reading vs every earlier forecast for that hour; updated forecasts

struct LatestReadingCheckCard: View {
    let history: SiteForecastHistory
    var onExplain: ((Int) -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Newest reading vs earlier forecasts", subtitle: "What was expected for this hour, and what EVision now expects", symbol: "scope")
            if let c = history.latestCheck {
                HStack(alignment: .firstTextBaseline) {
                    Text("Hour ending \(TimeDisplay.format(c.t, zone: fhZone, style: .dayTime))").font(.callout.weight(.semibold))
                    Spacer()
                    Text(c.actualKwh.map { "\(OpsFmt.kwh($0, digits: 2)) kWh actual" } ?? "Actual missing").font(.callout.monospacedDigit())
                }
                if c.missingHoursBefore > 0 {
                    WarningBanner(tone: .warning, title: "\(counted(c.missingHoursBefore, "missing hour")) before this reading",
                                  message: "They stay missing (never zero-filled). Forecasts issued from the missing hours do not exist, so this hour may have no +1 h forecast.")
                }
                if c.earlierForecasts.isEmpty {
                    Text("No earlier forecast targeted this hour.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    ForEach(c.earlierForecasts) { f in FHForecastRow(f: f, showError: true) }
                }
                Divider()
                Text("Updated forecasts issued after this reading (same model, newest inputs):").font(.caption.weight(.semibold))
                if c.updatedForecasts.isEmpty {
                    Text("Not issued yet — the forecast may be updating, or the service failed (see Alerts).").font(.caption).foregroundStyle(DS.Palette.amber)
                }
                ForEach(c.updatedForecasts) { f in
                    HStack {
                        FHForecastRow(f: f, showError: false)
                        if let onExplain {
                            Button { onExplain(f.horizonHours) } label: { Image(systemName: "questionmark.circle") }
                                .accessibilityLabel("Why this +\(f.horizonHours) hour forecast?")
                        }
                    }
                }
                Text(c.note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsCard()
    }
}

struct FHForecastRow: View {
    let f: FHForecast
    let showError: Bool

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.xs) {
            Text("+\(f.horizonHours) h").font(.caption.weight(.bold)).frame(width: 40, alignment: .leading)
            VStack(alignment: .leading, spacing: 1) {
                Text("Issued after the \(TimeDisplay.format(f.origin, zone: fhZone, style: .dayTime)) reading → for \(TimeDisplay.format(f.targetHourEnd, zone: fhZone, style: .time))")
                    .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                Text("\(OpsFmt.kwh(f.p50Kwh, digits: 2)) kWh (range \(OpsFmt.kwh(f.lowerKwh, digits: 2))–\(OpsFmt.kwh(f.upperKwh, digits: 2)))")
                    .font(.caption.monospacedDigit())
            }
            Spacer(minLength: 0)
            if showError {
                if let e = f.errorKwh {
                    StatusBadge(text: String(format: "%+.2f kWh", e), tone: f.inside == true ? .healthy : .critical)
                } else {
                    StatusBadge(text: f.status == "ACTUAL_MISSING" ? "ACTUAL MISSING" : f.status.replacingOccurrences(of: "_", with: " "), tone: .neutral)
                }
            }
        }
    }
}

// MARK: Revisions: actual / previous / updated for the same target hour

private struct RevisionPoint: Identifiable {
    let f: FHForecast
    let origin: Date
    var id: Int { f.forecastId }
}

struct RevisionExplorerCard: View {
    let history: SiteForecastHistory
    @State private var target: String?

    private var revisions: [FHRevision] { history.revisions ?? [] }
    private var selected: FHRevision? {
        if let target, let r = revisions.first(where: { $0.targetHourEnd == target }) { return r }
        return revisions.last(where: { $0.past }) ?? revisions.first
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("How forecasts for one hour changed", subtitle: "Actual · previous forecast · updated forecast — always for the SAME target hour", symbol: "arrow.triangle.2.circlepath")
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: DS.Spacing.xs) {
                    ForEach(revisions) { r in
                        Button { target = r.targetHourEnd } label: {
                            VStack(spacing: 1) {
                                Text(TimeDisplay.format(r.targetHourEnd, zone: fhZone, style: .time)).font(.caption.weight(.semibold).monospacedDigit())
                                Text(r.past ? (r.actualStatus == "MISSING" ? "missing" : "actual") : "upcoming").font(.caption2)
                            }
                            .padding(.horizontal, 10).padding(.vertical, 5)
                            .background((selected?.id == r.id ? DS.Palette.tealSoft : DS.Palette.surfaceMuted), in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            if let r = selected { detail(r) }
        }
        .dsCard()
    }

    @ViewBuilder private func detail(_ r: FHRevision) -> some View {
        let pts = r.vintages.compactMap { f in DateParser.parse(f.origin).map { RevisionPoint(f: f, origin: $0) } }
        Text("Target: hour ending \(TimeDisplay.format(r.targetHourEnd, zone: fhZone, style: .dayTime))").font(.callout.weight(.semibold))
        HStack(spacing: DS.Spacing.s) {
            MetricTile(label: "Actual", value: r.actualKwh.map { OpsFmt.kwh($0, digits: 2) } ?? (r.actualStatus == "MISSING" ? "Missing" : "Not yet"),
                       unit: r.actualKwh == nil ? nil : "kWh", tone: r.actualStatus == "MISSING" ? .warning : nil)
            MetricTile(label: "Previous forecast", value: r.previous.map { OpsFmt.kwh($0.p50Kwh, digits: 2) } ?? "—", unit: r.previous == nil ? nil : "kWh",
                       caption: r.previous.map { "+\($0.horizonHours) h, after the \(TimeDisplay.format($0.origin, zone: fhZone, style: .time)) reading" })
            MetricTile(label: "Updated forecast", value: r.updated.map { OpsFmt.kwh($0.p50Kwh, digits: 2) } ?? "—", unit: r.updated == nil ? nil : "kWh",
                       caption: r.updated.map { "+\($0.horizonHours) h, after the \(TimeDisplay.format($0.origin, zone: fhZone, style: .time)) reading" })
        }
        if pts.count >= 1 {
            Chart {
                ForEach(pts) { p in
                    RuleMark(x: .value("Issued after reading", p.origin), yStart: .value("Lower", p.f.lowerKwh), yEnd: .value("Upper", p.f.upperKwh))
                        .foregroundStyle(DS.Palette.blue.opacity(0.35))
                        .lineStyle(StrokeStyle(lineWidth: 6, lineCap: .round))
                    PointMark(x: .value("Issued after reading", p.origin), y: .value("Forecast P50", p.f.p50Kwh))
                        .foregroundStyle(p.f.forecastId == r.updated?.forecastId ? DS.Palette.blue : DS.Palette.gray)
                        .symbolSize(70)
                        .annotation(position: .top) { Text("+\(p.f.horizonHours) h").font(.caption2).foregroundStyle(DS.Palette.inkSecondary) }
                }
                if let a = r.actualKwh {
                    RuleMark(y: .value("Actual", a)).foregroundStyle(DS.Palette.teal).lineStyle(StrokeStyle(lineWidth: 2))
                        .annotation(position: .top, alignment: .leading) { Text("Actual \(OpsFmt.kwh(a, digits: 2)) kWh").font(.caption2).foregroundStyle(DS.Palette.teal) }
                }
            }
            .chartYAxisLabel("kWh in the target hour", position: .leading)
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { value in
                    AxisGridLine().foregroundStyle(DS.Palette.hairline)
                    AxisValueLabel { if let d = value.as(Date.self) { Text(TimeDisplay.format(d, zone: fhZone, style: .dayTime)).font(.caption2) } }
                }
            }
            .frame(height: 190)
            .accessibilityLabel("Forecasts for the selected hour by issue time, with their 80 percent ranges, and the actual value as a horizontal line")
        }
        if let d = r.changeKwh, let p = r.previous, let u = r.updated {
            Text("Change from the previous to the updated forecast: \(String(format: "%+.2f", d)) kWh (+\(p.horizonHours) h → +\(u.horizonHours) h).")
                .font(.caption.monospacedDigit())
        }
        if r.past, r.actualStatus == "MISSING" {
            Text("The actual reading for this hour is missing, so none of these forecasts can be scored.").font(.caption).foregroundStyle(DS.Palette.amber)
        }
        Text(r.note).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        if let p = history.updatePolicy {
            Text("Re-forecasting vs retraining: \(p.reforecast) \(p.retraining)").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: Accuracy over time (Insights)

struct ForecastAccuracyCard: View {
    @EnvironmentObject private var site: SiteStore

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecast accuracy over time", subtitle: "Errors of scored target hours and the rolling 24-hour average", symbol: "target")
            HStack {
                Picker("Window", selection: $site.historyWindow) {
                    Text("24 h").tag("24h"); Text("7 days").tag("7d"); Text("30 days").tag("30d")
                }.pickerStyle(.segmented).frame(maxWidth: 260)
                Picker("Horizon", selection: $site.historyHorizon) {
                    Text("+1 h").tag(1); Text("+6 h").tag(6); Text("+24 h").tag(24)
                }.pickerStyle(.segmented).frame(maxWidth: 220)
            }
            if let h = site.history.value, let a = h.accuracy {
                if a.overTime.isEmpty {
                    Text("No scored forecasts in this window yet.").font(.callout).foregroundStyle(DS.Palette.inkSecondary)
                } else {
                    errorChart(a)
                    HStack(spacing: DS.Spacing.s) {
                        MetricTile(label: "MAE (window)", value: OpsFmt.kwh(a.window.maeKwh, digits: 2), unit: "kWh", caption: "\(a.window.n) scored hours")
                        MetricTile(label: "RMSE", value: OpsFmt.kwh(a.window.rmseKwh, digits: 2), unit: "kWh")
                        MetricTile(label: "Bias", value: a.window.biasKwh.map { String(format: "%+.2f", $0) } ?? "—", unit: "kWh", caption: "actual − forecast")
                        MetricTile(label: "Inside 80 % range", value: OpsFmt.pct(a.window.coverage80), caption: "target 80 %")
                    }
                }
                Text(a.definition).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            } else {
                LoadingCard(message: "Loading accuracy…").task { await site.refreshHistory() }
            }
        }
        .dsCard()
    }

    private func errorChart(_ a: FHAccuracy) -> some View {
        let pts = a.overTime.compactMap { p in DateParser.parse(p.t).map { (date: $0, p: p) } }
        return Chart {
            ForEach(pts, id: \.date) { x in
                BarMark(x: .value("Target hour", x.date), y: .value("Error", x.p.errorKwh))
                    .foregroundStyle(x.p.inside ? DS.Palette.blue.opacity(0.35) : DS.Palette.red.opacity(0.6))
            }
            ForEach(pts, id: \.date) { x in
                LineMark(x: .value("Target hour", x.date), y: .value("Rolling MAE", x.p.rollingMaeKwh))
                    .foregroundStyle(DS.Palette.ink)
            }
            RuleMark(y: .value("Zero", 0)).foregroundStyle(DS.Palette.hairline)
        }
        .chartYAxisLabel("kWh (error; line = rolling MAE)", position: .leading)
        .frame(height: 200)
        .accessibilityLabel("Forecast error per scored hour as bars, red when outside the 80 percent range, and the rolling mean absolute error as a line")
    }
}

// MARK: Home summary

struct SiteForecastHomeCard: View {
    @EnvironmentObject private var site: SiteStore
    let onOpenLive: () -> Void
    let onExplain: () -> Void

    private var windowLabel: String {
        let w = ["24h": "Last 24 hours", "7d": "Last 7 days", "30d": "Last 30 days"][site.historyWindow] ?? site.historyWindow
        return "\(w) · earlier +\(site.historyHorizon) h forecasts and the newest forecast"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Demand & forecast", subtitle: windowLabel, symbol: "chart.xyaxis.line")
                Spacer()
                Button("Open Live", action: onOpenLive).font(DS.Typography.meta)
            }
            if let h = site.history.value, h.available {
                FHFreshnessStrip(history: h)
                FHChart(data: FHPlotData(h), selected: .constant(nil), compact: true).frame(height: 160)
                if let r = h.accuracy?.recentScored, r.n > 0 {
                    Text("Recent +\(h.horizonHours ?? 1) h accuracy: off by \(OpsFmt.kwh(r.maeKwh, digits: 2)) kWh on average; \(OpsFmt.pct(r.coverage80)) of hours inside the 80 % range.")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
                Button(action: onExplain) { Label("Why this forecast?", systemImage: "questionmark.bubble") }
                    .buttonStyle(.bordered).tint(DS.Palette.tealDeep).font(DS.Typography.meta)
            } else if let e = site.history.errorMessage {
                Text(e).font(.caption).foregroundStyle(DS.Palette.red)
            } else {
                LoadingCard(message: "Loading demand…")
            }
        }
        .dsCard()
    }
}
