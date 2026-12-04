import Foundation

/// Arbitrary JSON (re-uses the decoder already used for explanation values).
typealias JSONValue = ExplanationValue

extension ExplanationValue {
    /// Flatten nested JSON into readable "key path → value" rows for evidence sheets.
    func flattened(prefix: String = "") -> [(String, String)] {
        switch self {
        case .object(let dictionary):
            return dictionary.keys.sorted().flatMap { key -> [(String, String)] in
                let path = prefix.isEmpty ? key : "\(prefix).\(key)"
                return dictionary[key]?.flattened(prefix: path) ?? []
            }
        case .array(let values):
            if values.allSatisfy({ if case .object = $0 { return false } else { return true } }) {
                return [(prefix, values.map { $0.description }.joined(separator: ", "))]
            }
            return values.enumerated().flatMap { index, value in
                value.flattened(prefix: "\(prefix)[\(index)]")
            }
        default:
            return [(prefix, description)]
        }
    }

    var stringValue: String? {
        if case .string(let value) = self { return value }
        return nil
    }

    var doubleValue: Double? {
        if case .number(let value) = self { return value }
        return nil
    }
}

// MARK: - Context

struct ResearchContext: Codable {
    struct Site: Codable, Hashable {
        let reconstruction: String
        let site: String
    }

    struct Dataset: Codable, Identifiable {
        let datasetId: String
        let displayName: String
        let dataMode: String
        let available: Bool
        let recordCount: Int?
        let sites: [Site]?
        let zones: [String]?
        let scenarioEventCount: Int?
        let status: String?

        var id: String { datasetId }

        enum CodingKeys: String, CodingKey {
            case datasetId = "dataset_id"
            case displayName = "display_name"
            case dataMode = "data_mode"
            case available
            case recordCount = "record_count"
            case sites, zones
            case scenarioEventCount = "scenario_event_count"
            case status
        }
    }

    struct NotIncluded: Codable, Identifiable {
        let datasetId: String
        let displayName: String
        let integrationStatus: String
        var id: String { datasetId }

        enum CodingKeys: String, CodingKey {
            case datasetId = "dataset_id"
            case displayName = "display_name"
            case integrationStatus = "integration_status"
        }
    }

    struct Discrepancy: Codable, Hashable {
        let stream: String
        let documented: Int
        let actualRowsInFile: Int

        enum CodingKeys: String, CodingKey {
            case stream, documented
            case actualRowsInFile = "actual_rows_in_file"
        }
    }

    struct ImportSummary: Codable {
        let importRunId: String
        let status: String
        let finishedAt: String?
        let discrepancies: [Discrepancy]?
        let packageChecksumsMatch: Bool?

        enum CodingKeys: String, CodingKey {
            case importRunId = "import_run_id"
            case status
            case finishedAt = "finished_at"
            case discrepancies
            case packageChecksumsMatch = "package_checksums_match"
        }
    }

    let tenantId: String
    let tenantDisplayName: String
    let database: String
    let datasets: [Dataset]
    let notIncluded: [NotIncluded]
    let latestImport: ImportSummary?

    enum CodingKeys: String, CodingKey {
        case tenantId = "tenant_id"
        case tenantDisplayName = "tenant_display_name"
        case database, datasets
        case notIncluded = "not_included"
        case latestImport = "latest_import"
    }
}

// MARK: - ACN replay

struct AcnReconstruction: Codable, Identifiable, Hashable {
    let reconstruction: String
    let site: String
    let displayName: String
    let records: Int
    let note: String?
    var id: String { reconstruction }

    enum CodingKeys: String, CodingKey {
        case reconstruction, site, records, note
        case displayName = "display_name"
    }
}

struct ReplayState: Codable, Equatable {
    let datasetId: String
    let reconstruction: String
    let dataMode: String
    let replayClock: String
    let start: String
    let end: String
    let stepIndex: Int
    let totalSteps: Int
    let isPlaying: Bool
    let finished: Bool
    let speedHoursPerSecond: Double
    let allowedSpeeds: [Double]
    let selectedHorizon: Int
    let selectedRecordId: String?
    let latestRevealedRecordId: String?
    let timezone: String
    let serverEnforced: String?

    enum CodingKeys: String, CodingKey {
        case datasetId = "dataset_id"
        case reconstruction
        case dataMode = "data_mode"
        case replayClock = "replay_clock"
        case start, end
        case stepIndex = "step_index"
        case totalSteps = "total_steps"
        case isPlaying = "is_playing"
        case finished
        case speedHoursPerSecond = "speed_hours_per_second"
        case allowedSpeeds = "allowed_speeds"
        case selectedHorizon = "selected_horizon"
        case selectedRecordId = "selected_record_id"
        case latestRevealedRecordId = "latest_revealed_record_id"
        case timezone
        case serverEnforced = "server_enforced"
    }
}

struct EmissionsProxy: Codable, Equatable {
    let label: String?
    let p50KgCo2: Double?
    let lower80KgCo2: Double?
    let upper80KgCo2: Double?
    let factorKgCo2PerKwh: Double?
    let factorYear: Int?
    let scope: String?

    enum CodingKeys: String, CodingKey {
        case label, scope
        case p50KgCo2 = "p50_kg_co2"
        case lower80KgCo2 = "lower80_kg_co2"
        case upper80KgCo2 = "upper80_kg_co2"
        case factorKgCo2PerKwh = "factor_kg_co2_per_kwh"
        case factorYear = "factor_year"
    }
}

struct RawQuantiles: Codable, Equatable {
    let p10Kwh: Double?
    let p90Kwh: Double?

    enum CodingKeys: String, CodingKey {
        case p10Kwh = "p10_kwh"
        case p90Kwh = "p90_kwh"
    }
}

struct AcnOutcome: Codable, Equatable {
    let status: String
    let label: String?
    let kind: String?
    let availableAt: String?
    let actualKwh: Double?
    let errorKwh: Double?
    let absoluteErrorKwh: Double?
    let insideCalibratedInterval: Bool?
    let message: String?

    var isReleased: Bool { status == "RELEASED" }

    enum CodingKeys: String, CodingKey {
        case status, label, kind, message
        case availableAt = "available_at"
        case actualKwh = "actual_kwh"
        case errorKwh = "error_kwh"
        case absoluteErrorKwh = "absolute_error_kwh"
        case insideCalibratedInterval = "inside_calibrated_interval"
    }
}

struct AcnRecordView: Codable, Equatable, Identifiable {
    let recordId: String
    let reconstruction: String
    let site: String
    let horizonHours: Int
    let horizonLabel: String
    let targetKind: String
    let unit: String
    let issuedAt: String
    let targetStart: String
    let targetEnd: String
    let p50Kwh: Double
    let interval80LowerKwh: Double
    let interval80UpperKwh: Double
    let rawQuantiles: RawQuantiles?
    let emissionsProxy: EmissionsProxy?
    let transferAction: String
    let infrastructureAction: String
    let decisionNote: String?
    let dataMode: String
    let outcome: AcnOutcome

    var id: String { recordId }

    enum CodingKeys: String, CodingKey {
        case recordId = "record_id"
        case reconstruction, site, unit, outcome
        case horizonHours = "horizon_hours"
        case horizonLabel = "horizon_label"
        case targetKind = "target_kind"
        case issuedAt = "issued_at"
        case targetStart = "target_start"
        case targetEnd = "target_end"
        case p50Kwh = "p50_kwh"
        case interval80LowerKwh = "interval80_lower_kwh"
        case interval80UpperKwh = "interval80_upper_kwh"
        case rawQuantiles = "raw_quantiles"
        case emissionsProxy = "emissions_proxy"
        case transferAction = "transfer_action"
        case infrastructureAction = "infrastructure_action"
        case decisionNote = "decision_note"
        case dataMode = "data_mode"
    }
}

struct AcnObservation: Codable, Equatable {
    let hourEnding: String
    let hourStarting: String
    let energyKwh: Double
    let kind: String
    let label: String
    let availableAt: String

    enum CodingKeys: String, CodingKey {
        case kind, label
        case hourEnding = "hour_ending"
        case hourStarting = "hour_starting"
        case energyKwh = "energy_kwh"
        case availableAt = "available_at"
    }
}

struct AcnHorizonSlot: Codable, Equatable {
    let current: AcnRecordView?
    let latestReleased: AcnRecordView?

    enum CodingKeys: String, CodingKey {
        case current
        case latestReleased = "latest_released"
    }
}

struct AcnFrame: Codable, Equatable {
    struct Decisions: Codable, Equatable {
        let trustAction: String
        let infrastructureAction: String
        let note: String

        enum CodingKeys: String, CodingKey {
            case note
            case trustAction = "trust_action"
            case infrastructureAction = "infrastructure_action"
        }
    }

    struct Semantics: Codable, Equatable {
        let targetKind: String
        let h24: String
        let interval: String

        enum CodingKeys: String, CodingKey {
            case h24, interval
            case targetKind = "target_kind"
        }
    }

    let state: ReplayState
    let selectedHorizon: Int
    let latestKnownObservation: AcnObservation?
    let horizons: [String: AcnHorizonSlot]
    let trackedForecast: AcnRecordView?
    let decisions: Decisions
    let semantics: Semantics

    func slot(_ horizon: Int) -> AcnHorizonSlot? { horizons[String(horizon)] }

    enum CodingKeys: String, CodingKey {
        case state, horizons, decisions, semantics
        case selectedHorizon = "selected_horizon"
        case latestKnownObservation = "latest_known_observation"
        case trackedForecast = "tracked_forecast"
    }
}

struct AcnSeries: Codable, Equatable {
    struct Observed: Codable, Equatable {
        let targetEnd: String
        let actualKwh: Double

        enum CodingKeys: String, CodingKey {
            case targetEnd = "target_end"
            case actualKwh = "actual_kwh"
        }
    }

    struct Point: Codable, Equatable {
        let recordId: String
        let targetEnd: String
        let issuedAt: String
        let horizonHours: Int
        let p50Kwh: Double
        let interval80LowerKwh: Double
        let interval80UpperKwh: Double
        let actualKwh: Double?
        let actualStatus: String
        let availableAt: String?
        let errorKwh: Double?
        let absoluteErrorKwh: Double?
        let isFutureTarget: Bool

        enum CodingKeys: String, CodingKey {
            case recordId = "record_id"
            case targetEnd = "target_end"
            case issuedAt = "issued_at"
            case horizonHours = "horizon_hours"
            case p50Kwh = "p50_kwh"
            case interval80LowerKwh = "interval80_lower_kwh"
            case interval80UpperKwh = "interval80_upper_kwh"
            case actualKwh = "actual_kwh"
            case actualStatus = "actual_status"
            case availableAt = "available_at"
            case errorKwh = "error_kwh"
            case absoluteErrorKwh = "absolute_error_kwh"
            case isFutureTarget = "is_future_target"
        }
    }

    let reconstruction: String
    let dataMode: String
    let observedLabel: String
    let forecastLabel: String
    let horizonHours: Int
    let replayClock: String
    let observed: [Observed]
    let forecastPoints: [Point]
    let joinRule: String

    enum CodingKeys: String, CodingKey {
        case reconstruction, observed
        case dataMode = "data_mode"
        case observedLabel = "observed_label"
        case forecastLabel = "forecast_label"
        case horizonHours = "horizon_hours"
        case replayClock = "replay_clock"
        case forecastPoints = "forecast_points"
        case joinRule = "join_rule"
    }
}

struct EmissionsTotal: Codable, Equatable {
    let horizonHours: Int?
    let uniqueTargetHours: Int
    let p50EnergyKwh: Double
    let p50Co2ProxyKg: Double
    let note: String?
    let label: String?

    enum CodingKeys: String, CodingKey {
        case note, label
        case horizonHours = "horizon_hours"
        case uniqueTargetHours = "unique_target_hours"
        case p50EnergyKwh = "p50_energy_kwh"
        case p50Co2ProxyKg = "p50_co2_proxy_kg"
    }
}

struct ForecastEvaluation: Codable, Equatable {
    let nMatched: Int
    let minPairsRequired: Int
    let status: String
    let maeKwh: Double?
    let rmseKwh: Double?
    let smapePercent: Double?
    let interval80Coverage: Double?
    let note: String?
    let emissionsProxyTotal: EmissionsTotal?

    var isAvailable: Bool { status == "OK" }

    enum CodingKeys: String, CodingKey {
        case status, note
        case nMatched = "n_matched"
        case minPairsRequired = "min_pairs_required"
        case maeKwh = "mae_kwh"
        case rmseKwh = "rmse_kwh"
        case smapePercent = "smape_percent"
        case interval80Coverage = "interval80_coverage"
        case emissionsProxyTotal = "emissions_proxy_total"
    }
}

// MARK: - UrbanEV

struct TaskSemantics: Codable, Equatable {
    let targetKind: String
    let label: String
    let meaning: String

    enum CodingKeys: String, CodingKey {
        case label, meaning
        case targetKind = "target_kind"
    }
}

struct UrbanEvTaskOption: Codable, Identifiable, Hashable {
    let task: String
    let targetKind: String
    let label: String
    let meaning: String
    var id: String { task }

    enum CodingKeys: String, CodingKey {
        case task, label, meaning
        case targetKind = "target_kind"
    }
}

struct UrbanEvOptions: Codable {
    let zones: [String]
    let historyDays: [Int]
    let historyDaysNote: String?
    let tasks: [UrbanEvTaskOption]
    let origins: [String]
    let clockNote: String

    enum CodingKeys: String, CodingKey {
        case zones, tasks, origins
        case historyDays = "history_days"
        case historyDaysNote = "history_days_note"
        case clockNote = "clock_note"
    }
}

struct UrbanEvCandidate: Codable, Equatable {
    let source: String
    let p50Kwh: Double?
    let fixedIntervalLowerKwh: Double?
    let fixedIntervalUpperKwh: Double?
    let intervalLabel: String?
    let rawQuantiles: RawQuantiles?

    enum CodingKeys: String, CodingKey {
        case source
        case p50Kwh = "p50_kwh"
        case fixedIntervalLowerKwh = "fixed_interval_lower_kwh"
        case fixedIntervalUpperKwh = "fixed_interval_upper_kwh"
        case intervalLabel = "interval_label"
        case rawQuantiles = "raw_quantiles"
    }
}

struct SelectedForecast: Codable, Equatable {
    let p50Kwh: Double
    let intervalLowerKwh: Double
    let intervalUpperKwh: Double
    let intervalKind: String?

    enum CodingKeys: String, CodingKey {
        case p50Kwh = "p50_kwh"
        case intervalLowerKwh = "interval_lower_kwh"
        case intervalUpperKwh = "interval_upper_kwh"
        case intervalKind = "interval_kind"
    }
}

struct UntrustedFallback: Codable, Equatable {
    let source: String
    let p50Kwh: Double
    let trusted: Bool
    let label: String

    enum CodingKeys: String, CodingKey {
        case source, trusted, label
        case p50Kwh = "p50_kwh"
    }
}

struct GateSelection: Codable, Equatable {
    let trustAction: String
    let trustActionKind: String?
    let selectedSource: String?
    let selected: SelectedForecast?
    let status: String?
    let fallback: UntrustedFallback?

    enum CodingKeys: String, CodingKey {
        case selected, status, fallback
        case trustAction = "trust_action"
        case trustActionKind = "trust_action_kind"
        case selectedSource = "selected_source"
    }
}

struct UrbanEvRecord: Codable, Equatable {
    struct Candidates: Codable, Equatable {
        let local: UrbanEvCandidate
        let transfer: UrbanEvCandidate

        enum CodingKeys: String, CodingKey {
            case local = "LOCAL"
            case transfer = "TRANSFER"
        }
    }

    struct Outcome: Codable, Equatable {
        let status: String
        let note: String
    }

    struct Provenance: Codable, Equatable {
        let passportId: String
        let sourceFilename: String
        let sourceLine: Int
        let rowChecksum: String
        let importRunId: String

        enum CodingKeys: String, CodingKey {
            case passportId = "passport_id"
            case sourceFilename = "source_filename"
            case sourceLine = "source_line"
            case rowChecksum = "row_checksum"
            case importRunId = "import_run_id"
        }
    }

    let dataMode: String
    let zone: String
    let historyDays: Int
    let historyNote: String?
    let task: String
    let taskSemantics: TaskSemantics
    let originSourceClock: String
    let targetEndSourceClock: String
    let clockNote: String
    let unit: String
    let anomalyFlag: Bool?
    let validationChoice: String?
    let candidates: Candidates
    let gate: GateSelection
    let outcome: Outcome
    let provenance: Provenance

    enum CodingKeys: String, CodingKey {
        case zone, task, unit, candidates, gate, outcome, provenance
        case dataMode = "data_mode"
        case historyDays = "history_days"
        case historyNote = "history_note"
        case taskSemantics = "task_semantics"
        case originSourceClock = "origin_source_clock"
        case targetEndSourceClock = "target_end_source_clock"
        case clockNote = "clock_note"
        case anomalyFlag = "anomaly_flag"
        case validationChoice = "validation_choice"
    }
}

struct UrbanEvSeries: Codable, Equatable {
    struct Point: Codable, Equatable {
        let originSourceClock: String
        let targetEndSourceClock: String
        let localP50Kwh: Double?
        let localLowerKwh: Double?
        let localUpperKwh: Double?
        let transferP50Kwh: Double?
        let transferLowerKwh: Double?
        let transferUpperKwh: Double?
        let gateAction: String
        let selectedSource: String?
        let selectedP50Kwh: Double?
        let anomalyFlag: Bool?

        enum CodingKeys: String, CodingKey {
            case originSourceClock = "origin_source_clock"
            case targetEndSourceClock = "target_end_source_clock"
            case localP50Kwh = "local_p50_kwh"
            case localLowerKwh = "local_lower_kwh"
            case localUpperKwh = "local_upper_kwh"
            case transferP50Kwh = "transfer_p50_kwh"
            case transferLowerKwh = "transfer_lower_kwh"
            case transferUpperKwh = "transfer_upper_kwh"
            case gateAction = "gate_action"
            case selectedSource = "selected_source"
            case selectedP50Kwh = "selected_p50_kwh"
            case anomalyFlag = "anomaly_flag"
        }
    }

    let zone: String
    let historyDays: Int
    let task: String
    let taskSemantics: TaskSemantics
    let points: [Point]
    let outcomeNote: String

    enum CodingKeys: String, CodingKey {
        case zone, task, points
        case historyDays = "history_days"
        case taskSemantics = "task_semantics"
        case outcomeNote = "outcome_note"
    }
}

struct GateSummary: Codable, Equatable {
    let byTask: [String: [String: Int]]
    let ruleNote: String
    let limitation: String

    enum CodingKeys: String, CodingKey {
        case byTask = "by_task"
        case ruleNote = "rule_note"
        case limitation
    }
}

struct OfflineEvaluation: Codable {
    let label: String
    let rows: [[String: String]]?
    let metrics: [[String: String]]?
}

// MARK: - Team 1 historical scenarios

struct ScenarioEpisodeSummary: Codable, Identifiable, Hashable {
    let scenarioEpisodeId: String
    let zone: String
    let historyDays: Int
    let startSourceClock: String
    let forecastTask: String
    let capacityPercentile: Int?
    let capacityProxyKwh: Double?
    let upgradeFraction: Double?
    let installationCostNormalizedUnits: Double?
    let leadDays: Int?
    let forecastRisk: String?
    let actions: [String: Int]
    let investDay: String?

    var id: String { scenarioEpisodeId }

    enum CodingKeys: String, CodingKey {
        case zone, actions
        case scenarioEpisodeId = "scenario_episode_id"
        case historyDays = "history_days"
        case startSourceClock = "start_source_clock"
        case forecastTask = "forecast_task"
        case capacityPercentile = "capacity_percentile"
        case capacityProxyKwh = "capacity_proxy_kwh"
        case upgradeFraction = "upgrade_fraction"
        case installationCostNormalizedUnits = "installation_cost_normalized_units"
        case leadDays = "lead_days"
        case forecastRisk = "forecast_risk"
        case investDay = "invest_day"
    }
}

struct ScenarioEpisodeList: Codable {
    let label: String
    let episodes: [ScenarioEpisodeSummary]
}

struct ScenarioEpisodeDetail: Codable, Equatable {
    struct Parameters: Codable, Equatable {
        let capacityPercentile: Int?
        let capacityProxyKwh: Double?
        let capacityNote: String?
        let upgradeFraction: Double?
        let installationCostNormalizedUnits: Double?
        let costNote: String?
        let leadDays: Int?
        let forecastRisk: String?
        let forecastTask: String

        enum CodingKeys: String, CodingKey {
            case capacityPercentile = "capacity_percentile"
            case capacityProxyKwh = "capacity_proxy_kwh"
            case capacityNote = "capacity_note"
            case upgradeFraction = "upgrade_fraction"
            case installationCostNormalizedUnits = "installation_cost_normalized_units"
            case costNote = "cost_note"
            case leadDays = "lead_days"
            case forecastRisk = "forecast_risk"
            case forecastTask = "forecast_task"
        }
    }

    struct JoinedForecast: Codable, Equatable {
        let task: String
        let gateAction: String
        let selectedSource: String?
        let selected: SelectedForecast?
        let localP50Kwh: Double?
        let transferP50Kwh: Double?

        enum CodingKeys: String, CodingKey {
            case task, selected
            case gateAction = "gate_action"
            case selectedSource = "selected_source"
            case localP50Kwh = "local_p50_kwh"
            case transferP50Kwh = "transfer_p50_kwh"
        }
    }

    struct Event: Codable, Equatable, Identifiable {
        let sourceClockTime: String
        let historicalAction: String
        let upgradeActive: Bool?
        let instruction: String?
        let joinedForecast: JoinedForecast?
        var id: String { sourceClockTime }

        enum CodingKeys: String, CodingKey {
            case instruction
            case sourceClockTime = "source_clock_time"
            case historicalAction = "historical_action"
            case upgradeActive = "upgrade_active"
            case joinedForecast = "joined_forecast"
        }
    }

    let label: String
    let source: String
    let not: [String]
    let scenarioEpisodeId: String
    let zone: String
    let historyDays: Int
    let parameters: Parameters
    let events: [Event]

    enum CodingKeys: String, CodingKey {
        case label, source, not, zone, parameters, events
        case scenarioEpisodeId = "scenario_episode_id"
        case historyDays = "history_days"
    }
}

// MARK: - Passport

struct EvidencePassportDoc: Codable {
    struct Version: Codable {
        let passportVersion: String?
        let created: String?
        let status: String?
        let sha256: String
        let importRunId: String
        let sourceFilename: String

        enum CodingKeys: String, CodingKey {
            case created, status, sha256
            case passportVersion = "passport_version"
            case importRunId = "import_run_id"
            case sourceFilename = "source_filename"
        }
    }

    let title: String
    let version: Version
    let provenance: [JSONValue]
    let assumptions: JSONValue
    let calibration: JSONValue
    let limitations: JSONValue
    let requiredBeforeDeployment: [String]?
    let team1ReportedResults: JSONValue?
    let codeSha256: [String: String]?

    enum CodingKeys: String, CodingKey {
        case title, version, provenance, assumptions, calibration, limitations
        case requiredBeforeDeployment = "required_before_deployment"
        case team1ReportedResults = "team1_reported_results"
        case codeSha256 = "code_sha256"
    }
}

// MARK: - Simulator

struct SimulatorSeries: Codable, Equatable {
    struct Observed: Codable, Equatable {
        let timestampHour: String
        let energyKwh: Double
        let isBootstrap: Bool

        enum CodingKeys: String, CodingKey {
            case timestampHour = "timestamp_hour"
            case energyKwh = "energy_kwh"
            case isBootstrap = "is_bootstrap"
        }
    }

    struct Point: Codable, Equatable {
        let horizon: Int
        let p50: Double
        let lower: Double?
        let upper: Double?
        let observed: Double?
        let matched: Bool
        let error: Double?
        let absoluteError: Double?
        let targetHourEnd: String
        let issuedAt: String
        let forecastId: Int?
        let modelRunId: String?
        let isFutureTarget: Bool

        enum CodingKeys: String, CodingKey {
            case horizon, p50, lower, upper, observed, matched, error
            case absoluteError = "absolute_error"
            case targetHourEnd = "target_hour_end"
            case issuedAt = "issued_at"
            case forecastId = "forecast_id"
            case modelRunId = "model_run_id"
            case isFutureTarget = "is_future_target"
        }
    }

    let dataMode: String
    let observedLabel: String
    let forecastLabel: String
    let horizonHours: Int?
    let simulatedNow: String?
    let observed: [Observed]
    let forecastPoints: [Point]
    let evaluation: ForecastEvaluation?
    let status: String?

    enum CodingKeys: String, CodingKey {
        case observed, evaluation, status
        case dataMode = "data_mode"
        case observedLabel = "observed_label"
        case forecastLabel = "forecast_label"
        case horizonHours = "horizon_hours"
        case simulatedNow = "simulated_now"
        case forecastPoints = "forecast_points"
    }
}

struct SimulatorQuarantineItem: Codable, Identifiable, Equatable {
    let id: Int
    let sourceId: String
    let timestamp: String?
    let energyKwh: Double?
    let reasons: [String]
    let alertId: Int?
    let receivedAt: String?

    enum CodingKeys: String, CodingKey {
        case id, timestamp, reasons
        case sourceId = "source_id"
        case energyKwh = "energy_kwh"
        case alertId = "alert_id"
        case receivedAt = "received_at"
    }
}

// MARK: - Team 2 planning

struct InfrastructureProfile: Codable, Identifiable, Hashable {
    struct Field: Codable, Hashable {
        let status: String
        let detail: String?
    }

    let profileId: String
    let displayName: String
    let infrastructureEvidenceType: String
    let evidenceScope: String?
    let currentChargers: Int?
    let chargerRatedKw: Double?
    let availabilityFactor: Double?
    let maxAdditionalChargers: Int?
    let feederLimitKw: Double?
    let fields: [String: Field]?

    var id: String { profileId }

    enum CodingKeys: String, CodingKey {
        case fields
        case profileId = "profile_id"
        case displayName = "display_name"
        case infrastructureEvidenceType = "infrastructure_evidence_type"
        case evidenceScope = "evidence_scope"
        case currentChargers = "current_chargers"
        case chargerRatedKw = "charger_rated_kw"
        case availabilityFactor = "availability_factor"
        case maxAdditionalChargers = "max_additional_chargers"
        case feederLimitKw = "feeder_limit_kw"
    }
}

struct PlanningProfiles: Codable {
    struct WeightSet: Codable {
        let weights: [Double]
        let classification: String
        let note: String
    }

    let profiles: [InfrastructureProfile]
    let scenarioWeightSets: [String: WeightSet]
    let scenarioBases: [String: String]
    let methods: [String]
    let note: String

    enum CodingKeys: String, CodingKey {
        case profiles, methods, note
        case scenarioWeightSets = "scenario_weight_sets"
        case scenarioBases = "scenario_bases"
    }
}

struct PlanningMethodResult: Codable, Equatable {
    let selectedTotalChargers: Int
    let selectedAddedChargers: Int
    let objective: Double
    let capitalCost: Double
    let expectedRecourse: Double
    let expectedShortfallKwh: Double
    let cvarRecourse: Double
    let shortfallEventProbability: Double
    let scenariosKwh: [Double]
    let scenarioWeights: [Double]

    enum CodingKeys: String, CodingKey {
        case objective
        case selectedTotalChargers = "selected_total_chargers"
        case selectedAddedChargers = "selected_added_chargers"
        case capitalCost = "capital_cost"
        case expectedRecourse = "expected_recourse"
        case expectedShortfallKwh = "expected_shortfall_kwh"
        case cvarRecourse = "cvar_recourse"
        case shortfallEventProbability = "shortfall_event_probability"
        case scenariosKwh = "scenarios_kwh"
        case scenarioWeights = "scenario_weights"
    }
}

struct PlanningCandidate: Codable, Equatable, Identifiable {
    let totalChargers: Int
    let addedChargers: Int
    let nameplateKw: Double
    let feasible: Bool
    let infeasibleReason: String?
    let hourlyCapacityKwh: Double
    let capitalCost: Double
    let expectedRecourse: Double
    let cvarRecourse: Double
    let expectedShortfallKwh: Double
    let shortfallEventProbability: Double
    let objectiveExpected: Double
    let objectiveCvar: Double

    var id: Int { totalChargers }

    enum CodingKeys: String, CodingKey {
        case feasible
        case totalChargers = "total_chargers"
        case addedChargers = "added_chargers"
        case nameplateKw = "nameplate_kw"
        case infeasibleReason = "infeasible_reason"
        case hourlyCapacityKwh = "hourly_capacity_kwh"
        case capitalCost = "capital_cost"
        case expectedRecourse = "expected_recourse"
        case cvarRecourse = "cvar_recourse"
        case expectedShortfallKwh = "expected_shortfall_kwh"
        case shortfallEventProbability = "shortfall_event_probability"
        case objectiveExpected = "objective_expected"
        case objectiveCvar = "objective_cvar"
    }
}

struct ParameterEntry: Codable, Equatable, Identifiable {
    let parameter: String
    let value: JSONValue?
    let unit: String
    let classification: String
    let source: String?
    var id: String { parameter }

    static func == (lhs: ParameterEntry, rhs: ParameterEntry) -> Bool {
        lhs.parameter == rhs.parameter && lhs.classification == rhs.classification && lhs.unit == rhs.unit
            && lhs.value?.description == rhs.value?.description
    }
}

struct DecisionRun: Codable, Identifiable, Equatable {
    let decisionRunId: String
    let planningScenarioId: String
    let createdAt: String?
    let datasetId: String
    let dataMode: String
    let siteOrZone: String
    let historyDays: Int?
    let taskOrHorizon: String
    let targetKind: String
    let trustAction: String
    let selectedForecastSource: String?
    let forecastReference: [String: JSONValue]?
    let infrastructureProfileId: String
    let infrastructureEvidenceType: String
    let parameterRegistry: [ParameterEntry]
    let optimizerMethod: String
    let methodResults: [String: PlanningMethodResult?]
    let candidateActions: [PlanningCandidate]
    let status: String
    let infrastructureAction: String
    let actionRuleId: String
    let actionReason: String
    let resultLabel: String
    let objectiveValue: Double?
    let expectedShortfallKwh: Double?
    let tailMetric: Double?
    let warnings: [String]
    let inputChecksum: String
    let appVersion: String

    var id: String { decisionRunId }

    static func == (lhs: DecisionRun, rhs: DecisionRun) -> Bool { lhs.decisionRunId == rhs.decisionRunId }

    /// True only if this run was created for exactly this UrbanEV selection.
    func matchesUrbanEV(zone: String, history: Int, task: String, origin: String?) -> Bool {
        guard datasetId == "URBANEV", let reference = forecastReference, let origin else { return false }
        return reference["zone"]?.stringValue == zone
            && reference["history_days"]?.doubleValue.map { Int($0) } == history
            && reference["task"]?.stringValue == task
            && reference["origin_source_clock"]?.stringValue == origin
    }

    var simulatorTarget: String? { forecastReference?["target_hour_end"]?.stringValue }

    func result(_ method: String) -> PlanningMethodResult? {
        guard let value = methodResults[method] else { return nil }
        return value
    }

    enum CodingKeys: String, CodingKey {
        case status, warnings
        case decisionRunId = "decision_run_id"
        case planningScenarioId = "planning_scenario_id"
        case createdAt = "created_at"
        case datasetId = "dataset_id"
        case dataMode = "data_mode"
        case siteOrZone = "site_or_zone"
        case historyDays = "history_days"
        case taskOrHorizon = "task_or_horizon"
        case targetKind = "target_kind"
        case trustAction = "trust_action"
        case selectedForecastSource = "selected_forecast_source"
        case forecastReference = "forecast_reference"
        case infrastructureProfileId = "infrastructure_profile_id"
        case infrastructureEvidenceType = "infrastructure_evidence_type"
        case parameterRegistry = "parameter_registry"
        case optimizerMethod = "optimizer_method"
        case methodResults = "method_results"
        case candidateActions = "candidate_actions"
        case infrastructureAction = "infrastructure_action"
        case actionRuleId = "action_rule_id"
        case actionReason = "action_reason"
        case resultLabel = "result_label"
        case objectiveValue = "objective_value"
        case expectedShortfallKwh = "expected_shortfall_kwh"
        case tailMetric = "tail_metric"
        case inputChecksum = "input_checksum"
        case appVersion = "app_version"
    }
}

struct RealizedOutcome: Codable, Equatable {
    let status: String
    let reason: String?
    let observedKwh: Double?
    let chosenTotalChargers: Int?
    let realizedLoss: Double?
    let realizedShortfallKwh: Double?
    let oracleTotalChargers: Int?
    let oracleLoss: Double?
    let regret: Double?
    let note: String?
    let label: String?

    enum CodingKeys: String, CodingKey {
        case status, reason, regret, note, label
        case observedKwh = "observed_kwh"
        case chosenTotalChargers = "chosen_total_chargers"
        case realizedLoss = "realized_loss"
        case realizedShortfallKwh = "realized_shortfall_kwh"
        case oracleTotalChargers = "oracle_total_chargers"
        case oracleLoss = "oracle_loss"
    }
}

struct PlanningRunRequest: Encodable {
    struct UrbanEvRef: Encodable {
        let zone: String
        let historyDays: Int
        let task: String
        let origin: String

        enum CodingKeys: String, CodingKey {
            case zone, task, origin
            case historyDays = "history_days"
        }
    }

    struct SimulatorRef: Encodable {
        let horizonHours: Int

        enum CodingKeys: String, CodingKey {
            case horizonHours = "horizon_hours"
        }
    }

    struct CustomProfile: Encodable {
        let displayName: String
        let currentChargers: Int
        let chargerRatedKw: Double
        let availabilityFactor: Double
        let maxAdditionalChargers: Int
        let feederLimitKw: Double?

        enum CodingKeys: String, CodingKey {
            case displayName = "display_name"
            case currentChargers = "current_chargers"
            case chargerRatedKw = "charger_rated_kw"
            case availabilityFactor = "availability_factor"
            case maxAdditionalChargers = "max_additional_chargers"
            case feederLimitKw = "feeder_limit_kw"
        }
    }

    let datasetId: String
    var urbanev: UrbanEvRef? = nil
    var simulator: SimulatorRef? = nil
    var infrastructureProfileId: String? = nil
    var customProfile: CustomProfile? = nil
    let costBasis: String = "NORMALIZED"
    let capitalCostPerAddedCharger: Double
    let unservedPenaltyPerKwh: Double
    let shortfallEventPenalty: Double
    let cvarAlpha: Double
    let riskWeight: Double
    let scenarioBasis: String
    let scenarioWeights: String
    let monitorWidthRatioThreshold: Double
    let optimizerMethod: String

    enum CodingKeys: String, CodingKey {
        case urbanev, simulator
        case datasetId = "dataset_id"
        case infrastructureProfileId = "infrastructure_profile_id"
        case customProfile = "custom_profile"
        case costBasis = "cost_basis"
        case capitalCostPerAddedCharger = "capital_cost_per_added_charger"
        case unservedPenaltyPerKwh = "unserved_penalty_per_kwh"
        case shortfallEventPenalty = "shortfall_event_penalty"
        case cvarAlpha = "cvar_alpha"
        case riskWeight = "risk_weight"
        case scenarioBasis = "scenario_basis"
        case scenarioWeights = "scenario_weights"
        case monitorWidthRatioThreshold = "monitor_width_ratio_threshold"
        case optimizerMethod = "optimizer_method"
    }
}

// MARK: - Alerts

struct SystemAlert: Codable, Identifiable, Equatable {
    let key: String
    let category: String
    let severity: String
    let title: String
    let detail: String
    let dataset: String
    let timestamp: String?
    let status: String
    var id: String { key }
}

struct SystemAlerts: Codable, Equatable {
    let generatedAt: String
    let alerts: [SystemAlert]
    let categories: [String]

    enum CodingKeys: String, CodingKey {
        case alerts, categories
        case generatedAt = "generated_at"
    }
}

// MARK: - Load state (never shows a fake zero)

enum LoadState<Value> {
    case idle
    case loading
    case loaded(Value)
    case failed(String)

    var value: Value? {
        if case .loaded(let value) = self { return value }
        return nil
    }

    var errorMessage: String? {
        if case .failed(let message) = self { return message }
        return nil
    }

    var isLoading: Bool {
        if case .loading = self { return true }
        return false
    }
}


// MARK: - KU infrastructure evidence

struct KUInfrastructureResponse: Codable {
    struct Profile: Codable {
        struct Field: Codable {
            let status: String
            let detail: String?
        }

        let profileId: String
        let displayName: String
        let infrastructureEvidenceType: String
        let evidenceScope: String?
        let source: String?
        let fields: [String: Field]?
        let planningStatus: String?
        let planningNote: String?

        enum CodingKeys: String, CodingKey {
            case source, fields
            case profileId = "profile_id"
            case displayName = "display_name"
            case infrastructureEvidenceType = "infrastructure_evidence_type"
            case evidenceScope = "evidence_scope"
            case planningStatus = "planning_status"
            case planningNote = "planning_note"
        }
    }

    struct Summary: Codable {
        let listedUnits: Int
        let meteredUnits: Int
        let sumOfListedKw: Double
        let sumNote: String

        enum CodingKeys: String, CodingKey {
            case listedUnits = "listed_units"
            case meteredUnits = "metered_units"
            case sumOfListedKw = "sum_of_listed_kw"
            case sumNote = "sum_note"
        }
    }

    let tenant: String
    let profile: Profile?
    let summary: Summary?
}
