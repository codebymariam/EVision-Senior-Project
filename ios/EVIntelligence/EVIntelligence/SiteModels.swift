import Foundation

// MARK: - Virtual EV Charging Site (Alia simulator) — /api/v1/site/*
// Decoded with KUDecoder.decoder (convertFromSnakeCase). Every value here is SIMULATED.

struct SiteControl: Codable, Equatable {
    let status: String
    let secondsPerHour: Double
    let speeds: [Double]
    let pendingSteps: Int
    let resetGeneration: Int
    let lastResetAt: String?
    let simulatedClock: String?
    let historyStart: String?
    let liveStart: String?
    let historyEnd: String?
    let historyHours: Int
    let liveHours: Int
    let clockNote: String

    var isPlaying: Bool { status == "PLAYING" }
}

struct SiteForecast: Codable, Identifiable, Equatable {
    let forecastId: Int
    let origin: String
    let issuedAt: String
    let targetHourEnd: String
    let horizonHours: Int
    let p10Kwh: Double
    let p50Kwh: Double
    let p90Kwh: Double
    let interval80LowerKwh: Double
    let interval80UpperKwh: Double
    let modelName: String
    let modelVersion: String
    let modelRunId: String
    let calibrationMethod: String
    let hoursAhead: Int?
    let modelLabel: String?
    let trainingOrigin: String?

    var id: Int { forecastId }
    /// "Team 1 method · Team 2 adapter (smoke-test settings)"
    var displayModel: String { modelLabel ?? modelName }
}

struct SiteLatest: Codable, Equatable {
    let t: String
    let kwh: Double
    let kind: String
    let receivedAt: String?
}

struct SiteService: Codable, Equatable {
    let status: String
    let lastError: String?
    let lastSuccessfulUpdateAt: String?
    let modelName: String?
    let modelVersion: String?
    let lastTrainedAt: String?
}

struct SiteTrustHorizon: Codable, Equatable {
    let action: String
    let reason: String
    let nPairs: Int
    let modelMaeKwh: Double?
    let bestBaselineMaeKwh: Double?
    let latestWidthKwh: Double?
}

struct SiteTrustTransfer: Codable, Equatable {
    let action: String
    let reason: String
}

struct SiteTrust: Codable, Equatable {
    let label: String
    let overall: String
    let overallReason: String
    let horizons: [String: SiteTrustHorizon]
    let transfer: SiteTrustTransfer
    let rules: [String]?
    let trainingMeanKwh: Double?
}

struct SiteConfigValues: Codable, Equatable {
    var chargers: Int
    var chargerKw: Double
    var portsPerCharger: Int
    var portKw: Double
    var availability: Double
    var electricalLimitKw: Double?
    var baseLoadKw: Double?
    var maxAdditionalChargers: Int
    var costUnit: String
    var capexPerCharger: Double
    var installationPerCharger: Double
    var opexPerChargerYear: Double
    var planningYears: Int
    var discountRate: Double
    var unservedPenaltyPerKwh: Double
    var overloadPenaltyPerEvent: Double
    var cvarAlpha: Double
    var riskWeight: Double
    var scenarioWeights: String
    var scenarioBasis: String
}

/// Request body with the backend's snake_case keys. `electrical_limit_kw` is always sent (null = UNKNOWN).
struct SiteConfigBody: Encodable {
    let values: SiteConfigValues

    private enum K: String, CodingKey {
        case chargers, availability
        case chargerKw = "charger_kw", portsPerCharger = "ports_per_charger", portKw = "port_kw"
        case electricalLimitKw = "electrical_limit_kw", baseLoadKw = "base_load_kw", maxAdditionalChargers = "max_additional_chargers"
        case costUnit = "cost_unit", capexPerCharger = "capex_per_charger", installationPerCharger = "installation_per_charger"
        case opexPerChargerYear = "opex_per_charger_year", planningYears = "planning_years"
        case discountRate = "discount_rate", unservedPenaltyPerKwh = "unserved_penalty_per_kwh"
        case overloadPenaltyPerEvent = "overload_penalty_per_event", cvarAlpha = "cvar_alpha", riskWeight = "risk_weight"
        case scenarioWeights = "scenario_weights", scenarioBasis = "scenario_basis"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: K.self)
        let v = values
        try c.encode(v.chargers, forKey: .chargers)
        try c.encode(v.chargerKw, forKey: .chargerKw)
        try c.encode(v.portsPerCharger, forKey: .portsPerCharger)
        try c.encode(v.portKw, forKey: .portKw)
        try c.encode(v.availability, forKey: .availability)
        if let limit = v.electricalLimitKw { try c.encode(limit, forKey: .electricalLimitKw) } else { try c.encodeNil(forKey: .electricalLimitKw) }
        if let base = v.baseLoadKw { try c.encode(base, forKey: .baseLoadKw) } else { try c.encodeNil(forKey: .baseLoadKw) }
        try c.encode(v.maxAdditionalChargers, forKey: .maxAdditionalChargers)
        try c.encode(v.costUnit, forKey: .costUnit)
        try c.encode(v.capexPerCharger, forKey: .capexPerCharger)
        try c.encode(v.installationPerCharger, forKey: .installationPerCharger)
        try c.encode(v.opexPerChargerYear, forKey: .opexPerChargerYear)
        try c.encode(v.planningYears, forKey: .planningYears)
        try c.encode(v.discountRate, forKey: .discountRate)
        try c.encode(v.unservedPenaltyPerKwh, forKey: .unservedPenaltyPerKwh)
        try c.encode(v.overloadPenaltyPerEvent, forKey: .overloadPenaltyPerEvent)
        try c.encode(v.cvarAlpha, forKey: .cvarAlpha)
        try c.encode(v.riskWeight, forKey: .riskWeight)
        try c.encode(v.scenarioWeights, forKey: .scenarioWeights)
        try c.encode(v.scenarioBasis, forKey: .scenarioBasis)
    }
}

/// POST /api/v1/site/research-demo — one target hour, NON-OPERATIONAL.
struct SiteDemoRequest: Encodable {
    let horizon: Int
    var overrides: SiteConfigBody? = nil
    var record: Bool = false
}

struct SiteControlRequest: Encodable {
    let action: String
    var secondsPerHour: Double? = nil
    var steps: Int? = nil
    var confirm: Bool? = nil

    private enum CodingKeys: String, CodingKey {
        case action, steps, confirm
        case secondsPerHour = "seconds_per_hour"
    }
}

struct SiteEmptyRequest: Encodable {}

struct SiteField: Codable, Equatable {
    let key: String
    let unit: String
    let description: String
}

struct SiteConfig: Codable, Equatable {
    let configId: String
    let values: SiteConfigValues
    let createdBy: String?
    let createdAt: String?
    let fields: [SiteField]
    let evidence: String
    let perChargerKw: Double
    let hourlyCapacityKwh: Double
    let capacityNotes: [String]?
}

struct SiteScenarioStat: Codable, Equatable {
    let demandKwh: Double
    let unservedKwh: Double
    let shortfallEvent: Int
    let recourseCost: Double
}

struct SiteTail: Codable, Equatable {
    let alphas: [Double]
    let cvar: [String: Double]
    let identicalTail: Bool
    let note: String
}

struct SiteCandidate: Codable, Equatable, Identifiable {
    let addedChargers: Int
    let totalChargers: Int
    let totalPorts: Int
    let nameplateKw: Double
    let feasible: Bool
    let infeasibleReason: String?
    let hourlyCapacityKwh: Double
    let capitalCost: Double
    let opexCost: Double
    let expectedRecourse: Double
    let cvarRecourse: Double
    let objectiveDeterministic: Double
    let objectiveExpected: Double
    let objectiveCvar: Double
    let scenarios: [String: SiteScenarioStat]
    let tail: SiteTail?

    var id: Int { addedChargers }
}

struct SiteMethodPick: Codable, Equatable {
    let addedChargers: Int
    let totalChargers: Int
}

struct SiteDemoComparison: Codable, Equatable {
    let objectiveCurrent: Double
    let objectiveSelected: Double
    let difference: Double
}

struct SiteSensitivity: Codable, Equatable, Identifiable {
    let variant: String
    let addedChargers: Int?
    let identical: Bool?
    let note: String?

    var id: String { variant }
}

struct SiteTrustBrief: Codable, Equatable {
    let overall: String
    let reason: String
    let label: String
}

struct SiteShortfall: Codable, Equatable {
    let lower: Double
    let p50: Double
    let upper: Double
}

/// One Team 1 forecast analysed for its own target hour (never stitched or summed).
struct SiteTargetHour: Codable, Equatable, Identifiable {
    let forecastId: Int
    let horizonHours: Int
    let origin: String
    let issuedAt: String
    let targetHourEnd: String
    let p10Kwh: Double
    let p50Kwh: Double
    let p90Kwh: Double
    let interval80LowerKwh: Double
    let interval80UpperKwh: Double
    let capacityKwh: Double
    let shortfallKwh: SiteShortfall
    let risk: String
    let headroomAtP50Kwh: Double

    var id: Int { forecastId }
}

struct SiteCapacity: Codable, Equatable {
    let perChargerKw: Double
    let usableKw: Double
    let electricalHeadroomKw: Double?
    let hourlyCapacityKwh: Double
    let electricalLimitApplied: Bool
    let notes: [String]
}

/// Operational output: target-hour capacity awareness. MONITOR or ABSTAIN — never INVEST.
struct SiteAwareness: Codable, Equatable {
    let mode: String?
    let label: String?
    let withheld: String?
    let action: String
    let rule: String?
    let reason: String
    let trustToAction: String?
    let targetHours: [SiteTargetHour]?
    let capacity: SiteCapacity?
    let trust: SiteTrustBrief?
    let assumptions: [String]?
    let simulatedClock: String?
    let configId: String?
    let scenarioId: String?
    let inputChecksum: String?
    let decisionRunId: String?
    let modelLabel: String?
}

struct SiteDemoTrust: Codable, Equatable {
    let action: String
    let reason: String
    let note: String
}

/// NON-OPERATIONAL research demonstration of the CVaR optimizer for ONE target hour.
struct SiteResearchDemo: Codable, Equatable {
    let mode: String
    let operational: Bool
    let label: String
    let withheld: String
    let status: String?
    let reason: String?
    let evaluationPeriod: String
    let costConvention: String
    let assumptions: [String]
    let warnings: [String]
    let target: SiteForecast?
    let candidates: [SiteCandidate]?
    let methods: [String: SiteMethodPick?]?
    let hypotheticalChoice: SiteMethodPick?
    let selected: SiteCandidate?
    let tail: SiteTail?
    let comparisonToCurrent: SiteDemoComparison?
    let sensitivity: [SiteSensitivity]?
    let trust: SiteDemoTrust
    let horizonHours: Int
    let isWhatIf: Bool?
    let simulatedClock: String?
    let scenarioId: String?
    let decisionRunId: String?
    let config: SiteConfigValues?
}

struct SiteOverview: Codable, Equatable {
    let label: String
    let available: Bool
    let reason: String?
    let siteName: String?
    let control: SiteControl
    let simulatedClock: String?
    let latest: SiteLatest?
    let forecasts: [SiteForecast]?
    let service: SiteService?
    let trust: SiteTrust?
    let config: SiteConfig?
    let awareness: SiteAwareness?
    let alertCounts: [String: Int]?
    let modelLabel: String?
}

struct SitePoint: Codable, Equatable, Identifiable {
    let t: String
    let kwh: Double
    let kind: String

    var id: String { t }
    var isLive: Bool { kind == "SIMULATED_LIVE" }
}

struct SitePair: Codable, Equatable, Identifiable {
    let targetHourEnd: String
    let origin: String
    let actualKwh: Double
    let p50Kwh: Double
    let lower: Double
    let upper: Double
    let seasonal24Kwh: Double?
    let seasonal168Kwh: Double?

    var id: String { targetHourEnd + origin }
    var inside: Bool { lower <= actualKwh && actualKwh <= upper }
}

/// Forecast vintages of the SAME target hour, saved at different origins.
/// Horizons of earlier vintages may differ from the current +1/+6/+24 horizon.
struct SiteForecastRevision: Codable, Equatable, Identifiable {
    let targetHourEnd: String
    let latest: SiteForecast
    let earlier: [SiteForecast]
    let note: String

    var id: String { targetHourEnd }
}

struct SiteTimeline: Codable, Equatable {
    let label: String
    let simulatedClock: String?
    let points: [SitePoint]
    let liveStart: String?
    let targetHours: [SiteForecast]
    let targetHoursNote: String?
    let pairsH1: [SitePair]
    let forecastRevisions: [SiteForecastRevision]?
}

struct SiteStats: Codable, Equatable {
    let n: Int
    let maeKwh: Double?
    let rmseKwh: Double?
    let biasKwh: Double?
    let coverage80: Double?
    let meanWidthKwh: Double?
    let seasonal24MaeKwh: Double?
    let seasonal168MaeKwh: Double?
}

struct SiteHorizonPerformance: Codable, Equatable {
    let all: SiteStats
    let last14Days: SiteStats
    let recentPairs: [SitePair]
}

struct SiteModelInfo: Codable, Equatable {
    let name: String?
    let version: String?
    let label: String?
    let runId: String?
    let lastTrainedAt: String?
}

struct SitePerformance: Codable, Equatable {
    let label: String
    let target: String
    let horizons: [String: SiteHorizonPerformance]
    let model: SiteModelInfo
    let baselinesNote: String
    let metricsNote: String
}

struct SiteAlert: Codable, Equatable, Identifiable {
    let severity: String
    let category: String
    let title: String
    let detail: String

    var id: String { severity + category + title + detail }
}

struct SiteDecision: Codable, Equatable, Identifiable {
    let decisionRunId: String
    let scenarioId: String
    let createdAt: String?
    let simulatedClock: String
    let action: String
    let trustAction: String
    let configId: String
    let inputChecksum: String
    let createdBy: String?
    let supersededByReset: Bool
    let reason: String?
    let addedChargers: Int?
    let mode: String?
    let operational: Bool?
    let note: String?

    var id: String { decisionRunId }
}

struct SiteGenerator: Codable, Equatable {
    let name: String
    let formula: String
    let derivation: String
    let history: String
    let determinism: String
}

struct SiteForecasting: Codable, Equatable {
    let model: String
    let version: String
    let whatItIs: String
    let notYet: String
}

struct SiteProvenance: Codable, Equatable {
    let site: String
    let dataLabel: String
    let generator: SiteGenerator
    let forecasting: SiteForecasting
    let trust: String
    let optimizer: String
    let separation: String
}
