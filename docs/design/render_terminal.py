"""Render captured terminal output (with ANSI colour codes) to a PNG, for docs/LOOK_AND_FEEL.md.

    python docs/design/render_terminal.py OUTPUT.txt IMAGE.png --title "plumbbridge --help" --font JetBrainsMono-Regular.ttf

Needs Pillow (a development tool, not a PlumbBridge dependency). The 16 ANSI colours PlumbBridge uses are
drawn with the Plumbnote dark-theme tokens, the way a terminal with that scheme shows them; 24-bit codes
are drawn as sent. Only SGR codes are interpreted (bold, reset, 30-37, 90-97, 38;2;r;g;b).
"""
import argparse
import re

from PIL import Image, ImageDraw, ImageFont

BG, FG, CHROME, BORDER = "#0e0f12", "#ecedf0", "#17181d", "#2f323a"
ANSI = {30: "#0b0c0f", 31: "#f2766b", 32: "#4cc38a", 33: "#e3b341", 34: "#79ccf3", 35: "#c4b5fd", 36: "#5eead4",
        37: "#ecedf0", 90: "#8d919b", 91: "#f2766b", 92: "#4cc38a", 93: "#e3b341", 94: "#79ccf3", 95: "#c4b5fd",
        96: "#5eead4", 97: "#ffffff"}
SGR = re.compile(r"\x1b\[([0-9;]*)m")


def spans(line):
    """[(text, colour, bold)] for one line."""
    colour, bold, out, pos = FG, False, [], 0
    for match in SGR.finditer(line):
        if match.start() > pos:
            out.append((line[pos:match.start()], colour, bold))
        codes = [int(c) for c in match.group(1).split(";") if c] or [0]
        i = 0
        while i < len(codes):
            code = codes[i]
            if code == 0:
                colour, bold = FG, False
            elif code == 1:
                bold = True
            elif code == 38 and codes[i + 1:i + 2] == [2]:
                colour = "#%02x%02x%02x" % tuple(codes[i + 2:i + 5])
                i += 4
            elif code in ANSI:
                colour = ANSI[code]
            i += 1
        pos = match.end()
    out.append((line[pos:], colour, bold))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("text")
    parser.add_argument("image")
    parser.add_argument("--title", default="")
    parser.add_argument("--font", required=True)
    parser.add_argument("--size", type=int, default=15)
    args = parser.parse_args()
    lines = open(args.text, encoding="utf-8").read().replace("\r", "").rstrip("\n").split("\n")
    font = ImageFont.truetype(args.font, args.size)
    cell_w, cell_h = font.getlength("M"), int(args.size * 1.5)
    cols = max(len(SGR.sub("", line)) for line in lines)
    pad, bar = 24, 40
    width, height = int(cols * cell_w + 2 * pad), len(lines) * cell_h + 2 * pad + bar
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width, bar], fill=CHROME)
    draw.line([0, bar, width, bar], fill=BORDER)
    for i, dot in enumerate(("#40444e",) * 3):
        draw.ellipse([16 + i * 18, bar / 2 - 5, 26 + i * 18, bar / 2 + 5], fill=dot)
    draw.text((84, bar / 2), args.title, font=font, fill="#8d919b", anchor="lm")
    for row, line in enumerate(lines):
        x, y = pad, bar + pad + row * cell_h
        for text, colour, bold in spans(line):
            draw.text((x, y), text, font=font, fill=colour, stroke_width=1 if bold else 0, stroke_fill=colour)
            x += font.getlength(text)
    image.save(args.image, optimize=True)


if __name__ == "__main__":
    main()
