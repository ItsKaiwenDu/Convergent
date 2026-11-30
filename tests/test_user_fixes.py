import os
import sys
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from rich.console import Console

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import convergent
from convergent import Converter
from customs import console as console_mod
from customs import file_process, shortcut
from modules import combine, resize


def _make_sample_png(path: Path, width: int = 32, height: int = 24) -> Path:
    if shutil.which("magick"):
        subprocess.run(
            ["magick", "-size", f"{width}x{height}", "xc:steelblue", str(path)],
            check=True,
            capture_output=True,
        )
        return path
    import zlib
    def chunk(kind, data):
        return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))
    raw_row = b"\x00" + (b"\x10\x80\xff" * width)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw_row * height))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)
    return path


def _make_sample_mov(path: Path, width: int = 320, height: int = 240, fps: int = 15, rotate: int = 0) -> Path:
    cmd = ["ffmpeg"]
    if rotate:
        cmd += ["-display_rotation", str(rotate)]
    cmd += [
        "-f", "lavfi",
        "-i", f"color=c=blue:s={width}x{height}:r={fps}:d=0.4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-metadata", "comment=sample_meta",
        "-y", "-loglevel", "error", str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


def _make_sample_pdf(path: Path, pages: int = 2) -> Path:
    subprocess.run(
        [
            "gs", "-sDEVICE=pdfwrite", "-dDEVICEWIDTHPOINTS=200", "-dDEVICEHEIGHTPOINTS=300",
            f"-sOutputFile={path}", "-dBATCH", "-dNOPAUSE",
            "-c", " ".join(["showpage"] * pages),
        ],
        check=True,
        capture_output=True,
    )
    return path


class TestUserReportedFixes(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir_path = Path(self.temp_dir.name)
        self.conv = Converter()

    def tearDown(self):
        self.temp_dir.cleanup()

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "FFmpeg/ffprobe required")
    def test_resize_ignores_appledouble_and_resizes_ipad_aspect_to_16_9(self):
        src_dir = self.dir_path / "ipad_clips"
        src_dir.mkdir()
        real_mov = _make_sample_mov(src_dir / "Local3.mov", width=320, height=240)
        apple_double = src_dir / "._Local3.mov"
        apple_double.write_bytes(b"\x00\x05\x16\x07\x00\x02\x00\x00" + b"\x00" * 64)
        (src_dir / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        # Method=4 (Skip scaling), Aspect=1 (16:9), FPS=1 (Default), Strip=2 (No), Dest="" (same folder)
        chars = ["4", "1", "1", "2"]
        inputs = [""]

        with patch("modules.resize.ensure_dependencies", return_value=True), \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
             patch("modules.resize.prompt_move_files"):
            ok = resize.resize_media(
                [str(src_dir)],
                self.conv,
                test_console,
                get_char=lambda p="": chars.pop(0),
                get_input=lambda p="": inputs.pop(0),
            )

        self.assertTrue(ok)
        output_text = out_io.getvalue()
        self.assertNotIn("._Local3.mov", output_text)
        self.assertNotIn("Could not determine original dimensions", output_text)
        self.assertIn("1 resized, 0 failed", output_text.replace("✓ ", "").replace("✗ ", ""))

        resized_mov = src_dir / "Local3_resized.mov"
        self.assertTrue(resized_mov.exists())
        w, h = resize.get_video_dimensions(resized_mov)
        self.assertEqual((w, h), (320, 180))

        # Verify rotated iPad recording also computes 16:9 cleanly
        rot_mov = _make_sample_mov(self.dir_path / "portrait_rot.mov", width=320, height=240, rotate=90)
        w_orig, h_orig = resize.get_video_dimensions(rot_mov)
        self.assertEqual((w_orig, h_orig), (240, 320))
        _, rot_ok, rot_err, _ = resize.resize_single_file(rot_mov, method="4", scale_val=None, target_aspect="1")
        self.assertTrue(rot_ok, rot_err)
        rot_out = self.dir_path / "portrait_rot_resized.mov"
        self.assertTrue(rot_out.exists())
        w_out, h_out = resize.get_video_dimensions(rot_out)
        self.assertEqual((w_out, h_out), (240, 136))

    @unittest.skipUnless(
        bool((sys.platform == "darwin" and shutil.which("sips")) or shutil.which("magick") or shutil.which("convert")),
        "ImageMagick or sips required",
    )
    def test_appledouble_ignored_across_discovery_and_batch(self):
        src_dir = self.dir_path / "mixed"
        src_dir.mkdir()
        _make_sample_png(src_dir / "real.png")
        (src_dir / "._real.png").write_bytes(b"\x00\x05\x16\x07" + b"\x00" * 32)
        (src_dir / ".DS_Store").write_bytes(b"ds")

        has_file, has_dir, exts = shortcut.inspect_paths([str(src_dir)])
        self.assertTrue(has_dir)
        self.assertEqual(exts, {"png"})

        # Only ._file in directory -> no supported extensions detected
        only_ad_dir = self.dir_path / "only_ad"
        only_ad_dir.mkdir()
        (only_ad_dir / "._ghost.mov").write_bytes(b"\x00\x05\x16\x07")
        _, _, ghost_exts = shortcut.inspect_paths([str(only_ad_dir)])
        self.assertEqual(ghost_exts, set())

        # Batch process skips ._real.png
        out_dir = self.dir_path / "out_jpg"
        with patch.object(self.conv, "prepare_conversion", return_value=True):
            converted = self.conv.process(
                ["PNG"], "JPG", [str(src_dir)],
                output_dir=str(out_dir), overwrite=True, interactive=False, use_cache=False,
            )
        self.assertEqual(len(converted), 1)
        self.assertTrue((out_dir / "real.jpg").exists())
        self.assertFalse((out_dir / "._real.jpg").exists())

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "FFmpeg/ffprobe required")
    def test_resize_skip_scaling_and_aspect_allows_fps_and_metadata_strip(self):
        vid = _make_sample_mov(self.dir_path / "clip.mov", width=320, height=240, fps=15)
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        # Method=4 (Skip), Aspect=5 (Skip), FPS=2 (30 FPS), Strip=1 (Yes), Dest="" (same folder)
        chars = ["4", "5", "2", "1"]
        inputs = [""]

        with patch("modules.resize.ensure_dependencies", return_value=True), \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
             patch("modules.resize.prompt_move_files"):
            ok = resize.resize_media(
                [str(vid)],
                self.conv,
                test_console,
                get_char=lambda p="": chars.pop(0),
                get_input=lambda p="": inputs.pop(0),
            )

        self.assertTrue(ok)
        out_text = out_io.getvalue()
        self.assertNotIn("No changes selected", out_text)
        self.assertIn("Select FPS:", out_text)
        self.assertIn("Strip metadata (EXIF/IPTC) for privacy?", out_text)

        resized_vid = self.dir_path / "clip_resized.mov"
        self.assertTrue(resized_vid.exists())
        probe_fps = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=r_frame_rate", "-of", "default=noprint_wrappers=1:nokey=1",
                str(resized_vid),
            ],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("30", probe_fps.stdout)
        probe_meta = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format_tags=comment",
                "-of", "default=noprint_wrappers=1:nokey=1", str(resized_vid),
            ],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(probe_meta.stdout.strip(), "")

    @unittest.skipUnless(bool(shutil.which("magick")), "ImageMagick required")
    def test_resize_no_actual_modifications_reports_done_same_file(self):
        img = _make_sample_png(self.dir_path / "photo.png", width=64, height=48)
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        # Method=4 (Skip), Aspect=5 (Skip), Strip=2 (No), Dest="" (same folder)
        chars = ["4", "5", "2", " "]
        inputs = [""]

        with patch("modules.resize.ensure_dependencies", return_value=True), \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", side_effect=lambda p="": chars.pop(0)), \
             patch("modules.resize.prompt_move_files") as mock_post:
            ok = resize.resize_media(
                [str(img)],
                self.conv,
                test_console,
                get_char=lambda p="": chars.pop(0),
                get_input=lambda p="": inputs.pop(0),
            )

        self.assertTrue(ok)
        out_text = out_io.getvalue()
        self.assertIn("same file", out_text)
        self.assertIn("1 resized", out_text)
        self.assertFalse((self.dir_path / "photo_resized.png").exists())
        self.assertTrue(img.exists())
        mock_post.assert_not_called()

        # When a distinct destination folder IS provided with no modifications, file is copied there
        dest_dir = self.dir_path / "copied_dest"
        chars2 = ["4", "5", "2"]
        inputs2 = [str(dest_dir)]
        with patch("modules.resize.ensure_dependencies", return_value=True), \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", side_effect=lambda p="": chars2.pop(0)), \
             patch("modules.resize.prompt_move_files") as mock_post2:
            ok2 = resize.resize_media(
                [str(img)],
                self.conv,
                test_console,
                get_char=lambda p="": chars2.pop(0),
                get_input=lambda p="": inputs2.pop(0),
            )
        self.assertTrue(ok2)
        self.assertTrue((dest_dir / "photo.png").exists())
        mock_post2.assert_called_once()

    def test_prompt_destination_and_post_options_no_move(self):
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        # Blank returns None (same folder)
        res_blank = console_mod.prompt_destination(
            console_obj=test_console,
            get_input_func=lambda p="": "",
            flush_stdin_func=lambda: None,
        )
        self.assertIsNone(res_blank)
        output_text = out_io.getvalue()
        self.assertIn("Enter destination folder path:", output_text)
        self.assertIn("Leave blank for same folder", output_text)

        # File path is rejected and re-prompts until valid dir
        existing_file = self.dir_path / "not_a_dir.txt"
        existing_file.write_text("hi")
        valid_dest = self.dir_path / "valid_dest"
        prompts = [str(existing_file), str(valid_dest)]
        res_valid = console_mod.prompt_destination(
            console_obj=test_console,
            get_input_func=lambda p="": prompts.pop(0),
            flush_stdin_func=lambda: None,
        )
        self.assertEqual(Path(res_valid), valid_dest)
        self.assertIn("is a file, not a folder", " ".join(out_io.getvalue().split()))

        # Post-Convert Options no longer shows "Move converted files"
        post_io = StringIO()
        post_console = Console(file=post_io, force_terminal=False)
        out_file = self.dir_path / "converted.jpg"
        out_file.touch()
        orig_file = self.dir_path / "orig.png"
        orig_file.touch()
        file_process.prompt_move_files(
            post_console,
            get_char=lambda p="": "\n",
            get_input=lambda p="": "",
            file_paths=[out_file],
            original_files=[orig_file],
        )
        post_text = post_io.getvalue()
        self.assertIn("Delete original files", post_text)
        self.assertIn("Undo", post_text)
        self.assertIn("Quit", post_text)
        self.assertNotIn("Move converted files", post_text)

    @unittest.skipUnless(
        bool((sys.platform == "darwin" and shutil.which("sips")) or shutil.which("magick") or shutil.which("convert")),
        "ImageMagick or sips required",
    )
    def test_destination_before_operation_for_all_options(self):
        # 1. Convert -> custom destination
        png_file = _make_sample_png(self.dir_path / "sample.png")
        convert_dest = self.dir_path / "convert_dest"
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        with patch("convergent.ensure_dependencies", return_value=True), \
             patch("convergent.prompt_move_files") as mock_post, \
             patch("convergent.flush_stdin"):
            ok = convergent.handle_convert(
                self.conv, "2", [str(png_file)], test_console,
                get_char=lambda p="": "6",  # JPG in Image targets
                get_choice=lambda p="", choices=None: next(k for k, v in choices.items() if v == "JPG"),
                get_input=lambda p="": str(convert_dest),
                prompt_fps=lambda: ("success", None),
                prompt_bitrate=lambda: ("success", None),
                prompt_strip_metadata=lambda: ("success", False),
                check_and_prompt_md_pdf=lambda *a, **k: None,
                time=MagicMock(),
            )
        self.assertTrue(ok)
        self.assertTrue((convert_dest / "sample.jpg").exists())
        mock_post.assert_called_once()

        # 2. Combine TXT -> custom destination
        t1 = self.dir_path / "a.txt"
        t2 = self.dir_path / "b.txt"
        t1.write_text("one\n")
        t2.write_text("two\n")
        combine_dest = self.dir_path / "combine_dest"
        combine_inputs = ["c", "merged.txt", str(combine_dest)]
        with patch("modules.combine.console", test_console), \
             patch("modules.combine.get_input", side_effect=lambda p="": combine_inputs.pop(0)), \
             patch("modules.combine.flush_stdin"):
            merged = combine.combine_txt([str(t1), str(t2)], interactive=True)
        self.assertEqual(Path(merged).resolve(), (combine_dest / "merged.txt").resolve())
        self.assertTrue((combine_dest / "merged.txt").exists())

        # 3. Compress + Decompress -> custom destination
        compress_dest = self.dir_path / "compress_dest"
        comp_chars = ["6", "n"]  # zip, no password
        comp_inputs = ["my_archive", str(compress_dest)]
        with patch("convergent.ensure_dependencies", return_value=True), \
             patch("convergent.prompt_move_files"), \
             patch("convergent.flush_stdin"):
            comp_ok = convergent.handle_compress(
                self.conv, [str(t1)], test_console,
                get_char=lambda p="": comp_chars.pop(0),
                get_input=lambda p="": comp_inputs.pop(0),
                time=MagicMock(),
            )
        self.assertTrue(comp_ok)
        archive_path = compress_dest / "my_archive.zip"
        self.assertTrue(archive_path.exists())

        decomp_dest = self.dir_path / "decomp_dest"
        with patch("convergent.ensure_dependencies", return_value=True), \
             patch("convergent.prompt_move_files"):
            decomp_ok = convergent.handle_decompress(
                self.conv, [str(archive_path)], test_console,
                get_char=lambda p="": "\n",
                get_input=lambda p="": str(decomp_dest),
                flush_stdin=lambda: None,
                clean_paths=console_mod.clean_paths,
            )
        self.assertTrue(decomp_ok)
        self.assertTrue((decomp_dest / "a.txt").exists())

        # 4. OCR + STT -> custom destination forwarded to conv.process
        ocr_dest = self.dir_path / "ocr_dest"
        with patch.object(self.conv, "process", return_value=[ocr_dest / "sample.txt"]) as mock_ocr, \
             patch("convergent.prompt_move_files"), \
             patch("convergent.flush_stdin"):
            ocr_ok = convergent.handle_ocr(
                self.conv, [str(png_file)], test_console,
                get_char=lambda p="": "1",
                get_input=lambda p="": str(ocr_dest),
                time=MagicMock(),
            )
        self.assertTrue(ocr_ok)
        self.assertEqual(mock_ocr.call_args[1]["output_dir"], str(ocr_dest))

        stt_dest = self.dir_path / "stt_dest"
        stt_chars = ["1", "1"]
        with patch.object(self.conv, "process", return_value=[stt_dest / "clip.txt"]) as mock_stt, \
             patch("convergent.prompt_move_files"), \
             patch("convergent.flush_stdin"):
            stt_ok = convergent.handle_stt(
                self.conv, [str(self.dir_path / "clip.mp3")], test_console,
                get_char=lambda p="": stt_chars.pop(0),
                get_input=lambda p="": str(stt_dest),
                time=MagicMock(),
            )
        self.assertTrue(stt_ok)
        self.assertEqual(mock_stt.call_args[1]["output_dir"], str(stt_dest))

    @unittest.skipUnless(bool(shutil.which("gs")), "Ghostscript required")
    def test_split_to_custom_destination_real_pdf(self):
        pdf_file = _make_sample_pdf(self.dir_path / "book.pdf", pages=2)
        split_dest = self.dir_path / "split_out"
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        with patch("convergent.ensure_dependencies", return_value=True), \
             patch("convergent.prompt_move_files"), \
             patch("convergent.flush_stdin"), \
             patch("modules.split.console", test_console), \
             patch("modules.split.get_char", return_value="1"):
            ok = convergent.handle_split(
                self.conv, [str(pdf_file)], test_console,
                get_char=lambda p="": "1",
                get_input=lambda p="": str(split_dest),
            )

        self.assertTrue(ok)
        self.assertTrue((split_dest / "page_001.pdf").exists())
        self.assertTrue((split_dest / "page_002.pdf").exists())

    @unittest.skipUnless(bool(shutil.which("ffmpeg") and shutil.which("magick")), "FFmpeg and ImageMagick required")
    def test_resize_skip_scaling_and_aspect_image_strip_and_video_noop(self):
        # 1. Image Skip+Skip -> Strip metadata only
        img = self.dir_path / "with_exif.jpg"
        subprocess.run(
            ["magick", "-size", "64x48", "xc:red", "-set", "exif:ImageDescription", "SecretLocation", str(img)],
            check=True, capture_output=True,
        )
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)
        chars_img = ["4", "5", "1"]  # Skip method, Skip aspect, Strip=Yes
        inputs_img = [""]
        with patch("modules.resize.ensure_dependencies", return_value=True), \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", side_effect=lambda p="": chars_img.pop(0)), \
             patch("modules.resize.prompt_move_files"):
            ok_img = resize.resize_media(
                [str(img)], self.conv, test_console,
                get_char=lambda p="": chars_img.pop(0),
                get_input=lambda p="": inputs_img.pop(0),
            )
        self.assertTrue(ok_img)
        stripped_img = self.dir_path / "with_exif_resized.jpg"
        self.assertTrue(stripped_img.exists())
        exif_check = subprocess.run(
            ["magick", "identify", "-format", "%[exif:ImageDescription]", str(stripped_img)],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(exif_check.stdout.strip(), "")

        # 2. Video Skip+Skip + Default FPS + No strip -> done (same file)
        vid = _make_sample_mov(self.dir_path / "noop_vid.mov", width=320, height=180, fps=24)
        out_io2 = StringIO()
        test_console2 = Console(file=out_io2, force_terminal=False)
        chars_vid = ["4", "5", "1", "2", " "]  # Skip, Skip, Default FPS, No strip, press key
        inputs_vid = [""]
        with patch("modules.resize.ensure_dependencies", return_value=True), \
             patch("customs.console.console", test_console2), \
             patch("customs.console.get_char", side_effect=lambda p="": chars_vid.pop(0)), \
             patch("modules.resize.prompt_move_files") as mock_post:
            ok_vid = resize.resize_media(
                [str(vid)], self.conv, test_console2,
                get_char=lambda p="": chars_vid.pop(0),
                get_input=lambda p="": inputs_vid.pop(0),
            )
        self.assertTrue(ok_vid)
        self.assertIn("same file", out_io2.getvalue())
        self.assertFalse((self.dir_path / "noop_vid_resized.mov").exists())
        mock_post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
