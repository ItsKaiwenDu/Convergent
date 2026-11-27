import os
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
from io import StringIO
from rich.console import Console

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Convergent import Converter, prompt_paths
from customs import shortcut
from modules import combine


class TestCLIFlow(unittest.TestCase):
    def setUp(self):
        for target in ("Convergent.ensure_dependencies", "modules.resize.ensure_dependencies"):
            dependency_patch = patch(target, return_value=True)
            dependency_patch.start()
            self.addCleanup(dependency_patch.stop)
        self.conv = Converter()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_inspect_paths_single_file(self):
        f = self.test_dir / "video.mp4"
        f.touch()
        has_file, has_dir, exts = shortcut.inspect_paths([str(f)])
        self.assertTrue(has_file)
        self.assertFalse(has_dir)
        self.assertEqual(exts, {"mp4"})

    def test_inspect_paths_compound_archive(self):
        f = self.test_dir / "archive.tar.gz"
        f.touch()
        has_file, has_dir, exts = shortcut.inspect_paths([str(f)])
        self.assertTrue(has_file)
        self.assertFalse(has_dir)
        self.assertIn("tar.gz", exts)

    def test_inspect_paths_directory(self):
        f1 = self.test_dir / "image.jpg"
        f2 = self.test_dir / "doc.pdf"
        f1.touch()
        f2.touch()
        has_file, has_dir, exts = shortcut.inspect_paths([str(self.test_dir)])
        self.assertFalse(has_file)
        self.assertTrue(has_dir)
        self.assertEqual(exts, {"jpg", "pdf"})

    def test_applicable_entries_for_mp4_file(self):
        f = self.test_dir / "test.mp4"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(f)])
        operations = [e["operation"] for e in entries]

        # MP4 should support Combine, Split, Resize, Video Convert, Compress, STT
        self.assertIn("combine", operations)
        self.assertIn("split", operations)
        self.assertIn("resize", operations)
        self.assertIn("convert", operations)
        self.assertIn("compress", operations)
        self.assertIn("stt", operations)

        # Should NOT support Decompress, OCR
        self.assertNotIn("decompress", operations)
        self.assertNotIn("ocr", operations)

        # Consecutive 0-based indexing
        expected_keys = [str(i) for i in range(len(entries))]
        actual_keys = [e["key"] for e in entries]
        self.assertEqual(actual_keys, expected_keys)

    def test_applicable_entries_for_mov_file(self):
        f = self.test_dir / "test.mov"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(f)])
        operations = [e["operation"] for e in entries]

        # MOV should support Resize, Video Convert, Compress, STT
        self.assertIn("resize", operations)
        self.assertIn("convert", operations)
        self.assertIn("compress", operations)
        self.assertIn("stt", operations)

        # Should NOT support Decompress, OCR
        self.assertNotIn("decompress", operations)
        self.assertNotIn("ocr", operations)

        # Consecutive 0-based indexing
        expected_keys = [str(i) for i in range(len(entries))]
        actual_keys = [e["key"] for e in entries]
        self.assertEqual(actual_keys, expected_keys)

    def test_applicable_entries_for_heic_file(self):
        f = self.test_dir / "photo.heic"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(f)])
        operations = [e["operation"] for e in entries]

        # HEIC should support Resize, Image Convert, Compress, OCR
        self.assertIn("resize", operations)
        self.assertIn("convert", operations)
        self.assertIn("compress", operations)
        self.assertIn("ocr", operations)

        # Should NOT support Combine, Split, Video, Audio, Decompress, STT
        self.assertNotIn("combine", operations)
        self.assertNotIn("split", operations)
        self.assertNotIn("decompress", operations)
        self.assertNotIn("stt", operations)

        # Consecutive 0-based indexing
        expected_keys = [str(i) for i in range(len(entries))]
        actual_keys = [e["key"] for e in entries]
        self.assertEqual(actual_keys, expected_keys)

    def test_applicable_entries_for_webp_file(self):
        f = self.test_dir / "photo.webp"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(f)])
        operations = [e["operation"] for e in entries]

        # WEBP should support Image Convert, Compress, OCR
        self.assertIn("convert", operations)
        self.assertIn("compress", operations)
        self.assertIn("ocr", operations)

        # Should NOT support Combine, Split, Video, Audio, Decompress, STT, Resize
        self.assertNotIn("combine", operations)
        self.assertNotIn("split", operations)
        self.assertNotIn("decompress", operations)
        self.assertNotIn("stt", operations)
        self.assertNotIn("resize", operations)

        # Consecutive 0-based indexing
        expected_keys = [str(i) for i in range(len(entries))]
        actual_keys = [e["key"] for e in entries]
        self.assertEqual(actual_keys, expected_keys)

    def test_applicable_entries_for_folder_excludes_split_and_decompress(self):
        f = self.test_dir / "video.mp4"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(self.test_dir)])
        operations = [e["operation"] for e in entries]

        # Split and Decompress are strictly file-only!
        self.assertNotIn("split", operations)
        self.assertNotIn("decompress", operations)

        # Folder operations should include Combine, Resize, Video Convert, Compress, STT
        self.assertIn("combine", operations)
        self.assertIn("resize", operations)
        self.assertIn("convert", operations)
        self.assertIn("compress", operations)
        self.assertIn("stt", operations)

        # Consecutive 0-based indexing
        expected_keys = [str(i) for i in range(len(entries))]
        actual_keys = [e["key"] for e in entries]
        self.assertEqual(actual_keys, expected_keys)

    def test_applicable_entries_for_archive_file(self):
        f = self.test_dir / "archive.zip"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(f)])
        operations = [e["operation"] for e in entries]

        self.assertIn("compress", operations)
        self.assertIn("decompress", operations)
        self.assertNotIn("split", operations)
        self.assertNotIn("combine", operations)
        self.assertNotIn("resize", operations)

        expected_keys = [str(i) for i in range(len(entries))]
        actual_keys = [e["key"] for e in entries]
        self.assertEqual(actual_keys, expected_keys)

    def test_applicable_entries_unknown_format(self):
        f = self.test_dir / "data.xyz"
        f.touch()
        entries = shortcut.get_applicable_menu_entries(self.conv, [str(f)])
        # Unknown/unsupported formats should return no applicable entries
        self.assertEqual(entries, [])

    def test_unsupported_format_guardrail(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        f = self.test_dir / "unknown.xyz"
        f.touch()

        # Input unsupported file -> guardrail prompts retry -> enter 'q' to exit
        input_responses = [str(f), "q"]

        with patch("Convergent.console", test_console), \
             patch("Convergent.clear_screen"), \
             patch("Convergent.flush_stdin"), \
             patch("Convergent.get_input", side_effect=input_responses), \
             patch("Convergent.get_char"), \
             patch("customs.shortcut.load_shortcuts", return_value={}), \
             patch("Convergent.load_failed_run", return_value=None), \
             patch("sys.argv", ["Convergent.py"]):
            Convergent.main()

        output = out_io.getvalue()
        self.assertIn("Oops sorry! This file format (.xyz) is not supported.", output)
        self.assertIn("Try another file (or Q to Quit):", output)
        self.assertIn("Exiting...", output)

    def test_empty_folder_guardrail(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        empty_d = self.test_dir / "empty_dir"
        empty_d.mkdir()

        input_responses = [str(empty_d), "q"]

        with patch("Convergent.console", test_console), \
             patch("Convergent.clear_screen"), \
             patch("Convergent.flush_stdin"), \
             patch("Convergent.get_input", side_effect=input_responses), \
             patch("Convergent.get_char"), \
             patch("customs.shortcut.load_shortcuts", return_value={}), \
             patch("Convergent.load_failed_run", return_value=None), \
             patch("sys.argv", ["Convergent.py"]):
            Convergent.main()

        output = out_io.getvalue()
        self.assertIn("Oops sorry! This folder is empty.", output)
        self.assertIn("Try another file (or Q to Quit):", output)
        self.assertIn("Exiting...", output)

    def test_folder_with_no_supported_formats_guardrail(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        folder = self.test_dir / "folder_xyz"
        folder.mkdir()
        (folder / "file.xyz").touch()

        input_responses = [str(folder), "q"]

        with patch("Convergent.console", test_console), \
             patch("Convergent.clear_screen"), \
             patch("Convergent.flush_stdin"), \
             patch("Convergent.get_input", side_effect=input_responses), \
             patch("Convergent.get_char"), \
             patch("customs.shortcut.load_shortcuts", return_value={}), \
             patch("Convergent.load_failed_run", return_value=None), \
             patch("sys.argv", ["Convergent.py"]):
            Convergent.main()

        output = out_io.getvalue()
        self.assertIn("Oops sorry! No supported files found in this folder (.xyz).", output)
        self.assertIn("Try another file (or Q to Quit):", output)
        self.assertIn("Exiting...", output)

    def test_guardrail_retry_with_valid_file(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        bad_file = self.test_dir / "bad.xyz"
        bad_file.touch()
        good_file = self.test_dir / "good.mp4"
        good_file.touch()

        # Enter bad file -> at retry prompt enter good file -> on Screen 2 hit 'b' -> on Screen 1 hit 'q'
        input_responses = [str(bad_file), str(good_file), "q"]
        char_responses = ["b"]

        with patch("Convergent.console", test_console), \
             patch("Convergent.clear_screen"), \
             patch("Convergent.flush_stdin"), \
             patch("Convergent.get_input", side_effect=input_responses), \
             patch("Convergent.get_char", side_effect=char_responses), \
             patch("customs.shortcut.load_shortcuts", return_value={}), \
             patch("Convergent.load_failed_run", return_value=None), \
             patch("sys.argv", ["Convergent.py"]):
            Convergent.main()

        output = out_io.getvalue()
        self.assertIn("Oops sorry! This file format (.xyz) is not supported.", output)
        self.assertIn("Detected: good.mp4", output)

    def test_interactive_main_flow(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        f = self.test_dir / "sample.mp4"
        f.touch()

        # Input path on Screen 1 -> on Screen 2 hit 'b' -> on Screen 1 hit 'q'
        input_responses = [str(f), "q"]
        char_responses = ["b"]

        with patch("Convergent.console", test_console), \
             patch("Convergent.clear_screen"), \
             patch("Convergent.flush_stdin"), \
             patch("Convergent.get_input", side_effect=input_responses), \
             patch("Convergent.get_char", side_effect=char_responses), \
             patch("customs.shortcut.load_shortcuts", return_value={}), \
             patch("Convergent.load_failed_run", return_value=None), \
             patch("sys.argv", ["Convergent.py"]):
            Convergent.main()

        output = out_io.getvalue()
        self.assertIn("Convergent", output)
        self.assertIn("Enter shortcut or file/folder path(s) to continue:", output)
        self.assertIn("Detected: sample.mp4", output)
        self.assertIn("Operations:", output)
        self.assertNotIn("Convert from:", output)
        self.assertIn("(Other choices are hidden based on detected file format)", output)
        self.assertIn("0. Combine", output)
        self.assertIn("1. Split", output)
        self.assertIn("2. Resize", output)
        self.assertIn("3. Convert", output)
        self.assertNotIn("3. Video", output)
        self.assertIn("4. Compress", output)
        self.assertIn("5. STT", output)
        self.assertNotIn("Decompress", output)
        self.assertNotIn("OCR", output)
        self.assertNotIn("docx, gif, mp3, mp4, pdf, pptx, txt", output)

    def test_interactive_png_operations_menu(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        f = self.test_dir / "Banner.png"
        f.touch()

        input_responses = [str(f), "q"]
        char_responses = ["b"]

        with patch("Convergent.console", test_console), \
             patch("Convergent.clear_screen"), \
             patch("Convergent.flush_stdin"), \
             patch("Convergent.get_input", side_effect=input_responses), \
             patch("Convergent.get_char", side_effect=char_responses), \
             patch("customs.shortcut.load_shortcuts", return_value={}), \
             patch("Convergent.load_failed_run", return_value=None), \
             patch("sys.argv", ["Convergent.py"]):
            Convergent.main()

        output = out_io.getvalue()
        self.assertIn("Detected: Banner.png", output)
        self.assertIn("Operations:", output)
        self.assertIn("0. Resize", output)
        self.assertIn("1. Convert", output)
        self.assertNotIn("1. Image", output)
        self.assertIn("2. Compress", output)
        self.assertIn("3. OCR", output)

    def test_handle_convert_target_keys_and_selection(self):
        from unittest.mock import patch, MagicMock
        from io import StringIO
        from rich.console import Console
        import Convergent

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        img_file = self.test_dir / "test.png"
        img_file.touch()

        # Test selecting '!' which corresponds to index 10 (TXT for Image)
        with patch.object(self.conv, "process", return_value=["test.txt"]) as mock_proc, \
             patch("Convergent.prompt_move_files"):
            status = Convergent.handle_convert(
                self.conv, "2", [str(img_file)], test_console,
                get_char=lambda prompt: "!",
                get_choice=lambda prompt, choices=None: "!",
                get_input=lambda prompt: "",
                prompt_fps=lambda: ("success", None),
                prompt_bitrate=lambda: ("success", None),
                prompt_strip_metadata=lambda: ("success", False),
                check_and_prompt_md_pdf=lambda *args, **kwargs: None,
                time=MagicMock()
            )
            self.assertTrue(status)
            mock_proc.assert_called_once()
            # Verify target format was TXT
            self.assertEqual(mock_proc.call_args[0][1], "TXT")

        output = out_io.getvalue()
        self.assertIn("Convert to:", output)
        self.assertIn("0. avif", output)
        self.assertIn("9. tif", output)
        self.assertIn("!. txt", output)
        self.assertIn("@. webp", output)

    def test_same_format_strip_metadata(self):
        from unittest.mock import patch
        from customs.file_process import process_single_file

        img_file = self.test_dir / "sample.jpg"
        img_file.write_bytes(b"dummy image content")

        # 1. Without strip_metadata: should skip
        name, success, msg, dur = process_single_file(self.conv, img_file, "JPG", strip_metadata=False)
        self.assertTrue(success)
        self.assertEqual(msg, "Skipped (Same format)")
        self.assertTrue(img_file.exists())

        # 2. With strip_metadata: should NOT skip, should call convert_image
        with patch.object(self.conv, "convert_image", return_value=(True, "")) as mock_convert:
            name, success, msg, dur = process_single_file(self.conv, img_file, "JPG", strip_metadata=True)
            self.assertTrue(success)
            self.assertEqual(msg, "")
            self.assertTrue(img_file.exists())
            mock_convert.assert_called_once_with(
                img_file, "JPG", fps=None, bitrate=None, md_pdf_mode=None, strip_metadata=True,
                ocr=False, stt=False, model="base", language=None, hwaccel="auto", dpi=None
            )

    def test_resize_media_strip_metadata_prompt(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        from modules import resize

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        img_file = self.test_dir / "photo.png"
        img_file.touch()

        # Responses:
        # method: '1' (Scale by Percentage)
        # scale_val: '50'
        # aspect: '1' (Keep original aspect ratio)
        # strip_metadata prompt: '1' (Yes)
        char_inputs = ["1", "1", "1"]
        text_inputs = ["50"]

        with patch.object(resize, "get_image_dimensions", return_value=(800, 600)), \
             patch.object(resize, "resize_single_file", return_value=("photo.png", True, "", 0.1)) as mock_resize, \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", return_value="1"), \
             patch("modules.resize.prompt_move_files"):
            char_inputs = ["1", "5"]
            text_inputs = ["50", ""]
            resize.resize_media([str(img_file)], self.conv, test_console,
                                get_char=lambda p: char_inputs.pop(0),
                                get_input=lambda p: text_inputs.pop(0))

            mock_resize.assert_called_once()
            # Verify strip_metadata was passed as True
            self.assertTrue(mock_resize.call_args[1].get("strip_metadata"))

        output = out_io.getvalue()
        self.assertIn("Strip metadata (EXIF/IPTC) for privacy?", output)
        self.assertNotIn("Confirm resizing of", output)

    def test_resize_media_dimensions_skips_aspect_ratio(self):
        from unittest.mock import patch
        from io import StringIO
        from rich.console import Console
        from modules import resize

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)

        img_file = self.test_dir / "photo2.png"
        img_file.touch()

        # Responses:
        # method: '3' (By Dimensions) -> only 1 char input! Aspect ratio is auto-skipped.
        char_inputs = ["3"]
        text_inputs = ["800x600", ""]

        with patch.object(resize, "get_image_dimensions", return_value=(1920, 1080)), \
             patch.object(resize, "resize_single_file", return_value=("photo2.png", True, "", 0.1)) as mock_resize, \
             patch("customs.console.console", test_console), \
             patch("customs.console.get_char", return_value="1"), \
             patch("modules.resize.prompt_move_files"):
            resize.resize_media([str(img_file)], self.conv, test_console,
                                get_char=lambda p: char_inputs.pop(0),
                                get_input=lambda p: text_inputs.pop(0))

            mock_resize.assert_called_once()
            # Verify target_aspect was automatically set to '5' (Skip)
            self.assertEqual(mock_resize.call_args[0][3], "5")

        output = out_io.getvalue()
        self.assertNotIn("Select Target Aspect Ratio:", output)


    def test_print_source_menu_no_auto_highlight(self):
        from io import StringIO
        from rich.console import Console

        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=True, color_system="truecolor", no_color=False)
        shortcut.print_source_menu(test_console, self.conv, "Select source category:")
        output = out_io.getvalue()

        # Keys should be styled bold cyan
        self.assertIn("\x1b[1;36m7.", output)
        # tar. should NOT be highlighted with repr.call magenta/purple (\x1b[1;35m)
        self.assertNotIn("\x1b[1;35mtar.", output)
        # Parentheses should NOT be highlighted with repr.brace bold (\x1b[1m()
        self.assertNotIn("\x1b[1m(", output)
        self.assertIn("tar.(gz/bz2/xz)", output)
        self.assertIn("docx, html, md, pdf, pptx, rtf, txt", output)
        self.assertIn("mp4, mov, jpg, png, heic, pdf", output)


    def test_resize_back_navigation(self):
        from io import StringIO
        from rich.console import Console
        from modules import resize
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)
        img_file = self.test_dir / "back_test.png"
        img_file.touch()

        # Step 1: select '1' (By Percentage)
        # prompt percentage: '50'
        # Step 2: hit 'B' (should return to Step 1!)
        # Step 1: select '4' (Skip scaling)
        # Step 2: select '1' (16:9)
        # Step 3: hit 'B' (should return to Step 2!)
        # Step 2: select '2' (4:3)
        # Step 3: hit '1' (Strip metadata: Yes)
        char_inputs = ["1", "b", "4", "1", "b", "2", "1"]
        text_inputs = ["50", ""]

        with patch.object(resize, "get_image_dimensions", return_value=(1920, 1080)), \
             patch.object(resize, "resize_single_file", return_value=("back_test.png", True, "", 0.1)) as mock_resize, \
             patch("customs.console.get_char", side_effect=lambda p="": char_inputs.pop(0)), \
             patch("modules.resize.prompt_move_files"):
            resize.resize_media(
                [str(img_file)], self.conv, test_console,
                get_char=lambda p: char_inputs.pop(0),
                get_input=lambda p: text_inputs.pop(0)
            )
            mock_resize.assert_called_once()
            # Verified that final chosen aspect was '2' (4:3)
            self.assertEqual(mock_resize.call_args[0][3], "2")

    def test_stt_back_navigation(self):
        from io import StringIO
        from rich.console import Console
        import Convergent
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)
        audio_file = self.test_dir / "speech.mp3"
        audio_file.touch()

        # Screen 1: select '1' (TXT)
        # Screen 2: hit 'b' -> should return to Screen 1
        # Screen 1: select '2' (SRT)
        # Screen 2: select '1' (base)
        char_inputs = ["1", "b", "2", "1"]

        with patch.object(self.conv, "process", return_value=["speech.srt"]) as mock_process, \
             patch("Convergent.prompt_move_files"):
            res = Convergent.handle_stt(
                self.conv, [str(audio_file)], test_console,
                get_char=lambda p: char_inputs.pop(0),
                get_input=lambda p: "",
                time=unittest.mock.MagicMock()
            )
            self.assertTrue(res)
            # Verify target format was SRT (after going back)
            self.assertEqual(mock_process.call_args[0][1], "SRT")

    def test_convert_multi_step_back_navigation(self):
        from io import StringIO
        from rich.console import Console
        import Convergent
        out_io = StringIO()
        test_console = Console(file=out_io, force_terminal=False)
        vid_file = self.test_dir / "clip.mp4"
        vid_file.touch()

        # Video category '3' has GIF and MP3 as available targets.
        # First attempt: pick GIF -> prompt_fps returns ("back", None)
        # -> handle_convert loops back to "Convert to:" menu!
        # Second attempt: pick MP3 -> prompt_bitrate returns ("success", "192k")
        # -> handle_convert completes!
        chosen_targets = ["GIF", "MP3"]
        def mock_get_choice(prompt, choices):
            target = chosen_targets.pop(0)
            return next(k for k, v in choices.items() if v == target)

        mock_fps = unittest.mock.MagicMock(return_value=("back", None))
        mock_bitrate = unittest.mock.MagicMock(return_value=("success", "192k"))

        with patch.object(self.conv, "process", return_value=["clip.mp3"]) as mock_process, \
             patch("Convergent.prompt_move_files"):
            res = Convergent.handle_convert(
                self.conv, "3", [str(vid_file)], test_console,
                get_char=lambda p: "",
                get_choice=mock_get_choice,
                get_input=lambda p: "",
                prompt_fps=mock_fps,
                prompt_bitrate=mock_bitrate,
                prompt_strip_metadata=Convergent.prompt_strip_metadata,
                check_and_prompt_md_pdf=Convergent.check_and_prompt_md_pdf,
                time=unittest.mock.MagicMock()
            )
            self.assertTrue(res)
            # Verify mock_fps was called once, user backed out, then mock_bitrate was called
            mock_fps.assert_called_once()
            mock_bitrate.assert_called_once()
            self.assertEqual(mock_process.call_args[0][1], "MP3")
            self.assertEqual(mock_process.call_args[1]["bitrate"], "192k")


class TestCLIPromptsAndCombine(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir_path = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_prompt_paths_file_or_folder(self):
        output_io = StringIO()
        test_console = Console(file=output_io, force_terminal=False)

        with patch("Convergent.console", test_console), \
             patch("Convergent.get_input", return_value="/path/to/test"), \
             patch("Convergent.flush_stdin"):
            paths = prompt_paths("convert", allow_folders=True)

        self.assertEqual(paths, ["/path/to/test"])
        output = output_io.getvalue()
        self.assertIn("Enter file or folder path(s) to convert:", output)
        self.assertIn("(Tip: You can either paste or drag and drop here)", output)

    def test_prompt_paths_file_only(self):
        output_io = StringIO()
        test_console = Console(file=output_io, force_terminal=False)

        with patch("Convergent.console", test_console), \
             patch("Convergent.get_input", return_value="/path/to/doc.pdf"), \
             patch("Convergent.flush_stdin"):
            paths = prompt_paths("split", allow_folders=False)

        self.assertEqual(paths, ["/path/to/doc.pdf"])
        output = output_io.getvalue()
        self.assertIn("Enter file path(s) to split:", output)
        self.assertNotIn("folder", output)
        self.assertIn("(Tip: You can either paste or drag and drop here)", output)

    def test_all_action_formats(self):
        actions = [
            ("combine", True, "Enter file or folder path(s) to combine:"),
            ("split", False, "Enter file path(s) to split:"),
            ("resize", True, "Enter file or folder path(s) to resize:"),
            ("compress", True, "Enter file or folder path(s) to compress:"),
            ("decompress", False, "Enter file path(s) to decompress:"),
            ("OCR", True, "Enter file or folder path(s) to OCR:"),
            ("transcribe (STT)", True, "Enter file or folder path(s) to transcribe (STT):"),
            ("convert", True, "Enter file or folder path(s) to convert:"),
        ]

        for action, allow_folders, expected_header in actions:
            output_io = StringIO()
            test_console = Console(file=output_io, force_terminal=False)
            with patch("Convergent.console", test_console), \
                 patch("Convergent.get_input", return_value="foo.txt"), \
                 patch("Convergent.flush_stdin"):
                prompt_paths(action, allow_folders=allow_folders)
            output = output_io.getvalue()
            self.assertIn(expected_header, output)

    def test_shortcut_resolve_paths_prompts(self):
        test_cases = [
            ({"operation": "split"}, "Enter file path(s) to split:"),
            ({"operation": "decompress"}, "Enter file path(s) to decompress:"),
            ({"operation": "combine"}, "Enter file or folder path(s) to combine:"),
            ({"operation": "convert"}, "Enter file or folder path(s) to convert:"),
            ({"operation": "ocr"}, "Enter file or folder path(s) to OCR:"),
            ({"operation": "stt"}, "Enter file or folder path(s) to transcribe (STT):"),
        ]

        for sc, expected_header in test_cases:
            output_io = StringIO()
            test_console = Console(file=output_io, force_terminal=False)
            paths = shortcut._resolve_shortcut_paths(
                sc,
                paths=None,
                interactive=True,
                console=test_console,
                get_input=lambda p: "sample.txt",
                flush_stdin=lambda: None,
                clean_paths=lambda x: [x] if x else [],
            )
            self.assertEqual(paths, ["sample.txt"])
            output = output_io.getvalue()
            self.assertIn(expected_header, output)
            self.assertIn("(Tip: You can either paste or drag and drop here)", output)

    def test_prompt_paths_add_action(self):
        output_io = StringIO()
        test_console = Console(file=output_io, force_terminal=False)

        with patch("Convergent.console", test_console), \
             patch("Convergent.get_input", return_value="/path/to/folder"), \
             patch("Convergent.flush_stdin"):
            paths = prompt_paths("add", allow_folders=True)

        self.assertEqual(paths, ["/path/to/folder"])
        output = output_io.getvalue()
        self.assertIn("Enter file or folder path(s) to add:", output)
        self.assertIn("(Tip: You can either paste or drag and drop here)", output)

    def test_video_metadata_newline(self):
        v = self.dir_path / "test.mp4"
        v.touch()

        output_io = StringIO()
        test_console = Console(file=output_io, force_terminal=False)

        with patch("modules.combine.console", test_console), \
             patch("modules.combine.get_media_duration", return_value=12.5), \
             patch("modules.combine.get_input", return_value="q"):
            combine.combine_videos([str(v)], interactive=True)

        output = output_io.getvalue()
        self.assertIn("\nReading video metadata...", output)

    def test_combine_videos_command_a_mixed_folder(self):
        init_v = self.dir_path / "initial.mp4"
        init_v.touch()

        folder = self.dir_path / "more_videos"
        folder.mkdir()
        v_mov = folder / "clip1.mov"
        v_mp4 = folder / "clip2.mp4"
        txt_file = folder / "notes.txt"
        v_mov.touch()
        v_mp4.touch()
        txt_file.touch()

        output_io = StringIO()
        test_console = Console(file=output_io, force_terminal=False)

        inputs = ["a", "q"]
        input_iter = iter(inputs)

        with patch("modules.combine.console", test_console), \
             patch("modules.combine.get_media_duration", return_value=10.0), \
             patch("modules.combine.get_input", side_effect=lambda p="": next(input_iter)), \
             patch("modules.combine.prompt_paths", return_value=[str(folder)]):
            combine.combine_videos([str(init_v)], interactive=True)

        output = output_io.getvalue()
        self.assertIn("A.                Add more files", output)
        self.assertIn("clip1.mov", output)
        self.assertIn("clip2.mp4", output)
        self.assertIn("✓ Added 2 file(s).", output)
        self.assertNotIn("notes.txt", output)

    def test_combine_pdfs_command_a(self):
        p1 = self.dir_path / "doc1.pdf"
        p2 = self.dir_path / "doc2.pdf"
        p1.touch()
        p2.touch()

        output_io = StringIO()
        test_console = Console(file=output_io, force_terminal=False)

        inputs = ["a", "q"]
        input_iter = iter(inputs)

        with patch("modules.combine.console", test_console), \
             patch("modules.combine.get_pdf_page_count", return_value=5), \
             patch("modules.combine.get_input", side_effect=lambda p="": next(input_iter)), \
             patch("modules.combine.prompt_paths", return_value=[str(p2)]):
            combine.combine_pdfs([str(p1)], interactive=True)

        output = output_io.getvalue()
        self.assertIn("A.                Add more files", output)
        self.assertIn("doc1.pdf", output)
        self.assertIn("doc2.pdf", output)
        self.assertIn("✓ Added 1 file(s).", output)


if __name__ == "__main__":
    unittest.main()

