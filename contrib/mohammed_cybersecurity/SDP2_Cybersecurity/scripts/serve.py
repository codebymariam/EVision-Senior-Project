"""Serve EVGuard on loopback with TLS; runtime secrets never appear in URLs or logs."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evguard.core import SecurityEngine
from evguard.server import create_app
import uvicorn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path(__file__).resolve().parents[1] / "runtime")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--model", type=Path, default=Path(__file__).resolve().parents[1] / "results/model/isolation_forest.joblib",
                        help="Trusted local fitted detector artifact; never load an untrusted pickle/joblib")
    parser.add_argument("--rules-only", action="store_true", help="Explicitly demonstrate deterministic checks only")
    args = parser.parse_args()
    runtime = args.runtime.resolve()
    config = json.loads((runtime / "config.json").read_text(encoding="utf-8"))
    detector = None
    if not args.rules_only:
        if not args.model.is_file():
            parser.error("Fitted model missing; run scripts/run_experiments.py first or choose --rules-only")
        from evguard.anomaly import FrozenIsolationForest
        detector = FrozenIsolationForest.load(args.model)
    engine = SecurityEngine(str(runtime / config["db_path"]), config["devices"], detector=detector)
    try:
        print("EVGuard HTTPS on loopback; mode=" + ("rules_only" if detector is None else "rules_plus_isolation_forest"), flush=True)
        uvicorn.run(create_app(engine, config["admin_token"]), host="127.0.0.1", port=args.port,
                    ssl_keyfile=str(runtime / config["private_key"]),
                    ssl_certfile=str(runtime / config["certificate"]),
                    proxy_headers=False, access_log=False, log_level="warning")
    finally:
        engine.close()


if __name__ == "__main__":
    main()
