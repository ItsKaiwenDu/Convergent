import io
import json
import os
import plistlib
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from customs import desktop_shortcut, quick_action
from customs.uninstall import uninstall_convergent


class TestDesktopShortcutAndQuickActionAndUninstall(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.home = self.root / "home"
        self.repo = self.root / "repo"
        self.sys_tmp = self.root / "tmp"
        self.home.mkdir()
        self.repo.mkdir()
        self.sys_tmp.mkdir()
        (self.repo / "convergent.py").write_text("# convergent\n")
        (self.home / "Desktop").mkdir()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_desktop_shortcut_add_and_delete_menu(self):
        tracker = self.home / ".convergent_launchers.json"
        inputs = iter(["", "MyConv"])
        desktop_shortcut.interactive_menu(
            repo=self.repo,
            home=self.home,
            launchers_file=tracker,
            char_fn=lambda _: "+",
            input_fn=lambda _: next(inputs),
        )

        created = self.home / "Desktop" / "MyConv.command"
        self.assertTrue(created.exists())
        self.assertTrue(bool(created.stat().st_mode & stat.S_IXUSR))
        self.assertIn(f'cd "{self.repo.resolve()}"', created.read_text())

        # Unrelated .command file must not be listed or touched
        unrelated = self.home / "Desktop" / "KeepMe.command"
        unrelated.write_text("#!/bin/bash\necho keep\n")

        # Delete via '-' menu
        desktop_shortcut.interactive_menu(
            repo=self.repo,
            home=self.home,
            launchers_file=tracker,
            char_fn=lambda _: "-",
            input_fn=lambda _: "1",
        )
        self.assertFalse(created.exists())
        self.assertTrue(unrelated.exists())
        self.assertFalse(tracker.exists())

    def test_quick_action_add_and_delete_menu(self):
        services = self.home / "Library" / "Services"
        services.mkdir(parents=True)
        shortcuts_file = self.home / ".convergent_shortcuts.json"
        shortcuts_file.write_text(json.dumps({"S": {"title": "Audio to MP3"}}))

        # Unrelated workflow must remain untouched
        other_wf = services / "Other App.workflow" / "Contents"
        other_wf.mkdir(parents=True)
        with open(other_wf / "document.wflow", "wb") as f:
            plistlib.dump({"actions": []}, f)

        with patch("customs.quick_action.register_service") as mock_reg:
            quick_action.interactive_menu(
                repo=self.repo,
                services_dir=services,
                shortcuts_file=shortcuts_file,
                char_fn=lambda _: "+",
                input_fn=lambda _: "S",
            )
            mock_reg.assert_called_once()

        wf_path = services / "Convergent: Audio to MP3.workflow"
        self.assertTrue(wf_path.is_dir())

        with patch("customs.quick_action.register_service") as mock_reg:
            quick_action.interactive_menu(
                repo=self.repo,
                services_dir=services,
                shortcuts_file=shortcuts_file,
                char_fn=lambda _: "-",
                input_fn=lambda _: "1",
            )
            mock_reg.assert_called_once()

        self.assertFalse(wf_path.exists())
        self.assertTrue((services / "Other App.workflow").exists())

    def test_uninstall_cancel_and_confirm_output(self):
        (self.home / ".convergent_shortcuts.json").write_text("{}")
        (self.home / ".convergent_cache.sqlite").write_text("db")
        custom_dir = self.root / "custom_dir"
        desktop_shortcut.create_desktop_shortcut(
            repo=self.repo,
            dest_dir=custom_dir,
            name="CustomConv",
            launchers_file=self.home / ".convergent_launchers.json",
        )

        # Cancel preserves everything
        buf = io.StringIO()
        with redirect_stdout(buf):
            removed, errors = uninstall_convergent(
                yes=False,
                home=self.home,
                repo=self.repo,
                temp_dir=self.sys_tmp,
                input_fn=lambda _: "n",
                refresh_services=False,
            )
        self.assertEqual(removed, [])
        self.assertEqual(errors, [])
        self.assertIn("Uninstall cancelled.", buf.getvalue())
        self.assertTrue((custom_dir / "CustomConv.command").exists())

        # Confirm removes local data + tracked custom launcher and prints manual repo/pip steps
        buf = io.StringIO()
        with redirect_stdout(buf):
            removed, errors = uninstall_convergent(
                yes=True,
                home=self.home,
                repo=self.repo,
                temp_dir=self.sys_tmp,
                refresh_services=False,
            )
        out = buf.getvalue()
        self.assertEqual(errors, [])
        self.assertGreater(len(removed), 0)
        self.assertFalse((self.home / ".convergent_shortcuts.json").exists())
        self.assertFalse((self.home / ".convergent_cache.sqlite").exists())
        self.assertFalse((self.home / ".convergent_launchers.json").exists())
        self.assertFalse((custom_dir / "CustomConv.command").exists())
        self.assertIn("Now run the following commands:\ncd ..\n", out)
        self.assertIn(f'rm -rf "{self.repo.resolve()}"', out)
        self.assertIn("pip uninstall -y rich mcp", out)
        self.assertIn('brew uninstall <package_name>', out)


if __name__ == "__main__":
    unittest.main()
