import Foundation
import SwiftUI

struct PlannerView: View {
    @EnvironmentObject private var appState: AppState

    @State private var currentChargers = 6
    @State private var maxAdditional = 10
    @State private var capacity = 120.0
    @State private var chargerCost = 15000.0
    @State private var unservedPenalty = 500.0
    @State private var overloadPenalty = 2500.0
    @State private var alpha = 0.90
    @State private var riskWeight = 0.25
    @State private var uncertaintyThreshold = 0.60

    @State private var result: OptimizationRunResponse?
    @State private var isRunning = false

    var body: some View {
        Form {
            Section {
                Label("Legacy planner: user-entered ILLUSTRATIVE assumptions, legacy horizon-total forecast. KU infrastructure inventory is VERIFIED from the facilities list, but feeder limits, costs and occupancy are UNKNOWN — ENGINEERING REVIEW REQUIRED. External Research uses the infrastructure planner instead.", systemImage: "exclamationmark.triangle")
                    .font(.caption)
                    .foregroundStyle(DS.Palette.amber)
            }
            Section {
                if let forecast = appState.forecast {
                    LabeledContent("P10") { Text("\(forecast.p10, specifier: "%.1f") kWh") }
                    LabeledContent("P50") { Text("\(forecast.p50, specifier: "%.1f") kWh") }
                    LabeledContent("P90") { Text("\(forecast.p90, specifier: "%.1f") kWh") }
                    LabeledContent("Upstream trust action") {
                        StatusPill(text: forecast.transferDecision, kind: forecast.transferDecision == "ABSTAIN" ? .warning : .neutral)
                    }
                } else {
                    Text("No forecast available.")
                }
            } header: {
                Text("Forecast input (legacy: kWh over the whole horizon)")
            }

            Section("Infrastructure") {
                Stepper("Current chargers: \(currentChargers)", value: $currentChargers, in: 0...100)
                Stepper("Maximum additions: \(maxAdditional)", value: $maxAdditional, in: 0...50)

                LabeledContent("Capacity / charger") {
                    TextField("120", value: $capacity, format: .number)
                        .keyboardType(.decimalPad)
                        .multilineTextAlignment(.trailing)
                }

                LabeledContent("Installed cost (AED)") {
                    TextField("15000", value: $chargerCost, format: .number)
                        .keyboardType(.decimalPad)
                        .multilineTextAlignment(.trailing)
                }
            }

            Section("Risk model") {
                VStack(alignment: .leading) {
                    Text("CVaR confidence: \(alpha, specifier: "%.2f")")
                    Slider(value: $alpha, in: 0.80...0.99, step: 0.01)
                }

                VStack(alignment: .leading) {
                    Text("Risk weight: \(riskWeight, specifier: "%.2f")")
                    Slider(value: $riskWeight, in: 0...2, step: 0.05)
                }

                LabeledContent("Unserved penalty") {
                    TextField("500", value: $unservedPenalty, format: .number)
                        .keyboardType(.decimalPad)
                        .multilineTextAlignment(.trailing)
                }

                LabeledContent("Overload penalty") {
                    TextField("2500", value: $overloadPenalty, format: .number)
                        .keyboardType(.decimalPad)
                        .multilineTextAlignment(.trailing)
                }

                VStack(alignment: .leading) {
                    Text("Monitor threshold: \(uncertaintyThreshold, specifier: "%.2f")")
                    Slider(value: $uncertaintyThreshold, in: 0.10...1.50, step: 0.05)
                }
            }

            Section {
                Button {
                    Task { await run() }
                } label: {
                    HStack {
                        Spacer()
                        if isRunning {
                            ProgressView()
                        } else {
                            Label("Run Optimization", systemImage: "play.fill")
                                .font(.headline)
                        }
                        Spacer()
                    }
                }
                .disabled(isRunning)
            }

            if let result {
                Section("Recommendation") {
                    DecisionHero(
                        decision: result.infrastructureDecision ?? "—",
                        reason: result.reason ?? "No reason provided.",
                        current: currentChargers,
                        recommended: result.infrastructureDecision == "INVEST"
                            ? result.recommendedChargers
                            : nil
                    )
                    .listRowInsets(EdgeInsets())
                    .listRowBackground(Color.clear)

                    LabeledContent("Expected cost") {
                        Text(result.expectedCostAed.map { String(format: "AED %.0f", $0) } ?? "Unavailable")
                    }

                    LabeledContent("Overload probability") {
                        Text(result.overloadProbability.map { String(format: "%.1f%%", $0 * 100) } ?? "Unavailable")
                    }

                    LabeledContent("Unserved energy") {
                        Text(result.expectedUnservedKwh.map { String(format: "%.2f kWh", $0) } ?? "Unavailable")
                    }

                    LabeledContent("CVaR") {
                        Text("AED \(result.cvarAed ?? 0, specifier: "%.0f")")
                    }
                }

                if let explanation = result.decisionExplanation {
                    Section("Why this decision?") {
                        Text(explanation.summary ?? "The optimizer returned a decision trace.")
                            .font(.subheadline)
                        if let method = explanation.method {
                            LabeledContent("Explanation method", value: method)
                        }
                        if let rule = explanation.ruleId {
                            LabeledContent("Rule selected", value: rule)
                        }
                        if let forecastId = explanation.forecastId {
                            LabeledContent("Linked forecast", value: "#\(forecastId)")
                        }
                        if let updated = explanation.explanationTimestamp {
                            LabeledContent("Decision timestamp", value: DateParser.shortDate(updated))
                        }
                        if let model = explanation.modelName {
                            LabeledContent("Forecast model", value: "\(model) v\(explanation.modelVersion ?? "unspecified")")
                        }
                        if let mode = explanation.dataMode {
                            LabeledContent("Data mode", value: mode)
                        }

                        if let factors = explanation.factors {
                            ForEach(factors) { factor in
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text(factor.name).font(.subheadline.weight(.semibold))
                                        Spacer()
                                        Text(factor.effect)
                                            .font(.caption.bold())
                                            .foregroundStyle(AppTheme.primary)
                                    }
                                    Text(factor.valueDisplay)
                                        .font(.caption)
                                    Text(factor.detail)
                                        .font(.caption)
                                        .foregroundStyle(AppTheme.muted)
                                }
                                .padding(.vertical, 4)
                            }
                        }

                        if let gate = explanation.upstreamTransferGate {
                            Divider()
                            Text("Upstream TRANSFER / LOCAL / ABSTAIN explanation")
                                .font(.subheadline.bold())
                            StatusPill(
                                text: gate.status ?? "STATUS UNKNOWN",
                                kind: gate.status == "EXPLANATION_PROVIDED" ? .good : .warning
                            )
                            Text(gate.summary ?? "No upstream explanation summary was provided.")
                                .font(.caption)
                                .foregroundStyle(AppTheme.muted)
                            if let factors = gate.factors, !factors.isEmpty {
                                ForEach(factors) { factor in
                                    Text("\(factor.feature): \(factor.direction) · \(factor.contribution, specifier: "%.2f") \(factor.unit ?? "") · value \(factor.value?.description ?? "not supplied")")
                                        .font(.caption)
                                }
                            }
                        }
                    }
                } else {
                    Section("Why this decision?") {
                        Text("This result did not include a structured explanation trace.")
                            .foregroundStyle(AppTheme.muted)
                    }
                }
            }

            Section {
                Text("The default capacity and cost values are planning assumptions. Replace them with validated project/company values before relying on the recommendation.")
                    .font(.caption)
                    .foregroundStyle(AppTheme.muted)
            }
        }
        .scrollContentBackground(.hidden)
        .background(AppTheme.background)
        .navigationTitle("Legacy planner")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func run() async {
        isRunning = true
        defer { isRunning = false }

        result = await appState.runOptimization(
            currentChargers: currentChargers,
            maxAdditional: maxAdditional,
            capacity: capacity,
            chargerCost: chargerCost,
            unservedPenalty: unservedPenalty,
            overloadPenalty: overloadPenalty,
            alpha: alpha,
            riskWeight: riskWeight,
            uncertaintyThreshold: uncertaintyThreshold
        )
    }
}
