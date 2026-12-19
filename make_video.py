#!/usr/bin/env python3
"""Horror survival-rules video maker: 3D animation rendered by Blender.

topic (topics.csv) -> script + shot list (Gemini free API) -> voice (edge-tts)
-> 3D frames (Blender, blender_render.py) -> vertical 1080x1920 mp4 with
captions, drone, music and sound effects.

If fixed_script.json exists, it is used verbatim (no Gemini, no topic).

Output goes to downloads/ (video + a .txt file with the TikTok caption).
Env vars: GEMINI_API_KEY (required unless fixed_script.json), GEMINI_MODEL, TTS_VOICE (optional).
"""
import asyncio
import csv
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import catalog
from sfx import mix_sfx

ROOT = Path(__file__).resolve().parent
TOPICS = ROOT / "topics.csv"
OUT_DIR = ROOT / "downloads"
MUSIC = ROOT / "music.mp3"
GLASS_FILE = ROOT / "glass.mp3"
FIRST_IMAGE = ROOT / "first.png"
HISTORY = ROOT / "hook_history.json"
FIXED = ROOT / "fixed_script.json"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
VOICE = os.environ.get("TTS_VOICE", "en-US-AndrewNeural")
TTS_RATE = "-5%"
TTS_PITCH = "-4Hz"
# calm narrator: compressor, a little bass, a short echo
NARRATOR_FX = ("acompressor=threshold=-18dB:ratio=3,"
               "equalizer=f=120:t=q:w=1:g=2,"
               "aecho=0.8:0.6:60:0.2")
FPS = 30                      # final video
RENDER_FPS = 15               # Blender renders 15 fps, FFmpeg doubles it to 30
W, H = 1080, 1920
RENDER_W, RENDER_H = 540, 960  # Blender renders small, FFmpeg scales up
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
RETRY_WAITS = (10, 20, 30)   # seconds to wait after each failed try, per model
MAX_MODELS = 6               # how many different models to try at most

# cover flash: first.png is shown only for the very first frame
COVER_END = 0.01

# big moment: riser builds up, then music/drone go silent for a moment
RISER_LEN = 1.5      # seconds of rising sound before the drop
GLASS_LEN = 0     # seconds of breaking glass before the voice
SILENCE_LEN = 0.8    # seconds with no music/drone (voice only)
DROP_SEG = 6         # drop happens at the start of segment 7 (index 6): the midnight lights-out

# hook mechanisms (not contents): the bot rotates them so videos never feel the same
HOOK_STYLES = [
    "TRUSTED PERSON, WRONG DETAIL: someone you trust acts almost normal but one detail is off.",
    "BROKEN ROUTINE: something that always happens the same way suddenly does not.",
    "IMPOSSIBLE COPY: something copies you, your voice or your home, slightly wrong.",
    "HIDDEN RULE: you are told several rules, and the most important one is held back until the end.",
    "WRONG PLACE: a place you know well has one thing that should not exist.",
    "COUNTDOWN: a clear deadline and a clear thing that happens when it ends.",
    "REVERSE START: begin with the result, then explain how it happened.",
    "SOUND FIRST: the story starts from a sound with no source.",
    "MESSAGE: a text, call or note arrives from someone who cannot send it.",
    "ABSENCE: something is missing that nobody else notices.",
]
HIDDEN_RULE_STYLE = HOOK_STYLES[3]

ASS_HEADER = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,10,3,8,60,60,640,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def log(*a):
    print(*a, flush=True)


def set_output(name, value):
    """Tell the GitHub workflow what happened (used by the 'send' step)."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


# ---------------------------------------------------------------- topics
def read_topics():
    with open(TOPICS, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_topics(rows):
    tmp = TOPICS.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["topic", "status", "used_at"])
        w.writeheader()
        for r in rows:
            w.writerow({"topic": r.get("topic", ""),
                        "status": r.get("status", ""),
                        "used_at": r.get("used_at", "")})
    os.replace(tmp, TOPICS)


def pick_topic():
    for r in read_topics():
        if r.get("topic") and (r.get("status") or "").strip().lower() != "used":
            return r["topic"].strip()
    return None


def mark_used(topic):
    rows = read_topics()
    for r in rows:
        if r.get("topic", "").strip() == topic:
            r["status"] = "used"
            r["used_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            break
    write_topics(rows)


# ---------------------------------------------------------------- hook history
def load_history():
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except Exception:
        return []


def pick_style(topic):
    """Topic that mentions rules -> hidden-rule style. Otherwise rotate styles,
    never repeating one of the last 6. Also returns the last 15 hooks."""
    recent = load_history()
    hooks = [r.get("hook", "") for r in recent[-15:]]
    if "rule" in topic.lower():
        return HIDDEN_RULE_STYLE, hooks
    used = [r.get("style") for r in recent[-6:]]
    pool = [s for s in HOOK_STYLES if s not in used] or HOOK_STYLES
    return random.choice(pool), hooks


def save_style(style, hook):
    recent = load_history()
    recent.append({"style": style, "hook": hook})
    HISTORY.write_text(json.dumps(recent[-60:]), encoding="utf-8")


# ---------------------------------------------------------------- script
def http_json(url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


PROMPT = """You write narration and a shot list for a 30 second vertical horror "survival rules" story (TikTok/Shorts). It is shown as a simple 3D animation.
Premise: {topic}

HOOK STYLE FOR THIS VIDEO (follow the mechanism, invent all details yourself): {style}
Never reuse these recent hooks or their ideas: {recent}

STORY RULES
- English, spoken style, second person: one calm, grave narrator talks to "you" in the present tense.
- Write for an expressive voice: use commas, "..." for pauses, and one question or exclamation where it fits. Sound like a friend telling a scary story, not a robot.
- VERY SIMPLE WORDS, like talking to a 12-year-old. No rare, technical or poetic words (no "corridor", "scraping", "echoes", "silhouette", "ominous"). Use "hallway", "scratching", "shadow".
- Pick ONE place from the PLACES list below that fits the premise best, and stay in it the whole story. Say the place in plain words in segment 1 (for example "subway station", "apartment", "street").
- Everything must be clear: the viewer always knows WHERE you are, WHAT is happening and WHAT the danger is. Never mention something (storm, waves, engines, noise...) that was not set up in an earlier segment.
- In the segment "text" fields, write ALL numbers and times as words ("two in the morning", "three o'clock"), never digits, symbols or abbreviations. The "hook" field below is the only exception.
- No greetings, no "subscribe", no emojis, nothing more graphic than a PG-13 horror film.

LENGTH
- Exactly 7 segments, 60-64 words in total across all segment "text" fields (count them).
- Each segment has 1 or 2 very short sentences of 3-8 words each (segment 7 is the only exception).

SEGMENTS, in this exact order
1. Opening: ONE sentence of 6-10 words. "You" are in the place at a late-night time, and something is already slightly wrong. Example: "It is two in the morning, and your closet door is open."
2. Lead: the first thing that feels wrong, plus, if the premise gives a number of rules, the number and that the last one saves your life. Example: "There are three rules. The last one saves your life." Segments 1 and 2 together have MAX 18 words.
3. If the premise gives several rules: exactly "Rule number one:" followed by one short, clear safe action and a short reason (3-5 words). Otherwise: warning about the danger.
4. RE-HOOK: ONE short sentence of 4-8 words. Something creepy happens right now from a place you cannot see, for example a whisper behind the door, a voice in the wall, or a knock from inside. Never explain it. Example: "Then... someone whispers behind the door."
5. If the premise gives several rules: exactly "Rule number two:" followed by one short, clear safe action. Otherwise: an open loop line.
6. The last rule: starts with "Rule number three:" (or "Rule number one:" if the premise has only one rule), followed by a surprising safe action and a short consequence. It must be the most surprising rule.
7. Closing: exactly "What do you do? Comment below."

Use short, punchy sentences with simple, physical, high-stakes words.

3D SHOT FOR EVERY SEGMENT (use ONLY the names before the "="):
- "place": {places}. The SAME place in every segment.
- "character": {characters}
- "animation": {animations}
- "camera": {cameras}
- "effect": {effects}
Shot rules: segment 1 is an establishing shot with only the main character (camera static or pull_out). "You" is "mannequin" (a man) unless the premise names another person: then use "girl", "man" or "policeman" as the main character. Use a creature character ("shadow", "monster", "both", "girl_monster", "man_monster" or "policeman_monster") only when the danger shows up, from segment 4 on. Use the effects "lights_out" or "shake" at most twice in the whole story. Use "tear_apart" only if the story destroys the place. Match the animation to the sentence (for example "sit" when you sit down, "look_around" when you hear something). Change the camera from segment to segment.

FIELDS
- "sfx": use it on at most 2 segments, one of: phone_alert (a phone rings), power_down (lights or power fail), click (a switch or latch), bass_sting (creature glimpse), store_hum (opening scene in a store). Use "" for all other segments.
- "key": the 1 or 2 most important words of that segment, copied exactly as written in its "text". They are shown in red. Never use "rule", "number" or "one" from "Rule number one:"; in the rule segments pick a word from the safety action.
- "hook": a 3 to 6 word internal label of the story idea (never shown on screen). It is NOT spoken and NOT part of the segments. Raise ONE unanswered question or hide ONE detail, never reveal the answer. Example for a hidden rule: "3 RULES LAST ONE SAVES YOU".
- "caption": one line for TikTok, no hashtags.

Return ONLY JSON, in this exact shape:
{{"title": "short title",
  "hook": "internal label",
  "caption": "one-line TikTok caption without hashtags",
  "segments": [{{"text": "short sentences", "key": "word", "place": "subway_platform", "character": "mannequin", "animation": "stand", "camera": "static", "effect": "", "sfx": ""}}]}}
"""
SKIP_WORDS = ("image", "tts", "audio", "live", "embedding", "aqa",
              "imagen", "veo", "robotics", "computer-use", "learnlm", "gemma",
              "omni")


def list_flash_models(key):
    """Flash models this key can call with generateContent, newest names first."""
    try:
        data = http_json(f"{GEMINI_BASE}/models?pageSize=200",
                         headers={"x-goog-api-key": key}, timeout=30)
    except Exception as e:
        log(f"Could not list Gemini models: {e!r}")
        return []
    names = []
    for m in data.get("models", []):
        name = m.get("name", "").replace("models/", "")
        if ("generateContent" in (m.get("supportedGenerationMethods") or [])
                and "flash" in name and not any(w in name for w in SKIP_WORDS)):
            names.append(name)
    return sorted(set(names), reverse=True)


def model_order(key):
    available = list_flash_models(key)
    if available:
        log(f"Models available: {', '.join(available)}")
    order = [GEMINI_MODEL]
    # plain (non-preview, non-dated) names first, they are usually most stable
    stable = [n for n in available if "preview" not in n and "exp" not in n]
    rest = [n for n in available if n not in stable]
    for n in stable + rest:
        if n not in order:
            order.append(n)
    return order[:MAX_MODELS]


def parse_script(data):
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    obj = json.loads(text)
    segs = [s for s in obj["segments"] if s.get("text", "").strip()]
    if not 3 <= len(segs) <= 7:
        raise ValueError(f"unexpected number of segments: {len(segs)}")
    place = catalog.clean_shot(segs[0])["place"]   # one place for the whole story
    for sg in segs:
        sg["shot"] = {**catalog.clean_shot(sg, default_place=place), "place": place}
        sg["sfx"] = str(sg.get("sfx", "")).strip().lower()
        sg["key"] = re.findall(r"[a-z']+", str(sg.get("key", "")).lower())[:3]
    obj["segments"] = segs
    return obj


def load_fixed():
    """Use fixed_script.json verbatim (any number of segments, no Gemini)."""
    obj = json.loads(FIXED.read_text(encoding="utf-8"))
    segs = [s for s in obj["segments"] if s.get("text", "").strip()]
    place = catalog.clean_shot(segs[0])["place"]
    for sg in segs:
        sg["shot"] = {**catalog.clean_shot(sg, default_place=place), "place": place}
        sg["sfx"] = str(sg.get("sfx", "")).strip().lower()
        sg["key"] = re.findall(r"[a-z']+", str(sg.get("key", "")).lower())[:3]
    obj["segments"] = segs
    return obj


def gemini_script(topic, style, recent):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("GEMINI_API_KEY is missing (add it as a GitHub secret).")
    prompt = PROMPT.format(
        topic=topic, style=style,
        recent="; ".join(recent) if recent else "none",
        places=catalog.describe(catalog.PLACES),
        characters=catalog.describe(catalog.CHARACTERS),
        animations=catalog.describe(catalog.ANIMATIONS),
        cameras=catalog.describe(catalog.CAMERAS),
        effects=catalog.describe(catalog.EFFECTS))
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.8,
                             "responseMimeType": "application/json"},
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    last = None
    for model in model_order(key):
        url = f"{GEMINI_BASE}/models/{model}:generateContent"
        log(f"Trying Gemini model: {model}")
        for attempt in range(1, len(RETRY_WAITS) + 2):
            try:
                data = http_json(url, body, headers, timeout=90)
                obj = parse_script(data)
                log(f"Gemini OK with {model}")
                return obj
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}"
                log(f"Gemini {model} attempt {attempt} failed: {last}")
                if e.code in (400, 401, 403, 404):
                    break  # this model/key will not work, go to next model
            except Exception as e:  # bad JSON, missing fields, timeout
                last = repr(e)
                log(f"Gemini {model} attempt {attempt} failed: {last}")
            if attempt <= len(RETRY_WAITS):
                time.sleep(RETRY_WAITS[attempt - 1])
    sys.exit(f"Gemini failed on all models: {last}")


# ---------------------------------------------------------------- spoken text
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
         "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
         "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
         "eighty", "ninety"]


def n2w(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    return str(n)


def spoken(text):
    """Make text safe for the TTS voice: '2 AM' -> 'two A M', digits -> words."""
    def tm(m):
        h, mi, ap = int(m.group(1)), m.group(2), m.group(3).upper()
        s = n2w(h)
        if mi and int(mi):
            v = int(mi)
            s += " " + (("oh " + n2w(v)) if v < 10 else n2w(v))
        return f"{s} {ap} M"
    text = re.sub(r"\b(\d{1,2})(?::(\d{2}))?\s*([AaPp])\.?[Mm]\b", tm, text)
    return re.sub(r"\b\d{1,2}\b", lambda m: n2w(int(m.group())), text)


def clean_caption(text):
    """Captions: also fix 'a.m.' style so it reads naturally on screen."""
    return re.sub(r"\b(\d{1,2}(?::\d{2})?)\s*([AaPp])\.?[Mm]\b",
                  lambda m: f"{m.group(1)} {m.group(2).upper()}M", text)


# ---------------------------------------------------------------- voice
async def _tts(text, path):
    import edge_tts
    await edge_tts.Communicate(text, VOICE, rate=TTS_RATE,
                               pitch=TTS_PITCH).save(str(path))


def make_audio(text, path):
    last = None
    for attempt in range(1, 4):
        try:
            asyncio.run(_tts(text, path))
            if Path(path).exists() and Path(path).stat().st_size > 1000:
                return
            last = "empty audio file"
        except Exception as e:
            last = repr(e)
        log(f"edge-tts attempt {attempt} failed: {last}")
        time.sleep(3 * attempt)
    sys.exit(f"edge-tts failed: {last}")


def apply_fx(src, dst):
    """Run the narrator effect and save a 44.1 kHz mono mp3.
    apad adds 0.4 s of silence after each segment so the voice can breathe."""
    af = f"aresample=44100,{NARRATOR_FX},aresample=44100,apad=pad_dur=0.4"
    r = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-af", af, "-ar", "44100", "-ac", "1",
         "-c:a", "libmp3lame", "-b:a", "128k", str(dst)],
        capture_output=True, text=True)
    if r.returncode != 0 or not Path(dst).exists():
        log("  audio effect failed, using the clean voice:", r.stderr[-300:])
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(src), "-ar", "44100", "-ac", "1",
             "-c:a", "libmp3lame", "-b:a", "128k", str(dst)],
            capture_output=True, text=True, check=True)


def lead_pad(path, secs):
    tmp = Path(path).with_suffix(".pad.mp3")
    ms = int(secs * 1000)
    subprocess.run(["ffmpeg", "-y", "-i", str(path), "-af", f"adelay={ms}|{ms}",
                    "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame",
                    "-b:a", "128k", str(tmp)], capture_output=True, check=True)
    os.replace(tmp, path)


def duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


# ---------------------------------------------------------------- captions
def ass_time(t):
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"


def chunk_words(text, max_words=3):
    words = text.split()
    return [" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words)]


def norm_word(w):
    return re.sub(r"[^a-z']", "", w.lower())


def build_ass(texts, durs, keys):
    lines, t0 = [ASS_HEADER.rstrip("\n")], 0.0
    for idx, (text, d, key) in enumerate(zip(texts, durs, keys)):
        lead = GLASS_LEN if idx == 0 else 0.0
        hot = set(key or [])
        words_all = text.split()
        if re.match(r"\s*rule number", text, re.I):
            hot |= {"rule", "number"}
            if len(words_all) > 2:
                hot.add(norm_word(words_all[2]))
        chunks = chunk_words(text)
        total = sum(len(c) for c in chunks) or 1
        t = t0 + lead
        for c in chunks:
            span = (d - lead) * len(c) / total
            c = c.replace("{", "(").replace("}", ")")
            shown = " ".join(
                ("{\\c&H0000FF&\\fs104}" + w + "{\\r}")
                if norm_word(w) and norm_word(w) in hot else w
                for w in c.split())
            lines.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t + span)},Default,,0,0,0,,{shown}")
            t += span
        t0 += d
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 3D frames
def run(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        log("COMMAND FAILED:", " ".join(map(str, cmd))[:300])
        log(r.stderr[-1800:])
        sys.exit(1)


def write_shots(segs, durs, path):
    """One shot per segment. Frame counts come from the cumulative time, so the
    video never drifts away from the voice."""
    shots, t, done = [], 0.0, 0
    for sg, d in zip(segs, durs):
        t += d
        end = round(t * RENDER_FPS)
        shots.append({**sg["shot"], "frames": max(1, end - done)})
        done = end
    job = {"fps": RENDER_FPS, "width": RENDER_W, "height": RENDER_H, "shots": shots}
    Path(path).write_text(json.dumps(job, indent=1), encoding="utf-8")
    return done


def render_frames(job_file, frames_dir, expected):
    """Blender needs a screen; xvfb-run gives it a virtual one."""
    cmd = ["blender", "-b", "-P", str(ROOT / "blender_render.py"),
           "--", str(job_file), str(frames_dir)]
    if shutil.which("xvfb-run"):
        cmd = ["xvfb-run", "-a"] + cmd
    r = subprocess.run(cmd)
    got = len(list(Path(frames_dir).glob("f*.png")))
    if r.returncode != 0 or got != expected:
        sys.exit(f"Blender failed: {got}/{expected} frames, exit code {r.returncode}")


def frames_to_video(frames_dir, work):
    """Scale up, add a vignette and film grain, double 15 fps to 30 fps."""
    vf = (f"scale={W}:{H}:flags=lanczos,vignette=PI/4,"
          f"noise=alls=6:allf=t,fps={FPS},format=yuv420p")
    run(["ffmpeg", "-y", "-framerate", str(RENDER_FPS),
         "-i", str(Path(frames_dir) / "f%05d.png"), "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an",
         "video_only.mp4"], cwd=work)


# ---------------------------------------------------------------- sound
def drop_time(durs):
    """Second where the big moment starts (start of segment DROP_SEG + 1)."""
    idx = min(DROP_SEG, len(durs) - 1)
    if idx < 1:
        return None
    return sum(durs[:idx])


def build_soundtrack(work, durs, fancy=True):
    """Mix narration + dark drone, plus glass, a riser and a short silence
    before the big moment. Everything is generated by FFmpeg. fancy=False skips
    the riser/silence (used as a fallback). Returns the file name of the mix
    inside `work`, or None if the mix failed."""
    total = sum(durs) + 0.5
    T = f"{total:.2f}"
    td = drop_time(durs) if fancy else None
    drone_vol = f"0.05+0.08*t/{T}"
    if td is not None:
        drone_vol = f"({drone_vol})*(1-between(t,{td:.2f},{td + SILENCE_LEN:.2f}))"
    parts = [
        # dark drone: two close low notes beat against each other, louder over time
        f"sine=f=55:d={T}[d1]",
        f"sine=f=58.5:d={T}[d2]",
        f"[d1][d2]amix=inputs=2:normalize=0,volume='{drone_vol}':eval=frame[drone]",
    ]
    labels = ["[0:a]", "[drone]"]
    extra = []
    if GLASS_FILE.exists() and GLASS_LEN > 0:
        extra = ["-i", str(GLASS_FILE)]
        parts.append(f"[1:a]aresample=44100,atrim=0:{GLASS_LEN},"
                     "asetpts=PTS-STARTPTS[g1]")
        labels.append("[g1]")
    if td is not None and td > 0.3:
        rl = min(RISER_LEN, td)
        rms = int((td - rl) * 1000)
        parts.append(
            f"aevalsrc='0.5*sin(2*PI*(200*t+300*t*t))':d={rl:.2f}:s=44100,"
            f"volume='0.3*min(1,t/{rl:.2f})':eval=frame,"
            f"adelay={rms}|{rms}[riser]")
        labels.append("[riser]")
    parts.append("".join(labels) +
                 f"amix=inputs={len(labels)}:normalize=0:duration=first[mix]")
    cmd = ["ffmpeg", "-y", "-i", "narration.m4a", *extra,
           "-filter_complex", ";".join(parts),
           "-map", "[mix]", "-c:a", "aac", "-b:a", "160k", "soundtrack.m4a"]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=work)
    if r.returncode != 0:
        log("Soundtrack mix failed:")
        log(r.stderr[-800:])
        return None
    return "soundtrack.m4a"


def add_music(work, base, out, total, td=None):
    """Loop music.mp3 under the audio, quiet, with a fade-out, and silent during
    the drop. Falls back to constant volume, then to no music. None on failure."""
    if not MUSIC.exists():
        log("  music.mp3 not found, skipping music")
        return None
    exprs = []
    if td is not None:
        exprs.append(f"0.15*(1-between(t,{td:.2f},{td + SILENCE_LEN:.2f}))")
    exprs.append("0.15")
    for expr in exprs:
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", base, "-stream_loop", "-1", "-i", str(MUSIC),
             "-filter_complex",
             f"[1:a]volume='{expr}':eval=frame[m];"
             "[0:a][m]amix=inputs=2:normalize=0:duration=first[a];"
             f"[a]afade=t=out:st={max(total - 1.5, 0):.2f}:d=1.5[o]",
             "-map", "[o]", "-c:a", "aac", "-b:a", "160k", out],
            capture_output=True, text=True, cwd=work)
        if r.returncode == 0:
            return out
        log("  music mix failed, trying simpler:", r.stderr[-300:])
    return None


# ---------------------------------------------------------------- final video
def assemble(texts, audios, durs, work, out_path, sfx_tags, keys):
    """video_only.mp4 must already be in `work`. Adds voice, sound and captions."""
    work = Path(work)
    (work / "audio.txt").write_text("".join(f"file '{a.name}'\n" for a in audios))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "audio.txt",
         "-c:a", "aac", "-b:a", "160k", "narration.m4a"], cwd=work)

    (work / "captions.ass").write_text(build_ass(texts, durs, keys),
                                       encoding="utf-8")
    sound = build_soundtrack(work, durs)
    if not sound:
        log("  retrying soundtrack without riser/silence")
        sound = build_soundtrack(work, durs, fancy=False)
    events, t0 = [], 0.0
    for d, tag in zip(durs, sfx_tags):
        if tag:
            events.append((tag, t0))
        t0 += d
    if events and mix_sfx(work / (sound or "narration.m4a"), events,
                          work / "final_audio.m4a", work):
        sound = "final_audio.m4a"
        log(f"  sfx added: {events}")
    music = add_music(work, sound or "narration.m4a", "with_music.m4a",
                      sum(durs), drop_time(durs))
    if music:
        sound = music
        log("  music added")
    snd = sound or "narration.m4a"
    if FIRST_IMAGE.exists():
        fc = ("[2:v]scale=1080:1920:force_original_aspect_ratio=increase,"
              "crop=1080:1920,setsar=1,fps=30,format=yuv420p[c];"
              "[0:v]fps=30,format=yuv420p[v0];"
              f"[v0][c]overlay=enable='lt(t,{COVER_END})':shortest=1[v1];"
              "[v1]ass=captions.ass[v]")
        run(["ffmpeg", "-y", "-i", "video_only.mp4", "-i", snd,
             "-loop", "1", "-i", str(FIRST_IMAGE), "-filter_complex", fc,
             "-map", "[v]", "-map", "1:a", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-shortest",
             "-movflags", "+faststart", str(out_path)], cwd=work)
    else:
        run(["ffmpeg", "-y", "-i", "video_only.mp4", "-i", snd,
             "-vf", "ass=captions.ass,fps=30,format=yuv420p",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-c:a", "aac", "-shortest", "-movflags", "+faststart",
             str(out_path)], cwd=work)


# ---------------------------------------------------------------- main
def main():
    for tool in ("ffmpeg", "ffprobe", "blender"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found.")
    fixed = FIXED.exists()
    topic = "last-train" if fixed else pick_topic()
    if not topic:
        log("No unused topic left in topics.csv - add more rows. Nothing to do.")
        set_output("made", "false")
        return
    log(f"Topic: {topic}")

    if fixed:
        log("Using fixed_script.json (no Gemini)")
        script = load_fixed()
    else:
        style, recent = pick_style(topic)
        log(f"Hook style: {style}")
        script = gemini_script(topic, style, recent)
    segs = script["segments"]
    texts = [clean_caption(s["text"].strip()) for s in segs]
    if not fixed:
        save_style(style, str(script.get("hook", "")).strip())
    log(f"Script: {len(segs)} segments, {sum(len(t.split()) for t in texts)} words")
    for i, sg in enumerate(segs, 1):
        log(f"  shot {i}: {sg['shot']}")

    work = Path(tempfile.mkdtemp(prefix="horror_"))
    audios, durs = [], []
    for i, t in enumerate(texts):
        raw = work / f"raw{i:02d}.mp3"
        p = work / f"a{i:02d}.mp3"
        log(f"  voice {i + 1}/{len(texts)}")
        make_audio(spoken(t), raw)
        apply_fx(raw, p)
        if i == 0 and GLASS_LEN > 0:
            lead_pad(p, GLASS_LEN)
        audios.append(p)
        durs.append(duration(p))
    total = sum(durs) - GLASS_LEN
    log(f"Narration length: {total:.1f}s")
    if not fixed and (total < 26 or total > 33):
        log("WARNING: not close to 30s.")

    job = work / "shots.json"
    frames_dir = work / "frames"
    expected = write_shots(segs, durs, job)
    log(f"Rendering {expected} frames with Blender...")
    render_frames(job, frames_dir, expected)
    frames_to_video(frames_dir, work)

    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    OUT_DIR.mkdir(exist_ok=True)
    for old in OUT_DIR.glob("*"):
        if old.suffix.lower() in (".mp4", ".txt"):
            old.unlink()
    out = OUT_DIR / f"space_{stamp}_{slug}.mp4"
    assemble(texts, audios, durs, work, out,
             [sg["sfx"] for sg in segs], [sg["key"] for sg in segs])

    caption = (f"{script.get('caption', topic).strip()} "
               "#horror #scarystories #survival #creepy #storytime")
    out.with_suffix(".txt").write_text(caption, encoding="utf-8")
    if not fixed:
        mark_used(topic)
    set_output("made", "true")
    log(f"Done: {out.name} ({out.stat().st_size / 1e6:.1f} MB, {total:.0f}s)")
    log(f"Caption: {caption}")


if __name__ == "__main__":
    main()
