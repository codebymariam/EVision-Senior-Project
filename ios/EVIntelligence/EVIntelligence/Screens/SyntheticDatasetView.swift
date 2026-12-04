import Foundation
import Charts
import SwiftUI

struct SyntheticDatasetView: View {
    @EnvironmentObject private var appState: AppState
    @State private var section: SectionMode = .portfolio
    @State private var selectedDevice = "ALL_CHARGERS"

    enum SectionMode: String, CaseIterable, Identifiable {
        case portfolio = "11Y"
        case chargers = "10 Chargers"
        case forecast = "5Y Forecast"
        case replay = "Replay"
        var id: String { rawValue }
    }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 16) {
                header
                if !SyntheticDataset.isLoaded {
                    WarningBanner(tone: .warning, title: "Bundled demo workbook not found",
                                  message: "SyntheticDataset.json is missing from the app bundle, so this DEMO screen has nothing to show. No values are invented.")
                }

                // v18.4.1: External Research only — KU accounts never see the simulator diagnostics.
                if appState.isExternalResearch {
                    NavigationLink {
                        Team1SimulatorView()
                    } label: {
                        HStack(spacing: 13) {
                            Image(systemName: "waveform.path.ecg.rectangle")
                                .font(.title3.bold())
                                .foregroundStyle(.white)
                                .frame(width: 44, height: 44)
                                .background(AppTheme.primary)
                                .clipShape(RoundedRectangle(cornerRadius: 13, style: .continuous))

                            VStack(alignment: .leading, spacing: 3) {
                                Text("Simulator diagnostics")
                                    .font(.subheadline.bold())
                                    .foregroundStyle(AppTheme.text)
                                Text("External Research simulator stream (evision_othercompany) — opens the diagnostics screen")
                                    .font(.caption)
                                    .foregroundStyle(AppTheme.muted)
                                    .multilineTextAlignment(.leading)
                            }
                            Spacer(minLength: 2)
                            Image(systemName: "chevron.right")
                                .font(.caption.bold())
                                .foregroundStyle(AppTheme.primary)
                        }
                        .padding(14)
                        .background(AppTheme.surface)
                        .clipShape(RoundedRectangle(cornerRadius: 17, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 17, style: .continuous)
                                .stroke(AppTheme.primary.opacity(0.16), lineWidth: 1)
                        )
                    }
                    .buttonStyle(.plain)
                }

                Picker("View", selection: $section) {
                    ForEach(SectionMode.allCases) { item in
                        Text(item.rawValue).tag(item)
                    }
                }
                .pickerStyle(.segmented)

                switch section {
                case .portfolio: portfolioView
                case .chargers: chargersView
                case .forecast: forecastView
                case .replay: replayView
                }
            }
            .padding()
        }
        .background(AppTheme.background)
        .navigationTitle("Synthetic Dataset")
        .navigationBarTitleDisplayMode(.inline)
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                VStack(alignment: .leading, spacing: 3) {
                    Text("EV App-Test Dataset")
                        .font(.title2.bold())
                    Text("Sep 2020 → Aug 2031")
                        .font(.caption)
                        .foregroundStyle(AppTheme.muted)
                }
                Spacer()
                StatusPill(text: "SYNTHETIC", kind: .neutral)
            }

            let cols = [GridItem(.flexible()), GridItem(.flexible())]
            LazyVGrid(columns: cols, spacing: 10) {
                MetricCard(title: "Chargers", value: "\(SyntheticDataset.chargers.count)", subtitle: "Different locations", symbol: "ev.charger.fill")
                MetricCard(title: "Monthly rows", value: "\(SyntheticDataset.portfolio.count)", subtitle: "6 past + 5 future years", symbol: "calendar")
                MetricCard(title: "Forecast rows", value: "\(SyntheticDataset.forecasts.count)", subtitle: "P10 / P50 / P90", symbol: "chart.line.uptrend.xyaxis")
                MetricCard(title: "Replay rows", value: "\(SyntheticDataset.replay.count)", subtitle: "Session sample", symbol: "play.square.stack.fill")
            }
        }
    }

    private var portfolioView: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("11-year demand", subtitle: "Historical actual + future simulated demand and uncertainty")

            Chart {
                ForEach(SyntheticDataset.portfolio) { row in
                    if let date = row.date {
                        LineMark(
                            x: .value("Month", date),
                            y: .value("Demand", row.actualKwh)
                        )
                        .foregroundStyle(row.phase == "HISTORICAL" ? Color.blue : AppTheme.primary)
                        .lineStyle(StrokeStyle(lineWidth: 2.2))

                        if let p10 = row.p10Kwh, let p90 = row.p90Kwh {
                            AreaMark(
                                x: .value("Month", date),
                                yStart: .value("P10", p10),
                                yEnd: .value("P90", p90)
                            )
                            .foregroundStyle(AppTheme.primary.opacity(0.14))
                        }

                        if let p50 = row.p50Kwh {
                            LineMark(
                                x: .value("Month", date),
                                y: .value("P50", p50)
                            )
                            .foregroundStyle(.orange)
                            .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5,4]))
                        }
                    }
                }
            }
            .chartYAxisLabel("kWh")
            .dsChartFrame()
            .cardStyle()

            HStack {
                Label("Historical", systemImage: "circle.fill").foregroundStyle(.blue)
                Label("Future", systemImage: "circle.fill").foregroundStyle(AppTheme.primary)
                Label("P50", systemImage: "circle.fill").foregroundStyle(.orange)
            }
            .font(.caption)

            let historical = SyntheticDataset.portfolio.filter { $0.phase == "HISTORICAL" }
            let future = SyntheticDataset.portfolio.filter { $0.phase != "HISTORICAL" }

            HStack {
                MetricCard(
                    title: "Historical energy",
                    value: String(format: "%.0f MWh", historical.reduce(0) { $0 + $1.actualKwh } / 1000),
                    subtitle: "Sep 2020 – Aug 2026",
                    symbol: "clock.arrow.circlepath"
                )
                MetricCard(
                    title: "Future simulated",
                    value: String(format: "%.0f MWh", future.reduce(0) { $0 + $1.actualKwh } / 1000),
                    subtitle: "Sep 2026 – Aug 2031",
                    symbol: "forward.fill"
                )
            }
        }
    }

    private var chargersView: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("10 locations", subtitle: "Each charger has its own demand pattern")

            ForEach(SyntheticDataset.chargers) { charger in
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(charger.locationName).font(.headline.bold())
                            Text(charger.siteId).font(.caption).foregroundStyle(AppTheme.muted)
                        }
                        Spacer()
                        StatusPill(text: String(format: "%.0f kW", charger.ratedPowerKw), kind: .good)
                    }

                    Text(charger.usagePattern)
                        .font(.subheadline)

                    HStack(spacing: 18) {
                        stat("Sessions/day", String(format: "%.1f", charger.baselineSessionsPerDay))
                        stat("Growth", String(format: "%.0f%%", charger.annualGrowthAssumption * 100))
                        stat("Session", String(format: "%.1f kWh", charger.typicalSessionEnergyKwh))
                    }
                }
                .cardStyle()
            }
        }
    }

    private var forecastView: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("Future forecast", subtitle: "P10/P50/P90 for each synthetic charger")

            let options = [("ALL_CHARGERS", "All 10 Chargers")] + SyntheticDataset.chargers.map { ($0.deviceId, $0.locationName) }
            Picker("Charger", selection: $selectedDevice) {
                ForEach(options, id: \.0) { item in
                    Text(item.1).tag(item.0)
                }
            }
            .pickerStyle(.menu)

            let rows = SyntheticDataset.forecasts
                .filter { $0.deviceId == selectedDevice }
                .sorted { ($0.date ?? .distantPast) < ($1.date ?? .distantPast) }

            Chart {
                ForEach(rows) { row in
                    if let date = row.date {
                        AreaMark(
                            x: .value("Month", date),
                            yStart: .value("P10", row.p10Kwh),
                            yEnd: .value("P90", row.p90Kwh)
                        )
                        .foregroundStyle(AppTheme.primary.opacity(0.16))

                        LineMark(
                            x: .value("Month", date),
                            y: .value("P50", row.p50Kwh)
                        )
                        .foregroundStyle(AppTheme.primary)
                        .lineStyle(StrokeStyle(lineWidth: 2.6))

                        LineMark(
                            x: .value("Month", date),
                            y: .value("Simulated actual", row.simulatedActualKwh)
                        )
                        .foregroundStyle(.orange)
                        .lineStyle(StrokeStyle(lineWidth: 1.4, dash: [5,4]))
                    }
                }
            }
            .chartYAxisLabel("kWh")
            .dsChartFrame()
            .cardStyle()

            if let latest = rows.last {
                HStack {
                    StatusPill(text: latest.transferDecision, kind: latest.transferDecision == "ABSTAIN" ? .warning : .good)
                    StatusPill(text: latest.infrastructureDecision, kind: latest.infrastructureDecision == "INVEST" ? .good : .warning)
                    Spacer()
                    Text("\(latest.expectedSessions) sessions")
                        .font(.caption)
                        .foregroundStyle(AppTheme.muted)
                }
            }
        }
    }

    private var replayView: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader(
                "Live session replay",
                subtitle: "On-device DEMO replay of the bundled workbook. It is never sent to the backend and never appears in Live, Alerts or Home."
            )

            HStack {
                Button {
                    if appState.syntheticReplayRunning {
                        appState.stopSyntheticReplay()
                    } else {
                        appState.startSyntheticReplay()
                    }
                } label: {
                    Label(
                        appState.syntheticReplayRunning ? "Pause" : "Start Replay",
                        systemImage: appState.syntheticReplayRunning
                        ? "pause.fill"
                        : "play.fill"
                    )
                }
                .buttonStyle(.borderedProminent)
                .tint(AppTheme.primary)

                Button("Reset") {
                    appState.resetSyntheticReplay()
                }
                .buttonStyle(.bordered)

                Spacer()
            }

            Picker(
                "Speed",
                selection: $appState.syntheticReplayInterval
            ) {
                Text("0.1s").tag(0.1)
                Text("0.5s").tag(0.5)
                Text("1s").tag(1.0)
            }
            .pickerStyle(.segmented)

            HStack {
                MetricCard(
                    title: "Replayed",
                    value: "\(appState.syntheticReplayIndex)",
                    subtitle: "of \(SyntheticDataset.replay.count)",
                    symbol: "paperplane.fill"
                )

                MetricCard(
                    title: "State",
                    value: appState.syntheticReplayRunning
                    ? "RUNNING"
                    : "PAUSED",
                    subtitle: "On-device only",
                    symbol: "antenna.radiowaves.left.and.right"
                )
            }

            if let row = appState.lastSyntheticRow {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Latest bundled demo row (SYNTHETIC)")
                        .font(.headline.bold())

                    Text(row.deviceId)
                        .font(.subheadline.bold())

                    Text(
                        String(
                            format: "%.2f kW · %.2f kWh",
                            row.powerKw,
                            row.energyKwh
                        )
                    )
                    .font(.caption)
                    .foregroundStyle(AppTheme.muted)

                    Text(
                        "Demo rows stay on this screen; they are not live data."
                    )
                    .font(.caption.bold())
                    .foregroundStyle(AppTheme.primary)
                }
                .cardStyle()
            }
        }
    }

    private func stat(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2).foregroundStyle(AppTheme.muted)
            Text(value).font(.subheadline.bold())
        }
    }
}
