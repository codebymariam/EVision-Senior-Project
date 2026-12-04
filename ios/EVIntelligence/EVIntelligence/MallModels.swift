import Foundation

// MARK: - Mall Use Case (Simulated) — API models (/api/v1/mall/*)
//
// Everything decoded here is SIMULATED: a fictional commercial charging facility (not a real mall, not real
// hardware). Decoded with KUDecoder (snake_case → camelCase). Optional fields stay optional so a missing value
// is shown as "—", never as zero.

struct MallControl: Codable, Equatable {
    let status: String
    let secondsPerHour: Double?
    let speeds: [Double]?
    let pendingSteps: Int?
    let resetGeneration: Int?
    let lastResetAt: String?
    let simulatedClock: String?
    let historyStart: String?
    let historyEnd: String?
    let historyHours: Int?
    let liveHours: Int?
    let clockNote: String?
    let label: String?
}

struct MallModelInfo: Codable, Equatable {
    let runId: String?
    let trainedAt: String?
    let trainingOrigin: String?
}

struct MallService: Codable, Equatable {
    let status: String?
    let lastError: String?
    let lastSuccessAt: String?
    let latestHour: String?
    let engineVersion: String?
    let models: [String: MallModelInfo]?
}

struct MallMoney: Codable, Equatable {
    let sessions: Int
    let energySoldKwh: Double?
    let revenueAed: Double?
    let electricityCostAed: Double?
    let grossMarginAed: Double?
    let grossMarginPct: Double?
    let omCostAed: Double?
    let fixedCostAed: Double?
    let demandChargeAed: Double?
    let operatingResultAed: Double?
    let avgSessionKwh: Double?
    let avgChargingMinutes: Double?
    let avgConnectedMinutes: Double?
    let avgRevenuePerSessionAed: Double?
}

struct MallUtilization: Codable, Equatable {
    let timeOccupancy: Double?
    let energyUtilization: Double?
    let definitionTime: String?
    let definitionEnergy: String?
}

struct MallMetered: Codable, Equatable {
    let kwh: Double?
    let hours: Int?
    let missingReadings: Int?
}

struct MallKPIs: Codable, Equatable {
    let today: MallMoney?
    let todayMetered: MallMetered?
    let lastSevenDays: MallMoney?
    let utilizationToday: MallUtilization?
    let utilizationWeek: MallUtilization?
    let currentSiteKw: Double?
    let currentHourComplete: Bool?
    let currentPeakKw: Double?
    let lostDemandShareWeek: Double?
    let activeSessions: Int?
    let queueNow: Int?
}

struct MallSession: Codable, Equatable, Identifiable {
    let sessionId: String
    let chargerId: String
    let connectorId: String?
    let chargerKind: String?
    let wantedKind: String?
    let arrivalAt: String?
    let connectedAt: String?
    let chargeStartAt: String?
    let chargeEndAt: String?
    let departureAt: String?
    let energyKwh: Double?
    let requestedKwh: Double?
    let chargingMinutes: Double?
    let connectedMinutes: Double?
    let idleMinutes: Double?
    let queueWaitMinutes: Double?
    let avgPowerKw: Double?
    let peakPowerKw: Double?
    let maxFeasibleKw: Double?
    let vehicleLimitKw: Double?
    let status: String
    let interruptionReason: String?
    let customerPriceAedPerKwh: Double?
    let purchaseTariffAedPerKwh: Double?
    let sessionFeeAed: Double?
    let billedAed: Double?
    let purchaseCostAed: Double?
    let grossMarginAed: Double?
    let settingsVersion: Int?
    let dataKind: String?
    var id: String { sessionId }
}

struct MallCharger: Codable, Equatable, Identifiable {
    let chargerId: String
    let kind: String
    let typeLabel: String
    let ratedKw: Double
    let connectors: Int?
    let connectorIds: [String]?
    let evidence: String?
    let note: String?
    let status: String
    let statusGroup: String
    let statusReason: String?
    let statusSince: String?
    let statusUntil: String?
    let activeSession: MallSession?
    let energyTodayKwh: Double?
    let sessionsToday: Int?
    let revenueTodayAed: Double?
    let sessionsWeek: Int?
    let revenueWeekAed: Double?
    let energyWeekKwh: Double?
    let utilizationWeek: MallUtilization?
    let lastHourKwh: Double?
    let lastHourReadingMissing: Bool?
    var id: String { chargerId }
}

struct MallHourPoint: Codable, Equatable, Identifiable {
    let t: String
    let kwh: Double?
    let peakKw: Double?
    let status: String?
    var id: String { t }
}

struct MallDemandVsCapacity: Codable, Equatable {
    let hours: [MallHourPoint]
    let limitKw: Double?
    let nameplateKw: Double?
    let unit: String?
}

struct MallTrendDay: Codable, Equatable, Identifiable {
    let date: String
    let energyKwh: Double?
    let revenueAed: Double?
    let sessions: Int?
    let partial: Bool?
    var id: String { date }
}

struct MallForecastDerived: Codable, Equatable {
    let revenueAedP50: Double?
    let electricityCostAedP50: Double?
    let co2KgP50: Double?
    let note: String?
}

struct MallForecast: Codable, Equatable, Identifiable {
    let forecastId: Int
    let target: String?
    let origin: String
    let issuedAt: String?
    let targetHourEnd: String
    let horizonHours: Int
    let p10Kwh: Double?
    let p50Kwh: Double?
    let p90Kwh: Double?
    let interval80LowerKwh: Double?
    let interval80UpperKwh: Double?
    let modelRunId: String?
    let derived: MallForecastDerived?
    var id: Int { forecastId }
}

struct MallForecastBatch: Codable, Equatable {
    let target: String
    let available: Bool
    let origin: String?
    let matchesLatestHour: Bool?
    let note: String?
    let forecasts: [MallForecast]?
    let reason: String?
}

/// GET /api/v1/mall/forecasts/latest — the newest stored batch per target.
struct MallForecastLatest: Codable, Equatable {
    let label: String
    let clock: String?
    let targets: [MallForecastBatch]
}

struct MallAlert: Codable, Equatable, Identifiable {
    let id: String
    let category: String
    let severity: String
    let status: String
    let title: String
    let explanation: String
    let action: String
    let at: String?
    let chargerId: String?
    let dataKind: String?
}

struct MallOverview: Codable, Equatable {
    let label: String
    let workspace: String?
    let available: Bool
    let reason: String?
    let clock: String?
    let control: MallControl?
    let service: MallService?
    let kpis: MallKPIs?
    let statusCounts: [String: Int]?
    let chargers: [MallCharger]?
    let demandVsCapacity: MallDemandVsCapacity?
    let trendDays: [MallTrendDay]?
    let forecast: MallForecastBatch?
    let co2: OpsCO2?
    let alertsTop: [MallAlert]?
    let alertCounts: [String: Int]?
    let settingsVersion: Int?
}

struct MallChargerList: Codable, Equatable {
    let label: String
    let clock: String?
    let siteLimitKw: Double?
    let nameplateKw: Double?
    let chargers: [MallCharger]
}

struct MallStatusEvent: Codable, Equatable, Identifiable {
    let status: String
    let start: String
    let end: String?
    let reason: String?
    var id: String { status + start }
}

struct MallLifetime: Codable, Equatable {
    let sessions: Int?
    let energyKwh: Double?
    let revenueAed: Double?
}

struct MallChargerDetail: Codable, Equatable {
    let chargerId: String
    let kind: String
    let typeLabel: String
    let ratedKw: Double
    let connectors: Int?
    let connectorIds: [String]?
    let evidence: String?
    let note: String?
    let status: String
    let statusGroup: String
    let statusReason: String?
    let statusSince: String?
    let statusUntil: String?
    let activeSession: MallSession?
    let energyTodayKwh: Double?
    let sessionsToday: Int?
    let revenueTodayAed: Double?
    let sessionsWeek: Int?
    let revenueWeekAed: Double?
    let energyWeekKwh: Double?
    let utilizationWeek: MallUtilization?
    let hourly: [MallHourPoint]?
    let recentSessions: [MallSession]?
    let statusEvents: [MallStatusEvent]?
    let lifetime: MallLifetime?
    let forecasts: MallForecastBatch?
}

struct MallFinanceBucket: Codable, Equatable, Identifiable {
    let label: String
    let start: String
    let end: String
    let partial: Bool?
    let sessions: Int
    let energySoldKwh: Double?
    let revenueAed: Double?
    let electricityCostAed: Double?
    let grossMarginAed: Double?
    let grossMarginPct: Double?
    let operatingResultAed: Double?
    var id: String { start }
}

struct MallChargerFinance: Codable, Equatable, Identifiable {
    let chargerId: String
    let typeLabel: String
    let ratedKw: Double?
    let sessions: Int
    let energySoldKwh: Double?
    let revenueAed: Double?
    let electricityCostAed: Double?
    let grossMarginAed: Double?
    let utilization: MallUtilization?
    var id: String { chargerId }
}

struct MallFinanceTotals: Codable, Equatable {
    let today: MallMoney?
    let lastSevenDays: MallMoney?
    let lastThirtyDays: MallMoney?
    let monthToDate: MallMoney?
}

struct MallPrices: Codable, Equatable {
    let customerPriceAedPerKwh: Double?
    let purchaseTariffAedPerKwh: Double?
    let sessionFeeAed: Double?
    let demandChargeAedPerKwMonth: Double?
    let omCostAedPerChargerMonth: Double?
    let otherFixedCostAedPerMonth: Double?
}

struct MallFinanceDefinitions: Codable, Equatable {
    let revenue: String
    let electricityCost: String
    let grossMargin: String
    let operatingResult: String
    let recognition: String
}

struct MallFinance: Codable, Equatable {
    let label: String
    let period: String
    let buckets: [MallFinanceBucket]
    let perChargerLastThirtyDays: [MallChargerFinance]
    let totals: MallFinanceTotals
    let prices: MallPrices
    let definitions: MallFinanceDefinitions
    let evidence: String?
}

struct MallKindStats: Codable, Equatable {
    let sessions: Int
    let energyKwh: Double?
    let avgKwh: Double?
    let avgChargingMinutes: Double?
    let avgConnectedMinutes: Double?
    let avgPowerKw: Double?
}

struct MallUnserved: Codable, Equatable {
    let count: Int
    let shareOfArrivals: Double?
    let requestedKwh: Double?
    let byReason: [String: Int]?
    let byKind: [String: Int]?
}

struct MallHistBin: Codable, Equatable, Identifiable {
    let from: Double
    let to: Double?
    let count: Int
    var id: Double { from }
}

struct MallQueueWait: Codable, Equatable {
    let shareWaited: Double?
    let p90Minutes: Double?
}

struct MallSessionAnalytics: Codable, Equatable {
    let label: String
    let windowDays: Int
    let arrivals: Int
    let completedOrEnded: Int
    let statusCounts: [String: Int]?
    let byKind: [String: MallKindStats]?
    let unserved: MallUnserved?
    let arrivalsByLocalHourPerDay: [Double]?
    let energyHistogram: [MallHistBin]?
    let connectedMinutesHistogram: [MallHistBin]?
    let idleShare: Double?
    let queueWait: MallQueueWait?
    let interruptions: [MallSession]?
}

struct MallSessionList: Codable, Equatable {
    let label: String
    let sessions: [MallSession]
}

struct MallCapacityHour: Codable, Equatable, Identifiable {
    let t: String
    let peakKw: Double?
    let avgKw: Double?
    let limitKw: Double?
    let limitBindingMinutes: Double?
    let maxChargingSessions: Int?
    let maxQueue: Int?
    let status: String?
    let complete: Bool?
    var id: String { t }
}

struct MallCapacity: Codable, Equatable {
    let label: String
    let windowDays: Int
    let hours: [MallCapacityHour]
    let hoursAtOrAboveNinetyPct: Int?
    let hoursLimitBinding: Int?
    let curtailedKwh: Double?
    let maxConcurrencyHours: [String: Int]?
    let notes: [String]?
}

struct MallDemandDay: Codable, Equatable, Identifiable {
    let date: String
    let kwh: Double?
    let hours: Int?
    let complete: Bool?
    var id: String { date }
}

struct MallHourProfile: Codable, Equatable, Identifiable {
    let hour: Int
    let n: Int?
    let meanKwh: Double?
    let p10Kwh: Double?
    let p90Kwh: Double?
    var id: Int { hour }
}

struct MallWeekday: Codable, Equatable, Identifiable {
    let weekday: Int
    let label: String
    let nDays: Int?
    let meanDailyKwh: Double?
    var id: Int { weekday }
}

struct MallDemand: Codable, Equatable {
    let label: String
    let daily: [MallDemandDay]
    let hourOfDay: [MallHourProfile]
    let weekday: [MallWeekday]
    let perChargerDaily: [String: [MallDemandDay]]?
    let basis: String?
}

struct MallAlertList: Codable, Equatable {
    let label: String
    let alerts: [MallAlert]
    let counts: [String: Int]?
    let categories: [String: String]?
    let statuses: [String: String]?
}

struct MallSettingsValues: Codable, Equatable {
    var customerPriceAedPerKwh: Double
    var purchaseTariffAedPerKwh: Double
    var sessionFeeAed: Double
    var demandChargeAedPerKwMonth: Double?
    var omCostAedPerChargerMonth: Double?
    var otherFixedCostAedPerMonth: Double?
    var siteLimitKw: Double
    var emissionFactorKgPerKwh: Double
    var emissionFactorYear: Int
    var emissionFactorSource: String
    var capexAcChargerAed: Double?
    var capexDcChargerAed: Double?
    var gridUpgradeAedPerKw: Double?
    var omPctOfCapexPerYear: Double
    var assetLifeYears: Int
    var discountRate: Double
    var lostDemandThreshold: Double
}

struct MallSettings: Codable, Equatable {
    let version: Int
    let values: MallSettingsValues
    let createdBy: String?
    let createdAt: String?
    let evidence: String?
    let emissionLabel: String?
    let notes: [String]?
}

/// PUT /api/v1/mall/settings body. Keys are written in the backend's snake_case; optional costs are sent as null
/// when cleared, so "not configured" stays explicit.
struct MallSettingsBody: Encodable {
    let values: MallSettingsValues

    private enum Outer: String, CodingKey { case values }
    private enum K: String, CodingKey {
        case customerPriceAedPerKwh = "customer_price_aed_per_kwh", purchaseTariffAedPerKwh = "purchase_tariff_aed_per_kwh"
        case sessionFeeAed = "session_fee_aed", demandChargeAedPerKwMonth = "demand_charge_aed_per_kw_month"
        case omCostAedPerChargerMonth = "om_cost_aed_per_charger_month", otherFixedCostAedPerMonth = "other_fixed_cost_aed_per_month"
        case siteLimitKw = "site_limit_kw", emissionFactorKgPerKwh = "emission_factor_kg_per_kwh"
        case emissionFactorYear = "emission_factor_year", emissionFactorSource = "emission_factor_source"
        case capexAcChargerAed = "capex_ac_charger_aed", capexDcChargerAed = "capex_dc_charger_aed"
        case gridUpgradeAedPerKw = "grid_upgrade_aed_per_kw", omPctOfCapexPerYear = "om_pct_of_capex_per_year"
        case assetLifeYears = "asset_life_years", discountRate = "discount_rate", lostDemandThreshold = "lost_demand_threshold"
    }

    func encode(to encoder: Encoder) throws {
        var outer = encoder.container(keyedBy: Outer.self)
        var c = outer.nestedContainer(keyedBy: K.self, forKey: .values)
        let v = values
        try c.encode(v.customerPriceAedPerKwh, forKey: .customerPriceAedPerKwh)
        try c.encode(v.purchaseTariffAedPerKwh, forKey: .purchaseTariffAedPerKwh)
        try c.encode(v.sessionFeeAed, forKey: .sessionFeeAed)
        try c.encode(v.demandChargeAedPerKwMonth, forKey: .demandChargeAedPerKwMonth)
        try c.encode(v.omCostAedPerChargerMonth, forKey: .omCostAedPerChargerMonth)
        try c.encode(v.otherFixedCostAedPerMonth, forKey: .otherFixedCostAedPerMonth)
        try c.encode(v.siteLimitKw, forKey: .siteLimitKw)
        try c.encode(v.emissionFactorKgPerKwh, forKey: .emissionFactorKgPerKwh)
        try c.encode(v.emissionFactorYear, forKey: .emissionFactorYear)
        try c.encode(v.emissionFactorSource, forKey: .emissionFactorSource)
        try c.encode(v.capexAcChargerAed, forKey: .capexAcChargerAed)
        try c.encode(v.capexDcChargerAed, forKey: .capexDcChargerAed)
        try c.encode(v.gridUpgradeAedPerKw, forKey: .gridUpgradeAedPerKw)
        try c.encode(v.omPctOfCapexPerYear, forKey: .omPctOfCapexPerYear)
        try c.encode(v.assetLifeYears, forKey: .assetLifeYears)
        try c.encode(v.discountRate, forKey: .discountRate)
        try c.encode(v.lostDemandThreshold, forKey: .lostDemandThreshold)
    }
}

struct MallControlRequest: Encodable {
    let action: String
    var secondsPerHour: Double? = nil
    var steps: Int? = nil
    var confirm: Bool? = nil

    private enum CodingKeys: String, CodingKey {
        case action, steps, confirm
        case secondsPerHour = "seconds_per_hour"
    }
}

// MARK: Expansion scenarios (6 → 8 → 10 chargers)

struct MallAnnual: Codable, Equatable {
    let energyKwh: Double?
    let revenueAed: Double?
    let electricityCostAed: Double?
    let grossMarginAed: Double?
    let lostKwhRequested: Double?
}

struct MallScenarioRun: Codable, Equatable, Identifiable {
    let candidate: String
    let growth: Double
    let chargers: Int
    let siteLimitKw: Double
    let nameplateKw: Double?
    let arrivals: Int?
    let sessions: Int?
    let lostDrivers: Int?
    let lostShare: Double?
    let energyKwh: Double?
    let energyUtilization: Double?
    let hoursLimitBinding: Int?
    let curtailedKwh: Double?
    let peakKw: Double?
    let grossMarginAed: Double?
    let annual: MallAnnual?
    let incrementalGrossMarginAedPerYear: Double?
    let incrementalNetBenefitAedPerYear: Double?
    var id: String { "\(candidate)-\(growth)" }
}

struct MallCandidateCost: Codable, Equatable {
    let capexAed: Double?
    let annualisedCapexAed: Double?
    let omAedPerYear: Double?
    let totalAedPerYear: Double?
}

struct MallCandidate: Codable, Equatable, Identifiable {
    let key: String
    let label: String
    let addAc: Int
    let addDc: Int
    let limitAddKw: Double
    let cost: MallCandidateCost?
    let byGrowth: [MallScenarioRun]
    var id: String { key }
}

struct MallTrigger: Codable, Equatable {
    let lostDemandGrowthMultiplier: Double?
    let economicGrowthMultiplier: Double?
    let economicCandidate: String?
    let text: String?
}

struct MallExpansionDecision: Codable, Equatable {
    let action: String
    let label: String?
    let reasons: [String]?
    let summary: String?
    let flags: [String]?
    let bestCandidate: String?
    let trigger: MallTrigger?
}

struct MallExpansionWindow: Codable, Equatable {
    let days: Int
    let end: String
    let warmupDays: Int?
    let method: String?
}

struct MallExpansion: Codable, Equatable {
    let available: Bool
    let label: String?
    let window: MallExpansionWindow?
    let growthMultipliers: [Double]?
    let candidates: [MallCandidate]?
    let current: MallScenarioRun?
    let decision: MallExpansionDecision
    let notes: [String]?
}

/// "Why this decision?" for the Mall: short-term target hours, saved EV growth outlook and the expansion appraisal.
struct MallDecisionExplanations: Codable, Equatable {
    let context: String
    let label: String
    let shortTerm: DecisionExplanation?
    let shortTermNote: String?
    let outlook: DecisionExplanation?
    let expansion: DecisionExplanation?
}

// MARK: Status vocabulary

enum MallStatusGroup: String, CaseIterable {
    case active = "ACTIVE", available = "AVAILABLE", unavailable = "UNAVAILABLE", offline = "OFFLINE"

    var title: String {
        switch self {
        case .active: return "Charging"
        case .available: return "Available"
        case .unavailable: return "Unavailable"
        case .offline: return "Offline"
        }
    }

    var symbol: String {
        switch self {
        case .active: return "bolt.fill"
        case .available: return "checkmark.circle.fill"
        case .unavailable: return "wrench.and.screwdriver.fill"
        case .offline: return "wifi.slash"
        }
    }

    static func of(_ raw: String?) -> MallStatusGroup { MallStatusGroup(rawValue: (raw ?? "").uppercased()) ?? .unavailable }
}
