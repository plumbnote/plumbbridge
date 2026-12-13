"""Check GitHub releases for a newer PlumbBridge. Same approach as PlumbCenter's updater.py.

Network use: one read-only, unauthenticated GET to https://api.github.com/repos/plumbnote/plumbbridge/releases/latest,
at most once a day, in a background thread that never delays a command. Nothing is downloaded or installed.
The result is cached; a newer version is mentioned on stderr only, never on stdout, so `serve`'s MCP stream
is never touched. Off with PLUMBBRIDGE_NO_UPDATE_CHECK=1, `plumbbridge update-check --off`, or when CI is set.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit

from . import __version__

REPO = "plumbnote/plumbbridge"
API_HOST = "api.github.com"
ENV_OFF = "PLUMBBRIDGE_NO_UPDATE_CHECK"
INTERVAL = 24 * 3600  # seconds between automatic checks


class UpdaterError(Exception):
    pass


_VER = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def parse_version(text: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """'v1.2.3', '1.2', '1.2.3-rc1' -> (1, 2, 3). None when there is no number."""
    m = _VER.search(str(text or "").strip().lstrip("vV"))
    return tuple(int(g) if g else 0 for g in m.groups()) if m else None  # type: ignore[return-value]


def is_newer(latest: Optional[str], current: Optional[str]) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return a is not None and b is not None and a > b


def state_dir() -> Path:
    """PLUMBBRIDGE_STATE, else the user's cache folder."""
    if os.environ.get("PLUMBBRIDGE_STATE"):
        return Path(os.environ["PLUMBBRIDGE_STATE"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "plumbbridge"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "plumbbridge"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "plumbbridge"


def _read(name: str) -> Dict[str, Any]:
    try:
        data = json.loads((state_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(name: str, data: Dict[str, Any]) -> bool:
    """Atomic write; never raises."""
    target = state_dir() / name
    temporary = target.with_name(f"{name}.{os.getpid()}.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
        return True
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        return False


def disabled_reason() -> Optional[str]:
    """Why the automatic check is off, or None when it is on."""
    if os.environ.get(ENV_OFF, "") not in ("", "0"):
        return f"{ENV_OFF} is set"
    if os.environ.get("CI", "") not in ("", "0", "false"):
        return "CI is set"
    if _read("settings.json").get("update_check") is False:
        return "turned off with `plumbbridge update-check --off`"
    return None


def set_enabled(on: bool) -> bool:
    settings = _read("settings.json")
    settings["update_check"] = on
    return _save("settings.json", settings)


class _SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        parts = urlsplit(newurl)
        if parts.scheme != "https" or parts.hostname != API_HOST:
            raise UpdaterError(f"refusing redirect to {parts.hostname or 'unknown host'}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_latest_release(timeout: float = 5.0) -> Optional[Dict[str, str]]:
    """{"version", "url"} of the latest published release, or None when there is none."""
    request = urllib.request.Request(f"https://{API_HOST}/repos/{REPO}/releases/latest", headers={
        "Accept": "application/vnd.github+json", "User-Agent": f"plumbbridge/{__version__} update-check"})
    try:
        with urllib.request.build_opener(_SameHost).open(request, timeout=timeout) as response:
            data = json.loads(response.read(2_000_000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code in (403, 429):
            raise UpdaterError("GitHub rate limit reached; try again later") from exc
        raise UpdaterError(f"GitHub returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise UpdaterError(f"could not reach GitHub: {getattr(exc, 'reason', exc)}") from exc
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not tag:
        return None
    return {"version": str(tag).lstrip("vV"), "url": str(data.get("html_url") or "")}


Fetcher = Callable[[], Optional[Dict[str, str]]]


def check_now(fetch: Optional[Fetcher] = None) -> Dict[str, Any]:
    """Ask GitHub now and cache the answer. Raises UpdaterError when GitHub cannot be asked."""
    release = (fetch or fetch_latest_release)()
    result = {"checked_at": time.time(), "current": __version__,
              "latest": release["version"] if release else None, "url": release["url"] if release else None}
    result["update_available"] = is_newer(result["latest"], __version__)
    _save("update-check.json", result)
    return result


def notice() -> Optional[str]:
    """One line for stderr when the cached check found a newer release, else None. No network."""
    cached = _read("update-check.json")
    if not is_newer(cached.get("latest"), __version__):
        return None
    return (f"plumbbridge: {cached['latest']} is available (you have {__version__}): {cached.get('url') or ''} "
            f"(turn this off with {ENV_OFF}=1)").replace(":  (", " (")


def background(fetch: Optional[Fetcher] = None) -> Optional[threading.Thread]:
    """Refresh the cache in a daemon thread when it is older than INTERVAL. Never blocks, never prints."""
    if disabled_reason() or time.time() - float(_read("update-check.json").get("checked_at") or 0) < INTERVAL:
        return None

    def run() -> None:
        try:
            check_now(fetch)
        except Exception:  # noqa: BLE001 - an update check must never affect the command
            pass

    thread = threading.Thread(target=run, name="plumbbridge-update-check", daemon=True)
    thread.start()
    return thread
