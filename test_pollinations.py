#!/usr/bin/env python3
"""Phase 0 test: can GitHub Actions get free AI images from Pollinations?

Saves 3 test images in downloads_test/ and prints timing and errors.
No API key needed. Nothing here touches topics.csv or Buffer.
"""
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OUT = Path("downloads_test")
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "space-video-bot/1.0"}

PROMPTS = [
    "3D render of the red planet Mars, dusty surface, dramatic light, space, cinematic, vertical",
    "3D render of a glowing nebula in deep space, vivid colors, cinematic, vertical",
    "3D render of Saturn and its rings, dark background, ultra detailed, vertical",
]

ok = 0
for i, prompt in enumerate(PROMPTS, 1):
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + "?" + urllib.parse.urlencode(
               {"width": 1080, "height": 1920, "nologo": "true", "seed": i}))
    start = time.time()
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
            ctype = r.headers.get("Content-Type", "")
        took = time.time() - start
        path = OUT / f"test{i}.jpg"
        path.write_bytes(data)
        print(f"[{i}] HTTP 200, {ctype}, {len(data)/1024:.0f} KB, {took:.1f}s")
        if len(data) > 20000 and "image" in ctype:
            ok += 1
        else:
            print(f"[{i}] WARNING: not a normal image. First bytes: {data[:200]!r}")
    except urllib.error.HTTPError as e:
        print(f"[{i}] HTTP {e.code} after {time.time()-start:.1f}s: "
              f"{e.read().decode('utf-8', 'ignore')[:300]}")
    except Exception as e:
        print(f"[{i}] FAILED after {time.time()-start:.1f}s: {e!r}")
    time.sleep(5)

print(f"RESULT: {ok}/{len(PROMPTS)} images OK")
