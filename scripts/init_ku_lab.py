#!/usr/bin/env python3
"""Idempotent KU Model Lab setup (called by EVision.command on every start).

1. CREATE the missing ku_lab_* tables in evision_ku (additive; nothing is dropped or altered).
2. If no KU monthly import has ever run, import data/ku/ku_monthly_facilities.csv
   (identical rows are skipped on later runs; conflicts are rejected, never overwritten).
3. --precompute: compute and store the latest forecast vintage per campus and the
   default replay vintages (fixed-origin cutoff + rolling reforecast steps), so the
   app opens without waiting.  Stored vintages are reused (deterministic run ids).

Prints KU_LAB=READY | KU_LAB=ERROR:<reason>.
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from app.distribution import PUBLIC_DEMO
    if PUBLIC_DEMO:
        print("KU_LAB=OMITTED:campus data is not included in the public distribution")
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("--precompute", action="store_true")
    ap.add_argument("--rolling-steps", type=int, default=12)
    args = ap.parse_args()
    try:
        from sqlalchemy.orm import sessionmaker

        from app import ku_service as svc
        from app.database import engines
        from app.ku_lab_store import create_ku_lab_tables, import_rows, import_runs
        from app.ku_model_lab import MAX_H
        from app.ku_monthly import add_months, read_canonical_csv

        engine = engines["KU"]
        created = create_ku_lab_tables(engine)
        if created:
            print("KU lab tables created:", ", ".join(created))
        db = sessionmaker(bind=engine)()
        try:
            if not import_runs(db):
                path = ROOT / "data" / "ku" / "ku_monthly_facilities.csv"
                res = read_canonical_csv(path.read_text(encoding="utf-8"))
                if not res.ok:
                    print("KU_LAB=ERROR:invalid default monthly CSV")
                    return 2
                out = import_rows(db, res.rows, [path.name])
                print(f"KU monthly import: inserted {out['rows_inserted']}, skipped {out['rows_skipped_identical']}, rejected {out['rows_rejected']}")
            if args.precompute:
                for campus in svc.CAMPUSES:
                    ser = svc.campus_series(db, campus)
                    cuts = svc.replay_cutoffs(db, campus)
                    if not ser.months or len(ser.months) < 30:
                        print(f"{campus}: {len(ser.months)} months — short-history estimates are computed on request (fast)")
                        continue
                    t = time.time()
                    svc.get_run(db, campus, ser.months[-1], "LATEST")
                    cut = svc.default_replay_cutoff(db, campus)
                    if cut:
                        svc.get_run(db, campus, cut, "FIXED_ORIGIN")
                        for k in range(1, min(args.rolling_steps, MAX_H) + 1):
                            m = add_months(cut, k)
                            if m in ser.months:
                                svc.get_run(db, campus, m, "ROLLING_REFORECAST")
                    # v18.3: per-meter vintages (latest + fixed-origin replay cutoff); rolling meter vintages are computed on demand
                    for meter in ser.meters:
                        scope = f"METER:{meter}"
                        mser = svc.scope_series(db, campus, scope)
                        if len(mser.months) >= 30:
                            svc.get_run(db, campus, mser.months[-1], "LATEST", scope)
                            if cut and cut in mser.months:
                                svc.get_run(db, campus, cut, "FIXED_ORIGIN", scope)
                    print(f"{campus}: vintages ready, campus + {len(ser.meters)} meters ({time.time() - t:.0f}s)")
        finally:
            db.close()
        print("KU_LAB=READY")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"KU_LAB=ERROR:{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
