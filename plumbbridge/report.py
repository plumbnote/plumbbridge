"""`plumbbridge check`: what an OpenAPI description yields as tools, as JSON, Markdown, JUnit XML or HTML."""
from __future__ import annotations

import html
import json
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape, quoteattr

from . import __version__
from .openapi import Operation
from .style import Style

FORMATS = ("markdown", "json", "junit", "html")
TERMINAL = "text"  # the default when stdout is a terminal: aligned, with symbols and colour
MANY_TOOLS = 40  # above this, agents choose tools less accurately and the definitions cost many tokens


def collect(spec_path: str, spec: Dict[str, Any], operations: List[Operation], exposed: List[Operation],
            skipped: List[str]) -> Dict[str, Any]:
    info = spec.get("info") if isinstance(spec.get("info"), dict) else {}
    rows = [{"name": op.name, "method": op.method.upper(), "path": op.path, "signature": op.signature(),
             "exposed": op in exposed, "read_only": op.method in ("get", "head"), "notes": list(op.notes)}
            for op in operations]
    problems = [dict(zip(("operation", "reason"), line.split(": ", 1))) for line in skipped]
    warnings = [f"{len(exposed)} tools exposed: agents choose less accurately among more than {MANY_TOOLS}; "
                "name the ones you need with --tool"] if len(exposed) > MANY_TOOLS else []
    return {"tool": "plumbbridge", "version": __version__, "spec": spec_path,
            "title": str(info.get("title") or ""), "openapi": str(spec.get("openapi") or ""),
            "passed": not skipped,
            "summary": {"operations": len(operations) + len(skipped), "tools": len(operations),
                        "exposed": len(exposed), "skipped": len(skipped),
                        "notes": sum(len(op.notes) for op in operations)},
            "operations": rows, "skipped": problems, "warnings": warnings}


def _headline(data: Dict[str, Any]) -> str:
    s = data["summary"]
    verdict = "PASS" if data["passed"] else "FAIL"
    return (f"{verdict}: {s['tools']} of {s['operations']} operations became tools, {s['exposed']} exposed, "
            f"{s['skipped']} skipped")


def markdown(data: Dict[str, Any]) -> str:
    cell = lambda text: str(text).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    lines = [f"## PlumbBridge check: {cell(data['title'] or data['spec'])}", "", f"**{_headline(data)}**", "",
             f"Description: `{cell(data['spec'])}` (OpenAPI {cell(data['openapi'])}), PlumbBridge {data['version']}", ""]
    if data["operations"]:
        lines += ["| Tool | Method and path | Exposed | Notes |", "|---|---|---|---|"]
        lines += [f"| `{cell(r['signature'])}` | {r['method']} `{cell(r['path'])}` | "
                  f"{'yes' if r['exposed'] else 'no (add --tool ' + cell(r['name']) + ')'} | "
                  f"{cell('; '.join(r['notes']))} |" for r in data["operations"]]
        lines.append("")
    if data["skipped"]:
        lines += ["### Skipped", "", "| Operation | Reason |", "|---|---|"]
        lines += [f"| {cell(p['operation'])} | {cell(p.get('reason', ''))} |" for p in data["skipped"]]
        lines.append("")
    lines += [f"> warning: {cell(w)}" for w in data["warnings"]]
    return "\n".join(lines).rstrip() + "\n"


def junit(data: Dict[str, Any]) -> str:
    s = data["summary"]
    cases = [f'    <testcase classname="plumbbridge.tools" name={quoteattr(r["method"] + " " + r["path"])}>'
             f'<system-out>{escape(r["signature"] + (" (exposed)" if r["exposed"] else " (not exposed)"))}'
             f'</system-out></testcase>' for r in data["operations"]]
    cases += [f'    <testcase classname="plumbbridge.tools" name={quoteattr(p["operation"])}>'
              f'<failure message={quoteattr(p.get("reason", ""))} type="skipped-operation">'
              f'{escape(p.get("reason", ""))}</failure></testcase>' for p in data["skipped"]]
    out = "\n".join(escape(w) for w in data["warnings"])
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<testsuites name="plumbbridge check" tests="{s["operations"]}" failures="{s["skipped"]}">\n'
            f'  <testsuite name={quoteattr(data["title"] or data["spec"])} tests="{s["operations"]}" '
            f'failures="{s["skipped"]}" errors="0" skipped="0">\n'
            + "".join(c + "\n" for c in cases)
            + (f"    <system-out>{out}</system-out>\n" if out else "")
            + "  </testsuite>\n</testsuites>\n")


def html_page(data: Dict[str, Any]) -> str:
    e = html.escape
    rows = "".join(f"<tr><td><code>{e(r['signature'])}</code></td><td>{e(r['method'])} <code>{e(r['path'])}</code></td>"
                   f"<td>{'yes' if r['exposed'] else 'no'}</td><td>{e('; '.join(r['notes']))}</td></tr>"
                   for r in data["operations"])
    skipped = "".join(f"<tr><td>{e(p['operation'])}</td><td>{e(p.get('reason', ''))}</td></tr>" for p in data["skipped"])
    warnings = "".join(f"<p class=warn>warning: {e(w)}</p>" for w in data["warnings"])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PlumbBridge check: {e(data['title'] or data['spec'])}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#1b1b1f}}
table{{border-collapse:collapse;width:100%;margin:1rem 0}}th,td{{border:1px solid #d0d0d7;padding:.35rem .5rem;text-align:left;vertical-align:top}}
th{{background:#f3f3f6}}.PASS{{color:#11643a}}.FAIL{{color:#a3121f}}.warn{{color:#8a5300}}</style></head>
<body><h1>PlumbBridge check: {e(data['title'] or data['spec'])}</h1>
<p class="{'PASS' if data['passed'] else 'FAIL'}"><strong>{e(_headline(data))}</strong></p>
<p>Description: <code>{e(data['spec'])}</code> (OpenAPI {e(data['openapi'])}), PlumbBridge {e(data['version'])}</p>
<h2>Tools</h2><table><tr><th>Tool</th><th>Method and path</th><th>Exposed</th><th>Notes</th></tr>{rows}</table>
{'<h2>Skipped</h2><table><tr><th>Operation</th><th>Reason</th></tr>' + skipped + '</table>' if skipped else ''}
{warnings}</body></html>
"""


def text(data: Dict[str, Any], look: Style) -> str:
    """The report for a terminal. Same findings as the other formats."""
    s = data["summary"]
    sep = " · " if look.unicode else " | "
    title = f"PlumbBridge check{sep}{data['title'] or data['spec']}"
    verdict = (look.paint(f"{look.symbol('ok')} PASS", "success", bold=True) if data["passed"]
               else look.paint(f"{look.symbol('fail')} FAIL", "danger", bold=True))
    lines = [look.heading(title), look.paint(sep.join(filter(None, (
        data["spec"], data["openapi"] and f"OpenAPI {data['openapi']}", f"PlumbBridge {data['version']}"))), "muted"),
        look.rule(min(max(len(title), 40), 72)),
        f"{verdict}  {s['tools']} of {s['operations']} operations became tools, "
        f"{look.paint(str(s['exposed']) + ' exposed', 'success')}, "
        + (look.paint(f"{s['skipped']} skipped", "danger") if s["skipped"] else "0 skipped"), ""]
    if data["operations"]:
        rows = [[(look.symbol("ok" if r["exposed"] else "off"), "success" if r["exposed"] else "muted"),
                 (r["signature"], "accent" if r["exposed"] else None), (r["method"], "bold"), r["path"],
                 ("exposed", "success") if r["exposed"] else (f"held back: add --tool {r['name']}", "muted")]
                for r in data["operations"]]
        lines.append(look.bold("Tools"))
        for row, line in zip(data["operations"], look.table(rows, indent="  ")):
            lines.append(line)
            lines += [f"       {look.paint(look.symbol('note') + ' ' + note, 'muted')}" for note in row["notes"]]
        lines.append("")
    if data["skipped"]:
        lines.append(look.bold("Skipped"))
        lines += look.table([[(look.symbol("fail"), "danger"), (p["operation"], "bold"), (p.get("reason", ""), "danger")]
                             for p in data["skipped"]], indent="  ")
        lines.append("")
    lines += [f"{look.paint(look.symbol('warn') + ' warning', 'warning', bold=True)} {w}" for w in data["warnings"]]
    return "\n".join(lines).rstrip() + "\n"


def render(data: Dict[str, Any], fmt: str, look: Optional[Style] = None) -> str:
    if fmt == TERMINAL:
        return text(data, look or Style.plain())
    if fmt == "json":
        return json.dumps(data, indent=2) + "\n"
    return {"markdown": markdown, "junit": junit, "html": html_page}[fmt](data)
