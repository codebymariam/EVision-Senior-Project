import SwiftUI

struct RootView: View {
    @EnvironmentObject private var appState: AppState
    @EnvironmentObject private var research: ResearchStore
    @EnvironmentObject private var ku: KUStore
    @EnvironmentObject private var site: SiteStore
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var mall: MallStore
    @EnvironmentObject private var security: SecurityStore
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        Group {
            if appState.isAuthenticated {
                MainNavigation()
            } else {
                LoginView()
            }
        }
        .animation(.easeInOut(duration: 0.22), value: appState.isAuthenticated)
        .onChange(of: appState.isAuthenticated) { _, authenticated in
            if !authenticated {
                research.resetAll()
                ku.reset()
                site.reset()
                ops.reset()
                mall.reset()
                security.reset()
                platform.reset()
            } else {
                appState.selectedTab = .home
            }
        }
    }
}

/// v20 shell. iPad (regular width): a navy sidebar (full in landscape, icon rail in portrait) beside the screen.
/// iPhone / Split View (compact width): the standard tab bar.
private struct MainNavigation: View {
    @EnvironmentObject private var appState: AppState
    @EnvironmentObject private var research: ResearchStore
    @EnvironmentObject private var ku: KUStore
    @EnvironmentObject private var site: SiteStore
    @EnvironmentObject private var ops: OperationsStore
    @EnvironmentObject private var mall: MallStore
    @EnvironmentObject private var security: SecurityStore
    @EnvironmentObject private var platform: PlatformStore
    @Environment(\.horizontalSizeClass) private var sizeClass
    @State private var showResearch = false

    var body: some View {
        Group {
            if sizeClass == .regular {
                GeometryReader { geo in
                    HStack(spacing: 0) {
                        AppSidebar(selection: $appState.selectedTab, rail: geo.size.width < 1060,
                                   onResearch: { showResearch = true })
                        content(for: appState.selectedTab)
                            .id(appState.selectedTab)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                            .transition(.opacity)
                    }
                    .animation(.easeInOut(duration: 0.18), value: appState.selectedTab)
                }
                .background(DS.Palette.background.ignoresSafeArea())
            } else {
                // Compact width: four primary modules plus "More" (the remaining nine) — every module stays reachable.
                TabView(selection: compactSelection) {
                    ForEach(MainTab.compactPrimary) { tab in
                        content(for: tab)
                            .tag(tab)
                            .tabItem { Label(tab.title, systemImage: tab.symbol) }
                            .badge(tab == .alerts ? platform.alertCount : (tab == .security ? security.badgeCount : 0))
                    }
                    CompactMoreView()
                        .tag(MainTab.settings)
                        .tabItem { Label("More", systemImage: "ellipsis.circle") }
                }
                .tint(DS.Palette.teal)
            }
        }
        .sheet(isPresented: $showResearch) {
            NavigationStack {
                ResearchValidationView()
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { showResearch = false } } }
            }
        }
        .overlay(alignment: .top) {
            if let alert = appState.popupAlert {
                AlertPopupCard(
                    alert: alert,
                    onView: {
                        appState.selectedTab = .alerts
                        appState.dismissPopupAlert()
                    },
                    onDismiss: { appState.dismissPopupAlert() }
                )
                .frame(maxWidth: 430)
                .padding(.horizontal, DS.Spacing.m)
                .padding(.top, 64)
                .transition(.move(edge: .top).combined(with: .opacity))
                .zIndex(20)
            }
        }
        .animation(.spring(response: 0.36, dampingFraction: 0.86), value: appState.popupAlert)
        .onChange(of: appState.selectedTab) { _, _ in
            // "Done" / "Not completed" messages belong to the screen where the action happened.
            platform.actionMessage = nil; platform.actionError = nil
            ops.actionMessage = nil; ops.actionError = nil
        }
        .task {
            await appState.applySavedToken()
            appState.startAutoRefresh()
            security.startPolling()
            await platform.refreshWorkspace()
            await platform.refreshOps()                 // v21.1: starts / resumes the virtual site on the server
            await platform.refreshHome()
            await platform.refreshAlerts()
            platform.startOpsPolling()
            if appState.isSessionWorkspace {
                // v21.0: recorded historical sessions — nothing polls; the retired simulated Mall is never started.
            } else if appState.isExternalResearch {
                // The operator experience always opens on the virtual site; ACN / UrbanEV are reached from Research & Validation.
                research.selectDataset(.simulator)
                ops.setContext(.site)
                research.startPolling()
                site.startPolling()
                let siteStore = site
                ops.startPolling(seconds: { [weak siteStore] in siteStore?.control?.secondsPerHour ?? 5 })
            } else {
                ops.setContext(.ku(ku.campus))
                await ku.refresh(full: true)
                await ops.refreshOperations()
            }
        }
        .onChange(of: ku.campus) { _, campus in
            guard appState.isKU else { return }
            ops.setContext(.ku(campus))
            Task { await ops.refreshOperations() }
        }
        .onDisappear {
            appState.stopAutoRefresh()
            research.stopPolling()
            site.stopPolling()
            ops.stopPolling()
            mall.stopPolling()
            security.stopPolling()
            platform.stopOpsPolling()
        }
    }

    /// In compact width the tab bar shows four modules; any other selected module is reached through "More".
    private var compactSelection: Binding<MainTab> {
        Binding(get: { MainTab.compactPrimary.contains(appState.selectedTab) ? appState.selectedTab : .settings },
                set: { appState.selectedTab = $0 })
    }

    @ViewBuilder
    private func content(for tab: MainTab) -> some View {
        NavigationStack { ModuleContent(tab: tab) }
    }
}

/// The screen for one module — identical for all five workspaces.
struct ModuleContent: View {
    let tab: MainTab
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        screen
            // Runs each time a module opens (sidebar, tab bar or "More"): loads its recommendations straight away.
            .task(id: tab) { await platform.screenChanged(to: tab) }
    }

    @ViewBuilder private var screen: some View {
        switch tab {
        case .home: PlatformHomeView()
        case .activity: PlatformActivityView()
        case .insights: PlatformInsightsView()
        case .forecasting: PlatformForecastingView()
        case .infrastructure: PlatformInfrastructureView()
        case .decisions: PlatformDecisionsView()
        case .tariffs: PlatformTariffView()
        case .finance: PlatformFinanceView()
        case .sustainability: PlatformSustainabilityView()
        case .security: SecurityCenterView()
        case .securityLab: SecurityCenterView(startInLab: true)
        case .alerts: PlatformAlertsView()
        case .settings: PlatformSettingsView()
        }
    }
}

/// Compact-width "More": every module not in the tab bar.
private struct CompactMoreView: View {
    @EnvironmentObject private var app: AppState

    var body: some View {
        NavigationStack {
            List {
                ForEach(MainTab.groups, id: \.title) { g in
                    Section(g.title) {
                        ForEach(g.tabs.filter { !MainTab.compactPrimary.contains($0) }) { tab in
                            NavigationLink { ModuleContent(tab: tab) } label: { Label(tab.title, systemImage: tab.symbol) }
                        }
                    }
                }
            }
            .navigationTitle(app.organizationDisplayName)
        }
    }
}

// MARK: - Sidebar

struct AppSidebar: View {
    @Binding var selection: MainTab
    /// Icon-only rail (iPad portrait / narrow windows).
    let rail: Bool
    let onResearch: () -> Void
    @EnvironmentObject private var appState: AppState
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var security: SecurityStore

    var body: some View {
        VStack(alignment: rail ? .center : .leading, spacing: DS.Spacing.s) {
            brand
            if !rail { workspaceCard }
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: rail ? .center : .leading, spacing: 2) {
                    ForEach(MainTab.groups, id: \.title) { g in
                        if !rail {
                            Text(g.title.uppercased()).font(DS.Typography.micro).tracking(0.8)
                                .foregroundStyle(DS.Palette.inkTertiary)
                                .padding(.top, DS.Spacing.xs).padding(.leading, DS.Spacing.s)
                        } else {
                            Divider().padding(.vertical, 4)
                        }
                        ForEach(g.tabs) { tab in item(tab) }
                    }
                }
            }
            if appState.isExternalResearch {
                footerButton(title: "Research & Validation", symbol: "books.vertical", action: onResearch)
            }
            connection
            if !rail {
                Text(appState.accountEmail).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).lineLimit(1).truncationMode(.middle)
                    .padding(.horizontal, DS.Spacing.s)
            }
        }
        .padding(.horizontal, rail ? DS.Spacing.xs : DS.Spacing.m)
        .padding(.vertical, DS.Spacing.l)
        .frame(width: rail ? DS.Layout.sidebarCompactWidth : DS.Layout.sidebarWidth)
        .frame(maxHeight: .infinity, alignment: .top)
        .background(DS.Palette.chrome.ignoresSafeArea())
        .overlay(alignment: .trailing) { Rectangle().fill(DS.Palette.hairline).frame(width: 1).ignoresSafeArea() }
    }

    private var brand: some View {
        HStack(spacing: DS.Spacing.s) {
            Image("EVisionLogo")
                .resizable()
                .interpolation(.high)
                .scaledToFit()
                .frame(width: 36, height: 36)
                .clipShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                .accessibilityHidden(true)
            if !rail {
                VStack(alignment: .leading, spacing: 0) {
                    Text("EVision").font(.headline.weight(.bold)).foregroundStyle(DS.Palette.ink)
                    Text("Charging intelligence").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("EVision")
    }

    private var workspace: (symbol: String, tint: Color, tag: String, tone: StatusTone) {
        switch appState.organizationCode {
        case "OTHERCOMPANY": return ("globe", DS.Palette.blue, "RESEARCH & REPLAY", .info)
        case "MALL": return ("cart.fill", appState.workspaceTint, "HISTORICAL SESSIONS", .neutral)
        case "BUS_STATION": return ("bus.fill", appState.workspaceTint, "HISTORICAL SESSIONS", .neutral)
        case "GOV_AGENCY": return ("building.2.fill", appState.workspaceTint, "HISTORICAL SESSIONS", .neutral)
        default: return ("building.columns.fill", DS.Palette.teal, "MEASURED CAMPUS DATA", .healthy)
        }
    }

    private var workspaceCard: some View {
        let w = workspace
        let flag = WorkspaceOption.all.first(where: { $0.code == appState.organizationCode })?.flag ?? ""
        return HStack(spacing: DS.Spacing.s) {
            IconChip(symbol: w.symbol, tint: w.tint, size: 34)
            Text("\(flag) \(appState.organizationDisplayName)")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(DS.Palette.ink)
                .lineLimit(2)
                .minimumScaleFactor(0.85)
            Spacer(minLength: 0)
        }
        .padding(DS.Spacing.s)
        .background(DS.Palette.surface.opacity(0.7), in: RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.card, style: .continuous).strokeBorder(DS.Palette.hairline))
        .accessibilityElement(children: .combine)
    }

    private var alertCount: Int { platform.alertCount }

    private func item(_ tab: MainTab) -> some View {
        let selected = selection == tab
        let badge = tab == .alerts ? alertCount : (tab == .security ? security.badgeCount : 0)
        return Button {
            withAnimation(.snappy(duration: 0.2)) { selection = tab }
        } label: {
            HStack(spacing: DS.Spacing.s) {
                ZStack(alignment: .topTrailing) {
                    Image(systemName: tab.symbol)
                        .font(.system(size: 17, weight: selected ? .semibold : .regular))
                        .frame(width: 24, height: 24)
                    if rail && badge > 0 {
                        Circle().fill(DS.Palette.red).frame(width: 8, height: 8).offset(x: 3, y: -2)
                    }
                }
                if !rail {
                    Text(tab.title).font(DS.Typography.body.weight(selected ? .semibold : .medium))
                    Spacer(minLength: 0)
                    if badge > 0 {
                        Text("\(badge)")
                            .font(.caption2.weight(.bold))
                            .monospacedDigit()
                            .foregroundStyle(.white)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(DS.Palette.red, in: Capsule())
                    }
                }
            }
            .foregroundStyle(selected ? DS.Palette.ink : DS.Palette.inkSecondary)
            .padding(.horizontal, rail ? 0 : DS.Spacing.s)
            .frame(maxWidth: .infinity, minHeight: 40, alignment: rail ? .center : .leading)
            .background(
                RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                    .fill(selected ? DS.Palette.tealSoft : Color.clear)
            )
            .overlay(alignment: .leading) {
                if selected && !rail {
                    Capsule().fill(DS.Palette.teal).frame(width: 3, height: 20).offset(x: -DS.Spacing.xs)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(badge > 0 ? "\(tab.title), \(badge) active alerts" : tab.title)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var connection: some View {
        let online = appState.isOnline
        return HStack(spacing: DS.Spacing.xs) {
            Circle().fill(online ? DS.Palette.emerald : DS.Palette.red).frame(width: 8, height: 8)
            if !rail {
                Text(online ? "Backend connected" : "Backend unreachable")
                    .font(.caption)
                    .foregroundStyle(DS.Palette.inkSecondary)
                Spacer(minLength: 0)
            }
        }
        .padding(.horizontal, rail ? 0 : DS.Spacing.s)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(online ? "Backend connected" : "Backend unreachable")
    }

    private func footerButton(title: String, symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: DS.Spacing.s) {
                Image(systemName: symbol).font(.system(size: 16)).frame(width: 24)
                if !rail {
                    Text(title).font(.footnote.weight(.medium)).lineLimit(1).truncationMode(.middle)
                    Spacer(minLength: 0)
                }
            }
            .foregroundStyle(DS.Palette.inkSecondary)
            .padding(.horizontal, rail ? 0 : DS.Spacing.s)
            .frame(maxWidth: .infinity, minHeight: 40, alignment: rail ? .center : .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
    }
}

// LoginView lives in Screens/LoginView.swift (v20 redesign).
