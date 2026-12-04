import Charts
import SwiftUI

// MARK: - EVision v20 component kit
//
// Reusable building blocks for the command-centre screens (KU, virtual site, Mall Use Case).
// Every component takes already-computed values: a KPI card never invents a trend, a gauge
// never shows a value it was not given, and a missing value is shown as "—" with a reason.

// MARK: Icon chip

struct IconChip: View {
    let symbol: String
    var tint: Color = DS.Palette.teal
    var size: CGFloat = 34

    var body: some View {
        Image(systemName: symbol)
            .font(.system(size: size * 0.44, weight: .semibold))
            .foregroundStyle(tint)
            .frame(width: size, height: size)
            .background(
                RoundedRectangle(cornerRadius: size * 0.32, style: .continuous)
                    .fill(tint.opacity(0.14))
            )
            .overlay(RoundedRectangle(cornerRadius: size * 0.32, style: .continuous).strokeBorder(tint.opacity(0.22), lineWidth: 1))
            .accessibilityHidden(true)
    }
}

// MARK: Live pill (status with an optional "live" pulse; the legacy StatusPill stays in Components.swift)

struct LivePill: View {
    let text: String
    var tone: StatusTone = .neutral
    var live: Bool = false
    @State private var pulse = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(tone.color)
                .frame(width: 7, height: 7)
                .overlay(
                    Circle().stroke(tone.color.opacity(0.5), lineWidth: 2)
                        .scaleEffect(pulse ? 2.2 : 1)
                        .opacity(pulse ? 0 : 0.8)
                        .opacity(live ? 1 : 0)
                )
            Text(text)
                .font(.caption.weight(.semibold))
                .foregroundStyle(DS.Palette.ink)
                .lineLimit(1)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(tone.soft.opacity(0.9), in: Capsule())
        .overlay(Capsule().strokeBorder(tone.color.opacity(0.25), lineWidth: 1))
        .onAppear {
            guard live, !reduceMotion else { return }
            withAnimation(.easeOut(duration: 1.4).repeatForever(autoreverses: false)) { pulse = true }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(text)
    }
}

// MARK: Sparkline

/// A small trend line for a KPI card. Only drawn when at least two real values exist; gaps (nil) are
/// skipped, not drawn as zero.
struct Sparkline: View {
    let values: [Double?]
    var color: Color = DS.Palette.teal

    private struct Point: Identifiable { let id: Int; let v: Double }

    var body: some View {
        let pts = values.enumerated().compactMap { i, v in v.flatMap { $0.isFinite ? Point(id: i, v: $0) : nil } }
        if pts.count >= 2 {
            Chart(pts) { p in
                AreaMark(x: .value("i", p.id), y: .value("v", p.v))
                    .foregroundStyle(LinearGradient(colors: [color.opacity(0.28), color.opacity(0.0)], startPoint: .top, endPoint: .bottom))
                    .interpolationMethod(.monotone)
                LineMark(x: .value("i", p.id), y: .value("v", p.v))
                    .foregroundStyle(color)
                    .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                    .interpolationMethod(.monotone)
            }
            .chartXAxis(.hidden)
            .chartYAxis(.hidden)
            .chartLegend(.hidden)
            .accessibilityHidden(true)
        } else {
            Color.clear
        }
    }
}

// MARK: KPI card

struct KPICard: View {
    let title: String
    let value: String
    var unit: String? = nil
    var symbol: String = "bolt.fill"
    var tint: Color = DS.Palette.teal
    var caption: String? = nil
    var trend: [Double?] = []
    var badge: String? = nil
    var badgeTone: StatusTone = .warning
    var action: (() -> Void)? = nil

    var body: some View {
        let card = VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .center, spacing: DS.Spacing.xs) {
                IconChip(symbol: symbol, tint: tint, size: 30)
                Text(title)
                    .font(DS.Typography.meta.weight(.semibold))
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .lineLimit(2)
                    .minimumScaleFactor(0.85)
                Spacer(minLength: 0)
                if action != nil {
                    Image(systemName: "chevron.right")
                        .font(.caption2.weight(.bold))
                        .foregroundStyle(DS.Palette.inkTertiary)
                        .accessibilityHidden(true)
                }
            }
            HStack(alignment: .bottom, spacing: DS.Spacing.s) {
                ValueWithUnit(value: value, unit: unit, font: DS.Typography.kpi)
                Spacer(minLength: 0)
                if trend.compactMap({ $0 }).count >= 2 {
                    Sparkline(values: trend, color: tint)
                        .frame(width: 76, height: 30)
                }
            }
            if caption != nil || badge != nil {
                HStack(spacing: DS.Spacing.xs) {
                    if let badge { StatusBadge(text: badge, tone: badgeTone) }
                    if let caption {
                        Text(caption)
                            .font(.caption)
                            .foregroundStyle(DS.Palette.inkTertiary)
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, minHeight: 112, alignment: .topLeading)
        .dsCard(padding: DS.Spacing.m)
        .accessibilityElement(children: .combine)

        if let action {
            Button(action: action) { card }
                .buttonStyle(PressableCardStyle())
                .accessibilityHint("Opens details")
        } else {
            card
        }
    }
}

/// Subtle press feedback for tappable cards.
struct PressableCardStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.985 : 1)
            .opacity(configuration.isPressed ? 0.92 : 1)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

/// Adaptive KPI grid: 2 columns on phones / narrow, up to `maxColumns` on wide iPad layouts.
struct KPIGrid<Content: View>: View {
    var minWidth: CGFloat = 200
    @ViewBuilder let content: () -> Content

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: minWidth), spacing: DS.Spacing.m, alignment: .top)],
                  alignment: .leading, spacing: DS.Spacing.m) {
            content()
        }
    }
}

// MARK: Ring gauge

/// Circular gauge for a fraction in 0…1 (utilisation, share of chargers). `nil` → "—", no ring.
struct RingGauge: View {
    let fraction: Double?
    let centerText: String
    var caption: String? = nil
    var tint: Color = DS.Palette.teal
    var lineWidth: CGFloat = 10
    var size: CGFloat = 104

    var body: some View {
        ZStack {
            Circle().stroke(DS.Palette.surfaceMuted, lineWidth: lineWidth)
            if let f = fraction, f.isFinite {
                Circle()
                    .trim(from: 0, to: max(0.002, min(1, f)))
                    .stroke(AngularLike.gradient(tint), style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                    .animation(.easeOut(duration: 0.6), value: f)
            }
            VStack(spacing: 0) {
                Text(centerText)
                    .font(.system(size: size * 0.2, weight: .semibold, design: .rounded))
                    .monospacedDigit()
                    .foregroundStyle(DS.Palette.ink)
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
                if let caption {
                    Text(caption)
                        .font(.caption2)
                        .foregroundStyle(DS.Palette.inkSecondary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                }
            }
            .padding(lineWidth + 4)
        }
        .frame(width: size, height: size)
        .accessibilityElement(children: .combine)
    }
}

private enum AngularLike {
    static func gradient(_ tint: Color) -> LinearGradient {
        LinearGradient(colors: [tint, tint.opacity(0.75)], startPoint: .topLeading, endPoint: .bottomTrailing)
    }
}

// MARK: Segmented share bar (e.g. charger availability)

struct ShareSegment: Identifiable {
    let id: String
    let label: String
    let count: Int
    let color: Color
}

struct ShareBar: View {
    let segments: [ShareSegment]

    var body: some View {
        let total = max(1, segments.reduce(0) { $0 + $1.count })
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            GeometryReader { geo in
                HStack(spacing: 3) {
                    ForEach(segments.filter { $0.count > 0 }) { s in
                        RoundedRectangle(cornerRadius: 4, style: .continuous)
                            .fill(s.color)
                            .frame(width: max(6, (geo.size.width - CGFloat(segments.count) * 3) * CGFloat(s.count) / CGFloat(total)))
                    }
                }
            }
            .frame(height: 10)
            FlowRow(spacing: DS.Spacing.s) {
                ForEach(segments) { s in
                    HStack(spacing: 5) {
                        RoundedRectangle(cornerRadius: 2).fill(s.color).frame(width: 9, height: 9)
                        Text("\(s.label) \(s.count)").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                    }
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(segments.map { "\($0.label) \($0.count)" }.joined(separator: ", "))
    }
}

/// Wraps children onto several lines (legends, chips). Falls back to a vertical stack when nothing fits.
struct FlowRow<Content: View>: View {
    var spacing: CGFloat = DS.Spacing.xs
    @ViewBuilder let content: () -> Content

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: spacing) { content() }
            VStack(alignment: .leading, spacing: spacing / 2) { content() }
        }
    }
}

// MARK: Chart legend (colour is never the only cue)

struct LegendItem: Identifiable {
    let id = UUID()
    let label: String
    let color: Color
    var dashed: Bool = false
    var band: Bool = false
}

struct ChartLegendRow: View {
    let items: [LegendItem]

    var body: some View {
        FlowRow(spacing: DS.Spacing.m) {
            ForEach(items) { item in
                HStack(spacing: 6) {
                    if item.band {
                        RoundedRectangle(cornerRadius: 2).fill(item.color.opacity(0.25)).frame(width: 16, height: 10)
                    } else {
                        Capsule()
                            .stroke(item.color, style: StrokeStyle(lineWidth: 2.5, lineCap: .round, dash: item.dashed ? [4, 3] : []))
                            .frame(width: 18, height: 2.5)
                    }
                    Text(item.label).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                }
            }
        }
    }
}

// MARK: Chart card with full-screen view

/// A titled chart surface with a full-screen button. `chart(isFullscreen)` builds the chart; in full
/// screen it gets the whole display (portrait or landscape) and a larger plot.
struct ChartCard<ChartBody: View, Footer: View>: View {
    let title: String
    var subtitle: String? = nil
    var badge: String? = nil
    var badgeTone: StatusTone = .warning
    var legend: [LegendItem] = []
    @ViewBuilder let chart: (Bool) -> ChartBody
    @ViewBuilder var footer: () -> Footer
    @State private var fullscreen = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            header(full: false)
            chart(false)
                .dsChartFrame()
            if !legend.isEmpty { ChartLegendRow(items: legend) }
            footer()
        }
        .dsCard()
        .fullScreenCover(isPresented: $fullscreen) {
            FullscreenChartContainer(title: title, subtitle: subtitle, badge: badge, badgeTone: badgeTone,
                                     legend: legend, onClose: { fullscreen = false }) {
                chart(true)
            }
        }
    }

    private func header(full: Bool) -> some View {
        HStack(alignment: .top, spacing: DS.Spacing.s) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(DS.Typography.section).foregroundStyle(DS.Palette.ink)
                if let subtitle {
                    Text(subtitle).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: DS.Spacing.xs)
            if let badge { StatusBadge(text: badge, tone: badgeTone) }
            Button { fullscreen = true } label: {
                Image(systemName: "arrow.up.left.and.arrow.down.right")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .frame(width: 36, height: 36)
                    .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Show \(title) full screen")
        }
    }
}

extension ChartCard where Footer == EmptyView {
    init(title: String, subtitle: String? = nil, badge: String? = nil, badgeTone: StatusTone = .warning,
         legend: [LegendItem] = [], @ViewBuilder chart: @escaping (Bool) -> ChartBody) {
        self.title = title
        self.subtitle = subtitle
        self.badge = badge
        self.badgeTone = badgeTone
        self.legend = legend
        self.chart = chart
        self.footer = { EmptyView() }
    }
}

struct FullscreenChartContainer<Content: View>: View {
    let title: String
    var subtitle: String? = nil
    var badge: String? = nil
    var badgeTone: StatusTone = .warning
    var legend: [LegendItem] = []
    let onClose: () -> Void
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.m) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.title2.weight(.bold)).foregroundStyle(DS.Palette.ink)
                    if let subtitle { Text(subtitle).font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary) }
                }
                Spacer()
                if let badge { StatusBadge(text: badge, tone: badgeTone) }
                Button(action: onClose) {
                    Image(systemName: "xmark")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(DS.Palette.ink)
                        .frame(width: 44, height: 44)
                        .background(DS.Palette.surfaceMuted, in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close full screen")
            }
            content()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            if !legend.isEmpty { ChartLegendRow(items: legend) }
        }
        .padding(DS.Spacing.xl)
        .background(DS.Palette.background.ignoresSafeArea())
    }
}

// MARK: Insight group bar

/// Top-level grouping for Insights (Demand · Forecasting · Chargers · Finance · Sustainability · Planning).
struct GroupTab<ID: Hashable>: Identifiable {
    let id: ID
    let title: String
    let symbol: String
}

struct GroupTabBar<ID: Hashable>: View {
    let tabs: [GroupTab<ID>]
    @Binding var selection: ID

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(tabs) { tab in
                    let selected = tab.id == selection
                    Button {
                        withAnimation(.snappy(duration: 0.22)) { selection = tab.id }
                    } label: {
                        Label(tab.title, systemImage: tab.symbol)
                            .font(DS.Typography.body.weight(selected ? .semibold : .medium))
                            .foregroundStyle(selected ? Color.white : DS.Palette.inkSecondary)
                            .padding(.horizontal, 14)
                            .frame(minHeight: 40)
                            .background(
                                Group {
                                    if selected {
                                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous)
                                            .fill(LinearGradient(colors: [DS.Palette.tealDeep, DS.Palette.blue.opacity(0.85)],
                                                                 startPoint: .topLeading, endPoint: .bottomTrailing))
                                    } else {
                                        RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).fill(Color.clear)
                                    }
                                }
                            )
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(selected ? .isSelected : [])
                }
            }
            .padding(4)
        }
        .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.control + 4, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control + 4, style: .continuous).strokeBorder(DS.Palette.hairline))
    }
}

// MARK: Expandable technical details

struct TechnicalDetails<Content: View>: View {
    var title: String = "Technical details"
    @ViewBuilder let content: () -> Content
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Button {
                withAnimation(.easeInOut(duration: 0.2)) { open.toggle() }
            } label: {
                HStack(spacing: DS.Spacing.xs) {
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(.bold))
                        .rotationEffect(.degrees(open ? 90 : 0))
                    Text(title).font(DS.Typography.meta.weight(.semibold))
                    Spacer(minLength: 0)
                }
                .foregroundStyle(DS.Palette.inkSecondary)
                .frame(minHeight: 32)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(open ? "Collapse" : "Expand")
            if open {
                VStack(alignment: .leading, spacing: DS.Spacing.xs) { content() }
                    .font(DS.Typography.meta)
                    .foregroundStyle(DS.Palette.inkSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .transition(.opacity)
            }
        }
    }
}

/// Bullet list used inside explanations and technical sections.
struct BulletList: View {
    let items: [String]
    var symbol: String = "circle.fill"

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, text in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Image(systemName: symbol).font(.system(size: 5)).foregroundStyle(DS.Palette.inkTertiary)
                    Text(text).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

// MARK: Error / loading for a whole panel

struct PanelState: View {
    let loading: Bool
    let error: String?
    var title: String = "Unavailable"
    var retry: (() -> Void)? = nil

    var body: some View {
        if let error {
            EmptyStateView(symbol: "wifi.exclamationmark", title: title, message: error, tone: .critical,
                           actionTitle: retry == nil ? nil : "Retry", action: retry)
                .dsCard()
        } else if loading {
            LoadingSkeleton()
        }
    }
}

/// Shimmer-free skeleton (respects Reduce Motion by default).
struct LoadingSkeleton: View {
    var rows: Int = 3

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            RoundedRectangle(cornerRadius: 6).fill(DS.Palette.surfaceMuted).frame(width: 180, height: 14)
            ForEach(0..<rows, id: \.self) { i in
                RoundedRectangle(cornerRadius: 6).fill(DS.Palette.surfaceMuted)
                    .frame(maxWidth: i == rows - 1 ? 260 : .infinity)
                    .frame(height: 12)
            }
            ProgressView().padding(.top, 2)
        }
        .dsCard()
        .accessibilityLabel("Loading")
    }
}

// MARK: Adaptive sheets (wide on iPad)

/// iPad (regular width): explanations and detail views open full screen instead of the narrow form sheet, so tables
/// and charts are readable in portrait and landscape. iPhone / compact: a normal sheet. Content keeps its own
/// "Done" button and a readable maximum width.
private struct AdaptiveItemSheet<Item: Identifiable, Sheet: View>: ViewModifier {
    @Binding var item: Item?
    let sheet: (Item) -> Sheet
    @Environment(\.horizontalSizeClass) private var sizeClass

    func body(content: Content) -> some View {
        content
            .sheet(item: Binding(get: { sizeClass == .regular ? nil : item }, set: { item = $0 }), content: sheet)
            .fullScreenCover(item: Binding(get: { sizeClass == .regular ? item : nil }, set: { item = $0 }), content: sheet)
    }
}

private struct AdaptiveFlagSheet<Sheet: View>: ViewModifier {
    @Binding var isPresented: Bool
    let sheet: () -> Sheet
    @Environment(\.horizontalSizeClass) private var sizeClass

    func body(content: Content) -> some View {
        content
            .sheet(isPresented: Binding(get: { sizeClass != .regular && isPresented }, set: { isPresented = $0 }), content: sheet)
            .fullScreenCover(isPresented: Binding(get: { sizeClass == .regular && isPresented }, set: { isPresented = $0 }), content: sheet)
    }
}

extension View {
    func adaptiveSheet<Item: Identifiable, Sheet: View>(item: Binding<Item?>, @ViewBuilder content: @escaping (Item) -> Sheet) -> some View {
        modifier(AdaptiveItemSheet(item: item, sheet: content))
    }

    func adaptiveSheet<Sheet: View>(isPresented: Binding<Bool>, @ViewBuilder content: @escaping () -> Sheet) -> some View {
        modifier(AdaptiveFlagSheet(isPresented: isPresented, sheet: content))
    }
}
