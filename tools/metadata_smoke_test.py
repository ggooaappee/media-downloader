import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mutagen.id3 import ID3
from mutagen.mp3 import MP3

from video_downloader import (
    MODE_AUDIO,
    DownloadRequest,
    MediaItem,
    build_yt_dlp_command,
    finalize_audio_metadata,
    locate_ffmpeg,
    locate_node,
    locate_yt_dlp,
)


def main() -> int:
    output_dir = Path("work/metadata-smoke").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    item = MediaItem(
        index=1,
        title="Metadata Test",
        url="https://www.bilibili.com/video/BV1xx411c7mD",
        duration=3,
        uploader="Bilibili Creator",
        album=None,
        thumbnail=None,
        track_number=1,
    )
    request = DownloadRequest(
        items=(item,),
        output_dir=output_dir,
        mode=MODE_AUDIO,
        quality="最佳画质",
        audio_quality="192 kbps",
        subtitles=False,
        cookie_browser=None,
        album_title="Test Album",
    )
    command = build_yt_dlp_command(
        request,
        item,
        locate_yt_dlp(),
        locate_ffmpeg(),
        locate_node(),
    )
    insert_at = len(command) - 1
    command[insert_at:insert_at] = [
        "--download-sections",
        "*0-2",
        "--force-keyframes-at-cuts",
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    files = [line.split("|", 1)[1] for line in result.stdout.splitlines() if line.startswith("FILE|")]
    print("return_code", result.returncode)
    print("files", files)
    print("tail", (result.stdout + result.stderr)[-1200:])
    if result.returncode != 0 or not files:
        return 1

    path = Path(files[-1])
    metadata = finalize_audio_metadata(path, item, request.album_title)
    tags = ID3(path)
    audio = MP3(path)
    print("metadata", metadata)
    print("album", tags.get("TALB"))
    print("artist", tags.get("TPE1"))
    print("cover_frames", len(tags.getall("APIC")))
    print("bitrate", audio.info.bitrate)
    if not tags.getall("APIC") or not tags.get("TALB"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
