import Foundation
let out = CommandLine.arguments[1]
func write(_ name: String, _ d: PlatTariffDraft) {
    let e = JSONEncoder(); e.outputFormatting = [.sortedKeys]
    try! e.encode(d).write(to: URL(fileURLWithPath: out + "/" + name + ".json"))
}
var f = PlatTariffDraft(); f.mode = "FIXED"; f.pricePerKwh = 0.8; f.serviceFeePerKwh = 0.1; f.effectiveFrom = "2026-11-01"; write("fixed", f)
var h = PlatTariffDraft(); h.mode = "HOURLY"
h.periods = [.init(start: "00:00", end: "08:00", price: 0.4), .init(start: "08:00", end: "17:00", price: 0.75),
             .init(start: "17:00", end: "21:00", price: 1.1), .init(start: "21:00", end: "24:00", price: 0.45, free: true)]; write("hourly", h)
var w = PlatTariffDraft(); w.mode = "WEEKLY"; w.dayRules = ["fri": .free, "sat": .custom]; w.dayPeriods = ["sat": [.init(start: "00:00", end: "12:00", price: 0.3), .init(start: "12:00", end: "24:00", price: 0.9)]]
w.specialDates = [.init(date: "2026-12-02", label: "National Day", free: true, price: 0), .init(date: "2026-12-25", label: "x", free: false, price: 0.2)]; write("weekly", w)
var z = PlatTariffDraft(); z.mode = "FREE"; z.serviceFeePerKwh = 0.5; write("free", z)
var bad = PlatTariffDraft(); bad.mode = "HOURLY"; bad.periods = [.init(start: "00:00", end: "08:00", price: 0.4)]; write("bad", bad)

// v21.5 — the editor's prefilled fields: decode the server's /tariffs response with the app's PlatTariffList, build the draft
// exactly as the Tariffs screen does (PlatTariffDraft.from(form:)), finalize it and write it out for the server checks.
let fm = FileManager.default
for f in (try? fm.contentsOfDirectory(atPath: out)) ?? [] where f.hasPrefix("tariffs_") && f.hasSuffix(".json") {
    let org = String(f.dropFirst("tariffs_".count).dropLast(".json".count))
    let data = try! Data(contentsOf: URL(fileURLWithPath: out + "/" + f))
    let list = try! PlatformDecoder.decoder.decode(PlatTariffList.self, from: data)
    let draft = PlatTariffDraft.from(form: list.editor!).finalized()
    let e = JSONEncoder(); e.outputFormatting = [.sortedKeys]
    try! e.encode(draft).write(to: URL(fileURLWithPath: out + "/prefill_" + org + ".json"))
}
