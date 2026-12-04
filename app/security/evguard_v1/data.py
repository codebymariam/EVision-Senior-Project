"""Runtime data helpers from Mohammed Al Qarah's EVGuard contribution."""

import csv
from datetime import datetime, timedelta
from pathlib import Path

def read_data(path):
    with Path(path).open(encoding='utf-8',newline='') as f:
        rows=list(csv.DictReader(f))
    for row in rows:
        row['energy_kwh']=float(row['energy_kwh'])
        row['reconstructed_zero']=bool(int(row['reconstructed_zero']))
    timestamps=[datetime.fromisoformat(r['measurement_timestamp_utc']) for r in rows]
    if any(b-a!=timedelta(hours=1) for a,b in zip(timestamps,timestamps[1:])):
        raise ValueError('Packaged input must be a verified complete single-site hourly series')
    return rows


def split_data(rows):
    a,b=int(len(rows)*0.6),int(len(rows)*0.8)
    return rows[:a],rows[a:b],rows[b:]
