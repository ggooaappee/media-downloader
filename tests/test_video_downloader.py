import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_downloader import (
    MODE_AUDIO,
    MODE_VIDEO,
    DownloadRequest,
    MediaItem,
    ParsedMedia,
    build_parse_command,
    build_yt_dlp_command,
    enrich_soundcloud_items,
    format_duration,
    finalize_audio_metadata,
    parse_failure_messages,
    parse_media_json,
    parse_progress_line,
    video_format_expression,
)


class DownloadCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.item = MediaItem(
            index=1,
            title="Example Song",
            url="https://example.com/watch?v=1",
            duration=180,
            uploader="Example Artist",
            album="Example Album",
            thumbnail="https://example.com/cover.jpg",
            track_number=1,
        )
        self.base = {
            "items": (self.item,),
            "output_dir": Path(r"D:\Music"),
            "quality": "最佳画质",
            "audio_quality": "320 kbps",
            "subtitles": False,
            "cookie_browser": None,
            "album_title": "Example Playlist",
        }
        self.yt_dlp = Path(r"C:\Tools\yt-dlp.exe")
        self.ffmpeg = Path(r"C:\Tools\ffmpeg\bin\ffmpeg.exe")

    def test_video_command_contains_quality_and_metadata_options(self) -> None:
        command = build_yt_dlp_command(
            DownloadRequest(mode=MODE_VIDEO, **self.base),
            self.item,
            self.yt_dlp,
            self.ffmpeg,
        )
        self.assertIn("--no-playlist", command)
        self.assertIn("--merge-output-format", command)
        self.assertIn("--embed-thumbnail", command)
        self.assertIn("--embed-metadata", command)
        self.assertIn(video_format_expression("best"), command)
        self.assertEqual(command[-1], self.item.url)

    def test_audio_command_converts_to_selected_bitrate(self) -> None:
        command = build_yt_dlp_command(
            DownloadRequest(mode=MODE_AUDIO, **self.base),
            self.item,
            self.yt_dlp,
            self.ffmpeg,
        )
        self.assertIn("-x", command)
        self.assertIn("mp3", command)
        self.assertIn("320K", command)
        self.assertIn("--embed-thumbnail", command)
        self.assertIn("--embed-metadata", command)
        self.assertNotIn("--merge-output-format", command)

    def test_optional_sources_are_added(self) -> None:
        request = DownloadRequest(
            mode=MODE_AUDIO,
            items=self.base["items"],
            output_dir=self.base["output_dir"],
            quality="1080P",
            audio_quality="192 kbps",
            subtitles=False,
            cookie_browser="edge",
            album_title=self.base["album_title"],
        )
        command = build_yt_dlp_command(
            request,
            self.item,
            self.yt_dlp,
            self.ffmpeg,
            node=Path(r"C:\Program Files\nodejs\node.exe"),
        )
        self.assertIn("--cookies-from-browser", command)
        self.assertIn("192K", command)
        self.assertIn("node", command)

    def test_quality_limit(self) -> None:
        expression = video_format_expression("720")
        self.assertIn("height<=720", expression)
        self.assertNotIn("height<=1080", expression)


class ParseTests(unittest.TestCase):
    def test_parse_command_requests_full_flat_playlist(self) -> None:
        command = build_parse_command(
            "https://example.com/playlist",
            Path(r"C:\Tools\yt-dlp.exe"),
            parse_playlist=True,
        )
        self.assertIn("--dump-single-json", command)
        self.assertIn("--flat-playlist", command)
        self.assertIn("--yes-playlist", command)

    def test_parse_playlist_entries(self) -> None:
        payload = {
            "_type": "playlist",
            "title": "My Album",
            "entries": [
                {
                    "id": "one",
                    "title": "First Song",
                    "url": "https://example.com/one",
                    "duration": 125,
                    "artist": "Singer",
                    "playlist_index": 1,
                    "thumbnails": [
                        {"url": "https://example.com/small.jpg", "width": 100},
                        {"url": "https://example.com/large.jpg", "width": 800},
                    ],
                },
                {
                    "id": "two",
                    "title": "Second Song",
                    "webpage_url": "https://example.com/two",
                    "duration": 61,
                    "uploader": "Channel",
                    "playlist_index": 2,
                },
            ],
        }
        media = parse_media_json(json.dumps(payload), "https://example.com/playlist")
        self.assertTrue(media.is_playlist)
        self.assertEqual(media.title, "My Album")
        self.assertEqual(len(media.items), 2)
        self.assertEqual(media.items[0].artist, "Singer")
        self.assertEqual(media.items[0].thumbnail, "https://example.com/large.jpg")
        self.assertEqual(media.items[1].url, "https://example.com/two")

    def test_parse_single_video(self) -> None:
        payload = {
            "_type": "video",
            "id": "single",
            "title": "One Video",
            "webpage_url": "https://example.com/single",
            "duration": 90,
            "uploader": "Creator",
        }
        media = parse_media_json(json.dumps(payload), "https://example.com/single")
        self.assertFalse(media.is_playlist)
        self.assertEqual(len(media.items), 1)

    def test_merge_full_metadata_with_failed_track(self) -> None:
        flat_entries = [
            {
                "id": "1",
                "title": None,
                "url": "https://soundcloud.com/artist/playable",
            },
            {
                "id": "2",
                "title": None,
                "url": "https://soundcloud.com/artist/protected",
            },
        ]
        full_payload = {
            "_type": "playlist",
            "title": "Test Set",
            "entries": [
                {
                    "id": "1",
                    "title": "Playable Song",
                    "webpage_url": "https://soundcloud.com/artist/playable",
                    "uploader": "Artist",
                    "thumbnail": "https://example.com/cover.jpg",
                },
                None,
            ],
        }
        media = parse_media_json(
            json.dumps(full_payload),
            "https://soundcloud.com/artist/sets/test",
            fallback_entries=flat_entries,
            failure_messages={"2": "DRM 保护，无法下载"},
        )
        self.assertEqual(len(media.items), 2)
        self.assertTrue(media.items[0].available)
        self.assertEqual(media.items[0].title, "Playable Song")
        self.assertFalse(media.items[1].available)
        self.assertEqual(media.items[1].error, "DRM 保护，无法下载")

    def test_soundcloud_oembed_fills_missing_title_and_cover(self) -> None:
        media = ParsedMedia(
            source_url="https://soundcloud.com/artist/sets/test",
            title="Test Set",
            items=(
                MediaItem(
                    index=1,
                    title="12345",
                    url="https://soundcloud.com/artist/song",
                    duration=None,
                    uploader="",
                    album="Test Set",
                    thumbnail=None,
                    track_number=1,
                    available=False,
                    error="DRM 保护，无法下载",
                ),
            ),
            is_playlist=True,
        )
        with patch(
            "video_downloader.fetch_soundcloud_oembed",
            return_value={
                "title": "Song Title by Example Artist",
                "author_name": "Example Artist",
                "thumbnail_url": "https://example.com/cover.jpg",
            },
        ):
            enriched = enrich_soundcloud_items(media)
        self.assertEqual(enriched.items[0].title, "Song Title")
        self.assertEqual(enriched.items[0].uploader, "Example Artist")
        self.assertEqual(
            enriched.items[0].thumbnail,
            "https://example.com/cover.jpg",
        )
        self.assertFalse(enriched.items[0].available)

    def test_failure_messages_are_friendly(self) -> None:
        messages = parse_failure_messages(
            "ERROR: [soundcloud] 1225099108: This video is DRM protected\n"
        )
        self.assertEqual(messages["1225099108"], "DRM 保护，无法下载")

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(65), "1:05")
        self.assertEqual(format_duration(3661), "1:01:01")
        self.assertEqual(format_duration(None), "--:--")


class ProgressTests(unittest.TestCase):
    def test_progress_line(self) -> None:
        update = parse_progress_line("PROGRESS| 42.5%| 1.8MiB/s| 00:12")
        self.assertIsNotNone(update)
        assert update is not None
        self.assertEqual(update.percent, 42.5)
        self.assertEqual(update.speed, "1.8MiB/s")
        self.assertEqual(update.eta, "00:12")

    def test_non_progress_line(self) -> None:
        self.assertIsNone(parse_progress_line("[info] Downloading"))


class MetadataTests(unittest.TestCase):
    def test_album_artist_and_track_fallback(self) -> None:
        from mutagen.id3 import ID3

        item = MediaItem(
            index=3,
            title="Fallback Song",
            url="https://example.com/song",
            duration=120,
            uploader="Fallback Artist",
            album=None,
            thumbnail=None,
            track_number=3,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "song.mp3"
            path.write_bytes(b"\xff\xfb\x90\x64" + b"\x00" * 256)
            result = finalize_audio_metadata(path, item, "Fallback Album")
            tags = ID3(path)

        self.assertTrue(result["updated"])
        self.assertEqual(str(tags.get("TALB")), "Fallback Album")
        self.assertEqual(str(tags.get("TPE1")), "Fallback Artist")
        self.assertEqual(str(tags.get("TRCK")), "3")


if __name__ == "__main__":
    unittest.main()
