import Charts
import SwiftUI

/// Live answers: what data is arriving or replaying, and is it trusted?
struct LiveView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore

    var body: some View {
        Group {
            if app.isMall {
                MallLiveView()
            } else if app.isExternalResearch && research.dataset == .simulator {
                SiteOpsLiveView()
            } else if app.isExternalResearch {
                ResearchLiveView()
            } else {
                KULiveView()
            }
        }
        .toolbar(.hidden, for: .navigationBar)
    }
}

struct ResearchLiveView: View {
    @EnvironmentObject private var research: ResearchStore

    private var title: String {
        switch research.dataset {
        case .acn: return "Replay"
        case .urbanev: return "Trust study"
        case .simulator: return "External Research — Simulator"
        }
    }

    var body: some View {
        ScreenScaffold(title: title, subtitle: subtitle, content: { wide in
            EVisionContextBar()
            switch research.dataset {
            case .acn: acnLive(wide: wide)
            case .urbanev: urbanLive
            case .simulator: simulatorLive(wide: wide)
            }
        }, onRefresh: { await research.refresh(full: false) })
    }

    private var subtitle: String {
        switch research.dataset {
        case .acn: return "Historical holdout replay — outcomes are released only at their availability time"
        case .urbanev: return "Source-clock forecast origins; this export contains no streaming observations"
        case .simulator: return "Synthetic completed hours — validated, accepted or quarantined, then forecast"
        }
    }

    // MARK: ACN

    @ViewBuilder
    private func acnLive(wide: Bool) -> some View {
        if let frame = research.acnFrame.value {
            ReplayTimeline(state: frame.state, busy: research.replayBusy) { action, value in
                Task { await research.replay(action, value: value) }
            }
            AdaptiveColumns(wide: wide) {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HorizonSectionHeader(title: "Replayed actual vs forecast", subtitle: "Calibrated 80% band · dashed = future targets · actuals hidden until available_at")
                    if let series = research.acnSeries.value {
                        ForecastObservedChart(
                            observed: series.observed.compactMap { item in DateParser.parse(item.targetEnd).map { ChartObservation(date: $0, value: item.actualKwh) } },
                            forecasts: series.forecastPoints.compactMap(chartPoint),
                            now: DateParser.parse(series.replayClock), observedLabel: "Replayed actual", forecastLabel: "Forecast P50",
                            nowLabel: "Replay time", modeText: "REPLAYED EXTERNAL", horizonLabel: Fmt.horizon(series.horizonHours),
                            zone: TimeDisplay.acnZone
                        )
                    }
                }
                .dsCard()
            } secondary: {
                revealedList(frame: frame)
            }
        } else if let error = research.acnFrame.errorMessage {
            EmptyStateView(symbol: "externaldrive.badge.exclamationmark", title: "Replay unavailable", message: error, tone: .critical)
                .dsCard()
        } else {
            LoadingCard(message: "Loading replay…")
        }
    }

    private func chartPoint(_ point: AcnSeries.Point) -> ChartForecast? {
        guard let target = DateParser.parse(point.targetEnd) else { return nil }
        return ChartForecast(id: point.recordId, target: target, issued: DateParser.parse(point.issuedAt), p50: point.p50Kwh,
                             lower: point.interval80LowerKwh, upper: point.interval80UpperKwh, observed: point.actualKwh,
                             observedStatus: point.actualStatus, error: point.errorKwh, isFuture: point.isFutureTarget)
    }

    private func revealedList(frame: AcnFrame) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Revealed at this replay time", subtitle: "Known now (left of the clock) — future outcomes stay hidden", symbol: "eye")
            let observed = (research.acnSeries.value?.observed ?? []).reversed().prefix(12)
            if observed.isEmpty {
                Text("No outcome has been released yet. The first outcome is released when the replay clock reaches its available_at time.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                    .dsInset()
            } else {
                ForEach(Array(observed), id: \.targetEnd) { item in
                    TimelineRow(time: TimeDisplay.format(item.targetEnd, zone: TimeDisplay.acnZone, style: .dayTime),
                                value: "\(Fmt.kwh(item.actualKwh, digits: 2)) kWh",
                                badge: "REPLAYED ACTUAL", tone: .info)
                }
            }
            Divider()
            ForEach([1, 6, 24], id: \.self) { horizon in
                if let pending = frame.slot(horizon)?.current {
                    TimelineRow(time: "+\(horizon)h · \(TimeDisplay.format(pending.targetEnd, zone: TimeDisplay.acnZone, style: .dayTime))",
                                value: "P50 \(Fmt.kwh(pending.p50Kwh, digits: 2)) kWh",
                                badge: pending.outcome.isReleased ? "RELEASED" : "ACTUAL HIDDEN", tone: pending.outcome.isReleased ? .healthy : .neutral)
                }
            }
        }
        .dsCard()
    }

    // MARK: UrbanEV

    private var urbanLive: some View {
        VStack(spacing: DS.Spacing.l) {
            EmptyStateView(
                symbol: "dot.radiowaves.left.and.right",
                title: "No streaming observations in the UrbanEV export",
                message: "The UrbanEV data contains LOCAL and TRANSFER forecasts and the trust-gate action, but no outcome labels. Step through forecast origins below; nothing here is live or measured.",
                tone: .info
            )
            .dsCard()
            OriginStepper()
            if let series = research.urbanSeries.value {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    SectionHeader("Recent origins around the selection", subtitle: series.taskSemantics.label, symbol: "list.bullet.rectangle")
                    let index = research.urbanOriginIndex
                    let window = series.points.indices.filter { abs($0 - index) <= 6 }
                    ForEach(window, id: \.self) { position in
                        let point = series.points[position]
                        TimelineRow(
                            time: point.originSourceClock + (position == index ? "  ◀ selected" : ""),
                            value: point.selectedP50Kwh.map { "\(point.selectedSource ?? "") \(Fmt.kwh($0)) kWh" } ?? "No trusted forecast",
                            badge: point.gateAction,
                            tone: point.gateAction == "ABSTAIN" ? .warning : .info
                        )
                        .onTapGesture { research.setOriginIndex(position) }
                    }
                }
                .dsCard()
            }
        }
    }

    // MARK: Simulator

    @ViewBuilder
    private func simulatorLive(wide: Bool) -> some View {
        if let summary = research.simulatorSummary.value {
            simulatorStatus(summary)
            AdaptiveColumns(wide: wide) {
                VStack(alignment: .leading, spacing: DS.Spacing.s) {
                    HorizonSectionHeader(title: "Simulated observed vs forecast", subtitle: "Each point joins the forecast and the simulated hour at the same target time")
                    if let series = research.simulatorSeries.value {
                        ForecastObservedChart(
                            observed: series.observed.compactMap { item in DateParser.parse(item.timestampHour).map { ChartObservation(date: $0, value: item.energyKwh) } },
                            forecasts: series.forecastPoints.compactMap { point in
                                DateParser.parse(point.targetHourEnd).map { target in
                                    ChartForecast(id: "\(point.forecastId ?? 0)-\(point.targetHourEnd)", target: target, issued: DateParser.parse(point.issuedAt),
                                                  p50: point.p50, lower: point.lower, upper: point.upper, observed: point.observed,
                                                  observedStatus: point.matched ? "RELEASED" : "NOT_YET_AVAILABLE", error: point.error, isFuture: point.isFutureTarget)
                                }
                            },
                            now: series.simulatedNow.flatMap(DateParser.parse), observedLabel: "Simulated observed", forecastLabel: "Forecast P50",
                            nowLabel: "Simulated time", modeText: "SIMULATED DATA", horizonLabel: Fmt.horizon(series.horizonHours ?? research.horizon),
                            zone: TimeDisplay.simulatorZone
                        )
                    }
                }
                .dsCard()
            } secondary: {
                simulatorTimeline
                quarantineList
            }
        } else if let error = research.simulatorSummary.errorMessage {
            EmptyStateView(symbol: "bolt.horizontal.circle", title: "Simulator unavailable", message: error, tone: .critical)
                .dsCard()
        } else {
            LoadingCard(message: "Connecting to the simulator stream…")
        }
    }

    private func simulatorStatus(_ summary: Team1SimulatorSummary) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                EvidenceModeBadge(mode: .simulatedLive)
                Spacer()
                StatusBadge(text: "SERVICE \(summary.service.serviceStatus)", tone: summary.isStale ? .warning : .healthy,
                            symbol: summary.isStale ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
            }
            HStack(alignment: .top, spacing: DS.Spacing.l) {
                MetricTile(label: "Source", value: "Simulator", caption: "Synthetic · profile from real ACN / Norway / UrbanEV data")
                MetricTile(label: "Latest completed hour",
                           value: summary.latestReading.map { TimeDisplay.format($0.timestampHour, zone: TimeDisplay.simulatorZone, style: .time) } ?? "None",
                           caption: summary.latestReading.map { "\(Fmt.kwh($0.energyKwh, digits: 2)) kWh" })
                MetricTile(label: "Last ingestion", value: TimeDisplay.relative(summary.lastSuccessfulIngestionAt),
                           caption: "Forecast \(TimeDisplay.relative(summary.service.lastSuccessfulUpdateAt))")
                MetricTile(label: "Accepted / quarantined", value: "\(summary.readingsCount) / \(summary.quarantinedCount.map { String($0) } ?? "—")",
                           caption: "Stale after \(summary.staleAfterSeconds) s")
            }
            if let warning = summary.warning {
                WarningBanner(tone: summary.service.serviceStatus == "ERROR" ? .critical : .warning, title: "Attention", message: warning)
            }
        }
        .dsContainer()
    }

    private var simulatorTimeline: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Recent completed hours", subtitle: "Accepted readings only; never zero-filled", symbol: "list.bullet")
            let rows = (research.simulatorSeries.value?.observed ?? []).reversed().prefix(12)
            if rows.isEmpty {
                Text("No accepted simulated hours in this window.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(Array(rows), id: \.timestampHour) { item in
                TimelineRow(time: TimeDisplay.format(item.timestampHour, zone: TimeDisplay.simulatorZone, style: .dayTime),
                            value: "\(Fmt.kwh(item.energyKwh, digits: 2)) kWh",
                            badge: item.isBootstrap ? "ACCEPTED · SEED" : "ACCEPTED", tone: .healthy)
            }
        }
        .dsCard()
    }

    private var quarantineList: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Quarantined", subtitle: "Excluded from forecasting", symbol: "shield.lefthalf.filled.slash")
            switch research.simulatorQuarantine {
            case .loaded(let items) where items.isEmpty:
                Text("No quarantined simulated readings.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            case .loaded(let items):
                ForEach(items.prefix(8)) { item in
                    TimelineRow(time: item.timestamp ?? "—", value: item.energyKwh.map { "\(Fmt.kwh($0, digits: 2)) kWh" } ?? "invalid value",
                                badge: item.reasons.first?.replacingOccurrences(of: "_", with: " ") ?? "QUARANTINED", tone: .critical)
                }
            case .failed(let message):
                WarningBanner(tone: .critical, title: "Quarantine list unavailable", message: message)
            default:
                ProgressView()
            }
        }
        .dsCard()
    }
}

struct TimelineRow: View {
    let time: String
    let value: String
    let badge: String
    let tone: StatusTone

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            Circle().fill(tone.color).frame(width: 7, height: 7).accessibilityHidden(true)
            Text(time).font(DS.Typography.meta.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                .lineLimit(1).minimumScaleFactor(0.8)
            Spacer(minLength: DS.Spacing.s)
            Text(value).font(DS.Typography.body.monospacedDigit().weight(.semibold)).foregroundStyle(DS.Palette.ink)
            StatusBadge(text: badge, tone: tone)
        }
        .padding(.vertical, 3)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}
