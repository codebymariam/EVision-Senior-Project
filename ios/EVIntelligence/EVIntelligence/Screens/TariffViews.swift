import Charts
import SwiftUI

/// v21.5 — Tariff Management. The prices are already IN the editable fields when the screen opens: the active tariff written
/// out period by period (China workspaces: the seven imported time-of-use rates as an adopted scenario; KU and External Research:
/// free charging at 0 per kWh). Edit any rate, make any period or day free, switch to a weekly calendar, then save as a new
/// version — immediately active, active from a date, or kept as a draft. The imported schedule stays unchanged as reference data
/// and can be restored into the fields or compared with the edited prices at any time. Customer prices only: the electricity
/// purchasing cost is configured separately in Finance.
struct PlatformTariffView: View {
    @EnvironmentObject private var platform: PlatformStore
    @EnvironmentObject private var app: AppState
    @State private var draft = PlatTariffDraft()
    @State private var baseline = PlatTariffDraft()
    @State private var loadedFor: Int? = -1
    @State private var whenEffective = "NOW"
    @State private var effectiveDate = Date().addingTimeInterval(86_400)
    @State private var localError: String?

    var body: some View {
        ModuleScaffold(title: "Tariffs", subtitle: "Customer prices per kWh — edit the schedule, save versions, compare with the reference", content: { wide in
            ActionMessages()
            LoadView(state: platform.tariffs, title: "Tariffs unavailable", retry: { Task { await platform.refreshTariffs() } }) { list in
                activeCard(list)
                RecommendationsStrip(module: "tariffs", tab: .tariffs)
                if wide {
                    HStack(alignment: .top, spacing: DS.Spacing.l) {
                        editor(list).frame(maxWidth: .infinity)
                        VStack(spacing: DS.Spacing.l) {
                            comparison(list)
                            if let ref = list.reference { referenceCard(ref, list) }
                        }
                        .frame(maxWidth: .infinity)
                    }
                } else {
                    editor(list)
                    comparison(list)
                    if let ref = list.reference { referenceCard(ref, list) }
                }
                versions(list)
            }
        }, onRefresh: { await platform.refreshTariffs() })
        .task { await platform.refreshTariffs() }
        .onChange(of: platform.tariffs.value?.active?.id) { _, _ in loadFromServer(force: false) }
        .onAppear { loadFromServer(force: false) }
    }

    private var dirty: Bool { draft != baseline }

    /// Fill the fields from the server's stored form — never over unsaved edits.
    private func loadFromServer(force: Bool) {
        guard let list = platform.tariffs.value, let form = list.editor else { return }
        let id = list.active?.id ?? 0
        if !force && (loadedFor == id || (dirty && loadedFor != -1)) { return }     // never over unsaved edits
        let d = PlatTariffDraft.from(form: form)
        draft = d
        baseline = d
        loadedFor = id
        Task { await platform.compareWithReference(d) }
    }

    private func symbol(_ list: PlatTariffList) -> String { list.currencySymbol ?? PlatformCurrency.symbol(list.currency) }

    // MARK: active tariff

    private func activeCard(_ list: PlatTariffList) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            HStack {
                Eyebrow(text: "Active customer tariff")
                Spacer()
                StatusBadge(text: "\(symbol(list)) · \(list.currency)", tone: .info, symbol: "banknote")
            }
            if let a = list.active {
                HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.s) {
                    Text("Version \(a.version)").font(.title3.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Text(a.name).font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
                    if a.isReferenceAdopted == true { StatusBadge(text: "Adopted scenario", tone: .warning, symbol: "doc.on.doc") }
                }
                if a.mode == "FREE" {
                    Text("FREE OF CHARGE — \(symbol(list))0/kWh").font(.title2.weight(.bold)).foregroundStyle(DS.Palette.emerald)
                } else {
                    Text(a.description ?? a.mode).font(DS.Typography.body.weight(.medium)).foregroundStyle(DS.Palette.ink)
                }
                Label(a.effectiveText ?? "In effect", systemImage: "calendar.badge.clock").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            } else {
                Text("No tariff is active in this workspace.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            ForEach(list.scheduled ?? []) { s in
                WarningBanner(tone: .info, title: "Scheduled: version \(s.version) from \(PlatDate.text(s.effectiveFrom)) (virtual date)",
                              message: s.description)
            }
            if let n = list.note { Text(n).font(.caption).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsHero()
    }

    // MARK: editor (prefilled)

    private func editor(_ list: PlatTariffList) -> some View {
        let sym = symbol(list)
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Prices", subtitle: "Every period and rate, as saved — edit directly", symbol: "square.and.pencil")
                Spacer()
                if dirty { StatusBadge(text: "Unsaved changes", tone: .warning, symbol: "pencil") }
            }
            Picker("Schedule", selection: $draft.scheduleType) {
                Text("Same every day").tag("EVERY_DAY")
                Text("Weekdays and weekend").tag("WEEKLY")
            }
            .pickerStyle(.segmented)
            .onChange(of: draft.scheduleType) { _, t in
                if t == "WEEKLY" && draft.weekendPeriods == PlatTariffDraft().weekendPeriods { draft.weekendPeriods = draft.periods }
            }
            if draft.scheduleType == "WEEKLY" {
                PeriodRowsEditor(title: "Weekdays (Mon–Fri)", periods: $draft.periods, symbol: sym)
                PeriodRowsEditor(title: "Weekend (Sat–Sun)", periods: $draft.weekendPeriods, symbol: sym)
                DayOverrideEditor(draft: $draft, symbol: sym)
                SpecialDateEditor(dates: $draft.specialDates, symbol: sym)
            } else {
                PeriodRowsEditor(title: "Every day", periods: $draft.periods, symbol: sym)
            }
            HStack {
                Text("Service fee").font(DS.Typography.body)
                Spacer()
                MoneyField(value: $draft.serviceFeePerKwh, symbol: sym)
                Text("/kWh").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
            }
            Divider()
            Picker("Takes effect", selection: $whenEffective) {
                Text("Immediately").tag("NOW")
                Text("From a date").tag("DATE")
            }
            .pickerStyle(.segmented)
            if whenEffective == "DATE" {
                DatePicker("Effective from (virtual date)", selection: $effectiveDate, displayedComponents: .date)
            }
            TextField("Version name (optional)", text: $draft.name).textFieldStyle(.dsField)
            if let e = localError { WarningBanner(tone: .critical, title: "Check the periods", message: e) }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: DS.Spacing.s) { actionButtons(list) }
                VStack(alignment: .leading, spacing: DS.Spacing.s) { actionButtons(list) }
            }
            BulletList(items: list.rules ?? [])
        }
        .dsCard()
    }

    @ViewBuilder private func actionButtons(_ list: PlatTariffList) -> some View {
        Button { Task { await save(activate: true) } } label: {
            Label(whenEffective == "NOW" ? "Save and activate" : "Save and schedule", systemImage: "checkmark.circle.fill")
        }
        .buttonStyle(.borderedProminent)
        .disabled(platform.busy)
        Button { Task { await save(activate: false) } } label: { Label("Save as draft version", systemImage: "tray.and.arrow.down") }
            .buttonStyle(.bordered)
            .disabled(platform.busy)
        if let ref = list.reference {
            Button { restoreReference(ref) } label: { Label("Restore imported schedule", systemImage: "arrow.uturn.backward") }
                .buttonStyle(.bordered)
        } else {
            Button { restoreFree() } label: { Label("Restore free charging", systemImage: "arrow.uturn.backward") }
                .buttonStyle(.bordered)
        }
        if dirty {
            Button("Discard changes") { draft = baseline; localError = nil; Task { await platform.compareWithReference(draft) } }
                .buttonStyle(.bordered)
        }
    }

    private func restoreReference(_ ref: PlatTariffReference) {
        draft.scheduleType = "EVERY_DAY"
        draft.periods = ref.periods.map { PlatTariffDraft.Period(start: $0.start, end: $0.end, price: $0.price, free: $0.price == 0) }
        draft.serviceFeePerKwh = 0
        draft.dayRules = [:]
        draft.dayPeriods = [:]
        draft.specialDates = []
        draft.name = "Imported time-of-use schedule (adopted scenario)"
        localError = nil
        platform.actionMessage = "The imported schedule is back in the fields. Save it to make it a new version."
        Task { await platform.compareWithReference(draft) }
    }

    private func restoreFree() {
        draft.scheduleType = "EVERY_DAY"
        draft.periods = [PlatTariffDraft.Period(start: "00:00", end: "24:00", price: 0, free: true)]
        draft.serviceFeePerKwh = 0
        draft.dayRules = [:]
        draft.specialDates = []
        draft.name = "Free charging"
        localError = nil
        Task { await platform.compareWithReference(draft) }
    }

    private func save(activate: Bool) async {
        if let e = PeriodCheck.problem(draft) { localError = e; return }
        localError = nil
        var d = draft
        d.activate = activate
        d.effectiveFrom = whenEffective == "DATE" ? PeriodCheck.isoDay(effectiveDate) : nil
        if d.name.isEmpty { d.name = activate ? "Edited prices" : "Draft prices" }
        if await platform.saveTariff(d) {
            baseline = draft
            if activate && whenEffective == "NOW" { loadFromServer(force: true) }   // the fields now show the new active version
        }
    }

    // MARK: comparison with the reference / active tariff

    @ViewBuilder private func comparison(_ list: PlatTariffList) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader(list.reference != nil ? "Edited prices versus the imported reference" : "Edited prices versus the active tariff",
                              subtitle: "Price by hour and revenue on the same sessions", symbol: "arrow.left.arrow.right")
                Spacer()
                Button { Task { await platform.compareWithReference(draft) } } label: { Label("Compare", systemImage: "arrow.clockwise") }
                    .buttonStyle(.bordered).font(.caption.weight(.semibold))
            }
            switch platform.tariffCompareRef {
            case .idle: Text("Tap Compare to see the difference.").font(.caption).foregroundStyle(DS.Palette.inkSecondary)
            case .loading: LoadingSkeleton(rows: 3)
            case .failed(let e): WarningBanner(tone: .critical, title: "Not comparable", message: e)
            case .loaded(let v): CompareReferenceView(data: v)
            }
        }
        .dsCard()
    }

    private func referenceCard(_ ref: PlatTariffReference, _ list: PlatTariffList) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack {
                SectionHeader("Imported schedule (reference data)", subtitle: "\(ref.sourceFile) · \(ref.unit)", symbol: "doc.text")
                Spacer()
                EvidenceLabel(text: ref.label ?? "IMPORTED REFERENCE")
            }
            ScheduleTable(periods: ref.periods.map { PlatFormPeriod(start: $0.start, end: $0.end, price: $0.price, free: $0.price == 0) },
                          symbol: PlatformCurrency.symbol(ref.currency), sourceText: ref.periods.map { $0.sourcePeriod })
            DayScheduleStrip(periods: ref.periods.map { PlatFormPeriod(start: $0.start, end: $0.end, price: $0.price, free: nil) })
            if let n = ref.adoptedNote { Text(n).font(.caption).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            if let n = ref.note { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }

    // MARK: versions

    private func versions(_ list: PlatTariffList) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Versions", subtitle: "Every saved tariff — earlier versions are kept", symbol: "clock.arrow.circlepath")
            if list.versions.isEmpty { Text("No versions yet.").foregroundStyle(DS.Palette.inkSecondary) }
            ForEach(list.versions) { t in
                HStack(alignment: .top, spacing: DS.Spacing.s) {
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text("v\(t.version) · \(t.name)").font(DS.Typography.body.weight(.semibold))
                            StatusBadge(text: t.status.capitalized, tone: t.status == "ACTIVE" ? .healthy : (t.status == "SCHEDULED" ? .info : .neutral))
                        }
                        Text(t.description ?? t.mode).font(.caption).foregroundStyle(DS.Palette.inkSecondary)
                        Text("Saved \(PlatDate.local(t.createdAt))"
                             + (t.effectiveFrom.map { " · effective from \(PlatDate.text($0))" } ?? "")
                             + (t.activatedVirtualAt.map { " · active since virtual \(PlatDate.text($0, style: "d MMM yyyy HH:mm"))" } ?? ""))
                            .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    Spacer()
                    if t.status == "DRAFT" || t.status == "ARCHIVED" {
                        Button(t.effectiveFrom != nil ? "Activate / schedule" : "Activate") { Task { await platform.activateTariff(t.id) } }
                            .buttonStyle(.bordered)
                            .disabled(platform.busy)
                    }
                }
                Divider()
            }
        }
        .dsCard()
    }
}

// MARK: - Editing components (shared with Finance › Electricity cost)

/// A decimal field with the currency symbol in front, e.g. "¥ 0.9014".
struct MoneyField: View {
    @Binding var value: Double
    let symbol: String
    var disabled = false

    var body: some View {
        HStack(spacing: 4) {
            Text(symbol).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            TextField("0.00", value: $value, format: .number.precision(.fractionLength(0...4)))
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .monospacedDigit()
                .disabled(disabled)
                .foregroundStyle(disabled ? DS.Palette.inkTertiary : DS.Palette.ink)
                .frame(width: 86)
        }
        .padding(.horizontal, DS.Spacing.s)
        .padding(.vertical, 6)
        .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
    }
}

/// Time field "HH:MM" styled for the dark theme.
struct TimeField: View {
    @Binding var text: String

    var body: some View {
        TextField("00:00", text: $text)
            .keyboardType(.numbersAndPunctuation)
            .textInputAutocapitalization(.never)
            .multilineTextAlignment(.center)
            .monospacedDigit()
            .frame(width: 62)
            .padding(.vertical, 6)
            .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous).strokeBorder(DS.Palette.hairline))
    }
}

/// Rows of start – end – price – free, with add / remove. Prices are shown with the workspace currency symbol.
struct PeriodRowsEditor: View {
    let title: String
    @Binding var periods: [PlatTariffDraft.Period]
    let symbol: String
    var freeLabel = "Free"

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Text(title).font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(periods.indices, id: \.self) { i in
                HStack(spacing: DS.Spacing.xs) {
                    TimeField(text: $periods[i].start)
                    Text("–").foregroundStyle(DS.Palette.inkTertiary)
                    TimeField(text: $periods[i].end)
                    MoneyField(value: Binding(get: { periods[i].free ? 0 : periods[i].price },
                                              set: { periods[i].price = $0; if $0 > 0 { periods[i].free = false } }),
                               symbol: symbol, disabled: periods[i].free)
                    Text("/kWh").font(.caption).foregroundStyle(DS.Palette.inkTertiary)
                    Toggle(freeLabel, isOn: $periods[i].free).fixedSize().font(.caption)
                    Spacer(minLength: 0)
                    if periods.count > 1 {
                        Button(role: .destructive) { periods.remove(at: i) } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.plain)
                            .accessibilityLabel("Remove period")
                    }
                }
            }
            HStack {
                Button {
                    periods.append(PlatTariffDraft.Period(start: periods.last?.end == "24:00" ? "00:00" : (periods.last?.end ?? "00:00"),
                                                          end: "24:00", price: periods.last?.price ?? 0))
                } label: { Label("Add period", systemImage: "plus.circle") }
                Spacer()
                if let p = PeriodCheck.coverageProblem(periods) {
                    Label(p, systemImage: "exclamationmark.triangle").foregroundStyle(DS.Palette.amber)
                } else {
                    Label("Covers 00:00–24:00", systemImage: "checkmark.circle").foregroundStyle(DS.Palette.emerald)
                }
            }
            .font(.caption.weight(.semibold))
        }
        .dsInset()
    }
}

/// Per-day rules of a weekly calendar: template, free day, or the day's own schedule.
private struct DayOverrideEditor: View {
    @Binding var draft: PlatTariffDraft
    let symbol: String

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Text("Individual days").font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(PlatTariffDraft.days, id: \.key) { d in
                VStack(alignment: .leading, spacing: 4) {
                    Picker(d.title, selection: Binding(get: { draft.dayRules[d.key] ?? .template },
                                                       set: { draft.dayRules[d.key] = $0 })) {
                        Text(["sat", "sun"].contains(d.key) ? "Weekend prices" : "Weekday prices").tag(PlatTariffDraft.DayRule.template)
                        Text("Free all day").tag(PlatTariffDraft.DayRule.free)
                        Text("Own schedule").tag(PlatTariffDraft.DayRule.custom)
                    }
                    if draft.dayRules[d.key] == .custom {
                        PeriodRowsEditor(title: d.title, periods: Binding(get: { draft.dayPeriods[d.key] ?? draft.periods },
                                                                          set: { draft.dayPeriods[d.key] = $0 }), symbol: symbol)
                    }
                }
            }
        }
        .dsInset()
    }
}

private struct SpecialDateEditor: View {
    @Binding var dates: [PlatTariffDraft.SpecialDate]
    let symbol: String

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            Text("Special dates (holidays)").font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(dates.indices, id: \.self) { i in
                HStack(spacing: DS.Spacing.xs) {
                    TextField("YYYY-MM-DD", text: $dates[i].date).frame(width: 120).textFieldStyle(.dsField)
                    TextField("Label", text: $dates[i].label).textFieldStyle(.dsField)
                    Toggle("Free", isOn: $dates[i].free).fixedSize()
                    if !dates[i].free { MoneyField(value: $dates[i].price, symbol: symbol) }
                    Button(role: .destructive) { dates.remove(at: i) } label: { Image(systemName: "minus.circle") }.buttonStyle(.plain)
                }
            }
            Button {
                dates.append(PlatTariffDraft.SpecialDate(date: "", label: "", free: true, price: 0))
            } label: { Label("Add special date", systemImage: "plus.circle") }
                .font(.caption.weight(.semibold))
        }
        .dsInset()
    }
}

/// Client-side checks (the server validates again): every schedule covers 00:00–24:00 without gaps or overlaps.
enum PeriodCheck {
    static func minutes(_ s: String) -> Int? {
        let t = s.trimmingCharacters(in: .whitespaces)
        if t == "24:00" || t == "23:59" { return 1440 }
        let p = t.split(separator: ":")
        guard p.count == 2, let h = Int(p[0]), let m = Int(p[1]), (0...23).contains(h), (0...59).contains(m) else { return nil }
        return h * 60 + m
    }

    static func coverageProblem(_ ps: [PlatTariffDraft.Period]) -> String? {
        var rows: [(Int, Int)] = []
        for p in ps {
            guard let a = minutes(p.start), let b = minutes(p.end) else { return "Use HH:MM times" }
            if b <= a { return "\(p.start)–\(p.end) must end after it starts" }
            if !p.free && (p.price < 0 || p.price > 100) { return "Prices must be 0–100" }
            rows.append((a, b))
        }
        rows.sort { $0.0 < $1.0 }
        var t = 0
        for (a, b) in rows {
            if a < t { return "Periods overlap at \(String(format: "%02d:%02d", a / 60, a % 60))" }
            if a > t { return "No price \(String(format: "%02d:%02d", t / 60, t % 60))–\(String(format: "%02d:%02d", a / 60, a % 60))" }
            t = b
        }
        return t == 1440 ? nil : "Schedule must reach 24:00"
    }

    static func problem(_ d: PlatTariffDraft) -> String? {
        if let p = coverageProblem(d.periods) { return (d.scheduleType == "WEEKLY" ? "Weekdays: " : "") + p }
        if d.scheduleType == "WEEKLY" {
            if let p = coverageProblem(d.weekendPeriods) { return "Weekend: " + p }
            for (k, r) in d.dayRules where r == .custom {
                if let p = coverageProblem(d.dayPeriods[k] ?? d.periods) { return "\(k.capitalized): " + p }
            }
            for s in d.specialDates where PlatDate.parse(s.date) == nil { return "Special date \"\(s.date)\" must be YYYY-MM-DD" }
        }
        if d.serviceFeePerKwh < 0 || d.serviceFeePerKwh > 100 { return "The service fee must be 0–100 per kWh" }
        return nil
    }

    static func isoDay(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: d)
    }
}

// MARK: - Read-only schedule displays (Tariffs reference, Finance)

struct ScheduleTable: View {
    let periods: [PlatFormPeriod]
    let symbol: String
    var sourceText: [String?]? = nil

    var body: some View {
        Grid(alignment: .leading, horizontalSpacing: DS.Spacing.l, verticalSpacing: 4) {
            GridRow {
                Text("Period").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                Text("Price").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                if sourceText != nil { Text("Source row").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary) }
            }
            Divider()
            ForEach(Array(periods.enumerated()), id: \.offset) { i, p in
                GridRow {
                    Text("\(p.start)–\(p.end)").font(.caption.monospacedDigit())
                    Text(p.free == true || p.price == 0 ? "Free (\(symbol)0)" : "\(symbol)\(PlatJSON.formatRate(p.price))/kWh")
                        .font(.caption.monospacedDigit().weight(.semibold))
                        .foregroundStyle(p.free == true || p.price == 0 ? DS.Palette.emerald : DS.Palette.ink)
                    if let s = sourceText, i < s.count { Text(s[i] ?? "—").font(.caption2.monospaced()).foregroundStyle(DS.Palette.inkTertiary) }
                }
            }
        }
    }
}

/// One day as a 24-hour colour strip (darker = more expensive), with hour marks.
struct DayScheduleStrip: View {
    let periods: [PlatFormPeriod]

    var body: some View {
        let peak = max(periods.map(\.price).max() ?? 1, 0.0001)
        VStack(alignment: .leading, spacing: 2) {
            GeometryReader { g in
                HStack(spacing: 0) {
                    ForEach(Array(periods.enumerated()), id: \.offset) { _, p in
                        let a = PeriodCheck.minutes(p.start) ?? 0
                        let b = PeriodCheck.minutes(p.end) ?? 1440
                        Rectangle()
                            .fill(p.price == 0 ? DS.Palette.emerald.opacity(0.5) : DS.Palette.amber.opacity(0.15 + 0.85 * p.price / peak))
                            .frame(width: g.size.width * CGFloat(max(b - a, 0)) / 1440)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 4))
            }
            .frame(height: 16)
            HStack { Text("00"); Spacer(); Text("06"); Spacer(); Text("12"); Spacer(); Text("18"); Spacer(); Text("24") }
                .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
        }
        .accessibilityLabel("Price by time of day, darker is more expensive")
    }
}

/// /tariffs/compare-reference: price per hour (edited vs reference vs active) and revenue on the same sessions.
private struct CompareReferenceView: View {
    let data: PlatJSON

    private struct P: Identifiable { let id: String; let hour: Int; let series: String; let price: Double }

    var body: some View {
        let sym = data["currency_symbol"]?.string ?? ""
        let cur = data["currency"]?.string ?? ""
        let options = (data["options"]?.array ?? []).compactMap { $0.string }
        let hours = data["hours"]?.array ?? []
        let pts: [P] = hours.flatMap { h -> [P] in
            let hr = Int(h["hour"]?.double ?? 0)
            return options.compactMap { o in h[o]?.double.map { P(id: "\(o)\(hr)", hour: hr, series: o, price: $0) } }
        }
        // Each hour's price holds until the next hour, so the 23:00 price is carried to 24:00 (the last hour was cut off).
        let drawn = pts + pts.filter { $0.hour == 23 }.map { P(id: "\($0.series)24", hour: 24, series: $0.series, price: $0.price) }
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            Chart(drawn) { p in
                LineMark(x: .value("Hour", p.hour), y: .value("Price", p.price), series: .value("Option", p.series))
                    .interpolationMethod(.stepEnd)
                    .foregroundStyle(by: .value("Option", p.series))
                    .lineStyle(StrokeStyle(lineWidth: p.series == "Edited" ? 3 : 1.5, dash: p.series == "Edited" ? [] : [5, 3]))
            }
            .chartXScale(domain: 0...24)
            .chartXAxis { AxisMarks(values: [0, 6, 12, 18, 24]) }
            .chartXAxisLabel("Hour of day (virtual date \(data["virtual_date"]?.string ?? ""))")
            .chartYAxisLabel("\(sym)/kWh")
            .frame(height: 180)
            if data["reference_available"]?.bool == true {
                let changed = hours.filter { abs($0["difference_vs_reference"]?.double ?? 0) > 1e-9 }
                Text(changed.isEmpty ? "The edited prices equal the imported reference in every hour."
                     : "Differs from the reference in \(changed.count) of 24 hours.")
                    .font(.caption.weight(.semibold)).foregroundStyle(changed.isEmpty ? DS.Palette.emerald : DS.Palette.amber)
            }
            if let rev = data["revenue"]?.array, !rev.isEmpty {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 4) {
                    GridRow {
                        Text("Option").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        Text("Virtual · 7 days").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        if rev.first?["recorded_30d_revenue"] != nil {
                            Text("Recorded sessions · 30 days").font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(Array(rev.enumerated()), id: \.offset) { _, r in
                        GridRow {
                            Text(r["option"]?.string ?? "—").font(.caption.weight(.semibold))
                            Text(PlatformCurrency.money(r["virtual_7d_revenue"]?.double, cur)).font(.caption.monospacedDigit())
                            if let v = r["recorded_30d_revenue"]?.double {
                                Text(PlatformCurrency.money(v, cur)).font(.caption.monospacedDigit())
                            }
                        }
                    }
                }
                if let paid = rev.first?["recorded_30d_payments"]?.double {
                    Text("Recorded payments of those 30 days (context only, never changed): \(PlatformCurrency.money(paid, cur))")
                        .font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                }
            }
            if let n = data["note"]?.string { Text(n).font(.caption2).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
    }
}
