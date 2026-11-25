import subprocess
from pathlib import Path

SFX = {
    "phone_alert": "aevalsrc='0.6*sin(2*PI*2800*t)*lt(mod(t,0.25),0.15)':d=1.5:s=44100",
    "power_down":  "aevalsrc='0.9*sin(2*PI*70*t)*exp(-3*t)':d=1.5:s=44100",
    "click":       "aevalsrc='0.8*sin(2*PI*1500*t)*exp(-80*t)':d=0.1:s=44100",
    "bass_sting":  "aevalsrc='0.8*sin(2*PI*45*t)*exp(-2*t)+0.3*sin(2*PI*90*t)*exp(-3*t)':d=2:s=44100",
    "store_hum":   "aevalsrc='0.12*sin(2*PI*120*t)+0.06*sin(2*PI*240*t)':d=4:s=44100",
}
VOL = {"phone_alert": 0.5, "power_down": 0.9, "click": 0.6,
       "bass_sting": 0.8, "store_hum": 0.4}


def make_sfx(name, path):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", SFX[name], "-ar", "44100", "-ac", "1", str(path)],
                   check=True)


def mix_sfx(base, events, out, work):
    """base: audio file. events: [(sfx_name, start_seconds)]. Returns True on success."""
    events = [(n, t) for n, t in events if n in SFX]
    if not events:
        return False
    try:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(base)]
        parts, labels = [], ["[0]"]
        for i, (name, t) in enumerate(events, 1):
            p = Path(work) / f"sfx{i}_{name}.wav"
            make_sfx(name, p)
            cmd += ["-i", str(p)]
            ms = int(t * 1000)
            parts.append(f"[{i}]adelay={ms}|{ms},volume={VOL[name]}[s{i}]")
            labels.append(f"[s{i}]")
        parts.append("".join(labels) +
                     f"amix=inputs={len(labels)}:normalize=0:duration=first[o]")
        cmd += ["-filter_complex", ";".join(parts), "-map", "[o]", str(out)]
        subprocess.run(cmd, check=True)
        return True
    except Exception as e:
        print("sfx mix failed, using audio without sfx:", e)
        return False
