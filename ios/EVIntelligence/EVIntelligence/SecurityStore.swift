import Foundation
import SwiftUI

/// v20.2 EVision Security Center state. Talks only to /api/v1/security/* with the signed-in user's session token. The
/// backend derives the workspace from that token (never from a parameter the app sends), so every answer is already
/// scoped to KU, Mall or External Research. The app never holds a device secret, device token or signing key.
@MainActor
final class SecurityStore: ObservableObject {
    @Published var badge: SecBadge?
    @Published var overview: LoadState<SecOverview> = .idle
    @Published var incidents: LoadState<SecIncidentList> = .idle
    @Published var events: LoadState<SecEventList> = .idle
    @Published var advisories: LoadState<SecEventList> = .idle
    @Published var quarantine: LoadState<SecQuarantineList> = .idle
    @Published var incidentAnalytics: LoadState<SecIncidentAnalytics> = .idle
    @Published var activityAnalytics: LoadState<SecActivityAnalytics> = .idle
    @Published var logs: LoadState<SecLogList> = .idle
    @Published var devices: LoadState<SecDeviceList> = .idle
    @Published var gate: LoadState<SecGate> = .idle
    @Published var research: LoadState<SecResearch> = .idle
    @Published var integrity: LoadState<SecForecastIntegrity> = .idle
    @Published var inputDetail: [Int: SecForecastInputDetail] = [:]
    @Published var lab: LoadState<SecLabInfo> = .idle
    @Published var demoRuns: LoadState<SecDemoRunList> = .idle
    @Published var demo: LoadState<SecDemoRun> = .idle
    @Published var verification: [Int: SecVerification] = [:]
    @Published var demoRunning = false
    @Published var actionError: String?
    @Published var lastRefresh: Date?

    // Shared reporting period (Overview + Analytics): 24h | 7d | 30d | 90d
    @Published var period: String = "7d" {
        didSet { if oldValue != period && !resetting { Task { await refreshOverview(); await refreshAnalytics() } } }
    }
    // Analytics data scope: operational | test (Test Lab records are always labelled and never mixed in)
    @Published var analyticsScope: String = "operational" { didSet { if oldValue != analyticsScope && !resetting { Task { await refreshAnalytics() } } } }
    // Incidents: open | resolved | all
    @Published var incidentStatus: String = "open" { didSet { if oldValue != incidentStatus && !resetting { Task { await refreshIncidents() } } } }
    // Quarantine scope: operational | test | all
    @Published var quarantineScope: String = "operational" { didSet { if oldValue != quarantineScope && !resetting { Task { await refreshQuarantine() } } } }

    // Audit Trail filters
    @Published var auditScope: String = "operational"     // operational | test | all
    @Published var auditPeriod: String = "30d"             // 24h | 7d | 30d | 90d | all
    @Published var auditClass: String = "ALL"              // VIOLATION | ADVISORY | ACCESS | INFORMATIONAL | TEST
    @Published var auditSeverity: String = "ALL"
    @Published var auditVerdict: String = "ALL"            // accepted | flagged | quarantined | duplicate | failed | passed | info
    @Published var auditChannel: String = "ALL"
    @Published var auditReview: String = "ALL"             // OPEN | REVIEWED | RESOLVED
    @Published var auditSource: String = ""                // device / charger text match

    private var pollTask: Task<Void, Never>?
    private var resetting = false

    private var baseURL: String {
        UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
    }

    /// Navigation badge: distinct OPEN incidents in which something was REJECTED (operational only). Advisory anomalies,
    /// informational events, resolved incidents and Test Lab events are deliberately not counted (rule from /badge).
    var badgeCount: Int { badge?.count ?? overview.value?.badge.count ?? 0 }

    func startPolling() {
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refreshBadge()
                try? await Task.sleep(nanoseconds: 15_000_000_000)
            }
        }
    }

    func stopPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    func reset() {
        stopPolling()
        resetting = true
        defer { resetting = false }
        badge = nil
        overview = .idle; incidents = .idle; events = .idle; advisories = .idle; quarantine = .idle
        incidentAnalytics = .idle; activityAnalytics = .idle; logs = .idle; devices = .idle; gate = .idle
        research = .idle; integrity = .idle; inputDetail = [:]; lab = .idle; demoRuns = .idle; demo = .idle; verification = [:]
        actionError = nil; demoRunning = false
        period = "7d"; analyticsScope = "operational"; incidentStatus = "open"; quarantineScope = "operational"
        auditScope = "operational"; auditPeriod = "30d"; auditClass = "ALL"; auditSeverity = "ALL"; auditVerdict = "ALL"
        auditChannel = "ALL"; auditReview = "ALL"; auditSource = ""
    }

    // MARK: Loading

    func refreshBadge() async {
        if case .success(let b) = await get(SecBadge.self, "/api/v1/security/badge") { badge = b }
    }

    func refreshOverview() async {
        assign(await get(SecOverview.self, "/api/v1/security/overview", [URLQueryItem(name: "period", value: period)]), to: \.overview)
        if let b = overview.value?.badge { badge = b }
        lastRefresh = Date()
    }

    func refreshIncidents() async {
        assign(await get(SecIncidentList.self, "/api/v1/security/incidents", [URLQueryItem(name: "status", value: incidentStatus)]), to: \.incidents)
        if let b = incidents.value?.badge { badge = b }
    }

    /// Advisory anomalies awaiting review (operational only) — listed separately from violations.
    func refreshAdvisories() async {
        assign(await get(SecEventList.self, "/api/v1/security/events",
                         [URLQueryItem(name: "scope", value: "operational"), URLQueryItem(name: "incident_class", value: "ADVISORY"),
                          URLQueryItem(name: "review", value: "OPEN"), URLQueryItem(name: "limit", value: "50")]), to: \.advisories)
    }

    /// Query items shared by the Audit Trail list and its export (same filters → same rows).
    var auditQuery: [URLQueryItem] {
        var q = [URLQueryItem(name: "scope", value: auditScope)]
        if let from = Self.periodStart(auditPeriod) { q.append(URLQueryItem(name: "from", value: from)) }
        if auditClass != "ALL" { q.append(URLQueryItem(name: "incident_class", value: auditClass)) }
        if auditSeverity != "ALL" { q.append(URLQueryItem(name: "severity", value: auditSeverity)) }
        if auditVerdict != "ALL" { q.append(URLQueryItem(name: "verdict", value: auditVerdict)) }
        if auditChannel != "ALL" { q.append(URLQueryItem(name: "channel", value: auditChannel)) }
        if auditReview != "ALL" { q.append(URLQueryItem(name: "review", value: auditReview)) }
        let src = auditSource.trimmingCharacters(in: .whitespaces)
        if !src.isEmpty { q.append(URLQueryItem(name: "source", value: src)) }
        return q
    }

    func refreshEvents() async {
        assign(await get(SecEventList.self, "/api/v1/security/events", auditQuery + [URLQueryItem(name: "limit", value: "300")]), to: \.events)
    }

    func refreshQuarantine() async {
        assign(await get(SecQuarantineList.self, "/api/v1/security/quarantine",
                         [URLQueryItem(name: "scope", value: quarantineScope), URLQueryItem(name: "limit", value: "300")]), to: \.quarantine)
    }

    func refreshAnalytics() async {
        let p = [URLQueryItem(name: "period", value: period), URLQueryItem(name: "scope", value: analyticsScope)]
        async let i = get(SecIncidentAnalytics.self, "/api/v1/security/analytics/incidents", p)
        async let a = get(SecActivityAnalytics.self, "/api/v1/security/analytics/activity", p)
        let (ri, ra) = await (i, a)
        assign(ri, to: \.incidentAnalytics)
        assign(ra, to: \.activityAnalytics)
    }

    func refreshLogs(channel: String? = nil) async {
        var q = [URLQueryItem(name: "limit", value: "400"), URLQueryItem(name: "scope", value: auditScope)]
        if let channel, channel != "ALL" { q.append(URLQueryItem(name: "channel", value: channel)) }
        assign(await get(SecLogList.self, "/api/v1/security/logs", q), to: \.logs)
    }

    func refreshDevices() async {
        assign(await get(SecDeviceList.self, "/api/v1/security/devices"), to: \.devices)
    }

    func refreshGate() async {
        assign(await get(SecGate.self, "/api/v1/security/gate"), to: \.gate)
    }

    func refreshResearch() async {
        if research.value != nil { return }
        assign(await get(SecResearch.self, "/api/v1/security/research"), to: \.research)
    }

    func refreshIntegrity() async {
        assign(await get(SecForecastIntegrity.self, "/api/v1/security/forecast-integrity"), to: \.integrity)
    }

    func loadInputDetail(_ id: Int) async {
        if case .success(let d) = await get(SecForecastInputDetail.self, "/api/v1/security/forecast-inputs/\(id)") { inputDetail[id] = d }
    }

    func refreshLab() async {
        assign(await get(SecLabInfo.self, "/api/v1/security/lab"), to: \.lab)
        assign(await get(SecDemoRunList.self, "/api/v1/security/demo/runs"), to: \.demoRuns)
        if demo.value == nil, let latest = demoRuns.value?.runs.first(where: { $0.status == "COMPLETED" }) {
            await loadDemo(latest.runId)
        }
    }

    func loadDemo(_ runId: Int) async {
        assign(await get(SecDemoRun.self, "/api/v1/security/demo/runs/\(runId)"), to: \.demo)
    }

    func eventDetail(_ id: Int) async -> Result<SecEventDetail, Error> {
        await get(SecEventDetail.self, "/api/v1/security/events/\(id)")
    }

    // MARK: Actions

    /// Marks an investigation; the backend applies it to every linked record of the same reading (one incident).
    func review(_ id: Int, status: String, note: String) async -> Bool {
        do {
            _ = try await APIClient.shared.sendData(baseURL: baseURL, path: "/api/v1/security/events/\(id)/review", method: "PATCH",
                                                   body: SecReviewRequest(status: status, note: note))
            actionError = nil
            await refreshIncidents()
            await refreshAdvisories()
            await refreshOverview()
            return true
        } catch {
            actionError = message(error)
            return false
        }
    }

    func verify(_ id: Int) async {
        do {
            let data = try await APIClient.shared.postData(baseURL: baseURL, path: "/api/v1/security/forecast-inputs/\(id)/verify", body: SecEmpty())
            let res = try KUDecoder.decoder.decode(SecVerifyResponse.self, from: data)
            verification[id] = res.verification
            actionError = nil
            await refreshIntegrity()
        } catch {
            actionError = message(error)
        }
    }

    /// v21.0: re-verifies the operational forecast's input fingerprint against the stored historical records (audited).
    func verifyOperational() async {
        do {
            _ = try await APIClient.shared.postData(baseURL: baseURL, path: "/api/v1/security/forecast-integrity/verify", body: SecEmpty())
            actionError = nil
            await refreshIntegrity()
        } catch {
            actionError = message(error)
        }
    }

    /// Guided sequence (scenario nil) or one scenario on its own (key from the lab's scenario options).
    func runDemo(scenario: String? = nil) async {
        demoRunning = true
        defer { demoRunning = false }
        do {
            let data = try await APIClient.shared.postDataLong(baseURL: baseURL, path: "/api/v1/security/demo/run",
                                                               body: SecDemoRequest(scenario: scenario))
            demo = .loaded(try KUDecoder.decoder.decode(SecDemoRun.self, from: data))
            actionError = nil
            await refreshLab()
            await refreshBadge()
        } catch {
            actionError = message(error)
        }
    }

    /// Redacted audit export (the backend whitelists fields; no token, signature, secret or password is ever included).
    /// Writes the file to the temporary directory and returns its URL for the share sheet.
    func exportAudit(format: String) async -> URL? {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: "/api/v1/security/audit/export",
                                                          query: auditQuery + [URLQueryItem(name: "format", value: format)])
            let stamp = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "")
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("evision-security-audit-\(stamp).\(format)")
            try data.write(to: url, options: .atomic)
            actionError = nil
            return url
        } catch {
            actionError = message(error)
            return nil
        }
    }

    // MARK: Plumbing

    static func periodStart(_ period: String) -> String? {
        let hours: Double
        switch period {
        case "24h": hours = 24
        case "7d": hours = 24 * 7
        case "30d": hours = 24 * 30
        case "90d": hours = 24 * 90
        default: return nil
        }
        return ISO8601DateFormatter().string(from: Date().addingTimeInterval(-hours * 3600))
    }

    private func assign<T>(_ result: Result<T, Error>, to keyPath: ReferenceWritableKeyPath<SecurityStore, LoadState<T>>) {
        switch result {
        case .success(let value): self[keyPath: keyPath] = .loaded(value)
        case .failure(let error):
            // Leaving a screen cancels its loads; that showed "Backend connection failed: cancelled" on the next screen.
            if APIError.isCancellation(error) { return }
            if self[keyPath: keyPath].value == nil { self[keyPath: keyPath] = .failed(message(error)) }
            actionError = message(error)
        }
    }

    private func get<T: Decodable>(_ type: T.Type, _ path: String, _ query: [URLQueryItem] = []) async -> Result<T, Error> {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: path, query: query)
            return .success(try KUDecoder.decoder.decode(type, from: data))
        } catch let error as DecodingError {
            return .failure(APIError.decoding(error))
        } catch {
            return .failure(error)
        }
    }

    private func message(_ error: Error) -> String {
        (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
    }
}
