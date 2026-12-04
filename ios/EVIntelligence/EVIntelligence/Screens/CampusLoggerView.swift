import Charts
import SwiftUI

struct CampusLoggerStatus: Decodable {
    struct Circuit: Decodable, Identifiable { let id: String; let label: String }
    struct Hour: Decodable, Identifiable {
        let timestamp: String
        let energy_kwh: Double?
        let complete: Bool
        let received: Int
        let expected: Int
        var id: String { timestamp }
        var date: Date { ISO8601DateFormatter().date(from: timestamp) ?? .distantPast }
    }
    let campus: String
    let campus_name: String
    let state: String
    let status_label: String
    let message: String
    let source_label: String
    let is_test_data: Bool
    let configured: Bool
    let last_sync: String?
    let last_reading: String?
    let latest_average_kw: Double?
    let energy_kwh: Double?
    let window_label: String
    let complete_hours: Int
    let missing_intervals: Int
    let rejected_records: Int
    let circuits: [Circuit]
    let hours: [Hour]
    let forecast_status: String
    let poll_interval_minutes: Int
}

/// Same entry point in KU Home and Settings. No cloud secrets live on the iPad.
struct CampusLoggerLink: View {
    var body: some View {
        NavigationLink { CampusLoggerView() } label: {
            HStack(spacing: DS.Spacing.m) {
                Image(systemName: "waveform.path.ecg").font(.title2).foregroundStyle(DS.Palette.teal)
                VStack(alignment: .leading, spacing: 4) {
                    Text("Campus logger readings").font(.headline).foregroundStyle(DS.Palette.ink)
                    Text("Main & SAN · connection status and measured energy")
                        .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    Text("Separate from virtual operations and monthly records")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
                Spacer()
                Image(systemName: "chevron.right").foregroundStyle(DS.Palette.inkTertiary)
            }
            .frame(minHeight: 60)
            .dsCard()
        }
        .buttonStyle(.plain)
    }
}

struct CampusLoggerView: View {
    @EnvironmentObject private var app: AppState
    @Environment(\.scenePhase) private var scenePhase
    @State private var campus = "MAIN"
    @State private var preview = false
    @State private var status: CampusLoggerStatus?
    @State private var error: String?
    @State private var syncing = false
    @State private var syncMessage: String?

    private var requestKey: String { "\(campus)|\(preview)|\(app.apiBaseURL)|\(app.organizationCode)" }
    private let dubai = TimeZone(identifier: "Asia/Dubai")!

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                Picker("Campus", selection: $campus) {
                    Text("Main Campus").tag("MAIN")
                    Text("SAN Campus").tag("SAN")
                }.pickerStyle(.segmented)
                Toggle("Test data preview", isOn: $preview)
                if preview {
                    WarningBanner(tone: .warning, title: "TEST DATA — SYNTHETIC",
                                  message: "These sample readings test the screen and data handling. They are not measurements from Main or SAN and are never saved as live data.")
                }
                if let error {
                    WarningBanner(tone: .critical, title: "Could not load logger status", message: error)
                    Button("Try again") { Task { await refresh(key: requestKey) } }.buttonStyle(.bordered)
                }
                if let s = status, s.campus == campus, s.is_test_data == preview {
                    connection(s)
                    readings(s)
                    coverage(s)
                } else if error == nil {
                    LoadingCard(message: "Checking campus logger…")
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 1100)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background)
        .navigationTitle("Campus logger")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await refresh(key: requestKey) }
        .task(id: requestKey) {
            status = nil
            error = nil
            syncMessage = nil
            let key = requestKey
            await refresh(key: key)
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(60)) } catch { return }
                if scenePhase == .active { await refresh(key: key) }
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await refresh(key: requestKey) } }
        }
    }

    private func connection(_ s: CampusLoggerStatus) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader(s.campus_name, subtitle: "Smappee monitoring", symbol: "sensor")
                Spacer()
                StatusBadge(text: s.status_label,
                            tone: s.state == "RECEIVING" ? .healthy : .warning)
            }
            Text(s.message).font(.body).fixedSize(horizontal: false, vertical: true)
            Text(s.source_label).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            KeyValueRow(label: "Latest interval ended", value: timeLabel(s.last_reading))
            KeyValueRow(label: "Last cloud sync", value: timeLabel(s.last_sync))
            Text("Times shown in UAE time. The server checks the cloud every \(s.poll_interval_minutes) minutes; refreshing this screen reads stored data.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            if !preview {
                Button {
                    Task { await sync() }
                } label: {
                    HStack {
                        Label("Sync now", systemImage: "arrow.triangle.2.circlepath")
                        if syncing { ProgressView() }
                    }
                }
                .buttonStyle(.bordered)
                .disabled(!s.configured || syncing)
            }
            if let syncMessage { Text(syncMessage).font(.caption).foregroundStyle(DS.Palette.inkSecondary) }
        }.dsCard()
    }

    private func readings(_ s: CampusLoggerStatus) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            SectionHeader(preview ? "Sample energy history" : "Measured energy history",
                          subtitle: s.window_label, symbol: "chart.bar")
            HStack(alignment: .top, spacing: DS.Spacing.l) {
                MetricTile(label: preview ? "Sample energy" : "Received energy",
                           value: number(s.energy_kwh), unit: "kWh",
                           caption: "Partial total if intervals are missing")
                MetricTile(label: "Latest 5-minute average power",
                           value: number(s.latest_average_kw), unit: "kW",
                           caption: "Average over an interval; not instantaneous power")
            }
            if s.hours.contains(where: { $0.complete }) {
                Chart(s.hours) { hour in
                    if let energy = hour.energy_kwh, hour.complete {
                        BarMark(x: .value("Hour", hour.date, unit: .hour), y: .value("Energy (kWh)", energy))
                            .foregroundStyle(preview ? Color.orange : DS.Palette.teal)
                    }
                }
                .chartXScale(domain: (s.hours.first?.date ?? .now)...((s.hours.last?.date ?? .now).addingTimeInterval(3600)))
                .chartXAxis {
                    AxisMarks(values: .stride(by: .hour, count: 6)) { _ in
                        AxisGridLine()
                        AxisValueLabel(format: .dateTime.hour())
                    }
                }
                .chartYAxisLabel("kWh per completed hour")
                .frame(height: 220)
                .environment(\.timeZone, dubai)
                .accessibilityLabel(preview ? "Synthetic hourly energy chart" : "Measured hourly energy chart")
            } else {
                Text("No complete hourly measurements yet.")
                    .frame(maxWidth: .infinity, minHeight: 130)
                    .foregroundStyle(DS.Palette.inkSecondary)
            }
            Text("Only hours with all 12 five-minute intervals for every configured circuit are plotted. Gaps mean unavailable data, not zero consumption.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }.dsCard()
    }

    private func coverage(_ s: CampusLoggerStatus) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Coverage & quality", subtitle: "Selected circuits only", symbol: "checkmark.shield")
            KeyValueRow(label: "Complete hours", value: "\(s.complete_hours) of 24")
            KeyValueRow(label: "Missing circuit intervals", value: s.circuits.isEmpty ? "Not configured" : "\(s.missing_intervals)")
            KeyValueRow(label: "Validation rejections", value: "\(s.rejected_records)")
            if s.circuits.isEmpty {
                Text("The installer must confirm which circuits are monitored at this campus.")
            }
            ForEach(s.circuits) { circuit in Label(circuit.label, systemImage: "bolt.horizontal.circle") }
            Text("A circuit reading does not establish charger occupancy, vehicle count, total campus demand or feeder capacity.")
                .font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            Text(s.forecast_status).font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }.dsCard()
    }

    private func refresh(key: String) async {
        guard app.isKU else { return }
        let requestedCampus = campus
        let requestedPreview = preview
        do {
            let value = try await APIClient.shared.get(CampusLoggerStatus.self, baseURL: app.apiBaseURL,
                path: "/api/v1/ku/logger/status", query: [URLQueryItem(name: "campus", value: requestedCampus),
                                                       URLQueryItem(name: "preview", value: requestedPreview ? "true" : "false")])
            guard !Task.isCancelled, key == requestKey else { return }
            status = value
            error = nil
        } catch {
            guard !Task.isCancelled, key == requestKey else { return }
            // Do not leave an old healthy status or measurements visible after a failed refresh.
            status = nil
            self.error = error.localizedDescription
        }
    }

    private func sync() async {
        let key = requestKey
        let requestedCampus = campus
        syncing = true
        defer { syncing = false }
        struct Empty: Encodable {}
        struct Reply: Decodable { let message: String }
        do {
            let data = try await APIClient.shared.postDataLong(baseURL: app.apiBaseURL, path: "/api/v1/ku/logger/sync",
                query: [URLQueryItem(name: "campus", value: requestedCampus)], body: Empty(), timeout: 90)
            let reply = try JSONDecoder().decode(Reply.self, from: data)
            guard key == requestKey else { return }
            syncMessage = reply.message
        } catch {
            guard key == requestKey else { return }
            syncMessage = error.localizedDescription
        }
        await refresh(key: key)
    }

    private func number(_ value: Double?) -> String {
        value.map { String(format: "%.2f", $0) } ?? "Unavailable"
    }

    private func timeLabel(_ value: String?) -> String {
        guard let value, let date = ISO8601DateFormatter().date(from: value) else { return "No reading yet" }
        let f = DateFormatter()
        f.timeZone = dubai
        f.dateFormat = "d MMM, HH:mm 'UAE'"
        return f.string(from: date)
    }
}
