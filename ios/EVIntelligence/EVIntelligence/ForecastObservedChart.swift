import Charts
import SwiftUI

/// One observation on the shared time axis (replayed actual or simulated observed).
struct ChartObservation: Identifiable, Equatable {
    let date: Date
    let value: Double
    var id: Date { date }
}

/// One forecast at ONE horizon, already joined server-side to the observation
/// at the SAME target timestamp (never by position or nearest time).
struct ChartForecast: Identifiable, Equatable {
    let id: String
    let target: Date
    let issued: Date?
    let p50: Double
    let lower: Double?
    let upper: Double?
    let observed: Double?
    let observedStatus: String
    let error: Double?
    let isFuture: Bool
}

/// Time semantics of a chart. External Research is hourly (one target hour per
/// forecast); KU is monthly (one target month per forecast). Same visual system.
enum ChartTimeUnit: Equatable {
    case hour, month

    var yAxisLabel: String { self == .month ? "Energy (kWh)" : "kWh in target hour" }
    var targetNoun: String { self == .month ? "target month" : "target hour" }

    func axisLabel(_ date: Date, zone: TimeZone, compact: Bool) -> String {
        switch self {
        case .hour: return TimeDisplay.format(date, zone: zone, style: compact ? .time : .dayTime)
        case .month: return MonthKey.short(date)
        }
    }

    func detailLabel(_ date: Date, zone: TimeZone) -> String {
        switch self {
        case .hour: return TimeDisplay.format(date, zone: zone, style: .dayTime)
        case .month: return MonthKey.label(date)
        }
    }
}

/// An extra forecast line (another model, or a previous forecast vintage). At most two are drawn.
struct ChartComparisonSeries: Identifiable, Equatable {
    let id: String
    let label: String
    let points: [ChartObservation]
    let color: Color
}

struct ForecastObservedChart: View {
    let observed: [ChartObservation]
    let forecasts: [ChartForecast]
    let now: Date?
    let observedLabel: String
    let forecastLabel: String
    let nowLabel: String
    let modeText: String
    let horizonLabel: String
    let zone: TimeZone
    var compact: Bool = false
    var unit: ChartTimeUnit = .hour
    /// Observations after the forecast origin that must stay visually distinct from
    /// `observed` (e.g. KU "Replayed actual" or "Simulated observed" after measured history).
    var secondaryObserved: [ChartObservation] = []
    var secondaryObservedLabel: String = ""
    var comparisons: [ChartComparisonSeries] = []
    var bandLabel: String = "Calibrated 80% interval"

    @State var selectedDate: Date?

    private var pastForecasts: [ChartForecast] { forecasts.filter { !$0.isFuture } }

    /// Future part of the forecast line; starts at the last past point so the
    /// dashed segment visually continues the forecast line.
    private var futureForecasts: [ChartForecast] {
        let future = forecasts.filter { $0.isFuture }
        guard let anchor = pastForecasts.last, !future.isEmpty else { return future }
        return [anchor] + future
    }

    private var bandPoints: [ChartForecast] {
        forecasts.filter { $0.lower != nil && $0.upper != nil }
    }

    private var domain: ClosedRange<Date>? {
        var dates: [Date] = observed.map(\.date)
        dates.append(contentsOf: secondaryObserved.map(\.date))
        dates.append(contentsOf: forecasts.map(\.target))
        for series in comparisons { dates.append(contentsOf: series.points.map(\.date)) }
        if let now { dates.append(now) }
        guard let first = dates.min(), let last = dates.max(), first < last else { return nil }
        return first...last
    }

    private var selectedPoint: ChartForecast? {
        guard let selectedDate, !forecasts.isEmpty else { return nil }
        // Nearest point for the tap-to-inspect overlay only (UI selection, not data matching).
        return forecasts.min { abs($0.target.timeIntervalSince(selectedDate)) < abs($1.target.timeIntervalSince(selectedDate)) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            if !compact { legend }
            if observed.isEmpty && forecasts.isEmpty && secondaryObserved.isEmpty {
                EmptyStateView(symbol: "chart.xyaxis.line", title: "No points to plot yet",
                               message: "Forecasts and observations appear here as they become available. Nothing is drawn from invented values.")
            } else {
                chart
                    .dsChartFrame(compact: compact)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("\(forecastLabel) and \(observedLabel) by \(unit.targetNoun), \(horizonLabel)")
                    .accessibilityValue(accessibilitySummary)
            }
            if !compact, let point = selectedPoint {
                PointDetailCard(point: point, observedLabel: point.isFuture || secondaryObserved.isEmpty ? observedLabel : (secondaryObservedLabel.isEmpty ? observedLabel : secondaryObservedLabel),
                                horizonLabel: horizonLabel, modeText: modeText, zone: zone, unit: unit)
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: selectedPoint)
    }

    private var accessibilitySummary: String {
        let matched = forecasts.filter { $0.observed != nil }.count
        let future = forecasts.filter { $0.isFuture }.count
        let noun = unit == .month ? "months" : "hours"
        return "\(observed.count + secondaryObserved.count) observed \(noun), \(forecasts.count) forecast \(unit.targetNoun)s, \(matched) matched at the same \(unit.targetNoun), \(future) still in the future."
    }

    @ViewBuilder
    private var chart: some View {
        if compact {
            baseChart
        } else {
            baseChart.chartXSelection(value: $selectedDate)
        }
    }

    private var baseChart: some View {
        Chart {
            futureRegion
            bandMarks
            observedMarks
            secondaryObservedMarks
            comparisonMarks
            pastForecastMarks
            futureForecastMarks
            ruleMarks
        }
        .chartXScale(domain: domain ?? Date().addingTimeInterval(-3600)...Date())
        .chartLegend(.hidden)
        .chartYAxisLabel(compact ? "kWh" : unit.yAxisLabel, position: .leading)
        .chartXAxis { xAxis }
        .chartYAxis { yAxis }
    }

    @AxisContentBuilder
    private var xAxis: some AxisContent {
        AxisMarks(values: .automatic(desiredCount: compact ? 4 : 6)) { value in
            AxisGridLine().foregroundStyle(DS.Palette.hairline)
            AxisValueLabel {
                if let date = value.as(Date.self) {
                    Text(unit.axisLabel(date, zone: zone, compact: compact))
                        .font(.caption2)
                }
            }
        }
    }

    @AxisContentBuilder
    private var yAxis: some AxisContent {
        AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { _ in
            AxisGridLine().foregroundStyle(DS.Palette.hairline)
            AxisValueLabel()
        }
    }

    @ChartContentBuilder
    private var futureRegion: some ChartContent {
        if let now, let domain, domain.upperBound > now {
            RectangleMark(
                xStart: .value("Future start", now),
                xEnd: .value("Future end", domain.upperBound)
            )
            .foregroundStyle(DS.Palette.future)
        }
    }

    @ChartContentBuilder
    private var bandMarks: some ChartContent {
        ForEach(bandPoints) { point in
            AreaMark(
                x: .value("Target hour", point.target),
                yStart: .value("Lower", point.lower ?? point.p50),
                yEnd: .value("Upper", point.upper ?? point.p50)
            )
            .foregroundStyle(DS.Palette.band)
            .interpolationMethod(.monotone)
        }
    }

    @ChartContentBuilder
    private var observedMarks: some ChartContent {
        ForEach(observed) { item in
            LineMark(
                x: .value("Hour", item.date),
                y: .value("Energy", item.value),
                series: .value("Series", observedLabel)
            )
            .foregroundStyle(DS.Palette.observed)
            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
            .interpolationMethod(.monotone)
            PointMark(x: .value("Hour", item.date), y: .value("Energy", item.value))
                .foregroundStyle(DS.Palette.observed)
                .symbol(.circle)
                .symbolSize(compact ? 10 : 16)
        }
    }

    @ChartContentBuilder
    private var secondaryObservedMarks: some ChartContent {
        ForEach(secondaryObserved) { item in
            LineMark(
                x: .value("Time", item.date),
                y: .value("Energy", item.value),
                series: .value("Series", secondaryObservedLabel)
            )
            .foregroundStyle(DS.Palette.observedAfter)
            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
            .interpolationMethod(.monotone)
            PointMark(x: .value("Time", item.date), y: .value("Energy", item.value))
                .foregroundStyle(DS.Palette.observedAfter)
                .symbol(.square)
                .symbolSize(compact ? 12 : 22)
        }
    }

    private struct ComparisonPoint: Identifiable {
        let id: String
        let label: String
        let color: Color
        let date: Date
        let value: Double
    }

    private var comparisonPoints: [ComparisonPoint] {
        var out: [ComparisonPoint] = []
        for series in comparisons.prefix(2) {
            for point in series.points {
                out.append(ComparisonPoint(id: "\(series.id)-\(point.date.timeIntervalSince1970)", label: series.label,
                                           color: series.color, date: point.date, value: point.value))
            }
        }
        return out
    }

    @ChartContentBuilder
    private var comparisonMarks: some ChartContent {
        ForEach(comparisonPoints) { point in
            LineMark(
                x: .value("Target", point.date),
                y: .value("Energy", point.value),
                series: .value("Series", point.label)
            )
            .foregroundStyle(point.color)
            .lineStyle(StrokeStyle(lineWidth: 1.5, lineCap: .round, dash: [2, 3]))
            .interpolationMethod(.monotone)
            PointMark(x: .value("Target", point.date), y: .value("Energy", point.value))
                .foregroundStyle(point.color)
                .symbol(.triangle)
                .symbolSize(compact ? 10 : 18)
        }
    }

    @ChartContentBuilder
    private var pastForecastMarks: some ChartContent {
        ForEach(pastForecasts) { point in
            LineMark(
                x: .value("Target hour", point.target),
                y: .value("Energy", point.p50),
                series: .value("Series", "Forecast")
            )
            .foregroundStyle(DS.Palette.forecast)
            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round))
            .interpolationMethod(.monotone)
            PointMark(x: .value("Target hour", point.target), y: .value("Energy", point.p50))
                .foregroundStyle(DS.Palette.forecast)
                .symbol(.diamond)
                .symbolSize(compact ? 12 : 22)
        }
    }

    @ChartContentBuilder
    private var futureForecastMarks: some ChartContent {
        ForEach(futureForecasts) { point in
            LineMark(
                x: .value("Target hour", point.target),
                y: .value("Energy", point.p50),
                series: .value("Series", "Forecast · future")
            )
            .foregroundStyle(DS.Palette.forecast)
            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, dash: [5, 4]))
            .interpolationMethod(.monotone)
        }
    }

    @ChartContentBuilder
    private var ruleMarks: some ChartContent {
        if let now {
            RuleMark(x: .value("Now", now))
                .foregroundStyle(DS.Palette.inkTertiary)
                .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                .annotation(position: .top, alignment: .leading, spacing: 2) {
                    Text(nowLabel)
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(DS.Palette.inkSecondary)
                }
        }
        if let selected = selectedPoint {
            RuleMark(x: .value("Selected", selected.target))
                .foregroundStyle(DS.Palette.teal.opacity(0.35))
                .lineStyle(StrokeStyle(lineWidth: 1))
        }
    }

    private var legend: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: DS.Spacing.s, alignment: .leading)],
                  alignment: .leading, spacing: DS.Spacing.xxs) {
            legendItem(symbol: "circle.fill", color: DS.Palette.observed, text: observedLabel)
            if !secondaryObserved.isEmpty {
                legendItem(symbol: "square.fill", color: DS.Palette.observedAfter, text: secondaryObservedLabel)
            }
            legendItem(symbol: "diamond.fill", color: DS.Palette.forecast, text: forecastLabel)
            ForEach(Array(comparisons.prefix(2))) { series in
                legendItem(symbol: "triangle.fill", color: series.color, text: series.label)
            }
            HStack(spacing: DS.Spacing.xxs) {
                RoundedRectangle(cornerRadius: 2)
                    .fill(DS.Palette.band)
                    .frame(width: 16, height: 9)
                    .overlay(RoundedRectangle(cornerRadius: 2).stroke(DS.Palette.forecast.opacity(0.4), lineWidth: 0.5))
                    .accessibilityHidden(true)
                Text(bandLabel)
            }
            HStack(spacing: DS.Spacing.xxs) {
                Rectangle().fill(DS.Palette.future).frame(width: 16, height: 9).accessibilityHidden(true)
                Text("Future (dashed) · not yet observed")
            }
        }
        .font(.caption)
        .foregroundStyle(DS.Palette.inkSecondary)
    }

    private func legendItem(symbol: String, color: Color, text: String) -> some View {
        HStack(spacing: DS.Spacing.xxs) {
            Image(systemName: symbol).font(.caption2).foregroundStyle(color)
            Text(text)
        }
    }
}

struct PointDetailCard: View {
    let point: ChartForecast
    let observedLabel: String
    let horizonLabel: String
    let modeText: String
    let zone: TimeZone
    var unit: ChartTimeUnit = .hour

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                Eyebrow(text: "Selected \(unit.targetNoun) · \(horizonLabel)")
                Spacer()
                Text(modeText).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 135), spacing: DS.Spacing.m, alignment: .topLeading)],
                      alignment: .leading, spacing: DS.Spacing.s) {
                MetricTile(label: unit == .month ? "Target month" : "Target timestamp", value: unit.detailLabel(point.target, zone: zone),
                           caption: unit == .month ? "Monthly energy" : "Hour ending · \(zone.identifier)")
                MetricTile(label: "Forecast P50", value: valueText(point.p50), unit: "kWh")
                MetricTile(label: observedLabel, value: observedValue, unit: point.observed == nil ? nil : "kWh")
                MetricTile(label: "Error (observed − P50)", value: point.error.map { unit == .month ? Fmt.signedEnergy($0) : Fmt.signed($0) } ?? "—",
                           unit: point.error == nil ? nil : "kWh")
                MetricTile(label: "Absolute error", value: point.error.map { valueText(abs($0)) } ?? "—",
                           unit: point.error == nil ? nil : "kWh")
            }
            KeyValueRow(label: unit == .month ? "Empirical 80% interval" : "Calibrated 80% interval", value: intervalText)
            KeyValueRow(label: unit == .month ? "Forecast vintage (cutoff)" : "Issued",
                        value: point.issued.map { unit.detailLabel($0, zone: zone) } ?? "Unavailable")
            if point.observed == nil {
                Text(point.isFuture ? "This \(unit.targetNoun) is not yet observed/revealed, so there is nothing to compare yet."
                     : "No \(observedLabel.lowercased()) value exists for this \(unit.targetNoun); error is not computed.")
                    .font(.caption)
                    .foregroundStyle(DS.Palette.inkTertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .dsInset()
        .accessibilityElement(children: .combine)
    }

    private func valueText(_ value: Double) -> String {
        unit == .month ? Fmt.energy(value) : Fmt.kwh(value, digits: 2)
    }

    private var observedValue: String {
        if let value = point.observed { return valueText(value) }
        return point.observedStatus == "NOT_YET_AVAILABLE" || point.isFuture ? "Not yet available" : "Unavailable"
    }

    private var intervalText: String {
        guard let lower = point.lower, let upper = point.upper else { return "Unavailable" }
        return unit == .month ? "\(Fmt.energyRange(lower, upper)) kWh" : "\(Fmt.range(lower, upper, digits: 2)) kWh"
    }
}

// MARK: - Home mini trend

/// Simplified forecast-vs-observed trend for Home. No research metrics; shown
/// only once there is enough to draw a meaningful trend.
struct ForecastTrendCard: View {
    let observed: [ChartObservation]
    let forecasts: [ChartForecast]
    let now: Date?
    let observedLabel: String
    let nowLabel: String
    let modeText: String
    let horizonLabel: String
    let zone: TimeZone
    let onOpenAnalysis: () -> Void

    static let minimumPoints = 3

    private var hasEnoughData: Bool {
        observed.count + forecasts.count >= Self.minimumPoints && !forecasts.isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .firstTextBaseline) {
                SectionHeader("Forecast trend", subtitle: "\(observedLabel) vs Forecast P50 · \(horizonLabel)", symbol: "chart.xyaxis.line")
                Text(modeText).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkSecondary)
            }
            if hasEnoughData {
                ForecastObservedChart(observed: observed, forecasts: forecasts, now: now, observedLabel: observedLabel,
                                      forecastLabel: "Forecast P50", nowLabel: nowLabel, modeText: modeText,
                                      horizonLabel: horizonLabel, zone: zone, compact: true)
                HStack(spacing: DS.Spacing.m) {
                    Label(observedLabel, systemImage: "circle.fill").foregroundStyle(DS.Palette.observed)
                    Label("Forecast P50", systemImage: "diamond.fill").foregroundStyle(DS.Palette.forecast)
                }
                .font(.caption)
            } else {
                Text("Not enough points yet for a trend. It appears after a few forecast target hours exist.")
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Button(action: onOpenAnalysis) {
                Label("View forecast analysis", systemImage: "arrow.right.circle")
            }
            .buttonStyle(.bordered)
            .tint(DS.Palette.tealDeep)
        }
        .dsCard()
    }
}
