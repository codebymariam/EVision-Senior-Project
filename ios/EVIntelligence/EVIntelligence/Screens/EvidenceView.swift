import Foundation
import SwiftUI

struct EvidenceView: View {
    @EnvironmentObject private var appState: AppState

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 16) {
                if let evidence = appState.evidence {
                    if let decision = evidence.decision {
                        DecisionHero(
                            decision: decision.finalDecision ?? "—",
                            reason: decision.reason ?? "No explanation available.",
                            current: evidence.optimizationEvidence?.currentChargers,
                            recommended: evidence.optimizationEvidence?.recommendedChargers
                        )
                    }

                    evidenceCard(
                        title: "Data evidence",
                        symbol: "externaldrive.fill",
                        rows: [
                            ("Accepted measurements", evidence.dataEvidence?.acceptedMeasurements.map { "\($0)" } ?? "Unavailable"),
                            ("Quarantined", evidence.dataEvidence?.quarantinedMeasurements.map { "\($0)" } ?? "Unavailable"),
                            ("Trust score", evidence.dataEvidence?.dataTrustScore.map { String(format: "%.0f%%", $0 * 100) } ?? "—")
                        ]
                    )

                    evidenceCard(
                        title: "Forecast evidence",
                        symbol: "chart.line.uptrend.xyaxis",
                        rows: [
                            ("Model", evidence.forecastEvidence?.modelName ?? "—"),
                            ("P10", evidence.forecastEvidence?.p10.map { String(format: "%.1f", $0) } ?? "—"),
                            ("P50", evidence.forecastEvidence?.p50.map { String(format: "%.1f", $0) } ?? "—"),
                            ("P90", evidence.forecastEvidence?.p90.map { String(format: "%.1f", $0) } ?? "—"),
                            ("Strategy", evidence.forecastEvidence?.transferDecision ?? "—")
                        ]
                    )

                    evidenceCard(
                        title: "Optimization evidence",
                        symbol: "building.2.crop.circle.fill",
                        rows: [
                            ("Current chargers (assumed input)", evidence.optimizationEvidence?.currentChargers.map { "\($0)" } ?? "Unavailable"),
                            ("Legacy planner output", evidence.optimizationEvidence?.recommendedChargers.map { "\($0) (ILLUSTRATIVE inputs)" } ?? "Unavailable"),
                            ("Expected cost", evidence.optimizationEvidence?.expectedCostAed.map { String(format: "AED %.0f (ILLUSTRATIVE)", $0) } ?? "Unavailable"),
                            ("Unserved energy", evidence.optimizationEvidence?.expectedUnservedKwh.map { String(format: "%.2f kWh", $0) } ?? "Unavailable"),
                            ("Overload risk", evidence.optimizationEvidence?.overloadProbability.map { String(format: "%.1f%%", $0 * 100) } ?? "Unavailable"),
                            ("CVaR", evidence.optimizationEvidence?.cvarAed.map { String(format: "AED %.0f (ILLUSTRATIVE)", $0) } ?? "Unavailable")
                        ]
                    )
                } else {
                    EmptyState(
                        title: "No evidence passport",
                        message: "Run an optimization to create an auditable decision record.",
                        symbol: "doc.text.magnifyingglass"
                    )
                }
            }
            .padding()
        }
        .background(AppTheme.background)
        .navigationTitle("Evidence")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable {
            await appState.refreshAll()
        }
    }

    private func evidenceCard(
        title: String,
        symbol: String,
        rows: [(String, String)]
    ) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(title, systemImage: symbol)
                .font(.headline.bold())
                .foregroundStyle(AppTheme.text)

            Divider()

            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                HStack(alignment: .top) {
                    Text(row.0)
                        .foregroundStyle(AppTheme.muted)
                    Spacer()
                    Text(row.1)
                        .fontWeight(.semibold)
                        .multilineTextAlignment(.trailing)
                }
                .font(.subheadline)
            }
        }
        .cardStyle()
    }
}
