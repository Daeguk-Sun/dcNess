"""LaunchAgent installation and replacement without touching the live domain."""

import tempfile
import unittest
from pathlib import Path

from scripts import daily_review as daily


class DailyInstallerTest(unittest.TestCase):
    def test_install_replace_remove(self):
        import os
        import plistlib
        import shutil
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "scripts/launchd"
            shutil.copytree(daily.ROOT / "scripts/launchd", path)
            for name in ("launchctl", "claude", "gh", "node"):
                (root / name).write_text("#!/bin/sh\nexit 0\n")
                (root / name).chmod(0o755)
            (root / "python3.11").symlink_to(sys.executable)
            plist = root / "Library/LaunchAgents/com.dcness.loop-sweep.plist"

            def install(*args):
                subprocess.run(
                    ["bash", str(path / "install-loop-sweep.sh"), *args],
                    env={"HOME": folder, "PATH": folder + os.pathsep + os.environ["PATH"]},
                    check=True,
                    capture_output=True,
                )

            install("--daily-review")
            job = plistlib.loads(plist.read_bytes())
            self.assertEqual(job["StartCalendarInterval"], {"Hour": 10, "Minute": 0})
            self.assertNotIn("StartInterval", job)
            self.assertEqual(job["ProgramArguments"][-1], "--publish")
            install("--interval", "3600")
            job = plistlib.loads(plist.read_bytes())
            self.assertNotIn("StartCalendarInterval", job)
            self.assertEqual(job["StartInterval"], 3600)
            self.assertNotIn("--publish", job["ProgramArguments"])
            install("--uninstall")
            self.assertFalse(plist.exists())
