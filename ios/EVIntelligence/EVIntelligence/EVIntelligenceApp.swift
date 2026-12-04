import SwiftUI

@main
struct EVIntelligenceApp: App {
    @StateObject private var appState = AppState()
    @StateObject private var research = ResearchStore()
    @StateObject private var ku = KUStore()
    @StateObject private var site = SiteStore()
    @StateObject private var ops = OperationsStore()
    @StateObject private var mall = MallStore()
    @StateObject private var security = SecurityStore()     // v20.1 Security Center
    @StateObject private var platform = PlatformStore()     // v21.0 unified modules (all five workspaces)
    /// v20.0: "dark" (default — navy command-centre theme), "light" or "system". New key so the v20 default applies once.
    @AppStorage("appearance.v20") private var appearance = "dark"

    private var colorScheme: ColorScheme? {
        switch appearance {
        case "dark": return .dark
        case "system": return nil
        default: return .light
        }
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(appState)
                .environmentObject(research)
                .environmentObject(ku)
                .environmentObject(site)
                .environmentObject(ops)
                .environmentObject(mall)
                .environmentObject(security)
                .environmentObject(platform)
                .preferredColorScheme(colorScheme)
                .tint(DS.Palette.teal)
        }
    }
}
