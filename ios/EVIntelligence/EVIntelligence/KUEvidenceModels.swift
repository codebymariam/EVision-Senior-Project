import Foundation

// MARK: - v18.3 best-available-evidence models (/api/v1/ku/* evidence routes)
//
// Decoded with KUDecoder (convertFromSnakeCase). Every value that can be missing
// stays optional: the app shows "Unavailable", never a fake zero.

// MARK: Evidence ladder / quality

struct KULadderRung: Codable, Identifiable, Equatable {
    let level: String
    let meaning: String
    let tone: String?
    var id: String { level }
}

struct KULadder: Codable, Equatable {
    let ladder: [KULadderRung]
    let order: String
}

struct KUEvidenceFactor: Codable, Identifiable, Equatable {
    let factor: String
    let detail: String
    let points: Int
    let max: Int
    let rule: String
    var id: String { factor }
}

struct KUEvidenceQuality: Codable, Equatable {
    let level: String
    let points: Int
    let maxPoints: Int
    let factors: [KUEvidenceFactor]
    let summary: String
}

struct KUScenarioFallback: Codable, Equatable {
    let evidence: String
    let label: String
    let lowKwh: Double
    let medianKwh: Double
    let highKwh: Double
    let months: [String]
}

// MARK: Scopes (Campus / Meter / Charger)

struct KUScopeLevel: Codable, Identifiable, Equatable {
    let level: String
    let label: String
    var id: String { level }
}

struct KUScopeItem: Codable, Identifiable, Equatable, Hashable {
    let scope: String
    let level: String
    let label: String
    let energyEvidence: String
    let note: String?
    let meterId: String?
    let assetId: String?
    let assetIds: [String]?
    let basis: String?
    let meterIds: [String]?
    let months: Int?
    let forecastKind: String?
    var id: String { scope }

    /// Scopes with their own monthly forecast (Model Lab or short-history). Inferred /
    /// allocated chargers open the asset detail instead.
    var hasForecast: Bool { forecastKind == "MODEL_LAB" || forecastKind == "SHORT_HISTORY" }
}

struct KUScopes: Codable, Equatable {
    let campus: String
    let levels: [KUScopeLevel]
    let scopes: [KUScopeItem]
    let rule: String
}

// MARK: Coverage / campus totals

struct KUInferredMonth: Codable, Equatable {
    let month: String
    let lowKwh: Double
    let expectedKwh: Double
    let highKwh: Double
    let evidence: String
    let label: String
}

struct KUInferredAssetItem: Codable, Identifiable, Equatable {
    let assetId: String
    let inService: Bool
    let inServiceNote: String?
    let confidence: String?
    let estimate: KUInferredMonth?
    let comparableMethod: String?
    var id: String { assetId }
}

struct KUUnmeteredEstimate: Codable, Equatable {
    let month: String
    let lowKwh: Double
    let expectedKwh: Double
    let highKwh: Double
    let assets: [KUInferredAssetItem]
    let evidence: String
    let label: String
}

struct KUCoverageAssets: Codable, Equatable {
    let total: Int
    let meteredDirect: Int
    let sharedMeter: Int
    let unmetered: Int
    let evidence: String
    let source: String
}

struct KUCoverageKw: Codable, Equatable {
    let total: Double
    let metered: Double
    let shareMetered: Double?
}

struct KUCoverageShare: Codable, Equatable {
    let measuredShare: Double?
    let inferredShare: Double?
    let missingShare: Double?
    let basis: String
}

struct KUCoverageLatest: Codable, Equatable {
    let month: String
    let monthLabel: String
    let measuredKwh: Double
    let measuredEvidence: String
    let inferredUnmetered: KUUnmeteredEstimate
    let estimatedFullLowKwh: Double
    let estimatedFullExpectedKwh: Double
    let estimatedFullHighKwh: Double
    let estimatedFullEvidence: String
    let coverage: KUCoverageShare
}

struct KUCoverageNext: Codable, Equatable {
    let targetMonth: String
    let targetLabel: String
    let meteredP50Kwh: Double
    let meteredLoKwh: Double?
    let meteredHiKwh: Double?
    let meteredEvidence: String
    let meteredMethod: String
    let inferredUnmetered: KUUnmeteredEstimate
    let estimatedFullP50Kwh: Double
    let estimatedFullLowKwh: Double
    let estimatedFullHighKwh: Double
    let rangeNote: String
}

struct KUCoverageHistory: Codable, Identifiable, Equatable {
    let month: String
    let measuredKwh: Double
    let inferredLowKwh: Double
    let inferredExpectedKwh: Double
    let inferredHighKwh: Double
    let estimatedFullExpectedKwh: Double
    var id: String { month }
}

struct KUUnmeteredAssetRef: Codable, Identifiable, Equatable {
    let assetId: String
    let make: String?
    let listedKw: Double?
    let location: String?
    var id: String { assetId }
}

struct KUCoverage: Codable, Equatable {
    let campus: String
    let campusName: String
    let visibleThrough: String?
    let assets: KUCoverageAssets
    let listedKw: KUCoverageKw
    let unmeteredAssets: [KUUnmeteredAssetRef]
    let latest: KUCoverageLatest?
    let nextForecast: KUCoverageNext?
    let history: [KUCoverageHistory]
    let notes: [String]?
    let reason: String?
}

// MARK: Digital twin / asset detail

struct KUTwinEnergy: Codable, Equatable {
    let month: String?
    let kwh: Double?
    let lowKwh: Double?
    let expectedKwh: Double?
    let highKwh: Double?
    let evidence: String
    let label: String

    var central: Double? { kwh ?? expectedKwh }
}

struct KUTwinNext: Codable, Equatable {
    let month: String?
    let p50Kwh: Double?
    let loKwh: Double?
    let hiKwh: Double?
    let lowKwh: Double?
    let expectedKwh: Double?
    let highKwh: Double?
    let evidence: String?
    let label: String?
    let model: String?

    var central: Double? { p50Kwh ?? expectedKwh }
    var lower: Double? { loKwh ?? lowKwh }
    var upper: Double? { hiKwh ?? highKwh }
}

struct KUUtilisation: Codable, Equatable {
    let value: Double
    let evidence: String
    let definition: String
}

struct KUAllocation: Codable, Equatable {
    let evidence: String
    let label: String
    let share: Double
    let groupAssets: [String]
    let meters: [String]
    let method: String
}

struct KUTwinAsset: Codable, Identifiable, Equatable {
    let assetId: String
    let make: String?
    let model: String?
    let building: String?
    let location: String?
    let listedKw: Double?
    let loadSettingKw: Double?
    let meterNo: String?
    let ports: String
    let inventoryEvidence: String
    let metering: String
    let meters: [String]
    let scope: String
    let latest: KUTwinEnergy?
    let next: KUTwinNext?
    let utilisation: KUUtilisation?
    let evidenceQuality: String?
    let inServiceNote: String?
    let allocation: KUAllocation?
    var id: String { assetId }
}

struct KUTwin: Codable, Equatable {
    let campus: String
    let campusName: String
    let visibleThrough: String?
    let assets: [KUTwinAsset]
    let note: String
}

struct KUConfidenceRule: Codable, Identifiable, Equatable {
    let rule: String
    let met: Bool
    var id: String { rule }
}

struct KUInferredDetail: Codable, Equatable {
    let evidence: String
    let available: Bool
    let label: String?
    let evidenceSource: String?
    let method: String?
    let comparableMethod: String?
    let comparableGroups: [String]?
    let nSamples: Int?
    let referenceWindow: [String]?
    let ufP10: Double?
    let ufP50: Double?
    let ufP90: Double?
    let listedKw: Double?
    let confidence: String?
    let confidenceRules: [KUConfidenceRule]?
    let reasons: [String]?
    let caveats: [String]?
    let improve: [String]?
    let reason: String?
}

struct KUAssetHistoryPoint: Codable, Identifiable, Equatable {
    let month: String
    let kwh: Double
    let meter: String?
    var id: String { "\(meter ?? "")-\(month)" }
}

struct KUAssetInfo: Codable, Equatable {
    let assetDescription: String?
    let building: String?
    let location: String?
    let make: String?
    let model: String?
    let serialNumbers: [String]?
    let listedKw: Double?
    let listedKwRaw: String?
    let technicalSpecification: String?
    let loadSetting: String?
    let loadSettingKw: Double?
    let meterNo: String?
    let sourceChargerCountText: String?
    let dataQualityNotes: [String]?
}

struct KUAssetDetail: Codable, Equatable {
    let assetId: String
    let make: String?
    let listedKw: Double?
    let ports: String
    let inventoryEvidence: String
    let metering: String
    let meters: [String]
    let scope: String
    let latest: KUTwinEnergy?
    let next: KUTwinNext?
    let utilisation: KUUtilisation?
    let evidenceQuality: String?
    let inServiceNote: String?
    let allocation: KUAllocation?
    let asset: KUAssetInfo
    let history: [KUAssetHistoryPoint]
    let historyLabel: String?
    let forecastScope: String?
    let inferredDetail: KUInferredDetail?
    let estimateMonths: [KUInferredMonth?]?
    let improve: [String]
}

// MARK: Hierarchy

struct KUHierMeter: Codable, Identifiable, Equatable {
    let meter: String
    let baseKwh: Double
    let reconciledKwh: Double
    var id: String { meter }
}

struct KUHierRow: Codable, Identifiable, Equatable {
    let targetMonth: String
    let targetLabel: String
    let baseCampusKwh: Double
    let bottomUpKwh: Double
    let reconciledCampusKwh: Double
    let incoherenceKwh: Double
    let meters: [KUHierMeter]
    var id: String { targetMonth }
}

struct KUMeterModel: Codable, Equatable {
    let model: String
    let methodClass: String
    let validationMae: Double?
    let forecastSource: String?
}

struct KUHierarchy: Codable, Equatable {
    let campus: String
    let meters: [String]
    let meterModels: [String: KUMeterModel]
    let notes: [String]
    let rows: [KUHierRow]
    let distinctModels: Int
    let available: Bool
    let method: String
    let reason: String?
    let explanation: String?
}

// MARK: Scenario tools

struct KUScenarioAssumption: Codable, Identifiable, Equatable {
    let key: String
    let label: String
    let value: Double
    let classification: String
    var id: String { key }
}

struct KUConcCase: Codable, Equatable {
    let monthlyKwh: Double
    let sessionsPerMonth: Double
    let sessionsPerDay: Double
    let averageSimultaneous: Double
    let peakSimultaneous: Double
    let peakSimultaneousChargers: Int
    let scenarioPeakPowerKw: Double
}

struct KUConcurrency: Codable, Equatable {
    let label: String
    let evidence: String
    let not: String
    let method: String
    let powerLabel: String
    let powerMethod: String
    let assumptions: [KUScenarioAssumption]
    let demandBasis: String?
    let cases: [String: KUConcCase]
    let listedAssets: Int
    let listedKwTotal: Double
    let portsNote: String
    let comparison: [String: String]
    let targetMonth: String?
    let scope: String?
}

struct KUOccCase: Codable, Equatable {
    let monthlyKwh: Double
    let sessionsPerMonth: Double
    let vehicleKwh: Double
    let occupiedChargerHours: Double
    let utilisation: Double?
}

struct KUOccupancy: Codable, Equatable {
    let label: String
    let evidence: String
    let consistencyWarning: String?
    let method: String
    let assumptions: [KUScenarioAssumption]
    let listedAssets: Int
    let availableChargerHours: Double
    let demandBasis: String?
    let cases: [String: KUOccCase]
    let targetMonth: String?
    let scope: String?
}

struct KUElectricalCase: Codable, Identifiable, Equatable {
    let name: String
    let availableKw: Double
    let basis: String
    let headroomKw: [String: Double]
    let status: [String: String]
    var id: String { name }
}

struct KUElectrical: Codable, Equatable {
    let label: String
    let evidence: String
    let verifiedLimit: Double?
    let verifiedLimitEvidence: String
    let note: String
    let peakPowerKw: [String: Double]
    let cases: [KUElectricalCase]
    let targetMonth: String?
}

struct KUCostBreakdown: Codable, Equatable {
    let evidence: String
    let label: String
    let currency: String?
    let capitalAed: Double?
    let annualAed: Double?
    let lifecycleAed: Double?
    let note: String?
    let missingInputsTreatedAsZero: [String]?
}

struct KUCostRow: Codable, Identifiable, Equatable {
    let added: Int
    let typeId: String?
    let status: String?
    let cvarCurrentKwh: Double?
    let cvarScenarioKwh: Double?
    let cvarReductionKwh: Double?
    let expectedShortfallScenarioKwh: Double?
    let utilisationCurrent: Double?
    let utilisationScenario: Double?
    let deliverableKwScenario: Double?
    let decisionImpact: String?
    let cost: KUCostBreakdown
    let costPerKwhCvarReductionAed: Double?
    var id: Int { added }
}

struct KUCostBatch: Codable, Equatable {
    let campus: String
    let label: String
    let evidence: String
    let typeId: String?
    let demandScope: String
    let rows: [KUCostRow]
    let note: String
}

// MARK: Recommendation

struct KUNextAction: Codable, Identifiable, Equatable {
    let step: Int
    let action: String
    var id: Int { step }
}

struct KUWhatIs: Codable, Equatable {
    let verified: [String]
    let estimated: [String]
    let scenario: [String]
    let unknown: [String]

    enum CodingKeys: String, CodingKey {
        case verified = "VERIFIED"
        case estimated = "ESTIMATED"
        case scenario = "SCENARIO"
        case unknown = "UNKNOWN"
    }
}

struct KUFullCampus: Codable, Equatable {
    let cvarCurrentKwh: Double?
    let status: String?
    let utilisationProxy: Double?
}

struct KURecommendation: Codable, Equatable {
    let campus: String
    let action: String
    let priority: String
    let displayAction: String
    let evidenceClass: String
    let signals: [String]
    let reasons: [String]
    let nextActions: [KUNextAction]
    let whyNotInvest: String
    let whatIs: KUWhatIs
    let concurrency: [String: KUConcCase]?
    let fullCampus: KUFullCampus?
}

// MARK: Requests

struct KUScenarioRequest: Encodable {
    let campus: String
    let basis: String
    var targetMonth: String? = nil
    var assumptions: [String: Double]? = nil
    var assumedKw: Double? = nil
    var preset: String? = nil

    enum CodingKeys: String, CodingKey {
        case campus, basis, assumptions, preset
        case targetMonth = "target_month"
        case assumedKw = "assumed_kw"
    }
}

struct KUCostBatchRequest: Encodable {
    let campus: String
    let typeId: String?
    let counts: [Int]
    let costs: [String: Double]
    let demandScope: String
    let assumptions: [String: KUValue]

    enum CodingKeys: String, CodingKey {
        case campus, counts, costs, assumptions
        case typeId = "type_id"
        case demandScope = "demand_scope"
    }
}
