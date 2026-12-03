import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from rich.console import Console

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from convergent import Converter, clean_paths
from customs.file_process import (
    FORMAT_REGISTRY,
    get_expected_output_path,
    process_single_file,
    save_failed_run,
    load_failed_run,
    clear_failed_run,
    process,
)


class TestFileProcess(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir_path = Path(self.temp_dir.name)
        self.console = Console(file=StringIO(), force_terminal=False)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_clean_paths_empty(self):
        self.assertEqual(clean_paths(""), [])
        self.assertEqual(clean_paths(None), [])
        self.assertEqual(clean_paths([]), [])

    def test_clean_paths_stdin(self):
        self.assertEqual(clean_paths("-"), ["-"])

    def test_clean_paths_quoted_and_spaces(self):
        # Existing file with space in path
        test_file = self.dir_path / "My Photo 2026.jpg"
        test_file.write_bytes(b"data")
        self.assertEqual(clean_paths(str(test_file)), [str(test_file)])

        # Quoted strings
        raw = f"'{self.dir_path}/a.jpg' '{self.dir_path}/b.jpg'"
        cleaned = clean_paths(raw)
        self.assertEqual(len(cleaned), 2)
        self.assertEqual(cleaned[0], f"{self.dir_path}/a.jpg")
        self.assertEqual(cleaned[1], f"{self.dir_path}/b.jpg")

    def test_format_registry_integrity(self):
        conv = Converter()
        self.assertGreater(len(FORMAT_REGISTRY), 20)

        for fd in FORMAT_REGISTRY:
            self.assertEqual(fd.name, fd.name.upper(), f"Format name {fd.name} should be uppercase")
            self.assertIn(fd.category_id, ["2", "3", "4", "5"], f"Invalid category ID for {fd.name}")
            self.assertGreater(len(fd.targets), 0, f"Targets should not be empty for {fd.name}")
            self.assertNotEqual(fd.name, "JPEG", "JPEG should not exist as a registered format")
            self.assertNotIn("JPEG", fd.targets, f"JPEG should not be in targets for {fd.name}")
            self.assertNotEqual(fd.name, "TIFF", "TIFF should not exist as a registered format")
            self.assertNotIn("TIFF", fd.targets, f"TIFF should not be in targets for {fd.name}")
            # Ensure handler method exists on Converter
            self.assertTrue(
                hasattr(conv, fd.handler_method),
                f"Converter is missing handler method '{fd.handler_method}' for {fd.name}"
            )
        self.assertNotIn("JPEG", conv.formats)
        self.assertNotIn("TIFF", conv.formats)
        self.assertIn("TIF", conv.formats)
        self.assertIn("HTML", conv.formats)
        self.assertEqual(conv.formats["HTML"], ["PDF", "MD", "TXT", "DOCX", "RTF"])
        self.assertIn("HTML", conv.formats["DOCX"])
        self.assertIn("HTML", conv.formats["PPTX"])
        self.assertIn("HTML", conv.formats["RTF"])
        self.assertIn("HTML", conv.formats["MD"])
        self.assertIn("TXT", conv.formats)
        self.assertEqual(conv.formats["TXT"], ["PDF", "HTML", "DOCX", "MD", "RTF"])

    def test_expected_output_path_resolution(self):
        pdf_file = self.dir_path / "report.pdf"
        img_file = self.dir_path / "photo.jpg"

        # PDF -> Image outputs to _images folder
        self.assertEqual(
            get_expected_output_path(pdf_file, "JPG"),
            self.dir_path / "report_images"
        )
        self.assertEqual(
            get_expected_output_path(pdf_file, "PNG"),
            self.dir_path / "report_images"
        )
        self.assertEqual(
            get_expected_output_path(pdf_file, "TIF"),
            self.dir_path / "report_images"
        )

        # PDF -> OCR (TXT/MD/DOCX) outputs to a single file
        self.assertEqual(
            get_expected_output_path(pdf_file, "TXT"),
            self.dir_path / "report.txt"
        )
        self.assertEqual(
            get_expected_output_path(pdf_file, "MD"),
            self.dir_path / "report.md"
        )
        self.assertEqual(
            get_expected_output_path(pdf_file, "DOCX"),
            self.dir_path / "report.docx"
        )

        # Standard file conversion
        self.assertEqual(
            get_expected_output_path(img_file, "PNG"),
            self.dir_path / "photo.png"
        )

    def test_failed_run_lifecycle(self):
        test_failed_file = self.dir_path / ".convergent_failed.json"
        with patch("customs.file_process.FAILED_RUN_FILE", test_failed_file):
            self.assertIsNone(load_failed_run())

            failed_p1 = self.dir_path / "f1.jpg"
            failed_p2 = self.dir_path / "f2.jpg"
            failed_p1.touch()
            failed_p2.touch()

            save_failed_run(
                failed_files=[failed_p1, failed_p2],
                source_formats=["JPG"],
                target_format="PNG",
                fps=30,
                bitrate="192k",
                strip_metadata=True,
                use_cache=True,
            )

            loaded = load_failed_run()
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded["paths"]), 2)
            self.assertEqual(loaded["target_format"], "PNG")
            self.assertEqual(loaded["fps"], 30)
            self.assertEqual(loaded["bitrate"], "192k")
            self.assertTrue(loaded["strip_metadata"])
            self.assertTrue(loaded["use_cache"])

            clear_failed_run()
            self.assertIsNone(load_failed_run())
            self.assertFalse(test_failed_file.exists())

    def test_process_single_file_unsupported_target(self):
        conv = Converter()
        src_file = self.dir_path / "test.docx"
        src_file.touch()

        # DOCX only converts to PDF
        fname, success, err, dur = process_single_file(conv, src_file, "MP4")
        self.assertFalse(success)
        self.assertIn("Target MP4 not supported for DOCX", err)
        self.assertGreaterEqual(dur, 0.0)

    def test_process_single_file_same_format(self):
        conv = Converter()
        src_file = self.dir_path / "test.png"
        src_file.touch()

        fname, success, msg, dur = process_single_file(conv, src_file, "PNG")
        self.assertTrue(success)
        self.assertIn("Skipped (Same format)", msg)

    def test_process_single_file_with_mock_handler(self):
        conv = MagicMock()
        conv.formats = {"JPG": ["PNG"]}
        conv.convert_image.return_value = (True, "")

        src_file = self.dir_path / "test.jpg"
        src_file.touch()

        fname, success, err, dur = process_single_file(conv, src_file, "PNG", strip_metadata=True)
        self.assertTrue(success)
        self.assertEqual(err, "")
        conv.convert_image.assert_called_once()

    def test_process_batch_discovery_and_cache(self):
        conv = MagicMock()
        conv.formats = {"JPG": ["PNG"]}
        conv.convert_image.return_value = (True, "")

        f1 = self.dir_path / "1.jpg"
        f2 = self.dir_path / "2.jpg"
        f_other = self.dir_path / "readme.txt"
        f1.write_bytes(b"image 1")
        f2.write_bytes(b"image 2")
        f_other.write_bytes(b"text")

        def mock_get_char():
            return "1"

        # Batch process without cache
        res = process(
            conv=conv,
            console=self.console,
            get_char=mock_get_char,
            source_formats=["JPG"],
            target_format="PNG",
            paths=[str(self.dir_path)],
            overwrite=True,
            use_cache=False,
            interactive=False,
        )

        self.assertEqual(len(res), 2)
        out_names = [p.name for p in res]
        self.assertIn("1.png", out_names)
        self.assertIn("2.png", out_names)

    def test_collision_policy_skip(self):
        conv = MagicMock()
        conv.formats = {"JPG": ["PNG"]}

        src_file = self.dir_path / "photo.jpg"
        existing_out = self.dir_path / "photo.png"
        src_file.write_bytes(b"jpg content")
        existing_out.write_bytes(b"existing png content")

        def mock_get_char():
            return "s"

        res = process(
            conv=conv,
            console=self.console,
            get_char=mock_get_char,
            source_formats=["JPG"],
            target_format="PNG",
            paths=[str(src_file)],
            overwrite=False,
            skip=True,
            use_cache=False,
            interactive=False,
        )

        # Existing output was skipped, no conversion performed
        self.assertEqual(res, [])
        self.assertEqual(existing_out.read_bytes(), b"existing png content")
        conv.convert_image.assert_not_called()

    def test_collision_policy_overwrite(self):
        conv = MagicMock()
        conv.formats = {"JPG": ["PNG"]}

        src_file = self.dir_path / "photo.jpg"
        existing_out = self.dir_path / "photo.png"
        src_file.write_bytes(b"jpg content")
        existing_out.write_bytes(b"old content")

        def mock_convert(src, target_ext, **kwargs):
            existing_out.write_bytes(b"new overwritten content")
            return True, ""

        conv.convert_image.side_effect = mock_convert

        def mock_get_char():
            return "o"

        res = process(
            conv=conv,
            console=self.console,
            get_char=mock_get_char,
            source_formats=["JPG"],
            target_format="PNG",
            paths=[str(src_file)],
            overwrite=True,
            skip=False,
            use_cache=False,
            interactive=False,
        )

        self.assertEqual(len(res), 1)
        self.assertEqual(res[0], existing_out)
        self.assertEqual(existing_out.read_bytes(), b"new overwritten content")

    def test_pdf_ocr_batch_output_discovery(self):
        conv = MagicMock()
        conv.formats = {"PDF": ["TXT", "MD", "DOCX", "JPG", "PNG"]}

        src_pdf = self.dir_path / "scan.pdf"
        src_pdf.write_bytes(b"%PDF-1.4 dummy")
        expected_txt = self.dir_path / "scan.txt"

        def mock_convert_pdf(src, target_ext, **kwargs):
            expected_txt.write_text("Extracted OCR text")
            return True, ""

        conv.convert_pdf.side_effect = mock_convert_pdf

        def mock_get_char():
            return "1"

        res = process(
            conv=conv,
            console=self.console,
            get_char=mock_get_char,
            source_formats=["PDF"],
            target_format="TXT",
            paths=[str(src_pdf)],
            overwrite=True,
            use_cache=False,
            interactive=False,
            ocr=True,
        )

        self.assertEqual(len(res), 1)
        # Must discover scan.txt and NOT scan_images
        self.assertEqual(res[0], expected_txt)
        self.assertTrue(expected_txt.exists())


    def test_large_noninteractive_batch_never_reads_input(self):
        conv = Converter()
        files = [self.dir_path / f"photo{i}.png" for i in range(51)]
        for f in files:
            f.touch()
        prompt = MagicMock(side_effect=AssertionError("Unexpected prompt"))
        with patch.object(conv, "prepare_conversion", return_value=True), \
             patch("customs.file_process.process_single_file", side_effect=lambda c, f, *a: (f.name, True, "", 0)), \
             patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            outputs = process(conv, self.console, prompt, ["PNG"], "JPG", files,
                              interactive=False, use_cache=False, jobs=2)
        self.assertEqual(len(outputs), 51)
        prompt.assert_not_called()

    def test_noninteractive_collision_defaults_to_preserving_outputs(self):
        conv = Converter()
        src = self.dir_path / "photo.png"
        src.write_bytes(b"source")
        dst = src.with_suffix(".jpg")
        dst.write_bytes(b"original")
        prompt = MagicMock(side_effect=AssertionError("Unexpected prompt"))
        with patch("customs.file_process.process_single_file") as convert, \
             patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            result = process(conv, self.console, prompt, ["PNG"], "JPG", [src],
                             interactive=False, use_cache=False)
        self.assertEqual(result, [])
        self.assertEqual(dst.read_bytes(), b"original")
        convert.assert_not_called()
        prompt.assert_not_called()

    def test_saved_retry_preserves_all_conversion_settings(self):
        from customs.file_process import retry_options
        src = self.dir_path / "audio.wav"
        src.touch()
        options = dict(fps="30", bitrate="192k", md_pdf_mode="raw", strip_metadata=True,
                       use_cache=False, ocr=True, stt=True, model="turbo", language="zh",
                       hwaccel="none", dpi=150)
        with patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            save_failed_run([src], ["WAV"], "TXT", **options)
            self.assertEqual(retry_options(load_failed_run()), options)
        legacy = retry_options({"fps": "60"})
        self.assertEqual(legacy["fps"], "60")
        self.assertEqual(legacy["model"], "base")
        self.assertEqual(legacy["hwaccel"], "auto")
        self.assertFalse(legacy["stt"])

    def test_immediate_retry_preserves_model_language_dpi_and_acceleration(self):
        conv = Converter()
        src = self.dir_path / "audio.wav"
        src.touch()
        with patch.object(conv, "prepare_conversion", return_value=True), \
             patch("customs.file_process.process_single_file", side_effect=[(src.name, False, "failed", 0), (src.name, True, "", 0)]) as convert, \
             patch("customs.file_process.sys.stdin.isatty", return_value=True), \
             patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            outputs = process(conv, self.console, lambda _: "y", ["WAV"], "TXT", [src],
                              interactive=True, use_cache=False, stt=True, model="tiny",
                              language="es", hwaccel="none", dpi=150)
        self.assertEqual(len(outputs), 1)
        self.assertEqual(convert.call_count, 2)
        for call in convert.call_args_list:
            self.assertEqual(call.args[7:], (False, True, "tiny", "es", "none", 150))

    @unittest.skipUnless(bool(shutil.which("magick")), "ImageMagick required")
    def test_case_insensitive_same_file_no_false_collision_and_strip_metadata_real(self):
        conv = Converter()
        src = self.dir_path / "IMG_1288.JPG"
        subprocess.run(
            ["magick", "-size", "64x64", "xc:red", "-set", "exif:ImageDescription", "Secret", str(src)],
            check=True,
            capture_output=True,
        )
        prompt = MagicMock(side_effect=AssertionError("Should not prompt collision on same file"))
        success_map = {}
        with patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            outputs = process(
                conv,
                self.console,
                prompt,
                ["JPG"],
                "JPG",
                [src],
                strip_metadata=True,
                interactive=True,
                use_cache=False,
                success_map=success_map,
            )
        prompt.assert_not_called()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(success_map, {})
        self.assertEqual([p.name for p in self.dir_path.iterdir()], ["IMG_1288.JPG"])
        exif = subprocess.run(
            ["magick", "identify", "-format", "%[exif:ImageDescription]", str(src)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(exif.stdout.strip(), "")

    @unittest.skipUnless(bool(shutil.which("magick")), "ImageMagick required")
    def test_keep_all_saves_duplicate_outputs_without_deleting_on_cleanup(self):
        conv = Converter()
        src_dir = self.dir_path / "src"
        dest_dir = self.dir_path / "dest"
        src_dir.mkdir()
        dest_dir.mkdir()

        src1 = src_dir / "IMG_1288.JPG"
        src2 = src_dir / "IMG_1289.JPG"
        subprocess.run(["magick", "-size", "64x64", "xc:red", str(src1)], check=True, capture_output=True)
        subprocess.run(["magick", "-size", "64x64", "xc:green", str(src2)], check=True, capture_output=True)

        existing1 = dest_dir / "IMG_1288.jpg"
        existing2 = dest_dir / "IMG_1289.jpg"
        existing1.write_bytes(b"existing-1")
        existing2.write_bytes(b"existing-2")

        chars = ["K"]
        with patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            outputs = process(
                conv,
                self.console,
                lambda _="": chars.pop(0),
                ["JPG"],
                "JPG",
                [src1, src2],
                output_dir=str(dest_dir),
                interactive=True,
                use_cache=False,
            )

        self.assertEqual(existing1.read_bytes(), b"existing-1")
        self.assertEqual(existing2.read_bytes(), b"existing-2")
        dup1 = dest_dir / "IMG_1288 (1).jpg"
        dup2 = dest_dir / "IMG_1289 (1).jpg"
        self.assertTrue(dup1.exists())
        self.assertTrue(dup2.exists())
        self.assertGreater(dup1.stat().st_size, 0)
        self.assertGreater(dup2.stat().st_size, 0)
        self.assertEqual(len(outputs), 2)
        self.assertEqual(sorted(p.name for p in src_dir.iterdir()), ["IMG_1288.JPG", "IMG_1289.JPG"])

    @unittest.skipUnless(bool(shutil.which("magick")), "ImageMagick required")
    def test_keep_both_same_folder_different_source_ext_saves_file_real(self):
        conv = Converter()
        existing = self.dir_path / "IMG_1300.jpg"
        existing.write_bytes(b"existing-jpg")
        src_png = self.dir_path / "IMG_1300.PNG"
        subprocess.run(["magick", "-size", "48x48", "xc:blue", str(src_png)], check=True, capture_output=True)

        chars = ["k"]
        with patch("customs.file_process.FAILED_RUN_FILE", self.dir_path / "failed.json"):
            outputs = process(
                conv,
                self.console,
                lambda _="": chars.pop(0),
                ["PNG"],
                "JPG",
                [src_png],
                interactive=True,
                use_cache=False,
            )

        self.assertEqual(existing.read_bytes(), b"existing-jpg")
        dup = self.dir_path / "IMG_1300 (1).jpg"
        self.assertTrue(dup.exists())
        self.assertGreater(dup.stat().st_size, 0)
        self.assertEqual(outputs, [dup])


if __name__ == "__main__":
    unittest.main()
