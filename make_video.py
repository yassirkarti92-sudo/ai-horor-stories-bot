#!/usr/bin/env python3
"""Horror survival-rules video maker (16s, curiosity hook, open loop, riser + silence drop, red key words).

topic (topics.csv) -> script (Gemini free API) -> expressive voice (edge-tts)
-> AI images -> vertical 1080x1920 mp4 with burned-in captions (no hook text).

Output goes to downloads/ (video + a .txt file with the TikTok caption).
Env vars: GEMINI_API_KEY (required), GEMINI_MODEL, TTS_VOICE (optional).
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
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from sfx import mix_sfx

ROOT = Path(__file__).resolve().parent
TOPICS = ROOT / "topics.csv"
OUT_DIR = ROOT / "downloads"
MUSIC = ROOT / "music.mp3"
FIRST_IMAGE = ROOT / "first.png"
HISTORY = ROOT / "hook_history.json"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
VOICE = os.environ.get("TTS_VOICE", "en-US-AndrewNeural")
TTS_RATE = "-10%"
TTS_PITCH = "-4Hz"
UA = {"User-Agent": "space-video-bot/1.0"}
FPS = 30
W, H = 1080, 1920
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
RETRY_WAITS = (10, 20, 30)   # seconds to wait after each failed try, per model
MAX_MODELS = 6               # how many different models to try at most

# cover flash: first.png is shown only for the very first frame
COVER_END = 0.01

# big moment: riser builds up, then music/drone go silent for a moment
RISER_LEN = 1.5      # seconds of rising sound before the drop
GLASS_LEN = 1.5      # seconds of breaking glass before the voice
SILENCE_LEN = 0.8    # seconds with no music/drone (voice only)
DROP_SEG = 5         # drop happens at the start of segment 5 (index 4), right after the open loop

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
    recent.append({"style": style, "hook": hook.replace("\\N", " ")})
    HISTORY.write_text(json.dumps(recent[-60:]), encoding="utf-8")


# ---------------------------------------------------------------- http
def http_json(url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def http_download(url, path, timeout=90):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r, open(path, "wb") as f:
        shutil.copyfileobj(r, f)


# ---------------------------------------------------------------- script
PROMPT = """You write narration for a 30 second vertical horror "survival rules" story (TikTok/Shorts).
Premise: {topic}

HOOK STYLE FOR THIS VIDEO (follow the mechanism, invent all details yourself): {style}
Never reuse these recent hooks or their ideas: {recent}

STORY RULES
- English, spoken style, second person: one calm, grave narrator talks to "you" in the present tense.
- Write for an expressive voice: use commas, "..." for pauses, and one question or exclamation where it fits. Sound like a friend telling a scary story, not a robot.
- VERY SIMPLE WORDS, like talking to a 12-year-old. No rare, technical or poetic words (no "corridor", "scraping", "echoes", "silhouette", "ominous"). Use "hallway", "scratching", "shadow".
- Pick ONE everyday place from the premise (store, gas station, bus, apartment, school, zoo...) and stay in it the whole story.
- Everything must be clear: the viewer always knows WHERE you are, WHAT is happening and WHAT the danger is. Never mention something (storm, waves, engines, noise...) that was not set up in an earlier segment.
- In the segment "text" fields, write ALL numbers and times as words ("two in the morning", "three o'clock"), never digits, symbols or abbreviations. The "hook" field below is the only exception.
- No greetings, no "subscribe", no emojis, nothing more graphic than a PG-13 horror film.

LENGTH
- Exactly 7 segments, 54-58 words in total across all segment "text" fields (count them).
- Each segment has 1 or 2 very short sentences of 3-8 words each (segment 7 is the only exception).

SEGMENTS, in this exact order
1. Opening: "You" + a job or one boring everyday action + a late-night time + the place. ONE sentence. Example: "You work as a night guard at the zoo."
2. Lead: the first thing that feels wrong, plus, if the premise gives a number of rules, the number and that the last one saves your life. Example: "There are three rules. The last one saves your life." Segments 1 and 2 together have MAX 18 words.
3. If the premise gives several rules: exactly "Rule number one:" followed by one short, clear safe action. Otherwise: warning about the danger.
4. RE-HOOK: ONE short sentence of 4-8 words. Something creepy happens right now from a place you cannot see, for example a whisper behind the door, a voice in the wall, or a knock from inside. Never explain it. Example: "Then... someone whispers behind the door."
5. If the premise gives several rules: exactly "Rule number two:" followed by one short, clear safe action. Otherwise: an open loop line.
6. The last rule: starts with "Rule number three:" (or "Rule number one:" if the premise has only one rule), followed by a surprising safe action and a short consequence. It must be the most surprising rule.
7. Closing: exactly "What do you do? Comment below."

Use short, punchy sentences with simple, physical, high-stakes words.

FIELDS
- "sfx": use it on at most 2 segments, one of: phone_alert (a phone rings), power_down (lights or power fail), click (a switch or latch), bass_sting (creature glimpse), store_hum (opening scene in a store). Use "" for all other segments.
- "search": a flat 2D illustration scene, 6-12 words, saying who or what is shown, where, and the light. Example: "stick figure guard in a dark zoo path, flashlight glow". Never mention text or words in the picture. The "search" of segment 1 is the most important picture of the video: ONE clear subject in the center (a lone stick figure), a single bright light source, strong contrast against a very dark background, the lower third of the picture left dark and empty.
- "key": the 1 or 2 most important words of that segment, copied exactly as written in its "text". They are shown in red. Never use "rule", "number" or "one" from "Rule number one:"; in the rule segments pick a word from the safety action.
- "hook": a 3 to 6 word internal label of the story idea (never shown on screen). It is NOT spoken and NOT part of the segments. 3 to 6 words, following the hook style above. Raise ONE unanswered question or hide ONE detail, never reveal the answer. One precise number (digits allowed, for example "3 RULES"), and one to three power words (for example "never", "dead", "saves"). Example for a hidden rule: "3 RULES LAST ONE SAVES YOU". No linking words (and, but, so). No punctuation except parentheses and quotes.
- "caption": one line for TikTok, no hashtags.

Return ONLY JSON, in this exact shape:
{{"title": "short title",
  "hook": "on-screen text",
  "caption": "one-line TikTok caption without hashtags",
  "segments": [{{"text": "short sentences", "key": "word", "search": "scene description", "sfx": ""}}]}}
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
    segs = [s for s in obj["segments"]
            if s.get("text", "").strip() and s.get("search", "").strip()]
    if not 3 <= len(segs) <= 7:
        raise ValueError(f"unexpected number of segments: {len(segs)}")
    for sg in segs:
        v = str(sg.get("voice", "narrator")).strip().lower()
        sg["voice"] = v if v in CHARACTERS else "narrator"
        sg["sfx"] = str(sg.get("sfx", "")).strip().lower()
        sg["key"] = re.findall(r"[a-z']+", str(sg.get("key", "")).lower())[:3]
    obj["segments"] = segs
    return obj


def gemini_script(topic, style, recent):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("GEMINI_API_KEY is missing (add it as a GitHub secret).")
    prompt = PROMPT.format(topic=topic, style=style,
                           recent="; ".join(recent) if recent else "none")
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
    text = re.sub(r"\b\d{1,2}\b", lambda m: n2w(int(m.group())), text)
    # keep "Rule number X:" spoken when the story has several rules;
    # only strip it when it is the single rule at the start of the segment
    return text


def clean_caption(text):
    """Captions: also fix 'a.m.' style so it reads naturally on screen."""
    return re.sub(r"\b(\d{1,2}(?::\d{2})?)\s*([AaPp])\.?[Mm]\b",
                  lambda m: f"{m.group(1)} {m.group(2).upper()}M", text)


def clean_hook(text):
    """On-screen hook: no punctuation except ( ) and quotes, uppercase,
    max 6 words, split in 2 lines where words go together."""
    words = re.sub(r"[^\w\s()\"']", "", text or "").upper().split()[:6]
    if len(words) > 3:
        mid = (len(words) + 1) // 2
        return " ".join(words[:mid]) + "\\N" + " ".join(words[mid:])
    return " ".join(words)


# ---------------------------------------------------------------- voice
# voice name for edge-tts + FFmpeg audio effect for each speaker
CHARACTERS = {
    # expressive narrator: no pitch-down, no heavy echo
    "narrator": ("en-US-AndrewNeural",
                 "acompressor=threshold=-18dB:ratio=3,"
                 "equalizer=f=120:t=q:w=1:g=2,"
                 "aecho=0.8:0.6:60:0.2"),
    "dispatcher": ("en-US-JennyNeural",
                   "highpass=f=450,lowpass=f=2800,"
                   "acompressor=threshold=-20dB:ratio=6,"
                   "acrusher=bits=10:mode=log:mix=0.25"),
    "unit": ("en-US-DavisNeural",
             "highpass=f=450,lowpass=f=2800,"
             "acompressor=threshold=-22dB:ratio=8,"
             "acrusher=bits=8:mode=log:mix=0.4"),
    "kid": ("en-US-AnaNeural",
            "highpass=f=120,aecho=0.8:0.85:18:0.12,"
            "acompressor=threshold=-16dB:ratio=3"),
    "mom": ("en-US-AriaNeural",
            "highpass=f=180,lowpass=f=3200,aecho=0.8:0.75:45:0.2"),
    "monster": ("en-US-ChristopherNeural",
                "asetrate=33075,aresample=44100,atempo=1.3333,"
                "acrusher=bits=9:mix=0.25,lowpass=f=2500,"
                "aecho=0.8:0.9:60|120:0.4|0.25"),
    "officer": ("en-US-EricNeural",
                "highpass=f=200,lowpass=f=3200,"
                "acrusher=bits=10:mix=0.2,aecho=0.8:0.6:35:0.25"),
}


async def _tts(text, path, voice):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=TTS_RATE,
                               pitch=TTS_PITCH).save(str(path))


def make_audio(text, path, voice=None):
    voice = voice or VOICE
    last = None
    for attempt in range(1, 4):
        try:
            asyncio.run(_tts(text, path, voice))
            if Path(path).exists() and Path(path).stat().st_size > 1000:
                return
            last = "empty audio file"
        except Exception as e:
            last = repr(e)
        log(f"edge-tts attempt {attempt} failed ({voice}): {last}")
        if attempt == 2 and voice != VOICE:
            voice = VOICE  # fall back to the default voice
        time.sleep(3 * attempt)
    sys.exit(f"edge-tts failed: {last}")


def apply_fx(src, dst, fx):
    """Run the character's FFmpeg effect and save a 44.1 kHz mono mp3.
    apad adds 0.4 s of silence after each segment so the voice can breathe."""
    af = f"aresample=44100,{fx},aresample=44100,apad=pad_dur=0.4"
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


# ---------------------------------------------------------------- AI images
IMG_STYLE = ("minimalist flat 2D vector illustration, dark survival-horror "
             "aesthetic, muted desaturated palette, heavy shadows, isolated "
             "green or phone-screen glow, high contrast, geometric stick-figure characters "
             "with circular heads, clean edges, vertical 9:16, "
             "no text, no letters, no watermark")


def get_ai_image(scene, seed, path):
    prompt = f"{scene}, {IMG_STYLE}"
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + "?" + urllib.parse.urlencode(
               {"width": W, "height": H, "nologo": "true", "seed": seed}))
    for attempt in range(1, 6):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if len(data) > 20000:
                Path(path).write_bytes(data)
                log(f"  AI image OK ({len(data) // 1024} KB): {scene}")
                return True
            log(f"  image too small ({len(data)} bytes)")
        except urllib.error.HTTPError as e:
            log(f"  HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:150]}")
        except Exception as e:
            log(f"  failed: {e!r}")
        log(f"  waiting 50s then retry (attempt {attempt}/5)")
        time.sleep(50)
    return False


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


def build_ass(texts, durs, keys=None):
    keys = keys or [[] for _ in texts]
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


# ---------------------------------------------------------------- video
def run(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        log("COMMAND FAILED:", " ".join(map(str, cmd))[:300])
        log(r.stderr[-1800:])
        sys.exit(1)


def drop_time(durs):
    """Second where the big moment starts (start of segment 5)."""
    idx = min(DROP_SEG, len(durs) - 1)
    if idx < 1:
        return None
    return sum(durs[:idx])


def build_soundtrack(work, durs, voices, fancy=True):
    """Mix narration + dark drone + radio static/chirps, plus a riser and a
    short silence before the big moment. Everything is generated by FFmpeg.
    fancy=False skips the riser/silence (used as a fallback). Returns the file
    name of the mix inside `work`, or None if the mix failed."""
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
    parts.append("anoisesrc=color=white:a=0.8:r=44100:d=1.5,highpass=f=2000,"
                 "volume='exp(-5*t)':eval=frame[g1]")
    parts.append("anoisesrc=color=brown:a=0.9:r=44100:d=0.3,"
                 "volume='exp(-20*t)':eval=frame[g2]")
    labels += ["[g1]", "[g2]"]
    for k, (f, ms) in enumerate([(3300, 60), (4400, 170), (5600, 300),
                                 (3900, 450), (5000, 620), (4700, 800)]):
        parts.append(f"aevalsrc='0.5*sin(2*PI*{f}*t)*exp(-25*t)':d=0.25:s=44100,"
                     f"adelay={ms}|{ms}[g{k + 3}]")
        labels.append(f"[g{k + 3}]")
    if td is not None and td > 0.3:
        rl = min(RISER_LEN, td)
        rms = int((td - rl) * 1000)
        parts.append(
            f"aevalsrc='0.5*sin(2*PI*(200*t+300*t*t))':d={rl:.2f}:s=44100,"
            f"volume='0.3*min(1,t/{rl:.2f})':eval=frame,"
            f"adelay={rms}|{rms}[riser]")
        labels.append("[riser]")
    t0 = 0.0
    for i, (d, who) in enumerate(zip(durs, voices)):
        if who in ("dispatcher", "unit"):
            ms = int(t0 * 1000)
            end_ms = int((t0 + d) * 1000)
            parts.append(
                f"anoisesrc=color=pink:a=0.5:r=44100:d={d:.2f},"
                f"highpass=f=500,lowpass=f=3000,volume=0.07,"
                f"adelay={ms}|{ms}[st{i}]")
            parts.append(
                f"sine=f=1700:d=0.07,volume=0.18,adelay={ms}|{ms}[cs{i}]")
            parts.append(
                f"sine=f=1300:d=0.06,volume=0.15,adelay={end_ms}|{end_ms}[ce{i}]")
            labels += [f"[st{i}]", f"[cs{i}]", f"[ce{i}]"]
        t0 += d
    parts.append("".join(labels) +
                 f"amix=inputs={len(labels)}:normalize=0:duration=first[mix]")
    cmd = ["ffmpeg", "-y", "-i", "narration.m4a",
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


def assemble(texts, images, audios, durs, work, out_path, voices=None,
             sfx_tags=None, cover=None, hook="", keys=None):
    """images/audios: lists of Paths, same length as texts."""
    work = Path(work)
    clips = []
    for i, (img, d) in enumerate(zip(images, durs)):
        frames = int(d * FPS) + 2
        if i % 2 == 0:
            z = "min(1+0.0004*on,1.3)"   # slow zoom in
        else:
            z = "max(1.3-0.0004*on,1.0)"  # slow zoom out
        vf = (f"scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':"
              f"y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},format=yuv420p")
        clip = work / f"clip{i:02d}.mp4"
        run(["ffmpeg", "-y", "-i", str(img), "-vf", vf, "-frames:v", str(frames),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-an", str(clip)])
        clips.append(clip)

    (work / "clips.txt").write_text("".join(f"file '{c.name}'\n" for c in clips))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "clips.txt",
         "-c", "copy", "video_only.mp4"], cwd=work)

    (work / "audio.txt").write_text("".join(f"file '{a.name}'\n" for a in audios))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "audio.txt",
         "-c:a", "aac", "-b:a", "160k", "narration.m4a"], cwd=work)

    (work / "captions.ass").write_text(build_ass(texts, durs, keys),
                                       encoding="utf-8")
    vf = "ass=captions.ass,fps=30,format=yuv420p"
    sound = None
    if voices:
        sound = build_soundtrack(work, durs, voices)
        if not sound:
            log("  retrying soundtrack without riser/silence")
            sound = build_soundtrack(work, durs, voices, fancy=False)
    if sfx_tags:
        events, t0 = [], 0.0
        for d, tag in zip(durs, sfx_tags):
            if tag:
                events.append((tag, t0))
            t0 += d
        base = work / (sound or "narration.m4a")
        if mix_sfx(base, events, work / "final_audio.m4a", work):
            sound = "final_audio.m4a"
            log(f"  sfx added: {events}")
    m = add_music(work, sound or "narration.m4a", "with_music.m4a", sum(durs),
                  drop_time(durs))
    if m:
        sound = m
        log("  music added")
    snd = sound or "narration.m4a"
    if cover:
        fc = ("[2:v]scale=1080:1920:force_original_aspect_ratio=increase,"
              "crop=1080:1920,setsar=1,fps=30,format=yuv420p[c];"
              "[0:v]fps=30,format=yuv420p[v0];"
              f"[v0][c]overlay=enable='lt(t,{COVER_END})':shortest=1[v1];"
              "[v1]ass=captions.ass[v]")
        run(["ffmpeg", "-y", "-i", "video_only.mp4", "-i", snd,
             "-loop", "1", "-i", str(cover), "-filter_complex", fc,
             "-map", "[v]", "-map", "1:a", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-shortest",
             "-movflags", "+faststart", str(out_path)], cwd=work)
    else:
        run(["ffmpeg", "-y", "-i", "video_only.mp4", "-i", snd,
             "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-c:a", "aac", "-shortest", "-movflags", "+faststart",
             str(out_path)], cwd=work)


# ---------------------------------------------------------------- main
def main():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg/ffprobe not found.")
    topic = pick_topic()
    if not topic:
        sys.exit("No unused topic left in topics.csv - add more rows.")
    log(f"Topic: {topic}")

    style, recent = pick_style(topic)
    log(f"Hook style: {style}")
    script = gemini_script(topic, style, recent)
    segs = script["segments"]
    texts = [clean_caption(s["text"].strip()) for s in segs]
    hook = clean_hook(script.get("hook", ""))
    save_style(style, hook)
    log(f"Script: {len(segs)} sentences, {sum(len(t.split()) for t in texts)} words")
    log(f"Hook: {hook!r}")

    work = Path(tempfile.mkdtemp(prefix="space_"))
    audios, durs = [], []
    for i, t in enumerate(texts):
        who = segs[i]["voice"]
        voice, fx = CHARACTERS[who]
        raw = work / f"raw{i:02d}.mp3"
        p = work / f"a{i:02d}.mp3"
        log(f"  voice {i + 1}/{len(texts)}: {who}")
        make_audio(spoken(t), raw, voice)
        apply_fx(raw, p, fx)
        if i == 0:
            lead_pad(p, GLASS_LEN)
        audios.append(p)
        durs.append(duration(p))
    total = sum(durs) - GLASS_LEN
    log(f"Narration length: {total:.1f}s")
    if total < 26 or total > 33:
        log("WARNING: not close to 30s.")

    # first.png flashes for one frame at the very start (COVER_END)
    cover = FIRST_IMAGE if FIRST_IMAGE.exists() else None

    images = []
    for i, s in enumerate(segs):
        p = work / f"img{i:02d}.jpg"
        if not get_ai_image(s["search"], i + 1, p):
            if images:  # reuse previous picture rather than fail
                shutil.copy(images[-1], p)
                log(f"  no image for '{s['search']}', reusing previous one")
            else:
                sys.exit("Could not get any AI image.")
        images.append(p)
        if i < len(segs) - 1:
            time.sleep(46)  # free limit: 1 image every 45 s

    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    OUT_DIR.mkdir(exist_ok=True)
    for old in OUT_DIR.glob("*"):
        if old.suffix.lower() in (".mp4", ".txt"):
            old.unlink()
    out = OUT_DIR / f"space_{stamp}_{slug}.mp4"
    assemble(texts, images, audios, durs, work, out,
             [sg["voice"] for sg in segs], [sg["sfx"] for sg in segs], cover, hook,
             [sg["key"] for sg in segs])

    caption = (f"{script.get('caption', topic).strip()} "
               "#horror #scarystories #survival #creepy #storytime")
    out.with_suffix(".txt").write_text(caption, encoding="utf-8")
    mark_used(topic)
    log(f"Done: {out.name} ({out.stat().st_size / 1e6:.1f} MB, {total:.0f}s)")
    log(f"Caption: {caption}")


if __name__ == "__main__":
    main()
