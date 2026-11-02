#!/usr/bin/env python3
"""Quality test: 4 AI images from Pollinations -> short vertical video."""
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OUT = Path("downloads_test")
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "space-video-bot/1.0"}
W, H, FPS, SECONDS = 1080, 1920, 30, 4

PROMPTS = [
    "3D render of the red planet Mars, dusty surface, dramatic light, cinematic, vertical",
    "3D render of a glowing nebula in deep space, vivid colors, cinematic, vertical",
    "3D render of Saturn and its rings, dark background, ultra detailed, vertical",
    "3D render of an astronaut floating near a blue Earth, cinematic light, vertical",
]


def fetch(prompt, seed, path):
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + "?" + urllib.parse.urlencode(
               {"width": W, "height": H, "nologo": "true", "seed": seed}))
    for attempt in range(1, 6):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if len(data) > 20000:
                path.write_bytes(data)
                return True
            print(f"  image too small ({len(data)} bytes)", flush=True)
        except urllib.error.HTTPError as e:
            print(f"  HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:150]}", flush=True)
        except Exception as e:
            print(f"  failed: {e!r}", flush=True)
        print(f"  waiting 50s then retry (attempt {attempt}/5)", flush=True)
        time.sleep(50)
    return False


def run(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        print("COMMAND FAILED:", " ".join(map(str, cmd))[:300])
        print(r.stderr[-1500:])
        sys.exit(1)


images = []
for i, prompt in enumerate(PROMPTS, 1):
    path = OUT / f"img{i}.jpg"
    print(f"Image {i}/{len(PROMPTS)}...", flush=True)
    if not fetch(prompt, i, path):
        sys.exit(f"Could not get image {i}")
    images.append(path)
    print(f"  OK {path.stat().st_size / 1024:.0f} KB", flush=True)
    if i < len(PROMPTS):
        time.sleep(46)  # free limit: 1 image every 45 s

frames = SECONDS * FPS
clips = []
for i, img in enumerate(images, 1):
    vf = (f"scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
          f"zoompan=z='min(1+0.0015*on,1.3)':x='iw/2-(iw/zoom/2)':"
          f"y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},format=yuv420p")
    clip = OUT / f"clip{i}.mp4"
    run(["ffmpeg", "-y", "-i", str(img), "-vf", vf, "-frames:v", str(frames),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-an", str(clip)])
    clips.append(clip)

(OUT / "clips.txt").write_text("".join(f"file '{c.name}'\n" for c in clips))
run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "clips.txt",
     "-c", "copy", "test_video.mp4"], cwd=OUT)
print("DONE: downloads_test/test_video.mp4")
