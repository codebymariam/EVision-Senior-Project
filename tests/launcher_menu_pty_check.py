#!/usr/bin/env python3
"""PTY check of EVision.command (needs: pip install pexpect). See TEAM2 acceptance report."""
import pexpect, sys
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
c = pexpect.spawn('./EVision.command', cwd=ROOT, encoding='utf-8', timeout=60)
c.expect('Choose:'); print("MENU SHOWN")
c.sendline('1'); c.expect('Database readiness'); print("STATUS FROM MENU OK")
c.expect('Press Return'); c.sendline(''); c.expect(pexpect.EOF); print("CLOSED, exit", c.wait() if c.isalive() else c.exitstatus)
