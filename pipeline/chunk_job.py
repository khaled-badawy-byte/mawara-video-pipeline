#!/usr/bin/env python3
"""Split one long episode into N small films, one per Gemini TTS request.

A single TTS call is capped at 4096 characters, about 5.8 minutes of narration.
So a 10 to 15 minute episode is not one big render: it is N independent chunks,
each with its own scenes, its own cards, its own render, stitched back together
in order by concat_chunks.py. That keeps every call inside the free tier and
lets a failed chunk be re-run on its own.
"""
import argparse, json, os


def split_scenes(scenes, max_chars):
    chunks, cur, size = [], [], 0
    for s in scenes:
        n = len(s["text"].strip())
        if cur and size + n > max_chars:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(s)
        size += n + 1
    if cur:
        chunks.append(cur)
    return chunks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--max-chars", type=int, default=1800,
                    help="narration characters per chunk; keep under the 4096 TTS cap")
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8"))
    scenes = job["scenes"]
    chunks = split_scenes(scenes, a.max_chars)
    os.makedirs(a.outdir, exist_ok=True)
    manifest = []
    for i, part in enumerate(chunks, 1):
        # keep the film scene number: cards and stills are keyed on it, not on
        # the position inside the chunk
        renum = [dict(s, i=n, scene_no=s.get("scene_no", s.get("i", n))) for n, s in enumerate(part, 1)]
        title = f"{job.get('title', 'episode')} [{i}/{len(chunks)}]"
        path = os.path.join(a.outdir, f"c{i:02d}.json")
        json.dump({"title": title, "scenes": renum},
                  open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        chars = sum(len(s["text"].strip()) + 1 for s in part)
        manifest.append({"chunk": i, "file": path, "scenes": len(part), "chars": chars})
        print(f"chunk {i:02d}: {len(part)} scenes, {chars} chars -> {path}")
    json.dump(manifest, open(os.path.join(a.outdir, "manifest.json"), "w", encoding="utf-8"), indent=1)
    print(f"{len(chunks)} chunks, {len(scenes)} scenes, "
          f"{sum(m['chars'] for m in manifest)} chars total")


if __name__ == "__main__":
    main()
