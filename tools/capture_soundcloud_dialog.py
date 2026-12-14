import sys
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from video_downloader import MODE_AUDIO, TrackSelectionDialog, VideoDownloaderApp


def main() -> int:
    app = VideoDownloaderApp()
    app.geometry("940x820+40+30")
    app.update_idletasks()
    app.update()
    app.url_var.set("https://soundcloud.com/ll-kannaly/sets/hard-techno")
    app.mode_var.set(MODE_AUDIO)
    app.audio_quality_var.set("320 kbps")
    app.playlist_var.set(True)
    app.output_var.set(str(Path("work/soundcloud-ui-test").resolve()))

    captured = {"done": False, "ok": False}

    def poll_dialog() -> None:
        if time.time() > deadline:
            captured["done"] = True
            return
        for child in app.winfo_children():
            if isinstance(child, TrackSelectionDialog):
                child.attributes("-topmost", True)
                child.lift()
                child.after(5500, lambda: finish(child))
                return
        app.after(400, poll_dialog)

    def finish(dialog: TrackSelectionDialog) -> None:
        dialog.update_idletasks()
        dialog.update()
        output = Path("work/soundcloud-dialog-preview.png")
        x = dialog.winfo_rootx()
        y = dialog.winfo_rooty()
        width = dialog.winfo_width()
        height = dialog.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + width, y + height)).save(output)
        print(output.resolve())
        print(
            "items=",
            len(dialog.media.items),
            "available=",
            sum(1 for item in dialog.media.items if item.available),
        )
        for item in dialog.media.items:
            print(
                item.index,
                item.available,
                ascii(item.title),
                bool(item.thumbnail),
                ascii(item.error),
            )
        captured["ok"] = True
        captured["done"] = True
        dialog._cancel()

    deadline = time.time() + 150
    app.after(400, poll_dialog)
    app.parse_link()
    while not captured["done"] and time.time() < deadline:
        app.update()
        time.sleep(0.05)
    app.destroy()
    return 0 if captured["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
