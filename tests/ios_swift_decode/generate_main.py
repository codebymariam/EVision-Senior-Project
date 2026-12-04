"""Generate main.swift that decodes every captured fixture with the app's real Codable models."""
import json, os
HERE = os.path.dirname(os.path.abspath(__file__))
manifest = json.load(open(os.path.join(HERE, 'fixtures', 'manifest.json')))
ku_path = os.path.join(HERE, 'fixtures', 'manifest_ku.json')
ku_manifest = json.load(open(ku_path)) if os.path.exists(ku_path) else []
lines = ['import Foundation', 'let dir = CommandLine.arguments[1]', 'var failures = 0',
         'func check<T: Decodable>(_ name: String, _ type: T.Type) {',
         '    let url = URL(fileURLWithPath: dir + "/" + name + ".json")',
         '    do { let data = try Data(contentsOf: url); _ = try JSONDecoder().decode(type, from: data); print("PASS \\(name) -> \\(T.self)") }',
         '    catch { failures += 1; print("FAIL \\(name) -> \\(T.self): \\(error)") }', '}',
         '// KU (v18.2) endpoints are decoded exactly as the app does: KUDecoder (convertFromSnakeCase).',
         'func checkKU<T: Decodable>(_ name: String, _ type: T.Type) {',
         '    let url = URL(fileURLWithPath: dir + "/" + name + ".json")',
         '    do { let data = try Data(contentsOf: url); _ = try KUDecoder.decoder.decode(type, from: data); print("PASS \\(name) -> \\(T.self) [KUDecoder]") }',
         '    catch { failures += 1; print("FAIL \\(name) -> \\(T.self): \\(error)") }', '}']
lines += [f'check("{name}", {typ}.self)' for name, typ, _path in manifest]
lines += [f'checkKU("{name}", {typ}.self)' for name, typ, _path in ku_manifest]
plain_path = os.path.join(HERE, 'fixtures', 'manifest_plain.json')
plain_manifest = json.load(open(plain_path)) if os.path.exists(plain_path) else []
lines += [f'check("{name}", {typ}.self)' for name, typ, _path in plain_manifest]
# v21.0: platform endpoints are decoded exactly as PlatformStore does (PlatformDecoder) AND parsed by the order-preserving
# PlatJSON parser, whose top-level key order must equal the server's.
plat_path = os.path.join(HERE, 'fixtures', 'manifest_platform.json')
plat_manifest = json.load(open(plat_path)) if os.path.exists(plat_path) else []
lines += ['func checkPlat<T: Decodable>(_ name: String, _ type: T.Type, _ keys: [String]) {',
          '    let url = URL(fileURLWithPath: dir + "/" + name + ".json")',
          '    do {',
          '        let data = try Data(contentsOf: url)',
          '        _ = try PlatformDecoder.decoder.decode(type, from: data)',
          '        let raw = try PlatJSON.parse(data)',
          '        let got = raw.pairs?.map { $0.0 } ?? []',
          '        guard got == keys else { failures += 1; print("FAIL \\(name): key order \\(got) != \\(keys)"); return }',
          '        print("PASS \\(name) -> \\(T.self) [PlatformDecoder + PlatJSON order]")',
          '    } catch { failures += 1; print("FAIL \\(name) -> \\(T.self): \\(error)") }',
          '}']
for name, typ, _p in plat_manifest:
    keys = list(json.load(open(os.path.join(HERE, 'fixtures', name + '.json'))).keys())
    lines.append(f'checkPlat("{name}", {typ}.self, {json.dumps(keys)})')
# v19.2: the Live chart's plot model must never bridge a missing hour (checked on every forecast-history fixture).
lines += ['func checkPlot(_ name: String) {',
          '    let url = URL(fileURLWithPath: dir + "/" + name + ".json")',
          '    guard let data = try? Data(contentsOf: url), let h = try? KUDecoder.decoder.decode(SiteForecastHistory.self, from: data) else { failures += 1; print("FAIL plot \\(name): decode"); return }',
          '    let p = FHPlotData(h)',
          '    let observedSlots = (h.observed ?? []).filter { !$0.isMissing }.count',
          '    var ok = p.observed.count == observedSlots && p.missing.count == (h.missingCount ?? -1)',
          '    let runs = Set(p.observed.map { $0.run }).count',
          '    ok = ok && runs == (h.observedSegments ?? []).count',
          '    for (a, b) in zip(p.observed, p.observed.dropFirst()) where a.run == b.run { if abs(b.date.timeIntervalSince(a.date) - 3600) > 1 { ok = false } }',
          '    for (a, b) in zip(p.observed, p.observed.dropFirst()) where a.run != b.run { if b.date.timeIntervalSince(a.date) <= 3601 { ok = false } }',
          '    if ok { print("PASS plot \\(name): \\(p.observed.count) observed, \\(p.missing.count) missing, \\(runs) unbroken runs") } else { failures += 1; print("FAIL plot \\(name)") }',
          '}']
lines += [f'checkPlot("{name}")' for name, typ, _p in ku_manifest if typ == "SiteForecastHistory"]
lines.append('print(failures == 0 ? "RESULT: PASS (\\(\\(0)) failures)" : "RESULT: FAIL \\(failures)")'.replace('\\(\\(0))', '0'))
open(os.path.join(HERE, 'main.swift'), 'w').write('\n'.join(lines) + '\n')
print(len(manifest) + len(ku_manifest) + len(plain_manifest) + len(plat_manifest), 'checks generated')
