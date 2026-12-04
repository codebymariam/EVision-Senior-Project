import Foundation

// MARK: - KU monthly workspace models (/api/v1/ku/*)
//
// Decoded with `KUDecoder.decoder` (convertFromSnakeCase). Every optional field
// stays optional: a missing value is shown as "Unavailable", never as 0.

enum KUDecoder {
    static var decoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }
}

/// A JSON scalar (assumption values can be numbers, strings or null).
enum KUValue: Codable, Equatable, Hashable {
    case number(Double)
    case string(String)
    case bool(Bool)
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null; return }
        if let value = try? container.decode(Bool.self) { self = .bool(value); return }
        if let value = try? container.decode(Double.self) { self = .number(value); return }
        if let value = try? container.decode(String.self) { self = .string(value); return }
        self = .null
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .number(let value): try container.encode(value)
        case .string(let value): try container.encode(value)
        case .bool(let value): try container.encode(value)
        case .null: try container.encodeNil()
        }
    }

    var double: Double? {
        if case .number(let value) = self { return value }
        return nil
    }

    var display: String {
        switch self {
        case .number(let value): return value == value.rounded() && abs(value) < 1e9 ? String(Int(value)) : String(format: "%.2f", value)
        case .string(let value): return value
        case .bool(let value): return value ? "Yes" : "No"
        case .null: return "Not set"
        }
    }
}

/// "YYYY-MM" month keys used by the KU API.
enum MonthKey {
    private static var utc: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
        return calendar
    }

    static func date(_ key: String) -> Date? {
        let parts = key.split(separator: "-")
        guard parts.count == 2, let year = Int(parts[0]), let month = Int(parts[1]) else { return nil }
        return utc.date(from: DateComponents(year: year, month: month, day: 1))
    }

    static func label(_ key: String?) -> String {
        guard let key, let date = date(key) else { return "Unavailable" }
        return label(date)
    }

    static func label(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "MMM yyyy"
        return formatter.string(from: date)
    }

    static func short(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "MMM yy"
        return formatter.string(from: date)
    }
}

// MARK: Context

struct KUContext: Codable {
    let tenant: String
    let organizationName: String
    let semantics: String
    let horizons: [KUHorizon]
    let campuses: [KUCampus]
    let liveNote: String
}

struct KUHorizon: Codable, Hashable, Identifiable {
    let months: Int
    let label: String
    var id: Int { months }
}

struct KUCampus: Codable, Identifiable {
    let campus: String
    let campusName: String
    let inventory: KUInventorySummary
    let data: KUDataSummary
    let forecastAvailable: Bool
    let forecastKind: String?
    let forecastUnavailableReason: String?
    let modesAvailable: [String]
    let state: KUReplayState
    let sourceLabel: String
    var id: String { campus }
}

struct KUInventorySummary: Codable {
    let sourceLabel: String?
    let evidence: String?
    let listedAssets: Int
    let meteredAssets: Int
    let unmeteredAssets: Int
    let listedKwTotal: Double?
    let listedKwMetered: Double?
    let loadSettingKwTotal: Double?
    let loadSettingAvailable: Bool
    let portsVerified: Bool
    let portCountTotal: Int?
    let portCountEvidence: String
    let byMake: [String: Int]
    let byBuilding: [String: Int]
    let electricalLimitKw: Double?
    let electricalLimitEvidence: String
    let costEvidence: String
}

struct KUDataSummary: Codable {
    let name: String
    let months: Int
    let firstMonth: String?
    let lastMonth: String?
    let scopeLabel: String
    let meters: [String]
    let sources: [String]
}

struct KUReplayState: Codable, Equatable {
    let campus: String
    let mode: String
    let forecastMode: String
    let cutoff: String?
    let revealedCount: Int
    let visibleThrough: String?
    let simSeed: Int?
    let updatedAt: String?
}

// MARK: Forecast view

struct KUMonthValue: Codable, Identifiable, Equatable {
    let month: String
    let kwh: Double
    let kind: String
    let label: String
    var id: String { "\(kind)-\(month)" }
}

struct KUForecastRow: Codable, Identifiable, Equatable {
    let targetMonth: String
    let targetLabel: String
    let horizonMonths: Int
    let p50Kwh: Double
    let intervalLoKwh: Double?
    let intervalHiKwh: Double?
    let intervalLevel: Double?
    let intervalNErrors: Int?
    let intervalClippedAtZero: Bool?
    let intervalStatus: String?
    let components: [KUComponent]?
    var id: String { targetMonth }
}

struct KUComponent: Codable, Identifiable, Equatable {
    let name: String
    let kwh: Double
    var id: String { name }
}

struct KUPreviousForecast: Codable, Equatable {
    let vintage: String
    let forecastRunId: String
    let model: String
    let rows: [KUForecastRow]
}

struct KUPair: Codable, Identifiable, Equatable {
    let targetMonth: String
    let forecastP50Kwh: Double
    let observedKwh: Double
    let errorKwh: Double
    let absErrorKwh: Double
    let horizonMonths: Int
    let insideInterval: Bool?
    var id: String { targetMonth }
}

struct KUMetrics: Codable, Equatable {
    let nPairs: Int?
    let mae: Double?
    let rmse: Double?
    let smape: Double?
    let bias: Double?
    let intervalCoverage: Double?
    let shown: Bool?
    let note: String?
}

struct KUValidation: Codable, Equatable {
    let nPairs: Int?
    let mae: Double?
    let rmse: Double?
    let smape: Double?
    let bias: Double?
    let maxAbsError: Double?
    let foldMaeCv: Double?
    let intervalCoverage: Double?
    let intervalMeanWidth: Double?
    let nIntervals: Int?
}

struct KURunSummary: Codable, Equatable {
    let forecastRunId: String
    let forecastVintage: String
    let vintageKind: String
    let trainingStart: String?
    let trainingEnd: String?
    let nTrainingMonths: Int
    let selectedKey: String
    let selectedName: String
    let family: String
    let explanationMethod: String
    let whySelected: String
    let validation: KUValidation?
    let hybridWon: Bool
    let candidatesEvaluated: Int?
    let intervalMethod: String
    let createdAt: String?
    let methodClass: String?
    let forecastSource: String?
}

struct KUReplayInfo: Codable, Equatable {
    let cutoff: String?
    let revealedCount: Int
    let maxReveal: Int
    let visibleThrough: String?
    let clockLabel: String
    let nextMonth: String?
    let hiddenMonthsRemaining: Int
    let canStepForward: Bool
    let canStepBack: Bool
    let boundaryMonth: String?
}

struct KUExcludedMonth: Codable, Identifiable, Equatable {
    let month: String
    let reason: String
    let flags: [String]
    var id: String { month }
}

struct KUForecastView: Codable {
    let campus: String
    let campusName: String
    let mode: String
    let forecastMode: String
    let sourceLabel: String
    let forecastLabel: String
    let scopeLabel: String
    let available: Bool
    let reason: String?
    let history: [KUMonthValue]
    let observedAfter: [KUMonthValue]
    let observedAfterLabel: String
    let forecast: [KUForecastRow]
    let previousForecast: KUPreviousForecast?
    let pairs: [KUPair]
    let metrics: KUMetrics?
    let run: KURunSummary?
    let replay: KUReplayInfo?
    let excludedMonths: [KUExcludedMonth]
    // v18.3 best-available evidence
    let scope: String?
    let shortHistory: Bool?
    let evidence: String?
    let methodClass: String?
    let forecastSource: String?
    let sourceReasons: [String]?
    let scenarioFallback: KUScenarioFallback?
    let evidenceQuality: KUEvidenceQuality?
    let scopeNote: String?
    /// Set only for SAN-style short-history replay (few test months → illustration only).
    let replayNote: String?

    var isShortHistory: Bool { shortHistory == true }
}

// MARK: Model Lab

struct KUWhySelected: Codable, Equatable {
    let summary: String
    let evidence: [String]
    let objective: String
}

struct KUCandidate: Codable, Identifiable, Equatable {
    let key: String
    let name: String
    let family: String
    let nParams: Int?
    let minTrain: Int?
    let explanationMethod: String?
    let description: String?
    let status: String
    let reason: String?
    let convergenceWarningFolds: Int?
    let eligible: Bool?
    let validation: KUValidation?
    let rank: Int?
    let selected: Bool?
    var id: String { key }
}

struct KUSkipped: Codable, Identifiable, Equatable {
    let key: String
    let name: String
    let reason: String?
    var id: String { key }
}

struct KUWeight: Codable, Identifiable, Equatable {
    let key: String
    let name: String
    let weight: Double
    let validationMae: Double?
    var id: String { key }
}

struct KUHybrid: Codable, Equatable {
    let evaluated: Bool
    let won: Bool
    let validation: KUValidation?
    let finalWeights: [KUWeight]
}

struct KUSelected: Codable, Equatable {
    let key: String
    let name: String
    let family: String
    let explanationMethod: String
    let validation: KUValidation?
    let whySelected: KUWhySelected
    let hybridWonValidation: Bool
}

struct KUValidationDesign: Codable, Equatable {
    let method: String
    let nFolds: Int
    let warmupFolds: Int
    let scoringFolds: Int
    let origins: [String]
    let maxHorizon: Int
    let firstFoldTrainingMonths: Int
    let scoringOrigins: [String]
}

struct KUShap: Codable, Equatable {
    let computed: Bool
    let reason: String
}

struct KUModelLab: Codable {
    let forecastRunId: String
    let forecastVintage: String
    let vintageKind: String
    let campus: String
    let scope: String
    let trainingStart: String?
    let trainingEnd: String?
    let nTrainingMonths: Int
    let dataSourceVersion: String
    let configHash: String
    let labVersion: String
    let createdAt: String?
    let selectionObjective: String
    let intervalMethod: String
    let validationDesign: KUValidationDesign?
    let candidatesConsidered: Int?
    let candidatesEvaluated: Int?
    let candidatesSkipped: [KUSkipped]?
    let candidatesFailed: [KUSkipped]?
    let leaderboard: [KUCandidate]
    let selected: KUSelected?
    let hybrid: KUHybrid?
    let shap: KUShap
    let status: String
    let methodClass: String?
    let forecastSource: String?
    let sourceReasons: [String]?
}

// MARK: Explanations

struct KUParamRow: Codable, Identifiable, Equatable {
    let name: String
    let value: String
    var id: String { name }
}

struct KUComponentForecast: Codable, Identifiable, Equatable {
    let name: String
    let weight: Double
    let p50Kwh: Double
    var id: String { name }
}

struct KUExplanation: Codable, Equatable {
    let available: Bool
    let reason: String?
    let modelKey: String?
    let modelName: String?
    let family: String?
    let explanationMethod: String?
    let shap: Bool?
    let shapNote: String?
    let targetMonth: String?
    let horizonMonths: Int?
    let p50Kwh: Double?
    let intervalLoKwh: Double?
    let intervalHiKwh: Double?
    let components: [KUComponent]?
    let componentsSumKwh: Double?
    let componentsExact: Bool?
    let notes: [String]?
    let weights: [KUWeight]?
    let componentForecasts: [KUComponentForecast]?
    let forecastRunId: String?
    let forecastVintage: String?
    let whySelected: KUWhySelected?
    let explanationType: String?
    let paramsDisplay: [KUParamRow]?
}

struct KUSurprise: Codable, Identifiable, Equatable {
    let month: String
    let actualKwh: Double
    let previousForecastKwh: Double
    let surpriseKwh: Double
    let outsideInterval: Bool
    var id: String { month }
}

struct KUForecastChange: Codable, Equatable {
    let available: Bool
    let reason: String?
    let targetMonth: String?
    let previousVintage: String?
    let currentVintage: String?
    let previousRunId: String?
    let currentRunId: String?
    let previousP50Kwh: Double?
    let currentP50Kwh: Double?
    let changeKwh: Double?
    let changePct: Double?
    let previousModel: String?
    let currentModel: String?
    let modelChanged: Bool?
    let evidence: [String]?
    let newlyRevealed: [KUSurprise]?
    let intervalWidthChangeKwh: Double?
    let mainReason: String?
    let explanationMethod: String?
}

struct KUVintagePoint: Codable, Identifiable, Equatable {
    let forecastVintage: String
    let forecastRunId: String
    let model: String
    let modelKey: String
    let horizonMonths: Int
    let p50Kwh: Double
    let intervalLoKwh: Double?
    let intervalHiKwh: Double?
    let changeFromPreviousKwh: Double?
    var id: String { forecastRunId }
}

struct KUVintageTrace: Codable, Equatable {
    let campus: String
    let targetMonth: String
    let targetLabel: String
    let visibleThrough: String?
    let points: [KUVintagePoint]
    let note: String
}

struct KUCompareSeries: Codable, Identifiable, Equatable {
    let key: String
    let name: String
    let selected: Bool
    let rows: [KUForecastRow]
    var id: String { key }
}

struct KUModelOption: Codable, Identifiable, Equatable, Hashable {
    let key: String
    let name: String
    let rank: Int?
    var id: String { key }
}

struct KUCompare: Codable, Equatable {
    let forecastRunId: String
    let vintage: String
    let series: [KUCompareSeries]
    let availableModels: [KUModelOption]
    let maxOverlay: Int
}

// MARK: Inventory

struct KUSnapshot: Codable, Equatable {
    let raw: String?
    let value: Double?
    let unitAsRecorded: String?
    let month: String?
    let note: String
}

struct KUAsset: Codable, Identifiable, Equatable {
    let assetId: String
    let campus: String
    let sourceRow: Int
    let evidence: String
    let portCount: Int?
    let portCountEvidence: String
    let portCountNote: String?
    let assetDescription: String
    let building: String?
    let location: String?
    let make: String?
    let model: String?
    let serialNumbers: [String]
    let listedKw: Double?
    let listedKwRaw: String?
    let technicalSpecification: String?
    let loadSetting: String?
    let loadSettingKw: Double?
    let meterNo: String?
    let metered: Bool
    let meterNote: String?
    let lastMonthConsumptionSnapshot: KUSnapshot?
    let dataQualityNotes: [String]
    let sourceChargerCountText: String?
    var id: String { assetId }
}

struct KUChargerType: Codable, Identifiable, Equatable, Hashable {
    let typeId: String
    let make: String?
    let model: String?
    let listedKw: Double?
    let loadSettingKw: Double?
    let exampleAssetId: String
    let countInInventory: Int
    let evidence: String
    var id: String { typeId }
}

struct KUInventory: Codable {
    let readOnly: Bool
    let campus: String
    let campusName: String
    let evidence: String
    let sourceLabel: String
    let sourceFile: String
    let sourceSha256: String
    let sourceOwner: String
    let summary: KUInventorySummary
    let assets: [KUAsset]
    let chargerTypes: [KUChargerType]
}

// MARK: What-If and decision

struct KUAssumption: Codable, Identifiable, Equatable {
    let key: String
    let label: String
    let value: KUValue
    let classification: String?
    var id: String { key }
}

struct KUScopeAsset: Codable, Identifiable, Equatable, Hashable {
    let assetId: String
    let make: String?
    let listedKw: Double?
    let location: String?
    var id: String { assetId }
}

struct KUWhatIfOptions: Codable {
    let campus: String
    let chargerTypes: [KUChargerType]
    let assetsInScope: [KUScopeAsset]
    let defaultAssumptions: [KUAssumption]
    let targetMonths: [String]
    let available: Bool
    let reason: String?
}

struct KUChange: Codable, Equatable, Identifiable, Hashable {
    var action: String
    var typeId: String?
    var count: Int?
    var assetId: String?
    var type: String?
    var note: String?
    var id: String { "\(action)-\(typeId ?? "")-\(assetId ?? "")-\(count ?? 0)" }

    /// Request form (snake_case keys for the backend).
    var request: KUChangeRequest { KUChangeRequest(action: action, typeId: typeId, count: count, assetId: assetId) }
}

struct KUChangeRequest: Encodable, Equatable {
    let action: String
    let typeId: String?
    let count: Int?
    let assetId: String?

    enum CodingKeys: String, CodingKey {
        case action, count
        case typeId = "type_id"
        case assetId = "asset_id"
    }
}

struct KUEvaluation: Codable, Equatable {
    let assetCount: Int
    let listedKwTotal: Double
    let capacityBasis: String
    let capacityKw: Double
    let deliverableKw: Double
    let peakProxyKwP50: Double
    let peakProxyKwMax: Double
    let utilizationProxyP50: Double?
    let utilizationProxyMax: Double?
    let expectedShortfallKwh: Double
    let cvarShortfallKwh: Double
    let probShortfall: Double
    let cvarAlpha: Double
    let electricalLimitCheck: String
}

struct KUDecisionExplanation: Codable, Equatable {
    let action: String
    let evidenceClass: String
    let why: [String]
    let nextEvidenceNeeded: [String]
    let explanationType: String
}

struct KUDecisionPair: Codable, Equatable {
    let current: String
    let scenario: String
    let impact: String
    let reason: String?
    let currentExplanation: KUDecisionExplanation?
    let scenarioExplanation: KUDecisionExplanation?
}

struct KUCost: Codable, Equatable {
    let evidence: String
    let addedCapitalAed: Double?
    let note: String?
    let costPerAddedAssetAed: Double?
    let costPerKwhCvarReductionAed: Double?
    let objectiveCurrentAed: Double?
    let objectiveScenarioAed: Double?
    let objectiveNote: String?
}

struct KUForecastSource: Codable, Equatable {
    let forecastRunId: String
    let vintage: String?
    let model: String
    let targetMonth: String
    let p50Kwh: Double
    let intervalLoKwh: Double?
    let intervalHiKwh: Double?
    let growthMultiplier: Double
    let scenarioMethod: String
    let nScenarios: Int
    let horizonMonths: Int
}

struct KUComparison: Codable, Equatable {
    let assetCount: [Int]
    let listedKwTotal: [Double]
    let deliverableKw: [Double]
    let utilizationProxyP50: [Double?]
    let expectedShortfallKwh: [Double]
    let cvarShortfallKwh: [Double]
    let cvarReductionKwh: Double
}

struct KUBaseInventory: Codable, Equatable {
    let sourceLabel: String
    let evidence: String
    let assetIds: [String]
    let scopeNote: String
    let outOfDemandScope: [String]
}

struct KUScenarioAsset: Codable, Identifiable, Equatable {
    let assetId: String
    let evidence: String
    let make: String?
    let model: String?
    let listedKw: Double?
    var id: String { assetId }
}

struct KUScenarioInventory: Codable, Equatable {
    let sourceLabel: String
    let evidence: String
    let assets: [KUScenarioAsset]
}

struct KUWhatIfResult: Codable, Identifiable, Equatable {
    let scenarioId: String
    let name: String
    let campus: String
    let createdAt: String?
    let evidenceClass: String
    let limitation: String
    let baseInventory: KUBaseInventory
    let scenarioInventory: KUScenarioInventory
    let changes: [KUChange]
    let addedAssets: Int
    let removedAssets: Int
    let assumptions: [KUAssumption]
    let planningMethod: String
    let demandScope: String?
    let demandScopeLabel: String?
    let forecastSource: KUForecastSource?
    let current: KUEvaluation?
    let scenario: KUEvaluation?
    let comparison: KUComparison?
    let cost: KUCost?
    let decision: KUDecisionPair
    let status: String?
    let reason: String?
    let saved: Bool?
    var id: String { scenarioId }
}

struct KUScenarioList: Codable {
    let scenarios: [KUWhatIfResult]
}

struct KUDecision: Codable, Equatable {
    let campus: String
    let action: String
    let evidenceClass: String
    let explanation: KUDecisionExplanation?
    let reason: String?
    let limitation: String
    let forecastSource: KUForecastSource?
    let current: KUEvaluation?
}

// MARK: Requests

struct KUControlRequest: Encodable {
    let campus: String
    let action: String
    var cutoff: String? = nil
    var mode: String? = nil
    var forecastMode: String? = nil

    enum CodingKeys: String, CodingKey {
        case campus, action, cutoff, mode
        case forecastMode = "forecast_mode"
    }
}

struct KUControlResponse: Codable {
    let state: KUReplayState
    let replayCutoffs: [String]
}

struct KUReplayStateResponse: Codable {
    let state: KUReplayState
    let replayCutoffs: [String]
    let defaultCutoff: String?
}

struct KUWhatIfRequest: Encodable {
    let campus: String
    let targetMonth: String?
    let changes: [KUChangeRequest]
    let assumptions: [String: KUValue]
    let name: String?
    let save: Bool
    var demandScope: String = "METERED"

    enum CodingKeys: String, CodingKey {
        case campus, changes, assumptions, name, save
        case targetMonth = "target_month"
        case demandScope = "demand_scope"
    }
}

// MARK: Alerts

/// /api/v1/ku/alerts uses the same shape as the External Research system alerts.
struct SystemAlertsKU: Codable {
    let generatedAt: String
    let alerts: [KUAlertItem]
    let categories: [String]

    struct KUAlertItem: Codable {
        let key: String
        let category: String
        let severity: String
        let title: String
        let detail: String
        let dataset: String
        let timestamp: String?
        let status: String
    }

    var asSystemAlerts: SystemAlerts {
        SystemAlerts(generatedAt: generatedAt,
                     alerts: alerts.map { SystemAlert(key: $0.key, category: $0.category, severity: $0.severity, title: $0.title,
                                                      detail: $0.detail, dataset: $0.dataset, timestamp: $0.timestamp, status: $0.status) },
                     categories: categories)
    }
}
