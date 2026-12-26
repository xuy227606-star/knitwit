#!/usr/bin/env python3
"""Record the Knitwit demo video with Playwright + a fake microphone fed by
a real Deepgram-generated voice note (demo/voice-dad-48k.wav).

Usage: python3 demo/record_demo.py
Output: demo/raw/knitwit-raw.webm, demo/raw/events.json, demo/shot-*.png
"""
import json
import os
import shutil
import sys
import time

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(HERE, "raw")
URL = os.environ.get("KNITWIT_URL", "https://knitwit-cac6l.sprites.app/")
VOICE = os.path.join(HERE, "voice-dad-48k.wav")


def busy_then_done(page, ev, tag, timeout_ms=100000):
    page.wait_for_function(
        "() => { const t = document.getElementById('status').textContent; return t.includes('knitting') || t.includes('listening'); }",
        timeout=15000,
    )
    ev.append((tag + "_busy", round(time.time() - ev[0][1], 2)))
    page.wait_for_function(
        "() => document.getElementById('status').textContent.includes('Yarned!')", timeout=timeout_ms
    )
    ev.append((tag + "_done", round(time.time() - ev[0][1], 2)))


def main():
    os.makedirs(RAW_DIR, exist_ok=True)
    args = [
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={VOICE}",
        "--autoplay-policy=no-user-gesture-required",
    ]
    ev = [("start", time.time())]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=args)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            record_video_dir=RAW_DIR,
            record_video_size={"width": 1440, "height": 900},
        )
        try:
            ctx.grant_permissions(["microphone"], origin="https://knitwit-cac6l.sprites.app")
        except Exception as e:
            print("grant_permissions:", e)
        page = ctx.new_page()
        page.goto(URL, wait_until="load", timeout=60000)
        page.wait_for_selector("#patches .patch", timeout=30000)
        time.sleep(2.0)

        # 1) hold-to-talk with the fake microphone
        box = page.locator("#mic").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        ev.append(("mic_down", round(time.time() - ev[0][1], 2)))
        page.mouse.down()
        time.sleep(7.6)
        page.screenshot(path=os.path.join(HERE, "shot-1-recording.png"))
        page.mouse.up()
        ev.append(("mic_up", round(time.time() - ev[0][1], 2)))
        busy_then_done(page, ev, "voice")
        time.sleep(0.8)
        page.screenshot(path=os.path.join(HERE, "shot-2-voice-reply.png"))
        print("voice reply:", page.locator("#reply").inner_text()[:200])
        print("heard:", page.locator("#heard").inner_text()[:200])
        time.sleep(2.5)

        # 2) "Who am I forgetting?"
        ev.append(("summary_click", round(time.time() - ev[0][1], 2)))
        page.locator(".chip", has_text="Who am I forgetting").click()
        busy_then_done(page, ev, "summary")
        time.sleep(0.8)
        page.screenshot(path=os.path.join(HERE, "shot-3-knit-check.png"))
        print("summary reply:", page.locator("#reply").inner_text()[:200])
        time.sleep(2.5)

        # 3) tap a knitted patch for gift ideas (Mom = first patch)
        ev.append(("gift_click", round(time.time() - ev[0][1], 2)))
        page.locator("#patches .patch").first.click()
        busy_then_done(page, ev, "gift")
        time.sleep(0.8)
        page.screenshot(path=os.path.join(HERE, "shot-4-gift-ideas.png"))
        print("gift reply:", page.locator("#reply").inner_text()[:200])
        print("gifts:", page.locator("#gifts").inner_text().replace("\n", " | ")[:240])
        time.sleep(3.0)
        ev.append(("end", round(time.time() - ev[0][1], 2)))

        video_tmp = page.video.path()
        ctx.close()
        browser.close()
    out = os.path.join(RAW_DIR, "knitwit-raw.webm")
    shutil.copyfile(video_tmp, out)
    with open(os.path.join(RAW_DIR, "events.json"), "w") as f:
        json.dump(ev, f)
    print("events:", ev)
    print("video:", out, os.path.getsize(out), "bytes")


if __name__ == "__main__":
    sys.exit(main())
