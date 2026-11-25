
import os
import sys
import cloudinary
import cloudinary.uploader
from pathlib import Path

DOWNLOAD_DIR = Path("downloads")

cloudinary.config(
    cloud_name=os.environ["CLOUDINARY_CLOUD_NAME"],
    api_key=os.environ["CLOUDINARY_API_KEY"],
    api_secret=os.environ["CLOUDINARY_API_SECRET"],
    secure=True
)


def main():
    videos = [
        file for file in DOWNLOAD_DIR.iterdir()
        if file.is_file()
    ] if DOWNLOAD_DIR.exists() else []

    if not videos:
        print("No videos found.")
        return 1

    successful = 0

    for video in videos:
        print(f"Uploading: {video.name}")

        try:
            result = cloudinary.uploader.upload(
                str(video),
                resource_type="video",
                folder="football-videos"
            )

            print("Upload successful!")
            print("Public URL:", result["secure_url"])
            successful += 1

        except Exception as e:
            print(f"Upload failed: {video.name}")
            print(str(e))

    print(f"\nUploaded {successful}/{len(videos)} videos.")

    return 0 if successful == len(videos) else 1


if __name__ == "__main__":
    sys.exit(main())
