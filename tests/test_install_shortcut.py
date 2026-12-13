"""install.ps1 adds a Start Menu shortcut to the full-screen app (stub pipx, temporary APPDATA).

Run with: python -m unittest discover -s tests -v   (standard library only).
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP, NAME = "plumbbridge", "PlumbBridge"
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")
PYTHON_OK = any(shutil.which(c) for c in ("py", "python", "python3"))


@unittest.skipIf(os.name != "nt" or not POWERSHELL or not PYTHON_OK, "Windows PowerShell installer")
class InstallShortcutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _install(self, with_tui=True, **env_extra):
        fake, tool_bin, appdata = self.tmp / "fake", self.tmp / "toolbin", self.tmp / "appdata"
        for d in (fake, tool_bin, appdata):
            d.mkdir()
        # pipx stub: `environment --value PIPX_BIN_DIR` prints the bin dir, anything else succeeds.
        (fake / "pipx.cmd").write_text(
            f'@if "%1"=="environment" echo {tool_bin}\r\n@exit /b 0\r\n', encoding="ascii")
        if with_tui:
            (tool_bin / f"{APP}-tui.exe").write_bytes(b"")
        env = {**os.environ, "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}", "APPDATA": str(appdata),
               f"{APP.upper()}_SOURCE": "unused-by-the-stub", **env_extra}
        res = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                              str(ROOT / "install.ps1")], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{NAME}.lnk"

    def test_shortcut_points_at_the_tui(self):
        link = self._install()
        self.assertTrue(link.is_file())
        self.assertIn(f"{APP}-tui.exe".encode(), link.read_bytes())   # .lnk keeps the target path as ANSI

    def test_no_tui_in_the_release_means_no_shortcut(self):
        self.assertFalse(self._install(with_tui=False).exists())

    def test_opt_out(self):
        self.assertFalse(self._install(**{f"{APP.upper()}_NO_SHORTCUT": "1"}).exists())


class InstallSourceTest(unittest.TestCase):
    def test_default_source_installs_the_tui_extra(self):
        text = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn(f'"{APP}[tui] @ git+https://github.com/plumbnote/{APP}.git@$ref"', text)


if __name__ == "__main__":
    unittest.main()
