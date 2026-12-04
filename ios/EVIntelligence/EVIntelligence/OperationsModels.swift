import Foundation

// MARK: - v19.0 operator analytics, operator settings, EV Growth & Infrastructure Outlook
// Response types decode with KUDecoder (convertFromSnakeCase). Scenario payloads (OS*) are sent back to the
// server unchanged, so they use explicit snake_case CodingKeys and the plain JSONDecoder (OutlookJSON.decoder).

enum OutlookJSON {
    static let decoder = JSONDecoder()
}

// MARK: Operator settings

struct OperatorSettingsValues: Codable, Equatable {
    var tariffAedPerKwh: Double?
    var tariffSource: String?
    var emissionFactorKgPerKwh: Double
    var emissionFactorYear: Int?
    var emissionFactorSource: String?
    var emissionFactorClass: String
    var operatingStartHour: Int
    var operatingEndHour: Int
    var demandChargeAedPerKwMonth: Double?
    var demandChargeBasis: String?
    var availability: Double?
}

struct OperatorSettingsLabels: Codable, Equatable {
    let tariff: String
    let emissions: String
    let operatingWindow: String
    let demandCharge: String
}

struct OperatorSettings: Codable {
    let context: String
    let version: Int
    let values: OperatorSettingsValues
    let updatedAt: String?
    let updatedBy: String?
    let labels: OperatorSettingsLabels
}

struct OperatorSettingsBody: Encodable {
    let values: OperatorSettingsValues

    private enum K: String, CodingKey {
        case tariffAedPerKwh = "tariff_aed_per_kwh", tariffSource = "tariff_source"
        case emissionFactorKgPerKwh = "emission_factor_kg_per_kwh", emissionFactorYear = "emission_factor_year"
        case emissionFactorSource = "emission_factor_source", emissionFactorClass = "emission_factor_class"
        case operatingStartHour = "operating_start_hour", operatingEndHour = "operating_end_hour"
        case demandChargeAedPerKwMonth = "demand_charge_aed_per_kw_month", demandChargeBasis = "demand_charge_basis"
        case availability
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: K.self)
        let v = values
        try c.encode(v.tariffAedPerKwh, forKey: .tariffAedPerKwh)
        try c.encode(v.tariffSource, forKey: .tariffSource)
        try c.encode(v.emissionFactorKgPerKwh, forKey: .emissionFactorKgPerKwh)
        try c.encode(v.emissionFactorYear, forKey: .emissionFactorYear)
        try c.encode(v.emissionFactorSource, forKey: .emissionFactorSource)
        try c.encode(v.emissionFactorClass, forKey: .emissionFactorClass)
        try c.encode(v.operatingStartHour, forKey: .operatingStartHour)
        try c.encode(v.operatingEndHour, forKey: .operatingEndHour)
        try c.encode(v.demandChargeAedPerKwMonth, forKey: .demandChargeAedPerKwMonth)
        try c.encode(v.demandChargeBasis, forKey: .demandChargeBasis)
        try c.encode(v.availability, forKey: .availability)
    }
}

// MARK: Shared pieces

struct OpsMoney: Codable {
    let kwh: Double?
    let co2Kg: Double?
    let costAed: Double?
}

struct OpsRecommendation: Codable, Identifiable {
    let severity: String
    let category: String
    let title: String
    let reason: String
    let action: String
    var id: String { category + "|" + title }
}

struct OpsOutlookSummary: Codable {
    let scenarioId: String
    let name: String
    let version: Int?
    let decision: String?
    let pressureThresholdYear: Int?
    let pressureThreshold: Double?
    let annualKwhEnd: Double?
    let endYear: Int?
    let baselineStatus: String?
    let label: String?
    let error: String?
}

// MARK: Virtual site operations

struct OpsLatest: Codable {
    let kwh: Double
    let hourEndingUtc: String
    let kind: String
}

struct OpsPeak: Codable {
    let kwh: Double
    let hourEndingUtc: String
    let localHourStart: Int
}

struct OpsEnergy: Codable {
    let latest: OpsLatest
    let todayKwh: Double
    let todayHours: Int
    let todayLocalDate: String
    let last24hKwh: Double
    let last24hHours: Int
    let last7dKwh: Double
    let last7dHours: Int
    let monthToDateKwh: Double
    let monthToDateHours: Int
    let monthLabel: String
    let averageHourKwhLast7Days: Double?
    let peakLast24Hours: OpsPeak?
    let peakLast7Days: OpsPeak?
    let today: OpsMoney
    let last24h: OpsMoney
    let last7d: OpsMoney
    let monthToDate: OpsMoney
}

struct OpsCapacity: Codable {
    let chargers: Int
    let perChargerKw: Double
    let availability: Double
    let nameplateKw: Double
    let availableKw: Double
    let electricalLimitKw: Double?
    let baseLoadKw: Double?
    let electricalHeadroomKw: Double?
    let hourlyCapacityKwh: Double
    let notes: [String]
    let source: String
}

struct OpsBand: Codable, Identifiable {
    let threshold: Double
    let share: Double
    var id: Double { threshold }
}

struct OpsUtilWindow: Codable {
    let value: Double?
    let reason: String?
    let operatingHours: Int?
    let energyOperatingKwh: Double?
    let energyOutsideWindowKwh: Double?
    let shareOutsideWindow: Double?
    let peakHourUtilization: Double?
    let hoursAtOrAbove: [OpsBand]?
}

struct OpsUtilization: Codable {
    let latestHour: Double?
    let latestHourInOperatingWindow: Bool
    let last24h: OpsUtilWindow
    let last7d: OpsUtilWindow
    let operatingHoursPerDay: Int
    let windowLabel: String
    let definition: String
}

struct OpsForecast: Codable, Identifiable {
    let horizonHours: Int
    let targetHourEnd: String
    let origin: String
    let p50Kwh: Double
    let lowerKwh: Double
    let upperKwh: Double
    let co2KgP50: Double?
    let costAedP50: Double?
    let capacityKwh: Double
    let headroomKwhP50: Double
    let utilizationP50: Double?
    let risk: String
    var id: Int { horizonHours }
}

struct OpsPlanning: Codable {
    let action: String
    let rule: String
    let reason: String?
    let trust: String?
}

struct OpsHourPoint: Codable, Identifiable {
    let hourEndingUtc: String
    let kwh: Double
    let kind: String
    let utilization: Double?
    let inOperatingWindow: Bool
    var id: String { hourEndingUtc }
}

struct OpsDemandVsCapacity: Codable {
    let hours: [OpsHourPoint]
    let capacityKwhPerHour: Double
}

struct OpsDay: Codable, Identifiable {
    let date: String
    let kwh: Double
    let hours: Int
    let complete: Bool
    let kinds: [String]
    let co2Kg: Double?
    let costAed: Double?
    var id: String { date }
}

struct OpsHourProfile: Codable, Identifiable {
    let hour: Int
    let n: Int
    let meanKwh: Double?
    let p10Kwh: Double?
    let p90Kwh: Double?
    var id: Int { hour }
}

struct OpsWeekday: Codable, Identifiable {
    let weekday: Int
    let label: String
    let nDays: Int
    let meanDailyKwh: Double?
    var id: Int { weekday }
}

struct OpsProfiles: Codable {
    let hourOfDay: [OpsHourProfile]
    let weekday: [OpsWeekday]
    let basis: String
}

struct OpsHit: Codable {
    let n: Int
    let inside: Int
    let share: Double
    let meanAbsErrorKwh: Double
}

struct OpsReliability: Codable {
    let h1: OpsHit?
    let h6: OpsHit?
    let h24: OpsHit?
}

struct OpsOutside: Codable, Identifiable {
    let hourEndingUtc: String
    let actualKwh: Double
    let expectedKwh: Double
    let rangeKwh: [Double]
    let direction: String
    var id: String { hourEndingUtc }
}

struct OpsUnusualHour: Codable, Identifiable {
    let hourEndingUtc: String
    let kwh: Double
    let usualKwh: Double
    let modifiedZ: Double
    let direction: String
    let nPrior: Int
    let basis: String
    var id: String { hourEndingUtc }
}

struct OpsAbnormal: Codable {
    let outsideForecastRange: [OpsOutside]
    let unusualHours: [OpsUnusualHour]
    let definition: String
}

struct OpsGap: Codable, Identifiable {
    let afterUtc: String
    let beforeUtc: String
    let missingHours: Int
    var id: String { afterUtc }
}

struct OpsDataQuality: Codable {
    let recentGaps: [OpsGap]
    let quarantinedRecent: Int
    let testInjectionsIsolated: Int
    let feedStatus: String
    let lastUpdate: String?
    let coverageLast7Days: Double
}

struct OpsDemandCharge: Codable {
    let applied: Bool
    let aed: Double?
    let reason: String
}

struct OpsControl: Codable {
    let status: String
    let secondsPerHour: Double
}

struct SiteOperations: Codable {
    let context: String
    let label: String
    let dataNote: String
    let settings: OperatorSettings
    let planningNote: String
    let generatedAt: String?
    let available: Bool
    let reason: String?
    let clock: String?
    let control: OpsControl?
    let energy: OpsEnergy?
    let capacity: OpsCapacity?
    let utilization: OpsUtilization?
    let forecasts: [OpsForecast]?
    let planning: OpsPlanning?
    let demandVsCapacity: OpsDemandVsCapacity?
    let daily: [OpsDay]?
    let profiles: OpsProfiles?
    let forecastReliability: OpsReliability?
    let abnormal: OpsAbnormal?
    let dataQuality: OpsDataQuality?
    let demandCharge: OpsDemandCharge?
    let summary: [String]?
    let recommendations: [OpsRecommendation]?
    let outlook: OpsOutlookSummary?
    let co2: OpsCO2?                 // v19.2: historical / forecast / scenario CO₂e (separate categories)
}

// MARK: KU operations

struct KUOpsMonth: Codable, Identifiable {
    let month: String
    let kwh: Double
    let kwhPerDay: Double
    let co2Kg: Double?
    let costAed: Double?
    let utilization: Double?
    var id: String { month }
}

struct KUOpsLatest: Codable {
    let month: String
    let kwh: Double
    let co2Kg: Double?
    let costAed: Double?
    let utilization: Double?
    let previousMonthKwh: Double?
    let changeVsPreviousPct: Double?
    let sameMonthLastYearKwh: Double?
    let changeVsLastYearPct: Double?
}

struct KUOpsLast12: Codable {
    let months: Int
    let complete: Bool
    let from: String
    let to: String
    let kwh: Double?
    let co2Kg: Double?
    let costAed: Double?
    let averageUtilization: Double?
}

struct KUOpsCapacity: Codable {
    let basis: String
    let evidence: String
    let listedKw: Double
    let coveredAssets: Int
    let listedAssets: Int
    let availability: Double
    let availabilityLabel: String
    let availableKw: Double
    let electricalLimitKw: Double?
    let electricalLimitLabel: String
    let mostCommonKw: Double?
}

struct KUOpsMonthProfile: Codable, Identifiable {
    let month: Int
    let label: String
    let nYears: Int
    let meanDailyKwh: Double?
    var id: Int { month }
}

struct KUOpsUnusualMonth: Codable, Identifiable {
    let month: String
    let kwh: Double
    let usualKwh: Double
    let sameMonthLastYearKwh: Double?
    let yoyChangePct: Double?
    let usualYoyChangePct: Double?
    let modifiedZ: Double
    let direction: String
    let nPrior: Int
    let basis: String
    var id: String { month }
}

struct KUOpsExcluded: Codable, Identifiable {
    let month: String
    let reason: String
    var id: String { month }
}

struct KUOpsDataQuality: Codable {
    let excludedMonths: [KUOpsExcluded]
    let meteredAssets: Int
    let listedAssets: Int
    let coverageNote: String
}

struct KUOperations: Codable {
    let context: String
    let campus: String
    let campusName: String
    let label: String
    let scopeLabel: String
    let settings: OperatorSettings
    let generatedAt: String?
    let available: Bool
    let reason: String?
    let series: [KUOpsMonth]?
    let latest: KUOpsLatest?
    let last12: KUOpsLast12?
    let capacity: KUOpsCapacity?
    let operatingHoursPerDay: Int?
    let utilizationDefinition: String?
    let monthProfile: [KUOpsMonthProfile]?
    let unusualMonths: [KUOpsUnusualMonth]?
    let dataQuality: KUOpsDataQuality?
    let recommendations: [OpsRecommendation]?
    let outlook: OpsOutlookSummary?
    let co2: OpsCO2?                 // v19.2: historical / forecast / scenario CO₂e (separate categories)
    /// KU mode at request time; in REPLAY only months ≤ visibleThrough are included (no look-ahead).
    let mode: String?
    let visibleThrough: String?
    let modeNote: String?
}

// MARK: Outlook — context and results (KUDecoder)

struct OutlookMeasured: Codable {
    let status: String
    let annualKwh: Double?
    let coverageDays: Double?
    let note: String?
    let period: String?
}

struct OutlookDerivedProfile: Codable {
    let shares: [Double]
    let source: String
    let designDayFactorSuggested: Double?
    let designDayBasis: String?
}

struct OutlookCapacityDefaults: Codable {
    let existingKw: Double
    let existingChargers: Int
    let availability: Double
    let addedChargerKw: Double?
    let electricalLimitKw: Double?
    let baseLoadKw: Double?
    let maxAdditionalChargers: Int
    let source: String
}

struct OutlookContext: Codable {
    let context: String
    let label: String
    let dataKind: String
    let defaultStartYear: Int
    let measuredBaseline: OutlookMeasured
    let derivedProfile: OutlookDerivedProfile?
    let profileNote: String?
    let settingsLabels: OperatorSettingsLabels
    let emissionLabel: String
    let capacityDefaults: OutlookCapacityDefaults?
}

struct OutlookBaselineResult: Codable {
    let mode: String
    let status: String?
    let annualKwh: Double?
    let measured: OutlookMeasured
    let note: String?
    let projectionBasis: String
    let projectionBasisLabel: String
}

struct OutlookReconciliation: Codable {
    let impliedAnnualKwh: Double
    let baselineAnnualKwh: Double?
    let ratio: Double?
    let tolerance: Double
    let status: String
    let message: String?
    let calibrationFactor: Double?
}

struct OutlookCapacityResult: Codable {
    let currentKwhPerHour: Double
    let currentPressure: Double?
    let availableKw: Double
    let electricalHeadroomKw: Double?
    let operatingHoursPerDay: Int
    let existingFeasible: Bool
    let source: String
}

struct OutlookLoadResult: Codable {
    let profileMode: String
    let peakShare: Double?
    let peakHour: Int?
    let designDayFactor: Double
    let designDayFactorSource: String
    let peakDaysPerYear: Int
    let pressureThreshold: Double
}

struct OutlookFinancial: Codable {
    let tariffAedPerKwh: Double?
    let tariffLabel: String
    let demandChargeApplied: Bool
    let demandChargeReason: String
    let emissionFactorKgPerKwh: Double
    let emissionFactorLabel: String?
    let emissionsChangePctPerYear: Double
}

struct OutlookRow: Codable, Identifiable {
    let year: Int
    let fleetVehicles: Double
    let participation: Double
    let sessionsPerVehicleDay: Double
    let kwhPerSession: Double
    let annualKwh: Double
    let averageDayKwh: Double
    let costAed: Double?
    let co2T: Double
    let designHourKwh: Double?
    let capacityKwhPerHour: Double
    let capacityPressure: Double?
    let utilization: Double?
    let unservedKwh: Double?
    let chargersNeeded: Int?
    let demandChargeAedUpper: Double?
    var id: Int { year }
}

struct OutlookPath: Codable, Identifiable {
    let key: String
    let label: String
    let weight: Double
    let rows: [OutlookRow]
    let pressureThresholdYear: Int?
    let fleetEnd: Double
    let annualKwhEnd: Double
    let note: String?
    var id: String { key }
}

struct OutlookByScenario: Codable, Identifiable {
    let key: String
    let unservedKwhTotal: Double
    let pvUnservedAed: Double
    let objectiveAloneAed: Double
    var id: String { key }
}

struct OutlookCandidate: Codable, Identifiable {
    let addedChargers: Int
    let feasible: Bool
    let infeasibleReason: String?
    let capacityKwhPerHour: Double
    let pvCapitalAed: Double
    let byScenario: [OutlookByScenario]
    let expectedPvUnservedAed: Double
    let cvarPvUnservedAed: Double
    let objectiveAed: Double
    var id: Int { addedChargers }
}

struct OutlookChoice: Codable {
    let addedChargers: Int
}

struct OutlookScenarioChoice: Codable, Identifiable {
    let key: String
    let label: String
    let addedChargers: Int
    var id: String { key }
}

struct OutlookTail: Codable {
    let alphas: [Double]
    let identicalTail: Bool
    let note: String
}

struct OutlookExpansion: Codable {
    let status: String
    let reason: String?
    let candidates: [OutlookCandidate]
    let choice: OutlookChoice?
    let perScenarioChoice: [OutlookScenarioChoice]?
    let tail: OutlookTail?
    let firstYearWithAddedCapacity: Int?
    let convention: String?
}

struct OutlookTrigger: Codable {
    let year: Int
    let fleetVehicles: Double
    let annualKwh: Double
    let averageMonthKwh: Double
    let alreadyAbove: Bool
    let text: String
}

struct OutlookDecision: Codable {
    let action: String
    let label: String
    let reasons: [String]
    let flags: [String]
    let robustness: String?
    let trigger: OutlookTrigger?
    let procureByYear: Int?
    let addedChargers: Int?
}

struct OutlookSensitivity: Codable, Identifiable {
    let parameter: String
    let changePct: Double
    let annualKwhLow: Double
    let annualKwhHigh: Double
    let annualKwhBase: Double
    let pressureLow: Double?
    let pressureHigh: Double?
    let pressureBase: Double?
    var id: String { parameter }
}

struct OutlookScenarioRef: Codable {
    let scenarioId: String
    let version: Int
    let name: String
    let isExample: Bool
}

struct OutlookResult: Codable {
    let label: String
    let separationNote: String
    let contextLabel: String?
    let inputChecksum: String
    let baseline: OutlookBaselineResult
    let reconciliation: OutlookReconciliation
    let capacity: OutlookCapacityResult
    let load: OutlookLoadResult
    let financial: OutlookFinancial
    let scenarios: [OutlookPath]
    let expansion: OutlookExpansion
    let decision: OutlookDecision
    let sensitivity: [OutlookSensitivity]
    let warnings: [String]
    let flags: [String]
    let scenarioRef: OutlookScenarioRef?
}

struct OutlookRecordResponse: Codable {
    let recordId: String
    let scenarioId: String
    let version: Int
    let inputChecksum: String
    let decision: String
}

// MARK: Outlook — scenario payload (plain decoder, snake_case both ways)

struct OSMilestone: Codable, Equatable {
    var year: Int
    var vehicles: Double
}

struct OSScenario: Codable, Equatable {
    var fleetGrowthPctPerYear: Double?
    var fleetMilestones: [OSMilestone]?
    var participationEnd: Double?
    var sessionsPerVehicleDayEnd: Double?
    var kwhPerSessionEnd: Double?
    var note: String?

    enum CodingKeys: String, CodingKey {
        case fleetGrowthPctPerYear = "fleet_growth_pct_per_year", fleetMilestones = "fleet_milestones"
        case participationEnd = "participation_end", sessionsPerVehicleDayEnd = "sessions_per_vehicle_day_end"
        case kwhPerSessionEnd = "kwh_per_session_end", note
    }
}

struct OSScenarios: Codable, Equatable {
    var low: OSScenario
    var base: OSScenario
    var high: OSScenario
}

struct OSWeights: Codable, Equatable {
    var low: Double
    var base: Double
    var high: Double
}

struct OSBaseline: Codable, Equatable {
    var mode: String
    var declaredAnnualKwh: Double?
    var declaredSource: String?
    var scopeShare: Double?
    var reconciliationTolerance: Double?

    enum CodingKeys: String, CodingKey {
        case mode, declaredAnnualKwh = "declared_annual_kwh", declaredSource = "declared_source"
        case scopeShare = "scope_share", reconciliationTolerance = "reconciliation_tolerance"
    }
}

struct OSCurrent: Codable, Equatable {
    var fleetVehicles: Double
    var participation: Double
    var sessionsPerVehicleDay: Double
    var kwhPerSession: Double
    var operatingDaysPerYear: Int
    var source: String?

    enum CodingKeys: String, CodingKey {
        case fleetVehicles = "fleet_vehicles", participation, sessionsPerVehicleDay = "sessions_per_vehicle_day"
        case kwhPerSession = "kwh_per_session", operatingDaysPerYear = "operating_days_per_year", source
    }
}

struct OSLoad: Codable, Equatable {
    var profileMode: String
    var hourlyShares: [Double]?
    var designDayFactor: Double?
    var peakDaysPerYear: Int?
    var pressureThreshold: Double?

    enum CodingKeys: String, CodingKey {
        case profileMode = "profile_mode", hourlyShares = "hourly_shares", designDayFactor = "design_day_factor"
        case peakDaysPerYear = "peak_days_per_year", pressureThreshold = "pressure_threshold"
    }
}

struct OSCapacity: Codable, Equatable {
    var existingKw: Double?
    var existingChargers: Int?
    var availability: Double?
    var addedChargerKw: Double?
    var maxAdditionalChargers: Int?
    var electricalLimitKw: Double?
    var baseLoadKw: Double?
    var source: String?

    enum CodingKeys: String, CodingKey {
        case existingKw = "existing_kw", existingChargers = "existing_chargers", availability
        case addedChargerKw = "added_charger_kw", maxAdditionalChargers = "max_additional_chargers"
        case electricalLimitKw = "electrical_limit_kw", baseLoadKw = "base_load_kw", source
    }

    /// Electrical limit and base load are always sent (null = UNKNOWN), so clearing them is respected.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeIfPresent(existingKw, forKey: .existingKw)
        try c.encodeIfPresent(existingChargers, forKey: .existingChargers)
        try c.encodeIfPresent(availability, forKey: .availability)
        try c.encodeIfPresent(addedChargerKw, forKey: .addedChargerKw)
        try c.encodeIfPresent(maxAdditionalChargers, forKey: .maxAdditionalChargers)
        try c.encode(electricalLimitKw, forKey: .electricalLimitKw)
        try c.encode(baseLoadKw, forKey: .baseLoadKw)
        try c.encodeIfPresent(source, forKey: .source)
    }
}

struct OSCosts: Codable, Equatable {
    var capexPerChargerAed: Double?
    var installPerChargerAed: Double?
    var opexPerChargerYearAed: Double?
    var discountRate: Double?
    var assetLifeYears: Int?
    var leadTimeMonths: Int?
    var unservedPenaltyAedPerKwh: Double?
    var source: String?

    enum CodingKeys: String, CodingKey {
        case capexPerChargerAed = "capex_per_charger_aed", installPerChargerAed = "install_per_charger_aed"
        case opexPerChargerYearAed = "opex_per_charger_year_aed", discountRate = "discount_rate"
        case assetLifeYears = "asset_life_years", leadTimeMonths = "lead_time_months"
        case unservedPenaltyAedPerKwh = "unserved_penalty_aed_per_kwh", source
    }
}

struct OSRisk: Codable, Equatable {
    var cvarAlpha: Double?
    var riskWeight: Double?

    enum CodingKeys: String, CodingKey { case cvarAlpha = "cvar_alpha", riskWeight = "risk_weight" }
}

struct OSPayload: Codable, Equatable {
    var name: String
    var isExample: Bool?
    var horizonYears: Int
    var startYear: Int?
    var baseline: OSBaseline
    var current: OSCurrent
    var scenarios: OSScenarios
    var weights: OSWeights?
    var load: OSLoad
    var capacity: OSCapacity?
    var costs: OSCosts?
    var emissionsChangePctPerYear: Double?
    var risk: OSRisk?
    var sensitivityPct: Double?

    enum CodingKeys: String, CodingKey {
        case name, isExample = "is_example", horizonYears = "horizon_years", startYear = "start_year", baseline, current
        case scenarios, weights, load, capacity, costs, emissionsChangePctPerYear = "emissions_change_pct_per_year", risk
        case sensitivityPct = "sensitivity_pct"
    }
}

struct OSRequest: Encodable {
    let scenario: OSPayload
}

struct OutlookTemplateResponse: Codable {
    let scenario: OSPayload
    let label: String
}

struct OutlookScenarioItem: Codable, Identifiable {
    let scenarioId: String
    let version: Int
    let name: String
    let isExample: Bool
    let payload: OSPayload
    let createdAt: String?
    let createdBy: String?
    var id: String { scenarioId }

    enum CodingKeys: String, CodingKey {
        case scenarioId = "scenario_id", version, name, isExample = "is_example", payload
        case createdAt = "created_at", createdBy = "created_by"
    }
}

struct OutlookScenarioList: Codable {
    let context: String
    let scenarios: [OutlookScenarioItem]
}
