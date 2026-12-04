import Charts
import SwiftUI

// v21.0 — building blocks shared by the 13 unified modules.

// MARK: - Dates (source local time is displayed exactly as recorded — no time-zone shift on the device)

enum PlatDate {
    private static let utc = TimeZone(identifier: "UTC") ?? .current
    private static let parsers: [DateFormatter] = ["yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXXXX", "yyyy-MM-dd'T'HH:mm:ssXXXXX",
                                                    "yyyy-MM-dd'T'HH:mm:ss.SSSSSS", "yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd'T'HH:mm",
                                                    "yyyy-MM-dd", "yyyy-MM"].map { f in
        let d = DateFormatter()
        d.locale = Locale(identifier: "en_US_POSIX")
        d.timeZone = utc
        d.dateFormat = f
        return d
    }

    /// Timestamps without an offset are source local time; they are parsed on a UTC clock so they display unchanged.
    static func parse(_ s: String?) -> Date? {
        guard let s, !s.isEmpty else { return nil }
        for p in parsers { if let d = p.date(from: s) { return d } }
        return nil
    }

    static func text(_ s: String?, style: String = "d MMM yyyy") -> String {
        guard let d = parse(s) else { return s ?? "—" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.timeZone = utc
        f.dateFormat = style
        return f.string(from: d)
    }

    /// The same wall-clock time as `parse`, as an instant in the device's zone, for charts. Swift Charts labels its date
    /// axes in the device's zone and does not follow the view's time-zone setting, so a chart of `parse` dates on a UAE
    /// iPad (UTC+4) drew virtual 04:00 at "8 AM". Plotted with this, the axis reads the source clock, like the text.
    static func chartDate(_ s: String?) -> Date? {
        guard let d = parse(s) else { return nil }
        return d.addingTimeInterval(-TimeInterval(TimeZone.current.secondsFromGMT(for: d)))
    }

    /// Server-generated instants (with an offset) shown in the device's own time zone.
    static func local(_ s: String?) -> String {
        guard let s, let d = parse(s) else { return s ?? "—" }
        return d.formatted(date: .abbreviated, time: .shortened)
    }
}

/// Localized currency symbols are presentation only. The backend's ISO currency and original
/// stored amounts remain unchanged; no FX conversion is ever performed.
enum PlatformCurrency {
    static func symbol(_ code: String) -> String {
        switch code.uppercased() {
        case "CNY": return "¥"
        case "AED": return "د.إ"
        case "USD": return "$"
        case "EUR": return "€"
        case "GBP": return "£"
        default: return code.uppercased()
        }
    }

    static func isCode(_ unit: String) -> Bool { ["CNY", "AED", "USD", "EUR", "GBP"].contains(unit.uppercased()) }

    static func money(_ amount: Double?, _ currency: String) -> String {
        guard let amount else { return "—" }
        return signed(PlatJSON.formatMoney(amount), currency)
    }

    static func rate(_ amount: Double?, _ currency: String) -> String {
        guard let amount else { return "—" }
        return signed(PlatJSON.formatRate(amount), currency) + "/kWh"
    }

    /// The minus goes before the symbol: "-¥7,150.98", not "¥-7,150.98".
    private static func signed(_ number: String, _ currency: String) -> String {
        number.hasPrefix("-") ? "-\(symbol(currency))\(number.dropFirst())" : "\(symbol(currency))\(number)"
    }
}

// MARK: - Evidence label badge

extension PlatTone {
    var color: Color {
        switch self {
        case .actual: return DS.Palette.teal
        case .derived: return DS.Palette.cyan
        case .forecast: return DS.Palette.blue
        case .replay: return DS.Palette.amber
        case .simulated: return DS.Palette.violet
        case .test: return DS.Palette.red
        case .neutral: return DS.Palette.gray
        }
    }
    var soft: Color {
        switch self {
        case .actual: return DS.Palette.tealSoft
        case .derived: return DS.Palette.blueSoft
        case .forecast: return DS.Palette.blueSoft
        case .replay: return DS.Palette.amberSoft
        case .simulated: return DS.Palette.violetSoft
        case .test: return DS.Palette.redSoft
        case .neutral: return DS.Palette.graySoft
        }
    }
}

/// The evidence label exactly as the server sent it (HISTORICAL ACTUAL, FORECAST, SIMULATED, …); colour is secondary.
struct EvidenceLabel: View {
    let text: String

    var body: some View {
        let tone = PlatLabelTone.tone(text)
        Text(text.uppercased())
            .font(DS.Typography.micro)
            .tracking(0.4)
            .lineLimit(2)
            .foregroundStyle(tone.color)
            .padding(.horizontal, DS.Spacing.xs)
            .padding(.vertical, DS.Spacing.xxs)
            .background(tone.soft, in: Capsule())
            .accessibilityLabel("Evidence: \(text)")
    }
}

// v21.4: No global data-mode selector. Historical analysis, replay, forecasting,
// what-if planning and cybersecurity are accessed within their own modules.

/// Virtual operating status, kept separate from "Backend connected" so it is never mistaken for physically connected chargers.
struct OpsStatusPill: View {
    @EnvironmentObject private var platform: PlatformStore
    /// The screen's own live snapshot, when it has one (Home). The pill polls every 3 s and Home every ~6 s, so with
    /// separate reads the pill said "8/8 charging" above a page saying "7 of 8 chargers"; with this they always agree.
    var snapshot: PlatOpsPreview? = nil

    var body: some View {
        if platform.mode == .operations, let o = platform.ops.value {
            let status = snapshot?.status ?? o.status
            let counts = snapshot?.counts ?? o.counts
            let running = status == "RUNNING"
            LivePill(text: running ? "Virtual site running · \(counts.charging)/\(counts.chargers) charging" : "Virtual site paused",
                     tone: running ? .healthy : .warning, live: running)
                .accessibilityLabel(running ? "Virtual operations running" : "Virtual operations paused")
        }
    }
}

extension PlatformStore {
    /// Evidence labels are shown only where they differ from the current view's own label (no repetition on every card).
    func showsLabel(_ label: String?) -> Bool {
        guard let label, !label.isEmpty else { return false }
        return label.uppercased() != (home.value?.modeLabel ?? "").uppercased()
    }
}

// MARK: - Data source indicator + panel

struct DataSourceButton: View {
    @EnvironmentObject private var platform: PlatformStore
    @State private var open = false

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: DS.Spacing.xs) {
                Image(systemName: "info.circle")
                Text("Data source")
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .font(DS.Typography.meta.weight(.semibold))
            .foregroundStyle(DS.Palette.ink)
            .padding(.horizontal, DS.Spacing.s)
            .frame(minHeight: DS.Layout.minTouch)
            .background(DS.Palette.surface, in: Capsule())
            .overlay(Capsule().strokeBorder(DS.Palette.hairline))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Data source information")
        .sheet(isPresented: $open) {
            NavigationStack {
                DataSourcePanel()
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { open = false } } }
            }
        }
    }
}

struct DataSourcePanel: View {
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Spacing.l) {
                if platform.mode == .operations, let o = platform.ops.value { OpsSourceCard(o: o) }
                if let d = platform.home.value?.dataSource ?? platform.workspace.value?.dataSource {
                    HStack(alignment: .top, spacing: DS.Spacing.m) {
                        Text(d.flag ?? "").font(.system(size: 40))
                        VStack(alignment: .leading, spacing: 4) {
                            Text(d.displayName).font(.title2.weight(.bold)).foregroundStyle(DS.Palette.ink)
                            Text([d.country, d.coverage].compactMap { $0 }.joined(separator: " · "))
                                .font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
                            if let c = d.classification { EvidenceLabel(text: c) }
                        }
                    }
                    if let s = d.sourceDescription {
                        Text(s).font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                    }
                    if let lim = d.limitations, !lim.isEmpty {
                        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                            SectionHeader("Limitations", symbol: "exclamationmark.triangle")
                            BulletList(items: lim)
                        }
                        .dsCard()
                    }
                }
                if let raw = platform.dataSourceRaw ?? platform.homeRaw?["data_source"] {
                    JSONSectionView(title: "Provenance and import record", value: raw,
                                    hidden: ["workspace", "display_name", "flag", "country", "coverage", "classification",
                                             "source_description", "limitations", "indicator"])
                } else {
                    LoadingSkeleton()
                }
            }
            .padding(DS.Spacing.l)
        }
        .background(DS.Palette.background.ignoresSafeArea())
        .navigationTitle("Data Source Information")
        .task { if platform.dataSourceRaw == nil { await platform.refreshWorkspace() } }
    }
}

/// Virtual operations: what drives them, how they are priced, and the advanced controls (kept out of the main screens).
struct OpsSourceCard: View {
    let o: PlatOpsState
    @EnvironmentObject private var platform: PlatformStore
    @State private var confirmReset = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Virtual Operations", subtitle: o.notTelemetry, symbol: "bolt.circle")
                Spacer()
                EvidenceLabel(text: o.label)
            }
            KeyValueRow(label: "Driven by", value: o.basis)
            KeyValueRow(label: "Pricing", value: o.pricing)
            KeyValueRow(label: "Virtual time", value: PlatDate.text(o.clock, style: "EEE d MMM yyyy, HH:mm"))
            KeyValueRow(label: "Running since", value: PlatDate.text(o.startedClock, style: "d MMM yyyy, HH:mm"))
            Text("Assumptions").font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
            BulletList(items: o.assumptions)
            OpsControls(o: o)
        }
        .dsCard()
    }
}

/// Pause / resume and speed of the virtual clock (advanced; the site runs by itself).
struct OpsControls: View {
    let o: PlatOpsState
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        HStack(spacing: DS.Spacing.s) {
            Button {
                Task { await platform.controlOps(o.status == "RUNNING" ? "pause" : "resume") }
            } label: {
                Label(o.status == "RUNNING" ? "Pause" : "Resume", systemImage: o.status == "RUNNING" ? "pause.fill" : "play.fill")
            }
            .buttonStyle(.bordered)
            Menu {
                ForEach(o.speeds, id: \.self) { v in
                    Button(v >= 3600 ? "Real time" : "1 h = \(Int(v)) s") { Task { await platform.controlOps("speed", secondsPerHour: v) } }
                }
            } label: {
                Label(o.secondsPerHour >= 3600 ? "Real time" : "1 virtual hour = \(Int(o.secondsPerHour)) s", systemImage: "speedometer")
            }
            .buttonStyle(.bordered)
            Spacer(minLength: 0)
        }
        .font(DS.Typography.meta.weight(.semibold))
    }
}

// MARK: - Module scaffold (header + mode bar + content)

struct ModuleScaffold<Content: View>: View {
    let title: String
    let subtitle: String
    @ViewBuilder let content: (Bool) -> Content
    var onRefresh: (() async -> Void)? = nil
    /// Live snapshot shown on this screen (see OpsStatusPill.snapshot); nil uses the pill's own poll.
    var liveSnapshot: PlatOpsPreview? = nil

    var body: some View {
        ScreenScaffold(title: title, subtitle: subtitle, content: { wide in
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.s) {
                    DataSourceButton()
                    Spacer(minLength: 0)
                    OpsStatusPill(snapshot: liveSnapshot)
                }
                VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                    DataSourceButton()
                    OpsStatusPill(snapshot: liveSnapshot)
                }
            }
            content(wide)
        }, onRefresh: onRefresh)
        .toolbar(.hidden, for: .navigationBar)
    }
}

/// Loading / error / content for a LoadState.
struct LoadView<T, Content: View>: View {
    let state: LoadState<T>
    var title = "Unavailable"
    var retry: (() -> Void)? = nil
    @ViewBuilder let content: (T) -> Content

    var body: some View {
        if let v = state.value {
            content(v)
        } else if let e = state.errorMessage {
            PanelState(loading: false, error: e, title: title, retry: retry)
        } else {
            LoadingSkeleton(rows: 4).dsCard()
        }
    }
}

// MARK: - Generic, order-preserving JSON section renderer

/// Renders a server object as a card: a `label` field as an evidence badge, short scalars as metric tiles, long texts
/// as paragraphs, number arrays as a small bar chart, string arrays as bullets, object arrays as tables and number
/// matrices as a heat map. Nothing is computed on the device; empty / null values show as "—".
struct JSONSectionView: View {
    let title: String
    let value: PlatJSON
    var hidden: Set<String> = ["workspace", "mode"]
    var depth = 0
    /// Values are shares (0–1) shown as percentages: a what-if run's occupancy per post read "0.5257".
    var asPercent = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .firstTextBaseline) {
                Text(title).font(depth == 0 ? DS.Typography.section : DS.Typography.body.weight(.semibold))
                    .foregroundStyle(DS.Palette.ink)
                Spacer(minLength: DS.Spacing.s)
                if let l = value["label"]?.string { EvidenceLabel(text: l) }
            }
            content
        }
        .modifier(SectionSurface(depth: depth))
    }

    @ViewBuilder private var content: some View {
        switch value {
        case .object(let pairs):
            let shown = pairs.filter { !hidden.contains($0.0) && $0.0 != "label" }
            let tiles = shown.filter { $0.1.isScalar && !isLong($0.1) }
            let texts = shown.filter { isLong($0.1) }
            let nested = shown.filter { !$0.1.isScalar }
            if !tiles.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 170), spacing: DS.Spacing.s, alignment: .topLeading)],
                          alignment: .leading, spacing: DS.Spacing.s) {
                    ForEach(Array(tiles.enumerated()), id: \.offset) { _, kv in
                        MetricTile(label: PlatJSON.humanize(kv.0),
                                   value: asPercent && kv.1.double != nil ? Fmt.percent(kv.1.double, digits: 1) : kv.1.jsonText)
                    }
                }
            }
            ForEach(Array(texts.enumerated()), id: \.offset) { _, kv in
                VStack(alignment: .leading, spacing: 2) {
                    Text(PlatJSON.humanize(kv.0)).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
                    Text(kv.1.jsonText).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            }
            ForEach(Array(nested.enumerated()), id: \.offset) { _, kv in
                JSONNestedView(key: kv.0, value: kv.1, depth: depth)
            }
        case .array:
            JSONNestedView(key: "", value: value, depth: depth)
        default:
            Text(value.displayText).font(DS.Typography.body)
        }
    }

    private func isLong(_ v: PlatJSON) -> Bool {
        if case .string(let s) = v { return s.count > 48 }
        return false
    }
}

private struct SectionSurface: ViewModifier {
    let depth: Int
    func body(content: Content) -> some View {
        if depth == 0 { content.dsCard() } else { content.dsInset() }
    }
}

private struct JSONNestedView: View {
    let key: String
    let value: PlatJSON
    let depth: Int

    var body: some View {
        let title = PlatJSON.humanize(key)
        switch value {
        case .array(let items) where items.isEmpty:
            KeyValueRow(label: title, value: "None")
        case .array(let items) where key.hasSuffix("_ids") && items.allSatisfy({ $0.double != nil }):
            // Identifiers are a list, not a quantity: "Post IDs 21, 22, … 28" was drawn as a bar chart.
            KeyValueRow(label: title, value: items.map(\.displayText).joined(separator: ", "))
        case .array(let items) where items.allSatisfy({ $0.double != nil || $0.isNull }):
            NumberStrip(title: title, values: items.map { $0.double })
        case .array(let items) where items.allSatisfy({ $0.string != nil }):
            VStack(alignment: .leading, spacing: 4) {
                if !title.isEmpty { Text(title).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary) }
                BulletList(items: items.compactMap { $0.string })
            }
        case .array(let items) where items.allSatisfy({ $0.array != nil }):
            MatrixHeatmap(title: title, rows: items.map { ($0.array ?? []).map { $0.double ?? 0 } })
        case .array(let items) where items.allSatisfy({ $0.pairs != nil }):
            JSONTable(title: title, rows: items)
        case .object(let pairs) where pairs.isEmpty:
            KeyValueRow(label: title, value: "None")          // an empty "Rejected" section showed only its heading
        case .object:
            if depth < 3 {
                JSONSectionView(title: title, value: value, hidden: [], depth: depth + 1, asPercent: key.hasSuffix("occupancy"))
            } else {
                KeyValueRow(label: title, value: value.displayText)
            }
        default:
            KeyValueRow(label: title, value: value.jsonText)
        }
    }
}

/// Table for an array of objects (columns = scalar keys of the first row, in server order).
struct JSONTable: View {
    let title: String
    let rows: [PlatJSON]
    @State private var expanded = false

    var body: some View {
        let cols = Array((rows.first?.pairs ?? []).filter { $0.1.isScalar }.map { $0.0 }.prefix(9))
        let shown = expanded ? rows : Array(rows.prefix(12))
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            if !title.isEmpty {
                HStack {
                    Text(title).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary)
                    Spacer()
                    Text("\(rows.count) rows").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            ScrollView(.horizontal, showsIndicators: true) {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                    GridRow {
                        ForEach(cols, id: \.self) { c in
                            Text(PlatJSON.humanize(c)).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(Array(shown.enumerated()), id: \.offset) { _, r in
                        GridRow {
                            ForEach(cols, id: \.self) { c in
                                Text(r[c]?.jsonText ?? "—").font(.caption.monospacedDigit()).foregroundStyle(DS.Palette.ink)
                                    .lineLimit(2)
                            }
                        }
                    }
                }
                .padding(.vertical, 4)
            }
            if rows.count > 12 {
                Button(expanded ? "Show fewer" : "Show all \(rows.count)") { withAnimation { expanded.toggle() } }
                    .font(DS.Typography.meta.weight(.semibold))
            }
        }
    }
}

/// Small bar strip for a number array (e.g. occupancy by hour, estimated hourly energy).
struct NumberStrip: View {
    let title: String
    let values: [Double?]

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if !title.isEmpty { Text(title).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary) }
            Chart {
                ForEach(Array(values.enumerated()), id: \.offset) { i, v in
                    if let v {
                        BarMark(x: .value("Index", i), y: .value("Value", v))
                            .foregroundStyle(DS.Palette.cyan.opacity(0.8))
                    }
                }
            }
            .chartXAxis(.hidden)
            .frame(height: 90)
            .accessibilityLabel("\(title): \(values.count) values")
        }
    }
}

/// Heat map for a number matrix (e.g. recorded arrivals by weekday × hour).
struct MatrixHeatmap: View {
    let title: String
    let rows: [[Double]]

    var body: some View {
        let peak = max(rows.flatMap { $0 }.max() ?? 1, 1)
        VStack(alignment: .leading, spacing: 4) {
            if !title.isEmpty { Text(title).font(DS.Typography.micro).foregroundStyle(DS.Palette.inkTertiary) }
            VStack(spacing: 2) {
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    HStack(spacing: 2) {
                        ForEach(Array(row.enumerated()), id: \.offset) { _, v in
                            RoundedRectangle(cornerRadius: 2)
                                .fill(DS.Palette.teal.opacity(0.08 + 0.92 * v / peak))
                                .frame(height: 14)
                        }
                    }
                }
            }
            .accessibilityLabel("\(title): heat map, \(rows.count) rows")
        }
    }
}

// MARK: - Executive chart (recorded · forecast · simulated are separate series)
// The forecast targets (+1/+6/+24 h or +1/+7/+14 d) keep their own dots and P10–P90 bars; a dashed guide line and a
// shaded band join the latest recorded value to those targets so the outlook reads as a line. Points between targets
// are visual interpolation only, not forecasts.

struct PlatExecutiveChart: View {
    let chart: PlatChart
    var connected: Bool = false

    private struct P: Identifiable { let id: Int; let date: Date; let value: Double }
    private struct F: Identifiable { let id: Int; let date: Date; let p50: Double; let p10: Double?; let p90: Double?; let horizon: Int }
    private struct B: Identifiable { let id: Int; let date: Date; let mid: Double; let lo: Double; let hi: Double }

    var body: some View {
        let actual = (chart.actual ?? []).enumerated().compactMap { i, p -> P? in
            guard let d = PlatDate.chartDate(p.periodStart), let v = p.value else { return nil }
            return P(id: i, date: d, value: v)
        }
        let simulated = (chart.simulated ?? []).enumerated().compactMap { i, p -> P? in
            guard let d = PlatDate.chartDate(p.periodStart), let v = p.value else { return nil }
            return P(id: i, date: d, value: v)
        }
        let fc = (chart.forecast ?? []).enumerated().compactMap { i, f -> F? in
            guard let d = PlatDate.chartDate(f.target), let v = f.p50 else { return nil }
            return F(id: i, date: d, p50: v, p10: f.p10, p90: f.p90, horizon: f.horizon)
        }
        // Forecast path: latest recorded value → each target's P50 (band: P10–P90), in time order.
        let fcSorted = fc.sorted { $0.date < $1.date }
        var path: [B] = []
        if let a = actual.max(by: { $0.date < $1.date }), let first = fcSorted.first, a.date < first.date {
            path.append(B(id: -1, date: a.date, mid: a.value, lo: a.value, hi: a.value))
        }
        path += fcSorted.map { B(id: $0.id, date: $0.date, mid: $0.p50, lo: $0.p10 ?? $0.p50, hi: $0.p90 ?? $0.p50) }
        // Energy is never negative: start the axis at 0 and leave a little headroom above the highest value or P90.
        let yHigh = max(actual.map(\.value).max() ?? 0, simulated.map(\.value).max() ?? 0, path.map(\.hi).max() ?? 0)
        let yLow = min(0, actual.map(\.value).min() ?? 0, path.map(\.lo).min() ?? 0)
        let yDomain = yLow...(yHigh > yLow ? yHigh * 1.08 : yLow + 1)
        var legend: [LegendItem] = []
        if !actual.isEmpty { legend.append(LegendItem(label: chart.actualLabel ?? "Recorded", color: DS.Palette.observed)) }
        if !fc.isEmpty { legend.append(LegendItem(label: (chart.forecastLabel ?? "Forecast") + " · P50 with P10–P90", color: DS.Palette.blue)) }
        if !simulated.isEmpty { legend.append(LegendItem(label: chart.simulatedLabel ?? "SIMULATED", color: DS.Palette.violet, dashed: true)) }

        return ChartCard(title: chart.period == "MONTH" ? "Monthly energy" : chart.period == "HOUR" ? "Hourly energy" : "Daily energy",
                         subtitle: chart.note, badge: chart.unit, badgeTone: .info, legend: legend) { _ in
            Chart {
                if path.count > 1 {
                    ForEach(path) { b in
                        AreaMark(x: .value("Period", b.date), yStart: .value("P10", b.lo), yEnd: .value("P90", b.hi),
                                 series: .value("Series", "Forecast band"))
                            .foregroundStyle(DS.Palette.blue.opacity(0.16))
                            .interpolationMethod(.monotone)
                    }
                }
                ForEach(actual) { p in
                    LineMark(x: .value("Period", p.date), y: .value("Recorded", p.value), series: .value("Series", "Recorded"))
                        .foregroundStyle(DS.Palette.observed)
                        .interpolationMethod(.monotone)
                }
                if path.count > 1 {
                    ForEach(connected ? fcSorted.map { B(id: $0.id, date: $0.date, mid: $0.p50, lo: $0.p10 ?? $0.p50, hi: $0.p90 ?? $0.p50) } : path) { b in
                        LineMark(x: .value("Period", b.date), y: .value("Forecast", b.mid), series: .value("Series", "Forecast"))
                            .foregroundStyle(DS.Palette.blue)
                            .lineStyle(StrokeStyle(lineWidth: 2.5, dash: [6, 4]))
                            .interpolationMethod(connected ? .linear : .monotone)
                    }
                }
                ForEach(simulated) { p in
                    LineMark(x: .value("Period", p.date), y: .value("Simulated", p.value), series: .value("Series", "Simulated"))
                        .foregroundStyle(DS.Palette.violet)
                        .lineStyle(StrokeStyle(lineWidth: 2, dash: [6, 4]))
                }
                ForEach(fc) { f in
                    if let lo = f.p10, let hi = f.p90 {
                        RuleMark(x: .value("Target", f.date), yStart: .value("P10", lo), yEnd: .value("P90", hi))
                            .foregroundStyle(DS.Palette.blue.opacity(0.45))
                            .lineStyle(StrokeStyle(lineWidth: 6))
                    }
                    PointMark(x: .value("Target", f.date), y: .value("P50", f.p50))
                        .foregroundStyle(DS.Palette.blue)
                        .symbolSize(70)
                        .annotation(position: .top) {
                            Text("+\(f.horizon)").font(.caption2).foregroundStyle(DS.Palette.blue)
                        }
                }
            }
            .chartYScale(domain: yDomain)
            .chartPlotStyle { $0.clipped() }
            .chartYAxisLabel(chart.unit ?? "")
            .accessibilityLabel("Energy chart: \(actual.count) recorded periods, \(fc.count) forecast targets, \(simulated.count) simulated periods")
        }
    }
}

// MARK: - Small helpers

struct ActionMessages: View {
    @EnvironmentObject private var platform: PlatformStore

    var body: some View {
        if let e = platform.actionError {
            WarningBanner(tone: .critical, title: "Not completed", message: e)
        }
        if let m = platform.actionMessage {
            WarningBanner(tone: .healthy, title: "Done", message: m)
        }
    }
}

extension View {
    /// Card used for a plain list of explanatory notes.
    func platNote(_ text: String?) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            self
            if let text, !text.isEmpty {
                Text(text).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
