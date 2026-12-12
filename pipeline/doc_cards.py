#!/usr/bin/env python3
"""Designed document cards: the facts, in the channel's own visual language.

Some of the strongest material in a mystery is textual - the list of what was
found beside the body, eight names in hotel forms, the route she took, the
autopsy findings. There is no photograph of those, and a stock clip standing in
for them is a lie. So they are designed: type on a dark field, in the same gold
and cream the channel already uses, revealing in time with the narration.

Everything here is original, so there is no licence to check and nothing to
clear, and it works for any story the bot is given.

Output: one mp4 per card, 1920x1080, ready to sit in the clips directory beside
the archival stills.
"""
import argparse, json, os, subprocess, sys, tempfile

from PIL import Image, ImageDraw, ImageFont
from PIL import features

W, H, FPS = 1920, 1080, 25
BG = (12, 12, 14)
GOLD = (214, 176, 96)
CREAM = (238, 232, 220)
DIM = (120, 116, 110)
FONT_DIR = "/usr/share/fonts/truetype/noto"


def font(size, weight="Regular"):
    for name in (f"NotoSansArabic-{weight}.ttf", "NotoSansArabic-Regular.ttf"):
        p = os.path.join(FONT_DIR, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    raise SystemExit("no Arabic font found")


# PIL ships with Raqm here, which shapes and orders Arabic itself. Running the
# text through arabic_reshaper and python-bidi as well reverses it twice and
# draws the words backwards, so the text goes in exactly as written.
assert features.check("raqm"), "PIL needs Raqm for Arabic shaping"


def ar(text):
    return str(text)


def draw_rtl(d, y, text, f, fill, right=None):
    """Right-aligned Arabic, centred by default, or ending at `right`."""
    t = ar(text)
    w = d.textlength(t, font=f)
    x = ((W + w) / 2 - w) if right is None else (right - w)
    d.text((x, y), t, font=f, fill=fill)
    return w


def draw_list_row(d, y, text, f, fill, right):
    """An RTL list row: the marker sits to the right of the line, where an
    Arabic reader starts, and the text runs leftwards from it."""
    draw_rtl(d, y, text, f, fill, right=right)
    d.rectangle([right + 26, y + f.size * 0.52, right + 48, y + f.size * 0.52 + 7], fill=GOLD)


def base():
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([60, 60, W - 60, H - 60], outline=(38, 36, 34), width=2)
    d.line([80, 130, 300, 130], fill=GOLD, width=3)
    return im, d


def card_date(title, caption, seconds, out):
    im, d = base()
    draw_rtl(d, 300, title, font(150, "Bold"), CREAM)
    if caption:
        draw_rtl(d, 520, caption, font(58), GOLD)
    w = Frames(seconds, out)
    for _ in range(int(seconds * FPS)):
        w.add(im)
    w.done()


def card_list(heading, items, seconds, out, per_item=None):
    """Items appear one at a time, as the narration names them."""
    n = len(items)
    per = per_item or max(1.2, (seconds - 1.0) / max(1, n))
    w = Frames(seconds, out)
    total = int(seconds * FPS)
    for k in range(total):
        t = k / FPS
        im, d = base()
        draw_rtl(d, 140, heading, font(64, "Bold"), GOLD)
        shown = min(n, int(max(0, t - 0.4) // per) + 1)
        y = 300
        for i in range(shown):
            alpha = min(1.0, (t - 0.4 - i * per) / 0.35)
            # items are cream, never gold: the heading is the loudest thing on
            # the card, and each row settles from dim to cream as it lands
            col = tuple(int(DIM[c] + (CREAM[c] - DIM[c]) * alpha) for c in range(3))
            draw_list_row(d, y, items[i], font(56), col, W - 420)
            y += 96
        w.add(im)
    w.done()


def card_stack(heading, items, seconds, out):
    """Names pile up, each one over the last, until the list is unreadable."""
    n = len(items)
    total = int(seconds * FPS)
    w = Frames(seconds, out)
    for k in range(total):
        t = k / FPS
        im, d = base()
        draw_rtl(d, 140, heading, font(64, "Bold"), GOLD)
        shown = min(n, int(max(0, t - 0.4) / max(0.5, (seconds - 1.2) / n)) + 1)
        for i in range(shown):
            y = 280 + i * 78
            size = font(54)
            draw_rtl(d, y, items[i], size, CREAM if i == shown - 1 else DIM)
        w.add(im)
    w.done()


def card_casefile(title, rows, seconds, out):
    """A case file: a title and labelled facts filling in one by one."""
    total = int(seconds * FPS)
    per = max(1.0, (seconds - 1.0) / max(1, len(rows)))
    w = Frames(seconds, out)
    for k in range(total):
        t = k / FPS
        im, d = base()
        draw_rtl(d, 150, title, font(66, "Bold"), GOLD)
        y = 300
        shown = min(len(rows), int(max(0, t - 0.4) // per) + 1)
        for i in range(shown):
            label, value = rows[i]
            d.text((190, y + 6), ar(label), font=font(40), fill=DIM)
            draw_rtl(d, y, value, font(52), CREAM)
            y += 108
        w.add(im)
    w.done()


class Frames:
    """Writes each frame to disk as it is drawn.

    Holding a few hundred full-HD frames in memory gets the process killed, so
    frames stream straight to a temp directory and ffmpeg reads them back.
    """

    def __init__(self, seconds, out):
        self.dir = tempfile.mkdtemp()
        self.n = 0
        self.out = out
        self.seconds = seconds

    def add(self, im):
        im.save(os.path.join(self.dir, f"f{self.n:05d}.png"))
        self.n += 1

    def done(self):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS),
                        "-i", os.path.join(self.dir, "f%05d.png"), "-t", str(self.seconds),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-pix_fmt", "yuv420p", self.out], check=True)
        print(f"card: {os.path.basename(self.out)} ({self.seconds}s, {self.n} frames)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True, help="JSON list of cards")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--job", default="",
                    help="the chunk job; cards are keyed on the film scene number "
                         "(scene_no) and written at the chunk's own position")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    # A chunk renumbers its scenes from 1, but cards are written against the
    # film's scene numbers. Map one to the other so the right card lands on the
    # right line whichever chunk it falls in.
    pos_of = {}
    if a.job:
        jb = json.load(open(a.job, encoding="utf-8"))
        for sc in jb["scenes"]:
            pos_of[int(sc.get("scene_no", sc["i"]))] = int(sc["i"])
    for c in json.load(open(a.spec, encoding="utf-8")):
        if a.job and int(c["scene"]) not in pos_of:
            continue
        idx = pos_of.get(int(c["scene"]), int(c["scene"])) if a.job else int(c["scene"])
        out = os.path.join(a.outdir, f"s{idx:02d}.mp4")
        kind = c.get("kind", "date")
        if kind == "date":
            card_date(c["title"], c.get("caption", ""), c.get("seconds", 8), out)
        elif kind == "list":
            card_list(c["heading"], c["items"], c.get("seconds", 10), out)
        elif kind == "stack":
            card_stack(c["heading"], c["items"], c.get("seconds", 10), out)
        elif kind == "casefile":
            card_casefile(c["title"], [tuple(r) for r in c["rows"]], c.get("seconds", 10), out)
        else:
            sys.exit(f"unknown card kind: {kind}")


if __name__ == "__main__":
    main()
