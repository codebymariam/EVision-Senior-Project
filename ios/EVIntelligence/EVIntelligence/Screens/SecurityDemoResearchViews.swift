import Charts
import SwiftUI

// MARK: - Investigate · Forecast Integrity

struct SecIntegrityPanel: View {
    let wide: Bool
    @EnvironmentObject private var sec: SecurityStore
    @EnvironmentObject private var app: AppState
    @State private var verifying: Set<Int> = []

    var body: some View {
        if let fi = sec.integrity.value {
            if let op = fi.operational { operational(op) }
            if !fi.available && fi.rows.isEmpty {
                EmptyStateView(symbol: "checkmark.seal", title: "No Security Test Lab forecast record yet",
                               message: fi.reason ?? "Run the Security Test Lab to create one.", tone: .info).dsCard()
                layers(fi.layers, title: "What each protection layer means")
            } else {
                if fi.kind == "TEST_LAB" || fi.kind == "OPERATIONAL_HISTORY" {
                    WarningBanner(tone: .neutral, title: "Security Test Lab records below (TEST)",
                                  message: "Signed hourly forecast inputs exist only in this workspace's isolated Security Test Lab runs. They never feed the operational forecast above.")
                }
                summary(fi)
                layers(fi.layers, title: "Protection layers — each answers a different question")
                rows(fi)
            }
        } else {
            PanelState(loading: sec.integrity.errorMessage == nil, error: sec.integrity.errorMessage, title: "Forecast Integrity unavailable",
                       retry: { Task { await sec.refreshIntegrity() } })
        }
    }

    /// v21.0: the workspace's operational forecast (from historical records) — input fingerprint recorded vs recomputed.
    @ViewBuilder private func operational(_ op: SecOperationalProvenance) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top) {
                SectionHeader("Operational forecast inputs", subtitle: "Did the forecast use exactly the stored historical records?", symbol: "tray.full")
                Spacer()
                if op.available {
                    SecPill(text: op.verificationStatus ?? "NOT YET VERIFIED", tone: SecUI.tone(verdict: op.verificationStatus ?? "NOT YET VERIFIED"),
                            symbol: op.verificationStatus == "VERIFIED" ? "checkmark.seal.fill" : "seal")
                }
            }
            if op.available {
                KeyValueRow(label: "Forecast origin", value: op.origin ?? "—")
                KeyValueRow(label: "Inputs", value: "\(op.inputPeriods.map(String.init) ?? "—") \(op.period == "MONTH" ? "months" : "days") through \(op.inputThrough ?? "—")")
                if let m = op.model { KeyValueRow(label: "Model", value: m) }
                if let n = op.sessionsIncluded {
                    KPIGrid(minWidth: 140) {
                        MetricTile(label: "Sessions included", value: PlatJSON.format(Double(n)))
                        MetricTile(label: "Flagged, included", value: PlatJSON.format(Double(op.flaggedSessionsIncluded ?? 0)), caption: "kept, with their flag")
                        MetricTile(label: "Zero-energy, included", value: PlatJSON.format(Double(op.zeroEnergySessionsIncluded ?? 0)))
                        MetricTile(label: "Excluded", value: PlatJSON.format(Double(op.sessionsExcluded ?? 0)))
                    }
                }
                if let r = op.inclusionRule { Text(r).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
                KeyValueRow(label: "Recorded SHA-256", value: String((op.recordedSha256 ?? "—").prefix(20)) + "…", mono: true)
                KeyValueRow(label: "Recomputed SHA-256", value: String((op.recomputedSha256 ?? "—").prefix(20)) + "…", mono: true)
                if let e = op.explanation { Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
                Button { Task { await sec.verifyOperational() } } label: { Label("Verify again", systemImage: "arrow.clockwise") }
                    .buttonStyle(.bordered)
            } else {
                Text(op.reason ?? "No operational forecast has been issued yet.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
        }
        .dsCard()
    }

    @ViewBuilder private func summary(_ fi: SecForecastIntegrity) -> some View {
        let head = fi.rows.first(where: { $0.target == "SITE" }) ?? fi.rows.first
        if let r = head {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                HStack(alignment: .top) {
                    SectionHeader("Latest forecast: \(r.chargerOrSite ?? r.target)",
                                  subtitle: "Which accepted readings the forecaster used, and whether they still match", symbol: "checkmark.seal")
                    Spacer()
                    SecPill(text: r.verificationStatus ?? "NOT YET VERIFIED", tone: SecUI.tone(verdict: r.verificationStatus ?? "NOT YET VERIFIED"),
                            symbol: r.verificationStatus == "VERIFIED" ? "checkmark.seal.fill" : "seal")
                }
                KeyValueRow(label: "Forecast origin", value: SecUI.sourceTime(fi.origin ?? r.origin))
                KeyValueRow(label: "Forecast targets", value: (fi.targets ?? r.targets ?? []).enumerated().map { i, t in
                    "\(["+1 h", "+6 h", "+24 h"][min(i, 2)]) → \(SecUI.sourceTime(t))" }.joined(separator: "   "))
                Text("Each target is a separate hour forecast from the same origin — they are not one continuous curve.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary)
                if let tb = fi.timeBasis { KeyValueRow(label: "Time basis", value: SecText.timeBasis(tb) ?? tb) }
                KeyValueRow(label: "History used", value: "\(r.windowHours) hours")
                ShareBar(segments: [
                    ShareSegment(id: "signed", label: "Authenticated", count: r.hoursSigned, color: DS.Palette.emerald),
                    ShareSegment(id: "unsigned", label: "Unsigned history", count: r.hoursUnsigned, color: DS.Palette.gray),
                    ShareSegment(id: "missing", label: "Missing", count: r.hoursMissing, color: DS.Palette.amber),
                ])
                KPIGrid(minWidth: 140) {
                    MetricTile(label: "Authenticated", value: "\(r.hoursSigned)", caption: "device-signed hours", tone: .healthy)
                    MetricTile(label: "Unsigned", value: "\(r.hoursUnsigned)", caption: "history before signing")
                    MetricTile(label: "Missing", value: "\(r.hoursMissing)", caption: "never zero-filled")
                    MetricTile(label: "Imputed", value: r.hoursImputed.map(String.init) ?? "—", caption: "filled by the forecaster's rule")
                    MetricTile(label: "Quarantined", value: "\(r.hoursQuarantined)", caption: "excluded — never used", tone: r.hoursQuarantined > 0 ? .critical : nil)
                    MetricTile(label: "Flagged", value: "\(r.hoursFlagged ?? 0)", caption: "advisory — value used", tone: (r.hoursFlagged ?? 0) > 0 ? .warning : nil)
                }
                if let p = r.protection { Text(p).font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.ink) }
                if let st = fi.statement {
                    WarningBanner(tone: .info, title: "What the SHA-256 fingerprint proves", message: st)
                } else {
                    WarningBanner(tone: .info, title: "What the SHA-256 fingerprint proves",
                                  message: "A matching fingerprint proves the forecast used exactly the stored accepted inputs and no quarantined value. It does not prove that every accepted value is truthful.")
                }
            }
            .dsCard()
        }
    }

    private func layers(_ list: [SecIntegrityLayer], title: String) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(title, symbol: "square.stack.3d.up")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 380 : 300), spacing: DS.Spacing.s, alignment: .top)], alignment: .leading, spacing: DS.Spacing.s) {
                ForEach(list) { l in
                    HStack(alignment: .top, spacing: DS.Spacing.s) {
                        Image(systemName: l.status == nil ? "circle.dashed" : SecUI.symbol(status: l.status))
                            .font(.title3).foregroundStyle(l.status == nil ? DS.Palette.inkTertiary : SecUI.tone(status: l.status).color)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(l.label).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                            Text(l.meaning).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                            if let d = l.detail { Text(d).font(DS.Typography.meta.weight(.medium)).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true) }
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(DS.Spacing.s)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(DS.Palette.surfaceMuted, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                }
            }
        }
        .dsCard()
    }

    private func rows(_ fi: SecForecastIntegrity) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(fi.kind == "TEST_LAB" ? "Test Lab forecast-input records" : "Per charger", subtitle: "Expand a row for the hour-by-hour inputs and the fingerprint check", symbol: "list.bullet")
            ForEach(fi.rows) { r in
                DisclosureGroup {
                    rowDetail(r)
                } label: {
                    HStack(spacing: DS.Spacing.s) {
                        Text(r.chargerOrSite ?? r.target).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                        if r.isTest == true { SecPill(text: "TEST", tone: .neutral) }
                        Spacer()
                        Text("\(r.hoursSigned)/\(r.windowHours) signed · \(r.hoursQuarantined) quarantined · \(r.hoursFlagged ?? 0) flagged")
                            .font(.footnote.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary)
                        SecPill(text: sec.verification[r.id]?.status ?? r.verificationStatus ?? "NOT YET VERIFIED",
                                tone: SecUI.tone(verdict: sec.verification[r.id]?.status ?? r.verificationStatus ?? "NOT YET VERIFIED"))
                    }
                }
                Divider()
            }
        }
        .dsCard()
    }

    @ViewBuilder private func rowDetail(_ r: SecForecastInput) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.xs) {
            KeyValueRow(label: "Forecast origin", value: SecUI.sourceTime(r.origin))
            KeyValueRow(label: "Missing / imputed", value: "\(r.hoursMissing) / \(r.hoursImputed.map(String.init) ?? "—")")
            KeyValueRow(label: "Accepted records referenced", value: "\(r.acceptedRecords ?? 0)")
            KeyValueRow(label: "Input series SHA-256", value: String(r.seriesSha256.prefix(32)) + "…", mono: true)
            if let p = r.protection { Text(p).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary) }
            if let v = sec.verification[r.id] {
                HStack(alignment: .top) {
                    SecPill(text: v.status, tone: SecUI.tone(verdict: v.status), symbol: v.status == "VERIFIED" ? "checkmark.seal.fill" : "xmark.seal.fill")
                    if let e = v.explanation { Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
                }
            }
            HStack {
                Button {
                    verifying.insert(r.id)
                    Task { await sec.verify(r.id); verifying.remove(r.id) }
                } label: {
                    Label(verifying.contains(r.id) ? "Verifying…" : "Verify fingerprint now", systemImage: "checkmark.seal")
                }
                .buttonStyle(.borderedProminent)
                .tint(DS.Palette.teal)
                .controlSize(.large)
                .disabled(verifying.contains(r.id))
                Button("Show hourly inputs") { Task { await sec.loadInputDetail(r.id) } }
                    .buttonStyle(.bordered).controlSize(.large)
            }
            if let d = sec.inputDetail[r.id], let hours = d.hours {
                let shown = hours.filter { $0.status != "SIGNED" }
                Text(shown.isEmpty ? "All \(hours.count) hours are signed, accepted inputs." : "\(shown.count) of \(hours.count) hours are not plain signed inputs:")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                ForEach(shown.prefix(48)) { h in
                    HStack {
                        Text(SecUI.sourceTime(h.hourEnd)).font(.footnote.monospacedDigit())
                        Spacer()
                        Text(SecUI.kwh(h.kwh)).font(.footnote.monospacedDigit())
                        SecPill(text: h.status.replacingOccurrences(of: "_", with: " "), tone: h.status.contains("QUARANT") ? .critical : (h.status.contains("FLAG") ? .warning : .neutral))
                    }
                }
            }
        }
        .padding(.vertical, DS.Spacing.xs)
    }
}

// MARK: - Investigate · Security Audit Trail

struct SecAuditPanel: View {
    let wide: Bool
    let open: (Int) -> Void
    @EnvironmentObject private var sec: SecurityStore
    @EnvironmentObject private var app: AppState
    @State private var exportURL: URL?
    @State private var exporting = false
    @State private var rawView = false

    var body: some View {
        filters
        if rawView {
            rawLog
        } else if let list = sec.events.value {
            Text("\(counted(list.total, "record")) \(list.total == 1 ? "matches" : "match") · showing the newest \(list.events.count)")
                .font(DS.Typography.body.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            if list.events.isEmpty {
                EmptyStateView(symbol: "doc.text.magnifyingglass", title: "No records", message: "No audit record matches these filters.", tone: .neutral).dsCard()
            } else {
                VStack(spacing: 0) {
                    ForEach(list.events) { e in
                        Button { open(e.id) } label: { SecEventRow(event: e) }.buttonStyle(.plain)
                        Divider()
                    }
                }
                .dsCard()
            }
        } else {
            PanelState(loading: sec.events.errorMessage == nil, error: sec.events.errorMessage, title: "Audit Trail unavailable",
                       retry: { Task { await sec.refreshEvents() } })
        }
    }

    private var filters: some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(spacing: DS.Spacing.m) {
                Picker("Records", selection: $sec.auditScope) {
                    Text("Operational").tag("operational")
                    Text("Test Lab").tag("test")
                    Text("All").tag("all")
                }
                .pickerStyle(.segmented).frame(maxWidth: 360)
                Picker("Period", selection: $sec.auditPeriod) {
                    Text("24 h").tag("24h"); Text("7 d").tag("7d"); Text("30 d").tag("30d"); Text("90 d").tag("90d"); Text("All").tag("all")
                }
                .pickerStyle(.segmented).frame(maxWidth: 360)
            }
            .controlSize(.large)
            FlowRow(spacing: DS.Spacing.s) {
                menu("Type", $sec.auditClass, [("ALL", "All types"), ("VIOLATION", "Violations"), ("ADVISORY", "Advisory anomalies"),
                                               ("ACCESS", "Access"), ("INFORMATIONAL", "Informational")])
                menu("Severity", $sec.auditSeverity, [("ALL", "All severities"), ("CRITICAL", "Critical"), ("HIGH", "High"), ("MEDIUM", "Medium"), ("LOW", "Low"), ("INFO", "Info")])
                menu("Verdict", $sec.auditVerdict, [("ALL", "All verdicts"), ("ACCEPTED", "Accepted"), ("FLAGGED", "Accepted · flagged"), ("QUARANTINED", "Quarantined"),
                                                    ("DUPLICATE", "Duplicate"), ("FAILED", "Failed"), ("PASSED", "Passed"), ("INFO", "Info")])
                menu("Channel", $sec.auditChannel, [("ALL", "All channels")] + ["device_gateway", "mall_ingest", "legacy_measurements", "site_simulator", "auth",
                                                                                   "forecast_integrity", "demo", "review", "system"].map { ($0, SecText.channel($0)) })
                menu("Investigation", $sec.auditReview, [("ALL", "Any status"), ("OPEN", "Open"), ("REVIEWED", "Reviewed"), ("RESOLVED", "Resolved")])
            }
            HStack(spacing: DS.Spacing.s) {
                TextField("Source (device or charging post)", text: $sec.auditSource)
                    .textFieldStyle(.dsField).frame(maxWidth: 260)
                    .onSubmit { Task { await sec.refreshEvents() } }
                Button { Task { await sec.refreshEvents() } } label: { Label("Apply", systemImage: "line.3.horizontal.decrease.circle") }
                    .buttonStyle(.borderedProminent).tint(DS.Palette.teal)
                Toggle("Raw view", isOn: $rawView).toggleStyle(.switch).fixedSize()
                Spacer()
                Menu {
                    Button("Export CSV (redacted)") { export("csv") }
                    Button("Export JSON (redacted)") { export("json") }
                } label: { Label(exporting ? "Exporting…" : "Export", systemImage: "square.and.arrow.down") }
                if let url = exportURL { ShareLink(item: url) { Label("Share file", systemImage: "square.and.arrow.up") } }
            }
            .controlSize(.large)
            Text("Exports contain the same filtered records with whitelisted fields only. Passwords, device secrets, tokens, keys and signatures are never stored or exported.")
                .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
        }
        .font(DS.Typography.body)
        .dsCard()
        .onChange(of: sec.auditScope) { _, _ in reload() }
        .onChange(of: sec.auditPeriod) { _, _ in reload() }
        .onChange(of: sec.auditClass) { _, _ in reload() }
        .onChange(of: sec.auditSeverity) { _, _ in reload() }
        .onChange(of: sec.auditVerdict) { _, _ in reload() }
        .onChange(of: sec.auditChannel) { _, _ in reload() }
        .onChange(of: sec.auditReview) { _, _ in reload() }
        .onChange(of: rawView) { _, _ in reload() }
    }

    private func menu(_ title: String, _ binding: Binding<String>, _ options: [(String, String)]) -> some View {
        Menu {
            Picker(title, selection: binding) {
                ForEach(options, id: \.0) { o in Text(o.1).tag(o.0) }
            }
        } label: {
            let current = options.first(where: { $0.0 == binding.wrappedValue })?.1 ?? binding.wrappedValue
            Label("\(title): \(current)", systemImage: "chevron.down.circle")
                .font(DS.Typography.body)
                .padding(.horizontal, 10).padding(.vertical, 6)
                .background(DS.Palette.surfaceMuted, in: Capsule())
        }
    }

    private func reload() {
        exportURL = nil
        Task {
            if rawView {
                await sec.refreshLogs(channel: sec.auditChannel)
            } else {
                await sec.refreshEvents()
            }
        }
    }

    private func export(_ format: String) {
        exporting = true
        Task {
            exportURL = await sec.exportAudit(format: format)
            exporting = false
        }
    }

    @ViewBuilder private var rawLog: some View {
        if let logs = sec.logs.value {
            if let n = logs.note { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            VStack(alignment: .leading, spacing: 6) {
                ForEach(logs.lines) { l in
                    Text(l.text)
                        .font(.system(.footnote, design: .monospaced))
                        .foregroundStyle(l.severity == "HIGH" || l.severity == "CRITICAL" ? DS.Palette.red : (l.isTest ? DS.Palette.inkTertiary : DS.Palette.ink))
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .dsCard()
        } else {
            PanelState(loading: sec.logs.errorMessage == nil, error: sec.logs.errorMessage, title: "Raw log unavailable",
                       retry: { Task { await sec.refreshLogs(channel: sec.auditChannel) } })
                .task { await sec.refreshLogs(channel: sec.auditChannel) }
        }
    }
}

// MARK: - Test & Research · Security Test Lab

struct SecLabPanel: View {
    let wide: Bool
    @EnvironmentObject private var sec: SecurityStore
    @EnvironmentObject private var app: AppState

    var body: some View {
        if let info = sec.lab.value, !info.available {
            EmptyStateView(symbol: "hand.raised.fill", title: "Security Test Lab not available here", message: info.reason ?? "", tone: .info).dsCard()
        } else {
            intro
            if let d = sec.demo.value { run(d) }
            history
        }
    }

    private var intro: some View {
        let info = sec.lab.value
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            HStack(alignment: .top, spacing: DS.Spacing.s) {
                IconChip(symbol: "testtube.2", tint: DS.Palette.violet, size: 44)
                VStack(alignment: .leading, spacing: 4) {
                    Text(info?.title ?? "Security Test Lab").font(.title2.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                    Text(info?.description ?? "").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            FlowRow {
                SecPill(text: "SECURITY TEST · ISOLATED STREAM", tone: .neutral, symbol: "testtube.2")
                SecPill(text: dataPill, tone: .warning)
                SecPill(text: "NO OPERATIONAL OR HISTORICAL RECORD IS CHANGED", tone: .info)
            }
            if let l = info?.label {
                Text(l).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            if let ch = info?.chargers, !ch.isEmpty {
                Text("Charger limits used by the lab: " + ch.map { "\($0.chargerId) \($0.ratedKw.map { String(format: "%g kW", $0) } ?? "")" }.joined(separator: " · "))
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Text("Run all scenarios in order, or one scenario on its own.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                Spacer()
                Button {
                    Task { await sec.runDemo() }
                } label: {
                    Label(sec.demoRunning ? "Running… (about 30–60 s)" : "Run the guided sequence", systemImage: sec.demoRunning ? "hourglass" : "play.fill")
                }
                .buttonStyle(.borderedProminent)
                .tint(DS.Palette.violet)
                .controlSize(.large)
                .disabled(sec.demoRunning)
            }
            if let opts = info?.scenarioOptions, !opts.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 300 : 240), spacing: DS.Spacing.xs, alignment: .leading)],
                          alignment: .leading, spacing: DS.Spacing.xs) {
                    ForEach(opts) { o in
                        Button { Task { await sec.runDemo(scenario: o.key) } } label: {
                            HStack(spacing: DS.Spacing.xs) {
                                Image(systemName: "play.circle").foregroundStyle(DS.Palette.violet)
                                Text(o.title).font(DS.Typography.meta.weight(.medium)).foregroundStyle(DS.Palette.ink)
                                    .multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                                Spacer(minLength: 0)
                            }
                            .padding(.horizontal, DS.Spacing.s)
                            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                            .background(DS.Palette.surface, in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
                        }
                        .buttonStyle(.plain)
                        .disabled(sec.demoRunning)
                        .accessibilityLabel("Run scenario: \(o.title)")
                    }
                }
            } else if let sc = info?.scenarios, !sc.isEmpty {
                TechnicalDetails(title: "Scenarios in this lab (\(sc.count))") { BulletList(items: sc) }
            }
            if sec.demoRunning { ProgressView().frame(maxWidth: .infinity) }
            if let e = sec.actionError, !sec.demoRunning, sec.demo.value == nil {
                Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.red)
            }
        }
        .dsHero(tint: DS.Palette.violetSoft)
    }

    private var dataPill: String {
        switch app.organizationCode {
        case "OTHERCOMPANY": return "ARCHIVED ACN DATA · HISTORICAL TIMESTAMPS"
        case "KU": return "SYNTHETIC TEST LOGGER · KU RECORDS ONLY READ"
        default: return "REPLAY-DERIVED TEST COPY OF THIS WORKSPACE'S POSTS"
        }
    }

    @ViewBuilder private func run(_ d: SecDemoRun) -> some View {
        let s = d.summary
        let validSteps = d.steps.filter { $0.malicious == false }.count
        if let err = s.error {
            WarningBanner(tone: .critical, title: "Lab run #\(d.runId) failed", message: err)
        } else {
            VStack(alignment: .leading, spacing: DS.Spacing.s) {
                SectionHeader("Lab run #\(d.runId) · \(SecText.lab(d.lab ?? s.lab))",
                              subtitle: "Finished \(SecUI.time(d.finishedAt)) · \(SecText.timeBasis(s.timeBasis) ?? "") · \(s.limit ?? "")", symbol: "flag.checkered")
                FlowRow {
                    SecPill(text: s.scope == "SINGLE_SCENARIO" ? "SINGLE SCENARIO · \(s.scenarioTitle ?? s.scenario ?? "")" : "GUIDED SEQUENCE",
                            tone: .neutral, symbol: s.scope == "SINGLE_SCENARIO" ? "1.circle" : "list.number")
                    // Only when the run contained valid inputs: a single attack scenario has none, and "0 valid inputs" read as a failure.
                    if let v = s.valid, validSteps > 0 || v > 0 {
                        SecPill(text: validSteps > 0 ? "\(v) of \(validSteps) valid inputs handled correctly" : "\(v) valid inputs handled correctly",
                                tone: .info, symbol: "checkmark.circle")
                    }
                    if let data = s.data { SecPill(text: String(data.prefix(60)) + (data.count > 60 ? "…" : ""), tone: .warning) }
                }
                if let m = d.migratedFrom {
                    Text("This run was recorded before v20.2 and moved to External Research (originally filed under \(m)). Its results are unchanged.")
                        .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
                }
                KPIGrid(minWidth: 170) {
                    KPICard(title: "Prevented", value: "\(s.prevented ?? 0) of \(s.attacks ?? 0)", symbol: "shield.checkered", tint: DS.Palette.emerald,
                            caption: "rejected before storage — cannot reach forecasts")
                    KPICard(title: "Detected — advisory", value: "\(s.flagged ?? 0)", symbol: "exclamationmark.shield", tint: DS.Palette.amber,
                            caption: "accepted but flagged for review")
                    KPICard(title: "Missed", value: "\((s.missed ?? []).count)", symbol: "eye.slash", tint: (s.missed ?? []).isEmpty ? DS.Palette.emerald : DS.Palette.red,
                            caption: (s.missed ?? []).isEmpty ? "none in this run" : "step " + (s.missed ?? []).map(String.init).joined(separator: ", ") + " — accepted without a flag")
                    KPICard(title: "Falsely flagged", value: "\(s.falseAlarmsTotal ?? 0)", symbol: "bell.slash", tint: DS.Palette.amber,
                            caption: "clean values flagged (\(s.bootstrapAdvisoryFlags ?? 0) of \(s.bootstrapHours ?? 0) warm-up hours\((s.falseAlarmSteps ?? []).isEmpty ? "" : " + step " + (s.falseAlarmSteps ?? []).map(String.init).joined(separator: ", ")))")
                }
                if let tot = s.persistentHoursTotal, let unflagged = s.persistentHoursUnflagged {
                    Text("Small persistent manipulation: \(tot - unflagged) of \(tot) manipulated hours were flagged; \(unflagged) were accepted without a flag.")
                        .font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                }
                Text(s.note ?? "Results of this run only — not a guaranteed detection rate.")
                    .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true)
            }
            .dsCard()
            steps(d.steps)
            if let fc = s.forecast { forecast(fc, gate: s.gate) }
        }
    }

    private func steps(_ steps: [SecDemoStep]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Step by step", subtitle: "What was sent, what we expected, what happened, which mechanism decided, and whether it could reach forecasts",
                          symbol: "list.number")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 460 : 320), spacing: DS.Spacing.s, alignment: .top)], alignment: .leading, spacing: DS.Spacing.s) {
                ForEach(steps) { st in stepCard(st) }
            }
        }
        .dsCard()
    }

    private func stepCard(_ st: SecDemoStep) -> some View {
        let cat = st.category ?? st.outcome
        return VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: DS.Spacing.xs) {
                Text("\(st.step)").font(.footnote.weight(.bold).monospacedDigit()).foregroundStyle(.white)
                    .frame(width: 26, height: 26).background(DS.Palette.violet, in: Circle())
                Text(st.title).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            FlowRow {
                SecPill(text: cat, tone: SecUI.tone(category: cat))
                SecVerdictBadge(verdict: st.verdict)
                if st.couldInfluenceForecasts == true {
                    SecPill(text: "Could influence forecasts", tone: st.malicious == true ? .critical : .neutral, symbol: "chart.line.uptrend.xyaxis")
                } else {
                    SecPill(text: "Cannot reach forecasts", tone: .healthy, symbol: "lock.fill")
                }
            }
            // The ten items every scenario shows.
            line("1 · Manipulated", st.manipulated ?? st.attack ?? "Nothing — legitimate input (control step)")
            if let i = st.input { line("2 · Input", inputText(i, st)) }
            line("3 · Expected", st.expected)
            // In the same terms as "Expected" (the outcome), with the stored status after it: "Expected: PREVENTED ·
            // INTEGRITY_FAILED" over "Actual: QUARANTINED · INTEGRITY_FAILED" looked like a mismatch.
            line("4 · Actual", cat + (st.reasonCodes.isEmpty ? "" : " · " + st.reasonCodes.joined(separator: ", "))
                 + ((st.advisory ?? []).isEmpty ? "" : " · flag: " + (st.advisory ?? []).joined(separator: ", "))
                 + " (record status: \(SecText.verdict(st.verdict)))")
            line("5 · Rule", st.rule ?? st.detectionMethod ?? "—")
            line("6 · Decision", st.decision ?? SecText.verdict(st.verdict))
            line("7 · Quarantine", (st.quarantined ?? (st.verdict == "QUARANTINED")) ? "Yes — kept as evidence, never used" : "No")
            line("8 · Could enter forecasts", st.couldInfluenceForecasts == true ? "Yes" : "No")
            if let p = st.proves, !p.isEmpty { line("9 · What it proves", p) }
            if let l = st.limitations, !l.isEmpty { line("10 · Limitations", l) }
            if let a = st.actionTaken { line("Action", a) }
            if let e = st.explanation, !e.isEmpty {
                Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(DS.Spacing.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(SecUI.tone(category: cat).soft.opacity(0.45), in: RoundedRectangle(cornerRadius: DS.Radius.control, style: .continuous))
    }

    private func line(_ label: String, _ value: String) -> some View {
        (Text(label + ": ").fontWeight(.semibold).foregroundColor(DS.Palette.inkSecondary) + Text(value).foregroundColor(DS.Palette.ink))
            .font(DS.Typography.body)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func inputText(_ i: SecStepInput, _ st: SecDemoStep) -> String {
        if let hours = i.hours, let sent = i.sentKwh {
            let genuine = i.genuineKwh ?? []
            let pairs = zip(sent, genuine).map { String(format: "%.2f (genuine %.2f)", $0, $1) }
            return "\(hours.count) hours from \(i.device ?? "—"): " + (pairs.isEmpty ? sent.map { String(format: "%.2f", $0) } : pairs).joined(separator: ", ") + " kWh"
        }
        var parts: [String] = []
        if let r = i.record { parts.append(r) }
        if let line = i.sourceLine { parts.append("source line \(line)") }
        if let p = i.postId { parts.append("post \(p)") }
        if let st = i.start { parts.append("start \(st)") }
        if let en = i.end { parts.append("end \(en)") }
        if i.record != nil || i.sourceLine != nil || i.postId != nil {
            if let e = i.energyKwh { parts.append(SecUI.kwh(e) + (i.originalEnergyKwh.map { " (recorded \(SecUI.kwh($0)))" } ?? "")) }
            return parts.joined(separator: " · ")
        }
        if let d = i.device { parts.append(d) }
        if let h = i.measurementHour { parts.append(SecUI.labHour(h, basis: i.timeBasis)) }
        if let e = i.energyKwh ?? st.valueKwh { parts.append(SecUI.kwh(e) + (st.originalKwh.map { " (genuine \(SecUI.kwh($0)))" } ?? "")) }
        if let s = i.sequence { parts.append("sequence \(s)") }
        return parts.joined(separator: " · ")
    }

    private func forecast(_ fc: SecDemoForecast, gate: SecGateStream?) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Forecast from accepted lab readings only", subtitle: fc.model ?? "", symbol: "chart.line.uptrend.xyaxis")
            KeyValueRow(label: "Forecast origin", value: SecUI.sourceTime(fc.origin))
            if let a = fc.abstained {
                WarningBanner(tone: .warning, title: "Forecaster abstained", message: a)
            } else {
                ForEach(fc.forecasts) { f in
                    HStack {
                        Text("\(Fmt.horizon(f.horizonHours)) · Forecast target \(SecUI.sourceTime(f.targetHourEnd))").font(DS.Typography.body.weight(.semibold))
                        Spacer()
                        Text("P50 \(SecUI.kwh(f.p50Kwh)) · P10–P90 \(Fmt.range(f.p10Kwh, f.p90Kwh)) kWh").font(.footnote.monospacedDigit())
                    }
                }
                Text("Each horizon is a separate target hour — never joined into a curve.").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary)
            }
            KPIGrid(minWidth: 150) {
                MetricTile(label: "Accepted input hours", value: "\(fc.inputs.acceptedInputs)/\(fc.inputs.hoursInWindow)")
                MetricTile(label: "Missing hours", value: "\(fc.inputs.missingHours)", caption: "rejected or not sent — never zero")
                MetricTile(label: "Imputed hours", value: fc.inputs.imputedHours.map(String.init) ?? "—", caption: "filled by the forecaster's rule")
                MetricTile(label: "Quarantined values used", value: "\(fc.quarantinedValuesUsed)", tone: fc.quarantinedValuesUsed == 0 ? .healthy : .critical)
                MetricTile(label: "Flagged inputs used", value: "\(fc.inputs.flaggedInputs.count)", caption: "advisory — includes false alarms", tone: .warning)
            }
            if let r = fc.inputs.missingRule { Text(r).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            FlowRow {
                SecPill(text: "Input fingerprint · \(fc.verification.status)", tone: SecUI.tone(verdict: fc.verification.status), symbol: "checkmark.seal.fill")
                SecPill(text: fc.tamperCheck.detected ? "Tamper test · change detected" : "Tamper test · change NOT detected",
                        tone: fc.tamperCheck.detected ? .healthy : .critical)
            }
            if let e = fc.verification.explanation { Text(e).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true) }
            TechnicalDetails(title: "Quarantined packets and what the forecaster used instead (\(fc.quarantinedExcluded.count))") {
                ForEach(fc.quarantinedExcluded) { x in
                    KeyValueRow(label: "\(x.recordId) · \((x.reasons ?? []).joined(separator: ","))",
                                value: "\(SecUI.kwh(x.quarantinedKwh)) → input \(x.inputValueKwh.map { SecUI.kwh($0) } ?? "MISSING")")
                }
                KeyValueRow(label: "Recorded SHA-256", value: String((fc.verification.recordedSha256 ?? "").prefix(24)) + "…", mono: true)
                KeyValueRow(label: "Recomputed SHA-256", value: String((fc.verification.recomputedSha256 ?? "").prefix(24)) + "…", mono: true)
                KeyValueRow(label: "Hash after a +1 kWh change", value: String((fc.tamperCheck.hashAfterChange ?? "").prefix(24)) + "…", mono: true)
            }
            if let g = gate {
                KeyValueRow(label: "24-Hour Trust Gate (report only)", value: "\(g.status) · \(g.acceptedHours)/\(g.requiredHours) contiguous h")
            }
            if let k = fc.knownContamination { WarningBanner(tone: .warning, title: "Limitation", message: k) }
        }
        .dsCard()
    }

    @ViewBuilder private var history: some View {
        if let runs = sec.demoRuns.value?.runs, !runs.isEmpty {
            VStack(alignment: .leading, spacing: DS.Spacing.xs) {
                SectionHeader("Earlier lab runs", subtitle: "Results are kept unchanged; tap to open", symbol: "clock.arrow.circlepath")
                ForEach(runs) { r in
                    Button { Task { await sec.loadDemo(r.runId) } } label: {
                        HStack(spacing: DS.Spacing.s) {
                            Text("#\(r.runId)").font(.body.monospaced().weight(.semibold))
                            Text(SecUI.time(r.finishedAt ?? r.startedAt)).font(DS.Typography.meta)
                            if r.migratedFrom != nil { SecPill(text: "earlier version", tone: .neutral) }
                            if r.scope == "SINGLE_SCENARIO" { SecPill(text: r.scenarioTitle ?? "single scenario", tone: .neutral) }
                            Spacer()
                            Text("\(r.prevented ?? 0) prevented · \(r.flagged ?? 0) flagged · \((r.missed ?? []).count) missed · \(r.falseAlarms ?? 0) false alarms")
                                .font(.footnote.monospacedDigit())
                            SecPill(text: r.status, tone: r.status == "COMPLETED" ? .healthy : .critical)
                        }
                        .foregroundStyle(DS.Palette.ink)
                        .frame(minHeight: 40)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    Divider()
                }
            }
            .dsCard()
        }
    }
}

// MARK: - Test & Research · Security Research & Validation (External Research only; never operational)

struct SecResearchPanel: View {
    let wide: Bool
    @EnvironmentObject private var sec: SecurityStore

    var body: some View {
        if let r = sec.research.value {
            WarningBanner(tone: .info, title: r.label,
                          message: r.baseline == nil
                            ? "This workspace's own validation evidence. Research experiments on external datasets belong to External Research."
                            : "Offline experiments on research datasets. Original results are shown unchanged and are never combined with operational counts.")
            if let v = r.validation { validation(v) }
            if let b = r.baseline { baseline(b, reproduction: r.reproduction) }
            if let s = r.studyV201 { studyV201(s) }
            if let s = r.studyV202 { studyV202(s) }
            if let f = r.forecastImpact { impact(f) }
            if let g = r.glossary, !g.isEmpty { glossary(g) }
        } else {
            PanelState(loading: sec.research.errorMessage == nil, error: sec.research.errorMessage, title: "Research results unavailable",
                       retry: { Task { await sec.refreshResearch() } })
        }
    }

    /// v21.0: the workspace's own validation evidence (Test Lab runs, evidence verification, detector provenance).
    private func validation(_ v: SecWorkspaceValidation) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Validation evidence for this workspace", subtitle: v.statement, symbol: "checkmark.seal")
            if let e = v.evidenceVerification {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("Stored records vs source archive").font(DS.Typography.body.weight(.semibold))
                        Text(e.summary ?? "").font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                        Text("\(e.method ?? "") · checked \(SecUI.time(e.at))").font(.caption2).foregroundStyle(DS.Palette.inkTertiary)
                    }
                    Spacer()
                    SecPill(text: e.status, tone: SecUI.tone(verdict: e.status), symbol: e.status == "VERIFIED" ? "checkmark.seal.fill" : "seal")
                }
            }
            if let runs = v.labRuns, !runs.isEmpty {
                Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
                    GridRow {
                        ForEach(["Run", "Finished", "Attacks", "Prevented", "Flagged", "Missed", "False alarms", "Forecast inputs"], id: \.self) { h in
                            Text(h).font(.caption.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
                        }
                    }
                    Divider()
                    ForEach(runs.prefix(10)) { r in
                        GridRow {
                            Text("#\(r.runId)").font(.caption.monospacedDigit())
                            Text(SecUI.time(r.finishedAt)).font(.caption)
                            Text("\(r.attacks ?? 0)").font(.caption.monospacedDigit())
                            Text("\(r.prevented ?? 0)").font(.caption.monospacedDigit())
                            Text("\(r.flagged ?? 0)").font(.caption.monospacedDigit())
                            Text((r.missed ?? []).isEmpty ? "0" : (r.missed ?? []).map { "#\($0)" }.joined(separator: ", ")).font(.caption.monospacedDigit())
                            Text("\(r.falseAlarms ?? 0)").font(.caption.monospacedDigit())
                            Text(r.forecastVerification ?? "—").font(.caption)
                        }
                    }
                }
                if let rep = v.reproducible {
                    Text(rep ? "Repeated runs gave the same outcome categories (reproducible)." : "Repeated runs differed — see the runs above.")
                        .font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary)
                }
            } else {
                Text("No Security Test Lab run yet in this workspace.").font(DS.Typography.body).foregroundStyle(DS.Palette.inkSecondary)
            }
            if let d = v.detectorProvenance { Text(d).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            if let n = v.externalResearchNote { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }

    private func baseline(_ b: SecBaseline, reproduction: SecReproduction?) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(b.title ?? "Original EVGuard experiment", subtitle: [b.dataset, b.source.map { "source: \($0)" }].compactMap { $0 }.joined(separator: " · "),
                          symbol: "doc.text")
            if let h = b.headline {
                KPIGrid(minWidth: 160) {
                    MetricTile(label: "False alarms on clean hours", value: h.falsePositiveRate, caption: "\(b.cleanFalsePositives ?? 0) of \(b.cleanHours ?? 0) clean hours", tone: .warning)
                    MetricTile(label: "Signed spike — hours detected", value: h.spikeRecall, tone: .critical)
                    MetricTile(label: "Signed bias — hours detected", value: h.biasRecall, tone: .critical)
                    MetricTile(label: "Signed drift — hours detected", value: h.driftRecall, tone: .critical)
                    MetricTile(label: "24-Hour Trust Gate coverage", value: h.gateCoverage, caption: "\(b.gateAllowedOrigins ?? 0) of \(b.gateCandidateOrigins ?? 0) forecast origins", tone: .warning)
                }
            }
            Text("In plain language: forged, replayed and impossible packets were all stopped, but a trusted device sending believable wrong numbers was mostly not noticed, and the strict 24-hour gate would have blocked about half of all forecasts.")
                .font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            if let attacks = b.attacks, !attacks.isEmpty {
                Chart {
                    ForEach(attacks) { a in
                        BarMark(x: .value("Hours detected", a.rulesOnly?.recall ?? 0), y: .value("Attack", SecText.scenario(a.scenario)))
                            .foregroundStyle(by: .value("Mode", "Rules only"))
                            .position(by: .value("Mode", "Rules only"))
                        BarMark(x: .value("Hours detected", a.rulesIf?.recall ?? 0), y: .value("Attack", SecText.scenario(a.scenario)))
                            .foregroundStyle(by: .value("Mode", "Rules + Isolation Forest Baseline"))
                            .position(by: .value("Mode", "Rules + Isolation Forest Baseline"))
                    }
                }
                .chartForegroundStyleScale(["Rules only": DS.Palette.teal, "Rules + Isolation Forest Baseline": DS.Palette.violet])
                .chartXScale(domain: 0...1)
                .chartXAxis { AxisMarks(values: .automatic(desiredCount: 5)) { _ in AxisGridLine(); AxisValueLabel().font(.footnote) } }
                .chartYAxis { AxisMarks { _ in AxisValueLabel().font(.footnote) } }
                .chartXAxisLabel("Share of attack hours detected")
                .frame(height: CGFloat(attacks.count * 52 + 60))
            }
            if let n = b.note { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
            if let rep = reproduction {
                HStack(alignment: .top) {
                    SecPill(text: rep.allIdentical == true ? "Reproduced in EVision · identical" : "Reproduction differs",
                            tone: rep.allIdentical == true ? .healthy : .critical, symbol: "arrow.triangle.2.circlepath")
                    Text("threshold \(Fmt.number(rep.thresholdReproduced, digits: 6)) vs \(Fmt.number(rep.thresholdArchived, digits: 6)) · clean false alarms \(rep.cleanFpReproduced ?? 0) vs \(rep.cleanFpArchived ?? 0)")
                        .font(.footnote.monospacedDigit()).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .dsCard()
    }

    private func studyV201(_ s: SecStudyV201) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(s.title ?? "v20.1 detection study", subtitle: "Pre-registered (sha256 \(String((s.preregistrationSha256 ?? "").prefix(12)))…)", symbol: "flask")
            ForEach(s.rows ?? []) { r in
                HStack {
                    Text(SecText.detector(r.detector)).font(DS.Typography.body)
                    Spacer()
                    Text("\(r.freshSitesPassed) of \(r.freshSites) fresh sites (counterfactual: \(r.freshSitesPassedCounterfactual.map(String.init) ?? "—")) · false alarms \(SecUI.pct(r.medianCleanFpr))")
                        .font(.footnote.monospacedDigit())
                    SecPill(text: r.promoteToEnforce ? "ENFORCE" : "ADVISORY", tone: r.promoteToEnforce ? .healthy : .warning)
                }
            }
            if let n = s.note { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }

    private func studyV202(_ s: SecStudyV202) -> some View {
        let rows = s.rows ?? []
        let unseen = rows.filter { $0.kind != "DEVELOPMENT" }
        let dev = rows.filter { $0.kind == "DEVELOPMENT" }
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader(s.title ?? "v20.2 detection study", subtitle: "Pre-registered before any unseen site was scored (sha256 \(String((s.preregistrationSha256 ?? "").prefix(12)))…). Chronological splits; thresholds from clean calibration only.",
                          symbol: "flask.fill")
            if let d = s.decision { WarningBanner(tone: .info, title: "Decision by the pre-registered rule", message: d) }
            Text("Unseen sites (never used to design or tune any detector)").font(.body.weight(.semibold))
            studyTable(unseen)
            if !unseen.isEmpty {
                Chart {
                    ForEach(unseen) { r in
                        BarMark(x: .value("Detector", r.detector), y: .value("Episodes detected", r.meanEpisodeRateSpike ?? 0))
                            .foregroundStyle(by: .value("Attack", "Spike")).position(by: .value("Attack", "Spike"))
                        BarMark(x: .value("Detector", r.detector), y: .value("Episodes detected", r.meanEpisodeRateBias ?? 0))
                            .foregroundStyle(by: .value("Attack", "Bias")).position(by: .value("Attack", "Bias"))
                        BarMark(x: .value("Detector", r.detector), y: .value("Episodes detected", r.meanEpisodeRateDrift ?? 0))
                            .foregroundStyle(by: .value("Attack", "Drift")).position(by: .value("Attack", "Drift"))
                    }
                }
                .chartForegroundStyleScale(["Spike": DS.Palette.teal, "Bias": DS.Palette.blue, "Drift": DS.Palette.violet])
                .chartYScale(domain: 0...1)
                .chartXAxis { AxisMarks { _ in AxisValueLabel().font(.footnote) } }
                .chartYAxis { AxisMarks(values: .automatic(desiredCount: 5)) { _ in AxisGridLine(); AxisValueLabel().font(.footnote) } }
                .chartYAxisLabel("Share of attack episodes detected")
                .frame(height: 260)
            }
            TechnicalDetails(title: "Development sites (already revealed in earlier studies)") { studyTable(dev) }
            Text("In plain language: on new data, every statistical detector now catches sudden spikes, but small steady manipulations by a trusted device are still mostly missed, so no detector is allowed to reject data automatically.")
                .font(DS.Typography.body).foregroundStyle(DS.Palette.ink).fixedSize(horizontal: false, vertical: true)
            if let fi = s.forecastImpact, !fi.isEmpty {
                Text("If a detector were allowed to reject values — effect on forecasts (\((s.forecastImpactSites ?? []).joined(separator: ", ")))")
                    .font(.body.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                ForEach(fi) { r in
                    KeyValueRow(label: "\(SecText.scenario(r.scenario)) · \(SecText.policy(r.policy))",
                                value: "coverage \(SecUI.pct(r.coverage, digits: 0)) · contaminated \(SecUI.pct(r.contaminatedShare, digits: 1))")
                }
            }
            if let n = s.note { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }

    private func studyTable(_ rows: [SecStudyV202Row]) -> some View {
        Grid(alignment: .leading, horizontalSpacing: DS.Spacing.m, verticalSpacing: 6) {
            GridRow {
                Text("Detector"); Text("Sites passed"); Text("False alarms"); Text("Spike / bias / drift episodes")
            }
            .font(DS.Typography.meta.weight(.semibold)).foregroundStyle(DS.Palette.inkSecondary)
            ForEach(rows) { r in
                GridRow {
                    Text(SecText.detector(r.detector)).font(DS.Typography.body)
                    Text("\(r.sitesPassed) of \(r.sites)").monospacedDigit()
                    Text(SecUI.pct(r.medianCleanFpr, digits: 2)).monospacedDigit()
                    Text("\(SecUI.pct(r.meanEpisodeRateSpike, digits: 0)) / \(SecUI.pct(r.meanEpisodeRateBias, digits: 0)) / \(SecUI.pct(r.meanEpisodeRateDrift, digits: 0))").monospacedDigit()
                }
                .font(DS.Typography.body)
            }
        }
    }

    private func impact(_ f: SecForecastImpact) -> some View {
        let shown = f.rows.filter { ["signed_spike", "signed_bias"].contains($0.scenario) }
        return VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Effect on forecasting — v20.1 sites", subtitle: (f.forecaster ?? "") + (f.postHoc == true ? " · POST-HOC analysis" : ""), symbol: "chart.line.uptrend.xyaxis")
            ForEach(shown) { r in
                KeyValueRow(label: "\((r.kind ?? "").capitalized) · \(SecText.scenario(r.scenario)) · \(SecText.policy(r.policy))",
                            value: "coverage \(SecUI.pct(r.coverage, digits: 0)) · contaminated \(SecUI.pct(r.contaminatedShare, digits: 0))")
            }
            if let n = f.note { Text(n).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkTertiary).fixedSize(horizontal: false, vertical: true) }
        }
        .dsCard()
    }

    private func glossary(_ g: [SecGlossaryItem]) -> some View {
        VStack(alignment: .leading, spacing: DS.Spacing.s) {
            SectionHeader("Glossary", subtitle: "The terms used above, in plain language", symbol: "character.book.closed")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: wide ? 380 : 300), spacing: DS.Spacing.s, alignment: .top)], alignment: .leading, spacing: DS.Spacing.s) {
                ForEach(g) { item in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.term).font(.body.weight(.semibold)).foregroundStyle(DS.Palette.ink)
                        Text(item.meaning).font(DS.Typography.meta).foregroundStyle(DS.Palette.inkSecondary).fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dsInset()
                }
            }
        }
        .dsCard()
    }
}
