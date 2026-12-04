import Charts
import SwiftUI

/// Team 2 infrastructure planning for External Research. Every run is a new,
/// append-only decision record with its own scenario ID and explicit,
/// classified assumptions. Results are CONDITIONAL RESEARCH RESULTS.
struct ResearchPlanningView: View {
    @EnvironmentObject private var research: ResearchStore
    @Environment(\.dismiss) private var dismiss

    @State private var profileId: String = "RESEARCH_SCENARIO_8x22KW"
    @State private var useCustom = false
    @State private var customChargers = 4
    @State private var customRatedKw = 11.0
    @State private var customAvailability = 0.9
    @State private var customMaxAdditional = 6
    @State private var customFeederOn = false
    @State private var customFeederKw = 60.0
    @State private var capital = 2.0
    @State private var penalty = 1.0
    @State private var eventPenalty = 0.0
    @State private var method = "cvar"
    @State private var alpha = 0.90
    @State private var riskWeight = 0.25
    @State private var basis = "calibrated_interval"
    @State private var weights = "legacy_0.2_0.6_0.2"
    @State private var threshold = 0.60

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                inputSummary
                if research.dataset == .acn {
                    EmptyStateView(symbol: "nosign", title: "Planning unavailable for ACN",
                                   message: "ACN transfer and investment decisions are UNAVAILABLE in the research data. Switch to UrbanEV Trust Study or Simulator.")
                        .dsCard()
                } else {
                    infrastructureCard
                    costCard
                    riskCard
                    runButton
                    if let error = research.planningError {
                        WarningBanner(tone: .critical, title: "Planning request rejected", message: error)
                    }
                    if let run = research.latestRun {
                        resultSection(run)
                    }
                }
            }
            .padding(DS.Spacing.l)
            .frame(maxWidth: 980)
            .frame(maxWidth: .infinity)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Infrastructure planner")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
        }
        .task { await research.loadProfiles() }
    }

    // MARK: Inputs

    private var inputSummary: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                EvidenceModeBadge(mode: research.dataset.mode)
                Spacer()
                Text(research.dataset.title).font(DS.Typography.meta.weight(.semibold))
            }
            switch research.dataset {
            case .urbanev:
                KeyValueRow(label: "Zone · history · task", value: "\(research.urbanZone) · \(research.urbanHistory) d · \(research.urbanTask)")
                KeyValueRow(label: "Forecast origin (source clock)", value: research.currentOrigin ?? "—", mono: true)
                if let record = research.urbanRecord.value {
                    TrustDecisionCard(action: record.gate.trustAction, status: record.gate.status, compact: true)
                    if record.gate.trustAction == "ABSTAIN" {
                        WarningBanner(tone: .warning, title: "Trust gate: ABSTAIN",
                                      message: "Planning will record MONITOR / REVIEW without optimizing on an untrusted forecast. INVEST cannot be issued.")
                    }
                }
            case .simulator:
                KeyValueRow(label: "Forecast", value: "Latest simulator forecast · \(Fmt.horizon(research.horizon))")
                HorizonPicker(selection: research.horizon) { research.setHorizon($0) }
                WarningBanner(tone: .warning, title: "Synthetic data, no trust evaluation",
                              message: "Simulator runs are software tests. INVEST is not issued; realized loss/regret is computed when the target hour is simulated.")
            case .acn:
                EmptyView()
            }
        }
        .dsCard()
    }

    private var profiles: [InfrastructureProfile] { research.planningProfiles.value?.profiles ?? [] }

    private var infrastructureCard: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                SectionHeader("Infrastructure scenario", subtitle: "External Research infrastructure is SCENARIO evidence, never verified", symbol: "ev.charger")
                InfrastructureEvidenceBadge(status: "SCENARIO")
            }
            Toggle("Enter a custom scenario", isOn: $useCustom).tint(DS.Palette.teal)
            if useCustom {
                Stepper("Current chargers: \(customChargers)", value: $customChargers, in: 0...200)
                Stepper("Maximum additions: \(customMaxAdditional)", value: $customMaxAdditional, in: 0...100)
                numberField("Rated power per charger (kW)", value: $customRatedKw)
                VStack(alignment: .leading) {
                    Text("Availability within the hour: \(Fmt.percent(customAvailability))").font(DS.Typography.meta)
                    Slider(value: $customAvailability, in: 0.1...1.0, step: 0.05).tint(DS.Palette.teal)
                }
                Toggle("Declare a feeder limit (SCENARIO)", isOn: $customFeederOn).tint(DS.Palette.teal)
                if customFeederOn {
                    numberField("Feeder limit (kW nameplate)", value: $customFeederKw)
                }
            } else {
                Picker("Profile", selection: $profileId) {
                    ForEach(profiles) { profile in Text(profile.displayName).tag(profile.profileId) }
                }
                .pickerStyle(.menu)
                if let profile = profiles.first(where: { $0.profileId == profileId }) {
                    Text(profile.evidenceScope ?? "").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    HStack {
                        MetricTile(label: "Chargers (scenario)", value: profile.currentChargers.map { "\($0)" } ?? "Not set")
                        MetricTile(label: "Rated", value: Fmt.kwh(profile.chargerRatedKw), unit: "kW")
                        MetricTile(label: "Availability", value: Fmt.percent(profile.availabilityFactor))
                        MetricTile(label: "Feeder", value: profile.feederLimitKw.map { Fmt.kwh($0, digits: 0) } ?? "UNKNOWN",
                                   unit: profile.feederLimitKw == nil ? nil : "kW")
                    }
                }
            }
            Text("Hourly capacity = chargers × rated kW × availability × 1 h (kW → kWh in one hour). Energy forecasts are never converted into instantaneous kW.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private var costCard: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack {
                SectionHeader("Cost assumptions", subtitle: "NORMALIZED sensitivity units for the same one-hour evaluation window", symbol: "scalemass")
                StatusBadge(text: "SENSITIVITY", tone: .warning)
            }
            numberField("Capital per added charger (normalized, allocated to the hour)", value: $capital)
            numberField("Unserved-energy penalty (normalized per kWh)", value: $penalty)
            numberField("Shortfall event penalty (normalized per event)", value: $eventPenalty)
            Text("No verified currency costs exist for these datasets; AED values are not accepted here.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private var riskCard: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            SectionHeader("Planning method and risk", symbol: "gauge.with.dots.needle.67percent")
            Picker("Primary method", selection: $method) {
                Text("Deterministic P50").tag("deterministic")
                Text("Stochastic").tag("stochastic")
                Text("CVaR").tag("cvar")
            }
            .pickerStyle(.segmented)
            Picker("CVaR alpha", selection: $alpha) {
                Text("α 0.80").tag(0.80)
                Text("α 0.90").tag(0.90)
                Text("α 0.95").tag(0.95)
            }
            .pickerStyle(.segmented)
            VStack(alignment: .leading) {
                Text("Risk weight λ: \(Fmt.number(riskWeight))").font(DS.Typography.meta)
                Slider(value: $riskWeight, in: 0...2, step: 0.05).tint(DS.Palette.teal)
            }
            Picker("Scenario points", selection: $basis) {
                Text("Calibrated interval + P50").tag("calibrated_interval")
                Text("Raw P10/P50/P90").tag("raw_quantiles")
            }
            .pickerStyle(.segmented)
            Picker("Scenario weights", selection: $weights) {
                Text("0.2 / 0.6 / 0.2 (ILLUSTRATIVE)").tag("legacy_0.2_0.6_0.2")
                Text("0.3 / 0.4 / 0.3 (SENSITIVITY)").tag("swanson_0.3_0.4_0.3")
            }
            .pickerStyle(.menu)
            VStack(alignment: .leading) {
                Text("MONITOR if interval width / P50 > \(Fmt.number(threshold)) (ILLUSTRATIVE)").font(DS.Typography.meta)
                Slider(value: $threshold, in: 0.1...3.0, step: 0.05).tint(DS.Palette.teal)
            }
            Text("Three scenario points are a marginal single-hour approximation, not a calibrated joint distribution or a daily path.")
                .font(.caption).foregroundStyle(DS.Palette.inkTertiary)
        }
        .dsCard()
    }

    private var runButton: some View {
        Button {
            Task { await research.runPlanning(makeRequest()) }
        } label: {
            HStack {
                if research.isPlanning { ProgressView().tint(.white) }
                Label("Run planning", systemImage: "play.fill").font(DS.Typography.body.weight(.semibold))
            }
            .frame(maxWidth: .infinity, minHeight: DS.Layout.minTouch)
        }
        .buttonStyle(.borderedProminent)
        .tint(DS.Palette.tealDeep)
        .disabled(research.isPlanning || (research.dataset == .urbanev && research.currentOrigin == nil))
    }

    private func makeRequest() -> PlanningRunRequest {
        var request = PlanningRunRequest(
            datasetId: research.dataset.rawValue,
            capitalCostPerAddedCharger: capital,
            unservedPenaltyPerKwh: penalty,
            shortfallEventPenalty: eventPenalty,
            cvarAlpha: alpha,
            riskWeight: riskWeight,
            scenarioBasis: basis,
            scenarioWeights: weights,
            monitorWidthRatioThreshold: threshold,
            optimizerMethod: method
        )
        if research.dataset == .urbanev, let origin = research.currentOrigin {
            request.urbanev = .init(zone: research.urbanZone, historyDays: research.urbanHistory, task: research.urbanTask, origin: origin)
        }
        if research.dataset == .simulator {
            request.simulator = .init(horizonHours: research.horizon)
        }
        if useCustom {
            request.customProfile = .init(displayName: "Custom research scenario", currentChargers: customChargers,
                                          chargerRatedKw: customRatedKw, availabilityFactor: customAvailability,
                                          maxAdditionalChargers: customMaxAdditional, feederLimitKw: customFeederOn ? customFeederKw : nil)
        } else {
            request.infrastructureProfileId = profileId
        }
        return request
    }

    private func numberField(_ label: String, value: Binding<Double>) -> some View {
        HStack {
            Text(label).font(DS.Typography.meta).foregroundStyle(DS.Palette.ink)
            Spacer()
            TextField("value", value: value, format: .number)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: 120)
                .padding(DS.Spacing.xs)
                .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control - 3, style: .continuous))
        }
    }

    // MARK: Result

    @ViewBuilder
    private func resultSection(_ run: DecisionRun) -> some View {
        InfrastructureDecisionCard(run: run, emptyMessage: "")
        if !run.warnings.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Warnings", symbol: "exclamationmark.triangle")
                ForEach(Array(run.warnings.enumerated()), id: \.offset) { _, warning in
                    Label(warning, systemImage: "exclamationmark.circle").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
            .dsCard()
        }
        methodComparison(run)
        if !run.candidateActions.isEmpty { candidateChart(run) }
        if let realized = research.latestRealized { realizedCard(realized) }
        registry(run)
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            SectionHeader("Decision provenance", symbol: "point.3.connected.trianglepath.dotted")
            KeyValueRow(label: "decision_run_id", value: run.decisionRunId, mono: true)
            KeyValueRow(label: "planning_scenario_id", value: run.planningScenarioId, mono: true)
            KeyValueRow(label: "Infrastructure profile", value: run.infrastructureProfileId, mono: true)
            KeyValueRow(label: "Upstream trust action", value: run.trustAction)
            KeyValueRow(label: "Target kind", value: run.targetKind)
            KeyValueRow(label: "Input checksum", value: String(run.inputChecksum.prefix(16)) + "…", mono: true)
            KeyValueRow(label: "App version", value: run.appVersion)
        }
        .dsCard()
    }

    private func methodComparison(_ run: DecisionRun) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Deterministic vs stochastic vs CVaR", subtitle: "Same candidate set and assumptions", symbol: "rectangle.split.3x1")
            if run.methodResults.isEmpty {
                Text("No optimization was run (\(run.actionRuleId)).").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: DS.Spacing.xs) {
                    GridRow {
                        Text("Method").foregroundStyle(DS.Palette.inkSecondary)
                        Text("Total chargers").foregroundStyle(DS.Palette.inkSecondary)
                        Text("Objective").foregroundStyle(DS.Palette.inkSecondary)
                        Text("E[shortfall] kWh").foregroundStyle(DS.Palette.inkSecondary)
                        Text("CVaR(recourse)").foregroundStyle(DS.Palette.inkSecondary)
                    }
                    ForEach(["deterministic", "stochastic", "cvar"], id: \.self) { name in
                        GridRow {
                            Text(name.uppercased()).fontWeight(name == run.optimizerMethod ? .bold : .regular)
                            if let result = run.result(name) {
                                Text("\(result.selectedTotalChargers) (+\(result.selectedAddedChargers))")
                                Text(Fmt.number(result.objective))
                                Text(Fmt.number(result.expectedShortfallKwh))
                                Text(Fmt.number(result.cvarRecourse))
                            } else {
                                Text("INFEASIBLE")
                                Text("—")
                                Text("—")
                                Text("—")
                            }
                        }
                    }
                }
                .font(DS.Typography.meta.monospacedDigit())
            }
        }
        .dsCard()
    }

    private func candidateChart(_ run: DecisionRun) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Candidate actions", subtitle: "Objective (\(run.optimizerMethod.uppercased())) by total chargers; grey = infeasible", symbol: "chart.bar")
            Chart(run.candidateActions) { candidate in
                BarMark(
                    x: .value("Total chargers", "\(candidate.totalChargers)"),
                    y: .value("Objective", run.optimizerMethod == "cvar" ? candidate.objectiveCvar : candidate.objectiveExpected)
                )
                .foregroundStyle(candidate.feasible ? DS.Palette.forecast : DS.Palette.gray.opacity(0.4))
            }
            .chartYAxisLabel("normalized units", position: .leading)
            .dsChartFrame(compact: true)
        }
        .dsCard()
    }

    private func realizedCard(_ realized: RealizedOutcome) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Realized planning loss", subtitle: realized.label, symbol: "checkmark.circle")
            if realized.status == "EVALUATED" {
                HStack {
                    MetricTile(label: "Simulated observed", value: Fmt.kwh(realized.observedKwh, digits: 2), unit: "kWh")
                    MetricTile(label: "Realized loss", value: Fmt.number(realized.realizedLoss))
                    MetricTile(label: "Oracle loss", value: Fmt.number(realized.oracleLoss), caption: "Ex-post reference")
                    MetricTile(label: "Regret", value: Fmt.number(realized.regret))
                }
            } else {
                Text(realized.status.replacingOccurrences(of: "_", with: " ")).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let run = research.latestRun {
                Button("Check again") { Task { await research.loadRealized(run.decisionRunId) } }
                    .buttonStyle(.bordered)
            }
        }
        .dsCard()
    }

    private func registry(_ run: DecisionRun) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            SectionHeader("Parameter registry", subtitle: "Every assumption with its evidence class", symbol: "list.bullet.clipboard")
            ForEach(run.parameterRegistry) { entry in
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(entry.parameter.replacingOccurrences(of: "_", with: " ")).font(DS.Typography.meta.weight(.semibold))
                        Text("\(entry.value?.description ?? "—") · \(entry.unit)").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                    Spacer()
                    InfrastructureEvidenceBadge(status: entry.classification)
                }
                .padding(.vertical, 2)
            }
        }
        .dsCard()
    }
}
