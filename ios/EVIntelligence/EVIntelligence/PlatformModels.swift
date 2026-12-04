import Foundation

// v21.0 — models for the unified platform API (/api/v1/platform/*), identical for all five workspaces.
//
// Foundation-only (decoded by tests/ios_swift_decode on Linux too). Core screens use typed models decoded with
// `PlatformDecoder.decoder` (snake_case → camelCase). Detail sections that differ between workspaces (Insights,
// Infrastructure, Finance, Sustainability, data-source details) are kept as an ORDER-PRESERVING `PlatJSON`, so the
// app shows exactly what the server returned — nothing is filled in or invented on the device.

enum PlatformDecoder {
    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()
}

// MARK: - Order-preserving JSON

/// A JSON value whose objects keep the server's key order (JSONSerialization / Codable do not guarantee it).
indirect enum PlatJSON: Equatable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([PlatJSON])
    case object([(String, PlatJSON)])

    static func == (a: PlatJSON, b: PlatJSON) -> Bool {
        switch (a, b) {
        case (.null, .null): return true
        case let (.bool(x), .bool(y)): return x == y
        case let (.number(x), .number(y)): return x == y
        case let (.string(x), .string(y)): return x == y
        case let (.array(x), .array(y)): return x == y
        case let (.object(x), .object(y)):
            return x.count == y.count && zip(x, y).allSatisfy { $0.0 == $1.0 && $0.1 == $1.1 }
        default: return false
        }
    }

    subscript(key: String) -> PlatJSON? {
        if case .object(let pairs) = self { return pairs.first(where: { $0.0 == key })?.1 }
        return nil
    }

    var string: String? { if case .string(let s) = self { return s }; return nil }
    var double: Double? { if case .number(let n) = self { return n }; return nil }
    var bool: Bool? { if case .bool(let b) = self { return b }; return nil }
    var array: [PlatJSON]? { if case .array(let a) = self { return a }; return nil }
    var pairs: [(String, PlatJSON)]? { if case .object(let p) = self { return p }; return nil }
    var isNull: Bool { if case .null = self { return true }; return false }
    var isScalar: Bool {
        switch self { case .null, .bool, .number, .string: return true; default: return false }
    }

    /// Short display text for a scalar (numbers keep up to 2 decimals; integers without decimals).
    var displayText: String {
        switch self {
        case .null: return "—"
        case .bool(let b): return b ? "Yes" : "No"
        case .number(let n): return PlatJSON.format(n)
        case .string(let s): return s
        case .array(let a): return "\(a.count) items"
        case .object(let p): return "\(p.count) fields"
        }
    }

    /// For the generic JSON panels: a backend timestamp reads as a date ("31 Dec 2021, 23:40") instead of
    /// "2021-12-31T23:40:47", and an instant with an offset ("…T19:17:30.762314+04:00") is shown in the device's zone.
    var jsonText: String {
        if case .string(let s) = self, s.count == 10, s.dropFirst(4).first == "-", s.dropFirst(7).first == "-", PlatDate.parse(s) != nil {
            return PlatDate.text(s, style: "d MMM yyyy")                     // "2022-01-01" → "1 Jan 2022"
        }
        guard case .string(let s) = self, s.count >= 16, s.dropFirst(10).first == "T", PlatDate.parse(s) != nil else { return displayText }
        let tail = s.dropFirst(19)
        return tail.contains("+") || tail.contains("-") || s.hasSuffix("Z") ? PlatDate.local(s) : PlatDate.text(s, style: "d MMM yyyy, HH:mm")
    }

    /// Money always has two decimals, so amounts in one column line up: "¥13.00" beside "¥13.88" (it read "¥13"), and
    /// "¥107.40" beside "¥78.01" (it read "¥107.4"). A value that rounds to zero is "0.00", never "-0.00".
    static func formatMoney(_ n: Double) -> String { formatFixed(n, digits: 2) }

    /// A fixed number of decimals, for table columns: "20.90" beside "36.97", never "20.9" beside "36.97" or "0".
    static func formatFixed(_ n: Double, digits: Int) -> String {
        if n.isNaN || n.isInfinite { return "—" }
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        f.minimumFractionDigits = digits
        f.maximumFractionDigits = digits
        let s = f.string(from: NSNumber(value: n)) ?? String(format: "%.\(digits)f", n)
        return s.hasPrefix("-") && s.dropFirst().allSatisfy({ "0.,".contains($0) }) ? String(s.dropFirst()) : s
    }

    static func format(_ n: Double) -> String {
        if n.isNaN || n.isInfinite { return "—" }
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        if n.rounded() == n && abs(n) < 1e15 {
            f.maximumFractionDigits = 0
        } else {
            f.maximumFractionDigits = abs(n) >= 100 ? 1 : (abs(n) >= 1 ? 2 : 4)
        }
        let s = f.string(from: NSNumber(value: n)) ?? String(n)
        // A value that rounds to zero is "0", never "-0" (e.g. revenue minus cost = -0.001 showed as "¥-0").
        return s.hasPrefix("-") && s.dropFirst().allSatisfy({ "0.,".contains($0) }) ? String(s.dropFirst()) : s
    }

    /// A price per kWh keeps up to 4 decimals at any size, as in the imported schedule. format() cut prices of 1 or more
    /// to 2 decimals, so the 19:00–21:00 rate 1.2064 read "¥1.21/kWh" in a table where 0.3784 kept all four.
    static func formatRate(_ n: Double) -> String {
        if n.isNaN || n.isInfinite { return "—" }
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        f.minimumFractionDigits = 2          // "¥0.00/kWh" beside "¥0.761/kWh", not "¥0/kWh"
        f.maximumFractionDigits = 4
        let s = f.string(from: NSNumber(value: n)) ?? String(n)
        return s.hasPrefix("-") && s.dropFirst().allSatisfy({ "0.,".contains($0) }) ? String(s.dropFirst()) : s
    }

    /// "occupancy_last_90_days" → "Occupancy last 90 days"; "p10" stays "P10"; "kwh" → "kWh".
    static func humanize(_ key: String) -> String {
        let words = key.split(separator: "_").map(String.init)
        guard !words.isEmpty else { return key }
        let fixed: [String: String] = ["kwh": "kWh", "kw": "kW", "co2e": "CO₂e", "co2": "CO₂", "cny": "CNY", "aed": "AED",
                                       "usd": "USD", "id": "ID", "ids": "IDs", "doi": "DOI", "sha256": "SHA-256", "ku": "KU", "p10": "P10",
                                       "p50": "P50", "p90": "P90", "p99": "P99", "kg": "kg", "tou": "TOU", "acn": "ACN"]
        let mapped = words.enumerated().map { i, w -> String in
            if let f = fixed[w.lowercased()] { return f }
            if w == w.uppercased() && w.count > 1 { return w }         // already an acronym / code
            return i == 0 ? w.prefix(1).uppercased() + w.dropFirst() : w
        }
        return mapped.joined(separator: " ")
    }

    // MARK: parser

    static func parse(_ data: Data) throws -> PlatJSON {
        var p = Parser(bytes: [UInt8](data))
        p.skipSpace()
        let v = try p.value()
        p.skipSpace()
        guard p.i == p.bytes.count else { throw ParseError.trailing(p.i) }
        return v
    }

    enum ParseError: Error { case unexpected(Int), trailing(Int), badNumber(Int), badString(Int) }

    private struct Parser {
        let bytes: [UInt8]
        var i = 0

        init(bytes: [UInt8]) { self.bytes = bytes }

        mutating func skipSpace() {
            while i < bytes.count, [0x20, 0x09, 0x0A, 0x0D].contains(bytes[i]) { i += 1 }
        }

        mutating func expect(_ word: String) throws {
            let w = Array(word.utf8)
            guard i + w.count <= bytes.count, Array(bytes[i..<(i + w.count)]) == w else { throw ParseError.unexpected(i) }
            i += w.count
        }

        mutating func value() throws -> PlatJSON {
            guard i < bytes.count else { throw ParseError.unexpected(i) }
            switch bytes[i] {
            case UInt8(ascii: "{"): return try object()
            case UInt8(ascii: "["): return try arrayValue()
            case UInt8(ascii: "\""): return .string(try stringValue())
            case UInt8(ascii: "t"): try expect("true"); return .bool(true)
            case UInt8(ascii: "f"): try expect("false"); return .bool(false)
            case UInt8(ascii: "n"): try expect("null"); return .null
            default: return try number()
            }
        }

        mutating func object() throws -> PlatJSON {
            i += 1
            var out: [(String, PlatJSON)] = []
            skipSpace()
            if i < bytes.count, bytes[i] == UInt8(ascii: "}") { i += 1; return .object(out) }
            while true {
                skipSpace()
                let k = try stringValue()
                skipSpace()
                guard i < bytes.count, bytes[i] == UInt8(ascii: ":") else { throw ParseError.unexpected(i) }
                i += 1
                skipSpace()
                out.append((k, try value()))
                skipSpace()
                guard i < bytes.count else { throw ParseError.unexpected(i) }
                if bytes[i] == UInt8(ascii: ",") { i += 1; continue }
                if bytes[i] == UInt8(ascii: "}") { i += 1; return .object(out) }
                throw ParseError.unexpected(i)
            }
        }

        mutating func arrayValue() throws -> PlatJSON {
            i += 1
            var out: [PlatJSON] = []
            skipSpace()
            if i < bytes.count, bytes[i] == UInt8(ascii: "]") { i += 1; return .array(out) }
            while true {
                skipSpace()
                out.append(try value())
                skipSpace()
                guard i < bytes.count else { throw ParseError.unexpected(i) }
                if bytes[i] == UInt8(ascii: ",") { i += 1; continue }
                if bytes[i] == UInt8(ascii: "]") { i += 1; return .array(out) }
                throw ParseError.unexpected(i)
            }
        }

        mutating func stringValue() throws -> String {
            guard i < bytes.count, bytes[i] == UInt8(ascii: "\"") else { throw ParseError.badString(i) }
            let start = i
            i += 1
            var escaped = false
            while i < bytes.count {
                let b = bytes[i]
                if escaped { escaped = false } else if b == UInt8(ascii: "\\") { escaped = true } else if b == UInt8(ascii: "\"") { break }
                i += 1
            }
            guard i < bytes.count else { throw ParseError.badString(start) }
            i += 1
            // Let Foundation decode escapes / unicode for the quoted literal.
            let literal = Data(bytes[start..<i])
            guard let s = try? JSONDecoder().decode(String.self, from: literal) else { throw ParseError.badString(start) }
            return s
        }

        mutating func number() throws -> PlatJSON {
            let start = i
            while i < bytes.count, "+-0123456789.eE".utf8.contains(bytes[i]) { i += 1 }
            guard i > start, let s = String(bytes: bytes[start..<i], encoding: .utf8), let d = Double(s) else {
                throw ParseError.badNumber(start)
            }
            return .number(d)
        }
    }
}

extension PlatJSON: Decodable {
    /// Codable fallback (key order then follows the decoder). Prefer `PlatJSON.parse(_:)` for display.
    init(from decoder: Decoder) throws {
        if let c = try? decoder.singleValueContainer() {
            if c.decodeNil() { self = .null; return }
            if let b = try? c.decode(Bool.self) { self = .bool(b); return }
            if let n = try? c.decode(Double.self) { self = .number(n); return }
            if let s = try? c.decode(String.self) { self = .string(s); return }
            if let a = try? c.decode([PlatJSON].self) { self = .array(a); return }
        }
        let k = try decoder.container(keyedBy: AnyKey.self)
        self = .object(try k.allKeys.sorted { $0.stringValue < $1.stringValue }.map { ($0.stringValue, try k.decode(PlatJSON.self, forKey: $0)) })
    }

    struct AnyKey: CodingKey {
        var stringValue: String
        var intValue: Int?
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { self.stringValue = String(intValue); self.intValue = intValue }
    }
}

// MARK: - Modes and labels

enum PlatMode: String, CaseIterable, Identifiable, Hashable {
    /// v21.1: Virtual Operations is the default view after sign-in (starts / resumes automatically on the server).
    case operations, historical, replay, simulation, securityTest = "security_test"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .operations: return "Virtual Operations"
        case .historical: return "Historical Data"
        case .replay: return "Historical Replay"
        case .simulation: return "What-If Scenarios"
        case .securityTest: return "Security Test Lab"
        }
    }

    var short: String {
        switch self {
        case .operations: return "Operations"
        case .historical: return "Historical"
        case .replay: return "Replay"
        case .simulation: return "What-if"
        case .securityTest: return "Security test"
        }
    }

    var symbol: String {
        switch self {
        case .operations: return "bolt.circle"
        case .historical: return "clock.arrow.circlepath"
        case .replay: return "play.circle"
        case .simulation: return "wand.and.stars"
        case .securityTest: return "testtube.2"
        }
    }

    /// API modes accepted by data endpoints other than /home and /decisions.
    var dataMode: String {
        switch self {
        case .replay: return "replay"
        case .operations: return "operations"
        default: return "historical"
        }
    }
}

/// Evidence labels used by the server ("HISTORICAL ACTUAL", "FORECAST", "SIMULATED", …).
enum PlatLabelTone {
    static func tone(_ label: String?) -> PlatTone {
        let l = (label ?? "").uppercased()
        if l.contains("SECURITY TEST") || l.contains("TEST") { return .test }
        if l.contains("SIMULATED") || l.contains("SCENARIO") { return .simulated }
        if l.contains("REPLAY") { return .replay }
        if l.contains("FORECAST") { return .forecast }
        if l.contains("ESTIMATED") || l.contains("DERIVED") { return .derived }
        if l.contains("HISTORICAL") || l.contains("RECORDED") || l.contains("MEASURED") || l.contains("ACTUAL") { return .actual }
        return .neutral
    }
}

enum PlatTone { case actual, derived, forecast, replay, simulated, test, neutral }

// MARK: - Workspace and data source

struct PlatCard: Decodable, Hashable {
    let code: String
    let displayName: String
    let flag: String?
    let country: String?
    let coverage: String?
    let cardLabel: String?
    let sourceDescription: String?
    let classification: String?
}

struct PlatPeriodRange: Decodable, Hashable {
    let from: String?
    let to: String?
}

struct PlatDataSource: Decodable {
    let workspace: String
    let displayName: String
    let flag: String?
    let country: String?
    let coverage: String?
    let classification: String?
    let granularity: String?
    let currency: String?
    let sourceDescription: String?
    let limitations: [String]?
    let indicator: String?
    let observationPeriod: PlatPeriodRange?
    let latestObservation: String?
    let datasetName: String?
    let publisher: String?
    let citationDoi: String?
    let dataDoi: String?
    let originEvidence: String?
    let timeZoneNote: String?
    let chargingPosts: Int?
    let postIds: [Int]?
    let records: Int?
    let scope: String?
    let campus: String?
}

struct PlatWorkspace: Decodable {
    let workspace: String
    let card: PlatCard
    let kind: String
    let currency: String
    let modes: [String]
    let modules: [String]
    let dataSource: PlatDataSource
}

// MARK: - Executive Home

struct PlatKPI: Decodable, Identifiable {
    let key: String
    let label: String
    let value: Double?
    let unit: String?
    let basis: String?
    let evidence: String?
    let note: String?
    /// Fixed decimals when the backend asks for them (live tiles: "80.0 kWh", not "80 kWh" after "94.7 kWh").
    let digits: Int?
    var id: String { key }
}

struct PlatDecision: Decodable {
    let action: String
    let mode: String?
    let label: String?
    let title: String
    let what: String?
    let why: String?
    let `do`: String?
    let evidence: [String]?
    let safeguards: String?
    let recommendations: [PlatRecommendation]?
}

struct PlatRecommendation: Decodable, Hashable {
    let kind: String
    let title: String
    let detail: String
}

struct PlatPoint: Decodable, Hashable {
    let periodStart: String
    let value: Double?
}

struct PlatForecastPoint: Decodable, Hashable {
    let target: String
    let horizon: Int
    let p50: Double?
    let p10: Double?
    let p90: Double?
    let baseline: Double?
    let label: String?
    let interval: String?
    let origin: String?
}

struct PlatChart: Decodable {
    let period: String?
    let unit: String?
    let actual: [PlatPoint]?
    let actualLabel: String?
    let forecast: [PlatForecastPoint]?
    let forecastLabel: String?
    let simulated: [PlatPoint]?
    let simulatedLabel: String?
    let note: String?
}

struct PlatAlert: Decodable, Identifiable, Hashable {
    let severity: String
    let category: String
    let title: String
    let detail: String?
    let label: String?
    let whyItMatters: String?
    let suggestedAction: String?
    var id: String { category + "|" + title }
}

struct PlatChange: Decodable, Identifiable, Hashable {
    let at: String
    let kind: String
    let summary: String
    var id: String { at + kind + summary }
}

struct PlatSinceVisit: Decodable {
    let previousVisitAt: String?
    let firstVisit: Bool
    let changes: [PlatChange]
}

struct PlatHome: Decodable {
    let workspace: String
    let mode: String
    let modeLabel: String
    let modeText: String
    let sourceIndicator: String?
    let dataSource: PlatDataSource
    let generatedAt: String?
    let asOf: String?
    let asOfLabel: String?
    let kpis: [PlatKPI]
    let summary: [String]
    let decision: PlatDecision
    let chart: PlatChart?
    let simulationRun: Int?
    let alerts: [PlatAlert]
    let sinceLastVisit: PlatSinceVisit?
    /// v21.1: compact Active Sessions preview (Virtual Operations only).
    let operations: PlatOpsPreview?
    /// v21.5: the most important recommendations (same ids as Decisions) and the investment decision status.
    let recommendations: [PlatRec]?
    let investment: PlatInvestmentBrief?
}

struct PlatAlerts: Decodable {
    let workspace: String
    let mode: String
    let asOfLabel: String?
    let alerts: [PlatAlert]
}

// MARK: - Forecasting

struct PlatHistoryPoint: Decodable, Hashable {
    let periodStart: String
    let value: Double?
    let label: String?
}

struct PlatMetric: Decodable, Hashable {
    let horizon: Int
    let origins: Int?
    let mae: Double?
    let maeBaseline: Double?
    let skillVsBaseline: Double?
    let wape: Double?
    let bias: Double?
    let p10P90Coverage: Double?
    let intervalOrigins: Int?
}

struct PlatEvaluation: Decodable {
    let available: Bool
    let model: String?
    let baseline: String?
    let evaluationWindow: PlatPeriodRange?
    let metrics: [PlatMetric]?
    let method: String?
    let reason: String?
}

struct PlatForecastInput: Decodable {
    let through: String?
    let periods: Int?
    let sha256: String?
}

struct PlatForecastView: Decodable {
    let workspace: String
    let mode: String
    let asOfLabel: String?
    let measure: String
    let period: String
    let model: String?
    let baseline: String?
    let forecastOrigin: String?
    let targetRule: String?
    let history: [PlatHistoryPoint]
    let forecasts: [PlatForecastPoint]
    let input: PlatForecastInput?
    let evaluation: PlatEvaluation?
    let explanation: [String]?
    let neverStitched: String?
    let available: Bool?
    let reason: String?
    let mlChallenger: PlatMLChallenger?
}

// MARK: - ML challenger (recorded daily series, Mall / Bus Station / Government Agency)

struct PlatMLGroup: Decodable, Identifiable, Hashable {
    let key: String
    let label: String
    let contribution: Double
    var id: String { key }
}

/// Grouped Shapley values of one ML forecast (they add up to model P50 − average P50).
struct PlatMLExplanation: Decodable, Hashable {
    let available: Bool
    let averageP50: Double?
    let modelP50: Double?
    let groups: [PlatMLGroup]?
    let backgroundDays: Int?
    let method: String?
    let interpretation: String?
}

struct PlatMLForecast: Decodable, Identifiable, Hashable {
    let horizon: Int
    let target: String
    let p50: Double
    let p10: Double?
    let p90: Double?
    let ruleP50: Double?
    let trainingDays: Int?
    let explanation: PlatMLExplanation?
    var id: Int { horizon }
}

/// ML vs the operational rule on the identical backtest days.
struct PlatMLComparison: Decodable, Identifiable, Hashable {
    let horizon: Int
    let origins: Int
    let maeMl: Double?
    let maeRule: Double?
    let improvementVsRule: Double?
    let mlMoreAccurate: Bool?
    let verdict: String?
    var id: Int { horizon }
}

struct PlatMLChallenger: Decodable {
    let available: Bool
    let model: String?
    let label: String?
    let reason: String?
    let forecasts: [PlatMLForecast]?
    let comparison: [PlatMLComparison]?
    let winMargin: Double?
    let method: String?
    let statusNote: String?
}

// MARK: - Tariffs

struct PlatTariff: Decodable, Identifiable, Hashable {
    let id: Int
    let workspace: String
    let version: Int
    let name: String
    let mode: String
    let currency: String
    let effectiveFrom: String?
    let effectiveTo: String?
    let status: String
    let notes: String?
    let createdAt: String?
    let activatedAt: String?
    let description: String?
    // v21.5
    let activatedVirtualAt: String?
    let isDefault: Bool?
    let effectiveText: String?
    let isReferenceAdopted: Bool?
}

struct PlatTariffList: Decodable {
    let workspace: String
    let currency: String
    let active: PlatTariff?
    let versions: [PlatTariff]
    let modes: [String]
    let importedTouAvailable: Bool?
    let note: String?
    // v21.5 — prefilled editor, reference schedule, scheduled versions
    let currencySymbol: String?
    let scheduled: [PlatTariff]?
    let reference: PlatTariffReference?
    let editor: PlatTariffForm?
    let virtualNow: String?
    let rules: [String]?
}

/// One price period exactly as the editor shows it.
struct PlatFormPeriod: Decodable, Hashable {
    let start: String
    let end: String
    let price: Double
    let free: Bool?
}

/// v21.5 — the stored tariff written out as editor field values (nothing hidden behind a button).
struct PlatTariffForm: Decodable {
    let mode: String
    let scheduleType: String
    let serviceFeePerKwh: Double?
    let effectiveFrom: String?
    let periods: [PlatFormPeriod]
    let weekday: [PlatFormPeriod]?
    let weekend: [PlatFormPeriod]?
    let days: [String: PlatJSON]?
    let specialDates: [PlatFormSpecialDate]?
}

struct PlatFormSpecialDate: Decodable, Hashable {
    let date: String
    let label: String?
    let free: Bool
    let price: Double?
}

/// The imported Time-of-use_Price.csv schedule (reference data, never edited).
struct PlatTariffReference: Decodable {
    let sourceFile: String
    let currency: String
    let unit: String
    let periods: [PlatReferencePeriod]
    let label: String?
    let note: String?
    let adoptedNote: String?
}

struct PlatReferencePeriod: Decodable, Hashable {
    let start: String
    let end: String
    let price: Double
    let sourcePeriod: String?
}

/// Finance › Electricity cost (purchasing cost — separate from customer prices).
struct PlatCostEditor: Decodable {
    let workspace: String
    let currency: String
    let currencySymbol: String?
    let mode: String
    let basis: String
    let flat: Double?
    let periods: [PlatFormPeriod]
    let source: String?
    let note: String?
    let referenceAvailable: Bool
    let modes: [String]
}

// MARK: - v21.5 decision support (contextual + Decisions hub — same ids and evidence)

struct PlatRecLink: Decodable, Hashable {
    let module: String
    let title: String
}

struct PlatRec: Decodable, Identifiable, Hashable {
    let id: String
    let module: String
    let moduleTitle: String
    let priority: String
    let kind: String
    let title: String
    let why: String
    let action: String
    let evidence: [String]
    let basis: String
    let uncertainty: String
    let scope: String
    let links: [PlatRecLink]
    let status: String
    let statusAt: String?
    let statusNote: String?
}

struct PlatRecList: Decodable {
    let workspace: String
    let module: String?
    let recommendations: [PlatRec]
    let note: String?
    let safeguards: [String]?
}

struct PlatHubCharger: Decodable, Hashable, Identifiable {
    let chargerId: String
    let occupancyDay: Double?
    let sessionsWeek: Int
    let energyKwhWeek: Double?
    let revenueWeek: Double?
    let abnormalShareWeek: Double?
    let role: String
    var id: String { chargerId }
}

struct PlatHubTradeoff: Decodable, Hashable {
    let option: String
    let revenue: Double?
    let electricityCost: Double?
    let net: Double?
    let revenuePerKwh: Double?
    let sessions: Int
    let energyKwh: Double?
}

struct PlatHubHistory: Decodable, Hashable {
    let at: String?
    let kind: String
    let title: String
    let recId: String?
    let note: String?
}

struct PlatHubOps: Decodable {
    let action: String
    let title: String
    let what: String?
}

struct PlatHub: Decodable {
    let workspace: String
    let asOfLabel: String?
    let currency: String
    let counts: [String: Int]
    let recommendations: [PlatRec]
    let investment: PlatDecision
    let operations: PlatHubOps
    let chargers: [PlatHubCharger]
    let tradeoffs: [PlatHubTradeoff]
    let tradeoffNote: String?
    let risks: [String]
    let history: [PlatHubHistory]
    let safeguards: [String]
}

struct PlatInvestmentBrief: Decodable {
    let action: String
    let title: String
}

// MARK: - v21.5 virtual charger detail and session timeline

struct PlatTimelineSession: Decodable, Hashable, Identifiable {
    let sessionId: String
    let chargerId: String?
    let status: String
    let barStart: String
    let barEnd: String
    let energyKwh: Double?
    let charge: Double?
    let endedAbnormally: Bool?
    let endCause: String?
    let startAt: String?
    let expectedEndAt: String?
    var id: String { sessionId }
}

struct PlatTimelineMiss: Decodable, Hashable {
    let arrivalAt: String
    let preferredCharger: String?
}

struct PlatTimeline: Decodable {
    let workspace: String
    let from: String
    let to: String
    let hours: Int
    let chargers: [String]
    let currency: String
    let sessions: [PlatTimelineSession]
    let notServed: [PlatTimelineMiss]
    let note: String?
}

struct PlatChargerStats: Decodable {
    let sessions: Int
    let energyKwh: Double?
    let revenue: Double?
}

struct PlatChargerWeek: Decodable {
    let sessions: Int
    let energyKwh: Double?
    let revenue: Double?
    let medianDurationMinutes: Double?
    let abnormalShare: Double?
    let endCauses: [PlatCause]
}

struct PlatCause: Decodable, Hashable {
    let cause: String
    let sessions: Int
}

struct PlatOpsChargerDetail: Decodable {
    let workspace: String
    let chargerId: String
    let labelText: String
    let status: String
    let ratingKw: Double?
    let ratingNote: String?
    let clock: String
    let currency: String
    let session: PlatOpsSession?
    let availableSince: String?
    let occupancyDay: Double?
    let today: PlatChargerStats
    let last7Days: PlatChargerWeek
    let hourlyEnergyDay: [PlatOpsHourPoint]
    let forecast: [PlatOpsForecastPoint]
    let recentSessions: [PlatOpsSession]
    let recordedHistoryAvailable: Bool
    let note: String?
}

struct PlatHourlyPrices: Decodable, Hashable {
    let day: String
    let prices: [Double?]
}

struct PlatTariffPreview: Decodable {
    let valid: Bool
    let description: String?
    let hourlyPrices: [PlatHourlyPrices]?
}

// MARK: - Replay

struct PlatReplayPoint: Decodable, Hashable {
    let periodStart: String
    let energyKwh: Double?
    let sessions: Int?
    let label: String?
}

struct PlatReplay: Decodable {
    let workspace: String
    let label: String?
    let period: String?
    let sourcePeriod: PlatPeriodRange?
    let active: Bool
    let status: String?
    let replayId: Int?
    let clock: String?
    let start: String?
    let end: String?
    let progress: Double?
    let timeBasis: String?
    let series: [PlatReplayPoint]?
    let latestForecast: [PlatForecastPoint]?
    let note: String?
}

// MARK: - Simulation and scenarios

struct PlatSimRunRow: Decodable, Identifiable, Hashable {
    let runId: Int
    let kind: String
    let createdAt: String?
    let energyKwh: Double?
    let label: String
    var id: Int { runId }
}

struct PlatSimRunList: Decodable {
    let workspace: String
    let runs: [PlatSimRunRow]
    let label: String
}

struct PlatSimSession: Decodable, Hashable {
    let post: String
    let hypotheticalPost: Bool?
    let arrival: String?
    let start: String?
    let end: String?
    let energyKwh: Double?
    let scenarioPayment: Double?
    let served: Bool?
    let label: String?
}

struct PlatSimEvalRow: Decodable, Hashable {
    let target: String
    let horizon: Int
    let p50: Double?
    let p10: Double?
    let p90: Double?
    let simulatedOutcome: Double?
}

struct PlatSimEval: Decodable {
    let label: String
    let rows: [PlatSimEvalRow]
}

struct PlatSimRun: Decodable {
    let runId: Int
    let workspace: String
    let kind: String
    let label: String
    let model: String?
    let assumptions: [String]
    let status: String?
    let createdAt: String?
    let sampleSessions: [PlatSimSession]?
    let simulationEvaluation: PlatSimEval?
}

struct PlatScenario: Decodable {
    let workspace: String
    let label: String
    let baselineRun: Int
    let scenarioRun: Int
    let assumptions: [String]
    let note: String?
}

// MARK: - Settings

struct PlatSettings: Decodable {
    let version: Int
    let updatedAt: String?
    let isDefault: Bool
}

// MARK: - Virtual Operations (v21.1)

struct PlatOpsCounts: Decodable, Hashable {
    let chargers: Int
    let charging: Int
    let available: Int
}

struct PlatOpsChargerBrief: Decodable, Hashable, Identifiable {
    let chargerId: String
    let status: String
    let progress: Double?
    let energyKwh: Double?
    var id: String { chargerId }
}

struct PlatOpsPreview: Decodable {
    let clock: String
    let status: String
    let secondsPerHour: Double
    let counts: PlatOpsCounts
    let chargers: [PlatOpsChargerBrief]
}

struct PlatOpsSession: Decodable, Hashable, Identifiable {
    let sessionId: String
    let chargerId: String?
    let status: String
    let arrivalAt: String?
    let startAt: String?
    let expectedEndAt: String?
    let completedAt: String?
    let elapsedMinutes: Double?
    let durationMinutes: Double?
    let progress: Double?
    let energyKwh: Double?
    let charge: Double?
    let serviceCharge: Double?
    let electricityCost: Double?
    let chargeBasis: String?
    let endedAbnormally: Bool?
    let endCause: String?
    let sourceRef: String?
    var id: String { sessionId }
}

struct PlatOpsCharger: Decodable, Hashable, Identifiable {
    let chargerId: String
    let label: String
    let ratingKw: Double?
    let status: String
    let session: PlatOpsSession?
    let lastSessionEndedAbnormally: Bool?
    let lastEndCause: String?
    let availableSince: String?
    var id: String { chargerId }
}

struct PlatOpsToday: Decodable, Hashable {
    let date: String
    let sessionsCompleted: Int
    let notServed: Int
    let energyKwh: Double?
    let revenueCompleted: Double?
    let revenueAccruing: Double?
    let currency: String
}

struct PlatOpsState: Decodable {
    let workspace: String
    let label: String
    let indicator: String
    let notTelemetry: String
    let basis: String
    let assumptions: [String]
    let pricing: String
    let currency: String
    let electricityCostConfigured: Bool
    let speeds: [Double]
    let status: String
    let secondsPerHour: Double
    let clock: String
    let startedClock: String
    let generation: Int
    let counts: PlatOpsCounts
    let today: PlatOpsToday
    let chargers: [PlatOpsCharger]
    let recentCompleted: [PlatOpsSession]
}

struct PlatOpsFinanceSummary: Decodable, Hashable {
    let sessions: Int
    let energyKwh: Double?
    let chargingRevenue: Double?
    let energyCharges: Double?
    let serviceCharges: Double?
    let revenueInProgress: Double?
    let electricityCost: Double?
    let netOperatingContribution: Double?
    let revenuePerSession: Double?
    let revenuePerKwh: Double?
    let revenuePerCharger: Double?
}

struct PlatOpsChargerFinance: Decodable, Hashable, Identifiable {
    let chargerId: String
    let sessions: Int
    let energyKwh: Double?
    let revenue: Double?
    let revenuePerSession: Double?
    var id: String { chargerId }
}

struct PlatOpsTariffEffect: Decodable, Hashable {
    let tariffId: Int?
    let basis: String?
    let description: String?
    let sessions: Int
    let energyKwh: Double?
    let revenue: Double?
    let averagePricePerKwh: Double?
}

struct PlatOpsTrend: Decodable, Hashable {
    let period: String
    let sessions: Int
    let energyKwh: Double?
    let revenue: Double?
    let electricityCost: Double?
}

struct PlatOpsFreePaid: Decodable, Hashable {
    let freeSessions: Int
    let freeEnergyKwh: Double?
    let paidSessions: Int
    let paidEnergyKwh: Double?
    /// Sessions that delivered no energy (cost 0, but not free charging).
    let noEnergySessions: Int?
    let unpricedSessions: Int
}

struct PlatOpsFinance: Decodable {
    let workspace: String
    let period: String
    let from: String
    let to: String
    let currency: String
    let pricing: String
    let summary: PlatOpsFinanceSummary
    let electricityCostNote: String?
    let freeVsPaid: PlatOpsFreePaid
    let byCharger: [PlatOpsChargerFinance]
    let byTariff: [PlatOpsTariffEffect]
    let trend: [PlatOpsTrend]
    let sessions: [PlatOpsSession]
    // v21.5 — both schedules beside the money: customer prices (Tariffs) and electricity purchasing cost (Finance)
    let currencySymbol: String?
    let electricityCostBasis: String?
    let electricityCostMode: String?
    let customerTariff: PlatTariffCard?
    let electricityCostSchedule: PlatCostSchedule?
}

struct PlatScheduledBrief: Decodable, Hashable {
    let version: Int
    let description: String?
    let effectiveFrom: String?
}

struct PlatTariffCard: Decodable {
    let id: Int
    let version: Int
    let name: String
    let mode: String
    let description: String?
    let currency: String
    let serviceFeePerKwh: Double?
    let today: [PlatFormPeriod]
    let isReferenceAdopted: Bool?
    let effectiveText: String?
    let scheduled: PlatScheduledBrief?
}

struct PlatCostSchedule: Decodable {
    let basis: String
    let mode: String
    let currency: String
    let periods: [PlatFormPeriod]
    let source: String?
    let note: String?
}

struct PlatOpsHourPoint: Decodable, Hashable {
    let periodStart: String
    let value: Double?
    let partial: Bool?
}

struct PlatOpsForecastPoint: Decodable, Hashable {
    let origin: String?
    let target: String
    let horizon: Int
    let p10: Double?
    let p50: Double?
    let p90: Double?
    let actual: Double?
}

struct PlatOpsEval: Decodable, Hashable {
    let horizon: Int
    let origins: Int
    let mae: Double?
    let wape: Double?
    let bias: Double?
    let p10P90Coverage: Double?
}

struct PlatOpsForecast: Decodable {
    let workspace: String
    let model: String
    let clock: String
    let origin: String?
    let unit: String
    let forecasts: [PlatOpsForecastPoint]
    let history: [PlatOpsHourPoint]
    let levelRatio: Double?
    let evaluation: [PlatOpsEval]
    let recent: [PlatOpsForecastPoint]
    let explanation: [String]
    let note: String?
}

struct PlatOpsControl: Encodable {
    var action: String
    var secondsPerHour: Double?
    enum CodingKeys: String, CodingKey { case action; case secondsPerHour = "seconds_per_hour" }
}

/// Accepts any JSON value (used where only the order-preserving raw value is displayed).
struct PlatDataSourceProbe: Decodable {
    init(from decoder: Decoder) throws {}
}
typealias PlatAny = PlatDataSourceProbe

// MARK: - Request bodies

struct PlatSimRequest: Encodable {
    var seed: Int
    var days: Int?
    var months: Int?
    var demandMultiplier: Double
    var extraPosts: Int?
    var tariffId: Int?

    enum CodingKeys: String, CodingKey {
        case seed, days, months
        case demandMultiplier = "demand_multiplier"
        case extraPosts = "extra_posts"
        case tariffId = "tariff_id"
    }
}

struct PlatScenarioRequest: Encodable {
    var seed: Int
    var days: Int
    var extraPosts: Int
    var assumedPostRatingKw: Double?
    var assumedSiteCapacityKw: Double?
    var demandMultiplier: Double
    var assumedHardwareCostPerPost: Double? = nil
    var assumedInstallationCostPerPost: Double? = nil
    var assumedAnnualOpexPerPost: Double? = nil

    enum CodingKeys: String, CodingKey {
        case seed, days
        case extraPosts = "extra_posts"
        case assumedPostRatingKw = "assumed_post_rating_kw"
        case assumedSiteCapacityKw = "assumed_site_capacity_kw"
        case demandMultiplier = "demand_multiplier"
        case assumedHardwareCostPerPost = "assumed_hardware_cost_per_post"
        case assumedInstallationCostPerPost = "assumed_installation_cost_per_post"
        case assumedAnnualOpexPerPost = "assumed_annual_opex_per_post"
    }
}

struct PlatReplayStartRequest: Encodable { var start: String? }
struct PlatReplayStepRequest: Encodable { var minutes: Int?; var periods: Int? }
struct PlatEmptyBody: Encodable {}
struct PlatCompareRequest: Encodable {
    var tariffIds: [Int]
    var windowDays: Int
    enum CodingKeys: String, CodingKey { case tariffIds = "tariff_ids"; case windowDays = "window_days" }
}

/// A tariff definition being edited on the device. Encoded exactly as the server's tariff validator expects.
struct PlatTariffDraft: Encodable, Equatable {
    /// One price period; `free` marks an explicitly free interval (encoded as "free": true, price 0).
    struct Period: Encodable, Hashable {
        var start: String
        var end: String
        var price: Double
        var free: Bool = false
        enum K: String, CodingKey { case start, end, price, free }
        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: K.self)
            try c.encode(start, forKey: .start)
            try c.encode(end, forKey: .end)
            try c.encode(free ? 0 : price, forKey: .price)
            if free { try c.encode(true, forKey: .free) }
        }
    }

    /// Per-day override in a WEEKLY tariff: use the weekday/weekend template, make the day free, or give it its own schedule.
    enum DayRule: String, CaseIterable, Hashable { case template = "TEMPLATE", free = "FREE", custom = "CUSTOM" }
    static let days: [(key: String, title: String)] = [("mon", "Monday"), ("tue", "Tuesday"), ("wed", "Wednesday"), ("thu", "Thursday"),
                                                        ("fri", "Friday"), ("sat", "Saturday"), ("sun", "Sunday")]
    /// One special date (holiday) priced flat for the whole day, or FREE.
    struct SpecialDate: Encodable, Hashable {
        var date: String
        var label: String
        var free: Bool
        var price: Double
        enum K: String, CodingKey { case date, label, free, periods }
        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: K.self)
            try c.encode(date, forKey: .date)
            try c.encode(label, forKey: .label)
            if free { try c.encode(true, forKey: .free) } else { try c.encode([Period(start: "00:00", end: "24:00", price: price)], forKey: .periods) }
        }
    }

    var name: String = ""
    var mode: String = "FIXED"
    var pricePerKwh: Double = 0
    var serviceFeePerKwh: Double = 0
    var periods: [Period] = [Period(start: "00:00", end: "08:00", price: 0.5), Period(start: "08:00", end: "24:00", price: 1.0)]
    var weekendPeriods: [Period] = [Period(start: "00:00", end: "24:00", price: 0.6)]
    var specialDates: [SpecialDate] = []
    var dayRules: [String: DayRule] = [:]
    var dayPeriods: [String: [Period]] = [:]
    var effectiveFrom: String? = nil
    var effectiveTo: String? = nil
    var notes: String = ""
    /// v21.5: save and activate in one step (the server schedules it when the effective date is in the future).
    var activate: Bool = false
    /// v21.5 editor layout: "EVERY_DAY" (one daily schedule) or "WEEKLY" (weekday / weekend templates + per-day rules).
    var scheduleType: String = "EVERY_DAY"

    enum Keys: String, CodingKey {
        case name, mode, definition, notes, activate
        case effectiveFrom = "effective_from"
        case effectiveTo = "effective_to"
    }

    /// The tariff exactly as the editor shows it (every period and price written out) — built from the server's stored form.
    static func from(form f: PlatTariffForm) -> PlatTariffDraft {
        var d = PlatTariffDraft()
        func periods(_ ps: [PlatFormPeriod]) -> [Period] {
            ps.map { Period(start: $0.start, end: $0.end, price: $0.price, free: $0.free ?? ($0.price == 0)) }
        }
        d.serviceFeePerKwh = f.serviceFeePerKwh ?? 0
        d.effectiveFrom = nil
        if f.scheduleType == "WEEKLY" {
            d.scheduleType = "WEEKLY"
            d.mode = "WEEKLY"
            d.periods = periods(f.weekday ?? f.periods)
            d.weekendPeriods = periods(f.weekend ?? f.weekday ?? f.periods)
            for (key, v) in f.days ?? [:] where !["weekday", "weekend"].contains(key) {
                if v.string == "FREE" {
                    d.dayRules[key] = .free
                } else if let arr = v.array {
                    d.dayRules[key] = .custom
                    d.dayPeriods[key] = arr.map { Period(start: $0["start"]?.string ?? "00:00", end: $0["end"]?.string ?? "24:00",
                                                         price: $0["price"]?.double ?? 0, free: ($0["price"]?.double ?? 0) == 0) }
                }
            }
            d.specialDates = (f.specialDates ?? []).map { SpecialDate(date: $0.date, label: $0.label ?? "", free: $0.free, price: $0.price ?? 0) }
        } else {
            d.scheduleType = "EVERY_DAY"
            d.mode = f.mode == "WEEKLY" ? "HOURLY" : f.mode
            d.periods = periods(f.periods)
            d.pricePerKwh = f.periods.first?.price ?? 0
        }
        return d
    }

    /// The server mode implied by the fields: all free → FREE; one all-day price → FIXED; several periods → HOURLY; weekly → WEEKLY.
    /// (An unchanged imported schedule is recognised by the server and keeps its IMPORTED_TOU provenance.)
    func finalized() -> PlatTariffDraft {
        var d = self
        if scheduleType == "WEEKLY" {
            d.mode = "WEEKLY"
        } else if periods.allSatisfy({ $0.free || $0.price == 0 }) && serviceFeePerKwh == 0 {
            d.mode = "FREE"
        } else if periods.count == 1 && periods[0].start == "00:00" && periods[0].end == "24:00" {
            d.mode = "FIXED"
            d.pricePerKwh = periods[0].free ? 0 : periods[0].price
        } else {
            d.mode = "HOURLY"
        }
        return d
    }
    enum DefKeys: String, CodingKey {
        case pricePerKwh = "price_per_kwh"
        case serviceFeePerKwh = "service_fee_per_kwh"
        case periods, days
        case specialDates = "special_dates"
    }
    /// {"weekday": [...], "weekend": [...], "<day>": "FREE" | [...]} — the server's weekly calendar format.
    struct WeekDays: Encodable {
        let weekday: [Period]
        let weekend: [Period]
        let overrides: [(String, DayRule, [Period])]
        struct Key: CodingKey {
            var stringValue: String
            var intValue: Int? { nil }
            init(_ s: String) { stringValue = s }
            init?(stringValue: String) { self.stringValue = stringValue }
            init?(intValue: Int) { nil }
        }
        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: Key.self)
            try c.encode(weekday, forKey: Key("weekday"))
            try c.encode(weekend, forKey: Key("weekend"))
            for (day, rule, periods) in overrides {
                switch rule {
                case .template: continue
                case .free: try c.encode("FREE", forKey: Key(day))
                case .custom: try c.encode(periods, forKey: Key(day))
                }
            }
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self)
        try c.encode(name, forKey: .name)
        try c.encode(mode, forKey: .mode)
        try c.encode(notes, forKey: .notes)
        try c.encodeIfPresent(effectiveFrom, forKey: .effectiveFrom)
        try c.encodeIfPresent(effectiveTo, forKey: .effectiveTo)
        if activate { try c.encode(true, forKey: .activate) }
        var d = c.nestedContainer(keyedBy: DefKeys.self, forKey: .definition)
        try d.encode(mode == "FREE" ? 0 : serviceFeePerKwh, forKey: .serviceFeePerKwh)
        switch mode {
        case "FIXED": try d.encode(pricePerKwh, forKey: .pricePerKwh)
        case "HOURLY": try d.encode(periods, forKey: .periods)
        case "WEEKLY":
            let overrides = PlatTariffDraft.days.map { d in
                (d.key, dayRules[d.key] ?? .template, dayPeriods[d.key] ?? [Period(start: "00:00", end: "24:00", price: 0.5)])
            }
            try d.encode(WeekDays(weekday: periods, weekend: weekendPeriods, overrides: overrides), forKey: .days)
            try d.encode(specialDates, forKey: .specialDates)
        default: break                                    // FREE, IMPORTED_TOU: no price fields
        }
    }
}

struct PlatRecStatusRequest: Encodable {
    let status: String
    let note: String?
}
