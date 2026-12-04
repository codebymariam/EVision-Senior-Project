"""Reproduce all local controlled experiments from the bundled aggregate CSV."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from evguard.experiments import run_all

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds',nargs='+',type=int,default=[11,29,47])
    args=parser.parse_args()
    run_all(ROOT,tuple(args.seeds))
