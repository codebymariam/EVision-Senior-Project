import SwiftUI

/// Evidence & audit: Forecast Evidence Passport (structured, not a raw JSON
/// dump on the main screen) plus provenance of what is currently displayed.
struct EvidenceSheet: View {
    @EnvironmentObject private var research: ResearchStore
    @Environment(\.dismiss) private var dismiss
    @State private var showRaw = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                WarningBanner(tone: .info, title: "Why this forecast? — Explanation method: Evidence / provenance",
                              message: "The ACN, UrbanEV and simulator forecasts come with provenance but no model-level explainability. EVision shows the evidence trail below instead of fabricating an explanation (no SHAP, no invented drivers). The KU Model Lab has its own model-appropriate explanations.")
                currentRecord
                passportSection
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 900)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Evidence & audit")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .task {
            if research.passport.value == nil { await research.loadPassport() }
        }
    }

    // MARK: Current record

    @ViewBuilder
    private var currentRecord: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            HStack {
                SectionHeader("Displayed record", subtitle: research.dataset.title, symbol: "doc.text.magnifyingglass")
                EvidenceModeBadge(mode: research.dataset.mode)
            }
            switch research.dataset {
            case .acn:
                if let record = research.acnFrame.value?.slot(research.horizon)?.current {
                    KeyValueRow(label: "Dataset", value: "ACN · \(record.reconstruction) · \(record.site)")
                    KeyValueRow(label: "Record", value: record.recordId, mono: true)
                    KeyValueRow(label: "Model / passport", value: "ACN_PROXY_V1")
                    KeyValueRow(label: "Issued", value: record.issuedAt, mono: true)
                    KeyValueRow(label: "Target", value: "\(record.targetStart) → \(record.targetEnd)", mono: true)
                    KeyValueRow(label: "Target kind", value: record.targetKind)
                    KeyValueRow(label: "Calibration", value: "Calibrated 80% bounds (interval80_lower/upper), distinct from raw P10/P90")
                    KeyValueRow(label: "Outcome", value: record.outcome.status)
                    KeyValueRow(label: "Trust / infrastructure action", value: "\(record.transferAction) / \(record.infrastructureAction)")
                    KeyValueRow(label: "Emissions factor", value: "\(Fmt.number(record.emissionsProxy?.factorKgCo2PerKwh, digits: 3)) kg CO₂/kWh · \(record.emissionsProxy?.factorYear.map(String.init(describing:)) ?? "—")")
                }
            case .urbanev:
                if let record = research.urbanRecord.value {
                    KeyValueRow(label: "Dataset", value: "UrbanEV · \(record.zone) · \(record.historyDays) d")
                    KeyValueRow(label: "Forecast key", value: "\(record.task) @ \(record.originSourceClock)", mono: true)
                    KeyValueRow(label: "Passport", value: record.provenance.passportId)
                    KeyValueRow(label: "Source file / line", value: "\(record.provenance.sourceFilename):\(record.provenance.sourceLine)", mono: true)
                    KeyValueRow(label: "Row checksum", value: String(record.provenance.rowChecksum.prefix(20)) + "…", mono: true)
                    KeyValueRow(label: "Import run", value: record.provenance.importRunId, mono: true)
                    KeyValueRow(label: "Clock", value: record.clockNote)
                    KeyValueRow(label: "Trust action", value: record.gate.trustAction)
                    KeyValueRow(label: "Infrastructure evidence", value: "SCENARIO only (no verified UrbanEV infrastructure)")
                }
            case .simulator:
                if let forecast = research.simulatorSummary.value?.latestForecasts.first(where: { $0.horizonHours == research.horizon }) {
                    KeyValueRow(label: "Dataset", value: "Simulator (SIMULATED DEVICE)")
                    KeyValueRow(label: "Profile basis", value: "Daily / weekly charging profile derived from the team's analysis of real measured data: ACN (Caltech), Norway and UrbanEV")
                    KeyValueRow(label: "Generation", value: "Synthetic hours: hourly profile × weekday/weekend factor + noise + drift. No measured rows are replayed")
                    KeyValueRow(label: "Forecast ID", value: "\(forecast.forecastId)", mono: true)
                    KeyValueRow(label: "Model", value: "\(Fmt.simulatorModel(forecast.modelName)) \(forecast.modelVersion)")
                    KeyValueRow(label: "Model run", value: forecast.modelRunId, mono: true)
                    KeyValueRow(label: "Origin → target", value: "\(forecast.origin) → \(forecast.targetHourEnd)", mono: true)
                    KeyValueRow(label: "Issued", value: forecast.issuedAt, mono: true)
                    KeyValueRow(label: "Calibration", value: forecast.calibrationMethod)
                    KeyValueRow(label: "Trust action", value: "NOT EVALUATED for simulator")
                }
            }
            if let run = research.latestRun {
                Divider().padding(.vertical, DS.Spacing.xs)
                KeyValueRow(label: "Decision run", value: run.decisionRunId, mono: true)
                KeyValueRow(label: "Infrastructure evidence", value: run.infrastructureEvidenceType)
            }
        }
        .dsCard()
    }

    // MARK: Passport

    @ViewBuilder
    private var passportSection: some View {
        switch research.passport {
        case .loaded(let passport):
            passportView(passport)
        case .failed(let message):
            WarningBanner(tone: .critical, title: "Evidence passport unavailable", message: message)
        default:
            LoadingCard(message: "Loading Forecast Evidence Passport…")
        }
    }

    private func passportView(_ passport: EvidencePassportDoc) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.l) {
            VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
                SectionHeader(passport.title, subtitle: "Provenance, assumptions and limitations", symbol: "checkmark.seal")
                KeyValueRow(label: "Version", value: passport.version.passportVersion ?? "—")
                KeyValueRow(label: "Created", value: passport.version.created ?? "—")
                KeyValueRow(label: "Status", value: passport.version.status ?? "—")
                KeyValueRow(label: "SHA-256", value: String(passport.version.sha256.prefix(24)) + "…", mono: true)
                KeyValueRow(label: "Import run", value: passport.version.importRunId, mono: true)
            }
            .dsCard()
            group("Provenance", symbol: "point.3.connected.trianglepath.dotted", rows: passport.provenance.flatMap { $0.flattened() })
            group("Assumptions", symbol: "list.bullet.clipboard", rows: passport.assumptions.flattened())
            group("Calibration", symbol: "scope", rows: passport.calibration.flattened())
            group("Limitations", symbol: "exclamationmark.triangle", rows: passport.limitations.flattened())
            if let required = passport.requiredBeforeDeployment, !required.isEmpty {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    SectionHeader("Required before deployment", symbol: "hand.raised")
                    ForEach(required, id: \.self) { item in
                        Label(item, systemImage: "circle").font(DS.Typography.meta)
                    }
                }
                .dsCard()
            }
            if let reported = passport.team1ReportedResults {
                group("Reported results (as delivered, not re-validated)", symbol: "doc.plaintext", rows: reported.flattened())
            }
            DisclosureGroup("Raw passport fields (advanced)", isExpanded: $showRaw) {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Array((passport.codeSha256 ?? [:]).sorted(by: { $0.key < $1.key }).enumerated()), id: \.offset) { item in
                        KeyValueRow(label: item.element.key, value: String(item.element.value.prefix(16)) + "…", mono: true)
                    }
                }
            }
            .font(DS.Typography.meta)
            .dsCard()
        }
    }

    private func group(_ title: String, symbol: String, rows: [(String, String)]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader(title, symbol: symbol)
            ForEach(Array(rows.enumerated()), id: \.offset) { item in
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.element.0.replacingOccurrences(of: "_", with: " "))
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(DS.Palette.inkSecondary)
                    Text(item.element.1)
                        .font(DS.Typography.meta)
                        .foregroundStyle(DS.Palette.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
                .padding(.vertical, 2)
            }
        }
        .dsCard()
    }
}
