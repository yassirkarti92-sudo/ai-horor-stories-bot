# AI Horror Stories Bot

A free, fully automatic bot. It writes a short horror "survival rules" story,
animates it in 3D with Blender, adds a voice, captions, sound and music, and
sends the finished video to Buffer for posting. It runs on GitHub Actions.
Nobody has to touch it after setup.

## Goals

**Project goals**
- Zero cost: GitHub Actions, the free Gemini API, free edge-tts voices, Blender.
- Zero manual work: each run takes the next topic from `topics.csv` and makes one video.
- Keep going until every topic in `topics.csv` is used, then stop cleanly.

**Video goals** (what every video must be)
- Vertical 9:16, 1080x1920, 30 fps, about 30 seconds.
- A 3D animated scene: a simple mannequin ("you") in a place, sometimes with a creature behind you.
- Exactly 7 story segments, 54-58 words, one calm narrator talking to "you".
- Segment 1-2: a late-night setting and the first thing that feels wrong, plus "the last rule saves your life".
- Segment 3, 5, 6: "Rule number one / two / three". The last rule is the most surprising.
- Segment 4: the re-hook, something creepy happening out of sight.
- Big moment at the start of segment 5: a riser builds up, then drone and music go silent for 0.8 s.
- Segment 7 is always: "What do you do? Comment below."
- Captions: 3 words at a time, white with a black outline, key words in red.
- Hook style rotates, so two videos in a row never use the same mechanism.

## How one video is made

1. `make_video.py` takes the first unused topic from `topics.csv`.
2. It asks Gemini for the script AND a shot list (place, character, animation, camera, effect for every segment).
3. edge-tts reads each segment aloud. The length of each voice clip decides the length of each 3D shot.
4. Blender (`blender_render.py`) renders every frame, 15 frames per second, 540x960.
5. FFmpeg scales it to 1080x1920, adds vignette and film grain, doubles it to 30 fps.
6. FFmpeg adds the voice, dark drone, breaking-glass intro, riser, sound effects, music and burned-in captions.
7. The video and a caption file are saved in `downloads/`.
8. The topic is marked `used` in `topics.csv`.
9. The workflow sends the video to Buffer, which posts it.

## Files

| File | What it does |
|---|---|
| `make_video.py` | The main program. Runs steps 1-8 above. |
| `blender_render.py` | Runs inside Blender. Builds places, characters, animations, cameras and effects, and renders the frames. |
| `catalog.py` | The list of every place, character, animation, camera move and effect. Gemini may only pick names from this list. Also checks Gemini's answers and replaces unknown names with safe defaults. |
| `sfx.py` | Generates the sound effects with FFmpeg (phone_alert, power_down, click, bass_sting, store_hum) and mixes them in. |
| `queue_to_buffer.py` | Sends the finished video to Buffer (TikTok, Instagram, YouTube). Uses Cloudinary as the storage place. |
| `upload_to_cloudinary.py` | Uploads the video file to Cloudinary so Buffer can fetch it. |
| `topics.csv` | The list of story premises. Columns: `topic`, `status`, `used_at`. |
| `mode.txt` | The on/off switch of the bot (see "Modes"). |
| `hook_history.json` | Created by the bot. Remembers the last hooks and styles so they are not repeated. |
| `first.png` | Shown for the very first frame of every video (cover image). |
| `glass.mp3` | Breaking-glass sound played before the voice starts. |
| `music.mp3` | Quiet background music, looped under the whole video. |
| `.github/workflows/space.yml` | The GitHub Actions workflow that runs everything. |
| `downloads/` | Created while running. Holds the finished `.mp4` and its `.txt` caption. Not stored in the repo. |

## The workflow (`.github/workflows/space.yml`)

**When it runs**
- On a schedule, 3 times a day: 07:00, 13:00 and 19:00 UTC (the cron times are UTC).
- On every push to `main`.
- By hand: Actions tab, "Space video", "Run workflow".

**Modes (`mode.txt`)**

| Trigger | What happens |
|---|---|
| Schedule | Makes and sends a video only if `mode.txt` says `schedule` (empty counts as `schedule`). |
| Push | Makes and sends a video only if `mode.txt` says `one`. Careful: every push then makes a video. |
| Manual, mode `one` | Makes a video and sends it to Buffer. |
| Manual, mode `test` | Makes a video but does NOT send it. Use this to try changes. |
| Manual, mode `none` | Writes `none` into `mode.txt`. Nothing runs automatically until you change it back. |
| Manual, mode `schedule` | Writes `schedule` into `mode.txt`. The 3 daily runs are active. |

**Steps of a run**
1. Decide: read the mode and decide whether to make and send a video.
2. Install: Python, FFmpeg, fonts, Blender, xvfb (a virtual screen Blender needs), `edge-tts`, `cloudinary`, `requests`.
3. Make the video: `python make_video.py`.
4. Send the video to Buffer: `python queue_to_buffer.py`. Skipped if no video was made (for example when no topics are left).
5. Save `topics.csv` and `hook_history.json` back to the repo (this also runs after a failure).
6. Keep the video as a downloadable artifact for 3 days.

Only one run happens at a time. If a run is still going when the next one starts, the new one waits. The time limit is 300 minutes.

**Secrets** (Settings, Secrets and variables, Actions)
`GEMINI_API_KEY`, `BUFFER_API_KEY`, `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`.
The Buffer channel IDs are written directly in `space.yml`.

## Everyday tasks

**Add topics:** add rows to `topics.csv` (leave `status` empty). Use the same style as the existing rows.

**Stop the bot:** run the workflow by hand with mode `none`.

**Restart the bot:** run the workflow by hand with mode `schedule`.

**Try a change safely:** run the workflow by hand with mode `test`, then download the video from the run's artifacts.

**When topics run out:** the run ends normally with "No unused topic left". Add rows and it continues by itself.

## The 3D library

Everything lives in `blender_render.py`, and its names are listed in `catalog.py`.

| Type | Names now |
|---|---|
| Places | `subway_platform`, `apartment`, `night_street` |
| Characters | `mannequin`, `shadow` (tall black creature, glowing eyes), `both` (you, with the creature behind you) |
| Animations | `stand`, `walk`, `run`, `sit`, `look_around`, `shiver`, `turn_around` |
| Camera moves | `static`, `push_in`, `pull_out`, `pan_left`, `pan_right`, `low_angle`, `follow` |
| Effects | none, `lights_out`, `tear_apart`, `shake` |

The places and characters are simple placeholders made of boxes and spheres.

**To add something new:**
1. Build it in `blender_render.py` (a place goes into `PLACE_BUILDERS`).
2. Add its name and a short description to the matching list in `catalog.py`.
3. That is all. Gemini sees the new name in its prompt automatically.

**Rules for the library**
- Build places from separate parts. The `tear_apart` effect throws every part in `parts` outward, so it works on any place built this way.
- Every place needs a seat at position `SEAT` (for the `sit` animation) and at least one light.
- A shot lasts as long as its voice line. Gemini never writes durations.

## Render settings

- Engine: Eevee (fast, no noise). It needs a screen, which `xvfb-run` provides on GitHub.
- 540x960 at 15 fps, scaled to 1080x1920 at 30 fps by FFmpeg.
- A 30-second video is about 450 frames. On a single core it took about 4 seconds per frame in tests, so expect roughly 30 minutes.
- Settings are in `setup_render()` in `blender_render.py`.

## If something goes wrong

| Problem | Check |
|---|---|
| Red run, "GEMINI_API_KEY is missing" | The secret is missing or misspelled. |
| "Gemini failed on all models" | The API key or free quota. The code already tries other Flash models. |
| "edge-tts failed" | Microsoft's voice service was unreachable. Run again. |
| "Blender failed: x/y frames" | Open the run log and look for the first Python error above that line. |
| Nothing runs on schedule | `mode.txt` is `none`, or the repo had no activity for 60 days (GitHub turns schedules off). |
| A video is made on every push | `mode.txt` says `one`. Set it to `schedule` or `none`. |
| Video is sent twice | Check that only one workflow file runs `queue_to_buffer.py`. |

## Running it on your own computer

Needs Python 3.12, FFmpeg, Blender (4.0 or newer), `xvfb` (Linux only), and `pip install edge-tts`.

```
export GEMINI_API_KEY=your_key
python make_video.py
```

The video appears in `downloads/`. Sending to Buffer is a separate step (`python queue_to_buffer.py`) and needs the Buffer and Cloudinary secrets.
