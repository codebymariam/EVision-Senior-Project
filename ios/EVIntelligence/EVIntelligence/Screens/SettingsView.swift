import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var appState: AppState
    @EnvironmentObject private var research: ResearchStore
    @Environment(\.dismiss) private var dismiss
    @State private var testing = false
    @AppStorage("appearance.v20") private var appearance = "dark"

    var body: some View {
        Form {
            Section("Signed in") {
                LabeledContent("Environment", value: appState.organizationDisplayName)
                LabeledContent("Email", value: appState.accountEmail)
                LabeledContent("Database", value: appState.databaseLabel)
                LabeledContent("Internal routing site ID", value: appState.siteId)
            }

            Section {
                TextField("http://<Mac LAN IP>:8000", text: $appState.apiBaseURL)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
                    .autocorrectionDisabled()
                    .font(.body.monospaced())
                Button {
                    Task {
                        testing = true
                        await appState.refreshAll()
                        if appState.isExternalResearch { await research.refresh(full: true) }
                        testing = false
                    }
                } label: {
                    HStack {
                        Text("Test connection")
                        Spacer()
                        if testing { ProgressView() }
                    }
                }
                HStack {
                    Text("Status")
                    Spacer()
                    StatusBadge(text: appState.isOnline ? "CONNECTED" : "NOT CONNECTED",
                                tone: appState.isOnline ? .healthy : .critical)
                }
                if let error = appState.lastError {
                    Text(error).font(.caption).foregroundStyle(DS.Palette.red)
                }
            } header: {
                Text("Server URL")
            } footer: {
                Text("Physical iPad: put the Mac and iPad on the same Wi-Fi, start EVision on the Mac by double-clicking EVision.command (it prints the Physical iPad URL), and enter http://<MAC_LAN_IP>:8000 (find it with: ipconfig getifaddr en0). 127.0.0.1 only works in the iOS Simulator. iPadOS asks for Local Network permission the first time — tap Allow (Settings → Privacy & Security → Local Network → EVision).")
            }

            Section {
                Picker("Appearance", selection: $appearance) {
                    Text("Light").tag("light")
                    Text("Dark").tag("dark")
                    Text("Match system").tag("system")
                }
            } header: {
                Text("Display")
            } footer: {
                Text("Dark (navy) is the default. Light is a blue-white theme; Match system follows the iPad's own setting.")
            }

            // v21.0: the retired simulated-Mall settings are no longer shown; Research & Validation belongs to External Research.
            if appState.isExternalResearch {
            Section {
                NavigationLink {
                    ResearchValidationView()
                } label: {
                    Label("Research & Validation", systemImage: "books.vertical")
                }
            } footer: {
                Text("Model diagnostics, validation studies, research datasets and provenance — kept out of the main operator screens.")
            }
            }

            // Only the labels this workspace can show. The list used to describe the retired fictional Mall simulator
            // ("sessions, energy, money and CO₂e are simulated") to every workspace, including the real-data Mall.
            Section("Data labels used in this workspace") {
                if appState.isSessionWorkspace {
                    LabeledContent("HISTORICAL RECORDED SESSION", value: "Sessions recorded at this workspace's posts in the published Jiaxing (China) dataset, Dec 2019 – Dec 2021")
                    LabeledContent("VIRTUAL OPERATIONS · SIMULATED", value: "The live virtual site: arrivals follow the recorded hour-of-week pattern and each session copies a recorded one — never measured")
                } else if appState.isExternalResearch {
                    LabeledContent("VIRTUAL OPERATIONS · SIMULATED", value: "The live virtual site: eight virtual 22 kW chargers following the ACN Caltech hour-of-week profile")
                    LabeledContent("SIMULATED SITE", value: "Research site simulator — readings from a simulated data source")
                    LabeledContent("REPLAYED EXTERNAL", value: "Historical ACN replay")
                    LabeledContent("SOURCE CLOCK · TZ UNVERIFIED", value: "UrbanEV export")
                } else {
                    LabeledContent("KU MONTHLY MEASURED", value: "Facilities meter months")
                    LabeledContent("KU MONTHLY HISTORICAL REPLAY", value: "Hold-out months revealed one by one")
                    LabeledContent("KU SIMULATED FUTURE", value: "Synthetic months — never measured")
                    LabeledContent("KU SMAPPEE", value: "Campus logger readings show connection status separately from monthly data and virtual operations")
                    LabeledContent("VIRTUAL OPERATIONS · SIMULATED", value: "The live virtual site: the six metered chargers with an assumed campus day profile, never mixed with the meter months")
                }
                LabeledContent("FORECAST", value: "Statistical forecast for one specific hour or month, with its likely range")
                LabeledContent("SCENARIO", value: "Operator-defined future assumptions — not a forecast or measurement")
            }

            Section {
                Button("Sign out", role: .destructive) {
                    dismiss()
                    appState.logout()
                }
            }
        }
        .navigationTitle("Account & settings")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("Done") { dismiss() }
            }
        }
    }
}
