#!/usr/bin/env python3
"""Add real footage to the shelf for the concepts the scripts actually use.

The Pexels API is paused and its site blocks scripted fetches, so this reads
Mixkit's public category pages, which expose direct mp4 URLs, and records each
clip with the concept words that found it. Tags are what the matcher scores, so
the tags here are the concept itself plus the words in the clip's own slug.

  python3 harvest_mixkit.py --concepts crypto courtroom police airport --per 2
"""
import argparse, json, os, re, subprocess, sys, urllib.parse, urllib.request

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
# concept -> the Mixkit category page that actually has footage for it
CATEGORY = {
    "crypto": "bitcoin", "bitcoin": "bitcoin",
    "courtroom": "court", "court": "court", "justice": "court", "gavel": "court",
    "police": "police", "crime": "police", "arrest": "police",
    "airport": "airport", "plane": "airplane", "airplane": "airplane",
    "hospital": "hospital", "medical": "hospital",
    "city": "city", "night": "city-night",
    "money": "money", "cash": "money",
    "office": "office", "laptop": "computer", "computer": "computer",
    "documents": "paper", "paper": "paper",
}

def page(slug):
    url = f"https://mixkit.co/free-stock-video/{slug}/"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8", "replace")

def clip_urls(html, want):
    """Best-resolution mp4 per clip id, in page order."""
    seen, out = set(), []
    for m in re.finditer(r'https://assets\.mixkit\.co/videos/(\d+)/(\d+)-(\d+)\.mp4', html):
        cid, _, res = m.group(1), m.group(2), int(m.group(3))
        if cid in seen:
            continue
        seen.add(cid)
        out.append((cid, res))
    best = {}
    for cid, res in out:
        if cid not in best or res > best[cid]:
            best[cid] = res
    ordered = [(cid, best[cid]) for cid, _ in out]
    return ordered[:want]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--concepts", nargs="+", required=True)
    ap.add_argument("--per", type=int, default=2)
    ap.add_argument("--shelf", default="/downloads/bot/shelf/index.json")
    ap.add_argument("--dir", default="/downloads/bot/shelf/clips")
    a = ap.parse_args()

    idx = json.load(open(a.shelf, encoding="utf-8"))
    have = {c["id"] for c in idx["clips"]}
    os.makedirs(a.dir, exist_ok=True)
    added = 0

    for concept in a.concepts:
        slug = CATEGORY.get(concept, concept)
        try:
            html = page(slug)
        except Exception as e:
            print(concept, "page failed", e, file=sys.stderr)
            continue
        picks = clip_urls(html, a.per * 3)
        took = 0
        for cid, res in picks:
            if took >= a.per:
                break
            key = f"mk{cid}"
            if key in have:
                continue
            dest = os.path.join(a.dir, f"{key}.mp4")
            url = f"https://assets.mixkit.co/videos/{cid}/{cid}-{res}.mp4"
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r, open(dest, "wb") as f:
                    f.write(r.read())
            except Exception as e:
                print(" ", key, "download failed", e, file=sys.stderr)
                continue
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                    "-show_entries", "stream=width,height,duration",
                                    "-of", "default=nw=1", dest], capture_output=True, text=True).stdout
            w = h = 0; d = 0.0
            for line in probe.splitlines():
                k, _, v = line.partition("=")
                if k == "width": w = int(float(v))
                elif k == "height": h = int(float(v))
                elif k == "duration": d = float(v)
            idx["clips"].append({
                "id": key, "file": f"clips/{key}.mp4",
                "title": f"{concept} ({slug} #{cid})",
                "tags": sorted({concept, slug, "mixkit"} | {w for w in re.split(r"[-_]", f"{concept} {slug}") if len(w) > 3}),
                "page": f"https://mixkit.co/free-stock-video/{slug}/",
                "license": "Mixkit", "license_url": "https://mixkit.co/license/",
                "duration": round(d, 1), "width": w, "height": h,
            })
            have.add(key); added += 1; took += 1
            print(f"+ {key} {concept} {w}x{h} {d:.1f}s")

    json.dump(idx, open(a.shelf, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"added {added} clips, shelf now {len(idx['clips'])}")

if __name__ == "__main__":
    main()
