#!/usr/bin/env python3
"""B-roll for a period story: real archival photographs first, stock only if honest.

The order is deliberate.

1. A still from the actual record - the valley, the building, the named thing -
   when the story's anchors give us one. This is the spine of a historical film.
2. A stock clip only when its own title or tags name the object the line names,
   and never one that has already been used, and never one that is obviously
   modern when the story is not.
3. Otherwise the scene holds: it reuses the previous shot rather than cutting to
   a generic one. A line with no honest picture gets no new picture.

Nothing here invents an image and nothing substitutes a plausible wrong one.
"""
import argparse, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from objects import objects_for, clip_carries

# a period film cannot cut to these, whatever their tags say
MODERN = ("times square", "neon", "skyscraper", "smartphone", "laptop", "drone shot",
          "modern city", "billboard", "traffic light", "shopping mall", "subway")


def is_modern(clip):
    hay = (str(clip.get("title", "")) + " " + " ".join(map(str, clip.get("tags", [])))).lower()
    return any(m in hay for m in MODERN)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--anchors", required=True, help="JSON {scene: [story-specific terms]}")
    ap.add_argument("--shelf", default=os.path.join(HERE, "..", "shelf", "index.json"))
    ap.add_argument("--work", default="/tmp/broll_period")
    ap.add_argument("--cards", default="", help="JSON spec of designed document cards")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    stills_dir = os.path.join(a.work, "stills")
    os.makedirs(stills_dir, exist_ok=True)

    print("1. archival stills from the story's own anchors")
    subprocess.run([sys.executable, os.path.join(HERE, "stills.py"), "--job", a.job,
                    "--outdir", stills_dir, "--terms", a.anchors,
                    "--manifest", os.path.join(a.work, "stills_manifest.json")], check=False)
    subprocess.run([sys.executable, os.path.join(HERE, "stills_to_clips.py"),
                    "--stills", stills_dir, "--outdir", a.outdir, "--seconds", "9"], check=False)

    if a.cards:
        print("2. designed cards for the facts that have no photograph")
        subprocess.run([sys.executable, os.path.join(HERE, "doc_cards.py"),
                        "--spec", a.cards, "--outdir", a.outdir], check=False)

    job = json.load(open(a.job, encoding="utf-8"))
    shelf = json.load(open(a.shelf, encoding="utf-8"))
    clips = shelf.get("clips", shelf) if isinstance(shelf, dict) else shelf
    used, held, stock, missing = set(), [], [], []
    prev = None
    for s in job["scenes"]:
        i = s["i"]
        dest = os.path.join(a.outdir, f"s{i:02d}.mp4")
        if os.path.exists(dest):
            prev = dest
            continue
        objs = objects_for(s["text"])
        pick = None
        for c in clips:
            if c["id"] in used or is_modern(c):
                continue
            if clip_carries(c, objs):
                pick = c
                break
        if pick and os.path.exists(os.path.join(os.path.dirname(a.shelf), pick["file"])):
            shutil.copyfile(os.path.join(os.path.dirname(a.shelf), pick["file"]), dest)
            used.add(pick["id"])
            stock.append(i)
            prev = dest
            print(f"scene {i:02d}: stock {pick['id']} for {objs[:2]}")
            continue
        if prev:
            shutil.copyfile(prev, dest)          # hold on the previous shot
            held.append(i)
            print(f"scene {i:02d}: hold (no honest picture for {objs[:2]})")
        else:
            missing.append(i)
            print(f"scene {i:02d}: nothing yet - first scene with no picture")

    print(f"\nstill scenes: {sum(1 for s in job['scenes'] if os.path.exists(os.path.join(a.outdir, f's{s[chr(105)]:02d}b.mp4')))}"
          f"  stock: {len(stock)}  held: {len(held)}  missing: {len(missing)}")
    if missing:
        sys.exit(f"scenes with no picture at all: {missing}")


if __name__ == "__main__":
    main()
