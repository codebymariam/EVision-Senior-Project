import SwiftUI

// MARK: - Login screen (v20.0.9 user-selected EV charging skyline)
//
// Sign-in still goes through `AppState.login(email:password:organization:)`. The workspace selector writes
// `lastOrganization` (KU / OTHERCOMPANY / MALL / BUS_STATION / GOV_AGENCY), which routes the account to its own workspace
// databases. No credentials are stored or pre-filled here. Nothing on this screen shows data: the brand panel
// includes decorative artwork.
//
// Layout fits every iPad size and orientation: the content sits inside the safe area in a ScrollView (nothing is
// clipped at the top in landscape), the brand panel collapses to a compact header in portrait / narrow windows, and
// optional copy is dropped on short screens.

struct LoginView: View {
    @EnvironmentObject private var appState: AppState
    @AppStorage("lastOrganization") private var organization = "OTHERCOMPANY"
    @State private var email = ""
    @State private var password = ""
    @State private var showPassword = false
    @State private var showConnection = false
    @State private var connection: ConnectionCheck = .idle
    @FocusState private var focusedField: LoginField?

    var body: some View {
        GeometryReader { geo in
            let wide = geo.size.width >= 900 && geo.size.width > geo.size.height * 1.05
            let short = geo.size.height < 760
            ScrollViewReader { proxy in
                ScrollView {
                    Group {
                        if wide {
                            wideLayout(size: geo.size, short: short)
                        } else {
                            stackedLayout(size: geo.size, short: short)
                        }
                    }
                    .frame(maxWidth: .infinity)
                    .frame(minHeight: geo.size.height)
                }
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: focusedField) { _, field in
                    guard field != nil else { return }
                    withAnimation(.easeInOut(duration: 0.25)) { proxy.scrollTo(LoginAnchor.card, anchor: .center) }
                }
            }
        }
        .background(LoginBackground().ignoresSafeArea())
        .environment(\.colorScheme, .dark)   // the sign-in page is always the navy brand canvas
        .onChange(of: organization) { _, _ in appState.loginError = nil; appState.loginErrorKind = nil }
        .onChange(of: appState.apiBaseURL) { _, _ in connection = .idle }
    }

    // MARK: Layouts

    private func wideLayout(size: CGSize, short: Bool) -> some View {
        let cardWidth = min(max(size.width * 0.38, 400), 470)
        return HStack(alignment: .top, spacing: 48) {
            // Keep the branding above the car and charging station, which are deliberately
            // composed in the lower-left of the user-selected background photograph.
            LoginBrandPanel(compact: false, short: short)
                .frame(maxWidth: 560, alignment: .leading)
                .padding(.top, short ? 12 : 24)
            Spacer(minLength: 0)
            VStack(spacing: 14) {
                signInCard.frame(width: cardWidth).id(LoginAnchor.card)
                LoginFooterNote().frame(width: cardWidth, alignment: .leading)
            }
            .padding(.top, short ? 0 : 36)
        }
        .padding(.horizontal, 56)
        .padding(.vertical, short ? 24 : 40)
    }

    private func stackedLayout(size: CGSize, short: Bool) -> some View {
        VStack(spacing: short ? 18 : 26) {
            LoginBrandPanel(compact: true, short: short)
                .frame(maxWidth: 560)
            signInCard
                .frame(maxWidth: 520)
                .id(LoginAnchor.card)
            LoginFooterNote(centered: true)
        }
        .padding(.horizontal, 24)
        .padding(.vertical, short ? 20 : 32)
    }

    // MARK: Sign-in card

    private var signInCard: some View {
        VStack(alignment: .leading, spacing: 18) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Sign in")
                    .font(.system(.title, design: .rounded).weight(.bold))
                    .foregroundStyle(LoginPalette.navy)
                    .accessibilityAddTraits(.isHeader)
                Text("Choose one of five workspaces. Each has its own login, its own data and its own security records.")
                    .font(.subheadline)
                    .foregroundStyle(LoginPalette.body)
                    .fixedSize(horizontal: false, vertical: true)
            }

            WorkspaceSelector(selection: $organization)

            VStack(spacing: 12) {
                LoginInputField(symbol: "envelope") {
                    TextField(placeholderEmail, text: $email)
                        .textInputAutocapitalization(.never)
                        .keyboardType(.emailAddress)
                        .autocorrectionDisabled()
                        .textContentType(.username)
                        .submitLabel(.next)
                        .focused($focusedField, equals: .email)
                        .onSubmit { focusedField = .password }
                        .accessibilityLabel("Email")
                }
                LoginInputField(symbol: "lock") {
                    Group {
                        if showPassword {
                            TextField("Password", text: $password)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        } else {
                            SecureField("Password", text: $password)
                        }
                    }
                    .textContentType(.password)
                    .submitLabel(.go)
                    .focused($focusedField, equals: .password)
                    .onSubmit(signIn)
                    .accessibilityLabel("Password")
                } trailing: {
                    Button {
                        let wasFocused = focusedField == .password
                        showPassword.toggle()
                        if wasFocused { focusedField = .password }
                    } label: {
                        Image(systemName: showPassword ? "eye.slash" : "eye")
                            .font(.body)
                            .foregroundStyle(LoginPalette.icon)
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(showPassword ? "Hide password" : "Show password")
                }
            }

            if let message = appState.loginError {
                LoginErrorBanner(kind: appState.loginErrorKind ?? .server, message: message) {
                    withAnimation(.easeInOut(duration: 0.2)) { showConnection = true }
                    Task { await testConnection() }
                }
                .transition(.opacity.combined(with: .move(edge: .top)))
            }

            Button(action: signIn) {
                HStack(spacing: 10) {
                    if appState.isLoggingIn {
                        ProgressView().tint(.white)
                        Text("Signing in…")
                    } else {
                        Text("Sign in to \(workspaceShortName)")
                        Image(systemName: "arrow.right")
                    }
                }
                .font(.headline)
                .frame(maxWidth: .infinity, minHeight: 52)
            }
            .buttonStyle(GradientCapsuleButtonStyle(enabled: canSubmit))
            .disabled(!canSubmit)
            .accessibilityHint(canSubmit ? "" : "Enter your email and password first")

            ServerConnectionPanel(
                baseURL: $appState.apiBaseURL,
                expanded: $showConnection,
                state: connection,
                onTest: { Task { await testConnection() } }
            )
        }
        .padding(28)
        .background(
            RoundedRectangle(cornerRadius: 26, style: .continuous)
                .fill(LoginPalette.card)
                .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 26, style: .continuous))
        )
        .overlay(RoundedRectangle(cornerRadius: 26, style: .continuous).strokeBorder(LoginPalette.cardBorder, lineWidth: 1))
        .shadow(color: Color.black.opacity(0.45), radius: 40, x: 0, y: 24)
        .animation(.easeInOut(duration: 0.2), value: appState.loginError)
    }

    private var placeholderEmail: String { WorkspaceOption.find(organization).email }

    private var workspaceShortName: String { WorkspaceOption.find(organization).shortName }

    private var canSubmit: Bool {
        !email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !password.isEmpty && !appState.isLoggingIn
    }

    private func signIn() {
        guard canSubmit else { return }
        focusedField = nil
        Task { _ = await appState.login(email: email, password: password, organization: organization) }
    }

    /// Unauthenticated GET <server>/health — the same public endpoint EVision.command waits for.
    private func testConnection() async {
        connection = .checking
        let base = appState.apiBaseURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let root = URL(string: base), root.scheme != nil, root.host != nil else {
            connection = .failed("That is not a valid address. Use http://127.0.0.1:8000 in the Simulator or http://<Mac LAN IP>:8000 on an iPad.")
            return
        }
        var request = URLRequest(url: root.appendingPathComponent("health"))
        request.timeoutInterval = 5
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            guard (200..<300).contains(status) else {
                connection = .failed("The server answered with HTTP \(status). Check the EVision.command window or logs/backend.log on the Mac.")
                return
            }
            // /health identifies the EVision copy. An older copy still running on this address is the usual
            // cause of "incorrect password" (each copy has its own local .env credentials).
            let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            let release = json?["release"] as? String ?? ""
            if json?["service"] as? String == "EVision" {
                if let dbs = json?["databases"] as? [String: Any], dbs[organization] == nil {
                    connection = .warning("Reachable, but this EVision backend (\(release)) has no \(workspaceShortName) workspace. Start EVision 21.0 on the Mac.")
                } else {
                    connection = .reachable
                }
            } else if json?["api"] as? String == "healthy" {
                connection = .warning("Reachable, but this is an older EVision backend (before 19.2). If sign-in says the password is wrong, an old copy may still be running: on the Mac run ./EVision.command status, then stop the old copy.")
            } else {
                connection = .failed("Something answers at this address, but it is not an EVision server.")
            }
        } catch {
            connection = .failed("No answer from \(base). Make sure EVision.command is running on the Mac and the address is correct.")
        }
    }
}

private enum LoginField: Hashable { case email, password }
private enum LoginAnchor: Hashable { case card }

enum ConnectionCheck: Equatable {
    case idle, checking, reachable
    case warning(String)
    case failed(String)
}

// MARK: - Palette (navy brand canvas; text colours keep ≥ 4.5:1 on the card)

enum LoginPalette {
    static let canvasTop = Color(red: 0.020, green: 0.039, blue: 0.090)
    static let canvasBottom = Color(red: 0.035, green: 0.075, blue: 0.157)
    static let navy = Color(red: 0.94, green: 0.96, blue: 0.99)          // primary text on the navy canvas
    static let body = Color(red: 0.71, green: 0.76, blue: 0.85)
    static let muted = Color(red: 0.56, green: 0.62, blue: 0.73)
    static let icon = Color(red: 0.62, green: 0.68, blue: 0.80)
    static let hairline = Color.white.opacity(0.10)
    static let field = Color.white.opacity(0.06)
    static let fieldBorder = Color.white.opacity(0.14)
    static let card = Color(red: 0.055, green: 0.090, blue: 0.170).opacity(0.78)
    static let cardBorder = Color.white.opacity(0.12)
    static let blue = Color(red: 0.31, green: 0.55, blue: 1.0)
    static let cyan = Color(red: 0.13, green: 0.83, blue: 0.93)
    static let teal = Color(red: 0.18, green: 0.83, blue: 0.75)
    static let emerald = Color(red: 0.29, green: 0.87, blue: 0.60)
    static let violet = Color(red: 0.66, green: 0.55, blue: 0.98)
    static let selectedFill = Color(red: 0.31, green: 0.55, blue: 1.0).opacity(0.16)
    static let red = Color(red: 0.98, green: 0.44, blue: 0.52)
    static let redSoft = Color(red: 0.98, green: 0.44, blue: 0.52).opacity(0.14)
    static let amber = Color(red: 0.98, green: 0.75, blue: 0.14)
    static let amberSoft = Color(red: 0.98, green: 0.75, blue: 0.14).opacity(0.14)
    static let green = Color(red: 0.29, green: 0.87, blue: 0.60)

    static let action = LinearGradient(colors: [Color(red: 0.16, green: 0.42, blue: 0.98), Color(red: 0.05, green: 0.62, blue: 0.86), Color(red: 0.06, green: 0.70, blue: 0.62)],
                                       startPoint: .leading, endPoint: .trailing)
    static let accentText = LinearGradient(colors: [cyan, teal, emerald], startPoint: .leading, endPoint: .trailing)
}

// MARK: - Background

private struct LoginBackground: View {
    var body: some View {
        GeometryReader { geo in
            let isWide = geo.size.width >= 900 && geo.size.width > geo.size.height * 1.05
            ZStack {
                LinearGradient(colors: [LoginPalette.canvasTop, LoginPalette.canvasBottom],
                               startPoint: .top, endPoint: .bottom)

                if isWide {
                    // The original image already puts the EV and charger on the LEFT,
                    // leaving dark negative space on the RIGHT for the sign-in panel.
                    // Do not mirror it or add app controls to the image itself.
                    Image("LoginEVScene")
                        .resizable()
                        .scaledToFill()
                        .frame(width: geo.size.width, height: geo.size.height)
                        .clipped()
                        .overlay {
                            // A gentle top shade protects the logo/headline while keeping the car visible.
                            LinearGradient(stops: [
                                .init(color: LoginPalette.canvasTop.opacity(0.56), location: 0.0),
                                .init(color: LoginPalette.canvasTop.opacity(0.21), location: 0.43),
                                .init(color: .clear, location: 0.75),
                                .init(color: LoginPalette.canvasTop.opacity(0.12), location: 1.0)
                            ], startPoint: .top, endPoint: .bottom)
                        }
                        .overlay {
                            LinearGradient(stops: [
                                .init(color: LoginPalette.canvasTop.opacity(0.38), location: 0.0),
                                .init(color: .clear, location: 0.51),
                                .init(color: LoginPalette.canvasTop.opacity(0.26), location: 1.0)
                            ], startPoint: .leading, endPoint: .trailing)
                        }
                } else {
                    Circle().fill(LoginPalette.blue.opacity(0.18))
                        .frame(width: geo.size.width * 0.8, height: geo.size.width * 0.8)
                        .blur(radius: 100)
                        .position(x: geo.size.width * 0.10, y: geo.size.height * 0.12)
                    GridPattern(spacing: 44)
                        .stroke(Color.white.opacity(0.028), lineWidth: 1)
                }
            }
            .frame(width: geo.size.width, height: geo.size.height)
            .clipped()
        }
        .accessibilityHidden(true)
    }
}

private struct GridPattern: Shape {
    let spacing: CGFloat
    func path(in rect: CGRect) -> Path {
        var p = Path()
        var x: CGFloat = 0
        while x <= rect.width {
            p.move(to: CGPoint(x: x, y: 0)); p.addLine(to: CGPoint(x: x, y: rect.height)); x += spacing
        }
        var y: CGFloat = 0
        while y <= rect.height {
            p.move(to: CGPoint(x: 0, y: y)); p.addLine(to: CGPoint(x: rect.width, y: y)); y += spacing
        }
        return p
    }
}

// MARK: - Brand panel (native text and decorative EV illustration)

private struct LoginBrandPanel: View {
    let compact: Bool
    let short: Bool

    var body: some View {
        VStack(alignment: compact ? .center : .leading, spacing: compact ? 14 : 16) {
            HStack(spacing: 14) {
                Image("EVisionLogo")
                    .resizable()
                    .interpolation(.high)
                    .scaledToFit()
                    .frame(width: compact ? 52 : 64, height: compact ? 52 : 64)
                    .clipShape(RoundedRectangle(cornerRadius: compact ? 13 : 16, style: .continuous))
                    .shadow(color: LoginPalette.blue.opacity(0.45), radius: 18, x: 0, y: 8)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("EVision")
                        .font(.system(compact ? .title : .largeTitle, design: .rounded).weight(.heavy))
                        .foregroundStyle(LoginPalette.navy)
                        .accessibilityAddTraits(.isHeader)
                    Text("EV charging intelligence")
                        .font(.subheadline)
                        .foregroundStyle(LoginPalette.body)
                }
                if compact { Spacer(minLength: 8); KUInstitutionMark(height: 30) }
            }
            .frame(maxWidth: .infinity, alignment: compact ? .center : .leading)

            if !compact { KUInstitutionMark(height: 40) }

            if !(compact && short) {
                (Text("Intelligence\nbehind ").foregroundStyle(LoginPalette.navy)
                 + Text("every charge.").foregroundStyle(LoginPalette.accentText))
                    .font(.system(size: compact ? 30 : (short ? 37 : 43), weight: .heavy, design: .rounded))
                    .multilineTextAlignment(compact ? .center : .leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Intelligence behind every charge")

                Text("Forecast charging demand and plan capacity with confidence.")
                    .font(compact ? .footnote : .callout)
                    .foregroundStyle(LoginPalette.body)
                    .multilineTextAlignment(compact ? .center : .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }

            // Artwork is illustrative, not a live chart. All branding and login controls above remain
            // accessible native SwiftUI, not text baked into the graphic.
            if compact && !short {
                Image("LoginEVScene")
                    .resizable()
                    .scaledToFill()
                    .frame(height: 155)
                    .frame(maxWidth: .infinity)
                    .clipped()
                    .mask {
                        LinearGradient(stops: [
                            .init(color: .clear, location: 0.0),
                            .init(color: .white, location: 0.16),
                            .init(color: .white, location: 0.83),
                            .init(color: .clear, location: 1.0)
                        ], startPoint: .top, endPoint: .bottom)
                    }
                    .accessibilityHidden(true)
            }
        }
    }
}

/// Khalifa University logo rendered directly on the dark canvas.
/// Using the white bilingual lock-up keeps the panel cleaner than the earlier white badge.
private struct KUInstitutionMark: View {
    let height: CGFloat

    var body: some View {
        Image("KULogo")
            .resizable()
            .interpolation(.high)
            .scaledToFit()
            .frame(height: height)
            .opacity(0.96)
            .accessibilityLabel("Khalifa University")
    }
}

private struct LoginFooterNote: View {
    var centered = false
    var body: some View {
        Text("Khalifa University senior design project · EV charging forecasting and infrastructure decision support")
            .font(.caption)
            .foregroundStyle(LoginPalette.muted)
            .multilineTextAlignment(centered ? .center : .leading)
            .fixedSize(horizontal: false, vertical: true)
    }
}

// MARK: - Workspace selector (v21.0: five equal rows with country / source labels)
// Workspace IDs are the backend tenant codes (KU, OTHERCOMPANY, MALL, BUS_STATION, GOV_AGENCY). Origin labels match the
// backend registry (/api/v1/platform/workspaces/public): the China label is used because the source publication documents
// the data as collected in Jiaxing, Zhejiang, China.

struct WorkspaceOption: Identifiable {
    let code: String
    let title: String
    let flag: String
    let label: String
    let detail: String
    let tint: Color
    let email: String
    let shortName: String
    var id: String { code }

    static let all: [WorkspaceOption] = [
        WorkspaceOption(code: "KU", title: "Khalifa University", flag: "🇦🇪", label: "UAE · Measured Campus Data",
                        detail: "Khalifa University EV charging infrastructure — monthly meter records (Main and SAN Campus)",
                        tint: LoginPalette.blue, email: "ku@evision.ae", shortName: "Khalifa University"),
        WorkspaceOption(code: "OTHERCOMPANY", title: "External Research", flag: "🌐", label: "International · Research & Replay",
                        detail: "ACN, UrbanEV and other documented research datasets, the virtual charging site and security research",
                        tint: LoginPalette.cyan, email: "research@evision.ae", shortName: "External Research"),
        WorkspaceOption(code: "MALL", title: "Mall", flag: "🇨🇳", label: "China · Historical Charging Sessions",
                        detail: "Shopping Mall category of a published Jiaxing (Zhejiang, China) charging-transaction dataset · posts 21–28",
                        tint: LoginPalette.violet, email: "mall@evision.ae", shortName: "Mall"),
        WorkspaceOption(code: "BUS_STATION", title: "Bus Station", flag: "🇨🇳", label: "China · Historical Charging Sessions",
                        detail: "Bus Station category of the same Jiaxing dataset · posts 53–60 (vehicle types are not identified)",
                        tint: LoginPalette.teal, email: "bus@evision.ae", shortName: "Bus Station"),
        WorkspaceOption(code: "GOV_AGENCY", title: "Government Agency", flag: "🇨🇳", label: "China · Historical Charging Sessions",
                        detail: "Government Agency category of the same Jiaxing dataset · posts 61–68",
                        tint: LoginPalette.emerald, email: "gov@evision.ae", shortName: "Government Agency"),
    ]

    static func find(_ code: String) -> WorkspaceOption { all.first(where: { $0.code == code }) ?? all[1] }
}

private struct WorkspaceSelector: View {
    @Binding var selection: String

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(WorkspaceOption.all) { option in row(option) }
            HStack(alignment: .top, spacing: 7) {
                Image(systemName: "info.circle").foregroundStyle(WorkspaceOption.find(selection).tint)
                Text(WorkspaceOption.find(selection).detail)
                    .foregroundStyle(LoginPalette.body)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .font(.footnote)
            .padding(.top, 2)
            .accessibilityElement(children: .combine)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Choose your EVision workspace")
    }

    private func row(_ o: WorkspaceOption) -> some View {
        let isSelected = selection == o.code
        return Button {
            withAnimation(.easeInOut(duration: 0.18)) { selection = o.code }
        } label: {
            HStack(spacing: 12) {
                Text(o.flag)
                    .font(.system(size: 24))
                    .frame(width: 40, height: 40)
                    .background(o.tint.opacity(isSelected ? 0.22 : 0.10), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(o.title)
                        .font(.subheadline.weight(.bold))
                        .foregroundStyle(LoginPalette.navy)
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                    Text(o.label)
                        .font(.footnote)
                        .foregroundStyle(isSelected ? o.tint : LoginPalette.body)
                        .lineLimit(1)
                        .minimumScaleFactor(0.85)
                }
                Spacer(minLength: 0)
                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(isSelected ? o.tint : LoginPalette.icon.opacity(0.6))
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 56)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(isSelected ? o.tint.opacity(0.18) : Color.white.opacity(0.05)))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(isSelected ? o.tint : LoginPalette.fieldBorder, lineWidth: isSelected ? 2 : 1))
            .contentShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(o.title), \(o.label)")
        .accessibilityHint("Select the \(o.title) workspace")
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
    }
}

private struct LoginInputField<Field: View, Trailing: View>: View {
    let symbol: String
    @ViewBuilder let field: () -> Field
    @ViewBuilder let trailing: () -> Trailing

    init(symbol: String, @ViewBuilder field: @escaping () -> Field, @ViewBuilder trailing: @escaping () -> Trailing) {
        self.symbol = symbol
        self.field = field
        self.trailing = trailing
    }

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.body)
                .foregroundStyle(LoginPalette.icon)
                .frame(width: 24)
                .accessibilityHidden(true)
            field()
                .font(.body)
                .foregroundStyle(LoginPalette.navy)
            trailing()
        }
        .padding(.leading, 18)
        .padding(.trailing, 6)
        .frame(minHeight: 58)
        .background(LoginPalette.field, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(LoginPalette.fieldBorder, lineWidth: 1))
    }
}

extension LoginInputField where Trailing == EmptyView {
    init(symbol: String, @ViewBuilder field: @escaping () -> Field) {
        self.init(symbol: symbol, field: field, trailing: { EmptyView() })
    }
}

private struct GradientCapsuleButtonStyle: ButtonStyle {
    let enabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(.white)
            .background(LoginPalette.action, in: Capsule())
            .opacity(enabled ? (configuration.isPressed ? 0.88 : 1) : 0.45)
            .scaleEffect(configuration.isPressed ? 0.985 : 1)
            .shadow(color: LoginPalette.cyan.opacity(enabled ? 0.35 : 0), radius: 18, x: 0, y: 10)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

private struct LoginErrorBanner: View {
    let kind: LoginErrorKind
    let message: String
    let onCheckConnection: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol)
                .font(.title3)
                .foregroundStyle(tint)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(LoginPalette.navy)
                Text(hint).font(.caption).foregroundStyle(LoginPalette.body).fixedSize(horizontal: false, vertical: true)
                Text(message).font(.caption2.monospaced()).foregroundStyle(LoginPalette.muted).fixedSize(horizontal: false, vertical: true)
                if kind == .connection {
                    Button("Check server connection", action: onCheckConnection)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(LoginPalette.blue)
                        .padding(.top, 2)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .background(background, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(tint.opacity(0.25), lineWidth: 1))
        .accessibilityElement(children: .contain)
    }

    private var title: String {
        switch kind {
        case .credentials: return "Incorrect email, password or workspace"
        case .connection: return "Can't reach the EVision server"
        case .server: return "The server could not sign you in"
        case .sessionExpired: return "Your sign-in has expired"
        }
    }

    private var hint: String {
        switch kind {
        case .credentials: return "Check that the workspace matches your account. Run ./EVision.command credentials on the Mac to see the local logins. If you recently installed a new EVision copy, an older copy may still be running at this address — use “Test connection” and ./EVision.command status."
        case .connection: return "Make sure EVision.command is running on the Mac and the server address below is correct."
        case .server: return "The backend answered with an error. Details below; logs/backend.log on the Mac has more."
        case .sessionExpired: return "Sign-ins last 8 hours, and a restarted server with a new secret refuses older ones. Sign in again to continue."
        }
    }

    private var symbol: String {
        switch kind {
        case .credentials: return "lock.trianglebadge.exclamationmark"
        case .connection: return "wifi.exclamationmark"
        case .server: return "exclamationmark.triangle.fill"
        case .sessionExpired: return "clock.badge.exclamationmark"
        }
    }

    private var tint: Color { kind == .credentials ? LoginPalette.red : LoginPalette.amber }
    private var background: Color { kind == .credentials ? LoginPalette.redSoft : LoginPalette.amberSoft }
}

private struct ServerConnectionPanel: View {
    @Binding var baseURL: String
    @Binding var expanded: Bool
    let state: ConnectionCheck
    let onTest: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(.easeInOut(duration: 0.2)) { expanded.toggle() }
            } label: {
                HStack(spacing: 12) {
                    Image(systemName: "server.rack")
                        .foregroundStyle(LoginPalette.teal)
                        .frame(width: 24)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Server connection").font(.subheadline).foregroundStyle(LoginPalette.navy)
                        Text(baseURL).font(.caption.monospaced()).foregroundStyle(LoginPalette.muted).lineLimit(1)
                    }
                    Spacer()
                    statusDot
                    Image(systemName: "chevron.right")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(LoginPalette.icon)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                }
                .padding(.horizontal, 16)
                .frame(minHeight: 58)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Server connection, \(baseURL)")
            .accessibilityHint(expanded ? "Collapse" : "Expand to change the server address")

            if expanded {
                VStack(alignment: .leading, spacing: 10) {
                    TextField("http://<Mac LAN IP>:8000", text: $baseURL)
                        .textInputAutocapitalization(.never)
                        .keyboardType(.URL)
                        .autocorrectionDisabled()
                        .font(.callout.monospaced())
                        .foregroundStyle(LoginPalette.navy)
                        .padding(12)
                        .background(LoginPalette.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(LoginPalette.fieldBorder, lineWidth: 1))
                        .accessibilityLabel("Server address")
                    HStack(spacing: 10) {
                        Button(action: onTest) {
                            Label("Test connection", systemImage: "bolt.horizontal.circle")
                                .font(.caption.weight(.semibold))
                        }
                        .buttonStyle(.bordered)
                        .tint(LoginPalette.teal)
                        .disabled(state == .checking)
                        statusText
                    }
                    Text("Simulator: http://127.0.0.1:8000. Physical iPad: Mac and iPad on the same Wi-Fi, EVision started on the Mac with EVision.command (it prints the iPad URL), then enter http://<MAC_LAN_IP>:8000 here (not 127.0.0.1). Allow Local Network access when iPadOS asks.")
                        .font(.caption)
                        .foregroundStyle(LoginPalette.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding([.horizontal, .bottom], 16)
                .transition(.opacity)
            }
        }
        .background(LoginPalette.field.opacity(0.7), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(LoginPalette.fieldBorder, lineWidth: 1))
    }

    @ViewBuilder private var statusDot: some View {
        switch state {
        case .reachable: Circle().fill(LoginPalette.green).frame(width: 8, height: 8).accessibilityLabel("Reachable")
        case .warning: Circle().fill(LoginPalette.amber).frame(width: 8, height: 8).accessibilityLabel("Reachable with a warning")
        case .failed: Circle().fill(LoginPalette.red).frame(width: 8, height: 8).accessibilityLabel("Not reachable")
        default: EmptyView()
        }
    }

    @ViewBuilder private var statusText: some View {
        switch state {
        case .idle:
            EmptyView()
        case .checking:
            HStack(spacing: 6) { ProgressView().controlSize(.small); Text("Checking…") }
                .font(.caption).foregroundStyle(LoginPalette.muted)
        case .reachable:
            Label("Server reachable", systemImage: "checkmark.circle.fill")
                .font(.caption.weight(.semibold)).foregroundStyle(LoginPalette.green)
        case .warning(let reason):
            Label(reason, systemImage: "exclamationmark.triangle.fill")
                .font(.caption).foregroundStyle(LoginPalette.amber)
                .fixedSize(horizontal: false, vertical: true)
        case .failed(let reason):
            Label(reason, systemImage: "xmark.octagon.fill")
                .font(.caption).foregroundStyle(LoginPalette.red)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
