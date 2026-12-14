import sys
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from video_downloader import (
    MediaItem,
    ParsedMedia,
    TrackSelectionDialog,
    VideoDownloaderApp,
)


def main() -> None:
    app = VideoDownloaderApp()
    app.geometry("940x820+50+50")
    app.update_idletasks()
    app.update()
    media = ParsedMedia(
        source_url="https://example.com/playlist",
        title="夜行电台精选集",
        items=tuple(
            MediaItem(
                index=index,
                title=title,
                url=f"https://example.com/{index}",
                duration=duration,
                uploader=artist,
                album="夜行电台 Vol. 1",
                thumbnail=(
                    "https://i1.sndcdn.com/artworks-"
                    "7o2dry1PIcPjzZzT-T2fuNA-t500x500.jpg"
                ),
                track_number=index,
            )
            for index, (title, artist, duration) in enumerate(
                [
                    ("Midnight City", "M83", 244),
                    ("Space Song", "Beach House", 320),
                    ("Nightcall", "Kavinsky", 258),
                    ("Resonance", "HOME", 213),
                    ("Sunset Lover", "Petit Biscuit", 238),
                ],
                start=1,
            )
        ),
        is_playlist=True,
    )
    dialog = TrackSelectionDialog(app, media)
    dialog._select_visible()
    dialog.attributes("-topmost", True)
    dialog.lift()
    dialog.focus_force()
    dialog.update_idletasks()
    dialog.update()
    deadline = time.time() + 10
    while dialog.cover_photo is None and time.time() < deadline:
        dialog.update()
        time.sleep(0.1)
    print("cover_loaded=", dialog.cover_photo is not None)
    print("cover_error=", dialog.last_cover_error)
    time.sleep(0.3)
    dialog.update()

    frame = int(dialog.wm_frame(), 16)
    output = Path("work/selection-preview.png")
    output.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(window=frame).save(output)
    print(output.resolve())
    dialog._cancel()
    app.destroy()


if __name__ == "__main__":
    main()
