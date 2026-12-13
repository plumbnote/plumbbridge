"""Post or update one PlumbBridge results comment on the current pull request. Used by action.yml.

Needs `pull-requests: write`. On pull requests from forks the token is read-only: it warns and exits 0
instead of failing the job. Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

API = "https://api.github.com"
Request = Callable[[str, str, Optional[Dict[str, Any]]], Tuple[int, Any]]


def marker(key: str) -> str:
    safe = re.sub(r"[^\w.-]", "_", str(key))
    return f"<!-- plumbbridge-report:{safe} -->"


def github(token: str) -> Request:
    def request(method: str, url: str, body: Optional[Dict[str, Any]] = None) -> Tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "plumbbridge-action"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as exc:
            return exc.code, None
    return request


def upsert_comment(request: Request, repo: str, number: int, body: str, key: str = "default") -> Dict[str, Any]:
    """Edit the comment that starts with this key's marker, or post a new one."""
    tag = marker(key)
    text = f"{tag}\n{body}"[:65_000]
    existing = None
    for page in range(1, 11):
        status, comments = request("GET", f"{API}/repos/{repo}/issues/{number}/comments?per_page=100&page={page}", None)
        if status != 200:
            return {"ok": False, "status": status}
        existing = next((c for c in comments if str(c.get("body") or "").startswith(tag)), None)
        if existing or len(comments) < 100:
            break
    if existing:
        status, _ = request("PATCH", f"{API}/repos/{repo}/issues/comments/{existing['id']}", {"body": text})
    else:
        status, _ = request("POST", f"{API}/repos/{repo}/issues/{number}/comments", {"body": text})
    return {"ok": 200 <= status < 300, "status": status, "updated": bool(existing)}


def main(argv: list) -> int:
    report, key = argv[0], (argv[1] if len(argv) > 1 else "default")
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
            number = (json.load(handle).get("pull_request") or {}).get("number")
        if not number:
            print("PlumbBridge: not a pull request event; skipping the comment.")
            return 0
        with open(report, encoding="utf-8") as handle:
            body = handle.read()
        result = upsert_comment(github(os.environ["GITHUB_TOKEN"]), os.environ["GITHUB_REPOSITORY"], number, body, key)
    except (OSError, KeyError, ValueError) as exc:
        print(f"::warning title=PlumbBridge::Could not comment on the pull request: {exc}")
        return 0
    if result["ok"]:
        print(f"PlumbBridge: {'updated' if result['updated'] else 'posted'} the results comment on #{number}.")
    else:
        print(f"::warning title=PlumbBridge::Could not comment on the pull request (HTTP {result['status']}). "
              'Grant "pull-requests: write", or ignore this on pull requests from forks.')
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
