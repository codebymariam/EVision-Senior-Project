#!/usr/bin/env python3
"""PTY check of "EVision.command reset-external" (pip install pexpect).

WARNING: this really resets evision_othercompany (External Research) and re-imports
Team 1 data. evision_ku is not touched; compare it with scripts/db_fingerprint.py.
"""
import pexpect, sys, time
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
log = open(os.path.join(ROOT, 'evidence/runtime/launcher_reset_external_pty.log'), 'w')
c = pexpect.spawn('./EVision.command reset-external', cwd=ROOT, encoding='utf-8', timeout=300)
c.logfile_read = log
# 1) decline first: nothing must change
c.expect(r'Continue to the guarded reset script\? \[y/N\]'); c.sendline('n'); c.expect('Cancelled. Nothing was changed.'); c.expect(pexpect.EOF)
print("DECLINE PATH OK")
c = pexpect.spawn('./EVision.command reset-external', cwd=ROOT, encoding='utf-8', timeout=600)
c.logfile_read = log
c.expect(r'Continue to the guarded reset script\? \[y/N\]'); c.sendline('y')
c.expect(['Type', 'type']); time.sleep(0.5); c.sendline('evision_othercompany')
c.expect(r'Start EVision again now\? \[Y/n\]'); print("RESET COMPLETED, prompt to restart shown"); c.sendline('n')
c.expect(pexpect.EOF)
print("exit", c.exitstatus)
