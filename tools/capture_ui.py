import sys
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from video_downloader import VideoDownloaderApp


def capture(width: int = 940, height: int = 820) -> None:
    app = VideoDownloaderApp()
    app.geometry(f"{width}x{height}+80+60")
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    app.focus_force()
    app.update_idletasks()
    app.update()
    time.sleep(0.4)
    app.update()

    frame = int(app.wm_frame(), 16)
    image = ImageGrab.grab(window=frame)
    output = Path("work/ui-preview.png")
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    print(output.resolve())
    app.destroy()


if __name__ == "__main__":
    requested_width = int(sys.argv[1]) if len(sys.argv) > 1 else 940
    requested_height = int(sys.argv[2]) if len(sys.argv) > 2 else 820
    capture(requested_width, requested_height)
