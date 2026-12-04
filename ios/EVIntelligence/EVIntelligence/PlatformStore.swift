import Foundation
import SwiftUI

/// v21.0 — state for the 13 unified modules (identical in every workspace). Every value comes from /api/v1/platform/*;
/// the server derives the workspace from the sign-in token, so this store never sends a workspace code.
@MainActor
final class PlatformStore: ObservableObject {
    /// The data mode chosen in the header; every module follows it. v21.1: each sign-in opens on Virtual Operations, which the
    /// server starts or resumes automatically (no Start button).
    @Published var mode: PlatMode = .operations {
        didSet { if oldValue != mode && workspace.value != nil { Task { await refreshHome(recordVisit: false) } } }
    }

    @Published var workspace: LoadState<PlatWorkspace> = .idle
    @Published var home: LoadState<PlatHome> = .idle
    @Published var homeRaw: PlatJSON?
    @Published var dataSourceRaw: PlatJSON?
    @Published var insights: LoadState<PlatJSON> = .idle
    @Published var historicalInsights: LoadState<PlatJSON> = .idle
    @Published var historicalSustainability: LoadState<PlatJSON> = .idle
    @Published var historicalAlerts: LoadState<PlatAlerts> = .idle
    @Published var forecast: LoadState<PlatForecastView> = .idle
    @Published var forecastSessions: LoadState<PlatForecastView> = .idle
    @Published var forecastRaw: PlatJSON?
    @Published var infrastructure: LoadState<PlatJSON> = .idle
    @Published var chargerDetail: LoadState<PlatJSON> = .idle
    @Published var scenarioHistory: LoadState<PlatJSON> = .idle
    @Published var timeMachine: LoadState<PlatJSON> = .idle
    /// A new cutoff or a reveal is loading while the previous run stays on screen.
    @Published private(set) var timeMachineUpdating = false
    @Published var forecastJournal: LoadState<PlatJSON> = .idle
    @Published var forecastVintages: LoadState<PlatJSON> = .idle
    @Published var decision: LoadState<PlatDecision> = .idle
    @Published var alerts: LoadState<PlatAlerts> = .idle
    @Published var finance: LoadState<PlatJSON> = .idle
    @Published var historicalFinance: LoadState<PlatJSON> = .idle
    @Published var historicalForecast: LoadState<PlatForecastView> = .idle
    @Published var historicalSessionsForecast: LoadState<PlatForecastView> = .idle
    @Published var historicalChargerForecast: LoadState<PlatForecastView> = .idle
    @Published var sustainability: LoadState<PlatJSON> = .idle
    @Published var tariffs: LoadState<PlatTariffList> = .idle
    @Published var settings: LoadState<PlatJSON> = .idle
    @Published var replay: LoadState<PlatReplay> = .idle
    @Published var replayRaw: PlatJSON?
    @Published var simRuns: LoadState<PlatSimRunList> = .idle
    @Published var simRun: LoadState<PlatSimRun> = .idle
    @Published var simRunRaw: PlatJSON?
    @Published var scenario: LoadState<PlatScenario> = .idle
    @Published var scenarioRaw: PlatJSON?
    @Published var tariffPreview: LoadState<PlatTariffPreview> = .idle
    @Published var tariffPreviewRaw: PlatJSON?
    @Published var tariffCompare: LoadState<PlatJSON> = .idle
    // v21.1 Virtual Operations (one backend state read by every screen)
    @Published var ops: LoadState<PlatOpsState> = .idle
    @Published var opsFinance: LoadState<PlatOpsFinance> = .idle
    @Published var opsForecast: LoadState<PlatOpsForecast> = .idle
    @Published var chargerForecast: LoadState<PlatForecastView> = .idle
    @Published var opsChargerForecast: LoadState<PlatOpsForecast> = .idle
    @Published var opsFinancePeriod = "day"
    @Published var showHistoricalFinance = false
    @Published var lastOpsUpdate: Date?
    // v21.5 — decision support (contextual + hub), charger detail, timelines, electricity cost, tariff comparison
    @Published var hub: LoadState<PlatHub> = .idle
    @Published var recs: [String: [PlatRec]] = [:]
    /// The recommendation opened from a module ("Full analysis in Decisions") and the module to return to.
    @Published var focusedRec: String?
    @Published var decisionsReturnTab: MainTab?
    @Published var timeline: LoadState<PlatTimeline> = .idle
    @Published var opsChargerDetail: LoadState<PlatOpsChargerDetail> = .idle
    @Published var costEditor: LoadState<PlatCostEditor> = .idle
    @Published var tariffCompareRef: LoadState<PlatJSON> = .idle
    @Published var historicalInfrastructure: LoadState<PlatJSON> = .idle
    @Published var historicalForecastRaw: PlatJSON?
    @Published var busy = false
    @Published var actionError: String?
    @Published var actionMessage: String?

    func baseURL() -> String { UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000" }
    private var visitRecorded = false
    private var pollTask: Task<Void, Never>?
    private var pollTick = 0
    /// The module on screen; the poller keeps its recommendations (or the Decisions hub) in step with the virtual site.
    private var visibleTab: MainTab?

    func reset() {
        stopOpsPolling()
        visibleTab = nil
        timeMachine = .idle; forecastJournal = .idle
        workspace = .idle                      // first, so resetting the mode does not trigger a reload while signed out
        mode = .operations
        ops = .idle; opsFinance = .idle; opsForecast = .idle
        chargerForecast = .idle; opsChargerForecast = .idle; historicalForecast = .idle
        historicalSessionsForecast = .idle; historicalChargerForecast = .idle; showHistoricalFinance = false; opsFinancePeriod = "day"; lastOpsUpdate = nil; pollTick = 0
        home = .idle; homeRaw = nil; dataSourceRaw = nil; insights = .idle; historicalInsights = .idle
        historicalSustainability = .idle; historicalAlerts = .idle; forecast = .idle
        forecastSessions = .idle; forecastRaw = nil; infrastructure = .idle; chargerDetail = .idle; scenarioHistory = .idle; forecastVintages = .idle
        decision = .idle; alerts = .idle; finance = .idle; historicalFinance = .idle
        sustainability = .idle; tariffs = .idle; settings = .idle; replay = .idle; replayRaw = nil; simRuns = .idle
        simRun = .idle; simRunRaw = nil; scenario = .idle; scenarioRaw = nil; tariffPreview = .idle; tariffPreviewRaw = nil
        tariffCompare = .idle; busy = false; actionError = nil; actionMessage = nil; visitRecorded = false
        hub = .idle; recs = [:]; focusedRec = nil; decisionsReturnTab = nil; timeline = .idle; opsChargerDetail = .idle
        costEditor = .idle; tariffCompareRef = .idle; historicalInfrastructure = .idle; historicalForecastRaw = nil
    }

    var currency: String { workspace.value?.currency ?? home.value?.dataSource.currency ?? "" }
    var alertCount: Int { (alerts.value?.alerts ?? home.value?.alerts ?? []).filter { $0.severity == "CRITICAL" || $0.severity == "WARNING" }.count }

    // MARK: loading

    func refreshWorkspace() async {
        if case .success(let (w, _)) = await fetch(PlatWorkspace.self, "/api/v1/platform/workspace") { workspace = .loaded(w) }
        if case .success(let (_, raw)) = await fetch(PlatDataSourceProbe.self, "/api/v1/platform/data-source") { dataSourceRaw = raw }
    }

    /// The first Home load of a sign-in records the visit (for "Since your last visit"); later reloads do not.
    func refreshHome(recordVisit: Bool? = nil) async {
        let record = recordVisit ?? !visitRecorded
        if home.value == nil { home = .loading }
        let r = await fetch(PlatHome.self, "/api/v1/platform/home",
                            [URLQueryItem(name: "mode", value: mode.rawValue), URLQueryItem(name: "record_visit", value: record ? "true" : "false")])
        switch r {
        case .success(let (h, raw)):
            home = .loaded(h); homeRaw = raw
            if record { visitRecorded = true }
        case .failure(let e): home = .failed(message(e))
        }
    }

    func refreshInsights() async { await loadRaw(\.insights, "/api/v1/platform/insights", [modeItem]) }
    /// Recorded source records remain available inside each module without a global mode switch.
    func refreshHistoricalInsights() async {
        await loadRaw(\.historicalInsights, "/api/v1/platform/insights", [URLQueryItem(name: "mode", value: "historical")])
    }
    func refreshHistoricalSustainability() async {
        await loadRaw(\.historicalSustainability, "/api/v1/platform/sustainability", [URLQueryItem(name: "mode", value: "historical")])
    }
    func refreshHistoricalAlerts() async {
        switch await fetch(PlatAlerts.self, "/api/v1/platform/alerts", [URLQueryItem(name: "mode", value: "historical")]) {
        case .success(let (a, _)): historicalAlerts = .loaded(a)
        case .failure(let e): historicalAlerts = .failed(message(e))
        }
    }

    func refreshInfrastructure() async { await loadRaw(\.infrastructure, "/api/v1/platform/infrastructure", [modeItem]) }
    private var infrastructureTickInFlight = false
    /// Re-reads the charger table on each live tick. The "Virtual site running" pill above it polls every 3 s while the
    /// table was read once when the screen opened, so a minute later the pill said "2/8 charging" over a table of
    /// "6 charging". Skips a tick while the previous read is still running and keeps the shown table if one read fails.
    func refreshInfrastructureLive() async {
        guard mode == .operations, infrastructure.value != nil, !infrastructureTickInFlight else { return }
        infrastructureTickInFlight = true
        defer { infrastructureTickInFlight = false }
        if let data = try? await APIClient.shared.getData(baseURL: baseURL(), path: "/api/v1/platform/infrastructure", query: [modeItem]),
           let v = try? PlatJSON.parse(data) {
            infrastructure = .loaded(v)
        }
    }
    func refreshChargerDetail(_ id: String) async {
        let safe = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id
        await loadRaw(\.chargerDetail, "/api/v1/platform/infrastructure/chargers/\(safe)",
                      [URLQueryItem(name: "mode", value: mode == .replay ? "replay" : "historical")])
    }
    func refreshScenarioHistory() async { await loadRaw(\.scenarioHistory, "/api/v1/platform/infrastructure/scenarios", []) }
    func refreshForecastVintages() async { await loadRaw(\.forecastVintages, "/api/v1/platform/forecast/revisions", []) }
    func refreshFinance(tariffId: Int? = nil) async {
        var q = [modeItem]
        if let tariffId { q.append(URLQueryItem(name: "tariff_id", value: String(tariffId))) }
        await loadRaw(\.finance, "/api/v1/platform/finance", q)
    }
    /// Preserve the v21.0 historical finance panels alongside virtual operations, without
    /// switching the whole application out of the current operating mode.
    func refreshHistoricalFinance() async {
        await loadRaw(\.historicalFinance, "/api/v1/platform/finance", [URLQueryItem(name: "mode", value: "historical")])
    }
    func refreshSustainability() async { await loadRaw(\.sustainability, "/api/v1/platform/sustainability", [modeItem]) }
    func refreshSettings() async { await loadRaw(\.settings, "/api/v1/platform/settings", []) }

    func refreshForecast() async {
        if mode == .operations { await refreshOpsForecast(); return }
        if forecast.value == nil { forecast = .loading }
        switch await fetch(PlatForecastView.self, "/api/v1/platform/forecast", [modeItem]) {
        case .success(let (f, raw)): forecast = .loaded(f); forecastRaw = raw
        case .failure(let e): forecast = .failed(message(e))
        }
        if isSessionWorkspace {
            switch await fetch(PlatForecastView.self, "/api/v1/platform/forecast", [modeItem, URLQueryItem(name: "measure", value: "sessions")]) {
            case .success(let (f, _)): forecastSessions = .loaded(f)
            case .failure(let e): forecastSessions = .failed(message(e))
            }
        }
    }

    func refreshDecision() async {
        let m = mode == .securityTest ? "historical" : mode.rawValue
        switch await fetch(PlatDecision.self, "/api/v1/platform/decisions", [URLQueryItem(name: "mode", value: m)]) {
        case .success(let (d, _)): decision = .loaded(d)
        case .failure(let e): decision = .failed(message(e))
        }
    }

    func refreshAlerts() async {
        switch await fetch(PlatAlerts.self, "/api/v1/platform/alerts", [modeItem]) {
        case .success(let (a, _)): alerts = .loaded(a)
        case .failure(let e): alerts = .failed(message(e))
        }
    }

    func refreshTariffs() async {
        switch await fetch(PlatTariffList.self, "/api/v1/platform/tariffs") {
        case .success(let (t, _)): tariffs = .loaded(t)
        case .failure(let e): tariffs = .failed(message(e))
        }
    }

    func refreshReplay() async {
        switch await fetch(PlatReplay.self, "/api/v1/platform/replay") {
        case .success(let (r, raw)): replay = .loaded(r); replayRaw = raw
        case .failure(let e): replay = .failed(message(e))
        }
    }

    func refreshSimRuns() async {
        switch await fetch(PlatSimRunList.self, "/api/v1/platform/simulation/runs") {
        case .success(let (r, _)): simRuns = .loaded(r)
        case .failure(let e): simRuns = .failed(message(e))
        }
    }

    func loadSimRun(_ id: Int) async {
        simRun = .loading
        switch await fetch(PlatSimRun.self, "/api/v1/platform/simulation/runs/\(id)") {
        case .success(let (r, raw)): simRun = .loaded(r); simRunRaw = raw
        case .failure(let e): simRun = .failed(message(e))
        }
    }

    // MARK: Virtual Operations (v21.1)

    func refreshOps() async {
        if ops.value == nil { ops = .loading }
        switch await fetch(PlatOpsState.self, "/api/v1/platform/operations") {
        case .success(let (o, _)): ops = .loaded(o); lastOpsUpdate = Date()
        case .failure(let e): if ops.value == nil { ops = .failed(message(e)) }
        }
    }

    func refreshOpsFinance() async {
        if opsFinance.value == nil { opsFinance = .loading }
        switch await fetch(PlatOpsFinance.self, "/api/v1/platform/finance",
                           [URLQueryItem(name: "mode", value: "operations"), URLQueryItem(name: "period", value: opsFinancePeriod)]) {
        case .success(let (f, _)): opsFinance = .loaded(f)
        case .failure(let e): if opsFinance.value == nil { opsFinance = .failed(message(e)) }
        }
    }

    /// Keep the original v21.0 historical model and chronological rolling backtest
    /// available inside virtual operations, without changing the active app mode.
    func refreshHistoricalForecast() async {
        if historicalForecast.value == nil { historicalForecast = .loading }
        switch await fetch(PlatForecastView.self, "/api/v1/platform/forecast",
                           [URLQueryItem(name: "mode", value: "historical")]) {
        case .success(let (f, raw)): historicalForecast = .loaded(f); historicalForecastRaw = raw
        case .failure(let e): historicalForecast = .failed(message(e))
        }
    }

    func refreshRecordedForecast(measure: String = "energy_kwh", chargerId: String? = nil) async {
        var args = [URLQueryItem(name: "mode", value: "historical"),
                    URLQueryItem(name: "measure", value: measure)]
        if let chargerId { args.append(URLQueryItem(name: "charger_id", value: chargerId)) }
        let result = await fetch(PlatForecastView.self, "/api/v1/platform/forecast", args)
        if chargerId != nil {
            switch result {
            case .success(let (f, _)): historicalChargerForecast = .loaded(f)
            case .failure(let e): historicalChargerForecast = .failed(message(e))
            }
        } else if measure == "sessions" {
            switch result {
            case .success(let (f, _)): historicalSessionsForecast = .loaded(f)
            case .failure(let e): historicalSessionsForecast = .failed(message(e))
            }
        } else {
            switch result {
            case .success(let (f, raw)): historicalForecast = .loaded(f); historicalForecastRaw = raw
            case .failure(let e): historicalForecast = .failed(message(e))
            }
        }
    }

    /// Per-post forecasts use the authenticated workspace's charger IDs; the backend validates selection.
    /// In Virtual Operations forecasts update from the same simulated profile as the site forecast.
    /// In Historical Data they are derived ONLY from that post's original session records.
    func refreshSelectedChargerForecast(_ chargerId: String, measure: String = "energy_kwh") async {
        let args = [URLQueryItem(name: "mode", value: mode == .operations ? "operations" : mode.dataMode),
                    URLQueryItem(name: "charger_id", value: chargerId),
                    URLQueryItem(name: "measure", value: measure)]
        if mode == .operations {
            opsChargerForecast = .loading
            switch await fetch(PlatOpsForecast.self, "/api/v1/platform/forecast", args) {
            case .success(let (f, _)): opsChargerForecast = .loaded(f)
            case .failure(let e): opsChargerForecast = .failed(message(e))
            }
        } else {
            chargerForecast = .loading
            switch await fetch(PlatForecastView.self, "/api/v1/platform/forecast", args) {
            case .success(let (f, _)): chargerForecast = .loaded(f)
            case .failure(let e): chargerForecast = .failed(message(e))
            }
        }
    }

    func refreshOpsForecast() async {
        if opsForecast.value == nil { opsForecast = .loading }
        switch await fetch(PlatOpsForecast.self, "/api/v1/platform/forecast", [URLQueryItem(name: "mode", value: "operations")]) {
        case .success(let (f, _)): opsForecast = .loaded(f)
        case .failure(let e): if opsForecast.value == nil { opsForecast = .failed(message(e)) }
        }
    }

    func controlOps(_ action: String, secondsPerHour: Double? = nil) async {
        await act("/api/v1/platform/operations/control", PlatOpsControl(action: action, secondsPerHour: secondsPerHour), PlatOpsState.self) { [weak self] o, _ in
            self?.ops = .loaded(o)
        }
        await refreshHome(recordVisit: false)
    }

    /// Keeps the virtual site moving while the app is open: the operations state every 3 s; Home every ~6 s; Finance and
    /// Forecasting every ~12 s. The server advances the site on each read (no client-side counters or animations).
    func startOpsPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                // A failed first load (backend still starting, network blip) must not stop the live site for the whole session.
                if self.workspace.value == nil { await self.refreshWorkspace() }
                if self.mode == .operations && self.workspace.value != nil {
                    await self.refreshOps()
                    self.pollTick += 1
                    if self.pollTick % 2 == 0 { await self.refreshHome(recordVisit: false) }
                    if self.pollTick % 4 == 0 {
                        await self.refreshOpsFinance()
                        await self.refreshOpsForecast()
                        await self.refreshAlerts()
                        await self.refreshVisibleDecisionSupport()
                    }
                }
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    func stopOpsPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    // MARK: v21.5 decision support, charger detail, electricity cost

    /// The recommendations module shown on a screen (nil for screens without a recommendations strip).
    static func recsModule(for tab: MainTab) -> String? {
        switch tab {
        case .activity: return "activity"
        case .insights: return "insights"
        case .forecasting: return "forecasting"
        case .infrastructure: return "infrastructure"
        case .finance: return "finance"
        case .sustainability: return "sustainability"
        case .tariffs: return "tariffs"
        case .security: return "security"
        default: return nil
        }
    }

    /// Called whenever a module screen appears. Loads that screen's recommendations at once: the strip cannot load them
    /// itself while it is still empty (an empty view never runs its .task), which left every strip blank.
    func screenChanged(to tab: MainTab) async {
        visibleTab = tab
        if let module = Self.recsModule(for: tab) { await refreshRecs(module) }
    }

    private func refreshVisibleDecisionSupport() async {
        guard let tab = visibleTab else { return }
        if tab == .decisions { await refreshHub() }
        else if let module = Self.recsModule(for: tab) { await refreshRecs(module) }
    }

    func refreshHub() async {
        if hub.value == nil { hub = .loading }
        switch await fetch(PlatHub.self, "/api/v1/platform/decisions/hub") {
        case .success(let (h, _)): hub = .loaded(h)
        case .failure(let e): if hub.value == nil { hub = .failed(message(e)) }
        }
    }

    /// Contextual recommendations of one module — the same objects (ids, evidence) as in Decisions.
    func refreshRecs(_ module: String) async {
        if case .success(let (r, _)) = await fetch(PlatRecList.self, "/api/v1/platform/recommendations",
                                                   [URLQueryItem(name: "module", value: module)]) {
            recs[module] = r.recommendations
        }
    }

    func setRecStatus(_ id: String, _ status: String, note: String? = nil) async {
        let safe = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id
        await act("/api/v1/platform/recommendations/\(safe)/status", PlatRecStatusRequest(status: status, note: note), PlatRec.self) { [weak self] r, _ in
            self?.actionMessage = "“\(r.title)” marked \(status.lowercased())."
        }
        await refreshHub()
        for m in recs.keys { await refreshRecs(m) }
    }

    /// Opens the full analysis of a recommendation in Decisions and remembers where to come back to.
    func openInDecisions(_ rec: PlatRec, from tab: MainTab, app: AppState) {
        focusedRec = rec.id
        decisionsReturnTab = tab
        app.selectedTab = .decisions
    }

    private var timelineTickInFlight = false
    /// Re-reads the session timeline on each live tick. Read once, its "now" edge fell behind the sessions table above it
    /// (the virtual clock runs 2 minutes per real second): sessions ending at 12:29 in the table, a timeline ending at 12:00.
    /// Skips a tick while the previous read is still running and keeps the shown timeline if one read fails.
    func refreshTimelineLive(hours: Int) async {
        guard mode == .operations, timeline.value != nil, !timelineTickInFlight else { return }
        timelineTickInFlight = true
        defer { timelineTickInFlight = false }
        if case .success(let (t, _)) = await fetch(PlatTimeline.self, "/api/v1/platform/operations/timeline",
                                                   [URLQueryItem(name: "hours", value: String(hours))]) {
            timeline = .loaded(t)
        }
    }

    func refreshTimeline(hours: Int = 24) async {
        if timeline.value == nil { timeline = .loading }
        switch await fetch(PlatTimeline.self, "/api/v1/platform/operations/timeline", [URLQueryItem(name: "hours", value: String(hours))]) {
        case .success(let (t, _)): timeline = .loaded(t)
        case .failure(let e): if timeline.value == nil { timeline = .failed(message(e)) }
        }
    }

    func refreshOpsCharger(_ id: String) async {
        let safe = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id
        switch await fetch(PlatOpsChargerDetail.self, "/api/v1/platform/operations/chargers/\(safe)") {
        case .success(let (d, _)): opsChargerDetail = .loaded(d)
        case .failure(let e): opsChargerDetail = .failed(message(e))
        }
    }

    func refreshHistoricalInfrastructure() async {
        await loadRaw(\.historicalInfrastructure, "/api/v1/platform/infrastructure", [URLQueryItem(name: "mode", value: "historical")])
    }

    func refreshCostEditor() async {
        switch await fetch(PlatCostEditor.self, "/api/v1/platform/finance/electricity-cost") {
        case .success(let (c, _)): costEditor = .loaded(c)
        case .failure(let e): costEditor = .failed(message(e))
        }
    }

    /// Saves a new settings version (electricity cost, emission factor, …). → nil on success, else the server's reason.
    func saveSettings(_ body: [String: PlatSettingValue]) async -> String? {
        busy = true
        defer { busy = false }
        do {
            _ = try await APIClient.shared.sendData(baseURL: baseURL(), path: "/api/v1/platform/settings", method: "PUT", body: body)
            await refreshSettings()
            await refreshCostEditor()
            await refreshOpsFinance()
            await refreshSustainability()
            return nil
        } catch {
            return message(error)
        }
    }

    func compareWithReference(_ draft: PlatTariffDraft) async {
        tariffCompareRef = .loading
        await act("/api/v1/platform/tariffs/compare-reference", draft.finalized(), PlatDataSourceProbe.self) { [weak self] _, raw in
            self?.tariffCompareRef = .loaded(raw)
        }
        if case .loading = tariffCompareRef { tariffCompareRef = .failed(actionError ?? "Comparison unavailable") }
    }

    // MARK: actions

    func startReplay(at start: String?) async {
        await act("/api/v1/platform/replay/start", PlatReplayStartRequest(start: start), PlatReplay.self) { [weak self] r, raw in
            self?.replay = .loaded(r); self?.replayRaw = raw
        }
        await refreshHome(recordVisit: false)
    }

    func stepReplay(minutes: Int? = nil, periods: Int? = nil) async {
        await act("/api/v1/platform/replay/step", PlatReplayStepRequest(minutes: minutes, periods: periods), PlatReplay.self) { [weak self] r, raw in
            self?.replay = .loaded(r); self?.replayRaw = raw
        }
        await refreshHome(recordVisit: false)
    }

    func stopReplay() async {
        await act("/api/v1/platform/replay/stop", PlatEmptyBody(), PlatReplay.self) { [weak self] r, raw in
            self?.replay = .loaded(r); self?.replayRaw = raw
        }
    }

    func runSimulation(_ body: PlatSimRequest) async {
        await act("/api/v1/platform/simulation/run", body, PlatSimRun.self, long: true) { [weak self] r, raw in
            self?.simRun = .loaded(r); self?.simRunRaw = raw
            self?.actionMessage = "Simulation #\(r.runId) finished — SIMULATED data, stored separately from historical records."
        }
        await refreshSimRuns()
        await refreshHome(recordVisit: false)
    }

    func runScenario(_ body: PlatScenarioRequest) async {
        await act("/api/v1/platform/infrastructure/scenario", body, PlatScenario.self, long: true) { [weak self] r, raw in
            self?.scenario = .loaded(r); self?.scenarioRaw = raw
        }
        await refreshScenarioHistory()
    }

    func previewTariff(_ draft: PlatTariffDraft) async {
        tariffPreview = .loading
        await act("/api/v1/platform/tariffs/preview", draft, PlatTariffPreview.self) { [weak self] p, raw in
            self?.tariffPreview = .loaded(p); self?.tariffPreviewRaw = raw
        }
        if actionError != nil, tariffPreview.isLoading { tariffPreview = .failed(actionError ?? "") }
    }

    @discardableResult
    func saveTariff(_ draft: PlatTariffDraft) async -> Bool {
        var ok = false
        await act("/api/v1/platform/tariffs", draft.finalized(), PlatTariff.self) { [weak self] t, _ in
            ok = true
            switch t.status {
            case "ACTIVE": self?.actionMessage = "Saved as version \(t.version) and activated — new virtual sessions use these prices."
            case "SCHEDULED": self?.actionMessage = "Saved as version \(t.version); it takes effect on \(PlatDate.text(t.effectiveFrom)) (virtual date)."
            default: self?.actionMessage = "Saved as version \(t.version) (not active). Activate it from the version list when ready."
            }
        }
        await refreshTariffs()
        if ok { await refreshOpsFinance(); await refreshOps() }
        return ok
    }

    func activateTariff(_ id: Int) async {
        await act("/api/v1/platform/tariffs/\(id)/activate", PlatEmptyBody(), PlatTariff.self) { [weak self] t, _ in
            self?.actionMessage = t.status == "SCHEDULED"
                ? "Version \(t.version) is scheduled for \(PlatDate.text(t.effectiveFrom)) (virtual date)."
                : "Version \(t.version) is now the active tariff. Sessions already charging keep their price; recorded payments are unchanged."
        }
        await refreshTariffs()
        await refreshOpsFinance()
        await refreshOps()
    }

    func compareTariffs(_ ids: [Int]) async {
        tariffCompare = .loading
        await act("/api/v1/platform/tariffs/compare", PlatCompareRequest(tariffIds: ids, windowDays: 365), PlatDataSourceProbe.self) { [weak self] _, raw in
            self?.tariffCompare = .loaded(raw)
        }
        if case .loading = tariffCompare { tariffCompare = .failed(actionError ?? "Comparison unavailable") }
    }

    // MARK: plumbing

    var isSessionWorkspace: Bool { ["MALL", "BUS_STATION", "GOV_AGENCY"].contains(workspace.value?.workspace ?? home.value?.workspace ?? "") }

    private var modeItem: URLQueryItem { URLQueryItem(name: "mode", value: mode.dataMode) }

    func refreshTimeMachine(cutoff: String? = nil, reveal: Bool = false, source: String = "recorded") async {
        // Keep the current run on screen while a new cutoff or a reveal loads: the card used to collapse to a placeholder
        // and the page jumped. A different evidence source still starts from the placeholder.
        if timeMachine.value?["source"]?.string != source { timeMachine = .loading }
        timeMachineUpdating = true
        defer { timeMachineUpdating = false }
        var q = [URLQueryItem(name: "source", value: source), URLQueryItem(name: "reveal", value: reveal ? "true" : "false")]
        if let cutoff { q.append(URLQueryItem(name: "cutoff", value: cutoff)) }
        await loadRaw(\.timeMachine, "/api/v1/platform/forecast/time-machine", q)
    }

    func refreshForecastJournal() async {
        await loadRaw(\.forecastJournal, "/api/v1/platform/forecast/journal", [])
    }

    func issueCurrentTimeMachine(source: String) async {
        guard timeMachine.value?["available"]?.bool == true else { return }
        do {
            let data = try await APIClient.shared.postData(baseURL: baseURL(), path: "/api/v1/platform/forecast/journal", body: ["source": source])
            forecastJournal = .loaded(try PlatJSON.parse(data))
        } catch { actionError = message(error) }
    }

    func saveTimeMachine(cutoff: String, source: String) async {
        await act("/api/v1/platform/forecast/journal", ["cutoff": cutoff, "source": source], PlatJSON.self) { _, raw in
            forecastJournal = .loaded(raw)
            actionMessage = "Forecast snapshot saved."
        }
    }

    private func loadRaw(_ kp: ReferenceWritableKeyPath<PlatformStore, LoadState<PlatJSON>>, _ path: String, _ q: [URLQueryItem]) async {
        if self[keyPath: kp].value == nil { self[keyPath: kp] = .loading }
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL(), path: path, query: q)
            self[keyPath: kp] = .loaded(try PlatJSON.parse(data))
        } catch {
            self[keyPath: kp] = .failed(message(error))
        }
    }

    private func fetch<T: Decodable>(_ type: T.Type, _ path: String, _ q: [URLQueryItem] = []) async -> Result<(T, PlatJSON), Error> {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL(), path: path, query: q)
            let typed = try PlatformDecoder.decoder.decode(T.self, from: data)
            return .success((typed, (try? PlatJSON.parse(data)) ?? .null))
        } catch {
            return .failure(error)
        }
    }

    private func act<B: Encodable, T: Decodable>(_ path: String, _ body: B, _ type: T.Type, long: Bool = false,
                                                  done: (T, PlatJSON) -> Void) async {
        busy = true
        actionError = nil
        actionMessage = nil   // a new action replaces the previous "Done" message instead of leaving it on screen
        defer { busy = false }
        do {
            let json = try JSONEncoder().encode(body)   // encoded here; see APIClient.postJSON
            let data = try await APIClient.shared.postJSON(baseURL: baseURL(), path: path, json: json, timeout: long ? 300 : nil)
            let typed = try PlatformDecoder.decoder.decode(T.self, from: data)
            done(typed, (try? PlatJSON.parse(data)) ?? .null)
        } catch {
            actionError = message(error)
        }
    }

    func message(_ error: Error) -> String {
        if let api = error as? APIError {
            if let d = api.serverDetail, !d.isEmpty { return d }
            return api.localizedDescription
        }
        if error is DecodingError { return "The server answered in an unexpected format (\(error.localizedDescription))." }
        return error.localizedDescription
    }
}
