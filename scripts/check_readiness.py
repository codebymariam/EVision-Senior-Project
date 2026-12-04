#!/usr/bin/env python3
"""Read-only deployment checks. No credentials are printed and no schemas are changed."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT/'.env')

DATABASES=('KU_DATABASE_URL','OTHERCOMPANY_DATABASE_URL','PLATFORM_DATABASE_URL','MALL_HISTORY_DATABASE_URL',
           'BUS_STATION_DATABASE_URL','GOV_AGENCY_DATABASE_URL','SECURITY_DATABASE_URL')


def inspect(databases=False):
    from app.smappee import load_config, LoggerError
    result={'databases':{},'smappee':{},'signing':{}}
    for key in DATABASES:
        url=os.getenv(key)
        item={'configured':bool(url),'state':'not_checked' if url else 'not_configured'}
        if databases and url:
            engine=None
            try:
                from sqlalchemy import create_engine,text
                from sqlalchemy.engine import make_url
                dialect=make_url(url).get_backend_name()
                options={'connect_timeout':3} if dialect=='postgresql' else {'timeout':3} if dialect=='sqlite' else {}
                engine=create_engine(url,connect_args=options)
                with engine.connect() as db:
                    db.execute(text('SELECT 1'))
                item['state']='reachable'
            except Exception as exc:
                item['state']='unreachable'
                item['error_type']=type(exc).__name__
            finally:
                if engine:
                    engine.dispose()
        result['databases'][key]=item
    try:
        config=load_config()
        credentials=bool(os.getenv('SMAPPEE_ACCESS_TOKEN') or (os.getenv('SMAPPEE_CLIENT_ID') and os.getenv('SMAPPEE_CLIENT_SECRET') and
                         (os.getenv('SMAPPEE_REFRESH_TOKEN') or (os.getenv('SMAPPEE_USERNAME') and os.getenv('SMAPPEE_PASSWORD')))))
        for campus in ('MAIN','SAN'):
            site=config.get('campuses',{}).get(campus,{})
            mapped=bool(config.get('enabled') and site.get('service_location_id') and site.get('circuits') and
                        site.get('coverage_confirmed') is True and site.get('timestamp_convention_confirmed') is True)
            result['smappee'][campus]={'credentials_configured':credentials,'mapping_confirmed':mapped,
                                       'state':'ready_to_verify_live_readings' if mapped and credentials else 'not_configured',
                                       'physical_commissioning_verified':False}
    except LoggerError:
        result['smappee']={'state':'invalid_configuration'}
    try:
        response=subprocess.run(['security','find-identity','-v','-p','codesigning'],capture_output=True,text=True,timeout=5)
        import re
        match=re.search(r'(\d+) valid identities found',response.stdout)
        result['signing']={'valid_identities':int(match.group(1)) if match else 0,'physical_device_install_verified':False}
    except (OSError,subprocess.TimeoutExpired):
        result['signing']={'state':'not_checked_on_this_platform','physical_device_install_verified':False}
    result['notes']=[
        'Use scripts/smappee_setup.py to inspect authorized service locations after configuring real credentials.',
        'Reachable databases do not prove that physical meters or device signing are commissioned.',
        'The forecast journal worker runs while the backend is running, even if the iOS app is closed.',
    ]
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--databases',action='store_true',help='Ping configured databases using SELECT 1 only')
    args=parser.parse_args()
    print(json.dumps(inspect(args.databases),indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
