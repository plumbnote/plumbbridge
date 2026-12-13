"""Terminal look: the Plumbnote design tokens as ANSI colour, plus symbols, headings and tables.

Colour only reaches a terminal. It is off when NO_COLOR is set (https://no-color.org), when the stream is
not a TTY (pipes, files, MCP clients), or for TERM=dumb; FORCE_COLOR (or CLICOLOR_FORCE) turns it on anyway.
Without colour the text is exactly the plain text PlumbBridge printed before, so scripts that read it keep
working. `serve` never styles stdout: that is the MCP stream.

Tokens are copied from plumbnote_common.design (plumbnote-common 0.2.0) so PlumbBridge stays dependency-free.
With COLORTERM=truecolor/24bit they are sent as 24-bit colour, dark or light set by PLUMBNOTE_THEME or
COLORFGBG; otherwise the nearest of the 16 ANSI colours, which the terminal's own scheme keeps readable.
"""
from __future__ import annotations

import os
import sys
from typing import IO, List, Optional, Sequence, Tuple, Union

Cell = Union[str, Tuple[str, Optional[str]]]

# (dark theme, light theme) from plumbnote_common.design: APP_ACCENTS["plumbbridge"] and _NEUTRALS.
TOKENS = {
    "accent": ("#5eead4", "#0f766e"),
    "success": ("#4cc38a", "#177340"),
    "warning": ("#e3b341", "#8a5a00"),
    "danger": ("#f2766b", "#c4302b"),
    "muted": ("#8d919b", "#646974"),
}
ANSI16 = {"accent": "36", "success": "32", "warning": "33", "danger": "31", "muted": "90"}
SYMBOLS = {"ok": ("✓", "+"), "off": ("○", "-"), "fail": ("✗", "x"), "warn": ("!", "!"), "note": ("·", "-"),
           "arrow": ("→", "->"), "back": ("←", "<-"), "dot": ("●", "*"), "rule": ("─", "-")}


def _wanted(stream: IO) -> bool:
    if os.environ.get("NO_COLOR", ""):
        return False
    if os.environ.get("FORCE_COLOR", "") not in ("", "0") or os.environ.get("CLICOLOR_FORCE", "") not in ("", "0"):
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


def _windows_vt(stream: IO) -> bool:
    """Turn on ANSI escape handling in a Windows console; False when the console cannot do it."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        import msvcrt
        handle = msvcrt.get_osfhandle(stream.fileno())
        mode = ctypes.c_uint32()
        kernel = ctypes.windll.kernel32
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return True  # not a console (a pipe with FORCE_COLOR, mintty): escapes pass through
        return bool(mode.value & 4 or kernel.SetConsoleMode(handle, mode.value | 4))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (AttributeError, OSError, ValueError, ImportError):
        return False


def _theme() -> int:
    """0 dark, 1 light."""
    named = os.environ.get("PLUMBNOTE_THEME", "").lower()
    if named in ("dark", "light"):
        return int(named == "light")
    background = os.environ.get("COLORFGBG", "").rsplit(";", 1)[-1]
    return int(background in ("7", "15"))


class Style:
    """Formatting for one stream. Every method returns plain text when colour is off."""

    def __init__(self, stream: IO) -> None:
        self.color = _wanted(stream) and _windows_vt(stream)
        encoding = getattr(stream, "encoding", None) or "ascii"
        try:
            "✓○✗·→←●─".encode(encoding)
            self.unicode = True
        except (LookupError, UnicodeEncodeError):
            self.unicode = False
        self.truecolor = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
        self.theme = _theme()

    @classmethod
    def plain(cls) -> "Style":
        """No colour whatever the environment: for files."""
        look = cls(sys.stdout)
        look.color = False
        return look

    def paint(self, text: str, role: str, bold: bool = False) -> str:
        if not self.color or not text:
            return text
        if self.truecolor:
            r, g, b = (int(TOKENS[role][self.theme][i:i + 2], 16) for i in (1, 3, 5))
            code = f"38;2;{r};{g};{b}"
        else:
            code = ANSI16[role]
        return f"\033[{'1;' if bold else ''}{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return f"\033[1m{text}\033[0m" if self.color and text else text

    def symbol(self, name: str) -> str:
        """A status symbol; only used when colour is on, so plain output keeps its old words."""
        return SYMBOLS[name][0 if self.unicode else 1]

    def heading(self, text: str) -> str:
        return self.paint(text, "accent", bold=True)

    def rule(self, width: int) -> str:
        return self.paint(self.symbol("rule") * width, "muted")

    def command(self, text: str) -> str:
        return self.paint(text, "accent")

    def error(self, message: str, hint: str = "") -> str:
        """`plumbbridge: error: ...` plain; a red ✗ and the message in colour, the hint muted on its own line."""
        if not self.color:
            return f"plumbbridge: error: {message}" + (f" {hint}" if hint else "")
        return (f"{self.paint(self.symbol('fail') + ' error', 'danger', bold=True)} {message}"
                + (f"\n  {self.paint(hint, 'muted')}" if hint else ""))

    def table(self, rows: Sequence[Sequence[Cell]], header: Optional[Sequence[str]] = None,
              indent: str = "") -> List[str]:
        """Rows aligned in columns. A cell is text or (text, role). Widths come from the plain text."""
        data = ([[(h, "header") for h in header]] if header else []) + [
            [c if isinstance(c, tuple) else (c, None) for c in row] for row in rows]
        if not data:
            return []
        # a row's last cell is never padded, so it does not widen its column
        widths = [max((len(r[i][0]) for r in data if i < len(r) - 1), default=0) for i in range(max(map(len, data)))]
        lines = []
        for row in data:
            cells = []
            for i, (text, role) in enumerate(row):
                padded = text if i == len(row) - 1 else text.ljust(widths[i])
                if role == "header":
                    padded = self.paint(padded, "muted", bold=True)
                elif role == "bold":
                    padded = self.bold(padded)
                elif role:
                    padded = self.paint(padded, role)
                cells.append(padded)
            lines.append((indent + "  ".join(cells)).rstrip())
        return lines


def out() -> Style:
    return Style(sys.stdout)


def err() -> Style:
    return Style(sys.stderr)
