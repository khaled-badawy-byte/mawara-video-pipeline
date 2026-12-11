#!/usr/bin/env python3
"""Raw footage in, an edit out.

Takes the video the creator shot, reads the sentences from a transcript, and
decides line by line whether the speaker stays on screen or the picture cuts
away to real stock footage that matches that sentence. Audio is the creator's
own, untouched; only the picture changes.

A line with no honest match keeps the speaker on screen. That is deliberate: a
wrong cutaway is worse than no cutaway.

  python3 edit_raw.py --video raw.mp4 --sentences transcript.md \
      --shelf shelf/index.json --out /tmp/edit.mp4 --work /tmp/editwork
"""
import argparse, json, os, re, subprocess, sys

W, H, FPS = 1080, 1920, 30          # vertical, because the raw footage is vertical
GAP_KEEP = 0.55                      # pauses longer than this get tightened
MIN_CUT = 0.9                        # never make a piece shorter than this


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("ffmpeg failed: " + " ".join(cmd)[:400] + "\n" + r.stderr[-1500:])


def dur(p):
    return float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", p],
        capture_output=True, text=True).stdout.strip() or 0)


def hhmmss(t):
    t = float(t)
    return f"{int(t // 60)}:{t % 60:05.2f}"


def parse_sentences(md_path, total):
    """Sentences with their start times, from the transcript the pipeline writes."""
    text = open(md_path, encoding="utf-8").read()
    body = text.split("## النص الكامل")[-1]
    rows = re.findall(r"\*\*(\d+):(\d+(?:\.\d+)?)\*\*\s*(.+)", body)
    out = []
    for m, s, line in rows:
        start = int(m) * 60 + float(s)
        out.append({"start": start, "text": line.strip()})
    for i, r in enumerate(out):
        r["end"] = out[i + 1]["start"] if i + 1 < len(out) else total
    return [r for r in out if r["end"] - r["start"] > 0.4]


def plan(sentences, shelf, threshold, max_reuse=1):
    """Which lines get a cutaway, and to what. Everything else keeps the speaker."""
    from match import concepts_for, score_clip
    used, plan_rows = {}, []
    for s in sentences:
        wanted = concepts_for(s["text"])
        ranked = []
        for c in shelf:
            if used.get(c["id"], 0) >= max_reuse:
                continue
            sc, hit = score_clip(c, wanted, [])
            ranked.append((sc, hit, c))
        ranked.sort(key=lambda x: -x[0])
        if ranked and ranked[0][0] >= threshold:
            sc, hit, clip = ranked[0]
            used[clip["id"]] = used.get(clip["id"], 0) + 1
            plan_rows.append({**s, "cutaway": clip["file"], "clip_title": clip["title"],
                              "score": round(sc, 2), "matched": hit})
        else:
            plan_rows.append({**s, "cutaway": None, "score": round(ranked[0][0], 2) if ranked else 0.0,
                              "matched": []})
    return plan_rows


def render(video, rows, work, out, shelf_root):
    os.makedirs(work, exist_ok=True)
    pieces, audio_spans = [], []
    idx = 0

    def raw_piece(t0, t1):
        nonlocal idx
        idx += 1
        p = os.path.join(work, f"p{idx:03d}.mp4")
        if os.path.exists(p) and os.path.getsize(p) > 20000:
            pieces.append(p); return
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", video,
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", p])
        pieces.append(p)

    def broll_piece(t0, t1, rel):
        nonlocal idx
        idx += 1
        src = os.path.join(shelf_root, rel)
        p = os.path.join(work, f"p{idx:03d}.mp4")
        if os.path.exists(p) and os.path.getsize(p) > 20000:
            pieces.append(p); return
        run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-ss", "1.0",
             "-t", f"{t1 - t0:.3f}", "-i", src,
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", p])
        pieces.append(p)

    for r in rows:
        t0, t1 = r["start"], r["end"]
        if t1 - t0 < MIN_CUT:
            continue
        if r["cutaway"]:
            span = t1 - t0
            head = min(0.45, span * 0.15)
            tail = min(0.45, span * 0.15)
            mid0, mid1 = t0 + head, t1 - tail
            if head > 0.15:
                raw_piece(t0, mid0)
            broll_piece(mid0, mid1, r["cutaway"])
            if tail > 0.15:
                raw_piece(mid1, t1)
        else:
            raw_piece(t0, t1)
        audio_spans.append((t0, t1))

    # audio: the creator's own track over exactly the same spans, so nothing drifts
    afiles = []
    for i, (t0, t1) in enumerate(audio_spans):
        a = os.path.join(work, f"a{i:03d}.m4a")
        if os.path.exists(a) and os.path.getsize(a) > 5000:
            afiles.append(a); continue
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", video,
             "-vn", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", a])
        afiles.append(a)

    vl = os.path.join(work, "v.txt"); al = os.path.join(work, "a.txt")
    open(vl, "w").write("".join(f"file '{p}'\n" for p in pieces))
    open(al, "w").write("".join(f"file '{p}'\n" for p in afiles))
    vcat = os.path.join(work, "vcat.mp4"); acat = os.path.join(work, "acat.m4a")
    # every piece was encoded with the same settings, so joining them is a copy,
    # not another full re-encode of the whole film
    try:
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", vl, "-c", "copy", vcat])
    except SystemExit:
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", vl,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", vcat])
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", al,
         "-c:a", "aac", "-b:a", "192k", acat])
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", vcat, "-i", acat, "-map", "0:v", "-map", "1:a",
         "-c:v", "copy", "-c:a", "copy", "-movflags", "+faststart", "-shortest", out])
    return len(pieces), len([r for r in rows if r["cutaway"]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--sentences", required=True)
    ap.add_argument("--shelf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default="/tmp/editwork")
    ap.add_argument("--threshold", type=float, default=2.4)
    ap.add_argument("--plan-only", action="store_true")
    a = ap.parse_args()

    total = dur(a.video)
    sents = parse_sentences(a.sentences, total)
    shelf = json.load(open(a.shelf, encoding="utf-8"))["clips"]
    rows = plan(sents, shelf, a.threshold)
    root = os.path.dirname(os.path.abspath(a.shelf))

    print(f"{len(rows)} sentences, {total:.1f}s of footage\n")
    for r in rows:
        tag = f"CUT -> {r['clip_title'][:38]} ({r['score']})" if r["cutaway"] else f"speaker ({r['score']})"
        print(f"{hhmmss(r['start'])}  {tag}")
        print(f"        «{r['text'][:78]}»")

    if a.plan_only:
        return
    n, cuts = render(a.video, rows, a.work, a.out, root)
    print(f"\nrendered {a.out}: {n} pieces, {cuts} cutaways, {dur(a.out):.1f}s")


if __name__ == "__main__":
    main()
