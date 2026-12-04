import Foundation
import SwiftUI

/// State for the Virtual EV Charging Site (Alia simulator). External Research only.
@MainActor
final class SiteStore: ObservableObject {
    @Published var overview: LoadState<SiteOverview> = .idle
    @Published var timeline: LoadState<SiteTimeline> = .idle
    @Published var performance: LoadState<SitePerformance> = .idle
    @Published var trust: LoadState<SiteTrust> = .idle
    @Published var config: LoadState<SiteConfig> = .idle
    @Published var awareness: LoadState<SiteAwareness> = .idle
    @Published var demo: LoadState<SiteResearchDemo> = .idle
    @Published var decisions: LoadState<[SiteDecision]> = .idle
    @Published var alerts: LoadState<[SiteAlert]> = .idle
    @Published var provenance: LoadState<SiteProvenance> = .idle
    @Published var actionError: String?
    @Published var busy = false
    @Published var timelineHours = 168
    @Published var lastRefresh: Date?
    // v19.2 forecast history (Live graph, Home summary, Insights accuracy). Refreshed with every live poll.
    @Published var history: LoadState<SiteForecastHistory> = .idle
    @Published var historyWindow: String = "24h" { didSet { if oldValue != historyWindow { Task { await refreshHistory() } } } }
    @Published var historyHorizon: Int = 1 { didSet { if oldValue != historyHorizon { Task { await refreshHistory() } } } }

    private var pollTask: Task<Void, Never>?

    private var baseURL: String {
        UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
    }

    var control: SiteControl? { overview.value?.control }

    // MARK: Polling

    func startPolling() {
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refreshLive()
                let seconds = max(2.0, min(10.0, self?.control?.secondsPerHour ?? 3.0))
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
        overview = .idle; timeline = .idle; performance = .idle; trust = .idle; config = .idle
        awareness = .idle; demo = .idle; decisions = .idle; alerts = .idle; provenance = .idle
        history = .idle
        actionError = nil
    }

    /// Observed hours (gaps explicit), saved forecasts, revisions and accuracy for the selected window and horizon.
    func refreshHistory() async {
        let q = [URLQueryItem(name: "window", value: historyWindow), URLQueryItem(name: "horizon", value: String(historyHorizon))]
        assign(await get(SiteForecastHistory.self, "/api/v1/site/forecast-history", q), to: \.history)
    }

    /// "Why this forecast?" for the newest forecast at a horizon, or for one saved forecast.
    func explainForecast(horizon: Int, forecastId: Int? = nil) async -> LoadState<ForecastExplanation> {
        var q = [URLQueryItem(name: "horizon", value: String(horizon))]
        if let forecastId { q.append(URLQueryItem(name: "forecast_id", value: String(forecastId))) }
        // The backend scores recent accuracy and grouped permutation importance on demand (about 5–20 s).
        switch await get(ForecastExplanation.self, "/api/v1/site/explain/forecast", q, timeout: 90) {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    /// "Why this decision?" — short-term target-hour status and the saved EV growth outlook decision.
    func explainDecision() async -> LoadState<DecisionExplanations> {
        switch await get(DecisionExplanations.self, "/api/v1/site/explain/decision") {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    /// Home / Live data: overview, timeline, alerts.
    func refreshLive() async {
        async let o: Result<SiteOverview, Error> = get(SiteOverview.self, "/api/v1/site/overview")
        async let t: Result<SiteTimeline, Error> = get(SiteTimeline.self, "/api/v1/site/timeline",
                                                       [URLQueryItem(name: "hours", value: String(timelineHours))])
        async let a: Result<[SiteAlert], Error> = get([SiteAlert].self, "/api/v1/site/alerts")
        async let h: Result<SiteForecastHistory, Error> = get(SiteForecastHistory.self, "/api/v1/site/forecast-history",
                                                             [URLQueryItem(name: "window", value: historyWindow),
                                                              URLQueryItem(name: "horizon", value: String(historyHorizon))])
        assign(await o, to: \.overview)
        assign(await t, to: \.timeline)
        assign(await a, to: \.alerts)
        assign(await h, to: \.history)
        lastRefresh = Date()
    }

    /// Insights data (heavier; loaded on demand).
    func refreshInsights() async {
        async let p: Result<SitePerformance, Error> = get(SitePerformance.self, "/api/v1/site/performance")
        async let tr: Result<SiteTrust, Error> = get(SiteTrust.self, "/api/v1/site/trust")
        async let c: Result<SiteConfig, Error> = get(SiteConfig.self, "/api/v1/site/config")
        async let r: Result<SiteAwareness, Error> = get(SiteAwareness.self, "/api/v1/site/recommendation")
        async let d: Result<[SiteDecision], Error> = get([SiteDecision].self, "/api/v1/site/decisions")
        async let pv: Result<SiteProvenance, Error> = get(SiteProvenance.self, "/api/v1/site/provenance")
        assign(await p, to: \.performance)
        assign(await tr, to: \.trust)
        assign(await c, to: \.config)
        assign(await r, to: \.awareness)
        assign(await d, to: \.decisions)
        assign(await pv, to: \.provenance)
    }

    // MARK: Clock

    func play() async { await send(SiteControlRequest(action: "play")) }
    func pause() async { await send(SiteControlRequest(action: "pause")) }
    func step(_ hours: Int = 1) async { await send(SiteControlRequest(action: "step", steps: hours)) }
    func setSpeed(_ secondsPerHour: Double) async { await send(SiteControlRequest(action: "speed", secondsPerHour: secondsPerHour)) }
    func resetSimulation() async { await send(SiteControlRequest(action: "reset", confirm: true)) }

    private func send(_ body: SiteControlRequest) async {
        busy = true
        defer { busy = false }
        switch await post(SiteControl.self, "/api/v1/site/control", body) {
        case .success: actionError = nil
        case .failure(let error): actionError = message(error)
        }
        await refreshLive()
    }

    // MARK: Configuration, what-if, optimizer

    func saveConfig(_ values: SiteConfigValues) async -> Bool {
        busy = true
        defer { busy = false }
        switch await post(SiteConfig.self, "/api/v1/site/config", SiteConfigBody(values: values)) {
        case .success(let saved):
            config = .loaded(saved)
            actionError = nil
            await refreshLive()
            if awareness.value != nil { assign(await get(SiteAwareness.self, "/api/v1/site/recommendation"), to: \.awareness) }
            return true
        case .failure(let error):
            actionError = message(error)
            return false
        }
    }

    /// NON-OPERATIONAL research demonstration for one target hour (+1, +6 or +24 h). `values` = what-if overrides.
    func runResearchDemo(horizon: Int, values: SiteConfigValues?, record: Bool = false) async {
        demo = .loading
        let body = SiteDemoRequest(horizon: horizon, overrides: values.map { SiteConfigBody(values: $0) }, record: record)
        assign(await post(SiteResearchDemo.self, "/api/v1/site/research-demo", body), to: \.demo)
        if record { assign(await get([SiteDecision].self, "/api/v1/site/decisions"), to: \.decisions) }
    }

    /// Record the operational target-hour awareness result in the audit log.
    func recordAwareness() async {
        busy = true
        defer { busy = false }
        switch await post(SiteAwareness.self, "/api/v1/site/awareness/record", SiteEmptyRequest()) {
        case .success(let rec):
            awareness = .loaded(rec)
            actionError = nil
            assign(await get([SiteDecision].self, "/api/v1/site/decisions"), to: \.decisions)
        case .failure(let error):
            actionError = message(error)
        }
    }

    // MARK: Networking

    private func assign<T>(_ result: Result<T, Error>, to keyPath: ReferenceWritableKeyPath<SiteStore, LoadState<T>>) {
        switch result {
        case .success(let value): self[keyPath: keyPath] = .loaded(value)
        case .failure(let error):
            // Keep the last good value on screen during a transient failure, but surface the error.
            if self[keyPath: keyPath].value == nil { self[keyPath: keyPath] = .failed(message(error)) }
            actionError = message(error)
        }
    }

    private func get<T: Decodable>(_ type: T.Type, _ path: String, _ query: [URLQueryItem] = [],
                                   timeout: TimeInterval? = nil) async -> Result<T, Error> {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: path, query: query, timeout: timeout)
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
