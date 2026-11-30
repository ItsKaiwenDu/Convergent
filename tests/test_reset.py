import io
import plistlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from customs.reset import collect_reset_targets, reset_convergent


class TestReset(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.home = self.root / "home"
        self.repo = self.root / "repo"
        self.sys_tmp = self.root / "tmp"
        self.home.mkdir()
        self.repo.mkdir()
        self.sys_tmp.mkdir()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _populate_convergent_state(self):
        # Cache DBs + WAL/SHM
        for name in (
            ".convergent_cache.sqlite",
            ".convergent_cache.sqlite-wal",
            ".convergent_cache.sqlite-shm",
            ".convergent_cache.db",
        ):
            (self.home / name).write_text("db")
        (self.sys_tmp / ".convergent_cache.sqlite").write_text("tmpdb")

        # Settings, hwcache, shortcuts, failed runs
        (self.home / ".convergent_hwcache.json").write_text("{}")
        (self.home / ".convergent_shortcuts.json").write_text('{"S": {}}')
        (self.home / ".convergent_failed.json").write_text("{}")

        # App data & Whisper models
        (self.home / ".convergent" / "tmp").mkdir(parents=True)
        (self.home / ".convergent" / "tmp" / "work.tmp").write_text("x")
        (self.home / ".cache" / "convergent" / "models").mkdir(parents=True)
        (self.home / ".cache" / "convergent" / "models" / "ggml-base.bin").write_bytes(b"model")

        # Temp artifacts
        (self.sys_tmp / "convergent_tmp").mkdir()
        (self.sys_tmp / "convergent_tmp" / "a.txt").write_text("a")
        (self.sys_tmp / "convergent_pdf_ocr_123").mkdir()
        (self.sys_tmp / "sample_ocr_tmp.png").write_bytes(b"png")
        (self.sys_tmp / "convergent-qa-abc.command").write_text("#!/bin/bash\n")
        (self.repo / ".convergent_tmp").mkdir()

        # __pycache__ inside repo (plus .git/__pycache__ which must be untouched)
        (self.repo / "customs" / "__pycache__").mkdir(parents=True)
        (self.repo / "customs" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
        (self.repo / ".git" / "__pycache__").mkdir(parents=True)

        # Finder Quick Actions (default prefix + custom name referencing repo)
        services = self.home / "Library" / "Services"
        services.mkdir(parents=True)
        (services / "Convergent: JPG.workflow" / "Contents").mkdir(parents=True)

        custom_wf = services / "Custom Action.workflow" / "Contents"
        custom_wf.mkdir(parents=True)
        with open(custom_wf / "document.wflow", "wb") as f:
            plistlib.dump(
                {
                    "actions": [
                        {
                            "action": {
                                "ActionParameters": {
                                    "COMMAND_STRING": f'CONVERGENT_DIR="{self.repo}"\npython3 convergent.py --shortcut S'
                                }
                            }
                        }
                    ]
                },
                f,
            )

        # Unrelated workflow (must NOT be removed)
        other_wf = services / "Other App.workflow" / "Contents"
        other_wf.mkdir(parents=True)
        with open(other_wf / "document.wflow", "wb") as f:
            plistlib.dump({"actions": []}, f)

        # Desktop shortcuts
        desktop = self.home / "Desktop"
        desktop.mkdir()
        (desktop / "Convergent.command").write_text(f'#!/bin/bash\ncd "{self.repo.resolve()}"\nmake start\n')
        (desktop / "Unrelated.command").write_text("#!/bin/bash\necho hi\n")

        # Unrelated user files
        (self.home / ".bashrc").write_text("export PATH=$PATH")
        (self.sys_tmp / "other_file.txt").write_text("keep")

    def test_cancel_preserves_all_files(self):
        self._populate_convergent_state()
        buf = io.StringIO()
        with redirect_stdout(buf):
            removed, errors = reset_convergent(
                yes=False,
                home=self.home,
                repo=self.repo,
                temp_dir=self.sys_tmp,
                input_fn=lambda _: "n",
                refresh_services=False,
            )

        self.assertEqual(removed, [])
        self.assertEqual(errors, [])
        self.assertIn("Reset cancelled.", buf.getvalue())
        self.assertTrue((self.home / ".convergent_shortcuts.json").exists())
        self.assertTrue((self.home / ".convergent_cache.sqlite").exists())
        self.assertTrue((self.home / ".cache" / "convergent" / "models" / "ggml-base.bin").exists())

    def test_yes_deletes_only_convergent_state_and_refreshes_services(self):
        self._populate_convergent_state()
        buf = io.StringIO()
        with patch("customs.reset.refresh_macos_services") as mock_refresh:
            with redirect_stdout(buf):
                removed, errors = reset_convergent(
                    yes=True,
                    home=self.home,
                    repo=self.repo,
                    temp_dir=self.sys_tmp,
                    refresh_services=True,
                )

        self.assertEqual(errors, [])
        self.assertGreater(len(removed), 0)
        mock_refresh.assert_called_once()

        # Verify Convergent state is gone
        self.assertFalse((self.home / ".convergent_cache.sqlite").exists())
        self.assertFalse((self.home / ".convergent_cache.sqlite-wal").exists())
        self.assertFalse((self.home / ".convergent_cache.db").exists())
        self.assertFalse((self.sys_tmp / ".convergent_cache.sqlite").exists())
        self.assertFalse((self.home / ".convergent_hwcache.json").exists())
        self.assertFalse((self.home / ".convergent_shortcuts.json").exists())
        self.assertFalse((self.home / ".convergent_failed.json").exists())
        self.assertFalse((self.home / ".convergent").exists())
        self.assertFalse((self.home / ".cache" / "convergent").exists())
        self.assertFalse((self.sys_tmp / "convergent_tmp").exists())
        self.assertFalse((self.sys_tmp / "convergent_pdf_ocr_123").exists())
        self.assertFalse((self.sys_tmp / "sample_ocr_tmp.png").exists())
        self.assertFalse((self.sys_tmp / "convergent-qa-abc.command").exists())
        self.assertFalse((self.repo / ".convergent_tmp").exists())
        self.assertFalse((self.repo / "customs" / "__pycache__").exists())
        self.assertFalse((self.home / "Library" / "Services" / "Convergent: JPG.workflow").exists())
        self.assertFalse((self.home / "Library" / "Services" / "Custom Action.workflow").exists())
        self.assertFalse((self.home / "Desktop" / "Convergent.command").exists())

        # Verify unrelated files are untouched
        self.assertTrue((self.home / ".bashrc").exists())
        self.assertTrue((self.sys_tmp / "other_file.txt").exists())
        self.assertTrue((self.home / "Library" / "Services" / "Other App.workflow").exists())
        self.assertTrue((self.home / "Desktop" / "Unrelated.command").exists())
        self.assertTrue((self.repo / ".git" / "__pycache__").exists())

    def test_already_clean_reports_clean_state(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            removed, errors = reset_convergent(
                yes=True,
                home=self.home,
                repo=self.repo,
                temp_dir=self.sys_tmp,
                refresh_services=False,
            )
        self.assertEqual(removed, [])
        self.assertEqual(errors, [])
        self.assertIn("already in a clean factory state", buf.getvalue())

    def test_makefile_targets_ordered_and_concise(self):
        makefile_lines = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
        targets = []
        for line in makefile_lines:
            if ": ## " in line:
                name, desc = line.split(": ## ", 1)
                targets.append((name.strip(), desc.strip()))
                self.assertLessEqual(len(desc.strip()), 60, f"Description too long for {name}: {desc}")

        names = [name for name, _ in targets]
        self.assertEqual(names[0], "start")
        self.assertIn("init", names)
        self.assertIn("reset", names)
        self.assertIn("mcp-setup", names)
        self.assertIn("mcp-config", names)
        self.assertIn("uninstall", names)
        self.assertNotIn("setup-mcp", names)
        self.assertNotIn("mcp", names)
        self.assertNotIn("setup", names)
        self.assertNotIn("clean", names)
        self.assertLess(names.index("init"), names.index("reset"))
        self.assertLess(names.index("reset"), names.index("uninstall"))
        self.assertLess(names.index("uninstall"), names.index("help"))


if __name__ == "__main__":
    unittest.main()
