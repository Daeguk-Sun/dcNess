import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notes.cli import main


class CliTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        env = mock.patch.dict(os.environ, {"NOTES_FILE": os.path.join(self._dir.name, "notes.json")})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(list(argv))
        return code, out.getvalue()

    def test_add_then_list(self):
        self.run_cli("add", "우유 사기")
        self.assertEqual(self.run_cli("list"), (0, "우유 사기\n"))
