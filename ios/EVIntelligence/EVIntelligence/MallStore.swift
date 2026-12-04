import Foundation
import SwiftUI

/// State for the Mall Use Case (Simulated) workspace. Talks only to /api/v1/mall/* (its own database, evision_mall).
/// Live data follows the simulated clock: every poll refreshes the overview, alerts and the selected forecast history.
@MainActor
final class MallStore: ObservableObject {
    @Published var overview: LoadState<MallOverview> = .idle
    @Published var chargers: LoadState<MallChargerList> = .idle
    @Published var alerts: LoadState<MallAlertList> = .idle
    @Published var history: LoadState<SiteForecastHistory> = .idle
    @Published var finance: LoadState<MallFinance> = .idle
    @Published var sessions: LoadState<MallSessionAnalytics> = .idle
    @Published var recentSessions: LoadState<MallSessionList> = .idle
    @Published var capacity: LoadState<MallCapacity> = .idle
    @Published var demand: LoadState<MallDemand> = .idle
    @Published var co2: LoadState<OpsCO2> = .idle
    @Published var expansion: LoadState<MallExpansion> = .idle
    @Published var settings: LoadState<MallSettings> = .idle
    @Published var actionError: String?
    @Published var busy = false
    @Published var lastRefresh: Date?

    /// Forecast-history selection: SITE or one charger, window and horizon.
    @Published var historyTarget: String = "SITE" { didSet { if oldValue != historyTarget { Task { await refreshHistory() } } } }
    @Published var historyWindow: String = "24h" { didSet { if oldValue != historyWindow { Task { await refreshHistory() } } } }
    @Published var historyHorizon: Int = 1 { didSet { if oldValue != historyHorizon { Task { await refreshHistory() } } } }
    @Published var financePeriod: String = "day" { didSet { if oldValue != financePeriod { Task { await refreshFinance() } } } }

    private var pollTask: Task<Void, Never>?
    private var lastClock: String?

    private var baseURL: String {
        UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
    }

    var control: MallControl? { overview.value?.control }
    var chargerTargets: [String] { ["SITE"] + (overview.value?.chargers?.map(\.chargerId) ?? []) }

    // MARK: Polling

    func startPolling() {
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refreshLive()
                let seconds = max(2.0, min(10.0, self?.control?.secondsPerHour ?? 5.0))
                try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
            }
        }
    }

    func stopPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    func reset() {
        stopPolling()
        overview = .idle; chargers = .idle; alerts = .idle; history = .idle; finance = .idle; sessions = .idle
        recentSessions = .idle; capacity = .idle; demand = .idle; co2 = .idle; expansion = .idle; settings = .idle
        actionError = nil; lastClock = nil
    }

    /// Home / Live: overview, alerts and forecast history. Heavier analytics refresh when the simulated clock moves.
    func refreshLive() async {
        async let o: Result<MallOverview, Error> = get(MallOverview.self, "/api/v1/mall/overview")
        async let a: Result<MallAlertList, Error> = get(MallAlertList.self, "/api/v1/mall/alerts")
        async let h: Result<SiteForecastHistory, Error> = get(SiteForecastHistory.self, "/api/v1/mall/forecast-history", historyQuery)
        assign(await o, to: \.overview)
        assign(await a, to: \.alerts)
        assign(await h, to: \.history)
        lastRefresh = Date()
        let clock = overview.value?.clock
        if clock != lastClock {
            lastClock = clock
            if finance.value != nil { await refreshFinance() }
            if sessions.value != nil || capacity.value != nil { await refreshAnalytics() }
        }
    }

    private var historyQuery: [URLQueryItem] {
        [URLQueryItem(name: "target", value: historyTarget), URLQueryItem(name: "window", value: historyWindow),
         URLQueryItem(name: "horizon", value: String(historyHorizon))]
    }

    func refreshHistory() async {
        assign(await get(SiteForecastHistory.self, "/api/v1/mall/forecast-history", historyQuery), to: \.history)
    }

    func refreshFinance() async {
        assign(await get(MallFinance.self, "/api/v1/mall/finance", [URLQueryItem(name: "period", value: financePeriod)]), to: \.finance)
    }

    /// Insights: sessions, capacity, demand trends, CO₂e and the charger list.
    func refreshAnalytics() async {
        async let s: Result<MallSessionAnalytics, Error> = get(MallSessionAnalytics.self, "/api/v1/mall/sessions/analytics")
        async let r: Result<MallSessionList, Error> = get(MallSessionList.self, "/api/v1/mall/sessions", [URLQueryItem(name: "limit", value: "40")])
        async let c: Result<MallCapacity, Error> = get(MallCapacity.self, "/api/v1/mall/capacity")
        async let d: Result<MallDemand, Error> = get(MallDemand.self, "/api/v1/mall/demand")
        async let e: Result<OpsCO2, Error> = get(OpsCO2.self, "/api/v1/mall/co2")
        async let ch: Result<MallChargerList, Error> = get(MallChargerList.self, "/api/v1/mall/chargers")
        assign(await s, to: \.sessions)
        assign(await r, to: \.recentSessions)
        assign(await c, to: \.capacity)
        assign(await d, to: \.demand)
        assign(await e, to: \.co2)
        assign(await ch, to: \.chargers)
    }

    func refreshExpansion() async {
        if expansion.value == nil { expansion = .loading }
        assign(await get(MallExpansion.self, "/api/v1/mall/expansion", []), to: \.expansion)
    }

    func refreshSettings() async {
        assign(await get(MallSettings.self, "/api/v1/mall/settings"), to: \.settings)
    }

    func chargerDetail(_ id: String) async -> LoadState<MallChargerDetail> {
        switch await get(MallChargerDetail.self, "/api/v1/mall/chargers/\(id)") {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    func explainForecast(target: String, horizon: Int, forecastId: Int? = nil) async -> LoadState<ForecastExplanation> {
        var q = [URLQueryItem(name: "target", value: target), URLQueryItem(name: "horizon", value: String(horizon))]
        if let forecastId { q.append(URLQueryItem(name: "forecast_id", value: String(forecastId))) }
        switch await get(ForecastExplanation.self, "/api/v1/mall/explain/forecast", q) {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    func explainDecision() async -> LoadState<MallDecisionExplanations> {
        switch await get(MallDecisionExplanations.self, "/api/v1/mall/explain/decision") {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    // MARK: Clock and settings

    func play() async { await send(MallControlRequest(action: "play")) }
    func pause() async { await send(MallControlRequest(action: "pause")) }
    func step(_ hours: Int = 1) async { await send(MallControlRequest(action: "step", steps: hours)) }
    func setSpeed(_ secondsPerHour: Double) async { await send(MallControlRequest(action: "speed", secondsPerHour: secondsPerHour)) }
    /// Removes the live simulated hours and returns to the end of the generated history (history itself is kept).
    func resetSimulation() async { await send(MallControlRequest(action: "reset", confirm: true)) }

    private func send(_ body: MallControlRequest) async {
        busy = true
        defer { busy = false }
        switch await post(MallControl.self, "/api/v1/mall/control", body) {
        case .success: actionError = nil
        case .failure(let error): actionError = message(error)
        }
        await refreshLive()
    }

    func saveSettings(_ values: MallSettingsValues) async -> Bool {
        busy = true
        defer { busy = false }
        do {
            let data = try await APIClient.shared.sendData(baseURL: baseURL, path: "/api/v1/mall/settings", query: [], method: "PUT",
                                                           body: MallSettingsBody(values: values))
            settings = .loaded(try KUDecoder.decoder.decode(MallSettings.self, from: data))
            actionError = nil
            await refreshLive()
            await refreshFinance()
            return true
        } catch {
            actionError = message(error)
            return false
        }
    }

    // MARK: Networking

    private func assign<T>(_ result: Result<T, Error>, to keyPath: ReferenceWritableKeyPath<MallStore, LoadState<T>>) {
        switch result {
        case .success(let value): self[keyPath: keyPath] = .loaded(value)
        case .failure(let error):
            // Keep the last good value during a transient failure, but surface the error.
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
        (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
    }
}
