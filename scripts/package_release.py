#!/usr/bin/env python3
"""Build a clean source release, excluding generated runtime state and credentials."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import argparse,hashlib,json
ROOT=Path(__file__).resolve().parents[1]
SKIP_DIRS={"var",".git",".venv","__pycache__",".pytest_cache",".runtime","logs","DerivedData"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=ROOT.parent/"EVision_Ready.zip")
    args=p.parse_args()
    if args.output.resolve().is_relative_to(ROOT):
        p.error("Choose an output ZIP outside the EVision source folder.")
    manifest={}
    with ZipFile(args.output,"w",ZIP_DEFLATED) as z:
        for path in sorted(ROOT.rglob("*")):
            rel=path.relative_to(ROOT)
            if not path.is_file() or any(part in SKIP_DIRS for part in rel.parts):
                continue
            if path.name==".DS_Store" or path.suffix in {".pyc",".sqlite",".sqlite3",".db"}:
                continue
            if path.name.startswith(".env") and path.name not in {".env",".env.example"}:
                continue
            if path.name==".env" and path.stat().st_size:
                continue
            if rel.as_posix()=="config/smappee.json":
                continue
            name="EVision/"+rel.as_posix()
            z.write(path,name)
            manifest[name]=hashlib.sha256(path.read_bytes()).hexdigest()
        z.writestr("EVision/RELEASE_MANIFEST.json",json.dumps(manifest,indent=2))
    with ZipFile(args.output) as z:
        assert z.testzip() is None
        assert not any("/var/" in name for name in z.namelist())
        if "EVision/.env" in z.namelist():
            assert z.read("EVision/.env")==b""
    print(str(args.output))
    print(f"Verified {len(manifest)} source files; generated runtime files and nonempty .env files excluded.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
