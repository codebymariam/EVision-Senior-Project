import SwiftUI

/// v19.0: secondary area for research methods, model diagnostics, validation studies and provenance.
/// Reached from Settings. The four main tabs stay focused on operating and planning charging infrastructure.
struct ResearchValidationView: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var research: ResearchStore
    @EnvironmentObject private var site: SiteStore
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        List {
            Section {
                Text("Methods, model diagnostics and validation studies behind EVision. Operators normally don't need these screens; they support review, audit and the SDP report.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
            }
            if app.isExternalResearch {
                Section("Virtual site — forecasting and decision diagnostics") {
                    NavigationLink {
                        SiteInsightsView()
                            .task { site.startPolling() }
                    } label: {
                        row("Forecast model, trust rule, target-hour analysis", "Model performance vs seasonal baselines · adapted trust rule · one-hour CVaR research demonstration · audit records", "function")
                    }
                    NavigationLink {
                        ScrollView { ResearchValidationIntro().padding(DS.Spacing.l) }.background(DS.Palette.background)
                    } label: {
                        row("About the simulated data source", "How the virtual site's synthetic readings are generated", "cpu")
                    }
                }
                Section("Historical validation datasets") {
                    Button {
                        research.selectDataset(.acn)
                        app.selectedTab = .home
                        dismiss()
                    } label: {
                        row("Open ACN replay & UrbanEV trust study", "Switches the four tabs to the research datasets. Use “Virtual Charging Site” at the top to return.", "books.vertical")
                    }
                }
            } else {
                Section("KU forecasting diagnostics") {
                    NavigationLink {
                        KUInsightsView(researchMode: true)
                    } label: {
                        row("Model Lab, explanations, vintages, provenance", "Candidate models, validation, forecast changes, forecast-run provenance and exports", "function")
                    }
                    NavigationLink {
                        EvidenceView()
                    } label: {
                        row("Evidence & methodology", "Evidence ladder, data scopes and labels", "doc.text.magnifyingglass")
                    }
                }
                Section("Research studies") {
                    NavigationLink {
                        KUTransferResearchView()
                    } label: {
                        row("Transfer learning & data scarcity (E1–E4)", "Main pseudo-new sites · Norway replication · frozen rule · SAN comparison", "arrow.triangle.branch")
                    }
                }
            }
        }
        .navigationTitle("Research & Validation")
    }

    private func row(_ title: String, _ detail: String, _ symbol: String) -> some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: symbol).foregroundStyle(DS.Palette.teal).frame(width: 24)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                Text(detail).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
