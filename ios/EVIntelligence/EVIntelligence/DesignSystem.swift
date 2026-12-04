import SwiftUI
import UIKit

// MARK: - EVision design system
//
// One place for spacing, radii, typography, colour, surfaces and the small
// status components used across Home / Live / Insights / Alerts. Screens should
// use these tokens instead of ad-hoc padding, radii or colours.

enum DS {
    enum Spacing {
        static let xxs: CGFloat = 4
        static let xs: CGFloat = 8
        static let s: CGFloat = 12
        static let m: CGFloat = 16
        static let l: CGFloat = 20
        static let xl: CGFloat = 24
        static let xxl: CGFloat = 32
    }

    enum Radius {
        static let control: CGFloat = 12
        static let card: CGFloat = 18
        static let container: CGFloat = 22
        static let pill: CGFloat = 999
    }

    enum Layout {
        static let maxContentWidth: CGFloat = 1320
        static let sidebarWidth: CGFloat = 248
        static let sidebarCompactWidth: CGFloat = 76
        static let wideBreakpoint: CGFloat = 900
        static let minTouch: CGFloat = 44
    }

    /// Adaptive palette: every token has a light and a dark value so the app
    /// stays legible in Dark Mode. Text colours keep ≥ 4.5:1 contrast on their
    /// intended surface in both modes.
    enum Palette {
        private static func adaptive(_ light: (Double, Double, Double), _ dark: (Double, Double, Double), alpha: Double = 1) -> Color {
            Color(uiColor: UIColor { traits in
                let rgb = traits.userInterfaceStyle == .dark ? dark : light
                return UIColor(red: rgb.0, green: rgb.1, blue: rgb.2, alpha: alpha)
            })
        }

        // v20 palette: deep navy / charcoal canvas in Dark, a cool blue-white canvas in Light.
        // Identity stays blue / teal / white; cyan and a subtle violet are accents only.
        // Canvas and surfaces.
        static let background = adaptive((0.953, 0.965, 0.980), (0.035, 0.055, 0.102))
        static let surface = adaptive((1.0, 1.0, 1.0), (0.067, 0.094, 0.157))
        static let surfaceMuted = adaptive((0.933, 0.945, 0.965), (0.098, 0.129, 0.200))
        static let surfaceRaised = adaptive((0.976, 0.982, 0.992), (0.082, 0.114, 0.184))
        static let border = adaptive((0.835, 0.863, 0.906), (0.180, 0.224, 0.314))
        static let hairline = adaptive((0.890, 0.910, 0.941), (0.141, 0.176, 0.255))
        /// Sidebar / chrome: a shade darker than the canvas in both modes.
        static let chrome = adaptive((0.925, 0.941, 0.965), (0.027, 0.043, 0.082))

        // Text.
        static let ink = adaptive((0.043, 0.078, 0.149), (0.925, 0.945, 0.976))
        static let inkSecondary = adaptive((0.290, 0.337, 0.427), (0.620, 0.671, 0.765))
        static let inkTertiary = adaptive((0.420, 0.467, 0.553), (0.478, 0.533, 0.635))

        // EVision identity: teal (primary action) + electric blue + cyan.
        static let teal = adaptive((0.031, 0.502, 0.478), (0.180, 0.831, 0.749))
        static let tealDeep = adaptive((0.020, 0.361, 0.384), (0.047, 0.494, 0.494))
        static let tealSoft = adaptive((0.882, 0.957, 0.945), (0.051, 0.180, 0.200))
        static let emerald = adaptive((0.047, 0.553, 0.369), (0.290, 0.871, 0.596))
        static let cyan = adaptive((0.012, 0.490, 0.639), (0.133, 0.827, 0.933))
        static let violet = adaptive((0.408, 0.290, 0.835), (0.655, 0.545, 0.980))
        static let violetSoft = adaptive((0.937, 0.925, 0.996), (0.137, 0.106, 0.263))

        // Status.
        static let amber = adaptive((0.659, 0.400, 0.0), (0.984, 0.749, 0.141))
        static let amberSoft = adaptive((0.996, 0.953, 0.860), (0.231, 0.169, 0.039))
        static let red = adaptive((0.761, 0.157, 0.200), (0.984, 0.443, 0.522))
        static let redSoft = adaptive((0.992, 0.910, 0.918), (0.267, 0.071, 0.110))
        static let gray = adaptive((0.420, 0.459, 0.522), (0.580, 0.635, 0.722))
        static let graySoft = adaptive((0.922, 0.933, 0.949), (0.125, 0.157, 0.224))
        static let blue = adaptive((0.114, 0.357, 0.847), (0.388, 0.616, 1.0))
        static let blueSoft = adaptive((0.902, 0.933, 0.992), (0.071, 0.122, 0.267))

        /// Team 1 forecast-trust identity (indigo) — deliberately different
        /// from the Team 2 infrastructure identity (teal).
        static let trust = adaptive((0.29, 0.31, 0.70), (0.64, 0.67, 0.99))
        static let trustSoft = adaptive((0.93, 0.935, 0.99), (0.11, 0.12, 0.25))

        // Chart roles (observed vs forecast vs band). Colour is never the only cue:
        // observed = solid line + circles, forecast = line + diamonds, future = dashed.
        static let observed = adaptive((0.11, 0.16, 0.19), (0.90, 0.93, 0.94))
        static let forecast = adaptive((0.035, 0.55, 0.50), (0.26, 0.82, 0.74))
        static let band = adaptive((0.035, 0.55, 0.50), (0.26, 0.82, 0.74), alpha: 0.16)
        static let future = adaptive((0.42, 0.46, 0.48), (0.63, 0.67, 0.69), alpha: 0.08)
        static let local = adaptive((0.36, 0.39, 0.62), (0.66, 0.69, 0.96))
        static let transfer = adaptive((0.035, 0.55, 0.50), (0.26, 0.82, 0.74))

        /// Forecast-MODEL identity (KU Model Lab) — a third concept, distinct from
        /// Team 1 trust (indigo) and Team 2 infrastructure (teal).
        static let model = adaptive((0.12, 0.38, 0.62), (0.50, 0.70, 0.96))
        static let modelSoft = adaptive((0.90, 0.94, 0.98), (0.08, 0.15, 0.26))
        /// Secondary observed series (replayed actual / simulated observed after the cutoff).
        static let observedAfter = adaptive((0.40, 0.27, 0.62), (0.76, 0.66, 0.96))
        /// Overlay colours for at most two comparison forecasts / a previous vintage.
        static let compareA = adaptive((0.66, 0.40, 0.0), (0.96, 0.72, 0.30))
        static let compareB = adaptive((0.12, 0.38, 0.62), (0.50, 0.70, 0.96))
        static let vintage = adaptive((0.42, 0.46, 0.48), (0.63, 0.67, 0.69))
    }

    enum Typography {
        static let screenTitle = Font.system(.largeTitle, design: .default).weight(.bold)
        static let screenSubtitle = Font.subheadline
        static let hero = Font.system(.largeTitle, design: .rounded).weight(.semibold)
        static let kpi = Font.system(.title2, design: .rounded).weight(.semibold)
        static let kpiSmall = Font.system(.title3, design: .rounded).weight(.semibold)
        static let unit = Font.subheadline.weight(.medium)
        static let section = Font.headline
        static let body = Font.subheadline
        static let meta = Font.footnote
        static let micro = Font.caption2.weight(.semibold)
        static let mono = Font.caption.monospaced()
    }
}

// MARK: - Status semantics

enum StatusTone: Equatable {
    case healthy, warning, critical, neutral, info

    var color: Color {
        switch self {
        case .healthy: return DS.Palette.teal
        case .warning: return DS.Palette.amber
        case .critical: return DS.Palette.red
        case .neutral: return DS.Palette.gray
        case .info: return DS.Palette.blue
        }
    }

    var soft: Color {
        switch self {
        case .healthy: return DS.Palette.tealSoft
        case .warning: return DS.Palette.amberSoft
        case .critical: return DS.Palette.redSoft
        case .neutral: return DS.Palette.graySoft
        case .info: return DS.Palette.blueSoft
        }
    }

    var symbol: String {
        switch self {
        case .healthy: return "checkmark.circle.fill"
        case .warning: return "exclamationmark.triangle.fill"
        case .critical: return "xmark.octagon.fill"
        case .neutral: return "minus.circle.fill"
        case .info: return "info.circle.fill"
        }
    }
}

// MARK: - Surfaces

struct CardSurface: ViewModifier {
    var padding: CGFloat = DS.Spacing.m
    var radius: CGFloat = DS.Radius.card
    var fill: Color = DS.Palette.surface

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .fill(fill)
                    .overlay(
                        // a faint top-lit sheen gives cards depth on the navy canvas without adding colour
                        RoundedRectangle(cornerRadius: radius, style: .continuous)
                            .fill(LinearGradient(colors: [Color.white.opacity(scheme == .dark ? 0.035 : 0), .clear],
                                                 startPoint: .top, endPoint: .center))
                    )
                    .shadow(color: Color.black.opacity(scheme == .dark ? 0.28 : 0.045), radius: scheme == .dark ? 14 : 10, x: 0, y: 6)
            )
            .overlay(
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .strokeBorder(DS.Palette.hairline, lineWidth: 1)
            )
    }

    @Environment(\.colorScheme) private var scheme
}

struct InsetSurface: ViewModifier {
    var tone: StatusTone? = nil

    func body(content: Content) -> some View {
        content
            .padding(DS.Spacing.s)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(tone?.soft ?? DS.Palette.surfaceMuted,
                        in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }
}

extension View {
    func dsCard(padding: CGFloat = DS.Spacing.m) -> some View {
        modifier(CardSurface(padding: padding))
    }

    func dsContainer() -> some View {
        modifier(CardSurface(padding: DS.Spacing.l, radius: DS.Radius.container))
    }

    func dsInset(_ tone: StatusTone? = nil) -> some View {
        modifier(InsetSurface(tone: tone))
    }
}

/// Primary ("hero") surface: a soft tinted gradient so the one card that
/// answers the screen's main question stands out from the supporting cards.
struct HeroSurface: ViewModifier {
    var tint: Color = DS.Palette.tealSoft

    func body(content: Content) -> some View {
        content
            .padding(DS.Spacing.l)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                LinearGradient(colors: [tint, DS.Palette.surface], startPoint: .topLeading, endPoint: .bottomTrailing),
                in: RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: DS.Radius.container, style: .continuous)
                    .strokeBorder(DS.Palette.hairline, lineWidth: 1)
            )
    }
}

/// Charts need a definite height inside a ScrollView. The height adapts to
/// size class and Dynamic Type instead of one fixed value; text never sits in
/// a fixed-height frame.
struct ChartFrame: ViewModifier {
    let compact: Bool
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.dynamicTypeSize) private var typeSize

    func body(content: Content) -> some View {
        let base: CGFloat = compact ? 160 : (sizeClass == .regular ? 330 : 250)
        let extra: CGFloat = typeSize.isAccessibilitySize ? 70 : 0
        content.frame(minHeight: base + extra, idealHeight: base + extra, maxHeight: base + extra)
    }
}

extension View {
    func dsHero(tint: Color = DS.Palette.tealSoft) -> some View { modifier(HeroSurface(tint: tint)) }
    func dsChartFrame(compact: Bool = false) -> some View { modifier(ChartFrame(compact: compact)) }
}

// MARK: - Badges

struct StatusBadge: View {
    let text: String
    var tone: StatusTone = .neutral
    var symbol: String? = nil

    var body: some View {
        HStack(spacing: DS.Spacing.xxs) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.caption2.weight(.bold))
                    .accessibilityHidden(true)
            }
            Text(text)
                .font(DS.Typography.micro)
                .tracking(0.4)
                .lineLimit(1)
        }
        .foregroundStyle(tone.color)
        .padding(.horizontal, DS.Spacing.xs)
        .padding(.vertical, DS.Spacing.xxs)
        .background(tone.soft, in: Capsule())
        .accessibilityElement(children: .combine)
        .accessibilityLabel(text)
    }
}

/// Evidence/data-mode badge. The text is always shown; colour is secondary.
enum DataModeKind: String {
    case replayedExternal = "REPLAYED EXTERNAL"
    case simulated = "SIMULATED DATA"
    case simulatedLive = "SIMULATED DATA — UPDATING LIVE"
    case liveKU = "LIVE KU"
    case kuInferred = "KU INFERRED SCENARIO"
    case historicalScenario = "HISTORICAL SCENARIO"
    case offlineEvaluation = "OFFLINE EVALUATION"
    case sourceClock = "SOURCE CLOCK · TZ UNVERIFIED"
    case legacy = "LEGACY EVISION BASELINE"
    case kuMonthlyMeasured = "KU MONTHLY MEASURED"
    case kuMonthlyReplay = "KU MONTHLY HISTORICAL REPLAY"
    case kuSimulatedFuture = "KU SIMULATED FUTURE"
    case kuForecast = "KU FORECAST"
    case unknown = "SOURCE UNKNOWN"

    var tone: StatusTone {
        switch self {
        case .replayedExternal, .sourceClock: return .info
        case .simulated, .simulatedLive: return .warning
        case .liveKU: return .healthy
        case .kuInferred, .historicalScenario, .offlineEvaluation, .legacy: return .neutral
        case .kuMonthlyMeasured: return .healthy
        case .kuMonthlyReplay, .kuForecast: return .info
        case .kuSimulatedFuture: return .warning
        case .unknown: return .neutral
        }
    }

    var symbol: String {
        switch self {
        case .replayedExternal: return "clock.arrow.circlepath"
        case .simulated, .simulatedLive: return "waveform.path.ecg"
        case .liveKU: return "antenna.radiowaves.left.and.right"
        case .kuInferred: return "function"
        case .historicalScenario: return "archivebox"
        case .offlineEvaluation: return "doc.text.magnifyingglass"
        case .sourceClock: return "clock.badge.questionmark"
        case .legacy: return "gearshape.2"
        case .kuMonthlyMeasured: return "calendar"
        case .kuMonthlyReplay: return "clock.arrow.circlepath"
        case .kuSimulatedFuture: return "flask"
        case .kuForecast: return "chart.line.uptrend.xyaxis"
        case .unknown: return "questionmark.circle"
        }
    }

    static func from(_ raw: String?) -> DataModeKind {
        let value = (raw ?? "").uppercased()
        if value.contains("KU SIMULATED FUTURE") { return .kuSimulatedFuture }
        if value.contains("KU MONTHLY HISTORICAL REPLAY") { return .kuMonthlyReplay }
        if value.contains("KU MONTHLY MEASURED") { return .kuMonthlyMeasured }
        if value.contains("KU FORECAST") { return .kuForecast }
        if value.contains("UPDATING LIVE") { return .simulatedLive }
        if value.contains("SIMULATED") { return .simulated }
        if value.contains("REPLAY") { return .replayedExternal }
        if value.contains("LIVE KU") { return .liveKU }
        if value.contains("INFERRED") { return .kuInferred }
        if value.contains("SOURCE CLOCK") { return .sourceClock }
        if value.contains("HISTORICAL") { return .historicalScenario }
        return .unknown
    }
}

struct EvidenceModeBadge: View {
    let mode: DataModeKind

    var body: some View {
        StatusBadge(text: mode.rawValue, tone: mode.tone, symbol: mode.symbol)
    }
}

struct InfrastructureEvidenceBadge: View {
    let status: String

    private var tone: StatusTone {
        switch status.uppercased() {
        case "VERIFIED": return .healthy
        case "SCENARIO": return .warning
        case "DOCUMENTED": return .info
        default: return .neutral
        }
    }

    private var symbol: String {
        switch status.uppercased() {
        case "VERIFIED": return "checkmark.seal.fill"
        case "SCENARIO": return "flask.fill"
        case "DOCUMENTED": return "doc.text.fill"
        default: return "questionmark.diamond.fill"
        }
    }

    var body: some View {
        StatusBadge(text: status.uppercased(), tone: tone, symbol: symbol)
            .accessibilityLabel("Infrastructure evidence \(status)")
    }
}

// MARK: - Text building blocks

struct SectionHeader: View {
    let title: String
    let subtitle: String?
    var symbol: String? = nil

    init(_ title: String, subtitle: String? = nil, symbol: String? = nil) {
        self.title = title
        self.subtitle = subtitle
        self.symbol = symbol
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.xs) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(DS.Palette.teal)
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(DS.Typography.section)
                    .foregroundStyle(DS.Palette.ink)
                if let subtitle {
                    Text(subtitle)
                        .font(DS.Typography.meta)
                        .foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }
}

struct Eyebrow: View {
    let text: String

    var body: some View {
        Text(text.uppercased())
            .font(DS.Typography.micro)
            .tracking(0.8)
            .foregroundStyle(DS.Palette.inkSecondary)
    }
}

struct ValueWithUnit: View {
    let value: String
    let unit: String?
    var font: Font = DS.Typography.kpi
    var color: Color = DS.Palette.ink

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.xxs) {
            Text(value)
                .font(font)
                .monospacedDigit()
                .foregroundStyle(color)
                .contentTransition(.numericText())
                .lineLimit(1)
                .minimumScaleFactor(0.6)
            if let unit {
                Text(unit)
                    .font(DS.Typography.unit)
                    .foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

struct MetricTile: View {
    let label: String
    let value: String
    var unit: String? = nil
    var caption: String? = nil
    var tone: StatusTone? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xxs) {
            Text(label)
                .font(DS.Typography.meta)
                .foregroundStyle(DS.Palette.inkSecondary)
            ValueWithUnit(value: value, unit: unit, font: DS.Typography.kpiSmall, color: tone?.color ?? DS.Palette.ink)
            // A tile without a caption keeps an empty caption line, so the tiles of one row have the same height
            // (a captionless tile used to be shorter and sit lower than its neighbours).
            Text(caption ?? " ")
                .font(.caption)
                .foregroundStyle(DS.Palette.inkTertiary)
                .lineLimit(2)
                .accessibilityHidden(caption == nil)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

struct KeyValueRow: View {
    let label: String
    let value: String
    var mono: Bool = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
            Text(label)
                .font(DS.Typography.meta)
                .foregroundStyle(DS.Palette.inkSecondary)
            Spacer(minLength: DS.Spacing.s)
            Text(value)
                .font(mono ? DS.Typography.mono : DS.Typography.meta.weight(.medium))
                .foregroundStyle(DS.Palette.ink)
                .multilineTextAlignment(.trailing)
                .fixedSize(horizontal: false, vertical: true)   // wrap in full: "Driven by" ended in "31,444 session…"
                .textSelection(.enabled)
        }
        .padding(.vertical, 3)
        .accessibilityElement(children: .combine)
    }
}

// MARK: - States

struct EmptyStateView: View {
    let symbol: String
    let title: String
    let message: String
    var tone: StatusTone = .neutral
    var actionTitle: String? = nil
    var action: (() -> Void)? = nil

    var body: some View {
        VStack(spacing: DS.Spacing.s) {
            Image(systemName: symbol)
                .font(.title2.weight(.semibold))
                .foregroundStyle(tone.color)
                .frame(width: 48, height: 48)
                .background(tone.soft, in: Circle())
                .accessibilityHidden(true)
            Text(title)
                .font(DS.Typography.section)
                .foregroundStyle(DS.Palette.ink)
                .multilineTextAlignment(.center)
            Text(message)
                .font(DS.Typography.body)
                .foregroundStyle(DS.Palette.inkSecondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.bordered)
                    .tint(DS.Palette.teal)
                    .padding(.top, DS.Spacing.xxs)
            }
        }
        .padding(DS.Spacing.xl)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }
}

struct WarningBanner: View {
    let tone: StatusTone
    let title: String
    let message: String?

    var body: some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            Image(systemName: tone.symbol)
                .foregroundStyle(tone.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(DS.Typography.body.weight(.semibold))
                    .foregroundStyle(DS.Palette.ink)
                if let message, !message.isEmpty {
                    Text(message)
                        .font(DS.Typography.meta)
                        .foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(tone.soft, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .accessibilityElement(children: .combine)
    }
}

struct LoadingCard: View {
    let message: String

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            ProgressView()
            Text(message)
                .font(DS.Typography.body)
                .foregroundStyle(DS.Palette.inkSecondary)
            Spacer(minLength: 0)
        }
        .dsCard()
    }
}

// MARK: - Formatting

enum Fmt {
    /// Display name for simulator identifiers/data-source text (internal IDs stay unchanged in the data).
    static func source(_ text: String?) -> String {
        guard let text, !text.isEmpty else { return "—" }
        return text
            .replacingOccurrences(of: "ALIA_LOGGER_SIMULATOR", with: "Simulator")
            .replacingOccurrences(of: "Alia unchanged hourly generator", with: "Hourly simulator (profile from real ACN, Norway & UrbanEV data)")
            .replacingOccurrences(of: "Alia hourly generator", with: "Hourly simulator")
            .replacingOccurrences(of: "Alia synthetic", with: "Synthetic")
            .replacingOccurrences(of: "Alia generator", with: "Simulator")
    }

    /// v18.4.1: the simulator forecast adapter is Team 2 code implementing Team 1's smoke-test recipe.
    static func simulatorModel(_ stored: String?) -> String {
        guard let stored, !stored.isEmpty else { return "—" }
        return stored == "Team 1 SDP II direct quantile CQR" ? "Team 1 method · Team 2 adapter (smoke-test settings)" : stored
    }

    static func kwh(_ value: Double?, digits: Int = 1) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        return String(format: "%.\(digits)f", value)
    }

    static func signed(_ value: Double?, digits: Int = 2) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        return String(format: "%+.\(digits)f", value)
    }

    static func percent(_ value: Double?, digits: Int = 0) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        return String(format: "%.\(digits)f%%", value * 100)
    }

    static func number(_ value: Double?, digits: Int = 2) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        return String(format: "%.\(digits)f", value)
    }

    /// Team 1 horizon wording: each horizon is ONE target hour, never a total.
    static func horizon(_ hours: Int) -> String {
        hours == 24 ? "24h-ahead target hour" : "+\(hours)h target hour"
    }

    /// Monthly energy with thousands separators: "8,420". Missing → "Unavailable".
    static func energy(_ value: Double?) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.maximumFractionDigits = 0
        formatter.locale = Locale(identifier: "en_US")
        return formatter.string(from: NSNumber(value: value)) ?? String(format: "%.0f", value)
    }

    static func signedEnergy(_ value: Double?) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        return (value >= 0 ? "+" : "−") + energy(abs(value))
    }

    static func energyRange(_ low: Double?, _ high: Double?) -> String {
        guard let low, let high, low.isFinite, high.isFinite else { return "Unavailable" }
        return "\(energy(low))–\(energy(high))"
    }

    /// KU monthly horizon wording — never hours.
    static func monthHorizon(_ months: Int) -> String {
        months == 1 ? "Next month" : "+\(months) months"
    }

    static func aed(_ value: Double?) -> String {
        guard let value, value.isFinite else { return "Unavailable" }
        return "AED " + energy(value)
    }

    static func range(_ low: Double?, _ high: Double?, digits: Int = 1) -> String {
        guard let low, let high, low.isFinite, high.isFinite else { return "Unavailable" }
        return "\(String(format: "%.\(digits)f", low))–\(String(format: "%.\(digits)f", high))"
    }
}

/// Time display that keeps each stream in its own clock.
enum TimeDisplay {
    static let acnZone = TimeZone(identifier: "America/Los_Angeles") ?? .current
    static let simulatorZone = TimeZone(identifier: "Asia/Dubai") ?? .current

    static func format(_ iso: String?, zone: TimeZone, style: Style = .dateTime) -> String {
        guard let iso, let date = DateParser.parse(iso) else { return "Unavailable" }
        return format(date, zone: zone, style: style)
    }

    static func format(_ date: Date, zone: TimeZone, style: Style = .dateTime) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.timeZone = zone
        switch style {
        case .dateTime: formatter.dateFormat = "d MMM yyyy · HH:mm"
        case .time: formatter.dateFormat = "HH:mm"
        case .dayTime: formatter.dateFormat = "d MMM · HH:mm"
        }
        return formatter.string(from: date)
    }

    enum Style { case dateTime, time, dayTime }

    static func relative(_ iso: String?) -> String {
        guard let iso, let date = DateParser.parse(iso) else { return "never" }
        let seconds = Int(Date().timeIntervalSince(date))
        if seconds < 0 { return "just now" }
        if seconds < 60 { return "\(seconds) s ago" }
        if seconds < 3600 { return "\(seconds / 60) min ago" }
        if seconds < 86_400 { return "\(seconds / 3600) h ago" }
        return "\(seconds / 86_400) d ago"
    }

    /// UrbanEV source-clock strings are naive; parse ONLY for chart positioning.
    static func sourceClock(_ text: String) -> Date? {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return formatter.date(from: text)
    }
}

/// A counted noun for on-screen text: counted(1, "arrival") → "1 arrival", counted(4, "arrival") → "4 arrivals".
/// The screens used to say "4 arrival(s)".
func counted<T: BinaryInteger>(_ n: T, _ noun: String, _ plural: String? = nil) -> String {
    "\(n) \(n == 1 ? noun : (plural ?? noun + "s"))"
}

/// Text inputs drawn like the app's other fields (muted surface, hairline border, both themes).
/// `.roundedBorder` drew a black box on the navy cards in the dark theme.
struct DSFieldStyle: TextFieldStyle {
    func _body(configuration: TextField<Self._Label>) -> some View {
        configuration
            .padding(.horizontal, DS.Spacing.s)
            .padding(.vertical, 7)
            .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
    }
}

extension TextFieldStyle where Self == DSFieldStyle {
    static var dsField: DSFieldStyle { DSFieldStyle() }
}
