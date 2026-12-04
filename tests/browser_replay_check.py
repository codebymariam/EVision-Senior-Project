#!/usr/bin/env python3
"""Real-browser check of Team 1's standalone SDP_Historical_Replay.html.

Requires: pip install playwright and a Chromium (python -m playwright install chromium,
or PLAYWRIGHT_BROWSERS_PATH pointing at an existing one). Writes screenshots and
evidence/runtime/browser_replay_check.json.

Checks: initial frame has no released outcome; Next hour releases exactly one;
Play advances; Pause stops; Reset returns to start; speed change keeps playing;
slider seek; final frame releases the last outcome. This tests Team 1's HTML
replay (secondary web component), not the native iPad app.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "integrations" / "team1" / "historical" / "SDP_Team2" / "SDP_Historical_Replay.html"
OUT = ROOT / "evidence" / "runtime"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    results = []

    def check(name, ok, detail=""):
        results.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    with sync_playwright() as p:
        import os
        executable = os.getenv("EVISION_CHROMIUM") or ("/opt/pw-browsers/chromium" if Path("/opt/pw-browsers/chromium").exists() else None)
        browser = p.chromium.launch(executable_path=executable) if executable else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1180, "height": 900})
        page.goto(HTML.as_uri())
        page.wait_for_selector("#clock")
        text = lambda sel: page.inner_text(sel)
        check("Initial frame shows no released outcome", text("#actual").strip() == "Not available yet", text("#actual"))
        check("Initial slider at 0", page.input_value("#seek") == "0")
        page.screenshot(path=str(OUT / "browser_replay_initial.png"), full_page=True)
        page.click("#step")
        check("Next hour advances one step", page.input_value("#seek") == "1", text("#clock"))
        check("Next hour releases the first outcome", "kWh" in text("#actual"), text("#actual"))
        page.click("#reset")
        check("Reset returns to start", page.input_value("#seek") == "0" and text("#actual").strip() == "Not available yet")
        page.select_option("#speed", "250")
        page.click("#play")
        time.sleep(1.3)
        playing = int(page.input_value("#seek"))
        check("Play advances the timeline (0.25 s/hour)", playing >= 3, f"step {playing}")
        page.select_option("#speed", "1000")
        time.sleep(0.3)
        check("Speed change keeps playback running", page.inner_text("#play").strip() == "Pause")
        page.click("#play")
        paused = int(page.input_value("#seek"))
        time.sleep(1.2)
        check("Pause stops the timeline", int(page.input_value("#seek")) == paused, f"step {paused}")
        page.eval_on_selector("#seek", "(el) => { el.value = 200; el.dispatchEvent(new Event('input')); }")
        check("Slider seek moves to the chosen step", page.input_value("#seek") == "200", text("#clock"))
        rows = page.inner_text("#rows")
        check("Future rows show Pending, not values", "Pending" in rows)
        page.screenshot(path=str(OUT / "browser_replay_seek200.png"), full_page=True)
        page.eval_on_selector("#seek", "(el) => { el.value = el.max; el.dispatchEvent(new Event('input')); }")
        check("Final frame marks completion", "Complete" in text("#clock"), text("#clock"))
        check("Final frame releases the last outcome", "kWh" in text("#actual") and page.is_disabled("#step"), text("#released"))
        page.screenshot(path=str(OUT / "browser_replay_final.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=str(OUT / "browser_replay_phone_width.png"), full_page=True)
        version = browser.version
        browser.close()
    passed = all(r["result"] == "PASS" for r in results)
    (OUT / "browser_replay_check.json").write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(), "browser": f"Chromium {version} (headless, Playwright)",
        "file": str(HTML.relative_to(ROOT)), "checks": results, "result": "PASS" if passed else "FAIL",
    }, indent=2), encoding="utf-8")
    print("RESULT:", "PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
