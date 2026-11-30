import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBatchBMediaUpgrades(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir_path = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_gif_uses_palettegen_and_paletteuse_real_ffmpeg(self):
        from modules import video

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")

        src_mp4 = self.dir_path / "sample.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-f", "lavfi",
                "-i", "testsrc=size=160x120:rate=10:duration=0.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(src_mp4),
            ],
            check=True,
        )

        ok, err = video.convert_video(src_mp4, "GIF", fps=8)
        self.assertTrue(ok, err)
        out_gif = src_mp4.with_suffix(".gif")
        self.assertTrue(out_gif.exists())
        self.assertGreater(out_gif.stat().st_size, 0)

        with patch("modules.video.run_command", return_value=(True, "")) as mock_cmd:
            video.convert_video(src_mp4, "GIF", fps=None)
        cmd = mock_cmd.call_args[0][0]
        self.assertIn("-filter_complex", cmd)
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("palettegen=reserve_transparent=on:stats_mode=diff", fc)
        self.assertIn("paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle", fc)
        self.assertNotIn("fps=", fc)

    def test_stream_copy_remux_real_mkv_to_mp4(self):
        from modules import video

        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not installed")

        src_mkv = self.dir_path / "clip.mkv"
        subprocess.run(
            [
                "ffmpeg", "-v", "error",
                "-f", "lavfi", "-i", "color=c=blue:s=160x120:d=0.5",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", "-y", str(src_mkv),
            ],
            check=True,
        )

        ok, err = video.convert_video(src_mkv, "MP4")
        self.assertTrue(ok, err)
        out_mp4 = src_mkv.with_suffix(".mp4")
        self.assertTrue(out_mp4.exists())

        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", str(out_mp4)],
            capture_output=True, text=True, check=True,
        )
        codecs = [s["codec_name"] for s in json.loads(probe.stdout)["streams"]]
        self.assertEqual(codecs, ["h264", "aac"])

    def test_stream_copy_skipped_for_incompatible_codecs_or_overrides_and_falls_back(self):
        from modules import video

        src_webm = self.dir_path / "clip.webm"
        src_webm.write_bytes(b"webm")

        with patch("modules.video._probe_stream_codecs", return_value=({"vp9"}, {"opus"})), \
             patch("modules.video.get_video_encoder", return_value=("libx264", ["-pix_fmt", "yuv420p"], "x264")), \
             patch("modules.video.run_command", return_value=(True, "")) as mock_cmd:
            ok, _ = video.convert_video(src_webm, "MP4")
        self.assertTrue(ok)
        self.assertNotIn("-c", mock_cmd.call_args[0][0])

        src_mkv = self.dir_path / "h264.mkv"
        src_mkv.write_bytes(b"mkv")
        with patch("modules.video._probe_stream_codecs", return_value=({"h264"}, {"aac"})), \
             patch("modules.video.get_video_encoder", return_value=("libx264", ["-pix_fmt", "yuv420p"], "x264")), \
             patch("modules.video.run_command", side_effect=[(False, "mux fail"), (True, "")]) as mock_cmd:
            ok, _ = video.convert_video(src_mkv, "MP4")
        self.assertTrue(ok)
        self.assertEqual(mock_cmd.call_count, 2)
        self.assertEqual(mock_cmd.call_args_list[0][0][0][-3:-1], ["-c", "copy"])
        self.assertIn("libx264", mock_cmd.call_args_list[1][0][0])

    def test_videotoolbox_quality_and_vaapi_pre_input_ordering(self):
        from customs import hwaccel
        from modules import video, resize

        with patch("customs.hwaccel.detect_capabilities", return_value={"videotoolbox": True, "nvenc": False, "qsv": False, "vaapi": False}):
            enc, flags, _ = hwaccel.get_video_encoder("MP4", "auto")
        self.assertEqual(enc, "h264_videotoolbox")
        self.assertIn("-q:v", flags)
        self.assertNotIn("-b:v", flags)

        src = self.dir_path / "in.avi"
        src.write_bytes(b"avi")
        with patch("modules.video._can_stream_copy", return_value=False), \
             patch("modules.video.get_video_encoder", return_value=("h264_videotoolbox", ["-allow_sw", "1", "-q:v", "65", "-pix_fmt", "yuv420p"], "vt")), \
             patch("modules.video.run_command", return_value=(True, "")) as mock_cmd:
            video.convert_video(src, "MP4", bitrate="2M")
        vt_cmd = mock_cmd.call_args[0][0]
        self.assertNotIn("-q:v", vt_cmd)
        self.assertEqual(vt_cmd[vt_cmd.index("-b:v") + 1], "2M")

        with patch("customs.hwaccel.detect_capabilities", return_value={"videotoolbox": False, "nvenc": False, "qsv": False, "vaapi": True}):
            enc_vaapi, flags_vaapi, _ = hwaccel.get_video_encoder("MP4", "auto")
        self.assertEqual(enc_vaapi, "h264_vaapi")
        self.assertEqual(flags_vaapi, [])

        with patch("modules.video._can_stream_copy", return_value=False), \
             patch("modules.video.get_video_encoder", return_value=("h264_vaapi", [], "vaapi")), \
             patch("modules.video.run_command", return_value=(True, "")) as mock_vcmd:
            video.convert_video(src, "MP4")
        vcmd = mock_vcmd.call_args[0][0]
        self.assertLess(vcmd.index("-vaapi_device"), vcmd.index("-i"))
        self.assertIn("format=nv12,hwupload", vcmd[vcmd.index("-vf") + 1])

        mp4 = self.dir_path / "vid.mp4"
        mp4.write_bytes(b"mp4")
        with patch("modules.resize.get_video_dimensions", return_value=(640, 480)), \
             patch("modules.resize.get_video_encoder", return_value=("h264_vaapi", [], "vaapi")), \
             patch("modules.resize.run_command", return_value=(True, "")) as mock_rcmd, \
             patch("shutil.move"):
            resize.resize_single_file(mp4, "1", 50, "5")
        rcmd = mock_rcmd.call_args[0][0]
        self.assertLess(rcmd.index("-vaapi_device"), rcmd.index("-i"))
        self.assertEqual(rcmd.count("-vf"), 1)
        self.assertIn("scale=320:240,format=nv12,hwupload", rcmd[rcmd.index("-vf") + 1])

    def test_detect_capabilities_requires_dri_node_for_vaapi(self):
        from customs import hwaccel

        hwaccel._cached_capabilities = None
        fake_res = MagicMock(returncode=0, stdout=" V..... h264_vaapi\n")
        with patch.object(hwaccel, "CACHE_FILE", self.dir_path / "missing_hwcache.json"), \
             patch("subprocess.run", return_value=fake_res), \
             patch("customs.hwaccel.Path.exists", return_value=False):
            caps = hwaccel.detect_capabilities(force_refresh=True)
        self.assertFalse(caps["vaapi"])
        hwaccel._cached_capabilities = None


if __name__ == "__main__":
    unittest.main()
