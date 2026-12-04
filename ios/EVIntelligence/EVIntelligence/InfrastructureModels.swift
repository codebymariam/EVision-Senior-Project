import Foundation

// MARK: - KU infrastructure (GET /api/v1/ku/infrastructure) — Foundation-only so the decode harness can verify it.
//
// One listed asset = one physical charging station in the Facilities asset sheet; meters are measuring devices,
// never extra chargers. Labels such as "Dual" are kept verbatim; ports stay UNKNOWN unless the source states them.

struct KUAssetMonth: Codable, Equatable {
    let month: String?
    let kwh: Double?
    let lowKwh: Double?
    let expectedKwh: Double?
    let highKwh: Double?
    let evidence: String?
    let label: String?
}

struct KUAssetUtilisation: Codable, Equatable {
    let value: Double?
    let evidence: String?
    let definition: String?
}

struct KUInfraAsset: Codable, Equatable, Identifiable {
    let assetId: String
    let make: String?
    let model: String?
    let building: String?
    let location: String?
    let description: String?
    let listedKw: Double?
    let listedKwRaw: String?
    let loadSettingKw: Double?
    let connectorType: String?
    let serialNumbers: [String]?
    let sourceRow: Int?
    let labelText: String?
    let labelMentionsDual: Bool?
    let ports: String?
    let portsNote: String?
    let metering: String
    let meterIds: [String]
    let meterLinkEvidence: String?
    let latest: KUAssetMonth?
    let next: KUAssetMonth?
    let utilisation: KUAssetUtilisation?
    let inServiceNote: String?
    let evidence: String?
    var id: String { assetId }
}

struct KUInfraMeter: Codable, Equatable, Identifiable {
    let meterId: String
    let kind: String
    let assetIds: [String]
    let months: Int?
    let firstMonth: String?
    let lastMonth: String?
    let totalKwh: Double?
    let latestKwh: Double?
    let link: String?
    var id: String { meterId }
}

struct KUMeterLink: Codable, Equatable, Identifiable {
    let meterNo: String
    let assetId: String?
    let assetSheetRow: Int?
    let meterSheetSlNo: Double?
    let locationAssetSheet: String?
    let locationMeterSheet: String?
    let kwAssetSheet: String?
    let kwMeterSheet: String?
    let modelMeterSheet: String?
    let appearsOnceInEachSheet: Bool
    let locationMatches: Bool
    let kwMatches: Bool
    var id: String { meterNo }
}

struct KUSourceFile: Codable, Equatable, Identifiable {
    let file: String
    let sha256: String?
    var id: String { file }
}

struct KUMeterVerification: Codable, Equatable {
    let relationship: String
    let links: [KUMeterLink]
    let problems: [String]
    let method: String
    let sources: [KUSourceFile]
    let note: String?
}

struct KUEarlierListUnit: Codable, Equatable, Identifiable {
    let kfuAssetId: String?
    let assetCode: String?
    let building: String?
    let location: String?
    let make: String?
    let model: String?
    let serial: String?
    let loadSetting: String?
    let year: String?
    var id: String { (kfuAssetId ?? "") + (serial ?? "") }
}

struct KUAssetListReconciliation: Codable, Equatable {
    let title: String
    let status: String
    let conclusion: String
    let onlyInEarlierList: [KUEarlierListUnit]?
    let matched: String?
    let otherDifferences: [String]?
    let notTheExplanation: [String]?
    let extractedOn: String?
}

struct KUInfraSummary: Codable, Equatable {
    let listedAssets: Int
    let individuallyMetered: Int
    let notIndividuallyMetered: Int
    let feederMeters: Int?
    let chargerMeters: Int?
    let listedKwTotal: Double?
    let loadSettingKwTotal: Double?
    let electricalLimit: String?
}

struct KUAssetInfrastructure: Codable, Equatable {
    let campus: String
    let campusName: String
    let evidence: String?
    let summary: KUInfraSummary
    let plainSummary: [String]
    let assets: [KUInfraAsset]
    let meters: [KUInfraMeter]
    let capacityNotes: [String]?
    let meterVerification: KUMeterVerification?
    let assetListReconciliation: KUAssetListReconciliation?
}

