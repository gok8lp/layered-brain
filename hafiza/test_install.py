"""install.sh with a temporary HOME and a stand-in systemctl."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALL = Path(__file__).resolve().parent.parent / "install.sh"


@unittest.skipUnless(INSTALL.is_file(), "install.sh is only in the repository")
class UninstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.calls = self.home / "calls"
        stub = self.home / "stub" / "systemctl"
        stub.parent.mkdir()
        stub.write_text(f'#!/bin/sh\necho "$*" >> "{self.calls}"\n')
        stub.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{stub.parent}:{os.environ['PATH']}")

    def install(self, *args):
        subprocess.run(["sh", str(INSTALL), *args], env=self.env, check=True, capture_output=True)
        calls = self.calls.read_text() if self.calls.exists() else ""
        self.calls.write_text("")
        return calls

    def test_uninstall_leaves_timers_of_another_home_alone(self):
        self.install()
        self.assertEqual(self.install("--uninstall"), "")

    def test_uninstall_disables_its_own_timers(self):
        self.assertIn("enable --now", self.install("--systemd"))
        self.assertEqual(self.install("--uninstall").count("disable --now"), 4)
        self.assertFalse((self.home / ".config/systemd/user/hafiza-ram.timer").exists())


if __name__ == "__main__":
    unittest.main()
