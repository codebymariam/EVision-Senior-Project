import Foundation
import SwiftUI

/// v21.0: the same 13 modules in every workspace.
enum MainTab: String, CaseIterable, Hashable, Identifiable {
    case home, activity, insights, forecasting, infrastructure, decisions, tariffs, finance, sustainability
    case security, securityLab, alerts, settings

    var id: String { rawValue }

    var title: String {
        switch self {
        case .home: return "Home"
        case .activity: return "Activity"
        case .insights: return "Insights"
        case .forecasting: return "Forecasting"
        case .infrastructure: return "Infrastructure"
        case .decisions: return "Decisions"
        case .tariffs: return "Tariffs"
        case .finance: return "Finance"
        case .sustainability: return "Sustainability"
        case .security: return "Security Center"
        case .securityLab: return "Security Test Lab"
        case .alerts: return "Alerts"
        case .settings: return "Settings"
        }
    }

    var symbol: String {
        switch self {
        case .home: return "house"
        case .activity: return "bolt.car"
        case .insights: return "lightbulb"
        case .forecasting: return "chart.line.uptrend.xyaxis"
        case .infrastructure: return "ev.charger"
        case .decisions: return "arrow.triangle.branch"
        case .tariffs: return "tag"
        case .finance: return "banknote"
        case .sustainability: return "leaf"
        case .security: return "lock.shield"
        case .securityLab: return "testtube.2"
        case .alerts: return "bell.badge"
        case .settings: return "gearshape"
        }
    }

    /// Sidebar groups (iPad landscape).
    static let groups: [(title: String, tabs: [MainTab])] = [
        ("Overview", [.home, .activity, .alerts]),
        ("Analyse", [.insights, .forecasting, .infrastructure, .decisions]),
        ("Commercial", [.tariffs, .finance, .sustainability]),
        ("Security", [.security, .securityLab]),
        ("System", [.settings]),
    ]

    /// Compact width (iPhone / Split View): the first four modules in the tab bar; the rest under "More".
    static let compactPrimary: [MainTab] = [.home, .activity, .alerts, .security]
}

/// Sign-in failure categories. Classification only; the error text itself is unchanged.
enum LoginErrorKind: Equatable {
    case credentials   // HTTP 401/403: wrong email, password or workspace
    case connection    // no answer from the server (URL, Wi-Fi, backend not running)
    case server        // the server answered with another error
    case sessionExpired // a saved sign-in the server no longer accepts (sign-ins last 8 hours)

    init(_ error: Error) {
        if let api = error as? APIError {
            switch api {
            case .invalidURL, .transport: self = .connection
            case .badResponse(let status, _): self = (status == 401 || status == 403) ? .credentials : .server
            case .decoding: self = .server
            }
        } else if error is URLError {
            self = .connection
        } else {
            self = .server
        }
    }
}

@MainActor
final class AppState: ObservableObject {
    // No private IP is hard-coded. On a physical iPad enter http://<MAC_LAN_IP>:8000
    // in Settings (the Mac backend must listen on 0.0.0.0). 127.0.0.1 only works
    // in the iOS Simulator running on the same Mac.
    @AppStorage("apiBaseURL") var apiBaseURL: String = "http://127.0.0.1:8000"
    @AppStorage("demoMode") var demoMode: Bool = true
    @AppStorage("authToken") private var authToken: String = ""
    @AppStorage("accountEmail") private(set) var accountEmail: String = ""
    @AppStorage("organizationCode") private(set) var organizationCode: String = ""
    @AppStorage("organizationName") private(set) var organizationName: String = ""

    // Saved with the sign-in: as a plain @Published value it fell back to "KU_MAIN" whenever the app reopened signed in,
    // so Account & settings showed the KU site for the Mall, Bus Station and Government Agency workspaces.
    @AppStorage("siteId") var siteId: String = "KU_MAIN"
    @Published var isLoading = false
    @Published var lastError: String?
    @Published var isOnline = false
    @Published var syntheticReplayRunning = false
    @Published var syntheticReplayIndex = 0
    @Published var syntheticReplayInterval = 0.5
    @Published var lastSyntheticRow: SyntheticReplayRow?
    @Published var isLoggingIn = false
    @Published var loginError: String?
    /// What kind of sign-in failure `loginError` describes (drives the login screen's error state).
    @Published var loginErrorKind: LoginErrorKind?
    @Published var popupAlert: DashboardAlert?
    @Published var liveDataPaused = false
    @Published var lastUpdatedAt: Date?

    var isAuthenticated: Bool { !authToken.isEmpty }
    /// Internal tenant ID stays OTHERCOMPANY (routing/auth); the user-facing name is External Research.
    var isExternalResearch: Bool { organizationCode == "OTHERCOMPANY" }
    /// v21.0: the Mall workspace holds RECORDED historical sessions (China, Shopping Mall category). The v20 simulated Mall
    /// is retired; its screens are no longer reachable from navigation.
    var isMall: Bool { organizationCode == "MALL" }
    var isKU: Bool { organizationCode == "KU" }
    /// Mall, Bus Station and Government Agency: recorded charging sessions (historical dataset), served by /api/v1/platform.
    var isSessionWorkspace: Bool { ["MALL", "BUS_STATION", "GOV_AGENCY"].contains(organizationCode) }
    var organizationDisplayName: String {
        WorkspaceOption.all.first(where: { $0.code == organizationCode })?.title ?? (organizationName.isEmpty ? organizationCode : organizationName)
    }
    var databaseLabel: String {
        switch organizationCode {
        case "KU": return "evision_ku · Khalifa University (protected)"
        case "OTHERCOMPANY": return "evision_othercompany · External Research"
        case "MALL": return "evision_mall_history · Mall (historical sessions, read-only)"
        case "BUS_STATION": return "evision_bus_station · Bus Station (historical sessions, read-only)"
        case "GOV_AGENCY": return "evision_government_agency · Government Agency (historical sessions, read-only)"
        default: return "Database"
        }
    }
    var workspaceTint: Color { WorkspaceOption.all.first(where: { $0.code == organizationCode })?.tint ?? DS.Palette.teal }

    /// Evidence mode of the newest KU reading, as declared by its source.
    var latestKUDataMode: DataModeKind {
        DataModeKind.from(measurements.first?.dataMode)
    }

    @Published var selectedTab: MainTab = .home
    @Published var kuInfrastructure: KUInfrastructureResponse?
    @Published var alertsLoadError: String?
    @Published var quarantineLoadError: String?
    @Published var alertsLoadedAt: Date?

    @Published var summary: PlatformSummary?
    @Published var measurements: [Measurement] = []
    @Published var forecast: Forecast?
    @Published var optimization: Optimization?
    @Published var alerts: [SecurityAlert] = []
    @Published var quarantine: [QuarantinedMeasurement] = []
    @Published var evidence: EvidencePassport?
    @Published var timeSeries: [DemandPeriod: [TimeSeriesPoint]] = [:]
    @Published var team1SimulatorSummary: Team1SimulatorSummary?
    @Published var team1SimulatorHours: [Team1SimulatorHour] = []
    @Published var team1SimulatorEvaluation: Team1SimulatorEvaluation?
    @Published var team1SimulatorError: String?
    @Published var isRefreshingTeam1 = false
    @Published var team1LastUpdatedAt: Date?

    private var refreshTask: Task<Void, Never>?
    private var shownPopupIDs: Set<String> = []

    init() {
        // v18.1: bundled demo values are never loaded into live state. The
        // app shows real backend data, or an explicit empty/unavailable state.
        demoMode = false
        clearLiveState()
        if organizationCode == "OTHERCOMPANY" {
            siteId = "OTHERCOMPANY_MAIN"
        }
        if !authToken.isEmpty {
            Task { await APIClient.shared.setAuthToken(authToken) }
        }
    }

    /// Never let bundled demo values masquerade as backend data.
    func clearLiveState() {
        summary = nil
        measurements = []
        forecast = nil
        optimization = nil
        alerts = []
        quarantine = []
        evidence = nil
        timeSeries = [:]
        alertsLoadError = nil
        quarantineLoadError = nil
        alertsLoadedAt = nil
        lastUpdatedAt = nil
        kuInfrastructure = nil
    }

    func login(email: String, password: String, organization: String) async -> Bool {
        isLoggingIn = true
        loginError = nil
        loginErrorKind = nil
        defer { isLoggingIn = false }

        do {
            await APIClient.shared.setAuthToken(nil)
            let response = try await APIClient.shared.post(
                LoginResponse.self,
                baseURL: apiBaseURL,
                path: "/api/v1/auth/login",
                body: LoginRequest(
                    email: email.trimmingCharacters(in: .whitespacesAndNewlines),
                    password: password,
                    organization: organization
                )
            )
            // Give the API client the token before the UI switches to the
            // signed-in screens, so their first requests are authenticated.
            await APIClient.shared.setAuthToken(response.accessToken)
            authToken = response.accessToken
            accountEmail = response.email
            organizationCode = response.organization
            organizationName = response.organizationName
            siteId = response.siteId
            demoMode = false
            clearLiveState()
            await APIClient.shared.setAuthToken(response.accessToken)
            await refreshAll()
            objectWillChange.send()
            return true
        } catch {
            loginError = error.localizedDescription
            loginErrorKind = LoginErrorKind(error)
            await APIClient.shared.setAuthToken(nil)
            return false
        }
    }

    func logout() {
        stopAutoRefresh()
        stopSyntheticReplay()
        authToken = ""
        accountEmail = ""
        organizationCode = ""
        organizationName = ""
        loginError = nil
        loginErrorKind = nil
        team1SimulatorSummary = nil
        team1SimulatorHours = []
        team1SimulatorEvaluation = nil
        team1SimulatorError = nil
        team1LastUpdatedAt = nil
        clearLiveState()
        isOnline = false
        Task { await APIClient.shared.setAuthToken(nil) }
        objectWillChange.send()
    }

    /// The saved sign-in was refused (it is older than the server's 8-hour limit, or the server's secret changed). That is
    /// not a connection problem: go back to the sign-in screen and say why, instead of "Backend unreachable".
    func endExpiredSession(_ error: Error) {
        logout()
        loginError = error.localizedDescription
        loginErrorKind = .sessionExpired
    }

    func startAutoRefresh() {
        refreshTask?.cancel()
        refreshTask = Task {
            while !Task.isCancelled {
                if !liveDataPaused {
                    await refreshAll()
                }
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    func stopAutoRefresh() {
        refreshTask?.cancel()
        refreshTask = nil
    }

    /// Attaches the saved sign-in token before the first request. init() does this in a detached Task, so when the app
    /// reopens already signed in, the main screen's first requests could leave without it and be refused (HTTP 401).
    func applySavedToken() async {
        if isAuthenticated { await APIClient.shared.setAuthToken(authToken) }
    }

    func refreshAll() async {
        guard isAuthenticated else { return }
        await APIClient.shared.setAuthToken(authToken)
        isLoading = true
        defer { isLoading = false }

        // Health first. Every later request is independent so one failing
        // endpoint never wipes the others or turns into a false "0".
        do {
            let health = try await APIClient.shared.get(HealthResponse.self, baseURL: apiBaseURL, path: "/api/v1/health")
            isOnline = health.database == "connected"
            lastError = isOnline ? nil : "Database \(health.database ?? "unavailable")"
        } catch APIError.badResponse(let status, let detail) where status == 401 {
            endExpiredSession(APIError.badResponse(status, detail))
            return
        } catch {
            isOnline = false
            lastError = error.localizedDescription
        }

        if isSessionWorkspace {
            // Mall / Bus Station / Government Agency are served by /api/v1/platform (PlatformStore); the KU / External
            // Research endpoints refuse their token.
            lastUpdatedAt = Date()
            return
        }

        let siteQuery = [URLQueryItem(name: "site_id", value: siteId)]
        do {
            alerts = try await APIClient.shared.get(
                [SecurityAlert].self, baseURL: apiBaseURL, path: "/api/v1/alerts",
                query: siteQuery + [URLQueryItem(name: "limit", value: "200")]
            )
            alertsLoadError = nil
            alertsLoadedAt = Date()
        } catch {
            alertsLoadError = error.localizedDescription
        }
        do {
            quarantine = try await APIClient.shared.get(
                [QuarantinedMeasurement].self, baseURL: apiBaseURL, path: "/api/v1/quarantine",
                query: siteQuery + [URLQueryItem(name: "limit", value: "200")]
            )
            quarantineLoadError = nil
        } catch {
            quarantineLoadError = error.localizedDescription
        }

        if isExternalResearch {
            // External Research screens use ResearchStore; the legacy generic
            // telemetry endpoints are not the primary state for this tenant.
            lastUpdatedAt = Date()
            evaluateDashboardAlerts()
            return
        }

        if kuInfrastructure == nil {
            kuInfrastructure = try? await APIClient.shared.get(
                KUInfrastructureResponse.self, baseURL: apiBaseURL, path: "/api/v1/infrastructure/profile"
            )
        }
        if let value = try? await APIClient.shared.get(PlatformSummary.self, baseURL: apiBaseURL, path: "/api/v1/platform/summary", query: siteQuery) {
            summary = value
        }
        if let value = try? await APIClient.shared.get(
            [Measurement].self, baseURL: apiBaseURL, path: "/api/v1/measurements",
            query: siteQuery + [URLQueryItem(name: "limit", value: "100")]
        ) {
            measurements = value
        }
        forecast = (try? await APIClient.shared.get(Forecast?.self, baseURL: apiBaseURL, path: "/api/v1/forecasts/latest", query: siteQuery)) ?? nil
        optimization = (try? await APIClient.shared.get(Optimization?.self, baseURL: apiBaseURL, path: "/api/v1/optimizations/latest", query: siteQuery)) ?? nil
        evidence = (try? await APIClient.shared.get(EvidencePassport?.self, baseURL: apiBaseURL, path: "/api/v1/evidence/passport/latest", query: siteQuery)) ?? nil
        for period in DemandPeriod.allCases {
            if let rows = try? await APIClient.shared.get(
                [TimeSeriesPoint].self, baseURL: apiBaseURL, path: "/api/v1/measurements/timeseries",
                query: siteQuery + [URLQueryItem(name: "period", value: period.apiValue)]
            ) {
                timeSeries[period] = rows
            }
        }
        lastUpdatedAt = Date()
        evaluateDashboardAlerts()
    }

    func refreshTeam1Simulator() async {
        guard isAuthenticated else { return }
        guard organizationCode == "OTHERCOMPANY" else {
            team1SimulatorSummary = nil
            team1SimulatorHours = []
            team1SimulatorEvaluation = nil
            team1SimulatorError = nil
            return
        }

        isRefreshingTeam1 = true
        defer { isRefreshingTeam1 = false }

        do {
            async let summaryRequest: Team1SimulatorSummary = APIClient.shared.get(
                Team1SimulatorSummary.self,
                baseURL: apiBaseURL,
                path: "/api/v1/team1/simulator/summary",
                query: [URLQueryItem(name: "site_id", value: siteId)]
            )
            async let hoursRequest: [Team1SimulatorHour] = APIClient.shared.get(
                [Team1SimulatorHour].self,
                baseURL: apiBaseURL,
                path: "/api/v1/team1/simulator/hours",
                query: [
                    URLQueryItem(name: "site_id", value: siteId),
                    URLQueryItem(name: "limit", value: "168")
                ]
            )
            async let evaluationRequest: Team1SimulatorEvaluation = APIClient.shared.get(
                Team1SimulatorEvaluation.self,
                baseURL: apiBaseURL,
                path: "/api/v1/team1/simulator/evaluation",
                query: [URLQueryItem(name: "site_id", value: siteId)]
            )

            let (newSummary, newHours, newEvaluation) = try await (
                summaryRequest,
                hoursRequest,
                evaluationRequest
            )
            team1SimulatorSummary = newSummary
            team1SimulatorHours = newHours
            team1SimulatorEvaluation = newEvaluation
            team1SimulatorError = nil
            team1LastUpdatedAt = Date()
        } catch {
            team1SimulatorError = error.localizedDescription
        }
    }

    func dismissPopupAlert() {
        if let popupAlert {
            shownPopupIDs.insert(popupAlert.id)
        }
        popupAlert = nil
    }

    private func evaluateDashboardAlerts() {
        var candidates: [DashboardAlert] = []

        if let security = alerts.first(where: { $0.status != "RESOLVED" }) {
            candidates.append(
                DashboardAlert(
                    id: "security-\(security.id)",
                    title: security.alertType?.replacingOccurrences(of: "_", with: " ").capitalized
                        ?? "Suspicious or invalid data",
                    severity: security.severity ?? "HIGH",
                    symbol: "exclamationmark.shield.fill",
                    chargerOrSite: security.deviceId ?? security.siteId ?? siteId,
                    timestamp: security.timestamp ?? ISO8601DateFormatter().string(from: Date()),
                    reason: security.description ?? "A measurement failed security validation.",
                    recommendedAction: recommendedAction(for: security.alertType)
                )
            )
        }

        // v18: removed the v17 popups that inferred "capacity exceeded" from
        // P90 vs chargers x 120 kWh and from illustrative optimizer penalties;
        // those are not evidence of a real capacity problem.

        popupAlert = candidates.first { !shownPopupIDs.contains($0.id) }
    }

    private func recommendedAction(for alertType: String?) -> String {
        switch alertType?.uppercased() {
        case "POWER_OUT_OF_RANGE", "ABNORMALLY_HIGH_POWER":
            return "Verify the charger reading, inspect the logger, and keep this measurement quarantined."
        case "SUSPICIOUS_DATA", "INVALID_DATA", "REPLAY_ATTACK":
            return "Inspect the quarantined payload and confirm the device identity before restoring ingestion."
        case "OVERLOAD_RISK":
            return "Reduce concurrent charging or run the infrastructure planner to evaluate added capacity."
        case "CAPACITY_EXCEEDED":
            return "Compare forecast demand with installed capacity and review an INVEST recommendation."
        case "HIGH_CO2", "HIGH_CO2_EMISSIONS":
            return "Shift charging to a lower-carbon period and review renewable-energy availability."
        case "HIGH_UNCERTAINTY", "FORECAST_UNCERTAINTY":
            return "MONITOR longer, collect more local data, and recalibrate the forecast interval."
        default:
            return "Inspect the event in Security, verify the charger or logger, and follow the site response procedure."
        }
    }


    /// On-device DEMO replay of the bundled workbook. v18.1: rows are shown
    /// only on the workbook screen and are never inserted into the live
    /// measurements, summary or alerts (v17/v18 mixed them into live state).
    func ingestSyntheticReplayRow(_ row: SyntheticReplayRow) {
        lastSyntheticRow = row
    }


    func startSyntheticReplay() {
        guard !syntheticReplayRunning else { return }
        guard !SyntheticDataset.replay.isEmpty else { return }

        syntheticReplayRunning = true

        Task { @MainActor in
            while syntheticReplayRunning {
                if syntheticReplayIndex >= SyntheticDataset.replay.count {
                    syntheticReplayIndex = 0
                }

                let row = SyntheticDataset.replay[syntheticReplayIndex]
                ingestSyntheticReplayRow(row)
                syntheticReplayIndex += 1

                try? await Task.sleep(
                    for: .seconds(syntheticReplayInterval)
                )
            }
        }
    }

    func stopSyntheticReplay() {
        syntheticReplayRunning = false
    }

    func resetSyntheticReplay() {
        syntheticReplayRunning = false
        syntheticReplayIndex = 0
        lastSyntheticRow = nil
    }

    func runOptimization(
        currentChargers: Int,
        maxAdditional: Int,
        capacity: Double,
        chargerCost: Double,
        unservedPenalty: Double,
        overloadPenalty: Double,
        alpha: Double,
        riskWeight: Double,
        uncertaintyThreshold: Double
    ) async -> OptimizationRunResponse? {
        let body = OptimizationRequest(
            siteId: siteId,
            currentChargers: currentChargers,
            maxAdditionalChargers: maxAdditional,
            capacityKwhPerCharger: capacity,
            chargerCostAed: chargerCost,
            unservedPenaltyAedPerKwh: unservedPenalty,
            overloadPenaltyAed: overloadPenalty,
            riskAlpha: alpha,
            riskWeight: riskWeight,
            monitorUncertaintyThreshold: uncertaintyThreshold
        )

        do {
            let response = try await APIClient.shared.post(
                OptimizationRunResponse.self,
                baseURL: apiBaseURL,
                path: "/api/v1/optimize",
                body: body
            )
            await refreshAll()
            return response
        } catch {
            lastError = error.localizedDescription
            return nil
        }
    }
}
