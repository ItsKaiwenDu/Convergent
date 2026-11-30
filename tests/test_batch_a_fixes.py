import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBatchAFixes(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir_path = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_split_gif_invalid_choice_no_name_error(self):
        from modules import split

        gif_path = self.dir_path / "anim.gif"
        gif_path.write_bytes(b"GIF89a")

        with patch("modules.split.get_media_duration", return_value=2.0), \
             patch("modules.split.get_char", side_effect=["x", "2", "z", "b"]), \
             patch("modules.split.time.sleep") as mock_sleep:
            res = split.split_gif(str(gif_path), interactive=True)

        self.assertIsNone(res)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_stt_shortcut_includes_avi(self):
        from customs import shortcut

        avi_file = self.dir_path / "clip.avi"
        avi_file.write_bytes(b"RIFF")

        fake_sc = {
            "title": "STT Test",
            "operation": "stt",
            "target_fmt": "TXT",
            "model": "base",
        }
        mock_conv = MagicMock()
        mock_conv.process.return_value = [self.dir_path / "clip.txt"]

        with patch("customs.shortcut.load_shortcuts", return_value={"T": fake_sc}):
            ok = shortcut.run_shortcut(
                mock_conv,
                MagicMock(),
                lambda *a, **k: "",
                lambda *a, **k: "",
                lambda *a, **k: None,
                lambda p: [p],
                lambda *a, **k: None,
                lambda *a, **k: None,
                "T",
                paths=[str(avi_file)],
                interactive=False,
            )

        self.assertTrue(ok)
        self.assertTrue(mock_conv.process.called)
        source_fmts = mock_conv.process.call_args[0][0]
        self.assertIn("AVI", source_fmts)

    def test_decompress_tar_zst_and_list_members(self):
        from modules import decompress

        archive = self.dir_path / "bundle.tar.zst"
        archive.write_bytes(b"zstd-fake")
        out_dir = self.dir_path / "out"

        with patch("shutil.which", return_value="/usr/bin/tar"), \
             patch("modules.decompress.run_command", return_value=(True, "")) as mock_cmd:
            ok, err, res_dir = decompress.decompress(archive, output_dir=out_dir)

        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual(res_dir, out_dir.resolve())
        cmd = mock_cmd.call_args[0][0]
        self.assertEqual(cmd[:3], ["tar", "--zstd", "-xf"])

        with patch("tarfile.open", side_effect=RuntimeError("no zstd")), \
             patch("shutil.which", return_value="/usr/bin/tar"), \
             patch("modules.decompress.run_command_output", return_value=(0, "dir/\ndir/file.txt\n", "")):
            members = decompress.list_archive_members(archive)

        self.assertEqual(members, [("dir", True), ("dir/file.txt", False)])

    def test_combine_gifs_uses_convergent_tmp_dir(self):
        from modules import combine
        from customs.file_process import get_convergent_tmp_dir

        g1 = self.dir_path / "a.gif"
        g2 = self.dir_path / "b.gif"
        g1.write_bytes(b"GIF89a")
        g2.write_bytes(b"GIF89a")
        out_gif = self.dir_path / "combined.gif"

        seen_concat_paths = []

        def fake_run_command(cmd):
            concat_arg = cmd[cmd.index("-i") + 1]
            seen_concat_paths.append(Path(concat_arg))
            Path(cmd[-1]).write_bytes(b"GIF89a")
            return True, ""

        with patch("modules.combine.run_command", side_effect=fake_run_command):
            res = combine.combine_gifs([str(g1), str(g2)], output_path=str(out_gif), interactive=False)

        self.assertEqual(res, out_gif)
        self.assertEqual(len(seen_concat_paths), 1)
        tmp_dir = get_convergent_tmp_dir().resolve()
        self.assertEqual(seen_concat_paths[0].parent.resolve(), tmp_dir)
        self.assertFalse(any(self.dir_path.glob("temp_ffmpeg_concat_*.txt")))

    def test_combine_single_file_rejects_wrong_extension(self):
        from modules import combine

        wrong = self.dir_path / "clip.mp4"
        wrong.write_bytes(b"ftyp")

        self.assertIsNone(combine.combine_pdfs([str(wrong)], interactive=False))
        self.assertIsNone(combine.combine_audios([str(wrong)], interactive=False))
        self.assertIsNone(combine.combine_gifs([str(wrong)], interactive=False))
        self.assertIsNone(combine.combine_txt([str(wrong)], interactive=False))

        not_video = self.dir_path / "doc.pdf"
        not_video.write_bytes(b"%PDF")
        self.assertIsNone(combine.combine_videos([str(not_video)], interactive=False))

    def test_handle_combine_and_shortcut_pass_filtered_paths(self):
        import convergent
        from customs import shortcut

        pdf1 = self.dir_path / "a.pdf"
        pdf2 = self.dir_path / "b.pdf"
        vid1 = self.dir_path / "c.mp4"
        for f in (pdf1, pdf2, vid1):
            f.write_bytes(b"data")

        out_pdf = self.dir_path / "combined.pdf"
        mock_conv = MagicMock()
        mock_conv.combine_pdfs.return_value = out_pdf

        with patch("convergent.prompt_move_files") as mock_move:
            ok = convergent.handle_combine(
                mock_conv,
                [str(self.dir_path)],
                MagicMock(),
                lambda *a, **k: "",
                lambda *a, **k: "1",
                lambda *a, **k: "",
            )

        self.assertTrue(ok)
        passed_paths = mock_conv.combine_pdfs.call_args[0][0]
        self.assertEqual(sorted(passed_paths), sorted([str(pdf1), str(pdf2)]))
        self.assertEqual(sorted(mock_move.call_args[1]["original_files"]), sorted([str(pdf1), str(pdf2)]))

        mock_conv.reset_mock()
        mock_move_sc = MagicMock()
        ok_sc = shortcut._run_combine_shortcut(
            mock_conv,
            {"combine_type": "pdf"},
            [str(self.dir_path)],
            MagicMock(),
            lambda *a, **k: "",
            lambda *a, **k: "",
            mock_move_sc,
            interactive=True,
        )
        self.assertTrue(ok_sc)
        self.assertEqual(sorted(mock_conv.combine_pdfs.call_args[0][0]), sorted([str(pdf1), str(pdf2)]))
        self.assertEqual(sorted(mock_move_sc.call_args[1]["original_files"]), sorted([str(pdf1), str(pdf2)]))

    def test_run_command_timeout_kills_process(self):
        from customs.run_command import run_command

        ok, err = run_command([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.1)
        self.assertFalse(ok)
        self.assertIn("timed out", err.lower())

    def test_quick_action_delete_handles_oserror(self):
        from customs import quick_action

        services_dir = self.dir_path / "Services"
        wf = services_dir / "Convergent_Test.workflow"
        wf.mkdir(parents=True)

        with patch("customs.quick_action.discover_quick_actions", return_value=[wf]), \
             patch("shutil.rmtree", side_effect=PermissionError("locked")):
            res = quick_action.delete_quick_action(services_dir=services_dir, input_fn=lambda _: "1")

        self.assertIsNone(res)

    def test_cache_lazy_migration_and_throttled_startup_prune(self):
        from customs.cache import CacheManager

        db_path = self.dir_path / "cache.sqlite"
        mgr1 = CacheManager(db_path=db_path, ttl_days=30.0)
        version = mgr1.conn.execute("PRAGMA user_version;").fetchone()[0]
        self.assertEqual(version, 1)
        mgr1.close()

        with patch.object(CacheManager, "prune") as mock_prune:
            mgr2 = CacheManager(db_path=db_path, ttl_days=30.0)
            mock_prune.assert_not_called()
            mgr2.close()

    def test_no_tempfile_mktemp_in_ocr_or_stt(self):
        import inspect
        from modules import ocr, stt

        self.assertNotIn("mktemp", inspect.getsource(ocr))
        self.assertNotIn("mktemp", inspect.getsource(stt))

    def test_tar_zst_and_tzst_recognized_in_shortcut_discovery(self):
        from convergent import Converter
        from customs import shortcut

        conv = Converter()
        for name in ("bundle.tar.zst", "bundle.tzst"):
            arch = self.dir_path / name
            arch.write_bytes(b"zstd")
            has_file, has_dir, exts = shortcut.inspect_paths([str(arch)])
            self.assertTrue(has_file)
            self.assertFalse(has_dir)
            self.assertTrue(exts & shortcut.ALL_SUPPORTED_EXTENSIONS)
            entries = shortcut.get_applicable_menu_entries(conv, [str(arch)])
            ops = [e["operation"] for e in entries]
            self.assertIn("decompress", ops)

    def test_add_combine_pdf_shortcut_no_get_char_crash(self):
        from convergent import Converter
        from customs import shortcut

        conv = Converter()
        shortcuts = {}
        chars = iter(["0", "2", "n", ""])
        inputs = iter(["C", "Combine PDFs"])

        with patch("customs.shortcut.save_shortcuts"):
            shortcut.add_shortcut(
                shortcuts,
                conv,
                MagicMock(),
                lambda prompt="": next(chars),
                lambda prompt="": next(inputs),
                lambda: None,
                lambda p: [p],
            )

        self.assertIn("C", shortcuts)
        self.assertEqual(shortcuts["C"]["operation"], "combine")
        self.assertEqual(shortcuts["C"]["combine_type"], "pdf")


if __name__ == "__main__":
    unittest.main()
