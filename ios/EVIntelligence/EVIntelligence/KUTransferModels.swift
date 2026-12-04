import Foundation

// MARK: - KU transfer learning & data scarcity (E1–E4) — read-only research evidence
// Decoded with KUDecoder (convertFromSnakeCase) from /api/v1/ku/transfer-research/*.

struct KUTRIntegrityCheck: Codable, Identifiable {
    let name: String
    let ok: Bool
    let detail: String
    var id: String { name }
}

struct KUTRIntegrity: Codable {
    let status: String
    let checks: [KUTRIntegrityCheck]
    let summary: String
    var verified: Bool { status == "VERIFIED" }
}

struct KUTRExperimentRef: Codable, Identifiable {
    let id: String
    let code: String
    let title: String
    let dataset: String
    let nSites: Int?
    let nPairs: Int?
    let generatedAt: String
    let sha256: String
    let role: String
}

struct KUTRBudgetDecision: Codable, Identifiable {
    let budgetMonths: Int
    let decision: String
    let method: String?
    var id: Int { budgetMonths }
}

struct KUTRSanAggregate: Codable, Identifiable {
    let site: String
    let label: String
    let frozenRae: Double?
    let bestLocal: String
    let bestLocalRae: Double
    let bestRetrospective: String
    let bestRetrospectiveRae: Double
    var id: String { site }
}

struct KUTROverview: Codable {
    let study: String
    let version: String
    let campus: String
    let label: String
    let headline: String
    let transferJustified: Bool
    let integrity: KUTRIntegrity
    let experiments: [KUTRExperimentRef]
    let ruleByBudget: [KUTRBudgetDecision]
    let sanAggregates: [KUTRSanAggregate]
    let productionNote: String
    let scopeNote: String
    let ruwaisNote: String
    let retrospectiveVsProspective: String
    let campusNote: String
    let limitations: [String]
}

struct KUTRBand: Codable, Identifiable {
    let band: String
    let n: Int
    let maeKwh: Double
    let smape: Double
    let meanRae: Double
    let coverage80: Double?
    var id: String { band }
}

struct KUTRMethodResult: Codable, Identifiable {
    let key: String
    let label: String
    let family: String
    let nPairs: Int
    let nSites: Int
    let nOrigins: Int
    let maeKwh: Double
    let smape: Double
    let meanRae: Double
    let coverage80: Double?
    let nWithInterval: Int
    let meanRelWidth: Double?
    let isBestLocal: Bool
    let bands: [KUTRBand]
    var id: String { key }
}

struct KUTRPaired: Codable, Identifiable {
    let method: String
    let methodLabel: String
    let reference: String
    let meanRaeDiff: Double
    let relativeChange: Double
    let ciLo: Double
    let ciHi: Double
    let caseWorseShare: Double
    let siteWorseShare: Double
    let wilcoxonP: Double?
    let nPairs: Int
    let nSites: Int
    let verdict: String
    var id: String { method + "|" + reference }
}

struct KUTRBudgetResult: Codable, Identifiable {
    let budgetMonths: Int
    let bestLocal: String
    let bestLocalLabel: String
    let methods: [KUTRMethodResult]
    let transferVsBestLocal: [KUTRPaired]
    var id: Int { budgetMonths }
}

struct KUTRSite: Codable, Identifiable {
    let site: String
    let first: String
    let last: String
    let months: Int
    var id: String { site }
}

struct KUTRMethodValue: Codable, Identifiable {
    let method: String
    let meanRae: Double
    var id: String { method }
}

struct KUTRPeriodSplit: Codable, Identifiable {
    let budgetMonths: Int
    let period: String
    let n: Int
    let values: [KUTRMethodValue]
    var id: String { "\(budgetMonths)|\(period)" }
}

struct KUTRExperiment: Codable {
    let id: String
    let code: String
    let title: String
    let dataset: String
    let sites: [KUTRSite]
    let budgets: [KUTRBudgetResult]
    let metricNote: String
    let `protocol`: String
    let periodSplit: [KUTRPeriodSplit]
}

struct KUTRRuleEvidence: Codable, Identifiable {
    let dataset: String
    let bestLocal: String
    let bestLocalLabel: String
    let transferMethod: String
    let relativeChange: Double
    let ciLo: Double
    let ciHi: Double
    let caseWorseShare: Double
    let siteWorseShare: Double
    let transferAccepted: Bool
    let everyTransferCiWorse: Bool
    var id: String { dataset }
}

struct KUTRRuleBudget: Codable, Identifiable {
    let budgetMonths: Int
    let decision: String
    let method: String?
    let methodLabel: String?
    let transferCandidate: String
    let transferCandidateLabel: String
    let localCandidate: String
    let intervalsReliable: Bool
    let coverageE1: Double?
    let coverageE2: Double?
    let explanation: String
    let evidence: [KUTRRuleEvidence]
    var id: Int { budgetMonths }
}

struct KUTRNamedText: Codable, Identifiable {
    let name: String
    let text: String
    var id: String { name }
}

struct KUTRMethodRef: Codable, Identifiable {
    let key: String
    let label: String
    var id: String { key }
}

struct KUTRRule: Codable {
    let id: String
    let ruleVersion: String
    let frozenAt: String
    let ruleSha256: String
    let configSha256: String
    let definition: [KUTRNamedText]
    let marginRelative: Double
    let ciLevel: Double
    let candidateMethods: [KUTRMethodRef]
    let budgets: [KUTRRuleBudget]
    let retrospectiveVsProspective: String
    let separationNote: String
}

struct KUTRSanMethod: Codable, Identifiable {
    let key: String
    let label: String
    let family: String
    let nPairs: Int
    let maeKwh: Double
    let smape: Double
    let meanRae: Double
    let coverage80: Double?
    var id: String { key }
}

struct KUTRBest: Codable {
    let method: String
    let label: String
    let meanRae: Double
}

struct KUTRCount: Codable, Identifiable {
    let name: String
    let n: Int
    var id: String { name }

    private enum CodingKeys: String, CodingKey { case decision, status, source, n }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decode(String.self, forKey: .decision)) ?? (try? c.decode(String.self, forKey: .status))
            ?? (try? c.decode(String.self, forKey: .source)) ?? "—"
        n = try c.decode(Int.self, forKey: .n)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(name, forKey: .decision)
        try c.encode(n, forKey: .n)
    }
}

struct KUTRFrozenRuleResult: Codable {
    let decisions: [KUTRCount]
    let methods: [String]
    let nPairs: Int
    let maeKwh: Double?
    let meanRae: Double?
    let coverage80: Double?
}

struct KUTRProduction: Codable {
    let nPairs: Int
    let statuses: [KUTRCount]
    let sources: [KUTRCount]
    let maeKwh: Double?
}

struct KUTRProductionVsRule: Codable {
    let n: Int
    let productionMae: Double?
    let ruleMae: Double?
}

struct KUTRSanPaired: Codable, Identifiable {
    let method: String
    let methodLabel: String
    let vs: String
    let meanRaeDiff: Double
    let worsePairs: Int
    let n: Int
    var id: String { method }
}

struct KUTRFlag: Codable, Identifiable {
    let flag: String
    let months: [String]
    var id: String { flag }
}

struct KUTRForecastPoint: Codable, Identifiable {
    let method: String
    let kwh: Double
    var id: String { method }
}

struct KUTRTrackPoint: Codable, Identifiable {
    let targetMonth: String
    let origin: String
    let actualKwh: Double
    let forecasts: [KUTRForecastPoint]
    var id: String { targetMonth }
}

struct KUTRSanSeries: Codable, Identifiable {
    let site: String
    let label: String
    let group: String
    let includesRuwais: Bool
    let scope: String
    let methods: [KUTRSanMethod]
    let bestRetrospective: KUTRBest
    let bestLocalInHindsight: String
    let frozenRule: KUTRFrozenRuleResult
    let production: KUTRProduction
    let productionVsRule: KUTRProductionVsRule?
    let transferVsBestLocal: [KUTRSanPaired]
    let flags: [KUTRFlag]
    let h1Track: [KUTRTrackPoint]
    var id: String { site }
    var isAggregate: Bool { group == "AGGREGATE" }
}

struct KUTRSan: Codable {
    let id: String
    let ruleId: String
    let ruleSha256: String
    let scope: String
    let ruwaisNote: String
    let productionNote: String
    let retrospectiveVsProspective: String
    let design: String
    let originalRecordsNote: String
    let series: [KUTRSanSeries]
}

struct KUTRCode: Codable, Identifiable {
    let code: String
    let id: String
}

struct KUTRPathHash: Codable, Identifiable {
    let path: String
    let sha256: String
    var id: String { path }
}

struct KUTRFile: Codable, Identifiable {
    let path: String
    let sha256: String
    let modifiedAt: String
    let rows: Int?
    var id: String { path }
}

struct KUTRSetting: Codable, Identifiable {
    let name: String
    let value: String
    var id: String { name }
}

struct KUTRExclusion: Codable, Identifiable {
    let dataset: String
    let site: String
    let month: String
    let reason: String
    var id: String { "\(dataset)|\(site)|\(month)" }
}

struct KUTRProvenance: Codable {
    let experimentIds: [KUTRCode]
    let configVersion: String
    let configDeclaredOn: String
    let configSha256: String
    let ruleSha256: String
    let frozenAt: String
    let inputs: [KUTRPathHash]
    let derived: [KUTRPathHash]
    let nExclusions: Int
    let exclusionsSample: [KUTRExclusion]
    let files: [KUTRFile]
    let integrity: KUTRIntegrity
    let methods: [KUTRMethodRef]
    let settings: [KUTRSetting]
    let reproduce: [String]
    let databaseNote: String
}

enum KUTRText {
    static func method(_ key: String?) -> String {
        switch key {
        case "naive": return "Naive (last month)"
        case "mean": return "Local mean"
        case "ses": return "Simple exp. smoothing"
        case "snaive": return "Seasonal naive"
        case "transfer_profile": return "Seasonal-profile transfer"
        case "shrinkage_transfer": return "Shrinkage transfer"
        case "pooled_ridge": return "Pooled ridge"
        case "level_shrink_per_kw": return "Per-kW level shrink (expl.)"
        case nil: return "—"
        default: return key ?? "—"
        }
    }

    static func family(_ raw: String) -> String {
        switch raw {
        case "LOCAL": return "Local"
        case "TRANSFER": return "Transfer"
        case "TRANSFER_EXPLORATORY": return "Exploratory"
        default: return raw.capitalized
        }
    }

}
