import Foundation

struct SyntheticCharger: Identifiable, Hashable, Decodable {
    var id: String { deviceId }
    let deviceId: String
    let siteId: String
    let locationName: String
    let ratedPowerKw: Double
    let usagePattern: String
    let baselineSessionsPerDay: Double
    let annualGrowthAssumption: Double
    let typicalPeakHour: Double
    let weekendMultiplier: Double
    let typicalSessionEnergyKwh: Double
}

struct SyntheticPortfolioMonth: Identifiable, Decodable {
    var id: String { "\(month)-\(phase)" }
    let month: String
    let phase: String
    let actualKwh: Double
    let historicalKwh: Double?
    let futureSimulatedKwh: Double?
    let p10Kwh: Double?
    let p50Kwh: Double?
    let p90Kwh: Double?
    let sessions: Int

    var date: Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.date(from: month)
    }
}

struct SyntheticForecastRecord: Identifiable, Decodable {
    var id: String { "\(deviceId)-\(forecastMonth)" }
    let generatedAt: String
    let forecastMonth: String
    let horizonMonths: Int
    let deviceId: String
    let siteId: String
    let locationName: String
    let p10Kwh: Double
    let p50Kwh: Double
    let p90Kwh: Double
    let simulatedActualKwh: Double
    let expectedSessions: Int
    let modelName: String
    let transferDecision: String
    let infrastructureDecision: String

    var date: Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM"
        return f.date(from: forecastMonth)
    }
}

struct SyntheticReplayRow: Identifiable, Decodable {
    var id: String { sessionId }
    let deviceId: String
    let siteId: String
    let timestamp: String
    let sequenceId: Int
    let energyKwh: Double
    let powerKw: Double
    let voltageV: Double
    let currentA: Double
    let sessionId: String
}

/// Legacy Gridora demonstration dataset (SIMULATED). v18.1 moved the ~1,300
/// records out of a 17,700-line Swift array literal — which can exhaust the
/// Swift type checker — into the bundled resource `SyntheticDataset.json`.
/// If the resource is missing every list is empty and the screen says so.
enum SyntheticDataset {
    private struct Payload: Decodable {
        var chargers: [SyntheticCharger] = []
        var portfolio: [SyntheticPortfolioMonth] = []
        var forecasts: [SyntheticForecastRecord] = []
        var replay: [SyntheticReplayRow] = []
    }

    private static let payload: Payload = {
        guard let url = Bundle.main.url(forResource: "SyntheticDataset", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let decoded = try? JSONDecoder().decode(Payload.self, from: data) else {
            return Payload()
        }
        return decoded
    }()

    static var chargers: [SyntheticCharger] { payload.chargers }
    static var portfolio: [SyntheticPortfolioMonth] { payload.portfolio }
    static var forecasts: [SyntheticForecastRecord] { payload.forecasts }
    static var replay: [SyntheticReplayRow] { payload.replay }
    static var isLoaded: Bool { !payload.chargers.isEmpty }
}
