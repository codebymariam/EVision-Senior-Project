import Foundation
import SwiftUI

/// KU workspace mode. Monthly semantics only — never hourly, never "LIVE KU".
enum KUMode: String, CaseIterable, Identifiable {
    case historical = "HISTORICAL"
    case replay = "REPLAY"
    case simulated = "SIMULATED_FUTURE"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .historical: return "Historical"
        case .replay: return "Replay"
        case .simulated: return "Scenario"
        }
    }

    var caption: String {
        switch self {
        case .historical: return "All measured months + latest forecast"
        case .replay: return "Hide later months, reveal one by one"
        case .simulated: return "Synthetic future months (KU SIMULATED FUTURE)"
        }
    }

    var dataMode: DataModeKind {
        switch self {
        case .historical: return .kuMonthlyMeasured
        case .replay: return .kuMonthlyReplay
        case .simulated: return .kuSimulatedFuture
        }
    }

    var symbol: String {
        switch self {
        case .historical: return "calendar"
        case .replay: return "clock.arrow.circlepath"
        case .simulated: return "flask"
        }
    }
}

/// State of the KU monthly workspace (Main / SAN). The server enforces replay
/// hiding; this store only displays what the server releases. A generation
/// counter discards responses that belong to a previous campus or mode.
@MainActor
final class KUStore: ObservableObject {
    @Published private(set) var campus: String
    @Published var horizon: Int = 1
    @Published var context: LoadState<KUContext> = .idle
    @Published var forecast: LoadState<KUForecastView> = .idle
    @Published var modelLab: LoadState<KUModelLab> = .idle
    @Published var decision: LoadState<KUDecision> = .idle
    @Published var inventory: LoadState<KUInventory> = .idle
    @Published var alerts: LoadState<SystemAlerts> = .idle
    @Published var whatIfOptions: LoadState<KUWhatIfOptions> = .idle
    @Published var scenarios: LoadState<[KUWhatIfResult]> = .idle
    @Published var compare: LoadState<KUCompare> = .idle
    @Published var compareKeys: [String] = []
    @Published var replayCutoffs: [String] = []
    // v18.3 best-available evidence
    @Published private(set) var scope: String = "CAMPUS"
    @Published var scopes: LoadState<KUScopes> = .idle
    @Published var coverage: LoadState<KUCoverage> = .idle
    @Published var recommendation: LoadState<KURecommendation> = .idle
    @Published var twin: LoadState<KUTwin> = .idle
    @Published var hierarchy: LoadState<KUHierarchy> = .idle
    // v18.5 transfer learning & data scarcity research (read-only, campus-independent evidence)
    @Published var transferOverview: LoadState<KUTROverview> = .idle
    @Published var transferMain: LoadState<KUTRExperiment> = .idle
    @Published var transferNorway: LoadState<KUTRExperiment> = .idle
    @Published var transferRule: LoadState<KUTRRule> = .idle
    @Published var transferSan: LoadState<KUTRSan> = .idle
    @Published var transferProvenance: LoadState<KUTRProvenance> = .idle
    @Published var busy = false
    @Published var actionError: String?
    @Published var lastRefresh: Date?

    private var generation = 0

    init() {
        campus = UserDefaults.standard.string(forKey: "kuCampus") ?? "MAIN"
    }

    private var baseURL: String {
        UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
    }

    // MARK: Fetch helpers

    private func fetch<T: Decodable>(_ type: T.Type, _ path: String, _ query: [String: String] = [:]) async -> Result<T, Error> {
        do {
            let items = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: path, query: items)
            return .success(try KUDecoder.decoder.decode(type, from: data))
        } catch let error as DecodingError {
            return .failure(APIError.decoding(error))
        } catch {
            return .failure(error)
        }
    }

    private func post<T: Decodable, B: Encodable>(_ type: T.Type, _ path: String, _ body: B) async -> Result<T, Error> {
        do {
            let json = try JSONEncoder().encode(body)   // encoded here; see APIClient.postJSON
            let data = try await APIClient.shared.postJSON(baseURL: baseURL, path: path, json: json)
            return .success(try KUDecoder.decoder.decode(type, from: data))
        } catch let error as DecodingError {
            return .failure(APIError.decoding(error))
        } catch {
            return .failure(error)
        }
    }

    private func message(_ error: Error) -> String {
        if let api = error as? APIError, let detail = api.serverDetail { return detail }
        return error.localizedDescription
    }

    private func assign<T>(_ result: Result<T, Error>, generation token: Int, to apply: (LoadState<T>) -> Void) {
        guard token == generation else { return }
        switch result {
        case .success(let value): apply(.loaded(value))
        case .failure(let error): apply(.failed(message(error)))
        }
    }

    // MARK: Refresh

    func refresh(full: Bool = true) async {
        let token = generation
        let query = ["campus": campus]
        let scoped = ["campus": campus, "scope": scope]
        assign(await fetch(KUContext.self, "/api/v1/ku/context"), generation: token) { self.context = $0 }
        assign(await fetch(KUForecastView.self, "/api/v1/ku/forecast", scoped), generation: token) { self.forecast = $0 }
        if forecast.value?.available == true {
            assign(await fetch(KUModelLab.self, "/api/v1/ku/model-lab", scoped), generation: token) { self.modelLab = $0 }
        } else if token == generation {
            modelLab = .failed(forecast.value?.reason ?? forecast.errorMessage ?? "Model Lab unavailable")
        }
        assign(await fetch(KUDecision.self, "/api/v1/ku/decision", query), generation: token) { self.decision = $0 }
        assign(await fetch(KUCoverage.self, "/api/v1/ku/coverage", query), generation: token) { self.coverage = $0 }
        assign(await fetch(KURecommendation.self, "/api/v1/ku/recommendation", query), generation: token) { self.recommendation = $0 }
        if full || scopes.value?.campus != campus {
            assign(await fetch(KUScopes.self, "/api/v1/ku/scopes", query), generation: token) { self.scopes = $0 }
        }
        assign(await fetch(KUTwin.self, "/api/v1/ku/twin", query), generation: token) { self.twin = $0 }
        assign(await fetch(KUHierarchy.self, "/api/v1/ku/hierarchy", query), generation: token) { self.hierarchy = $0 }
        if full || inventory.value?.campus != campus {
            assign(await fetch(KUInventory.self, "/api/v1/ku/inventory", query), generation: token) { self.inventory = $0 }
            assign(await fetch(KUWhatIfOptions.self, "/api/v1/ku/whatif/options", query), generation: token) { self.whatIfOptions = $0 }
            await loadScenarios(token: token)
            if case .success(let state) = await fetch(KUReplayStateResponse.self, "/api/v1/ku/replay/state", query), token == generation {
                replayCutoffs = state.replayCutoffs
            }
        }
        assign(await fetch(SystemAlertsKU.self, "/api/v1/ku/alerts"), generation: token) { result in
            switch result {
            case .loaded(let value): self.alerts = .loaded(value.asSystemAlerts)
            case .failed(let text): self.alerts = .failed(text)
            case .loading: self.alerts = .loading
            case .idle: self.alerts = .idle
            }
        }
        if !compareKeys.isEmpty { await loadCompare(token: token) }
        if token == generation {
            horizon = min(horizon, forecast.value?.forecast.count ?? horizon)
            if horizon < 1 { horizon = 1 }
            lastRefresh = Date()
        }
    }

    private func loadScenarios(token: Int) async {
        assign(await fetch(KUScenarioList.self, "/api/v1/ku/whatif/scenarios", ["campus": campus]), generation: token) { state in
            switch state {
            case .loaded(let list): self.scenarios = .loaded(list.scenarios)
            case .failed(let text): self.scenarios = .failed(text)
            default: break
            }
        }
    }

    func reset() {
        generation += 1
        context = .idle
        forecast = .idle
        modelLab = .idle
        decision = .idle
        inventory = .idle
        alerts = .idle
        whatIfOptions = .idle
        scenarios = .idle
        compare = .idle
        compareKeys = []
        replayCutoffs = []
        actionError = nil
        scopes = .idle
        coverage = .idle
        recommendation = .idle
        twin = .idle
        hierarchy = .idle
        scope = "CAMPUS"
        transferOverview = .idle
        transferMain = .idle
        transferNorway = .idle
        transferRule = .idle
        transferSan = .idle
        transferProvenance = .idle
    }

    // MARK: Transfer learning & data scarcity (read-only research evidence, GET only)

    /// Overview for the Insights card (cheap; reloaded when the campus changes).
    func loadTransferOverview() async {
        let token = generation
        if transferOverview.value == nil { transferOverview = .loading }
        assign(await fetch(KUTROverview.self, "/api/v1/ku/transfer-research/overview", ["campus": campus]),
               generation: token) { self.transferOverview = $0 }
    }

    /// Everything the full analysis screen needs.
    func loadTransferResearch(force: Bool = false) async {
        let token = generation
        await loadTransferOverview()
        if force || transferMain.value == nil {
            assign(await fetch(KUTRExperiment.self, "/api/v1/ku/transfer-research/experiments/E1"), generation: token) { self.transferMain = $0 }
        }
        if force || transferNorway.value == nil {
            assign(await fetch(KUTRExperiment.self, "/api/v1/ku/transfer-research/experiments/E2"), generation: token) { self.transferNorway = $0 }
        }
        if force || transferRule.value == nil {
            assign(await fetch(KUTRRule.self, "/api/v1/ku/transfer-research/rule"), generation: token) { self.transferRule = $0 }
        }
        if force || transferSan.value == nil {
            assign(await fetch(KUTRSan.self, "/api/v1/ku/transfer-research/san"), generation: token) { self.transferSan = $0 }
        }
        if force || transferProvenance.value == nil {
            assign(await fetch(KUTRProvenance.self, "/api/v1/ku/transfer-research/provenance"), generation: token) { self.transferProvenance = $0 }
        }
    }

    // MARK: Selection

    func selectCampus(_ value: String) {
        guard value != campus else { return }
        generation += 1
        campus = value
        UserDefaults.standard.set(value, forKey: "kuCampus")
        forecast = .idle
        modelLab = .idle
        decision = .idle
        inventory = .idle
        whatIfOptions = .idle
        scenarios = .idle
        compare = .idle
        compareKeys = []
        horizon = 1
        scope = "CAMPUS"
        scopes = .idle
        coverage = .idle
        recommendation = .idle
        twin = .idle
        hierarchy = .idle
        Task { await refresh(full: true) }
    }

    /// Campus / meter / 1:1-metered charger forecast scope. Inferred or allocated chargers
    /// have no own forecast; the UI opens their asset detail instead.
    func selectScope(_ value: String) {
        guard value != scope else { return }
        generation += 1
        scope = value
        forecast = .loading
        modelLab = .idle
        compare = .idle
        compareKeys = []
        horizon = 1
        Task { await refresh(full: false) }
    }

    var scopeItem: KUScopeItem? { scopes.value?.scopes.first { $0.scope == scope } }

    var scopeLevel: String { scopeItem?.level ?? "CAMPUS" }

    private func control(_ request: KUControlRequest) async {
        busy = true
        actionError = nil
        defer { busy = false }
        switch await post(KUControlResponse.self, "/api/v1/ku/replay/control", request) {
        case .success(let response): replayCutoffs = response.replayCutoffs
        case .failure(let error): actionError = message(error)
        }
        generation += 1
        await refresh(full: false)
    }

    func setMode(_ mode: KUMode) async { await control(KUControlRequest(campus: campus, action: "set_mode", mode: mode.rawValue)) }
    func setCutoff(_ month: String) async { await control(KUControlRequest(campus: campus, action: "set_cutoff", cutoff: month)) }
    func setForecastMode(_ value: String) async { await control(KUControlRequest(campus: campus, action: "set_forecast_mode", forecastMode: value)) }
    func step() async { await control(KUControlRequest(campus: campus, action: "step")) }
    func back() async { await control(KUControlRequest(campus: campus, action: "back")) }
    func resetReplay() async { await control(KUControlRequest(campus: campus, action: "reset")) }

    // MARK: On-demand detail (sheets)

    func explain(target: String, model: String? = nil) async -> LoadState<KUExplanation> {
        var query = ["campus": campus, "target_month": target, "scope": scope]
        if let model { query["model"] = model }
        switch await fetch(KUExplanation.self, "/api/v1/ku/explain", query) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    func forecastChange(target: String) async -> LoadState<KUForecastChange> {
        switch await fetch(KUForecastChange.self, "/api/v1/ku/forecast-change", ["campus": campus, "target_month": target, "scope": scope]) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    func vintageTrace(target: String) async -> LoadState<KUVintageTrace> {
        switch await fetch(KUVintageTrace.self, "/api/v1/ku/vintage-trace", ["campus": campus, "target_month": target, "scope": scope]) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    /// Selected model + at most two alternatives on the main chart.
    func setCompare(_ keys: [String]) {
        compareKeys = Array(keys.prefix(2))
        let token = generation
        Task { await loadCompare(token: token) }
    }

    private func loadCompare(token: Int) async {
        guard !compareKeys.isEmpty else {
            if token == generation { compare = .idle }
            return
        }
        assign(await fetch(KUCompare.self, "/api/v1/ku/forecast/compare",
                           ["campus": campus, "models": compareKeys.joined(separator: ","), "scope": scope]), generation: token) { self.compare = $0 }
    }

    // MARK: What-If

    func runWhatIf(target: String?, changes: [KUChange], assumptions: [String: KUValue], name: String?, save: Bool,
                   demandScope: String = "METERED") async -> LoadState<KUWhatIfResult> {
        let body = KUWhatIfRequest(campus: campus, targetMonth: target, changes: changes.map(\.request),
                                   assumptions: assumptions, name: name, save: save, demandScope: demandScope)
        let token = generation
        switch await post(KUWhatIfResult.self, "/api/v1/ku/whatif", body) {
        case .success(let value):
            if save { await loadScenarios(token: token) }
            return .loaded(value)
        case .failure(let error):
            return .failed(message(error))
        }
    }

    // MARK: Evidence tools (all SCENARIO / ESTIMATED, labelled by the server)

    func assetDetail(_ assetId: String) async -> LoadState<KUAssetDetail> {
        switch await fetch(KUAssetDetail.self, "/api/v1/ku/asset", ["campus": campus, "asset_id": assetId]) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    func forecastFor(scope value: String) async -> LoadState<KUForecastView> {
        switch await fetch(KUForecastView.self, "/api/v1/ku/forecast", ["campus": campus, "scope": value]) {
        case .success(let view): return .loaded(view)
        case .failure(let error): return .failed(message(error))
        }
    }

    func modelLabFor(scope value: String) async -> LoadState<KUModelLab> {
        switch await fetch(KUModelLab.self, "/api/v1/ku/model-lab", ["campus": campus, "scope": value]) {
        case .success(let lab): return .loaded(lab)
        case .failure(let error): return .failed(message(error))
        }
    }

    func concurrency(basis: String, assumptions: [String: Double]?) async -> LoadState<KUConcurrency> {
        switch await post(KUConcurrency.self, "/api/v1/ku/scenario/concurrency", KUScenarioRequest(campus: campus, basis: basis, assumptions: assumptions)) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    func occupancy(basis: String, assumptions: [String: Double]?) async -> LoadState<KUOccupancy> {
        switch await post(KUOccupancy.self, "/api/v1/ku/scenario/occupancy", KUScenarioRequest(campus: campus, basis: basis, assumptions: assumptions)) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    func electrical(basis: String, assumedKw: Double?) async -> LoadState<KUElectrical> {
        switch await post(KUElectrical.self, "/api/v1/ku/scenario/electrical", KUScenarioRequest(campus: campus, basis: basis, assumedKw: assumedKw)) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    func costBatch(typeId: String?, counts: [Int], costs: [String: Double], demandScope: String) async -> LoadState<KUCostBatch> {
        let body = KUCostBatchRequest(campus: campus, typeId: typeId, counts: counts, costs: costs, demandScope: demandScope, assumptions: [:])
        switch await post(KUCostBatch.self, "/api/v1/ku/scenario/cost-batch", body) {
        case .success(let value): return .loaded(value)
        case .failure(let error): return .failed(message(error))
        }
    }

    // MARK: Export

    func exportFiles() async throws -> [URL] {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("EVisionKUExport-\(Int(Date().timeIntervalSince1970))")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let query = [URLQueryItem(name: "campus", value: campus)]
        var urls: [URL] = []
        let selection = try await APIClient.shared.getData(baseURL: baseURL, path: "/api/v1/ku/export/model-selection", query: query)
        let selectionURL = folder.appendingPathComponent("evision_ku_\(campus.lowercased())_model_selection.csv")
        try selection.write(to: selectionURL)
        urls.append(selectionURL)
        let whatIf = try await APIClient.shared.getData(baseURL: baseURL, path: "/api/v1/ku/export/whatif", query: query)
        let whatIfURL = folder.appendingPathComponent("evision_ku_\(campus.lowercased())_whatif.csv")
        try whatIf.write(to: whatIfURL)
        urls.append(whatIfURL)
        if let runId = forecast.value?.run?.forecastRunId {
            let run = try await APIClient.shared.getData(baseURL: baseURL, path: "/api/v1/ku/export/forecast-run",
                                                         query: query + [URLQueryItem(name: "run_id", value: runId)])
            let runURL = folder.appendingPathComponent("evision_ku_forecast_run_\(runId.prefix(8)).json")
            try run.write(to: runURL)
            urls.append(runURL)
        }
        return urls
    }

    // MARK: Derived

    var campusInfo: KUCampus? { context.value?.campuses.first { $0.campus == campus } }

    var mode: KUMode {
        KUMode(rawValue: forecast.value?.mode ?? campusInfo?.state.mode ?? "HISTORICAL") ?? .historical
    }

    var forecastMode: String { forecast.value?.forecastMode ?? "FIXED_ORIGIN" }

    var campusName: String { campusInfo?.campusName ?? (campus == "SAN" ? "SAN Campus" : "Main Campus") }

    /// The forecast row for the selected monthly horizon (Next month / +3 / +6 / +12).
    var selectedRow: KUForecastRow? {
        forecast.value?.forecast.first { $0.horizonMonths == horizon }
    }

    var horizons: [KUHorizon] {
        context.value?.horizons ?? [KUHorizon(months: 1, label: "Next month"), KUHorizon(months: 3, label: "+3 months"),
                                    KUHorizon(months: 6, label: "+6 months"), KUHorizon(months: 12, label: "+12 months")]
    }

    var freshnessText: String {
        guard let lastRefresh else { return "Not yet updated" }
        return "Updated \(lastRefresh.formatted(date: .omitted, time: .shortened))"
    }
}
