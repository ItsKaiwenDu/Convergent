import json
import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from rich.console import Console
from modules import resize
import customs.console as console_mod


def _make_mp4(path: Path, width: int = 320, height: int = 240, fps: int = 30) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", f"color=c=blue:s={width}x{height}:r={fps}:d=0.4",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    return path


class TestResizeFPS(unittest.TestCase):
    def setUp(self):
        self.console = Console(force_terminal=False)

    def test_prompt_video_fps(self):
        # Test Default
        with patch("customs.console.get_char", return_value="1"), \
             patch("customs.console.get_input", return_value=""):
            status, val = console_mod.prompt_video_fps()
            self.assertEqual(status, "success")
            self.assertEqual(val, None)

        # Test 30 FPS
        with patch("customs.console.get_char", return_value="2"):
            status, val = console_mod.prompt_video_fps()
            self.assertEqual(status, "success")
            self.assertEqual(val, 30)

        # Test 60 FPS
        with patch("customs.console.get_char", return_value="3"):
            status, val = console_mod.prompt_video_fps()
            self.assertEqual(status, "success")
            self.assertEqual(val, 60)

        # Test Custom FPS
        with patch("customs.console.get_char", return_value="4"), \
             patch("customs.console.get_input", return_value="24"):
            status, val = console_mod.prompt_video_fps()
            self.assertEqual(status, "success")
            self.assertEqual(val, 24.0)

        # Test Non-finite Custom FPS rejected
        with patch("customs.console.get_char", return_value="4"), \
             patch("customs.console.get_input", return_value="nan"), \
             patch("time.sleep"):
            status, val = console_mod.prompt_video_fps()
            self.assertEqual(status, "invalid")
            self.assertIsNone(val)

        # Test Back
        with patch("customs.console.get_char", return_value="b"):
            status, val = console_mod.prompt_video_fps()
            self.assertEqual(status, "back")

    def test_prompt_video_fps_cap_mode(self):
        # Single video (allow_default=True) shows Default FPS; multi-video (allow_default=False) hides it
        out_single = StringIO()
        out_multi = StringIO()
        with patch("customs.console.console", Console(file=out_single, force_terminal=False)):
            status, val = console_mod.prompt_video_fps(
                get_char_func=lambda p="": "1",
                allow_default=True,
            )
            self.assertEqual((status, val), ("success", None))
        self.assertIn("Default FPS", out_single.getvalue())

        with patch("customs.console.console", Console(file=out_multi, force_terminal=False)):
            # Multi-video: 1 -> 30 FPS, 2 -> 60 FPS, 3 -> Custom FPS, 4 -> Skip (None), b -> back
            for key, expected in [("1", ("success", 30)), ("2", ("success", 60)), ("4", ("success", None)), ("b", ("back", None))]:
                res = console_mod.prompt_video_fps(
                    get_char_func=lambda p="", k=key: k,
                    allow_default=False,
                )
                self.assertEqual(res, expected)

            res_custom = console_mod.prompt_video_fps(
                get_char_func=lambda p="": "3",
                get_input_func=lambda p="": "25",
                allow_default=False,
            )
            self.assertEqual(res_custom, ("success", 25.0))

        multi_text = out_multi.getvalue()
        self.assertNotIn("Default FPS", multi_text)
        self.assertIn("4. Skip", multi_text)

    def test_should_convert_fps(self):
        # Default cap mode (keep_lower_fps=True)
        self.assertFalse(resize.should_convert_fps(10.0, 30))
        self.assertFalse(resize.should_convert_fps(24.0, 30))
        self.assertFalse(resize.should_convert_fps(24000 / 1001, 30))
        self.assertFalse(resize.should_convert_fps(30000 / 1001, 30))
        self.assertFalse(resize.should_convert_fps(30.0, 30))
        self.assertTrue(resize.should_convert_fps(60.0, 30))
        self.assertTrue(resize.should_convert_fps(60000 / 1001, 30))
        self.assertTrue(resize.should_convert_fps(25.0, 24))
        self.assertFalse(resize.should_convert_fps(24000 / 1001, 24))
        self.assertTrue(resize.should_convert_fps(None, 30))
        self.assertFalse(resize.should_convert_fps(60.0, None))

        # Explicit exact mode (keep_lower_fps=False)
        self.assertFalse(resize.should_convert_fps(30.0, 30, keep_lower_fps=False))
        self.assertFalse(resize.should_convert_fps(30000 / 1001, 30, keep_lower_fps=False))
        self.assertTrue(resize.should_convert_fps(24.0, 30, keep_lower_fps=False))
        self.assertTrue(resize.should_convert_fps(60.0, 30, keep_lower_fps=False))
        self.assertTrue(resize.should_convert_fps(30.0, 29.97, keep_lower_fps=False))
        self.assertFalse(resize.should_convert_fps(30000 / 1001, 29.97, keep_lower_fps=False))

    def test_parse_fps_and_probe_fallback(self):
        self.assertAlmostEqual(resize._parse_fps_value("30000/1001"), 30000 / 1001)
        self.assertEqual(resize._parse_fps_value("30/1"), 30.0)
        self.assertIsNone(resize._parse_fps_value("0/0"))
        self.assertIsNone(resize._parse_fps_value("nan"))
        self.assertIsNone(resize._parse_fps_value("-24"))

        # avg_frame_rate preferred over VFR timebase r_frame_rate; falls back if avg is 0/0
        fake_vfr = MagicMock()
        fake_vfr.stdout = json.dumps({
            "streams": [{"width": 1920, "height": 1080, "r_frame_rate": "600/1", "avg_frame_rate": "24/1"}]
        })
        with patch("shutil.which", return_value="/usr/bin/ffprobe"), \
             patch("subprocess.run", return_value=fake_vfr):
            w, h, fps = resize._probe_video_stream(Path("vfr.mp4"))
        self.assertEqual((w, h, fps), (1920, 1080, 24.0))

        fake_no_avg = MagicMock()
        fake_no_avg.stdout = json.dumps({
            "streams": [{"width": 1280, "height": 720, "r_frame_rate": "30/1", "avg_frame_rate": "0/0"}]
        })
        with patch("shutil.which", return_value="/usr/bin/ffprobe"), \
             patch("subprocess.run", return_value=fake_no_avg):
            w, h, fps = resize._probe_video_stream(Path("fallback.mp4"))
        self.assertEqual((w, h, fps), (1280, 720, 30.0))

    def test_resize_single_file_skips_ffmpeg_when_fps_unchanged(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            vid = Path(tmpdir) / "clip30.mp4"
            vid.write_bytes(b"video")
            with patch("modules.resize._probe_video_stream", return_value=(1920, 1080, 30.0)), \
                 patch("modules.resize.run_command") as mock_run:
                name, ok, status, _ = resize.resize_single_file(
                    vid, method="4", scale_val=None, target_aspect="5",
                    fps=30, in_place_unchanged=True, keep_lower_fps=False,
                )
            self.assertTrue(ok)
            self.assertEqual(status, "UNCHANGED_SAME_FILE")
            mock_run.assert_not_called()

            # Lower FPS (24) in cap mode at 30 also skips ffmpeg
            with patch("modules.resize._probe_video_stream", return_value=(1920, 1080, 24.0)), \
                 patch("modules.resize.run_command") as mock_run:
                name, ok, status, _ = resize.resize_single_file(
                    vid, method="4", scale_val=None, target_aspect="5",
                    fps=30, in_place_unchanged=True, keep_lower_fps=True,
                )
            self.assertTrue(ok)
            self.assertEqual(status, "UNCHANGED_SAME_FILE")
            mock_run.assert_not_called()

    def test_resize_media_video_fps_flow(self):
        # Mocking necessary components to simulate user flow
        mock_conv = MagicMock()
        with tempfile.TemporaryDirectory() as tmpdir:
            img_file = Path(tmpdir) / "test.mp4"
            img_file.touch()

            # char_inputs: Method=1(Pct), Pct=50, Aspect=1(16:9), FPS=2(30), Metadata=1(Yes), Dest=""
            char_inputs = ["1", "1", "2", "1"]
            text_inputs = ["50", ""]

            with patch("modules.resize.get_video_dimensions", return_value=(1920, 1080)), \
                 patch("modules.resize.resize_single_file", return_value=("test.mp4", True, "", 0.1)) as mock_resize, \
                 patch("customs.console.get_char", return_value="1"), \
                 patch("modules.resize.prompt_move_files"), \
                 patch("modules.resize.ensure_dependencies", return_value=True):
                
                resize.resize_media([str(img_file)], mock_conv, self.console, 
                                    get_char=lambda p: char_inputs.pop(0), 
                                    get_input=lambda p: text_inputs.pop(0))
                
                self.assertEqual(mock_resize.call_args[1]["fps"], 30)
                self.assertTrue(mock_resize.call_args[1]["keep_lower_fps"])

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "FFmpeg/ffprobe required")
    def test_resize_folder_mixed_fps_cap_at_30_real_ffmpeg(self):
        mock_conv = MagicMock()
        mock_conv.install_deps = False
        with tempfile.TemporaryDirectory() as tmpdir:
            folder = Path(tmpdir)
            v10 = _make_mp4(folder / "clip_10.mp4", fps=10)
            v24 = _make_mp4(folder / "clip_24.mp4", fps=24)
            v30 = _make_mp4(folder / "clip_30.mp4", fps=30)
            v60 = _make_mp4(folder / "clip_60.mp4", fps=60)

            out_io = StringIO()
            test_console = Console(file=out_io, force_terminal=False)
            # Multi-video folder: Method=4(Skip), Aspect=5(Skip), FPS=1(30 FPS), Strip=2(No), Dest=""
            chars = ["4", "5", "1", "2"]
            inputs = [""]

            with patch("modules.resize.ensure_dependencies", return_value=True), \
                 patch("customs.console.console", test_console), \
                 patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
                 patch("modules.resize.prompt_move_files") as mock_move:
                ok = resize.resize_media(
                    [str(folder)],
                    mock_conv,
                    test_console,
                    get_char=lambda p="": chars.pop(0),
                    get_input=lambda p="": inputs.pop(0),
                )

            self.assertTrue(ok)
            self.assertNotIn("Default FPS", out_io.getvalue())
            self.assertFalse((folder / "clip_10_resized.mp4").exists())
            self.assertFalse((folder / "clip_24_resized.mp4").exists())
            self.assertFalse((folder / "clip_30_resized.mp4").exists())
            v60_out = folder / "clip_60_resized.mp4"
            self.assertTrue(v60_out.exists())
            self.assertAlmostEqual(resize.get_video_fps(v60_out), 30.0, delta=0.2)
            self.assertAlmostEqual(resize.get_video_fps(v10), 10.0, delta=0.2)
            self.assertAlmostEqual(resize.get_video_fps(v24), 24.0, delta=0.2)
            self.assertAlmostEqual(resize.get_video_fps(v30), 30.0, delta=0.2)

            mock_move.assert_called_once()
            self.assertEqual(mock_move.call_args[0][3], [v60_out])
            self.assertEqual(mock_move.call_args[1]["original_files"], [v60])
            self.assertIn("3 unchanged", out_io.getvalue())

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "FFmpeg/ffprobe required")
    def test_resize_folder_multi_video_skip_fps_real_ffmpeg(self):
        mock_conv = MagicMock()
        mock_conv.install_deps = False
        with tempfile.TemporaryDirectory() as tmpdir:
            folder = Path(tmpdir)
            _make_mp4(folder / "clip_24.mp4", fps=24)
            _make_mp4(folder / "clip_60.mp4", fps=60)

            out_io = StringIO()
            test_console = Console(file=out_io, force_terminal=False)
            # Multi-video folder: Method=4(Skip), Aspect=5(Skip), FPS=4(Skip FPS), Strip=2(No), Dest=""
            chars = ["4", "5", "4", "2", " "]
            inputs = [""]

            with patch("modules.resize.ensure_dependencies", return_value=True), \
                 patch("customs.console.console", test_console), \
                 patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
                 patch("modules.resize.prompt_move_files") as mock_move:
                ok = resize.resize_media(
                    [str(folder)],
                    mock_conv,
                    test_console,
                    get_char=lambda p="": chars.pop(0),
                    get_input=lambda p="": inputs.pop(0),
                )

            self.assertTrue(ok)
            self.assertNotIn("Default FPS", out_io.getvalue())
            self.assertFalse((folder / "clip_24_resized.mp4").exists())
            self.assertFalse((folder / "clip_60_resized.mp4").exists())
            mock_move.assert_not_called()
            self.assertIn("2 unchanged", out_io.getvalue())

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "FFmpeg/ffprobe required")
    def test_resize_folder_cap_fps_with_scale_preserves_lower_fps_real_ffmpeg(self):
        mock_conv = MagicMock()
        mock_conv.install_deps = False
        with tempfile.TemporaryDirectory() as tmpdir:
            folder = Path(tmpdir)
            _make_mp4(folder / "clip_10.mp4", width=320, height=240, fps=10)
            _make_mp4(folder / "clip_24.mp4", width=320, height=240, fps=24)
            _make_mp4(folder / "clip_30.mp4", width=320, height=240, fps=30)
            _make_mp4(folder / "clip_60.mp4", width=320, height=240, fps=60)

            out_io = StringIO()
            test_console = Console(file=out_io, force_terminal=False)
            # Multi-video: Method=2(Height=120), Aspect=5(Skip), FPS=1(30 FPS), Strip=2(No), Dest=""
            chars = ["2", "5", "1", "2"]
            inputs = ["120", ""]

            with patch("modules.resize.ensure_dependencies", return_value=True), \
                 patch("customs.console.console", test_console), \
                 patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
                 patch("modules.resize.prompt_move_files"):
                ok = resize.resize_media(
                    [str(folder)],
                    mock_conv,
                    test_console,
                    get_char=lambda p="": chars.pop(0),
                    get_input=lambda p="": inputs.pop(0),
                )

            self.assertTrue(ok)
            for name, expected_fps in [
                ("clip_10_resized.mp4", 10.0),
                ("clip_24_resized.mp4", 24.0),
                ("clip_30_resized.mp4", 30.0),
                ("clip_60_resized.mp4", 30.0),
            ]:
                out_f = folder / name
                self.assertTrue(out_f.exists(), f"Missing {name}")
                self.assertEqual(resize.get_video_dimensions(out_f), (160, 120))
                self.assertAlmostEqual(resize.get_video_fps(out_f), expected_fps, delta=0.2)

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "FFmpeg/ffprobe required")
    def test_resize_folder_cap_fps_distinct_dest_copies_unchanged_real_ffmpeg(self):
        mock_conv = MagicMock()
        mock_conv.install_deps = False
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            src = root / "src"
            dest = root / "dest"
            src.mkdir()
            v24 = _make_mp4(src / "clip_24.mp4", fps=24)
            v30 = _make_mp4(src / "clip_30.mp4", fps=30)
            _make_mp4(src / "clip_60.mp4", fps=60)

            out_io = StringIO()
            test_console = Console(file=out_io, force_terminal=False)
            # Multi-video: Method=4(Skip), Aspect=5(Skip), FPS=1(30 FPS), Strip=2(No), Dest=dest
            chars = ["4", "5", "1", "2"]
            inputs = [str(dest)]

            with patch("modules.resize.ensure_dependencies", return_value=True), \
                 patch("customs.console.console", test_console), \
                 patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
                 patch("modules.resize.prompt_move_files"):
                ok = resize.resize_media(
                    [str(src)],
                    mock_conv,
                    test_console,
                    get_char=lambda p="": chars.pop(0),
                    get_input=lambda p="": inputs.pop(0),
                )

            self.assertTrue(ok)
            self.assertTrue((dest / "clip_24.mp4").exists())
            self.assertTrue((dest / "clip_30.mp4").exists())
            self.assertFalse((dest / "clip_24_resized.mp4").exists())
            self.assertFalse((dest / "clip_30_resized.mp4").exists())
            self.assertEqual((dest / "clip_24.mp4").read_bytes(), v24.read_bytes())
            self.assertEqual((dest / "clip_30.mp4").read_bytes(), v30.read_bytes())
            v60_out = dest / "clip_60_resized.mp4"
            self.assertTrue(v60_out.exists())
            self.assertAlmostEqual(resize.get_video_fps(v60_out), 30.0, delta=0.2)
            self.assertIn("2 unchanged", out_io.getvalue())


if __name__ == '__main__':
    unittest.main()
