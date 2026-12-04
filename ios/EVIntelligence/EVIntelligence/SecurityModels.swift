import Foundation

// MARK: - v20.2 EVision Security Center — API models (/api/v1/security/*)
//
// Decoded with KUDecoder (snake_case → camelCase). Every number in the Security Center comes from these backend
// responses (the evision_security database, scoped server-side to the signed-in workspace, or the research result files
// for External Research). The app computes no statistic itself. No secret, token or signature is ever part of these models.
// Almost every field is optional so that older records (v20.1) and workspace-specific omissions decode safely.

// MARK: Badge, overview

struct SecBadge: Codable, Equatable {
    let count: Int
    let openInvestigations: Int?
    let advisoryOpen: Int?
    let rule: String?
}

struct SecMonitoring: Codable, Equatable {
    let status: String
    let error: String?
    let engine: String?
    let policyVersion: String?
    let statisticalMode: String?
    let statisticalDetector: String?
    let statisticalDetectorLabel: String?
    let gateMode: String?
    let mallSignedIngest: Bool?
    let lastEventAt: String?
}

/// One of the seven decision questions answered on the Overview.
struct SecAnswer: Codable, Equatable, Identifiable {
    let key: String
    let question: String
    let status: String          // ok | warn | critical | info
    let answer: String
    let detail: String?
    var id: String { key }
}

struct SecMetric: Codable, Equatable, Identifiable {
    let key: String
    let label: String
    let value: Int
    let definition: String?
    var id: String { key }
}

struct SecOpenIncident: Codable, Equatable, Identifiable {
    let incidentKey: String
    let severity: String
    let events: [Int]
    let latestAt: String?
    let summary: String?
    let source: String?
    var id: String { incidentKey }
}

struct SecTestCounts: Codable, Equatable {
    let events: Int
    let quarantined: Int?
    let demoRuns: Int?
}

struct SecOverview: Codable, Equatable {
    let workspace: String
    let workspaceName: String?
    let period: String
    let periodLabel: String
    let periodStart: String?
    let generatedAt: String?
    let dataNature: String?
    let dataProvenance: String?
    let monitoring: SecMonitoring
    let answers: [SecAnswer]
    let metrics: [SecMetric]
    let badge: SecBadge
    let lastEvent: SecEvent?
    let recentAuthFailures: [SecEvent]?
    let openIncidents: [SecOpenIncident]?
    let latestForecastInput: SecForecastInput?
    let testCounts: SecTestCounts
}

// MARK: Events (audit trail)

struct SecEvent: Codable, Equatable, Identifiable {
    let id: Int
    let workspace: String?
    let workspaceName: String?
    let recordedAt: String?
    let at: String?
    let channel: String
    let channelLabel: String?
    let eventType: String
    let status: String
    let verdict: String
    let reasons: [String]
    let reasonGroup: String?
    let reasonLabel: String?
    let severity: String
    let detectionMethod: String?
    let actionTaken: String?
    let requiresReview: Bool
    let reviewStatus: String
    let investigation: String?
    let incidentClass: String?
    let incidentKey: String?
    let deviceId: String?
    let source: String?
    let streamId: String?
    let siteId: String?
    let measurementTime: String?
    let sourceTime: String?
    let timeBasis: String?
    let energyKwh: Double?
    let trustScore: Double?
    let recordId: String?
    let summary: String?
    let isTest: Bool
    let demoRunId: Int?
    let dataOrigin: String?
}

struct SecEventList: Codable, Equatable {
    let total: Int
    let workspace: String?
    let events: [SecEvent]
}

struct SecCheck: Codable, Equatable, Identifiable {
    let code: String
    let check: String
    let explanation: String
    var id: String { code }
}

struct SecPipelineStage: Codable, Equatable, Identifiable {
    let stage: String
    let result: String?
    var id: String { stage }
}

struct SecPacketField: Codable, Equatable, Identifiable {
    let name: String
    let value: String
    var id: String { name }
}

struct SecAdvisoryItem: Codable, Equatable, Identifiable {
    let code: String?
    let detector: String?
    let score: Double?
    let threshold: Double?
    var id: String { (code ?? "") + "|" + (detector ?? "") }
}

struct SecRecordRef: Codable, Equatable {
    let kind: String
    let id: String
    let reviewStatus: String?
    let reviewNote: String?
    let receivedAt: String?
}

struct SecEventDetail: Codable, Equatable {
    let id: Int
    let workspace: String?
    let workspaceName: String?
    let recordedAt: String?
    let at: String?
    let channel: String
    let channelLabel: String?
    let eventType: String
    let status: String
    let verdict: String
    let reasons: [String]
    let reasonGroup: String?
    let reasonLabel: String?
    let severity: String
    let detectionMethod: String?
    let actionTaken: String?
    let requiresReview: Bool
    let reviewStatus: String
    let investigation: String?
    let incidentClass: String?
    let incidentKey: String?
    let deviceId: String?
    let source: String?
    let streamId: String?
    let siteId: String?
    let measurementTime: String?
    let sourceTime: String?
    let timeBasis: String?
    let energyKwh: Double?
    let trustScore: Double?
    let anomalyScore: Double?
    let messageId: String?
    let recordId: String?
    let summary: String?
    let isTest: Bool
    let demoRunId: Int?
    let dataOrigin: String?
    let checks: [SecCheck]
    let pipeline: [SecPipelineStage]?
    let record: SecRecordRef?
    let packetFields: [SecPacketField]
    let advisoryItems: [SecAdvisoryItem]
    let policyVersion: String?
    let statisticalMode: String?
    let attribution: String?
    let relatedEvents: [SecEvent]?
    let relationship: String?
}

struct SecReviewResponse: Codable, Equatable {
    let id: Int?
    let reviewStatus: String?
    let linkedUpdated: [Int]?
}

// MARK: Incidents

struct SecIncident: Codable, Equatable, Identifiable {
    let incidentKey: String
    let severity: String
    let source: String?
    let reasons: [String]
    let reasonLabel: String?
    let firstRecordedAt: String?
    let measurementTime: String?
    let timeBasis: String?
    let investigation: String
    let summary: String?
    let events: [SecEvent]
    var id: String { incidentKey }
}

struct SecIncidentList: Codable, Equatable {
    let workspace: String?
    let status: String
    let total: Int
    let incidents: [SecIncident]
    let badge: SecBadge?
}

// MARK: Quarantine

struct SecQuarantineLayer: Codable, Equatable, Identifiable {
    let eventId: Int
    let channel: String
    let channelLabel: String?
    let reasons: [String]
    let recordId: String?
    let recordedAt: String?
    var id: Int { eventId }
}

struct SecQuarantineItem: Codable, Equatable, Identifiable {
    let incidentKey: String
    let source: String?
    let deviceId: String?
    let reasons: [String]
    let checks: [SecCheck]
    let recordedAt: String?
    let measurementTime: String?
    let timeBasis: String?
    let energyKwh: Double?
    let severity: String?
    let actionTaken: String?
    let investigation: String?
    let isTest: Bool
    let demoRunId: Int?
    let layers: [SecQuarantineLayer]
    var id: String { incidentKey }
}

struct SecQuarantineList: Codable, Equatable {
    let workspace: String?
    let scope: String?
    let total: Int
    let items: [SecQuarantineItem]
    let note: String?
    let releasePolicy: String?
}

// MARK: Analytics

struct SecSeries: Codable, Equatable, Identifiable {
    let key: String
    let label: String
    let counts: [Int]
    let total: Int
    var id: String { key }
}

struct SecSeverityCount: Codable, Equatable, Identifiable {
    let severity: String
    let count: Int
    var id: String { severity }
}

struct SecReasonCount: Codable, Equatable, Identifiable {
    let code: String
    let count: Int
    let explanation: String?
    var id: String { code }
}

struct SecIncidentAnalytics: Codable, Equatable {
    let workspace: String?
    let period: String
    let periodLabel: String
    let bin: String
    let scope: String?
    let bins: [String]
    let series: [SecSeries]
    let severity: [SecSeverityCount]
    let reasonCodes: [SecReasonCount]
    let openInvestigations: Int?
    let advisoryOpen: Int?
    let total: Int
    let note: String?
}

struct SecDeviceActivity: Codable, Equatable, Identifiable {
    let deviceId: String
    let source: String?
    let accepted: Int
    let flagged: Int
    let rejected: Int
    let duplicates: Int
    let lastSeen: String?
    var id: String { deviceId }
}

struct SecMallReadings: Codable, Equatable {
    let simulatedHoursReceived: Int?
    let readingsExpected: Int?
    let readingsStored: Int?
    let readingsMissing: Int?
    let readingsRejectedAtIngest: Int?
    let note: String?
}

struct SecActivityAnalytics: Codable, Equatable {
    let workspace: String?
    let period: String
    let periodLabel: String
    let bin: String
    let scope: String?
    let bins: [String]
    let series: [SecSeries]
    let processedTotal: Int
    let perHourAverage: Double?
    let perBinPeak: Int?
    let devices: [SecDeviceActivity]
    let mallReadings: SecMallReadings?
    let available: Bool?
    let note: String?
}

// MARK: Logs, devices, gate

struct SecLogLine: Codable, Equatable, Identifiable {
    let id: Int
    let at: String?
    let channel: String
    let eventType: String
    let status: String
    let severity: String
    let summary: String?
    let isTest: Bool
    let text: String
}

struct SecLogList: Codable, Equatable {
    let lines: [SecLogLine]
    let note: String?
}

struct SecDevice: Codable, Equatable, Identifiable {
    let deviceId: String
    let siteId: String
    let sourceDataset: String?
    let streamBase: String?
    let streamPolicy: String?
    let dataOrigin: String?
    let clockPolicy: String?
    let maxEnergyKwh: Double?
    let maxEnergyBasis: String?
    let purpose: String
    let role: String?
    let revoked: Bool
    let note: String?
    let lastAcceptedAt: String?
    let acceptedRecords: Int
    let credentials: String?
    var id: String { deviceId }
}

struct SecDeviceList: Codable, Equatable {
    let workspace: String?
    let devices: [SecDevice]
}

struct SecGateStream: Codable, Equatable, Identifiable {
    let chargerId: String?
    let deviceId: String?
    let streamId: String?
    let status: String
    let reasonCodes: [String]
    let acceptedHours: Int
    let requiredHours: Int
    let trustScore: Double?
    let freshnessBasis: String?
    let policyVersion: String?
    let mode: String?
    var id: String { streamId ?? deviceId ?? chargerId ?? status }
}

struct SecGate: Codable, Equatable {
    let available: Bool
    let mode: String?
    let reason: String?
    let streams: [SecGateStream]?
    let allow: Int?
    let total: Int?
    let explanation: String?
}

// MARK: Forecast Integrity

struct SecForecastInput: Codable, Equatable, Identifiable {
    let id: Int
    let target: String
    let origin: String?
    let modelRunId: String?
    let windowHours: Int
    let windowStart: String?
    let hoursPresent: Int
    let hoursSigned: Int
    let hoursUnsigned: Int
    let hoursMissing: Int
    let hoursQuarantined: Int
    let hoursFlagged: Int?
    let hoursImputed: Int?
    let seriesSha256: String
    let acceptedRecords: Int?
    let quarantinedRecordsExcluded: Int?
    let createdAt: String?
    let verifiedAt: String?
    let verificationStatus: String?
    let isTest: Bool?
    let chargerOrSite: String?
    let targets: [String]?
    let protection: String?
}

struct SecForecastInputList: Codable, Equatable {
    let items: [SecForecastInput]
    let note: String?
}

struct SecIntegrityLayer: Codable, Equatable, Identifiable {
    let key: String
    let label: String
    let meaning: String
    let status: String?
    let detail: String?
    var id: String { key }
}

struct SecForecastIntegrity: Codable, Equatable {
    let workspace: String?
    let available: Bool
    let kind: String?
    let origin: String?
    let targets: [String]?
    let timeBasis: String?
    let rows: [SecForecastInput]
    let layers: [SecIntegrityLayer]
    let signedShare: Double?
    let statement: String?
    let reason: String?
    /// v21.0: provenance of the workspace's operational forecast (historical data) — recorded vs recomputed input fingerprint.
    let operational: SecOperationalProvenance?
}

struct SecOperationalProvenance: Codable, Equatable {
    let available: Bool
    let origin: String?
    let period: String?
    let inputPeriods: Int?
    let inputThrough: String?
    let recordedSha256: String?
    let recomputedSha256: String?
    let verificationStatus: String?
    let targets: [String]?
    let model: String?
    let evidence: String?
    let sessionsIncluded: Int?
    let flaggedSessionsIncluded: Int?
    let zeroEnergySessionsIncluded: Int?
    let sessionsExcluded: Int?
    let inclusionRule: String?
    let explanation: String?
    let reason: String?
}

struct SecInputHour: Codable, Equatable, Identifiable {
    let hourEnd: String
    let kwh: Double?
    let status: String
    var id: String { hourEnd }
}

struct SecForecastInputDetail: Codable, Equatable {
    let id: Int
    let target: String
    let origin: String?
    let windowHours: Int
    let hoursPresent: Int
    let hoursSigned: Int
    let hoursUnsigned: Int
    let hoursMissing: Int
    let hoursQuarantined: Int
    let hoursFlagged: Int?
    let hoursImputed: Int?
    let seriesSha256: String
    let verificationStatus: String?
    let isTest: Bool?
    let chargerOrSite: String?
    let protection: String?
    let hours: [SecInputHour]?
}

struct SecVerification: Codable, Equatable {
    let status: String
    let seriesHashMatches: Bool?
    let recordedSha256: String?
    let recomputedSha256: String?
    let acceptedRecordsPresent: Bool?
    let explanation: String?
}

struct SecVerifyResponse: Codable, Equatable {
    let item: SecForecastInput
    let verification: SecVerification
}

// MARK: Security Test Lab

struct SecLabCharger: Codable, Equatable, Identifiable {
    let chargerId: String
    let kind: String?
    let typeLabel: String?
    let ratedKw: Double?
    let connectors: Int?
    let note: String?
    var id: String { chargerId }
}

struct SecLabInfo: Codable, Equatable {
    let available: Bool
    let workspace: String?
    let lab: String?
    let reason: String?
    let title: String?
    let description: String?
    let chargers: [SecLabCharger]?
    let scenarios: [String]?
    /// v21.0: every scenario can be run on its own (key) or in the guided sequence.
    let scenarioOptions: [SecScenarioOption]?
    let label: String?
}

struct SecScenarioOption: Codable, Equatable, Identifiable, Hashable {
    let key: String
    let title: String
    var id: String { key }
}

struct SecStepInput: Codable, Equatable {
    let device: String?
    let measurementHour: String?
    let energyKwh: Double?
    let sequence: Int?
    let timeBasis: String?
    let hours: [String]?
    let sentKwh: [Double]?
    let genuineKwh: [Double]?
    let flaggedHours: Int?
    // v21.0 record-integrity scenarios (TEST copies of historical records)
    let sourceLine: Int?
    let postId: Int?
    let start: String?
    let end: String?
    let record: String?
    let originalEnergyKwh: Double?
}

struct SecDemoStep: Codable, Equatable, Identifiable {
    let step: Int
    let title: String
    let attack: String?
    let malicious: Bool?
    let expected: String
    let verdict: String
    let category: String?
    let outcome: String
    let reasonCodes: [String]
    let advisory: [String]?
    let detectionMethod: String?
    let severity: String?
    let actionTaken: String?
    let recordId: String?
    let auditId: Int?
    let couldInfluenceForecasts: Bool?
    let input: SecStepInput?
    let valueKwh: Double?
    let originalKwh: Double?
    let explanation: String?
    let processingMs: Double?
    // v21.0: the ten items shown for every scenario
    let scenarioKey: String?
    let manipulated: String?
    let actual: String?
    let rule: String?
    let decision: String?
    let quarantined: Bool?
    let proves: String?
    let limitations: String?
    var id: Int { step }
}

struct SecDemoForecastRow: Codable, Equatable, Identifiable {
    let horizonHours: Int
    let targetHourEnd: String?
    let p10Kwh: Double?
    let p50Kwh: Double?
    let p90Kwh: Double?
    var id: Int { horizonHours }
}

struct SecDemoFlaggedInput: Codable, Equatable, Identifiable {
    let recordId: String
    let hourStart: String
    let kwh: Double?
    var id: String { recordId }
}

struct SecDemoInputs: Codable, Equatable {
    let hoursInWindow: Int
    let acceptedInputs: Int
    let missingHours: Int
    let imputedHours: Int?
    let flaggedInputs: [SecDemoFlaggedInput]
    let missingRule: String?
}

struct SecDemoExcluded: Codable, Equatable, Identifiable {
    let recordId: String
    let hourStart: String
    let quarantinedKwh: Double?
    let reasons: [String]?
    let inputValueKwh: Double?
    let inputRecordId: String?
    let quarantinedValueUsed: Bool
    let note: String?
    var id: String { recordId }
}

struct SecTamperCheck: Codable, Equatable {
    let simulatedChange: String?
    let hashAfterChange: String?
    let detected: Bool
}

struct SecDemoForecast: Codable, Equatable {
    let forecastInputId: Int?
    let origin: String?
    let forecasts: [SecDemoForecastRow]
    let abstained: String?
    let model: String?
    let inputs: SecDemoInputs
    let quarantinedExcluded: [SecDemoExcluded]
    let quarantinedValuesUsed: Int
    let verification: SecVerification
    let tamperCheck: SecTamperCheck
    let knownContamination: String?
}

struct SecDemoSummary: Codable, Equatable {
    let runId: Int?
    let lab: String?
    let title: String?
    let postId: Int?
    let valid: Int?
    let scope: String?
    let scenario: String?
    let scenarioTitle: String?
    let stream: String?
    let device: String?
    let data: String?
    let timeBasis: String?
    let limit: String?
    let bootstrapHours: Int?
    let bootstrapAdvisoryFlags: Int?
    let bootstrapQuarantined: Int?
    let bootstrapFalseAlarmRate: Double?
    let statisticalMode: String?
    let gateMode: String?
    let prevented: Int?
    let flagged: Int?
    let missed: [Int]?
    let falseAlarmSteps: [Int]?
    let falseAlarmsTotal: Int?
    let persistentHoursTotal: Int?
    let persistentHoursUnflagged: Int?
    let attacks: Int?
    let detected: Int?
    let forecast: SecDemoForecast?
    let gate: SecGateStream?
    let elapsedS: Double?
    let note: String?
    let error: String?
}

struct SecDemoRun: Codable, Equatable {
    let runId: Int
    let lab: String?
    let status: String
    let startedAt: String?
    let finishedAt: String?
    let steps: [SecDemoStep]
    let summary: SecDemoSummary
    let label: String?
    let migratedFrom: String?
}

struct SecDemoRunBrief: Codable, Equatable, Identifiable {
    let runId: Int
    let status: String
    let lab: String?
    let startedAt: String?
    let finishedAt: String?
    let prevented: Int?
    let flagged: Int?
    let missed: [Int]?
    let attacks: Int?
    let detected: Int?
    let falseAlarms: Int?
    let migratedFrom: String?
    let scope: String?
    let scenarioTitle: String?
    var id: Int { runId }
}

struct SecDemoRunList: Codable, Equatable {
    let available: Bool
    let workspace: String?
    let runs: [SecDemoRunBrief]
    let reason: String?
}

// MARK: Security Research & Validation (External Research only)

struct SecGlossaryItem: Codable, Equatable, Identifiable {
    let term: String
    let meaning: String
    var id: String { term }
}

struct SecAttackModeResult: Codable, Equatable {
    let recall: Double?
    let newAlertFraction: Double?
    let seeds: Int?
    let attackHours: Int?
    let detectedHours: Int?
}

struct SecAttackResult: Codable, Equatable, Identifiable {
    let scenario: String
    let rulesOnly: SecAttackModeResult?
    let rulesIf: SecAttackModeResult?
    var id: String { scenario }
}

struct SecHeadline: Codable, Equatable {
    let falsePositiveRate: String
    let spikeRecall: String
    let biasRecall: String
    let driftRecall: String
    let gateCoverage: String
}

struct SecBaseline: Codable, Equatable {
    let title: String?
    let source: String?
    let dataset: String?
    let cleanFalsePositiveRate: Double?
    let cleanFalsePositives: Int?
    let cleanHours: Int?
    let gateForecastCoverage: Double?
    let gateAllowedOrigins: Int?
    let gateCandidateOrigins: Int?
    let attacks: [SecAttackResult]?
    let headline: SecHeadline?
    let note: String?
    let error: String?
}

struct SecReproduction: Codable, Equatable {
    let thresholdReproduced: Double?
    let thresholdArchived: Double?
    let cleanFpReproduced: Int?
    let cleanFpArchived: Int?
    let cleanSamples: Int?
    let allIdentical: Bool?
    let note: String?
}

struct SecStudyV201Row: Codable, Equatable, Identifiable {
    let detector: String
    let freshSitesPassed: Int
    let freshSites: Int
    let medianCleanFpr: Double?
    let meanEpisodeRateNewSpike: Double?
    let meanEpisodeRateNewBias: Double?
    let meanEpisodeRateNewDrift: Double?
    let freshSitesPassedCounterfactual: Int?
    let promoteToEnforce: Bool
    var id: String { detector }
}

struct SecStudyV201: Codable, Equatable {
    let title: String?
    let preregistrationSha256: String?
    let rows: [SecStudyV201Row]?
    let selected: String?
    let note: String?
}

struct SecStudyV202Row: Codable, Equatable, Identifiable {
    let kind: String
    let detector: String
    let sites: Int
    let sitesPassed: Int
    let medianCleanFpr: Double?
    let meanEpisodeRateSpike: Double?
    let meanEpisodeRateBias: Double?
    let meanEpisodeRateDrift: Double?
    let meanRecallSpike: Double?
    let meanRecallBias: Double?
    let meanRecallDrift: Double?
    let missedAttackHoursSpike: Int?
    let missedAttackHoursBias: Int?
    let missedAttackHoursDrift: Int?
    var id: String { kind + "|" + detector }
}

struct SecImpactRow: Codable, Equatable, Identifiable {
    let kind: String?
    let scenario: String
    let policy: String
    let coverage: Double?
    let contaminatedShare: Double?
    let runs: Int?
    var id: String { (kind ?? "") + scenario + policy }
}

struct SecStudyV202: Codable, Equatable {
    let title: String?
    let preregistrationSha256: String?
    let rows: [SecStudyV202Row]?
    let decision: String?
    let note: String?
    let forecastImpact: [SecImpactRow]?
    let forecastImpactSites: [String]?
}

struct SecForecastImpact: Codable, Equatable {
    let forecaster: String?
    let postHoc: Bool?
    let rows: [SecImpactRow]
    let note: String?
}

struct SecResearch: Codable, Equatable {
    let label: String
    let workspace: String?
    let glossary: [SecGlossaryItem]?
    let baseline: SecBaseline?
    let reproduction: SecReproduction?
    let studyV201: SecStudyV201?
    let studyV202: SecStudyV202?
    let forecastImpact: SecForecastImpact?
    /// v21.0: the workspace's own validation evidence (every workspace).
    let validation: SecWorkspaceValidation?
}

struct SecLabRunEvidence: Codable, Equatable, Identifiable {
    let runId: Int
    let lab: String?
    let finishedAt: String?
    let attacks: Int?
    let prevented: Int?
    let flagged: Int?
    let missed: [Int]?
    let falseAlarms: Int?
    let valid: Int?
    let forecastVerification: String?
    let migratedFrom: String?
    var id: Int { runId }
}

struct SecEvidenceVerification: Codable, Equatable {
    let at: String?
    let status: String
    let summary: String?
    let checked: Int?
    let stored: Int?
    let mismatched: Int?
    let method: String?
}

struct SecWorkspaceValidation: Codable, Equatable {
    let workspace: String?
    let labRuns: [SecLabRunEvidence]?
    let reproducible: Bool?
    let evidenceVerification: SecEvidenceVerification?
    let detectorProvenance: String?
    let statement: String?
    let externalResearchNote: String?
}

struct SecDemoRequest: Encodable {
    let scenario: String?
}

// MARK: Requests

struct SecReviewRequest: Encodable {
    let status: String
    let note: String
}

struct SecEmpty: Encodable {}

// MARK: Presentation helpers (pure)

enum SecText {
    static func channel(_ raw: String) -> String {
        switch raw {
        case "device_gateway", "deviceGateway": return "Device gateway (signed)"
        case "mall_ingest", "mallIngest": return "Mall ingest"
        case "legacy_measurements", "legacyMeasurements": return "Measurement API"
        case "site_simulator", "siteSimulator": return "Virtual-site simulator"
        case "auth": return "Sign-in"
        case "forecast_integrity", "forecastIntegrity": return "Forecast Integrity"
        case "demo": return "Security Test Lab"
        case "import_validation", "importValidation": return "Import validation"
        case "review": return "Review"
        case "system": return "System"
        default: return raw.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    static func verdict(_ raw: String) -> String {
        switch raw {
        case "ACCEPTED_FLAGGED": return "ACCEPTED · FLAGGED"
        default: return raw.replacingOccurrences(of: "_", with: " ")
        }
    }

    static func incidentClass(_ raw: String?) -> String {
        switch raw {
        case "VIOLATION": return "Violation"
        case "ADVISORY": return "Advisory anomaly"
        case "ACCESS": return "Access"
        case "INFORMATIONAL": return "Informational"
        case "TEST": return "Test"
        default: return raw ?? "—"
        }
    }

    static func scenario(_ raw: String) -> String {
        raw.replacingOccurrences(of: "signed_", with: "signed ").replacingOccurrences(of: "_", with: " ").capitalized
    }

    static func policy(_ raw: String) -> String {
        switch raw {
        case "clean_reference": return "Clean reference"
        case "no_defense": return "No defence"
        case "rules_only": return "Rules only"
        case "rules_if": return "Rules + Isolation Forest Baseline"
        case "rules_if_gate24": return "Rules + Isolation Forest + 24-Hour Trust Gate"
        default:
            if raw.hasPrefix("rules_") { return "Rules + \(raw.dropFirst(6))" }
            return raw
        }
    }

    static func detector(_ raw: String) -> String {
        switch raw {
        case "rules_only": return "Rules only"
        case "B0": return "B0 · Isolation Forest Baseline"
        case "C1": return "C1 · hour-of-week robust z"
        case "C2": return "C2 · Contextual Anomaly Detector"
        case "C3": return "C3 · CUSUM"
        case "C4": return "C4 · C1 ∪ C3"
        case "D1": return "D1 · persistence"
        case "D2": return "D2 · residual EWMA"
        case "D3": return "D3 · residual CUSUM"
        case "D4": return "D4 · Forecast-Residual Detector"
        default: return raw
        }
    }

    static func timeBasis(_ raw: String?) -> String? {
        guard let raw else { return nil }
        switch raw {
        case "SIMULATED": return "Simulated charging time"
        case "HISTORICAL REPLAY": return "Historical charging time (replay)"
        case "MEASUREMENT": return "Measurement time"
        default:
            // Backend labels are already readable ("Source local time (TEST packets assume UTC+8)"); .capitalized
            // turned them into "Source Local Time (Test Packets Assume Utc+8)". Only an all-caps lead word is softened:
            // "HISTORICAL REPLAY (ACN, UTC)" -> "Historical replay (ACN, UTC)".
            let head = raw.prefix { $0 != "(" }
            guard head == head.uppercased(), let first = head.first else { return raw }
            return String(first) + head.dropFirst().lowercased() + raw.dropFirst(head.count)
        }
    }

    static func lab(_ raw: String?) -> String {
        switch raw {
        case "MALL_SYNTHETIC": return "Retired v20.2 synthetic Mall lab (legacy)"
        case "ACN_RESEARCH": return "ACN research lab (historical replay)"
        case "KU_SYNTHETIC": return "KU lab (synthetic test logger)"
        case "SESSION_MALL": return "Mall lab (historical Shopping Mall context)"
        case "SESSION_BUS_STATION": return "Bus Station lab (historical context)"
        case "SESSION_GOV_AGENCY": return "Government Agency lab (historical context)"
        default: return raw ?? "Security Test Lab"
        }
    }
}
