import Charts
import SwiftUI

struct Team1SimulatorView: View {
    @EnvironmentObject private var appState: AppState

    private var summary: Team1SimulatorSummary? {
        appState.team1SimulatorSummary
    }

    private var forecasts: [Team1SimulatorForecast] {
        (summary?.latestForecasts ?? []).sorted { $0.horizonHours < $1.horizonHours }
    }

    private var currentEmissionsKg: Double? {
        guard let reading = summary?.latestReading,
              let summary else { return nil }
        return reading.energyKwh * summary.emissionsFactorKgPerKwh
    }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 16) {
                sourceBanner

                if appState.organizationCode != "OTHERCOMPANY" {
                    externalTenantNotice
                } else if let error = appState.team1SimulatorError {
                    errorNotice(error)
                } else if let summary {
                    if let warning = summary.warning {
                        warningNotice(warning)
                    }

                    serviceStatus(summary)

                    if let reading = summary.latestReading {
                        latestReading(reading, summary: summary)
                        forecastChart(hours: appState.team1SimulatorHours, forecasts: forecasts)
                        forecastCards(forecasts)
                        accuracySection
                        provenanceSection(forecasts)
                        explainabilityLimit
                    } else {
                        waitingForSimulator
                    }
                } else {
                    ProgressView("Connecting to the simulator stream…")
                        .frame(maxWidth: .infinity, minHeight: 180)
                        .cardStyle()
                }
            }
            .padding(18)
        }
        .background(AppTheme.background)
        .navigationTitle("Simulator diagnostics")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable {
            await appState.refreshTeam1Simulator()
        }
        .task {
            guard appState.organizationCode == "OTHERCOMPANY" else { return }
            while !Task.isCancelled {
                await appState.refreshTeam1Simulator()
                try? await Task.sleep(for: .seconds(15))
            }
        }
    }

    private var sourceBanner: some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: "waveform.path.ecg.rectangle")
                .font(.title2.bold())
                .foregroundStyle(.white)
                .frame(width: 48, height: 48)
                .background(.white.opacity(0.16))
                .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))

            VStack(alignment: .leading, spacing: 5) {
                Text("SIMULATED DATA — UPDATING LIVE")
                    .font(.caption2.bold())
                    .tracking(0.6)
                    .foregroundStyle(.white.opacity(0.78))
                Text("Forecast stream")
                    .font(.title3.bold())
                    .foregroundStyle(.white)
                Text("External Research simulator data, stored in evision_othercompany — separate from KU telemetry.")
                    .font(.caption)
                    .foregroundStyle(.white.opacity(0.84))
            }
            Spacer(minLength: 0)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            LinearGradient(
                colors: [AppTheme.primaryDark, AppTheme.primary],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
        )
        .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
        .shadow(color: AppTheme.primary.opacity(0.18), radius: 14, y: 7)
    }

    private var externalTenantNotice: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Sign in to External Research", systemImage: "externaldrive.fill")
                .font(.headline.bold())
                .foregroundStyle(AppTheme.text)
            Text("This simulator stream is routed to Database 2. Sign out, choose External Research on the sign-in screen, and use the External Research account (research@evision.ae by default).")
                .font(.subheadline)
                .foregroundStyle(AppTheme.muted)
            StatusPill(text: "KU DATA IS KEPT SEPARATE", kind: .neutral)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func errorNotice(_ error: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Could not load the forecast stream", systemImage: "wifi.exclamationmark")
                .font(.headline.bold())
                .foregroundStyle(AppTheme.danger)
            Text(error)
                .font(.caption)
                .foregroundStyle(AppTheme.muted)
            Text("Check that the v16 backend is running and the app’s API URL points to your Mac.")
                .font(.caption)
                .foregroundStyle(AppTheme.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func warningNotice(_ warning: String) -> some View {
        Label(warning, systemImage: "exclamationmark.triangle.fill")
            .font(.subheadline.weight(.medium))
            .foregroundStyle(.orange)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
            .background(Color.orange.opacity(0.10))
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
    }

    private func serviceStatus(_ summary: Team1SimulatorSummary) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("SIMULATOR SERVICE")
                    .font(.caption2.bold())
                    .tracking(0.7)
                    .foregroundStyle(AppTheme.muted)
                Text(summary.service.serviceStatus.replacingOccurrences(of: "_", with: " "))
                    .font(.headline.bold())
                    .foregroundStyle(AppTheme.text)
            }
            Spacer()
            StatusPill(
                text: summary.isStale ? "STALE" : "UPDATING",
                kind: summary.isStale ? .warning : .good
            )
        }
        .cardStyle()
    }

    private func latestReading(_ reading: Team1SimulatorHour, summary: Team1SimulatorSummary) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("Latest completed hour", subtitle: "Synthetic energy interval · Simulator (profile from real ACN, Norway & UrbanEV data)")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 145), spacing: 10, alignment: .top)], spacing: 10) {
                MetricCard(
                    title: "Energy",
                    value: String(format: "%.2f kWh", reading.energyKwh),
                    subtitle: DateParser.shortDate(reading.timestampHour),
                    symbol: "bolt.fill",
                    accent: AppTheme.primary
                )
                MetricCard(
                    title: "CO₂ proxy",
                    value: currentEmissionsKg.map { String(format: "%.3f kg", $0) } ?? "—",
                    subtitle: "Energy × reference factor",
                    symbol: "leaf.fill",
                    accent: AppTheme.green
                )
                MetricCard(
                    title: "Stored readings",
                    value: "\(summary.readingsCount)",
                    subtitle: "Separate simulator table",
                    symbol: "externaldrive.fill",
                    accent: AppTheme.purple
                )
                MetricCard(
                    title: "Updated",
                    value: DateParser.shortTime(summary.service.lastSuccessfulUpdateAt),
                    subtitle: "Forecast service issue time",
                    symbol: "clock.fill",
                    accent: .orange
                )
            }
            Text("Reference factor: \(summary.emissionsFactorKgPerKwh, specifier: "%.3f") kg CO₂/kWh · EWEC \(summary.emissionsFactorYear) proxy. This is not measured KU emissions.")
                .font(.caption)
                .foregroundStyle(AppTheme.muted)
        }
        .cardStyle()
    }

    private func forecastChart(hours: [Team1SimulatorHour], forecasts: [Team1SimulatorForecast]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("Simulated observed vs forecast", subtitle: "Energy for each completed or target hour—not cumulative day demand")

            if hours.isEmpty {
                EmptyState(
                    title: "Waiting for simulated readings",
                    message: "Completed hourly energy will appear here when the service starts.",
                    symbol: "chart.xyaxis.line"
                )
            } else {
                Chart {
                    ForEach(Array(hours.suffix(168))) { reading in
                        if let date = DateParser.parse(reading.timestampHour) {
                            LineMark(
                                x: .value("Interval end", date),
                                y: .value("Observed energy", reading.energyKwh)
                            )
                            .foregroundStyle(AppTheme.primary)
                            .lineStyle(StrokeStyle(lineWidth: 2.2, lineCap: .round))
                        }
                    }

                    ForEach(forecasts) { forecast in
                        if let target = DateParser.parse(forecast.targetHourEnd) {
                            RuleMark(
                                x: .value("Forecast target", target),
                                yStart: .value("80% interval low", forecast.interval80LowerKwh),
                                yEnd: .value("80% interval high", forecast.interval80UpperKwh)
                            )
                            .foregroundStyle(AppTheme.green.opacity(0.78))
                            .lineStyle(StrokeStyle(lineWidth: 3, lineCap: .round))

                            PointMark(
                                x: .value("Forecast target", target),
                                y: .value("P50 forecast", forecast.p50Kwh)
                            )
                            .foregroundStyle(AppTheme.purple)
                            .symbolSize(80)
                        }
                    }
                }
                .chartYAxisLabel("kWh per target hour")
                .dsChartFrame()

                HStack(spacing: 14) {
                    legend("Simulated observed hour", color: AppTheme.primary)
                    legend("P50 forecast", color: AppTheme.purple)
                    legend("Calibrated 80% interval", color: AppTheme.green)
                }
                .font(.caption2)
            }
        }
        .cardStyle()
    }

    private func forecastCards(_ forecasts: [Team1SimulatorForecast]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("+1h · +6h · 24h-ahead target hours", subtitle: "Each forecast is the energy of one target hour, not a total over the horizon")
            if forecasts.isEmpty {
                Text("No forecast batch is stored for the latest simulated hour yet.")
                    .font(.subheadline)
                    .foregroundStyle(AppTheme.muted)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: 10, alignment: .top)], spacing: 10) {
                    ForEach(forecasts) { forecast in
                        VStack(alignment: .leading, spacing: 9) {
                            HStack {
                                Text(Fmt.horizon(forecast.horizonHours))
                                    .font(.headline.bold())
                                    .foregroundStyle(AppTheme.text)
                                Spacer()
                                StatusPill(text: "P50", kind: .good)
                            }
                            Text("Target · \(DateParser.shortDate(forecast.targetHourEnd))")
                                .font(.caption2)
                                .foregroundStyle(AppTheme.muted)
                            Divider()
                            HStack {
                                quantile("P10", forecast.p10Kwh)
                                Spacer(minLength: 4)
                                quantile("P50", forecast.p50Kwh)
                                Spacer(minLength: 4)
                                quantile("P90", forecast.p90Kwh)
                            }
                            Text("Calibrated 80%: \(forecast.interval80LowerKwh, specifier: "%.2f")–\(forecast.interval80UpperKwh, specifier: "%.2f") kWh")
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(AppTheme.green)
                            Label(
                                String(format: "P50 emissions proxy %.3f kg", forecast.emissionsProxy.p50KgCo2),
                                systemImage: "leaf.fill"
                            )
                            .font(.caption2)
                            .foregroundStyle(AppTheme.muted)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(13)
                        .background(AppTheme.background)
                        .clipShape(RoundedRectangle(cornerRadius: 15, style: .continuous))
                    }
                }
            }
        }
        .cardStyle()
    }

    private var accuracySection: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader("Forecast accuracy", subtitle: "Scores only exact target times with simulated observations received after forecast issue")
            let metrics = appState.team1SimulatorEvaluation?.metricsByHorizon ?? [:]
            let hasScores = ["1", "6", "24"].contains { key in
                (metrics[key]?.alignedForecasts ?? 0) > 0
            }

            if !hasScores {
                Text("Metrics will appear after a completed simulated hour exactly matches an earlier forecast target.")
                    .font(.subheadline)
                    .foregroundStyle(AppTheme.muted)
            } else {
                ForEach(["1", "6", "24"], id: \.self) { horizon in
                    if let value = metrics[horizon], value.alignedForecasts > 0 {
                        VStack(alignment: .leading, spacing: 9) {
                            HStack {
                                Text(horizon == "24" ? "24h-ahead" : "+\(horizon)h")
                                    .font(.subheadline.bold())
                                    .foregroundStyle(AppTheme.text)
                                Spacer()
                                Text("\(value.alignedForecasts) exact-time matches")
                                    .font(.caption2)
                                    .foregroundStyle(AppTheme.muted)
                            }

                            LazyVGrid(
                                columns: [GridItem(.flexible()), GridItem(.flexible()), GridItem(.flexible())],
                                alignment: .leading,
                                spacing: 8
                            ) {
                                metricCell("MAE", value.maeKwh.map { String(format: "%.2f kWh", $0) } ?? "—")
                                metricCell("RMSE", value.rmseKwh.map { String(format: "%.2f kWh", $0) } ?? "—")
                                metricCell("sMAPE", value.smapePercent.map { String(format: "%.1f%%", $0) } ?? "—")
                            }

                            HStack(spacing: 16) {
                                metricCell(
                                    "Latest signed error",
                                    value.currentErrorKwh.map { String(format: "%+.2f kWh", $0) } ?? "—"
                                )
                                metricCell(
                                    "80% interval hit rate",
                                    value.interval80HitRate.map { String(format: "%.0f%%", $0 * 100) } ?? "—"
                                )
                            }
                        }
                        .padding(.vertical, 5)
                    }
                }
            }
        }
        .cardStyle()
    }

    private func provenanceSection(_ forecasts: [Team1SimulatorForecast]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionHeader("Forecast evidence", subtitle: "Model and source information attached to the latest batch")
            if let latest = forecasts.first {
                evidenceLine("Mode", latest.dataMode)
                evidenceLine("Source", Fmt.source(latest.dataSource))
                evidenceLine("Model", "\(Fmt.simulatorModel(latest.modelName)) v\(latest.modelVersion)")
                evidenceLine("Run ID", latest.modelRunId)
                evidenceLine("Issued", DateParser.shortDate(latest.issuedAt))
                evidenceLine("Origin", DateParser.shortDate(latest.origin))
                evidenceLine("Calibration", latest.calibrationMethod)
                evidenceLine("Batch stored", summary.map { "\($0.forecastsCount) forecasts" } ?? "Unavailable")
            } else {
                Text("Forecast provenance is not available yet.")
                    .font(.subheadline)
                    .foregroundStyle(AppTheme.muted)
            }
        }
        .cardStyle()
    }

    private var explainabilityLimit: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Explainability status", systemImage: "sparkles")
                .font(.headline.bold())
                .foregroundStyle(AppTheme.text)
            Text("This simulator feed has no feature-attribution or TRANSFER / LOCAL / ABSTAIN explanation payload. The screen does not invent SHAP values, feature contributions, or a transfer gate decision. Model version and calibration evidence above identify the forecast being shown.")
                .font(.subheadline)
                .foregroundStyle(AppTheme.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var waitingForSimulator: some View {
        VStack(alignment: .leading, spacing: 10) {
            EmptyState(
                title: "No simulator readings yet",
                message: "Start the forecast service in a Terminal on your Mac. It will load its packaged test history, then add a simulated hour each minute.",
                symbol: "antenna.radiowaves.left.and.right"
            )
            Text("Terminal command")
                .font(.caption.bold())
                .foregroundStyle(AppTheme.muted)
            Text("python simulator/team1_simulator_service.py --organization OTHERCOMPANY")
                .font(.system(.caption, design: .monospaced))
                .textSelection(.enabled)
                .padding(11)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(AppTheme.background)
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        }
        .cardStyle()
    }

    private func legend(_ title: String, color: Color) -> some View {
        HStack(spacing: 5) {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(title).foregroundStyle(AppTheme.muted)
        }
    }

    private func quantile(_ title: String, _ value: Double) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2).foregroundStyle(AppTheme.muted)
            Text(String(format: "%.2f", value))
                .font(.caption.weight(.semibold).monospacedDigit())
                .foregroundStyle(AppTheme.text)
        }
    }

    private func metricCell(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2).foregroundStyle(AppTheme.muted)
            Text(value).font(.caption.weight(.semibold).monospacedDigit())
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func evidenceLine(_ title: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Text(title)
                .font(.caption.weight(.semibold))
                .foregroundStyle(AppTheme.muted)
                .frame(minWidth: 86, alignment: .leading)
            Text(value)
                .font(.caption)
                .foregroundStyle(AppTheme.text)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
