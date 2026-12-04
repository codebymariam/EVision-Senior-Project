"""Leakage, protocol and freeze tests for research/ku_transfer (no database, no network)."""

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RK = ROOT / "research" / "ku_transfer"
sys.path.insert(0, str(RK))
import methods as M  # noqa: E402

CFG = json.loads((RK / "config.json").read_text())


def series(n_sites=4, n=40, start=2020 * 12, seed=0):
    rng = np.random.default_rng(seed)
    out = {}
    for s in range(n_sites):
        base = 20 + 5 * s
        y = [base * (1 + 0.3 * np.sin(2 * np.pi * ((start + i) % 12) / 12)) + rng.normal(0, 1) for i in range(n)]
        out[f"S{s}"] = M.Hist(tuple(range(start, start + n)), tuple(float(v) for v in y), 44.0)
    return out


def perturb_after(ser, origin, factor=7.0):
    return {s: M.Hist(h.idx, tuple(v * factor if m > origin else v for m, v in zip(h.idx, h.y)), h.rated_kw) for s, h in ser.items()}


class LeakageTests(unittest.TestCase):
    def test_future_values_never_change_any_forecast(self):
        ser = series()
        for origin_off in (25, 30, 34):
            origin = 2020 * 12 + origin_off
            for k in CFG["budgets_k"]:
                a = M.build_case("S1", ser, origin, k, range(1, 7))
                b = M.build_case("S1", perturb_after(ser, origin), origin, k, range(1, 7))
                for name in M.METHODS:
                    try:
                        pa = M.forecast(name, a, CFG)
                    except M.NotApplicable:
                        with self.assertRaises(M.NotApplicable):
                            M.forecast(name, b, CFG)
                        continue
                    np.testing.assert_allclose(pa, M.forecast(name, b, CFG), err_msg=f"{name} k={k}")

    def test_target_history_before_reveal_window_is_hidden(self):
        ser = series()
        origin, k = 2020 * 12 + 30, 6
        start = origin - k + 1
        hid = dict(ser)
        h = ser["S2"]
        hid["S2"] = M.Hist(h.idx, tuple(v * 9 if m < start else v for m, v in zip(h.idx, h.y)), h.rated_kw)
        a, b = M.build_case("S2", ser, origin, k, range(1, 4)), M.build_case("S2", hid, origin, k, range(1, 4))
        self.assertEqual(a.target.idx, tuple(range(start, origin + 1)))
        for name in M.METHODS:
            try:
                np.testing.assert_allclose(M.forecast(name, a, CFG), M.forecast(name, b, CFG), err_msg=name)
            except M.NotApplicable:
                pass

    def test_sources_exclude_target_and_future(self):
        ser = series()
        origin = 2020 * 12 + 28
        c = M.build_case("S0", ser, origin, 3, [1])
        self.assertNotIn("S0", c.sources)
        self.assertTrue(all(max(h.idx) <= origin for h in c.sources.values()))


class MethodTests(unittest.TestCase):
    def test_snaive_requires_12_months_and_uses_last_year(self):
        ser = series()
        origin = 2020 * 12 + 30
        with self.assertRaises(M.NotApplicable):
            M.forecast("snaive", M.build_case("S0", ser, origin, 9, [1]), CFG)
        c = M.build_case("S0", ser, origin, 12, [1, 3])
        look = dict(zip(ser["S0"].idx, ser["S0"].y))
        np.testing.assert_allclose(M.forecast("snaive", c, CFG), [look[origin - 11], look[origin - 9]])

    def test_shrinkage_weight(self):
        ser = series()
        c = M.build_case("S0", ser, 2020 * 12 + 30, 6, [1])
        w = 6 / 12
        exp = w * M.forecast("transfer_profile", c, CFG) + (1 - w) * M.forecast("mean", c, CFG)
        np.testing.assert_allclose(M.forecast("shrinkage_transfer", c, CFG), exp)

    def test_source_index_normalised(self):
        ser = series()
        ix = M.source_index({k: v for k, v in ser.items() if k != "S0"}, 2020 * 12 + 35)
        self.assertAlmostEqual(np.mean(list(ix.values())), 1.0)

    def test_transfer_recovers_exact_shared_seasonality(self):
        idx = tuple(range(2020 * 12, 2020 * 12 + 40))
        prof = [1 + 0.4 * np.cos(2 * np.pi * (m % 12) / 12) for m in idx]
        ser = {f"S{s}": M.Hist(idx, tuple((10 + 3 * s) * p for p in prof)) for s in range(4)}
        c = M.build_case("S3", ser, idx[30], 6, [1, 2, 3])
        np.testing.assert_allclose(M.forecast("transfer_profile", c, CFG), [19 * prof[31], 19 * prof[32], 19 * prof[33]], rtol=1e-9)


class FreezeGuardTests(unittest.TestCase):
    def test_e3_refuses_modified_rule(self):
        res = RK / "results"
        if not (res / "e4_rule.lock").exists():
            self.skipTest("rule not frozen yet")
        import hashlib
        lock = json.loads((res / "e4_rule.lock").read_text())
        self.assertEqual(hashlib.sha256((res / "e4_rule.json").read_bytes()).hexdigest(), lock["rule_sha256"])
        self.assertFalse(lock["san_results_present_at_freeze"])


if __name__ == "__main__":
    unittest.main()
