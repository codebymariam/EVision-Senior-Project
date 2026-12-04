import Foundation

struct HealthResponse: Codable {
    let api: String?
    let database: String?
    let version: String?
    let timestamp: String?
}

struct LoginRequest: Codable {
    let email: String
    let password: String
    let organization: String
}

struct LoginResponse: Codable {
    let accessToken: String
    let tokenType: String
    let organization: String
    let organizationName: String
    let siteId: String
    let email: String

    enum CodingKeys: String, CodingKey {
        case accessToken = "access_token"
        case tokenType = "token_type"
        case organization
        case organizationName = "organization_name"
        case siteId = "site_id"
        case email
    }
}

struct PlatformSummary: Codable {
    let siteId: String?
    let acceptedCount: Int?
    let quarantinedCount: Int?
    let openAlerts: Int?
    let acceptanceRate: Double?
    let latestPowerKw: Double?
    let latestMeasurementAt: String?
    let transferDecision: String?
    let p10: Double?
    let p50: Double?
    let p90: Double?
    let infrastructureDecision: String?
    let currentChargers: Int?
    let recommendedChargers: Int?
    let overloadProbability: Double?

    enum CodingKeys: String, CodingKey {
        case siteId = "site_id"
        case acceptedCount = "accepted_count"
        case quarantinedCount = "quarantined_count"
        case openAlerts = "open_alerts"
        case acceptanceRate = "acceptance_rate"
        case latestPowerKw = "latest_power_kw"
        case latestMeasurementAt = "latest_measurement_at"
        case transferDecision = "transfer_decision"
        case p10, p50, p90
        case infrastructureDecision = "infrastructure_decision"
        case currentChargers = "current_chargers"
        case recommendedChargers = "recommended_chargers"
        case overloadProbability = "overload_probability"
    }
}

struct Measurement: Codable, Identifiable {
    let id: Int
    let deviceId: String
    let siteId: String
    let timestamp: String
    let sequenceId: Int
    let energyKwh: Double?
    let powerKw: Double?
    let voltageV: Double?
    let currentA: Double?
    let sessionId: String?
    let receivedAt: String?
    var dataMode: String? = nil

    enum CodingKeys: String, CodingKey {
        case id
        case dataMode = "data_mode"
        case deviceId = "device_id"
        case siteId = "site_id"
        case timestamp
        case sequenceId = "sequence_id"
        case energyKwh = "energy_kwh"
        case powerKw = "power_kw"
        case voltageV = "voltage_v"
        case currentA = "current_a"
        case sessionId = "session_id"
        case receivedAt = "received_at"
    }
}

struct TimeSeriesPoint: Codable, Identifiable {
    var id: String { "\(bucket)-\(sampleCount)" }
    let bucket: String
    let avgPowerKw: Double?
    let peakPowerKw: Double?
    let sampleCount: Int

    enum CodingKeys: String, CodingKey {
        case bucket
        case avgPowerKw = "avg_power_kw"
        case peakPowerKw = "peak_power_kw"
        case sampleCount = "sample_count"
    }
}

enum ExplanationValue: Codable, CustomStringConvertible {
    case string(String)
    case number(Double)
    case boolean(Bool)
    case object([String: ExplanationValue])
    case array([ExplanationValue])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode(Bool.self) {
            self = .boolean(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode([String: ExplanationValue].self) {
            self = .object(value)
        } else if let value = try? container.decode([ExplanationValue].self) {
            self = .array(value)
        } else {
            self = .null
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let value): try container.encode(value)
        case .number(let value): try container.encode(value)
        case .boolean(let value): try container.encode(value)
        case .object(let value): try container.encode(value)
        case .array(let value): try container.encode(value)
        case .null: try container.encodeNil()
        }
    }

    var description: String {
        switch self {
        case .string(let value): return value
        case .number(let value):
            if value.rounded() == value && abs(value) < 1e12 { return String(format: "%.0f", value) }
            return String(format: "%.4g", value)
        case .boolean(let value): return value ? "true" : "false"
        case .object(_), .array(_): return "Structured value"
        case .null: return "—"
        }
    }
}

struct ForecastFeatureExplanation: Codable, Identifiable {
    let feature: String
    let value: ExplanationValue?
    let contribution: Double
    let unit: String?
    let direction: String
    let humanText: String?

    var id: String { "\(feature)-\(contribution)" }

    enum CodingKeys: String, CodingKey {
        case feature, value, contribution, unit, direction
        case humanText = "human_text"
    }
}

struct ForecastDecisionExplanation: Codable {
    let method: String?
    let decision: String?
    let summary: String?
    let confidence: Double?
    let expectedPlanningGainAed: Double?
    let factors: [ForecastFeatureExplanation]?
    let forecastId: Int?
    let explanationTimestamp: String?
    let horizonHours: Int?
    let modelName: String?
    let modelVersion: String?
    let dataMode: String?

    enum CodingKeys: String, CodingKey {
        case method, decision, summary, confidence, factors
        case expectedPlanningGainAed = "expected_planning_gain_aed"
        case forecastId = "forecast_id"
        case explanationTimestamp = "explanation_timestamp"
        case horizonHours = "horizon_hours"
        case modelName = "model_name"
        case modelVersion = "model_version"
        case dataMode = "data_mode"
    }
}

struct Forecast: Codable {
    let id: Int
    let siteId: String
    let generatedAt: String?
    let forecastTime: String
    let horizonHours: Int
    let p10: Double
    let p50: Double
    let p90: Double
    let modelName: String?
    let transferDecision: String
    let modelVersion: String?
    let dataMode: String?
    let dataSource: String?
    let explanationMethod: String?
    let explanations: [ForecastFeatureExplanation]?
    let explanationText: String?
    let decisionExplanation: ForecastDecisionExplanation?
    var targetKind: String? = nil
    var targetKindLabel: String? = nil

    enum CodingKeys: String, CodingKey {
        case id
        case targetKind = "target_kind"
        case targetKindLabel = "target_kind_label"
        case siteId = "site_id"
        case generatedAt = "generated_at"
        case forecastTime = "forecast_time"
        case horizonHours = "horizon_hours"
        case p10, p50, p90
        case modelName = "model_name"
        case transferDecision = "transfer_decision"
        case modelVersion = "model_version"
        case dataMode = "data_mode"
        case dataSource = "data_source"
        case explanationMethod = "explanation_method"
        case explanations
        case explanationText = "explanation_text"
        case decisionExplanation = "decision_explanation"
    }
}

struct Team1SimulatorHour: Codable, Identifiable {
    let readingId: Int
    let siteId: String
    let sourceId: String
    let timestampHour: String
    let energyKwh: Double
    let dataMode: String
    let dataKind: String
    let dataSource: String
    let isBootstrap: Bool
    let receivedAt: String?

    var id: Int { readingId }

    enum CodingKeys: String, CodingKey {
        case readingId = "reading_id"
        case siteId = "site_id"
        case sourceId = "source_id"
        case timestampHour = "timestamp_hour"
        case energyKwh = "energy_kwh"
        case dataMode = "data_mode"
        case dataKind = "data_kind"
        case dataSource = "data_source"
        case isBootstrap = "is_bootstrap"
        case receivedAt = "received_at"
    }
}

struct Team1EmissionsProxy: Codable {
    let factorKgCo2PerKwh: Double
    let factorYear: Int
    let scope: String
    let p10KgCo2: Double
    let p50KgCo2: Double
    let p90KgCo2: Double
    let interval80LowerKgCo2: Double
    let interval80UpperKgCo2: Double

    enum CodingKeys: String, CodingKey {
        case factorKgCo2PerKwh = "factor_kg_co2_per_kwh"
        case factorYear = "factor_year"
        case scope
        case p10KgCo2 = "p10_kg_co2"
        case p50KgCo2 = "p50_kg_co2"
        case p90KgCo2 = "p90_kg_co2"
        case interval80LowerKgCo2 = "interval80_lower_kg_co2"
        case interval80UpperKgCo2 = "interval80_upper_kg_co2"
    }
}

struct Team1SimulatorForecast: Codable, Identifiable {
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
    let emissionsProxy: Team1EmissionsProxy
    let modelName: String
    let modelVersion: String
    let modelRunId: String
    let calibrationMethod: String
    let dataMode: String
    let dataSource: String

    var id: Int { forecastId }

    enum CodingKeys: String, CodingKey {
        case forecastId = "forecast_id"
        case origin
        case issuedAt = "issued_at"
        case targetHourEnd = "target_hour_end"
        case horizonHours = "horizon_hours"
        case p10Kwh = "p10_kwh"
        case p50Kwh = "p50_kwh"
        case p90Kwh = "p90_kwh"
        case interval80LowerKwh = "interval80_lower_kwh"
        case interval80UpperKwh = "interval80_upper_kwh"
        case emissionsProxy = "emissions_proxy"
        case modelName = "model_name"
        case modelVersion = "model_version"
        case modelRunId = "model_run_id"
        case calibrationMethod = "calibration_method"
        case dataMode = "data_mode"
        case dataSource = "data_source"
    }
}

struct Team1SimulatorServiceState: Codable {
    let serviceStatus: String
    let lastError: String?
    let lastSuccessfulUpdateAt: String?
    let latestOrigin: String?
    let modelName: String?
    let modelVersion: String?
    let modelRunId: String?
    let lastTrainedAt: String?
    let tickSeconds: Int
    let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case serviceStatus = "service_status"
        case lastError = "last_error"
        case lastSuccessfulUpdateAt = "last_successful_update_at"
        case latestOrigin = "latest_origin"
        case modelName = "model_name"
        case modelVersion = "model_version"
        case modelRunId = "model_run_id"
        case lastTrainedAt = "last_trained_at"
        case tickSeconds = "tick_seconds"
        case updatedAt = "updated_at"
    }
}

struct Team1SimulatorSummary: Codable {
    let siteId: String
    let sourceId: String
    let displayLabel: String
    let dataMode: String
    let latestReading: Team1SimulatorHour?
    let latestForecasts: [Team1SimulatorForecast]
    let forecastMatchesLatestReading: Bool
    let readingsCount: Int
    let forecastsCount: Int
    let service: Team1SimulatorServiceState
    let lastSuccessAgeSeconds: Double?
    let staleAfterSeconds: Int
    let isStale: Bool
    let warning: String?
    let emissionsFactorKgPerKwh: Double
    let emissionsFactorYear: Int
    var emissionsLabel: String? = nil
    var lastSuccessfulIngestionAt: String? = nil
    var quarantinedCount: Int? = nil
    var trustStatus: String? = nil

    enum CodingKeys: String, CodingKey {
        case emissionsLabel = "emissions_label"
        case lastSuccessfulIngestionAt = "last_successful_ingestion_at"
        case quarantinedCount = "quarantined_count"
        case trustStatus = "trust_status"
        case siteId = "site_id"
        case sourceId = "source_id"
        case displayLabel = "display_label"
        case dataMode = "data_mode"
        case latestReading = "latest_reading"
        case latestForecasts = "latest_forecasts"
        case forecastMatchesLatestReading = "forecast_matches_latest_reading"
        case readingsCount = "readings_count"
        case forecastsCount = "forecasts_count"
        case service
        case lastSuccessAgeSeconds = "last_success_age_seconds"
        case staleAfterSeconds = "stale_after_seconds"
        case isStale = "is_stale"
        case warning
        case emissionsFactorKgPerKwh = "emissions_factor_kg_per_kwh"
        case emissionsFactorYear = "emissions_factor_year"
    }
}

struct Team1HorizonMetrics: Codable {
    let alignedForecasts: Int
    let maeKwh: Double?
    let rmseKwh: Double?
    let smapePercent: Double?
    let currentErrorKwh: Double?
    let interval80HitRate: Double?

    enum CodingKeys: String, CodingKey {
        case alignedForecasts = "n_aligned_forecasts"
        case maeKwh = "mae_kwh"
        case rmseKwh = "rmse_kwh"
        case smapePercent = "smape_percent"
        case currentErrorKwh = "current_error_kwh"
        case interval80HitRate = "interval80_hit_rate"
    }
}

struct Team1SimulatorEvaluation: Codable {
    let siteId: String
    let metricsByHorizon: [String: Team1HorizonMetrics]
    let alignment: String

    enum CodingKeys: String, CodingKey {
        case siteId = "site_id"
        case metricsByHorizon = "metrics_by_horizon"
        case alignment
    }
}

struct Optimization: Codable {
    let id: Int?
    let siteId: String?
    let forecastId: Int?
    let createdAt: String?
    let currentChargers: Int?
    let recommendedChargers: Int?
    let addedChargers: Int?
    let capacityKwhPerCharger: Double?
    let chargerCostAed: Double?
    let expectedCostAed: Double?
    let expectedUnservedKwh: Double?
    let overloadProbability: Double?
    let cvarAed: Double?
    let uncertaintyRatio: Double?
    let infrastructureDecision: String?
    let reason: String?
    let decisionExplanation: OptimizationDecisionExplanation?

    enum CodingKeys: String, CodingKey {
        case id
        case siteId = "site_id"
        case forecastId = "forecast_id"
        case createdAt = "created_at"
        case currentChargers = "current_chargers"
        case recommendedChargers = "recommended_chargers"
        case addedChargers = "added_chargers"
        case capacityKwhPerCharger = "capacity_kwh_per_charger"
        case chargerCostAed = "charger_cost_aed"
        case expectedCostAed = "expected_cost_aed"
        case expectedUnservedKwh = "expected_unserved_kwh"
        case overloadProbability = "overload_probability"
        case cvarAed = "cvar_aed"
        case uncertaintyRatio = "uncertainty_ratio"
        case infrastructureDecision = "infrastructure_decision"
        case reason
        case decisionExplanation = "decision_explanation"
    }
}

struct OptimizationDecisionFactor: Codable, Identifiable {
    let name: String
    let valueDisplay: String
    let effect: String
    let detail: String

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, effect, detail
        case valueDisplay = "value_display"
    }
}

struct UpstreamTransferGateExplanation: Codable {
    let status: String?
    let decision: String?
    let summary: String?
    let method: String?
    let factors: [ForecastFeatureExplanation]?
}

struct OptimizationDecisionExplanation: Codable {
    let method: String?
    let ruleId: String?
    let decision: String?
    let summary: String?
    let factors: [OptimizationDecisionFactor]?
    let forecastId: Int?
    let optimizationId: Int?
    let explanationTimestamp: String?
    let horizonHours: Int?
    let modelName: String?
    let modelVersion: String?
    let dataMode: String?
    let upstreamTransferGate: UpstreamTransferGateExplanation?

    enum CodingKeys: String, CodingKey {
        case method, decision, summary, factors
        case ruleId = "rule_id"
        case forecastId = "forecast_id"
        case optimizationId = "optimization_id"
        case explanationTimestamp = "explanation_timestamp"
        case horizonHours = "horizon_hours"
        case modelName = "model_name"
        case modelVersion = "model_version"
        case dataMode = "data_mode"
        case upstreamTransferGate = "upstream_transfer_gate"
    }
}

struct SecurityAlert: Codable, Identifiable {
    let id: Int
    let deviceId: String?
    let siteId: String?
    let timestamp: String?
    let alertType: String?
    let severity: String?
    let description: String?
    let status: String?

    enum CodingKeys: String, CodingKey {
        case id
        case deviceId = "device_id"
        case siteId = "site_id"
        case timestamp
        case alertType = "alert_type"
        case severity
        case description
        case status
    }
}

struct DashboardAlert: Identifiable, Equatable {
    let id: String
    let title: String
    let severity: String
    let symbol: String
    let chargerOrSite: String
    let timestamp: String
    let reason: String
    let recommendedAction: String

    var isCritical: Bool {
        severity == "CRITICAL" || severity == "HIGH"
    }
}

struct QuarantinedMeasurement: Codable, Identifiable {
    let id: Int
    let deviceId: String?
    let siteId: String?
    let timestamp: String?
    let powerKw: Double?
    let reason: String?
    let trustScore: Double?

    enum CodingKeys: String, CodingKey {
        case id
        case deviceId = "device_id"
        case siteId = "site_id"
        case timestamp
        case powerKw = "power_kw"
        case reason
        case trustScore = "trust_score"
    }
}

struct EvidencePassport: Codable {
    struct DataEvidence: Codable {
        let acceptedMeasurements: Int?
        let quarantinedMeasurements: Int?
        let dataTrustScore: Double?
        let trustScoreNote: String?

        enum CodingKeys: String, CodingKey {
            case acceptedMeasurements = "accepted_measurements"
            case quarantinedMeasurements = "quarantined_measurements"
            case dataTrustScore = "data_trust_score"
            case trustScoreNote = "trust_score_note"
        }
    }

    struct ForecastEvidence: Codable {
        let forecastId: Int?
        let forecastTime: String?
        let horizonHours: Int?
        let modelName: String?
        let p10: Double?
        let p50: Double?
        let p90: Double?
        let transferDecision: String?
        let unit: String?

        enum CodingKeys: String, CodingKey {
            case forecastId = "forecast_id"
            case forecastTime = "forecast_time"
            case horizonHours = "horizon_hours"
            case modelName = "model_name"
            case p10, p50, p90
            case transferDecision = "transfer_decision"
            case unit
        }
    }

    struct OptimizationEvidence: Codable {
        let optimizationId: Int?
        let currentChargers: Int?
        let recommendedChargers: Int?
        let addedChargers: Int?
        let capacityKwhPerCharger: Double?
        let expectedCostAed: Double?
        let expectedUnservedKwh: Double?
        let overloadProbability: Double?
        let cvarAed: Double?

        enum CodingKeys: String, CodingKey {
            case optimizationId = "optimization_id"
            case currentChargers = "current_chargers"
            case recommendedChargers = "recommended_chargers"
            case addedChargers = "added_chargers"
            case capacityKwhPerCharger = "capacity_kwh_per_charger"
            case expectedCostAed = "expected_cost_aed"
            case expectedUnservedKwh = "expected_unserved_kwh"
            case overloadProbability = "overload_probability"
            case cvarAed = "cvar_aed"
        }
    }

    struct DecisionEvidence: Codable {
        let finalDecision: String?
        let reason: String?

        enum CodingKeys: String, CodingKey {
            case finalDecision = "final_decision"
            case reason
        }
    }

    let decisionId: Int?
    let siteId: String?
    let createdAt: String?
    let dataEvidence: DataEvidence?
    let forecastEvidence: ForecastEvidence?
    let optimizationEvidence: OptimizationEvidence?
    let decision: DecisionEvidence?

    enum CodingKeys: String, CodingKey {
        case decisionId = "decision_id"
        case siteId = "site_id"
        case createdAt = "created_at"
        case dataEvidence = "data_evidence"
        case forecastEvidence = "forecast_evidence"
        case optimizationEvidence = "optimization_evidence"
        case decision
    }
}

struct OptimizationRequest: Codable {
    let siteId: String
    let currentChargers: Int
    let maxAdditionalChargers: Int
    let capacityKwhPerCharger: Double
    let chargerCostAed: Double
    let unservedPenaltyAedPerKwh: Double
    let overloadPenaltyAed: Double
    let riskAlpha: Double
    let riskWeight: Double
    let monitorUncertaintyThreshold: Double

    enum CodingKeys: String, CodingKey {
        case siteId = "site_id"
        case currentChargers = "current_chargers"
        case maxAdditionalChargers = "max_additional_chargers"
        case capacityKwhPerCharger = "capacity_kwh_per_charger"
        case chargerCostAed = "charger_cost_aed"
        case unservedPenaltyAedPerKwh = "unserved_penalty_aed_per_kwh"
        case overloadPenaltyAed = "overload_penalty_aed"
        case riskAlpha = "risk_alpha"
        case riskWeight = "risk_weight"
        case monitorUncertaintyThreshold = "monitor_uncertainty_threshold"
    }
}

struct OptimizationRunResponse: Codable {
    let siteId: String?
    let recommendedChargers: Int?
    let addedChargers: Int?
    let expectedCostAed: Double?
    let expectedUnservedKwh: Double?
    let overloadProbability: Double?
    let cvarAed: Double?
    let uncertaintyRatio: Double?
    let infrastructureDecision: String?
    let reason: String?
    let decisionExplanation: OptimizationDecisionExplanation?

    enum CodingKeys: String, CodingKey {
        case siteId = "site_id"
        case recommendedChargers = "recommended_chargers"
        case addedChargers = "added_chargers"
        case expectedCostAed = "expected_cost_aed"
        case expectedUnservedKwh = "expected_unserved_kwh"
        case overloadProbability = "overload_probability"
        case cvarAed = "cvar_aed"
        case uncertaintyRatio = "uncertainty_ratio"
        case infrastructureDecision = "infrastructure_decision"
        case reason
        case decisionExplanation = "decision_explanation"
    }
}

enum DemandPeriod: String, CaseIterable, Identifiable {
    case day = "Day"
    case month = "Month"
    case year = "Year"

    var id: String { rawValue }
    var apiValue: String { rawValue.lowercased() }
}

enum DateParser {
    static func parse(_ value: String) -> Date? {
        let iso = ISO8601DateFormatter()
        if let date = iso.date(from: value) { return date }

        let formats = [
            "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXXXX",
            "yyyy-MM-dd'T'HH:mm:ssXXXXX",
            "yyyy-MM-dd'T'HH:mm:ss.SSSXXXXX"
        ]

        for format in formats {
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.dateFormat = format
            if let date = formatter.date(from: value) { return date }
        }
        return nil
    }

    static func shortTime(_ value: String?) -> String {
        guard let value, let date = parse(value) else { return "—" }
        return date.formatted(date: .omitted, time: .shortened)
    }

    static func shortDate(_ value: String?) -> String {
        guard let value, let date = parse(value) else { return "—" }
        return date.formatted(date: .abbreviated, time: .shortened)
    }
}
