import random
import subprocess
import textwrap
from pathlib import Path

OUT_DIR = Path("downloads")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SHOW_SECONDS = 3        # hook text visible for the first N seconds
Y_POSITION = "h*0.12"   # 0.12 = near the top; use h*0.75 for lower, h*0.5 for middle
FONT_SIZE = "w/14"
WRAP = 16               # max characters per line

HOOKS = [
    "Wait for the end",
    "Nobody saw this coming",
    "Watch his left foot",
    "Look what happens at 0:05",
    "Is this the best goal ever?",
    "Would you have scored this?",
    "Goal or no goal?",
    "Who did it better?",
    "This is pure class",
    "He should be illegal",
    "You won't believe this save",
    "Best skill of the year",
    "Rate this 1-10",
    "Comment your favorite player",
    "Follow for daily football",
]


def add_text(video):
    hook = textwrap.fill(random.choice(HOOKS), WRAP)
    txt = Path("hook.txt")
    txt.write_text(hook, encoding="utf-8")
    tmp = video.with_name(video.stem + "_txt.mp4")

    vf = (
        f"drawtext=fontfile={FONT}:textfile={txt}:fontcolor=white:fontsize={FONT_SIZE}"
        f":borderw=5:bordercolor=black:line_spacing=10:text_align=center"
        f":x=(w-text_w)/2:y={Y_POSITION}:enable='between(t,0,{SHOW_SECONDS})'"
    )
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(video),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "copy", str(tmp),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not tmp.exists():
        print("Text overlay failed, keeping original:", result.stderr[-300:])
        tmp.unlink(missing_ok=True)
        return
    final = video.with_suffix(".mp4")
    video.unlink()
    tmp.rename(final)
    print(f"Added text to {final.name}: {hook!r}")


def main():
    for video in sorted(OUT_DIR.glob("*")):
        if video.suffix.lower() in {".mp4", ".mov", ".webm"}:
            add_text(video)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("add_text skipped:", e)
