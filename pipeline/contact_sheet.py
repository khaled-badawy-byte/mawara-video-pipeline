#!/usr/bin/env python3
"""One frame per scene, numbered, with the line it plays over written beside it.

The score can say a clip matched and still put a cat in a straw hat next to the
word earrings. Only eyes catch that, so this makes looking cheap: a single image
with every scene's frame, numbered, plus a text list pairing each number with its
line. If a frame and its line do not belong together, it is obvious in one pass.
"""
import argparse, json, os, subprocess, sys

from PIL import Image, ImageDraw


def grab(video, t, path, width=480):
    subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video,
                    "-frames:v", "1", "-vf", f"scale={width}:-2", "-y", path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--job", required=True, help="the job JSON the film was rendered from")
    ap.add_argument("--out", required=True, help="contact sheet PNG")
    ap.add_argument("--lines-out", default="", help="text file pairing each number with its line")
    ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--cols", type=int, default=5)
    ap.add_argument("--provenance", default="",
                    help="provenance.json from the b-roll stage: where each picture came from")
    a = ap.parse_args()

    job = json.load(open(a.job, encoding="utf-8"))
    scenes = job["scenes"]
    dur = a.duration
    if not dur:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=nw=1:nk=1", a.video], capture_output=True, text=True)
        dur = float(out.stdout.strip())
    # one frame in the middle of each scene's share of the film
    step = dur / len(scenes)
    tmp = os.path.join(os.path.dirname(a.out) or ".", "cs_frames")
    os.makedirs(tmp, exist_ok=True)
    thumbs = []
    for i, s in enumerate(scenes, 1):
        t = step * (i - 0.5)
        p = os.path.join(tmp, f"f{i:02d}.png")
        grab(a.video, t, p)
        thumbs.append((i, Image.open(p).convert("RGB"), s["text"]))

    prov = {}
    if a.provenance and os.path.exists(a.provenance):
        prov = {int(k): v for k, v in json.load(open(a.provenance, encoding="utf-8")).items()}
    tw, th = thumbs[0][1].size
    label_h = 22
    cols = a.cols
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * (th + label_h)), (18, 18, 18))
    draw = ImageDraw.Draw(sheet)
    for n, (i, im, _) in enumerate(thumbs):
        x = (n % cols) * tw
        y = (n // cols) * (th + label_h)
        sheet.paste(im, (x, y))
        tag = prov.get(i, {}).get("source", "")
        draw.text((x + 6, y + th + 4), f"{i:02d} {tag}", fill=(255, 220, 120))
    sheet.save(a.out)
    print(f"contact sheet: {a.out} ({len(thumbs)} scenes, {cols}x{rows})")

    if a.lines_out:
        with open(a.lines_out, "w", encoding="utf-8") as f:
            for i, _, text in thumbs:
                p = prov.get(i, {})
                tag = p.get("source", "?")
                extra = f" {p.get('id', '')}" if p.get("id") else ""
                objs = f" [{', '.join(p.get('objects', [])[:3])}]" if p.get("objects") else ""
                f.write(f"{i:02d}  {tag}{extra}{objs}  |  {text}\n")
        print(f"lines: {a.lines_out}")


if __name__ == "__main__":
    main()
