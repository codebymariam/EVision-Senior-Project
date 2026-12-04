import Foundation
import SwiftUI

/// v19.0 operator data: operations analytics, operator settings and EV Growth & Infrastructure Outlook,
/// for the virtual site (External Research) and KU Main / SAN. All reads are GET; writes go only to
/// operator settings and planning scenarios (never to measured data).
@MainActor
final class OperationsStore: ObservableObject {
    enum Context: Equatable {
        case site
        case ku(String)          // "MAIN" | "SAN"
        case mall                // v20.0 Mall Use Case (Simulated): outlook + "Why this decision?" only

        var basePath: String {
            switch self {
            case .site: return "/api/v1/site"
            case .ku: return "/api/v1/ku"
            case .mall: return "/api/v1/mall"
            }
        }
        var query: [URLQueryItem] {
            switch self {
            case .site, .mall: return []
            case .ku(let campus): return [URLQueryItem(name: "campus", value: campus)]
            }
        }
        var isSite: Bool { self == .site }
    }

    @Published var siteOps: LoadState<SiteOperations> = .idle
    @Published var kuOps: LoadState<KUOperations> = .idle
    @Published var settings: LoadState<OperatorSettings> = .idle
    @Published var outlookContext: LoadState<OutlookContext> = .idle
    @Published var scenarios: LoadState<[OutlookScenarioItem]> = .idle
    @Published var evaluation: LoadState<OutlookResult> = .idle
    @Published var selectedScenarioId: String?
    @Published var actionMessage: String?
    @Published var actionError: String?
    @Published var busy = false
    @Published private(set) var context: Context = .site

    private var pollTask: Task<Void, Never>?

    /// Virtual site only: refresh operations as simulated hours arrive.
    func startPolling(seconds: @escaping () -> Double) {
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                if self?.context == .site { await self?.refreshOperations() }
                let wait = max(5.0, min(20.0, seconds()))
                try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            }
        }
    }

    func stopPolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    private var baseURL: String {
        UserDefaults.standard.string(forKey: "apiBaseURL") ?? "http://127.0.0.1:8000"
    }

    func setContext(_ value: Context) {
        guard value != context else { return }
        context = value
        reset(keepContext: true)
    }

    func reset(keepContext: Bool = false) {
        if !keepContext { stopPolling() }
        siteOps = .idle; kuOps = .idle; settings = .idle; outlookContext = .idle; scenarios = .idle; evaluation = .idle
        selectedScenarioId = nil; actionMessage = nil; actionError = nil
        if !keepContext { context = .site }
    }

    // MARK: Operations

    func refreshOperations() async {
        switch context {
        case .site:
            if siteOps.value == nil { siteOps = .loading }
            assign(await get(SiteOperations.self, "/api/v1/site/operations", []), to: \.siteOps)
            if let s = siteOps.value?.settings { settings = .loaded(s) }
        case .ku(let campus):
            if kuOps.value == nil || kuOps.value?.campus != campus { kuOps = .loading }
            assign(await get(KUOperations.self, "/api/v1/ku/operations", context.query), to: \.kuOps)
            if let s = kuOps.value?.settings { settings = .loaded(s) }
        case .mall:
            break   // Mall operations come from MallStore (/api/v1/mall/overview)
        }
    }

    func saveSettings(_ values: OperatorSettingsValues) async -> Bool {
        busy = true
        defer { busy = false }
        do {
            let data = try await APIClient.shared.sendData(baseURL: baseURL, path: context.basePath + "/operator-settings",
                                                           query: context.query, method: "PUT", body: OperatorSettingsBody(values: values))
            settings = .loaded(try KUDecoder.decoder.decode(OperatorSettings.self, from: data))
            actionError = nil
            await refreshOperations()
            return true
        } catch {
            actionError = message(error)
            return false
        }
    }

    // MARK: Outlook

    func loadOutlook() async {
        assign(await get(OutlookContext.self, context.basePath + "/outlook/context", context.query), to: \.outlookContext)
        await loadScenarios()
        if selectedScenarioId == nil, let first = scenarios.value?.first { selectedScenarioId = first.scenarioId }
        if let id = selectedScenarioId { await evaluateSaved(id) } else { evaluation = .idle }
    }

    func loadScenarios() async {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: context.basePath + "/outlook/scenarios", query: context.query)
            scenarios = .loaded(try OutlookJSON.decoder.decode(OutlookScenarioList.self, from: data).scenarios)
        } catch {
            scenarios = .failed(message(error))
        }
    }

    func template() async -> OSPayload? {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: context.basePath + "/outlook/template", query: context.query)
            return try OutlookJSON.decoder.decode(OutlookTemplateResponse.self, from: data).scenario
        } catch {
            actionError = message(error)
            return nil
        }
    }

    func evaluateSaved(_ id: String) async {
        selectedScenarioId = id
        evaluation = .loading
        assign(await get(OutlookResult.self, context.basePath + "/outlook/scenarios/\(id)/evaluation", context.query), to: \.evaluation)
    }

    /// Preview without saving (editor "Calculate").
    func preview(_ payload: OSPayload) async -> LoadState<OutlookResult> {
        do {
            let data = try await APIClient.shared.sendData(baseURL: baseURL, path: context.basePath + "/outlook/evaluate",
                                                           query: context.query, method: "POST", body: OSRequest(scenario: payload))
            return .loaded(try KUDecoder.decoder.decode(OutlookResult.self, from: data))
        } catch {
            return .failed(message(error))
        }
    }

    func save(_ payload: OSPayload, scenarioId: String?) async -> Bool {
        busy = true
        defer { busy = false }
        do {
            let path = context.basePath + "/outlook/scenarios" + (scenarioId.map { "/\($0)" } ?? "")
            let data = try await APIClient.shared.sendData(baseURL: baseURL, path: path, query: context.query,
                                                           method: scenarioId == nil ? "POST" : "PUT", body: OSRequest(scenario: payload))
            let item = try OutlookJSON.decoder.decode(OutlookScenarioItem.self, from: data)
            actionError = nil
            actionMessage = "Saved “\(item.name)” (version \(item.version))."
            await loadScenarios()
            await evaluateSaved(item.scenarioId)
            await refreshOperations()
            return true
        } catch {
            actionError = message(error)
            return false
        }
    }

    func delete(_ id: String) async {
        do {
            _ = try await APIClient.shared.deleteData(baseURL: baseURL, path: context.basePath + "/outlook/scenarios/\(id)", query: context.query)
            if selectedScenarioId == id { selectedScenarioId = nil; evaluation = .idle }
            await loadScenarios()
            if let first = scenarios.value?.first { await evaluateSaved(first.scenarioId) }
            await refreshOperations()
        } catch {
            actionError = message(error)
        }
    }

    func record(_ id: String) async {
        do {
            let data = try await APIClient.shared.sendData(baseURL: baseURL, path: context.basePath + "/outlook/scenarios/\(id)/record",
                                                           query: context.query, method: "POST", body: [String: String]())
            let rec = try KUDecoder.decoder.decode(OutlookRecordResponse.self, from: data)
            actionMessage = "Recorded \(rec.recordId) · \(rec.decision) · checksum \(rec.inputChecksum.prefix(10))…"
            actionError = nil
        } catch {
            actionError = message(error)
        }
    }

    // MARK: v19.2 explanations

    /// "Why this decision?" for the current context (virtual site: short-term + outlook; KU: outlook).
    func explainDecision() async -> LoadState<DecisionExplanations> {
        switch await get(DecisionExplanations.self, context.basePath + "/explain/decision", context.query) {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    /// "Why this decision?" for one saved outlook scenario.
    func explainScenario(_ id: String) async -> LoadState<DecisionExplanation> {
        switch await get(DecisionExplanation.self, context.basePath + "/outlook/scenarios/\(id)/explanation", context.query) {
        case .success(let v): return .loaded(v)
        case .failure(let e): return .failed(message(e))
        }
    }

    // MARK: Networking

    private func get<T: Decodable>(_ type: T.Type, _ path: String, _ query: [URLQueryItem]) async -> Result<T, Error> {
        do {
            let data = try await APIClient.shared.getData(baseURL: baseURL, path: path, query: query)
            return .success(try KUDecoder.decoder.decode(type, from: data))
        } catch let error as DecodingError {
            return .failure(APIError.decoding(error))
        } catch {
            return .failure(error)
        }
    }

    private func assign<T>(_ result: Result<T, Error>, to keyPath: ReferenceWritableKeyPath<OperationsStore, LoadState<T>>) {
        switch result {
        case .success(let value): self[keyPath: keyPath] = .loaded(value)
        case .failure(let error):
            if self[keyPath: keyPath].value == nil { self[keyPath: keyPath] = .failed(message(error)) }
            actionError = message(error)
        }
    }

    private func message(_ error: Error) -> String {
        if let api = error as? APIError, let detail = api.serverDetail { return detail }
        return (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
    }
}
