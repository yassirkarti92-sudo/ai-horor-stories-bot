import os
import json
import sys
import urllib.request
import urllib.error
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cloudinary
import cloudinary.api
import cloudinary.uploader

# ---------------- Configuration ----------------
BUFFER_KEY = os.environ["BUFFER_API_KEY"]
IG_CHANNEL_ID = os.environ.get("BUFFER_INSTAGRAM_CHANNEL_ID", "")  # Instagram Reels
YT_CHANNEL_ID = os.environ.get("YOUTUBE_CHANNEL_ID", "")           # YouTube Shorts
TT_CHANNEL_ID = os.environ.get("TIKTOK_CHANNEL_ID", "")
YT_CATEGORY_ID = "24"                                              # 24 = Entertainment

VIDEO_DIR = Path("downloads")
STATE_FILE = Path("buffer_posted.json")
MAX_VIDEOS = 1

CLOUDINARY_FOLDER = "football"
# Videos older than this are deleted at the end of every run.
# Keep it at 2 so videos scheduled in Buffer are never deleted before they post.
KEEP_DAYS = 2

# "now"   = post immediately when the run happens
# "shift" = schedule the post +SHIFT_HOURS later every day (wraps after 24/SHIFT_HOURS days)
POST_MODE = "shift"
SHIFT_HOURS = 2
START_DATE = datetime(2026, 11, 11, tzinfo=timezone.utc)   # day 0 for "shift"

DEFAULT_CAPTION = "#horror #scarystories #survival #creepy #storytime"

cloudinary.config(
    cloud_name=os.environ["CLOUDINARY_CLOUD_NAME"],
    api_key=os.environ["CLOUDINARY_API_KEY"],
    api_secret=os.environ["CLOUDINARY_API_SECRET"],
    secure=True,
)


# ---------------- Helpers ----------------
def make_caption():
    """Use the caption file that make_video.py writes next to the video."""
    for txt in sorted(VIDEO_DIR.glob("*.txt")):
        text = txt.read_text(encoding="utf-8").strip()
        if text:
            return text
    return DEFAULT_CAPTION


def make_title():
    """YouTube title: the caption without hashtags, max 90 characters + #shorts."""
    text = make_caption().split("#")[0].strip()
    if not text:
        text = "Survival rules"
    return text[:90].rstrip() + " #shorts"


def due_time():
    now = datetime.now(timezone.utc)
    shift = ((now - START_DATE).days * SHIFT_HOURS) % 24
    due = now + timedelta(hours=shift, minutes=10)
    return due.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def buffer_request(query):
    data = json.dumps({"query": query}).encode()
    request = urllib.request.Request(
        "https://api.buffer.com",
        data=data,
        headers={
            "Authorization": f"Bearer {BUFFER_KEY}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Buffer HTTP {e.code}: {e.read().decode()[:500]}")


def create_post(video_url, channel_id, youtube=False, instagram=False):
    if POST_MODE == "shift":
        mode_lines = f"mode: customScheduled\n            dueAt: {json.dumps(due_time())}"
    else:
        mode_lines = "mode: shareNow"

    meta = ""
    if instagram:
        meta = "metadata: { instagram: { type: reel, shouldShareToFeed: true } }"
    if youtube:
        meta = (
            "metadata: { youtube: { "
            f"title: {json.dumps(make_title())} "
            f"categoryId: {json.dumps(YT_CATEGORY_ID)} "
            "} }"
        )

    query = f"""
    mutation CreatePost {{
        createPost(input: {{
            text: {json.dumps(make_caption())}
            channelId: {json.dumps(channel_id)}
            schedulingType: automatic
            {mode_lines}
            {meta}
            assets: [
                {{ video: {{ url: {json.dumps(video_url)} }} }}
            ]
        }}) {{
            ... on PostActionSuccess {{
                post {{ id dueAt }}
            }}
            ... on MutationError {{
                message
            }}
        }}
    }}
    """
    return buffer_request(query)


def cleanup_cloudinary():
    """Delete videos in the folder that are older than KEEP_DAYS. Never fails the run."""
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
        old_ids = []
        cursor = None
        while True:
            res = cloudinary.api.resources(
                resource_type="video",
                type="upload",
                prefix=CLOUDINARY_FOLDER + "/",
                max_results=500,
                next_cursor=cursor,
            )
            for item in res.get("resources", []):
                created = datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
                if created < cutoff:
                    old_ids.append(item["public_id"])
            cursor = res.get("next_cursor")
            if not cursor:
                break

        for i in range(0, len(old_ids), 100):
            cloudinary.api.delete_resources(
                old_ids[i:i + 100], resource_type="video", type="upload"
            )
        print(f"Cloudinary cleanup: deleted {len(old_ids)} old video(s).")
    except Exception as e:
        print("Cloudinary cleanup skipped:", str(e)[:200])


# ---------------- Main ----------------
if STATE_FILE.exists():
    posted = json.loads(STATE_FILE.read_text())
else:
    posted = []

videos = sorted(
    p for p in VIDEO_DIR.glob("*")
    if p.suffix.lower() in {".mp4", ".mov", ".webm"}
)

pending = []
for video in videos:
    digest = file_hash(video)
    if digest not in posted:
        pending.append((video, digest))

if not pending:
    print("No new videos to publish.")
    cleanup_cloudinary()
    sys.exit(0)

# (channel id, is_youtube, is_instagram, name) - no TikTok
targets = []
if IG_CHANNEL_ID:
    targets.append((IG_CHANNEL_ID, False, True, "Instagram"))
if YT_CHANNEL_ID:
    targets.append((YT_CHANNEL_ID, True, False, "YouTube"))
if TT_CHANNEL_ID:
    targets.append((TT_CHANNEL_ID, False, False, "TikTok"))

if not targets:
    sys.exit("No channel configured (BUFFER_INSTAGRAM_CHANNEL_ID / YOUTUBE_CHANNEL_ID).")

failed_all = False
for video, digest in pending[:MAX_VIDEOS]:
    print(f"Uploading {video.name} to Cloudinary...")
    upload = cloudinary.uploader.upload(
        str(video),
        resource_type="video",
        folder=CLOUDINARY_FOLDER,
    )
    video_url = upload["secure_url"]

    sent = 0
    for channel_id, is_yt, is_ig, name in targets:
        print(f"Sending video to Buffer ({name})...")
        try:
            result = create_post(video_url, channel_id, youtube=is_yt, instagram=is_ig)

            if result.get("errors"):
                raise RuntimeError(str(result["errors"]))

            post = result.get("data", {}).get("createPost", {})
            if not post.get("post"):
                raise RuntimeError(post.get("message", "Buffer did not confirm the post."))
        except RuntimeError as e:
            print(f"{name} skipped: {e}")   # one platform failing must not stop the other
            continue

        sent += 1
        print(f"Successfully sent to Buffer ({name})!")
        print("Post ID:", post["post"]["id"])
        print("Due at:", post["post"].get("dueAt"))

    if sent:
        posted.append(digest)
        STATE_FILE.write_text(json.dumps(posted, indent=2))
    else:
        failed_all = True

cleanup_cloudinary()
if failed_all:
    sys.exit("Video was not sent to any channel.")
print("Finished.")
