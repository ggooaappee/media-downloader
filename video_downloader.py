from __future__ import annotations

import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_TITLE = "媒体下载面板"
APP_VERSION = "1.1.1"

COLORS = {
    "bg": "#F3F6F9",
    "surface": "#FFFFFF",
    "surface_alt": "#EEF2F7",
    "ink": "#172033",
    "muted": "#667085",
    "border": "#D9E1EA",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_soft": "#EAF0FF",
    "success": "#157F5B",
    "success_soft": "#E8F5EF",
    "danger": "#C2413B",
    "danger_soft": "#FCECEA",
}

FONT = "Microsoft YaHei UI"
MONO_FONT = "Cascadia Mono"

MODE_VIDEO = "视频"
MODE_AUDIO = "音频 MP3"

QUALITY_OPTIONS = {
    "最佳画质": "best",
    "1080P": "1080",
    "720P": "720",
    "480P": "480",
}

AUDIO_QUALITY_OPTIONS = {
    "320 kbps": "320K",
    "256 kbps": "256K",
    "192 kbps": "192K",
}

COOKIE_OPTIONS = {
    "不使用浏览器登录": None,
    "Microsoft Edge": "edge",
    "Google Chrome": "chrome",
    "Firefox": "firefox",
}

PROGRESS_TEMPLATE = (
    "download:PROGRESS|%(progress._percent_str)s|"
    "%(progress._speed_str)s|%(progress._eta_str)s"
)


@dataclass(frozen=True)
class MediaItem:
    index: int
    title: str
    url: str
    duration: int | None
    uploader: str
    album: str | None
    thumbnail: str | None
    track_number: int | None
    available: bool = True
    error: str | None = None

    @property
    def artist(self) -> str:
        return self.uploader or "未知歌手"


@dataclass(frozen=True)
class ParsedMedia:
    source_url: str
    title: str
    items: tuple[MediaItem, ...]
    is_playlist: bool


@dataclass(frozen=True)
class DownloadRequest:
    items: tuple[MediaItem, ...]
    output_dir: Path
    mode: str
    quality: str
    audio_quality: str
    subtitles: bool
    cookie_browser: str | None
    album_title: str | None


@dataclass(frozen=True)
class ProgressUpdate:
    percent: float
    speed: str
    eta: str


def resource_path(relative_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative_path


def settings_path() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return base / "VideoDownloaderPanel" / "settings.json"


def default_download_dir() -> Path:
    downloads = Path.home() / "Downloads"
    return downloads if downloads.exists() else Path.home()


def application_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def locate_yt_dlp() -> Path | None:
    bundled = application_dir() / "bin" / "yt-dlp.exe"
    if bundled.is_file():
        return bundled

    found = shutil.which("yt-dlp")
    if found:
        return Path(found)

    appdata = Path(os.environ.get("APPDATA", ""))
    candidates = list(appdata.glob(r"Python\Python*\Scripts\yt-dlp.exe"))
    candidates.extend(
        [
            Path(r"C:\Python314\Scripts\yt-dlp.exe"),
            Path.home() / "AppData" / "Roaming" / "Python" / "Python314" / "Scripts" / "yt-dlp.exe",
        ]
    )
    return next((path for path in candidates if path.is_file()), None)


def locate_ffmpeg() -> Path | None:
    bundled = application_dir() / "bin" / "ffmpeg.exe"
    if bundled.is_file():
        return bundled

    found = shutil.which("ffmpeg")
    if found:
        return Path(found)

    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        local / "Programs" / "ffmpeg" / "bin" / "ffmpeg.exe",
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
    ]
    return next((path for path in candidates if path.is_file()), None)


def locate_node() -> Path | None:
    bundled = application_dir() / "bin" / "node.exe"
    if bundled.is_file():
        return bundled

    found = shutil.which("node")
    return Path(found) if found else None


def tool_environment(node: Path | None) -> dict[str, str]:
    environment = os.environ.copy()
    if node:
        environment["PATH"] = (
            str(node.parent) + os.pathsep + environment.get("PATH", "")
        )
    return environment


def video_format_expression(quality_key: str) -> str:
    if quality_key == "best":
        return "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b/best"

    height = int(quality_key)
    return (
        f"bv*[height<={height}][ext=mp4]+ba[ext=m4a]/"
        f"b[height<={height}][ext=mp4]/"
        f"bv*[height<={height}]+ba/b[height<={height}]/best"
    )


def build_parse_command(
    url: str,
    yt_dlp: Path,
    *,
    cookie_browser: str | None = None,
    parse_playlist: bool = True,
    node: Path | None = None,
    flat_playlist: bool = True,
) -> list[str]:
    command = [
        str(yt_dlp),
        "--dump-single-json",
        "--skip-download",
        "--ignore-errors",
        "--no-warnings",
        "--no-colors",
        "--encoding",
        "utf-8",
        "--yes-playlist" if parse_playlist else "--no-playlist",
    ]
    if flat_playlist:
        command.append("--flat-playlist")
    if node:
        command.extend(["--js-runtimes", "node"])
    if cookie_browser:
        command.extend(["--cookies-from-browser", cookie_browser])
    command.append(url)
    return command


def _entry_thumbnail(entry: dict[str, Any]) -> str | None:
    thumbnail = entry.get("thumbnail")
    if isinstance(thumbnail, str) and thumbnail:
        return thumbnail

    thumbnails = entry.get("thumbnails")
    if not isinstance(thumbnails, list):
        return None
    valid = [
        item
        for item in thumbnails
        if isinstance(item, dict) and isinstance(item.get("url"), str)
    ]
    if not valid:
        return None
    valid.sort(key=lambda item: int(item.get("width") or 0))
    return valid[-1]["url"]


def parse_media_json(
    raw_json: str,
    source_url: str,
    *,
    fallback_entries: list[dict[str, Any]] | None = None,
    failure_messages: dict[str, str] | None = None,
) -> ParsedMedia:
    data = json.loads(raw_json.lstrip("\ufeff"))
    entries = data.get("entries")
    is_playlist = data.get("_type") == "playlist" or isinstance(entries, list)
    entry_list = list(entries) if isinstance(entries, list) else [data]

    if fallback_entries is not None:
        fallback_entries = list(fallback_entries)
        merged_entries: list[dict[str, Any]] = []
        for index in range(max(len(entry_list), len(fallback_entries))):
            base = (
                fallback_entries[index]
                if index < len(fallback_entries)
                and isinstance(fallback_entries[index], dict)
                else {}
            )
            full_entry = entry_list[index] if index < len(entry_list) else None
            if isinstance(full_entry, dict):
                merged = dict(base)
                merged.update(
                    {
                        key: value
                        for key, value in full_entry.items()
                        if value not in (None, "", [], {})
                    }
                )
                merged["_available"] = True
            else:
                merged = dict(base)
                item_id = str(base.get("id") or "")
                merged["_available"] = False
                merged["_error"] = (
                    failure_messages or {}
                ).get(item_id, "来源未返回可播放格式")
            merged_entries.append(merged)
        entry_list = merged_entries

    items: list[MediaItem] = []
    for fallback_index, entry in enumerate(entry_list, start=1):
        if not isinstance(entry, dict):
            continue

        item_url = entry.get("webpage_url") or entry.get("url")
        if not item_url and entry.get("id"):
            extractor = str(entry.get("extractor_key") or "")
            if "youtube" in extractor.lower():
                item_url = f"https://www.youtube.com/watch?v={entry['id']}"
        if not isinstance(item_url, str) or not item_url:
            continue

        playlist_index = entry.get("playlist_index")
        try:
            index = int(playlist_index or fallback_index)
        except (TypeError, ValueError):
            index = fallback_index

        uploader = next(
            (
                str(entry.get(field))
                for field in ("artist", "creator", "uploader", "channel", "album_artist")
                if entry.get(field)
            ),
            "",
        )
        album = entry.get("album")
        track_number = entry.get("track_number") or entry.get("playlist_index")
        try:
            track_number = int(track_number) if track_number is not None else None
        except (TypeError, ValueError):
            track_number = None

        duration = entry.get("duration")
        try:
            duration = int(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration = None

        items.append(
            MediaItem(
                index=index,
                title=str(entry.get("title") or entry.get("id") or "未命名曲目"),
                url=item_url,
                duration=duration,
                uploader=uploader,
                album=str(album) if album else None,
                thumbnail=_entry_thumbnail(entry),
                track_number=track_number,
                available=bool(entry.get("_available", True)),
                error=str(entry["_error"]) if entry.get("_error") else None,
            )
        )

    title = str(data.get("title") or data.get("playlist_title") or "解析结果")
    return ParsedMedia(
        source_url=source_url,
        title=title,
        items=tuple(items),
        is_playlist=is_playlist,
    )


def format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "--:--"
    hours, remainder = divmod(max(0, seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_failure_messages(stderr: str) -> dict[str, str]:
    messages: dict[str, str] = {}
    for item_id, message in re.findall(
        r"ERROR:\s+\[[^\]]+\]\s+([^:\s]+):\s+(.+)",
        stderr,
    ):
        clean = message.strip()
        lowered = clean.lower()
        if "drm protected" in lowered:
            clean = "DRM 保护，无法下载"
        elif "not available" in lowered or "unavailable" in lowered:
            clean = "歌曲不可用"
        elif "private" in lowered:
            clean = "私密歌曲，无法访问"
        messages[item_id] = clean
    return messages


def _needs_full_playlist_metadata(raw_json: str) -> bool:
    data = json.loads(raw_json.lstrip("\ufeff"))
    entries = data.get("entries")
    if not isinstance(entries, list):
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            return True
        item_url = str(entry.get("url") or "")
        if not entry.get("title") or "api-v2.soundcloud.com/tracks/" in item_url:
            return True
    return False


def fetch_soundcloud_oembed(track_url: str) -> dict[str, Any] | None:
    parsed = urllib.parse.urlparse(track_url)
    if not parsed.netloc.lower().endswith("soundcloud.com"):
        return None
    query = urllib.parse.urlencode(
        {"format": "json", "url": track_url}
    )
    request = urllib.request.Request(
        f"https://soundcloud.com/oembed?{query}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def enrich_soundcloud_items(
    media: ParsedMedia,
) -> ParsedMedia:
    if "soundcloud.com" not in media.source_url.lower():
        return media

    def preview_url(url: str | None) -> str | None:
        if not url:
            return None
        return re.sub(
            r"-(?:original|t\d+x\d+)\.(jpg|jpeg|png|webp)(\?.*)?$",
            r"-t500x500.\1\2",
            url,
            flags=re.IGNORECASE,
        )

    enriched: list[MediaItem] = []
    for item in media.items:
        needs_title = not item.title or item.title.isdigit()
        if not needs_title and item.thumbnail:
            enriched.append(replace(item, thumbnail=preview_url(item.thumbnail)))
            continue

        data = fetch_soundcloud_oembed(item.url) or {}
        title = str(data.get("title") or item.title)
        uploader = str(data.get("author_name") or item.uploader)
        if uploader and title.endswith(f" by {uploader}"):
            title = title[: -(len(uploader) + 4)]
        enriched.append(
            replace(
                item,
                title=title,
                uploader=uploader or item.uploader,
                thumbnail=preview_url(
                    str(data.get("thumbnail_url") or item.thumbnail or "")
                ),
            )
        )

    return replace(media, items=tuple(enriched))


def build_yt_dlp_command(
    request: DownloadRequest,
    item: MediaItem,
    yt_dlp: Path,
    ffmpeg: Path,
    node: Path | None = None,
) -> list[str]:
    command = [
        str(yt_dlp),
        "--newline",
        "--no-colors",
        "--encoding",
        "utf-8",
        "--concurrent-fragments",
        "4",
        "--ffmpeg-location",
        str(ffmpeg.parent),
        "--windows-filenames",
        "--no-overwrites",
        "--paths",
        str(request.output_dir),
        "--output",
        "%(title).180B [%(id)s].%(ext)s",
        "--progress-template",
        PROGRESS_TEMPLATE,
        "--print",
        "after_move:FILE|%(filepath)s",
        "--no-playlist",
        "--embed-metadata",
        "--embed-thumbnail",
        "--convert-thumbnails",
        "jpg",
    ]

    if node:
        command.extend(["--js-runtimes", "node"])

    if request.cookie_browser:
        command.extend(["--cookies-from-browser", request.cookie_browser])

    if request.mode == MODE_AUDIO:
        command.extend(
            [
                "-x",
                "--audio-format",
                "mp3",
                "--audio-quality",
                AUDIO_QUALITY_OPTIONS[request.audio_quality],
            ]
        )
    else:
        command.extend(
            [
                "-f",
                video_format_expression(QUALITY_OPTIONS[request.quality]),
                "--merge-output-format",
                "mp4",
            ]
        )

    if request.subtitles:
        command.extend(
            [
                "--write-subs",
                "--sub-langs",
                "zh.*,en.*",
                "--embed-subs",
            ]
        )

    command.append(item.url)
    return command


def parse_progress_line(line: str) -> ProgressUpdate | None:
    if not line.startswith("PROGRESS|"):
        return None

    parts = line.split("|", 3)
    if len(parts) != 4:
        return None

    match = re.search(r"(\d+(?:\.\d+)?)", parts[1])
    if not match:
        return None

    percent = min(100.0, max(0.0, float(match.group(1))))
    speed = parts[2].strip() or "--"
    eta = parts[3].strip() or "--"
    return ProgressUpdate(percent=percent, speed=speed, eta=eta)


def finalize_audio_metadata(
    file_path: Path,
    item: MediaItem,
    album_title: str | None,
) -> dict[str, Any]:
    if file_path.suffix.lower() != ".mp3" or not file_path.exists():
        return {"updated": False, "cover": False}

    from mutagen.id3 import ID3, TALB, TIT2, TPE1, TPE2, TRCK, error as ID3Error

    try:
        try:
            tags = ID3(file_path)
        except ID3Error:
            tags = ID3()

        if not tags.get("TIT2"):
            tags.add(TIT2(encoding=3, text=item.title))

        artist = tags.get("TPE1")
        if not artist and item.artist:
            artist = TPE1(encoding=3, text=item.artist)
            tags.add(artist)
        if artist and not tags.get("TPE2"):
            tags.add(TPE2(encoding=3, text=list(artist.text)))

        if not tags.get("TALB"):
            album = item.album or album_title
            if album:
                tags.add(TALB(encoding=3, text=album))

        if not tags.get("TRCK"):
            track_number = item.track_number or item.index
            tags.add(TRCK(encoding=3, text=str(track_number)))

        tags.save(file_path, v2_version=3)
        return {
            "updated": True,
            "album": str(tags.get("TALB") or ""),
            "cover": bool(tags.getall("APIC")),
        }
    except Exception as exc:
        return {"updated": False, "cover": False, "error": str(exc)}


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self, values: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(values, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass


class FlatButton(tk.Button):
    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Any,
        *,
        accent: bool = False,
        danger: bool = False,
        compact: bool = False,
    ):
        if accent:
            background = COLORS["accent"]
            foreground = "#FFFFFF"
            hover = COLORS["accent_hover"]
            active = COLORS["accent_hover"]
        elif danger:
            background = COLORS["danger_soft"]
            foreground = COLORS["danger"]
            hover = "#F8DAD7"
            active = "#F8DAD7"
        else:
            background = COLORS["surface_alt"]
            foreground = COLORS["ink"]
            hover = "#E3E9F1"
            active = "#E3E9F1"

        super().__init__(
            parent,
            text=text,
            command=command,
            background=background,
            foreground=foreground,
            activebackground=active,
            activeforeground=foreground,
            disabledforeground="#98A2B3",
            font=(FONT, 9 if compact else 10, "bold"),
            relief="flat",
            borderwidth=0,
            cursor="hand2",
            padx=14 if compact else 22,
            pady=7 if compact else 11,
        )
        self._normal_bg = background
        self._hover_bg = hover
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, _event: tk.Event) -> None:
        if str(self["state"]) != "disabled":
            self.configure(background=self._hover_bg)

    def _on_leave(self, _event: tk.Event) -> None:
        if str(self["state"]) != "disabled":
            self.configure(background=self._normal_bg)


class SegmentedControl(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        values: tuple[str, str],
        variable: tk.StringVar,
        command: Any = None,
    ):
        super().__init__(
            parent,
            background=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        self.variable = variable
        self.command = command
        self.buttons: dict[str, tk.Button] = {}

        for index, value in enumerate(values):
            button = tk.Button(
                self,
                text=value,
                command=lambda selected=value: self.select(selected),
                font=(FONT, 9, "bold"),
                relief="flat",
                borderwidth=0,
                cursor="hand2",
                padx=13,
                pady=7,
            )
            button.grid(row=0, column=index, sticky="ew", padx=(3 if index == 0 else 0, 3))
            self.columnconfigure(index, weight=1)
            self.buttons[value] = button

        variable.trace_add("write", lambda *_args: self._render())
        self._render()

    def select(self, value: str) -> None:
        self.variable.set(value)
        if self.command:
            self.command()

    def _render(self) -> None:
        selected = self.variable.get()
        for value, button in self.buttons.items():
            if value == selected:
                button.configure(
                    background=COLORS["accent"],
                    foreground="#FFFFFF",
                    activebackground=COLORS["accent_hover"],
                    activeforeground="#FFFFFF",
                )
            else:
                button.configure(
                    background=COLORS["surface_alt"],
                    foreground=COLORS["muted"],
                    activebackground="#E3E9F1",
                    activeforeground=COLORS["ink"],
                )


class TrackSelectionDialog(tk.Toplevel):
    def __init__(self, parent: "VideoDownloaderApp", media: ParsedMedia):
        super().__init__(parent)
        self.media = media
        self.result: tuple[MediaItem, ...] | None = None
        self.selected_items: set[MediaItem] = set()
        self.items_by_iid: dict[str, MediaItem] = {}
        self.preview_item: MediaItem | None = None
        self.cover_photo: Any = None
        self.cover_token = 0
        self.cover_cache: dict[str, Any] = {}
        self.cover_queue: queue.Queue[tuple[int, Any, str | None]] = queue.Queue()
        self.last_cover_error: str | None = None

        self.title("选择要下载的曲目")
        self.geometry("1140x680")
        self.minsize(900, 580)
        self.configure(background=COLORS["bg"])
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        icon = resource_path("assets/app_icon.ico")
        if icon.exists():
            try:
                self.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

        self.search_var = tk.StringVar()
        self.selection_var = tk.StringVar()

        container = tk.Frame(
            self,
            background=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=24,
            pady=20,
        )
        container.pack(fill="both", expand=True, padx=28, pady=26)
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(3, weight=1)

        tk.Label(
            container,
            text=media.title,
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(FONT, 16, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew")
        tk.Label(
            container,
            text=(
                f"共 {len(media.items)} 首，"
                f"可下载 {sum(1 for item in media.items if item.available)} 首，"
                "点击曲目查看封面并切换选择"
            ),
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT, 9),
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", pady=(4, 14))

        toolbar = tk.Frame(container, background=COLORS["surface"])
        toolbar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        toolbar.grid_columnconfigure(0, weight=1)

        search_entry = tk.Entry(
            toolbar,
            textvariable=self.search_var,
            background="#FBFCFE",
            foreground=COLORS["ink"],
            insertbackground=COLORS["ink"],
            font=(FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
        )
        search_entry.grid(row=0, column=0, sticky="ew", ipady=8)
        self.search_var.trace_add("write", lambda *_args: self._populate())

        FlatButton(
            toolbar,
            "全选当前",
            self._select_visible,
            compact=True,
        ).grid(row=0, column=1, padx=(9, 0))
        FlatButton(
            toolbar,
            "清空当前",
            self._clear_visible,
            compact=True,
        ).grid(row=0, column=2, padx=(7, 0))

        content = tk.Frame(container, background=COLORS["surface"])
        content.grid(row=3, column=0, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_columnconfigure(1, minsize=218)
        content.grid_rowconfigure(0, weight=1)

        tree_frame = tk.Frame(content, background=COLORS["surface"])
        tree_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        tree_frame.grid_columnconfigure(0, weight=1)
        tree_frame.grid_rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            tree_frame,
            columns=("pick", "index", "title", "duration", "artist", "status"),
            show="headings",
            selectmode="none",
            style="Track.Treeview",
        )
        headings = {
            "pick": "选择",
            "index": "序号",
            "title": "歌曲 / 视频",
            "duration": "时长",
            "artist": "歌手 / 作者",
            "status": "状态",
        }
        for column, heading in headings.items():
            self.tree.heading(column, text=heading)

        self.tree.column("pick", width=48, minwidth=48, anchor="center", stretch=False)
        self.tree.column("index", width=48, minwidth=48, anchor="center", stretch=False)
        self.tree.column("title", width=300, minwidth=190, anchor="w")
        self.tree.column(
            "duration", width=68, minwidth=68, anchor="center", stretch=False
        )
        self.tree.column("artist", width=138, minwidth=100, anchor="w")
        self.tree.column("status", width=112, minwidth=96, anchor="center", stretch=False)
        self.tree.tag_configure("unavailable", foreground=COLORS["danger"])
        self.tree.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.tree.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<Control-a>", lambda _event: self._select_visible())
        self.tree.bind("<Escape>", lambda _event: self._cancel())

        preview = tk.Frame(
            content,
            background="#F8FAFC",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=14,
            pady=14,
        )
        preview.grid(row=0, column=1, sticky="ns")

        tk.Label(
            preview,
            text="封面预览",
            background="#F8FAFC",
            foreground=COLORS["muted"],
            font=(FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x")

        cover_holder = tk.Frame(
            preview,
            width=190,
            height=190,
            background=COLORS["surface_alt"],
        )
        cover_holder.pack(fill="x", pady=(10, 13))
        cover_holder.pack_propagate(False)
        self.cover_label = tk.Label(
            cover_holder,
            text="选择曲目查看封面",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(FONT, 9),
        )
        self.cover_label.pack(fill="both", expand=True)

        self.preview_title_var = tk.StringVar(value="")
        self.preview_artist_var = tk.StringVar(value="")
        self.preview_album_var = tk.StringVar(value="")
        self.preview_status_var = tk.StringVar(value="")

        tk.Label(
            preview,
            textvariable=self.preview_title_var,
            background="#F8FAFC",
            foreground=COLORS["ink"],
            font=(FONT, 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=190,
        ).pack(fill="x")
        tk.Label(
            preview,
            textvariable=self.preview_artist_var,
            background="#F8FAFC",
            foreground=COLORS["muted"],
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=190,
        ).pack(fill="x", pady=(8, 0))
        tk.Label(
            preview,
            textvariable=self.preview_album_var,
            background="#F8FAFC",
            foreground=COLORS["muted"],
            font=(FONT, 9),
            anchor="w",
            justify="left",
            wraplength=190,
        ).pack(fill="x", pady=(4, 0))
        self.preview_status_label = tk.Label(
            preview,
            textvariable=self.preview_status_var,
            background="#F8FAFC",
            foreground=COLORS["success"],
            font=(FONT, 9, "bold"),
            anchor="w",
            justify="left",
            wraplength=190,
        )
        self.preview_status_label.pack(fill="x", pady=(12, 0))

        footer = tk.Frame(container, background=COLORS["surface"])
        footer.grid(row=4, column=0, sticky="ew", pady=(16, 0))
        footer.grid_columnconfigure(0, weight=1)

        tk.Label(
            footer,
            textvariable=self.selection_var,
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT, 9, "bold"),
        ).grid(row=0, column=0, sticky="w")

        FlatButton(
            footer,
            "取消",
            self._cancel,
            compact=True,
        ).grid(row=0, column=1, padx=(9, 0))
        FlatButton(
            footer,
            "下载所选",
            self._confirm,
            accent=True,
        ).grid(row=0, column=2, padx=(9, 0))

        self._populate()
        self.bind("<Escape>", lambda _event: self._cancel())
        self.after(30, self._center)
        self.after(80, search_entry.focus_set)
        self.after(80, self._poll_cover_queue)

    def _center(self) -> None:
        self.update_idletasks()
        parent = self.master
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(
            0, (parent.winfo_height() - self.winfo_height()) // 2
        )
        self.geometry(f"+{x}+{y}")

    def _visible_items(self) -> list[MediaItem]:
        query = self.search_var.get().strip().casefold()
        if not query:
            return list(self.media.items)
        return [
            item
            for item in self.media.items
            if query
            in (
                f"{item.title} {item.artist} {item.album or ''} "
                f"{item.error or ''}"
            ).casefold()
        ]

    def _populate(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.items_by_iid.clear()
        visible_items = self._visible_items()
        for sequence, item in enumerate(visible_items):
            iid = f"item-{sequence}"
            self.items_by_iid[iid] = item
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    "✓" if item in self.selected_items else "",
                    item.index,
                    item.title,
                    format_duration(item.duration),
                    item.artist,
                    "可下载" if item.available else (item.error or "不可下载"),
                ),
                tags=() if item.available else ("unavailable",),
            )
        if visible_items and self.preview_item not in visible_items:
            self.preview_item = visible_items[0]
        if self.preview_item:
            self._show_item_details(self.preview_item)
        self._update_selection_label()

    def _on_tree_click(self, event: tk.Event) -> None:
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return
        item = self.items_by_iid.get(row_id)
        if not item:
            return
        self.preview_item = item
        self._show_item_details(item)
        if not item.available:
            self.bell()
            return
        if item in self.selected_items:
            self.selected_items.remove(item)
            marker = ""
        else:
            self.selected_items.add(item)
            marker = "✓"
        self.tree.set(row_id, "pick", marker)
        self._update_selection_label()

    def _select_visible(self) -> None:
        self.selected_items.update(
            item for item in self._visible_items() if item.available
        )
        self._populate()

    def _clear_visible(self) -> None:
        self.selected_items.difference_update(self._visible_items())
        self._populate()

    def _update_selection_label(self) -> None:
        blocked = sum(1 for item in self.media.items if not item.available)
        suffix = f"，{blocked} 首不可下载" if blocked else ""
        self.selection_var.set(
            f"已选择 {len(self.selected_items)} / {len(self.media.items)} 首{suffix}"
        )

    def _show_item_details(self, item: MediaItem) -> None:
        self.preview_title_var.set(item.title)
        self.preview_artist_var.set(f"歌手 / 作者：{item.artist}")
        self.preview_album_var.set(f"专辑：{item.album or '来源未提供'}")
        if item.available:
            self.preview_status_var.set("可下载")
            self.preview_status_label.configure(foreground=COLORS["success"])
        else:
            self.preview_status_var.set(item.error or "不可下载")
            self.preview_status_label.configure(foreground=COLORS["danger"])

        self.cover_token += 1
        token = self.cover_token
        if not item.thumbnail:
            self.cover_photo = None
            self.cover_label.configure(image="", text="来源没有封面")
            return
        if item.thumbnail in self.cover_cache:
            self._apply_cover(token, self.cover_cache[item.thumbnail], None)
            return

        self.cover_photo = None
        self.cover_label.configure(image="", text="正在加载封面...")
        threading.Thread(
            target=self._load_cover,
            args=(item.thumbnail, token),
            daemon=True,
        ).start()

    def _load_cover(self, url: str, token: int) -> None:
        try:
            from PIL import Image

            request = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                image = Image.open(io.BytesIO(response.read())).convert("RGBA")
            image.thumbnail((186, 186))
            self.cover_cache[url] = image
            self.cover_queue.put((token, image, None))
        except Exception as exc:
            self.cover_queue.put((token, None, str(exc)))

    def _poll_cover_queue(self) -> None:
        try:
            while True:
                token, image, error = self.cover_queue.get_nowait()
                self._apply_cover(token, image, error)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(80, self._poll_cover_queue)

    def _apply_cover(
        self,
        token: int,
        image: Any,
        error: str | None,
    ) -> None:
        if token != self.cover_token or not self.winfo_exists():
            return
        if image is None:
            self.last_cover_error = error
            self.cover_photo = None
            self.cover_label.configure(image="", text="封面加载失败")
            return
        from PIL import ImageTk

        self.cover_photo = ImageTk.PhotoImage(image, master=self)
        self.cover_label.configure(image=self.cover_photo, text="")

    def _confirm(self) -> None:
        if not self.selected_items:
            messagebox.showwarning(
                "尚未选择",
                "请至少选择一首歌曲或一个视频。",
                parent=self,
            )
            return
        self.result = tuple(
            item for item in self.media.items if item in self.selected_items
        )
        self.grab_release()
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class VideoDownloaderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("940x820")
        self.minsize(800, 760)
        self.configure(background=COLORS["bg"])

        icon = resource_path("assets/app_icon.ico")
        if icon.exists():
            try:
                self.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

        self.settings_store = SettingsStore(settings_path())
        settings = self.settings_store.load()

        self.url_var = tk.StringVar()
        self.output_var = tk.StringVar(
            value=settings.get("output_dir", str(default_download_dir()))
        )
        self.mode_var = tk.StringVar(value=settings.get("mode", MODE_AUDIO))
        self.quality_var = tk.StringVar(
            value=settings.get("quality", "最佳画质")
        )
        self.audio_quality_var = tk.StringVar(
            value=settings.get("audio_quality", "320 kbps")
        )
        self.cookie_var = tk.StringVar(
            value=settings.get("cookie", "不使用浏览器登录")
        )
        self.playlist_var = tk.BooleanVar(
            value=settings.get("parse_playlist", True)
        )
        self.subtitles_var = tk.BooleanVar(value=settings.get("subtitles", False))
        self.status_var = tk.StringVar(value="准备就绪")
        self.percent_var = tk.StringVar(value="0%")
        self.detail_var = tk.StringVar(value="速度 --   剩余 --")

        self.event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        self.worker_thread: threading.Thread | None = None
        self.cancel_requested = False
        self.is_busy = False
        self.current_track_position = 0
        self.current_track_total = 0
        self._last_output_dir = Path(self.output_var.get())

        self._configure_styles()
        self._build_ui()
        self._apply_mode_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll_events)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "App.TCombobox",
            fieldbackground=COLORS["surface"],
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            arrowsize=14,
            padding=7,
            font=(FONT, 9),
        )
        style.map(
            "App.TCombobox",
            fieldbackground=[("readonly", COLORS["surface"])],
            foreground=[("readonly", COLORS["ink"])],
            selectbackground=[("readonly", COLORS["surface"])],
            selectforeground=[("readonly", COLORS["ink"])],
        )
        style.configure(
            "App.TCheckbutton",
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(FONT, 9),
            focuscolor=COLORS["surface"],
        )
        style.map(
            "App.TCheckbutton",
            background=[("active", COLORS["surface"])],
            foreground=[("disabled", "#98A2B3")],
        )
        style.configure(
            "Download.Horizontal.TProgressbar",
            troughcolor="#E8EDF3",
            background=COLORS["accent"],
            bordercolor="#E8EDF3",
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            thickness=10,
        )
        style.configure(
            "Track.Treeview",
            background=COLORS["surface"],
            fieldbackground=COLORS["surface"],
            foreground=COLORS["ink"],
            rowheight=30,
            font=(FONT, 9),
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
        )
        style.configure(
            "Track.Treeview.Heading",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(FONT, 9, "bold"),
            relief="flat",
            padding=(7, 8),
        )
        style.map(
            "Track.Treeview",
            background=[("selected", COLORS["accent_soft"])],
            foreground=[("selected", COLORS["ink"])],
        )

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = tk.Frame(self, background=COLORS["bg"], padx=38, pady=16)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        brand = tk.Label(
            header,
            text="YT-DLP",
            background=COLORS["bg"],
            foreground=COLORS["accent"],
            font=(FONT, 9, "bold"),
        )
        brand.grid(row=0, column=0, sticky="w")

        self.environment_pill = tk.Label(
            header,
            text="环境就绪",
            background=COLORS["success_soft"],
            foreground=COLORS["success"],
            font=(FONT, 9, "bold"),
            padx=12,
            pady=5,
        )
        self.environment_pill.grid(row=0, column=1, sticky="e")

        title = tk.Label(
            header,
            text=APP_TITLE,
            background=COLORS["bg"],
            foreground=COLORS["ink"],
            font=(FONT, 22, "bold"),
        )
        title.grid(row=1, column=0, columnspan=2, sticky="w", pady=(7, 0))

        panel = tk.Frame(
            self,
            background=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=28,
            pady=24,
        )
        panel.grid(row=1, column=0, sticky="nsew", padx=38, pady=(0, 18))
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(10, weight=1)

        self._section_label(panel, "下载链接").grid(row=0, column=0, sticky="w")

        url_row = tk.Frame(panel, background=COLORS["surface"])
        url_row.grid(row=1, column=0, sticky="ew", pady=(7, 19))
        url_row.grid_columnconfigure(0, weight=1)

        self.url_entry = tk.Entry(
            url_row,
            textvariable=self.url_var,
            background="#FBFCFE",
            foreground=COLORS["ink"],
            insertbackground=COLORS["ink"],
            font=(FONT, 10),
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
        )
        self.url_entry.grid(row=0, column=0, sticky="ew", ipady=11)
        self.url_entry.bind("<Return>", lambda _event: self.parse_link())

        paste_button = FlatButton(
            url_row, "粘贴", self.paste_url, compact=True
        )
        paste_button.grid(row=0, column=1, padx=(9, 0))

        settings_row = tk.Frame(panel, background=COLORS["surface"])
        settings_row.grid(row=2, column=0, sticky="ew", pady=(0, 17))
        settings_row.grid_columnconfigure(0, weight=3)
        settings_row.grid_columnconfigure(1, weight=2)
        settings_row.grid_columnconfigure(2, weight=3)

        mode_group = tk.Frame(settings_row, background=COLORS["surface"])
        mode_group.grid(row=0, column=0, sticky="w", padx=(0, 16))
        self._section_label(mode_group, "下载类型").grid(row=0, column=0, sticky="w")
        SegmentedControl(
            mode_group,
            (MODE_VIDEO, MODE_AUDIO),
            self.mode_var,
            command=self._apply_mode_state,
        ).grid(row=1, column=0, sticky="w", pady=(7, 0))

        quality_group = tk.Frame(settings_row, background=COLORS["surface"])
        quality_group.grid(row=0, column=1, sticky="ew", padx=(0, 16))
        quality_group.grid_columnconfigure(0, weight=1)
        self.quality_label = self._section_label(quality_group, "画质")
        self.quality_label.grid(row=0, column=0, sticky="w")
        self.quality_combo = ttk.Combobox(
            quality_group,
            textvariable=self.quality_var,
            values=list(QUALITY_OPTIONS),
            state="readonly",
            style="App.TCombobox",
            width=12,
        )
        self.quality_combo.grid(row=1, column=0, sticky="ew", pady=(7, 0))

        cookie_group = tk.Frame(settings_row, background=COLORS["surface"])
        cookie_group.grid(row=0, column=2, sticky="ew")
        cookie_group.grid_columnconfigure(0, weight=1)
        self._section_label(cookie_group, "登录信息").grid(
            row=0, column=0, sticky="w"
        )
        self.cookie_combo = ttk.Combobox(
            cookie_group,
            textvariable=self.cookie_var,
            values=list(COOKIE_OPTIONS),
            state="readonly",
            style="App.TCombobox",
            width=18,
        )
        self.cookie_combo.grid(row=1, column=0, sticky="ew", pady=(7, 0))

        options_row = tk.Frame(panel, background=COLORS["surface"])
        options_row.grid(row=3, column=0, sticky="ew", pady=(0, 17))
        self.playlist_check = ttk.Checkbutton(
            options_row,
            text="解析整个播放列表",
            variable=self.playlist_var,
            style="App.TCheckbutton",
        )
        self.playlist_check.grid(row=0, column=0, sticky="w")
        self.subtitle_check = ttk.Checkbutton(
            options_row,
            text="下载可用字幕",
            variable=self.subtitles_var,
            style="App.TCheckbutton",
        )
        self.subtitle_check.grid(row=0, column=1, sticky="w", padx=(24, 0))

        self._section_label(panel, "保存位置").grid(row=4, column=0, sticky="w")

        output_row = tk.Frame(panel, background=COLORS["surface"])
        output_row.grid(row=5, column=0, sticky="ew", pady=(7, 19))
        output_row.grid_columnconfigure(0, weight=1)

        output_entry = tk.Entry(
            output_row,
            textvariable=self.output_var,
            background="#FBFCFE",
            foreground=COLORS["ink"],
            insertbackground=COLORS["ink"],
            font=(FONT, 9),
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
        )
        output_entry.grid(row=0, column=0, sticky="ew", ipady=10)

        folder_button = FlatButton(
            output_row, "选择文件夹", self.choose_folder, compact=True
        )
        folder_button.grid(row=0, column=1, padx=(9, 0))

        separator = tk.Frame(panel, background=COLORS["border"], height=1)
        separator.grid(row=6, column=0, sticky="ew", pady=(0, 18))

        progress_header = tk.Frame(panel, background=COLORS["surface"])
        progress_header.grid(row=7, column=0, sticky="ew", pady=(0, 7))
        progress_header.grid_columnconfigure(0, weight=1)

        tk.Label(
            progress_header,
            textvariable=self.status_var,
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(FONT, 10, "bold"),
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            progress_header,
            textvariable=self.percent_var,
            background=COLORS["surface"],
            foreground=COLORS["accent"],
            font=(FONT, 10, "bold"),
        ).grid(row=0, column=1, sticky="e")

        self.progress_bar = ttk.Progressbar(
            panel,
            mode="determinate",
            maximum=100,
            style="Download.Horizontal.TProgressbar",
        )
        self.progress_bar.grid(row=8, column=0, sticky="ew")

        detail_row = tk.Frame(panel, background=COLORS["surface"])
        detail_row.grid(row=9, column=0, sticky="ew", pady=(7, 12))
        tk.Label(
            detail_row,
            textvariable=self.detail_var,
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT, 9),
        ).pack(side="left")

        log_frame = tk.Frame(
            panel,
            background="#111827",
            highlightthickness=1,
            highlightbackground="#1F2937",
        )
        log_frame.grid(row=10, column=0, sticky="nsew")
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            log_frame,
            height=7,
            wrap="word",
            state="disabled",
            background="#111827",
            foreground="#D1D5DB",
            insertbackground="#FFFFFF",
            selectbackground="#334155",
            font=(MONO_FONT, 8),
            relief="flat",
            borderwidth=0,
            padx=12,
            pady=9,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            log_frame, orient="vertical", command=self.log_text.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)

        actions = tk.Frame(panel, background=COLORS["surface"])
        actions.grid(row=11, column=0, sticky="ew", pady=(18, 0))
        actions.grid_columnconfigure(0, weight=1)

        left_actions = tk.Frame(actions, background=COLORS["surface"])
        left_actions.grid(row=0, column=0, sticky="w")

        self.open_button = FlatButton(
            left_actions, "打开文件夹", self.open_output_folder, compact=True
        )
        self.open_button.pack(side="left")
        self.cancel_button = FlatButton(
            left_actions,
            "取消任务",
            self.cancel_download,
            danger=True,
            compact=True,
        )
        self.cancel_button.pack(side="left", padx=(9, 0))
        self.cancel_button.configure(state="disabled")

        self.download_button = FlatButton(
            actions, "解析链接", self.parse_link, accent=True
        )
        self.download_button.grid(row=0, column=1, sticky="e")

        footer = tk.Frame(self, background=COLORS["bg"], padx=38, pady=16)
        footer.grid(row=2, column=0, sticky="ew")
        tk.Label(
            footer,
            text=f"{APP_TITLE} {APP_VERSION}  |  仅下载你有权保存的内容",
            background=COLORS["bg"],
            foreground=COLORS["muted"],
            font=(FONT, 8),
        ).pack(side="left")

        self.url_entry.focus_set()

    @staticmethod
    def _section_label(parent: tk.Misc, text: str) -> tk.Label:
        return tk.Label(
            parent,
            text=text,
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=(FONT, 9, "bold"),
        )

    def _apply_mode_state(self) -> None:
        if self.mode_var.get() == MODE_AUDIO:
            self.quality_label.configure(text="歌曲品质")
            self.quality_combo.configure(
                textvariable=self.audio_quality_var,
                values=list(AUDIO_QUALITY_OPTIONS),
                state="readonly",
            )
            self.subtitle_check.configure(state="disabled")
        else:
            self.quality_label.configure(text="画质")
            self.quality_combo.configure(
                textvariable=self.quality_var,
                values=list(QUALITY_OPTIONS),
                state="readonly",
            )
            self.subtitle_check.configure(state="normal")

    def paste_url(self) -> None:
        try:
            value = self.clipboard_get().strip()
        except tk.TclError:
            return
        self.url_var.set(value)
        self.url_entry.icursor("end")

    def choose_folder(self) -> None:
        initial = Path(self.output_var.get())
        selected = filedialog.askdirectory(
            title="选择保存位置",
            initialdir=str(initial if initial.exists() else Path.home()),
        )
        if selected:
            self.output_var.set(selected)

    def parse_link(self) -> None:
        if self.is_busy:
            return

        url = self.url_var.get().strip()
        if not re.match(r"^https?://", url, flags=re.IGNORECASE):
            messagebox.showwarning("链接无效", "请粘贴以 http:// 或 https:// 开头的视频链接。")
            self.url_entry.focus_set()
            return

        yt_dlp = locate_yt_dlp()
        if not yt_dlp:
            messagebox.showerror(
                "环境不完整",
                "找不到 yt-dlp。请重新运行安装配置。",
            )
            return

        self._save_settings()
        self.cancel_requested = False
        self._clear_log()
        self._append_log("正在解析播放列表...")
        self.progress_bar["value"] = 0
        self.progress_bar.configure(mode="indeterminate")
        self.progress_bar.start(12)
        self.percent_var.set("0%")
        self.detail_var.set("速度 --   剩余 --")
        self.status_var.set("正在解析链接和播放列表...")
        self._set_busy(True)

        self.worker_thread = threading.Thread(
            target=self._parse_worker,
            args=(
                url,
                yt_dlp,
                COOKIE_OPTIONS.get(self.cookie_var.get()),
                self.playlist_var.get(),
                locate_node(),
            ),
            daemon=True,
        )
        self.worker_thread.start()

    def _parse_worker(
        self,
        url: str,
        yt_dlp: Path,
        cookie_browser: str | None,
        parse_playlist: bool,
        node: Path | None,
    ) -> None:
        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            creationflags = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )

        def run_capture(command: list[str]) -> tuple[str, str, int] | None:
            self.process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=tool_environment(node),
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
            output, error_output = self.process.communicate()
            return_code = self.process.returncode
            self.process = None
            if self.cancel_requested:
                return None
            return output, error_output, return_code

        try:
            flat_command = build_parse_command(
                url,
                yt_dlp,
                cookie_browser=cookie_browser,
                parse_playlist=parse_playlist,
                node=node,
                flat_playlist=True,
            )
            flat_result = run_capture(flat_command)
            if flat_result is None:
                self.event_queue.put(("parse_cancelled", None))
                return
            flat_output, flat_error, flat_code = flat_result

            if not flat_output.lstrip().startswith("{"):
                details = (
                    (flat_error or flat_output).strip()[-1200:]
                    or f"yt-dlp 退出代码：{flat_code}"
                )
                self.event_queue.put(("parse_error", details))
                return

            output = flat_output
            error_output = flat_error
            fallback_entries: list[dict[str, Any]] | None = None
            failure_messages: dict[str, str] = {}

            if _needs_full_playlist_metadata(flat_output):
                self.event_queue.put(
                    ("log", "正在读取完整歌曲名称、作者和封面...")
                )
                full_command = build_parse_command(
                    url,
                    yt_dlp,
                    cookie_browser=cookie_browser,
                    parse_playlist=parse_playlist,
                    node=node,
                    flat_playlist=False,
                )
                full_result = run_capture(full_command)
                if full_result is None:
                    self.event_queue.put(("parse_cancelled", None))
                    return
                full_output, full_error, _full_code = full_result
                flat_data = json.loads(flat_output.lstrip("\ufeff"))
                raw_entries = flat_data.get("entries")
                if isinstance(raw_entries, list):
                    fallback_entries = [
                        entry if isinstance(entry, dict) else {}
                        for entry in raw_entries
                    ]
                failure_messages = parse_failure_messages(full_error)
                if full_output.lstrip().startswith("{"):
                    output = full_output
                    error_output = full_error

            media = parse_media_json(
                output,
                url,
                fallback_entries=fallback_entries,
                failure_messages=failure_messages,
            )
            media = enrich_soundcloud_items(media)
            self.event_queue.put(("parsed", media))
            return

        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self.event_queue.put(("parse_error", f"解析结果无法读取：{exc}"))
        except Exception as exc:
            self.event_queue.put(("parse_error", str(exc)))
        finally:
            self.process = None

    def _handle_parsed(self, media: ParsedMedia) -> None:
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self.progress_bar["value"] = 0
        self._set_busy(False)

        if not media.items:
            self._show_parse_error("没有解析到可下载的曲目。")
            return

        playable_count = sum(1 for item in media.items if item.available)
        blocked_count = len(media.items) - playable_count
        self.status_var.set(f"解析完成：可下载 {playable_count} 首")
        if blocked_count:
            self.detail_var.set(
                f"另有 {blocked_count} 首受 DRM 限制或不可用，列表中已标注"
            )
        else:
            self.detail_var.set("请在曲目列表中选择要下载的内容")
        self._set_environment_state("选择曲目", "accent")
        self._append_log(f"解析完成：{len(media.items)} 首")
        if blocked_count:
            self._append_log(f"其中 {blocked_count} 首受 DRM 限制或不可用")

        dialog = TrackSelectionDialog(self, media)
        self.wait_window(dialog)
        if dialog.result is None:
            self.status_var.set("已取消选择")
            self._set_environment_state("环境就绪", "success")
            return

        self._begin_download(media, dialog.result)

    def _begin_download(
        self,
        media: ParsedMedia,
        selected_items: tuple[MediaItem, ...],
    ) -> None:
        ffmpeg = locate_ffmpeg()
        yt_dlp = locate_yt_dlp()
        if not ffmpeg or not yt_dlp:
            missing = []
            if not yt_dlp:
                missing.append("yt-dlp")
            if not ffmpeg:
                missing.append("ffmpeg")
            messagebox.showerror(
                "环境不完整",
                "找不到：" + "、".join(missing) + "。",
            )
            return

        output_dir = Path(self.output_var.get().strip()).expanduser()
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            output_dir = output_dir.resolve()
        except OSError as exc:
            messagebox.showerror("无法创建文件夹", str(exc))
            return

        request = DownloadRequest(
            items=selected_items,
            output_dir=output_dir,
            mode=self.mode_var.get(),
            quality=self.quality_var.get(),
            audio_quality=self.audio_quality_var.get(),
            subtitles=self.subtitles_var.get(),
            cookie_browser=COOKIE_OPTIONS.get(self.cookie_var.get()),
            album_title=media.title if media.is_playlist else None,
        )

        self._save_settings()
        self._last_output_dir = output_dir
        self.cancel_requested = False
        self.current_track_position = 0
        self.current_track_total = len(selected_items)
        self._clear_log()
        self._append_log(f"准备下载 {len(selected_items)} 首")
        self.progress_bar.configure(mode="determinate")
        self.progress_bar["value"] = 0
        self.percent_var.set("0%")
        self.detail_var.set("速度 --   剩余 --")
        self.status_var.set("准备下载所选曲目...")
        self._set_busy(True)

        self.worker_thread = threading.Thread(
            target=self._download_worker,
            args=(request, yt_dlp, ffmpeg, locate_node()),
            daemon=True,
        )
        self.worker_thread.start()

    def _download_worker(
        self,
        request: DownloadRequest,
        yt_dlp: Path,
        ffmpeg: Path,
        node: Path | None,
    ) -> None:
        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            creationflags = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )

        failures: list[tuple[MediaItem, str]] = []
        try:
            for position, item in enumerate(request.items, start=1):
                if self.cancel_requested:
                    break

                self.event_queue.put(
                    ("track_start", (position, len(request.items), item))
                )
                command = build_yt_dlp_command(request, item, yt_dlp, ffmpeg, node)
                file_paths: list[Path] = []

                self.process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=tool_environment(node),
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                )

                assert self.process.stdout is not None
                for raw_line in iter(self.process.stdout.readline, ""):
                    line = raw_line.strip()
                    if not line:
                        continue
                    if line.startswith("FILE|"):
                        file_paths.append(Path(line.split("|", 1)[1]))
                        continue

                    progress = parse_progress_line(line)
                    if progress:
                        self.event_queue.put(
                            (
                                "progress",
                                (position, len(request.items), item, progress),
                            )
                        )
                    else:
                        self.event_queue.put(("log", line))

                return_code = self.process.wait()
                self.process = None
                if self.cancel_requested:
                    break
                if return_code != 0:
                    failures.append((item, f"退出代码 {return_code}"))
                    self.event_queue.put(
                        (
                            "track_failed",
                            (position, len(request.items), item, return_code),
                        )
                    )
                    continue

                metadata_results: list[dict[str, Any]] = []
                if request.mode == MODE_AUDIO:
                    for file_path in file_paths:
                        metadata_results.append(
                            finalize_audio_metadata(
                                file_path,
                                item,
                                request.album_title,
                            )
                        )

                self.event_queue.put(
                    (
                        "track_done",
                        (
                            position,
                            len(request.items),
                            item,
                            file_paths,
                            metadata_results,
                        ),
                    )
                )

            if self.cancel_requested:
                self.event_queue.put(("download_cancelled", None))
            else:
                self.event_queue.put(("all_done", failures))
        except Exception as exc:
            self.event_queue.put(("download_error", str(exc)))
        finally:
            self.process = None

    def cancel_download(self) -> None:
        if not self.is_busy or not self.process:
            return

        self.cancel_requested = True
        self.status_var.set("正在取消...")
        self.cancel_button.configure(state="disabled")
        self._append_log("正在停止当前任务...")
        self._terminate_process_tree(self.process.pid)

    @staticmethod
    def _terminate_process_tree(pid: int) -> None:
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startupinfo=startupinfo,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )

    def open_output_folder(self) -> None:
        path = self._last_output_dir
        if not path.exists():
            messagebox.showinfo("文件夹不存在", "保存文件夹尚未创建。")
            return
        os.startfile(str(path))

    def _poll_events(self) -> None:
        try:
            while True:
                event, payload = self.event_queue.get_nowait()
                if event == "parsed":
                    self._handle_parsed(payload)
                elif event == "parse_error":
                    self._show_parse_error(str(payload))
                elif event == "parse_cancelled":
                    self._handle_cancelled("解析已取消")
                elif event == "track_start":
                    self._show_track_start(payload)
                elif event == "progress":
                    self._show_progress(payload)
                elif event == "log":
                    self._append_log(str(payload))
                elif event == "track_done":
                    self._show_track_done(payload)
                elif event == "track_failed":
                    self._show_track_failed(payload)
                elif event == "all_done":
                    self._finish_all_download(payload)
                elif event == "download_cancelled":
                    self._handle_cancelled("下载已取消")
                elif event == "download_error":
                    self._fail_download(str(payload))
        except queue.Empty:
            pass

        if self.winfo_exists():
            self.after(100, self._poll_events)

    def _show_track_start(
        self,
        payload: tuple[int, int, MediaItem],
    ) -> None:
        position, total, item = payload
        self.current_track_position = position
        self.current_track_total = total
        title = item.title if len(item.title) <= 42 else item.title[:39] + "..."
        self.status_var.set(f"正在下载 {position}/{total}：{title}")
        self.detail_var.set("速度 --   剩余 --")

    def _show_progress(
        self,
        payload: tuple[int, int, MediaItem, ProgressUpdate],
    ) -> None:
        position, total, item, update = payload
        overall = ((position - 1) + update.percent / 100) / max(1, total) * 100
        self.progress_bar["value"] = overall
        self.percent_var.set(f"{overall:.1f}%")
        self.detail_var.set(f"速度 {update.speed}   剩余 {update.eta}")
        title = item.title if len(item.title) <= 42 else item.title[:39] + "..."
        self.status_var.set(f"正在下载 {position}/{total}：{title}")

    def _show_track_done(
        self,
        payload: tuple[
            int,
            int,
            MediaItem,
            list[Path],
            list[dict[str, Any]],
        ],
    ) -> None:
        position, total, item, file_paths, metadata_results = payload
        if file_paths:
            self._append_log(f"完成 {position}/{total}：{item.title} -> {file_paths[-1]}")
        else:
            self._append_log(f"完成 {position}/{total}：{item.title}")

        for result in metadata_results:
            if result.get("error"):
                self._append_log(f"元数据写入失败：{result['error']}")
            elif result.get("updated"):
                album = result.get("album") or "来源未提供"
                cover = "已嵌入" if result.get("cover") else "来源无可用封面"
                self._append_log(f"元数据：专辑 {album}；封面 {cover}")

    def _show_track_failed(
        self,
        payload: tuple[int, int, MediaItem, int],
    ) -> None:
        position, total, item, return_code = payload
        self._append_log(
            f"失败 {position}/{total}：{item.title}，yt-dlp 退出代码 {return_code}"
        )

    def _finish_all_download(
        self,
        failures: list[tuple[MediaItem, str]],
    ) -> None:
        self._set_busy(False)
        if self.cancel_requested:
            self._handle_cancelled("下载已取消")
            return

        if failures:
            self.status_var.set(f"部分完成，失败 {len(failures)} 首")
            self._set_environment_state("部分完成", "danger")
            self._append_log(f"任务结束，失败 {len(failures)} 首")
        else:
            self.progress_bar["value"] = 100
            self.percent_var.set("100%")
            self.detail_var.set("封面与可用专辑信息已写入所选歌曲")
            self.status_var.set("下载完成")
            self._set_environment_state("下载完成", "success")
            self._append_log("全部所选曲目下载完成")

    def _show_parse_error(self, error: str) -> None:
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self._set_busy(False)
        self.status_var.set("解析失败")
        self._set_environment_state("解析失败", "danger")
        self._append_log(error)
        messagebox.showerror("解析失败", error)

    def _handle_cancelled(self, message: str) -> None:
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self._set_busy(False)
        self.status_var.set(message)
        self._set_environment_state("已取消", "danger")
        self._append_log(message)

    def _fail_download(self, error: str) -> None:
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self._set_busy(False)
        self.status_var.set("下载失败")
        self._set_environment_state("下载失败", "danger")
        self._append_log(error)
        messagebox.showerror("下载失败", error)

    def _set_busy(self, busy: bool) -> None:
        self.is_busy = busy
        self.download_button.configure(state="disabled" if busy else "normal")
        self.cancel_button.configure(state="normal" if busy else "disabled")
        self.url_entry.configure(state="disabled" if busy else "normal")
        self.quality_combo.configure(state="disabled" if busy else "readonly")
        self.cookie_combo.configure(state="disabled" if busy else "readonly")
        self.playlist_check.configure(state="disabled" if busy else "normal")
        self.subtitle_check.configure(
            state="disabled"
            if busy or self.mode_var.get() == MODE_AUDIO
            else "normal"
        )
        if busy:
            self._set_environment_state("下载中", "accent")

    def _set_environment_state(self, text: str, kind: str) -> None:
        mapping = {
            "success": (COLORS["success_soft"], COLORS["success"]),
            "danger": (COLORS["danger_soft"], COLORS["danger"]),
            "accent": (COLORS["accent_soft"], COLORS["accent"]),
        }
        background, foreground = mapping[kind]
        self.environment_pill.configure(
            text=text, background=background, foreground=foreground
        )

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _save_settings(self) -> None:
        self.settings_store.save(
            {
                "output_dir": self.output_var.get(),
                "mode": self.mode_var.get(),
                "quality": self.quality_var.get(),
                "audio_quality": self.audio_quality_var.get(),
                "cookie": self.cookie_var.get(),
                "playlist": self.playlist_var.get(),
                "subtitles": self.subtitles_var.get(),
            }
        )

    def _on_close(self) -> None:
        if self.is_busy and not messagebox.askyesno(
            "退出程序", "当前正在下载，确定停止并退出吗？"
        ):
            return

        if self.process:
            self._terminate_process_tree(self.process.pid)
        self._save_settings()
        self.destroy()


def main() -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    app = VideoDownloaderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
