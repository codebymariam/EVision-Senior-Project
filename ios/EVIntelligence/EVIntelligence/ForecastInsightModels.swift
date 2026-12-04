import Foundation

// MARK: - v19.2 models: forecast history & revisions, "Why this forecast?", "Why this decision?", CO₂e categories.
// Decoded with KUDecoder (convertFromSnakeCase). Backend keys avoid digit-leading segments (see CHANGELOG v19.0 §4).

// MARK: Forecast history (virtual site, SIMULATED)

struct FHWindow: Codable, Equatable {
    let key: String
    let hours: Int
    let start: String
    let end: String
    let fullyCovered: Bool
    let availableWindows: [String]
}

struct FHSlot: Codable, Equatable, Identifiable {
    let t: String
    let kwh: Double?
    let status: String          // OBSERVED | MISSING
    let kind: String?
    let receivedAt: String?
    var id: String { t }
    var isMissing: Bool { status != "OBSERVED" || kwh == nil }
}

struct FHSegment: Codable, Equatable {
    let start: String
    let end: String
    let hours: Int
}

struct FHForecast: Codable, Equatable, Identifiable {
    let forecastId: Int
    let origin: String
    let issuedAt: String
    let targetHourEnd: String
    let horizonHours: Int
    let p10Kwh: Double?
    let p50Kwh: Double
    let p90Kwh: Double?
    let lowerKwh: Double
    let upperKwh: Double
    let modelRunId: String?
    let actualKwh: Double?
    let errorKwh: Double?
    let absErrorKwh: Double?
    let inside: Bool?
    let status: String          // SCORED | PENDING | ACTUAL_MISSING | NOT_SCORED
    var id: Int { forecastId }
}

struct FHStats: Codable, Equatable {
    let n: Int
    let maeKwh: Double?
    let rmseKwh: Double?
    let biasKwh: Double?
    let coverage80: Double?
    let meanWidthKwh: Double?
}

struct FHAccuracyPoint: Codable, Equatable, Identifiable {
    let t: String
    let errorKwh: Double
    let inside: Bool
    let rollingMaeKwh: Double
    let rollingCoverage80: Double
    let rollingN: Int
    var id: String { t }
}

struct FHAccuracy: Codable, Equatable {
    let window: FHStats
    let recentScored: FHStats
    let overTime: [FHAccuracyPoint]
    let unscoredMissingActual: Int
    let definition: String
}

struct FHLatestCheck: Codable, Equatable {
    let t: String
    let actualKwh: Double?
    let receivedAt: String?
    let missingHoursBefore: Int
    let earlierForecasts: [FHForecast]
    let updatedForecasts: [FHForecast]
    let note: String
}

struct FHRevision: Codable, Equatable, Identifiable {
    let targetHourEnd: String
    let past: Bool
    let vintages: [FHForecast]
    let actualKwh: Double?
    let actualStatus: String    // OBSERVED | MISSING | NOT_YET
    let previous: FHForecast?
    let updated: FHForecast?
    let note: String
    let changeKwh: Double?
    var id: String { targetHourEnd }
}

struct FHFreshness: Codable, Equatable {
    let lastReadingT: String?
    let lastReadingReceivedAt: String?
    let lastForecastOrigin: String?
    let lastForecastIssuedAt: String?
    let forecastMatchesLatestReading: Bool
    let serviceStatus: String
    let dataSourceStatus: String?
    let secondsSinceLastUpdate: Double?
    let stale: Bool
    let staleReasons: [String]
    let note: String
}

struct FHConventions: Codable, Equatable {
    let unit: String
    let timestamp: String
    let horizons: String
    let missing: String
    let scoring: String
}

struct FHUpdatePolicy: Codable, Equatable {
    let reforecast: String
    let retraining: String
    let preservation: String
}

struct FHModel: Codable, Equatable {
    let modelRunId: String?
    let lastTrainedAt: String?
    let trainingOrigin: String?
    let retrainEveryHours: Int
}

struct SiteForecastHistory: Codable, Equatable {
    let label: String
    let available: Bool
    let reason: String?
    let dataKind: String?
    let window: FHWindow?
    let clock: String?
    let horizonHours: Int?
    let conventions: FHConventions?
    let updatePolicy: FHUpdatePolicy?
    let observed: [FHSlot]?
    let observedSegments: [FHSegment]?
    let missingHours: [String]?
    let missingCount: Int?
    let forecasts: [FHForecast]?
    let accuracy: FHAccuracy?
    let latestCheck: FHLatestCheck?
    let revisions: [FHRevision]?
    let selectedRevision: FHRevision?
    let freshness: FHFreshness?
    let model: FHModel?
    let continuousCurveNote: String?
}

// MARK: Plot model (Foundation-only so the decode harness can verify it: gaps split the observed line)

struct FHObsPoint: Identifiable {
    let date: Date
    let kwh: Double
    let run: Int
    var id: Date { date }
}

struct FHMissingPoint: Identifiable {
    let start: Date
    let end: Date
    var id: Date { end }
}

struct FHFcPoint: Identifiable {
    let forecast: FHForecast
    let date: Date
    let run: Int
    var id: Int { forecast.forecastId }
}

/// Pre-computed plot series (keeps the Chart builder simple for the type-checker).
struct FHPlotData {
    let observed: [FHObsPoint]
    let singletons: [FHObsPoint]
    let missing: [FHMissingPoint]
    let past: [FHFcPoint]
    let pending: [FHFcPoint]
    let outside: [FHFcPoint]
    let slotsByDate: [Date: FHSlot]
    let forecastByDate: [Date: FHForecast]
    let clock: Date?
    let start: Date?

    init(_ h: SiteForecastHistory) {
        var obs: [FHObsPoint] = []
        var miss: [FHMissingPoint] = []
        var slots: [Date: FHSlot] = [:]
        var run = 0
        var previousObserved = false
        for s in h.observed ?? [] {
            guard let d = DateParser.parse(s.t) else { continue }
            slots[d] = s
            if let v = s.kwh, !s.isMissing {
                if !previousObserved { run += 1 }
                obs.append(FHObsPoint(date: d, kwh: v, run: run))
                previousObserved = true
            } else {
                miss.append(FHMissingPoint(start: d.addingTimeInterval(-3600), end: d))
                previousObserved = false
            }
        }
        let counts = Dictionary(grouping: obs, by: \.run).mapValues(\.count)
        observed = obs
        singletons = obs.filter { counts[$0.run] == 1 }
        missing = miss
        slotsByDate = slots

        var pastPts: [FHFcPoint] = []
        var pendingPts: [FHFcPoint] = []
        var byDate: [Date: FHForecast] = [:]
        var fRun = 0
        var lastDate: Date?
        for f in (h.forecasts ?? []).sorted(by: { $0.targetHourEnd < $1.targetHourEnd }) {
            guard let d = DateParser.parse(f.targetHourEnd) else { continue }
            byDate[d] = f
            if let l = lastDate, d.timeIntervalSince(l) <= 3600.5 {} else { fRun += 1 }
            lastDate = d
            let p = FHFcPoint(forecast: f, date: d, run: fRun)
            if f.status == "PENDING" { pendingPts.append(p) } else { pastPts.append(p) }
        }
        past = pastPts
        pending = pendingPts
        outside = pastPts.filter { $0.forecast.inside == false }
        forecastByDate = byDate
        clock = h.clock.flatMap { DateParser.parse($0) }
        start = h.window.flatMap { DateParser.parse($0.start) }
    }

    var domain: ClosedRange<Date>? {
        guard let s = start, let c = clock else { return nil }
        let end = max(c, pending.map(\.date).max() ?? c).addingTimeInterval(1800)
        return s.addingTimeInterval(-1800)...end
    }

    func nearestHour(to date: Date) -> Date? {
        let keys = Array(slotsByDate.keys) + Array(forecastByDate.keys)
        return keys.min { abs($0.timeIntervalSince(date)) < abs($1.timeIntervalSince(date)) }
    }
}

// MARK: "Why this forecast?" (virtual site)

struct XFForecast: Codable, Equatable {
    let forecastId: Int
    let horizonHours: Int
    let origin: String
    let issuedAt: String
    let targetHourEnd: String
    let p10Kwh: Double?
    let p50Kwh: Double
    let p90Kwh: Double?
    let lowerKwh: Double
    let upperKwh: Double
    let intervalWidthKwh: Double?
    let intervalKind: String
    let unit: String
}

struct XFModel: Codable, Equatable {
    let name: String?
    let label: String?
    let version: String?
    let runId: String?
    let trainingOrigin: String?
    let method: String
    let updatePolicy: FHUpdatePolicy?
}

struct XFInputWindow: Codable, Equatable {
    let from: String
    let to: String
    let hours: Int
    let missingHours: Int
    let longestGapHours: Int
    let missingRule: String
}

struct XFData: Codable, Equatable {
    let dataset: String
    let historyStart: String?
    let trainingPeriodEnd: String?
    let inputWindow: XFInputWindow
}

struct XFContextValue: Codable, Equatable, Identifiable {
    let label: String
    let t: String?
    let kwh: Double?
    let nHours: Int?
    var id: String { label }
}

struct XFInputs: Codable, Equatable {
    let whatTheModelUses: [String]
    let contextValues: [XFContextValue]
    let contextNote: String
}

struct XFImportanceGroup: Codable, Equatable, Identifiable {
    let key: String
    let label: String
    let features: [String]
    let maeIncreaseKwh: Double
    let maeIncreaseSdKwh: Double
    var id: String { key }
}

struct XFPeriod: Codable, Equatable {
    let from: String
    let to: String
}

struct XFImportance: Codable, Equatable {
    let available: Bool
    let reason: String?
    let horizonHours: Int?
    let modelRunId: String?
    let heldOutHours: Int?
    let heldOutPeriod: XFPeriod?
    let baselineMaeKwh: Double?
    let repeats: Int?
    let groups: [XFImportanceGroup]?
    let method: String?
    let interpretation: String?
    let notProvided: String?
}

/// One input group's share of THIS forecast (grouped Shapley value, kWh; negative pulls the forecast down).
struct XFContributionGroup: Codable, Equatable, Identifiable {
    let key: String
    let label: String
    let features: [String]
    let contributionKwh: Double
    var id: String { key }
}

struct XFContributions: Codable, Equatable {
    let available: Bool
    let reason: String?
    let horizonHours: Int?
    let modelRunId: String?
    let averageP50Kwh: Double?
    let modelP50Kwh: Double?
    let forecastP50Kwh: Double?
    let matchesForecast: Bool?
    let note: String?
    let heldOutHours: Int?
    let groups: [XFContributionGroup]?
    let method: String?
    let interpretation: String?
    let notProvided: String?
}

struct XFPerfStats: Codable, Equatable {
    let n: Int
    let maeKwh: Double?
    let rmseKwh: Double?
    let biasKwh: Double?
    let coverage80: Double?
    let meanWidthKwh: Double?
    let seasonal24MaeKwh: Double?
    let seasonal168MaeKwh: Double?
}

struct XFTrust: Codable, Equatable {
    let action: String?
    let reason: String?
    let label: String?
}

struct XFPerformance: Codable, Equatable {
    let horizonHours: Int
    let recent: XFPerfStats
    let all: XFPerfStats?
    let trust: XFTrust
}

struct XFPrevious: Codable, Equatable {
    let origin: String
    let issuedAt: String
    let horizonHours: Int
    let p50Kwh: Double
    let lowerKwh: Double
    let upperKwh: Double
    let modelRunId: String?
}

struct XFNewReading: Codable, Equatable, Identifiable {
    let t: String
    let kwh: Double?
    let status: String
    var id: String { t }
}

struct XFChange: Codable, Equatable {
    let available: Bool
    let summary: String?
    let previous: XFPrevious?
    let changeKwh: Double?
    let intervalWidthChangeKwh: Double?
    let newReadings: [XFNewReading]?
    let newReadingsCount: Int?
    let missingInBetween: Int?
    let modelRetrainedBetween: Bool?
    let limits: String?
}

struct XFEvidence: Codable, Equatable {
    let level: String            // ADEQUATE | LIMITED | INSUFFICIENT
    let reasons: [String]
    let rule: String
}

struct ForecastExplanation: Codable, Equatable {
    let available: Bool
    let reason: String?
    let isLatest: Bool?
    let label: String?
    let plainSummary: [String]?
    let forecast: XFForecast?
    let model: XFModel?
    let data: XFData?
    let inputs: XFInputs?
    let importance: XFImportance?
    let contributions: XFContributions?
    let performance: XFPerformance?
    let change: XFChange?
    let evidence: XFEvidence?
    let freshness: FHFreshness?
    let notProvided: [String]?
}

// MARK: "Why this decision?"

struct XDRow: Codable, Equatable, Identifiable {
    let horizonHours: Int
    let targetHourEnd: String
    let p50Kwh: Double?
    let upperKwh: Double?
    let capacityKwh: Double?
    let utilizationP50: Double?
    let risk: String
    var id: Int { horizonHours }
}

struct XDBaseline: Codable, Equatable {
    let status: String
    let annualKwh: Double?
    let note: String?
    let basis: String?
}

struct XDScenarioEnd: Codable, Equatable {
    let low: Double?
    let base: Double?
    let high: Double?
}

struct XDDemand: Codable, Equatable {
    let description: String?
    let rows: [XDRow]?
    let baseline: XDBaseline?
    let endOfHorizonAnnualKwh: XDScenarioEnd?
    let endYear: Int?
}

struct XDCapacity: Codable, Equatable {
    let hourlyCapacityKwh: Double?
    let usableKw: Double?
    let availableKw: Double?
    let currentPressure: Double?
    let electricalHeadroomKw: Double?
    let electricalLimitApplied: Bool?
    let notes: [String]?
    let source: String?
}

struct DecisionExplanation: Codable, Equatable {
    let available: Bool?
    let reason: String?
    let decisionType: String?
    let action: String?
    let actionLabel: String?
    let scenarioName: String?
    let scenarioId: String?
    let isExample: Bool?
    let plainSummary: [String]?
    let demandUsed: XDDemand?
    let capacity: XDCapacity?
    let approachesCapacity: String?
    let assumptions: [String]?
    let uncertainty: String?
    let constraints: [String]?
    let why: String?
    let whatWouldChangeIt: [String]?
    let evidenceStrength: String?

    var isAvailable: Bool { (available ?? true) && action != nil }
}

struct DecisionExplanations: Codable, Equatable {
    let context: String
    let label: String
    let shortTerm: DecisionExplanation?
    let shortTermNote: String?
    let outlook: DecisionExplanation
}

// MARK: Estimated CO₂e from EV charging electricity (three categories)

struct CO2Factor: Codable, Equatable {
    let valueKgPerKwh: Double?
    let unit: String
    let year: Int?
    let source: String?
    let evidenceClass: String
    let evidenceLabel: String
    let configurable: Bool
    let configureWhere: String
    let appliesTo: String
    let realTime: Bool
}

struct CO2Total: Codable, Equatable {
    let kwh: Double?
    let co2Kg: Double?
}

struct CO2Totals: Codable, Equatable {
    let today: CO2Total?
    let last24h: CO2Total?
    let last7d: CO2Total?
    let monthToDate: CO2Total?
}

struct CO2Day: Codable, Equatable, Identifiable {
    let date: String
    let kwh: Double
    let co2Kg: Double?
    let complete: Bool
    var id: String { date }
}

struct CO2Month: Codable, Equatable, Identifiable {
    let month: String
    let kwh: Double
    let co2Kg: Double?
    var id: String { month }
}

struct CO2Historical: Codable, Equatable {
    let category: String
    let label: String
    let basis: String
    let totals: CO2Totals?
    let daily: [CO2Day]?
    let monthly: [CO2Month]?
    let unit: String
}

struct CO2ForecastHour: Codable, Equatable, Identifiable {
    let horizonHours: Int
    let targetHourEnd: String
    let p50Kwh: Double
    let co2KgP50: Double?
    let co2KgLower: Double?
    let co2KgUpper: Double?
    var id: Int { horizonHours }
}

struct CO2ForecastMonth: Codable, Equatable, Identifiable {
    let targetMonth: String
    let horizonMonths: Int?
    let p50Kwh: Double
    let co2KgP50: Double?
    let co2KgLower: Double?
    let co2KgUpper: Double?
    var id: String { targetMonth }
}

struct CO2Forecast: Codable, Equatable {
    let category: String
    let label: String
    let basis: String
    let targetHours: [CO2ForecastHour]?
    let months: [CO2ForecastMonth]?
    let unit: String
    let note: String?
}

struct CO2ScenarioYear: Codable, Equatable, Identifiable {
    let year: Int
    let lowT: Double?
    let baseT: Double?
    let highT: Double?
    var id: Int { year }
}

struct CO2Scenario: Codable, Equatable {
    let category: String
    let label: String
    let basis: String
    let unit: String
    let available: Bool
    let reason: String?
    let scenarioName: String?
    let years: [CO2ScenarioYear]?
}

struct OpsCO2: Codable, Equatable {
    let title: String
    let formula: String
    let factor: CO2Factor
    let historical: CO2Historical
    let forecast: CO2Forecast
    let scenario: CO2Scenario
    let limitations: [String]
}
