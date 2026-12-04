import Foundation
import SwiftUI

/// The three External Research workflows. A dataset is not a tenant.
enum ResearchDataset: String, CaseIterable, Identifiable {
    case acn = "ACN"
    case urbanev = "URBANEV"
    case simulator = "SIMULATOR"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .acn: return "ACN Historical Replay"
        case .urbanev: return "UrbanEV Trust Study"
        case .simulator: return "Virtual Charging Site"
        }
    }

    var symbol: String {
        switch self {
        case .acn: return "clock.arrow.circlepath"
        case .urbanev: return "arrow.triangle.branch"
        case .simulator: return "waveform.path.ecg"
        }
    }

    var mode: DataModeKind {
        switch self {
        case .acn: return .replayedExternal
        case .urbanev: return .sourceClock
        case .simulator: return .simulatedLive
        }
    }
}

/// External Research state. Every dataset keeps its own state and a dataset
/// switch clears everything that belongs to the previous one, so no trust
/// action, planning result, outcome or forecast can leak across datasets.
@MainActor
final class ResearchStore: ObservableObject {
    // MARK: Selection
    @Published private(set) var dataset: ResearchDataset
    @Published var acnReconstruction: String = "ACN_constrained"
    @Published var horizon: Int = 1
    @Published var urbanZone: String = ""
    @Published var urbanHistory: Int = 14
    @Published var urbanTask: String = "h1"
    @Published var urbanOriginIndex: Int = 0
    @Published var selectedEpisodeId: String?

    // MARK: Shared
    @Published var context: LoadState<ResearchContext> = .idle
    @Published var systemAlerts: LoadState<SystemAlerts> = .idle
    @Published var passport: LoadState<EvidencePassportDoc> = .idle
    @Published var lastRefresh: Date?

    // MARK: ACN
    @Published var acnReconstructions: [AcnReconstruction] = []
    @Published var acnFrame: LoadState<AcnFrame> = .idle
    @Published var acnSeries: LoadState<AcnSeries> = .idle
    @Published var acnEvaluation: LoadState<ForecastEvaluation> = .idle
    @Published var replayBusy = false

    // MARK: UrbanEV
    @Published var urbanOptions: LoadState<UrbanEvOptions> = .idle
    @Published var urbanRecord: LoadState<UrbanEvRecord> = .idle
    @Published var urbanSeries: LoadState<UrbanEvSeries> = .idle
    @Published var gateSummary: LoadState<GateSummary> = .idle
    @Published var episodes: LoadState<ScenarioEpisodeList> = .idle
    @Published var episodeDetail: LoadState<ScenarioEpisodeDetail> = .idle
    @Published var urbanOffline: LoadState<OfflineEvaluation> = .idle

    // MARK: Simulator
    @Published var simulatorSummary: LoadState<Team1SimulatorSummary> = .idle
    @Published var simulatorSeries: LoadState<SimulatorSeries> = .idle
    @Published var simulatorQuarantine: LoadState<[SimulatorQuarantineItem]> = .idle

    // MARK: Team 2 planning (always scoped to the active dataset)
    @Published var planningProfiles: LoadState<PlanningProfiles> = .idle
    @Published var planningRuns: LoadState<[DecisionRun]> = .idle
    @Published var latestRun: DecisionRun?
    @Published var latestRealized: RealizedOutcome?
    @Published var planningError: String?
    @Published var isPlanning = false

    private var generation = 0
    private var pollTask: Task<Void, Never>?
    private var loadedSeriesKey: String?

    init() {
        let stored = UserDefaults.standard.string(forKey: "researchDataset.v184") ?? ResearchDataset.simulator.rawValue
        dataset = ResearchDataset(rawValue: stored) ?? .simulator
    }

    private var baseURL: String {
        UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
    }

    // MARK: Dataset switching

    func selectDataset(_ newValue: ResearchDataset) {
        guard newValue != dataset else { return }
        generation += 1
        dataset = newValue
        UserDefaults.standard.set(newValue.rawValue, forKey: "researchDataset.v184")
        clearDatasetState()
        Task { await refresh(full: true) }
    }

    /// Clear trust action, planning result, scenario, outcome, forecast cards
    /// and source-specific series so nothing from another dataset can remain.
    private func clearDatasetState() {
        acnFrame = .idle
        acnSeries = .idle
        acnEvaluation = .idle
        urbanRecord = .idle
        urbanSeries = .idle
        gateSummary = .idle
        episodes = .idle
        episodeDetail = .idle
        urbanOffline = .idle
        selectedEpisodeId = nil
        simulatorSummary = .idle
        simulatorSeries = .idle
        simulatorQuarantine = .idle
        planningRuns = .idle
        latestRun = nil
        latestRealized = nil
        planningError = nil
        horizon = 1
        loadedSeriesKey = nil
    }

    func resetAll() {
        stopPolling()
        generation += 1
        clearDatasetState()
        context = .idle
        systemAlerts = .idle
        passport = .idle
        acnReconstructions = []
        urbanOptions = .idle
        planningProfiles = .idle
    }

    // MARK: Polling

    func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            await self?.refresh(full: true)
            while !Task.isCancelled {
                let interval = self?.pollInterval ?? 10
                try? await Task.sleep(nanoseconds: UInt64(interval * 1_000_000_000))
                if Task.isCancelled { break }
                await self?.refresh(full: false)
            }
        }
    }

    func stopPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    var pollInterval: Double {
        switch dataset {
        case .simulator: return 3
        case .acn: return (acnFrame.value?.state.isPlaying ?? false) ? 1 : 8
        case .urbanev: return 15
        }
    }

    // MARK: Generic fetch helpers

    private func fetch<T: Decodable>(_ type: T.Type, _ path: String, _ query: [String: String] = [:]) async -> Result<T, Error> {
        do {
            let items = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: path, query: items)
            // Decoded here, as APIClient.get would (plain JSONDecoder, failures reported as APIError.decoding).
            do { return .success(try JSONDecoder().decode(type, from: data)) } catch { throw APIError.decoding(error) }
        } catch {
            return .failure(error)
        }
    }

    private func message(_ error: Error) -> String {
        if let api = error as? APIError {
            if api.statusCode == 409 { return api.serverDetail ?? "Research data not imported yet." }
            return api.localizedDescription
        }
        return error.localizedDescription
    }

    private func assign<T>(_ result: Result<T, Error>, generation token: Int, to apply: (LoadState<T>) -> Void) {
        guard token == generation else { return }  // response for a previous dataset: discard
        switch result {
        case .success(let value): apply(.loaded(value))
        case .failure(let error): apply(.failed(message(error)))
        }
    }

    // MARK: Refresh

    func refresh(full: Bool) async {
        let token = generation
        if full || context.value == nil {
            assign(await fetch(ResearchContext.self, "/api/v1/research/context"), generation: token) { self.context = $0 }
        }
        switch dataset {
        case .acn: await refreshACN(token: token, full: full)
        case .urbanev: await refreshUrbanEV(token: token, full: full)
        case .simulator: await refreshSimulator(token: token)
        }
        assign(await fetch(SystemAlerts.self, "/api/v1/research/alerts/system"), generation: token) { self.systemAlerts = $0 }
        if full || planningRuns.value == nil {
            await refreshPlanningRuns(token: token)
        }
        if token == generation { lastRefresh = Date() }
    }

    private func refreshACN(token: Int, full: Bool) async {
        if acnReconstructions.isEmpty || full {
            if case .success(let list) = await fetch([AcnReconstruction].self, "/api/v1/research/acn/reconstructions") {
                acnReconstructions = list
                if !list.contains(where: { $0.reconstruction == acnReconstruction }), let first = list.first {
                    acnReconstruction = first.reconstruction
                }
            }
        }
        let params = ["reconstruction": acnReconstruction, "horizon": String(horizon)]
        assign(await fetch(AcnFrame.self, "/api/v1/research/acn/replay/frame", params), generation: token) { self.acnFrame = $0 }
        assign(await fetch(AcnSeries.self, "/api/v1/research/acn/series", params.merging(["lookback_hours": "48"]) { a, _ in a }),
               generation: token) { self.acnSeries = $0 }
        assign(await fetch(ForecastEvaluation.self, "/api/v1/research/acn/evaluation", params), generation: token) { self.acnEvaluation = $0 }
    }

    private func refreshUrbanEV(token: Int, full: Bool) async {
        if urbanOptions.value == nil || full {
            assign(await fetch(UrbanEvOptions.self, "/api/v1/research/urbanev/options"), generation: token) { self.urbanOptions = $0 }
        }
        guard let options = urbanOptions.value else { return }
        if urbanZone.isEmpty || !options.zones.contains(urbanZone) { urbanZone = options.zones.first ?? "" }
        if !options.historyDays.contains(urbanHistory) { urbanHistory = options.historyDays.first ?? 14 }
        if !options.tasks.contains(where: { $0.task == urbanTask }) { urbanTask = options.tasks.first?.task ?? "h1" }
        urbanOriginIndex = min(max(0, urbanOriginIndex), max(0, options.origins.count - 1))
        guard !options.origins.isEmpty else { return }
        let origin = options.origins[urbanOriginIndex]
        let key = ["zone": urbanZone, "history_days": String(urbanHistory), "task": urbanTask]
        assign(await fetch(UrbanEvRecord.self, "/api/v1/research/urbanev/record", key.merging(["origin": origin]) { a, _ in a }),
               generation: token) { self.urbanRecord = $0 }
        let seriesKey = "\(urbanZone)|\(urbanHistory)|\(urbanTask)"
        if full || loadedSeriesKey != seriesKey || urbanSeries.value == nil {
            assign(await fetch(UrbanEvSeries.self, "/api/v1/research/urbanev/series", key), generation: token) { self.urbanSeries = $0 }
            assign(await fetch(GateSummary.self, "/api/v1/research/urbanev/gate-summary",
                               ["zone": urbanZone, "history_days": String(urbanHistory)]), generation: token) { self.gateSummary = $0 }
            assign(await fetch(ScenarioEpisodeList.self, "/api/v1/research/scenarios/episodes",
                               ["zone": urbanZone, "history_days": String(urbanHistory)]), generation: token) { self.episodes = $0 }
            assign(await fetch(OfflineEvaluation.self, "/api/v1/research/urbanev/offline-evaluation", key), generation: token) { self.urbanOffline = $0 }
            if token == generation { loadedSeriesKey = seriesKey }
        }
    }

    private func refreshSimulator(token: Int) async {
        assign(await fetch(Team1SimulatorSummary.self, "/api/v1/team1/simulator/summary"), generation: token) { self.simulatorSummary = $0 }
        assign(await fetch(SimulatorSeries.self, "/api/v1/research/simulator/series",
                           ["horizon": String(horizon), "lookback_hours": "48"]), generation: token) { self.simulatorSeries = $0 }
        assign(await fetch([SimulatorQuarantineItem].self, "/api/v1/research/simulator/quarantine", ["limit": "50"]),
               generation: token) { self.simulatorQuarantine = $0 }
    }

    private func refreshPlanningRuns(token: Int) async {
        guard dataset != .acn else {
            if token == generation { planningRuns = .loaded([]) }
            return
        }
        assign(await fetch([DecisionRun].self, "/api/v1/research/planning/runs", ["dataset_id": dataset.rawValue, "limit": "20"]),
               generation: token) { self.planningRuns = $0 }
    }

    func loadPassport() async {
        passport = .loading
        let result = await fetch(EvidencePassportDoc.self, "/api/v1/research/passport")
        switch result {
        case .success(let value): passport = .loaded(value)
        case .failure(let error): passport = .failed(message(error))
        }
    }

    func loadProfiles() async {
        if planningProfiles.value != nil { return }
        let result = await fetch(PlanningProfiles.self, "/api/v1/research/planning/profiles")
        switch result {
        case .success(let value): planningProfiles = .loaded(value)
        case .failure(let error): planningProfiles = .failed(message(error))
        }
    }

    // MARK: Selection changes

    func setHorizon(_ value: Int) {
        guard value != horizon else { return }
        horizon = value
        Task {
            if dataset == .acn { await replay("horizon", value: .int(value)) } else { await refresh(full: false) }
        }
    }

    func setReconstruction(_ value: String) {
        guard value != acnReconstruction else { return }
        generation += 1
        acnReconstruction = value
        acnFrame = .idle
        acnSeries = .idle
        acnEvaluation = .idle
        Task { await refresh(full: false) }
    }

    func setUrbanSelection(zone: String? = nil, history: Int? = nil, task: String? = nil) {
        generation += 1
        if let zone { urbanZone = zone }
        if let history { urbanHistory = history }
        if let task { urbanTask = task }
        urbanRecord = .idle
        selectedEpisodeId = nil
        episodeDetail = .idle
        latestRun = nil
        latestRealized = nil
        Task { await refresh(full: false) }
    }

    func stepOrigin(_ delta: Int) {
        guard let count = urbanOptions.value?.origins.count, count > 0 else { return }
        urbanOriginIndex = min(max(0, urbanOriginIndex + delta), count - 1)
        latestRun = nil
        latestRealized = nil
        Task { await refresh(full: false) }
    }

    func setOriginIndex(_ index: Int) {
        guard let count = urbanOptions.value?.origins.count, count > 0 else { return }
        urbanOriginIndex = min(max(0, index), count - 1)
        latestRun = nil
        latestRealized = nil
        Task { await refresh(full: false) }
    }

    func selectEpisode(_ id: String?) {
        selectedEpisodeId = id
        guard let id else {
            episodeDetail = .idle
            return
        }
        episodeDetail = .loading
        let token = generation
        Task {
            let result = await fetch(ScenarioEpisodeDetail.self, "/api/v1/research/scenarios/episodes/\(id)")
            assign(result, generation: token) { self.episodeDetail = $0 }
        }
    }

    // MARK: Replay controls (server enforces availability)

    enum ControlValue: Encodable {
        case int(Int), double(Double), string(String), none

        func encode(to encoder: Encoder) throws {
            var container = encoder.singleValueContainer()
            switch self {
            case .int(let value): try container.encode(value)
            case .double(let value): try container.encode(value)
            case .string(let value): try container.encode(value)
            case .none: try container.encodeNil()
            }
        }
    }

    private struct ControlBody: Encodable {
        let reconstruction: String
        let action: String
        let value: ControlValue
    }

    func replay(_ action: String, value: ControlValue = .none) async {
        replayBusy = true
        defer { replayBusy = false }
        do {
            _ = try await APIClient.shared.post(
                ReplayState.self, baseURL: baseURL, path: "/api/v1/research/acn/replay/control",
                body: ControlBody(reconstruction: acnReconstruction, action: action, value: value)
            )
        } catch {
            acnFrame = .failed(message(error))
        }
        await refresh(full: false)
    }

    // MARK: Team 2 planning

    func runPlanning(_ request: PlanningRunRequest) async {
        isPlanning = true
        planningError = nil
        defer { isPlanning = false }
        let token = generation
        do {
            let run = try await APIClient.shared.post(
                DecisionRun.self, baseURL: baseURL, path: "/api/v1/research/planning/runs", body: request
            )
            guard token == generation else { return }
            latestRun = run
            latestRealized = nil
            await refreshPlanningRuns(token: token)
            if run.datasetId == "SIMULATOR" { await loadRealized(run.decisionRunId) }
        } catch {
            if token == generation { planningError = message(error) }
        }
    }

    func loadRealized(_ runId: String) async {
        let token = generation
        let result = await fetch(RealizedOutcome.self, "/api/v1/research/planning/runs/\(runId)/realized")
        if token == generation, case .success(let value) = result { latestRealized = value }
    }

    // MARK: Export

    func exportFiles() async throws -> [URL] {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("EVisionExport-\(Int(Date().timeIntervalSince1970))")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let bundle = try await APIClient.shared.getData(baseURL: baseURL, path: "/api/v1/research/export/bundle")
        let csv = try await APIClient.shared.getData(baseURL: baseURL, path: "/api/v1/research/export/decision-runs.csv")
        let bundleURL = folder.appendingPathComponent("evision_research_bundle.json")
        let csvURL = folder.appendingPathComponent("evision_team2_decision_runs.csv")
        try bundle.write(to: bundleURL)
        try csv.write(to: csvURL)
        return [bundleURL, csvURL]
    }

    // MARK: Derived

    var activeSiteLabel: String {
        switch dataset {
        case .acn:
            return acnReconstructions.first(where: { $0.reconstruction == acnReconstruction })?.displayName
                ?? acnReconstruction.replacingOccurrences(of: "_", with: " ")
        case .urbanev:
            return urbanZone.isEmpty ? "Zone" : urbanZone.replacingOccurrences(of: "UrbanEV_zone_", with: "Zone ")
        case .simulator:
            return "Synthetic · profile from real ACN / Norway / UrbanEV data"
        }
    }

    var currentOrigin: String? {
        guard let origins = urbanOptions.value?.origins, origins.indices.contains(urbanOriginIndex) else { return nil }
        return origins[urbanOriginIndex]
    }

    var freshnessText: String {
        guard let lastRefresh else { return "Not yet updated" }
        return "Updated \(lastRefresh.formatted(date: .omitted, time: .shortened))"
    }
}
