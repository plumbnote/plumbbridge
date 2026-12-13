---
title: Look and feel
---

# Look and feel audit

PlumbBridge has no window. What people see is terminal output, `--help`, the `guide` walkthroughs
and this site. This page records how those were brought into the Plumbnote family look
(the `plumbnote-common` design system: `DESIGN.md` and `docs/ROLLOUT.md`), what changed, and what
was kept plain on purpose.

## Method

1. Captured six screens before the change, from the parity branch, at 100 columns:
   `--help`, `tools`, `check`, a refused `serve`, `guide start` and `demo`.
2. Went through each one against the design rules: one accent (PlumbBridge teal) used only for
   commands and the next step; status as colour plus a symbol, never colour alone; sentence case;
   short errors that say what to do next.
3. Changed the output, then captured the same six screens again and checked that the plain
   output (`NO_COLOR`, piped, `TERM=dumb`) is byte-for-byte what it was before, except `--help`
   (see finding 6).

The colour tokens are copied from `plumbnote_common.design` (accent `#5eead4` dark / `#0f766e`
light; success, warning, danger and muted from the shared status palette). PlumbBridge stays
standard-library only, so it copies the values rather than depending on the package.

## Findings

| # | Finding | Severity | Change |
|---|---------|----------|--------|
| 1 | `tools` and `serve` listed operations as raw text: status words of different widths, the reason glued to the end of the line, no summary. | Medium | Aligned columns with a status symbol (✓ exposed, ○ held back, ✗ skipped) in the status colour, notes on their own muted line, and a summary line: `2 exposed · 0 held back · 2 skipped`. |
| 2 | Errors were argparse's `plumbbridge: error: ...` with no next step, and unexpected errors looked the same as bad options. | High | One layout for every error: `✗ error` in the danger colour, the message, and a muted hint (`Run plumbbridge --help ...`, or `run with --debug ...`). |
| 3 | `check` in a terminal printed Markdown source. | Medium | New `--format text`, the default on a terminal: heading, file and version line, a ✓ PASS / ✗ FAIL verdict, a Tools table and a Skipped table. Piped or with `--out` it still writes Markdown. |
| 4 | `--help` was one block of grey text; the 14 examples were hard to scan. | Medium | Section headings bold, commands bold, options and example commands in the accent, example comments muted. |
| 5 | `guide` showed `[1/4] Title` and a bare `>` prompt; commands looked like prose. | Low | `Step 1 of 4 · Title`, commands in the accent, the keys line bold/muted, an accent prompt, `✓ Done.` at the end. |
| 6 | `--help` listed the commands twice (`{demo,tools,...}` in the usage line and again as a heading). | Low | Usage reads `COMMAND ...` and the list sits under `commands:`. This is the one change visible in plain output too. |
| 7 | `demo` mixed headings, shell commands and protocol traffic in one style. | Low | Numbered headings in the accent, `$ command` lines, → requests and ← replies (`->`/`<-` in ASCII), errors in the danger colour, a bold `Next:`. |
| 8 | Update notice, `config` success and `skill install` lines had no status. | Low | A green ✓ before done messages; the update notice in the warning colour. |
| 9 | The docs site was stock minima (blue links, system fonts, light only). | Medium | Plumbnote theme: Inter and JetBrains Mono (subset WOFF2, OFL licences alongside), PlumbBridge teal for links and focus, the shared neutrals, soft-tint tables and code, and a dark mode that follows the system. Every text colour pair was checked at 4.5:1 or better. |

## Before and after

All screenshots are on the Plumbnote dark palette, rendered from captured terminal output by
[`design/render_terminal.py`](design/render_terminal.py). The "after" captures ran with
`FORCE_COLOR=1 COLORTERM=truecolor`.

| Screen | Before | After |
|--------|--------|-------|
| `--help` | ![help before](design/before/help.png) | ![help after](design/after/help.png) |
| `tools` | ![tools before](design/before/tools.png) | ![tools after](design/after/tools.png) |
| `check` | ![check before](design/before/check.png) | ![check after](design/after/check.png) |
| Error | ![error before](design/before/error.png) | ![error after](design/after/error.png) |
| `guide start` | ![guide before](design/before/guide.png) | ![guide after](design/after/guide.png) |
| `demo` | ![demo before](design/before/demo.png) | ![demo after](design/after/demo.png) |

## When output stays plain

- Colour is used only when the stream is a terminal. `NO_COLOR` (any value) and `TERM=dumb` turn it
  off; `FORCE_COLOR=1` or `CLICOLOR_FORCE=1` turn it on when piped.
- With colour off, every line is what it was before this change (apart from finding 6), so scripts
  that read stderr keep working.
- Symbols fall back to ASCII (`+`, `-`, `x`, `->`) when the stream's encoding cannot show them.
- 24-bit colour is used when `COLORTERM` is `truecolor` or `24bit`; otherwise the 16 standard
  colours, which follow the terminal's own scheme. `PLUMBNOTE_THEME=light` or `dark` picks the token
  set when the background cannot be read from `COLORFGBG`.
- `serve` writes only JSON-RPC to stdout, whatever the colour settings. Its startup line, warnings
  and update notice go to stderr. A test runs `serve` with `FORCE_COLOR=1` and checks every stdout
  line parses as JSON.

## Not covered

- Only the rendered captures were looked at. Windows Terminal, macOS Terminal, iTerm2 and common
  Linux terminals were not checked by eye.
- The screenshots are rendered from captured output, not photographed from a terminal, so font
  hinting and line height differ slightly from a real window.
