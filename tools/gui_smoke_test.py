import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from video_downloader import MODE_AUDIO, TrackSelectionDialog, VideoDownloaderApp


def main() -> int:
    output_dir = Path("work/gui-smoke").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    app = VideoDownloaderApp()
    app.withdraw()
    app.url_var.set("https://www.w3schools.com/html/mov_bbb.mp4")
    app.output_var.set(str(output_dir))
    app.mode_var.set(MODE_AUDIO)
    app.audio_quality_var.set("192 kbps")
    app.playlist_var.set(False)

    def choose_all() -> None:
        for child in app.winfo_children():
            if isinstance(child, TrackSelectionDialog):
                child._select_visible()
                child._confirm()
                return
        app.after(100, choose_all)

    app.after(200, choose_all)
    app.parse_link()

    terminal_states = {
        "下载完成",
        "部分完成",
        "下载失败",
        "下载已取消",
        "解析失败",
        "解析已取消",
    }
    deadline = time.time() + 60
    while time.time() < deadline:
        app.update()
        if app.status_var.get() in terminal_states:
            break
        time.sleep(0.05)

    app.update()
    files = [path for path in output_dir.iterdir() if path.is_file()]
    status = app.status_var.get()
    log = app.log_text.get("1.0", "end").strip()
    app.destroy()

    print(f"status={status}")
    print(f"files={[(path.name, path.stat().st_size) for path in files]}")
    print(f"log_tail={log[-700:]}")

    if status != "下载完成" or not any(path.suffix.lower() == ".mp3" for path in files):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
