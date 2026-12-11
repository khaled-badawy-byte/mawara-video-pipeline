#!/usr/bin/env python3
"""Raw footage in, finished edit out, for the bot.

The Telegram bot hands this one video (or a link) and gets back an edit:
transcribe the speech, cut it into sentences, cut away to real stock footage
only where the sentence has an honest match, keep the creator's own audio.

  python3 edit_raw_job.py --video /tmp/in.mp4 --out /tmp/out.mp4
  python3 edit_raw_job.py --url "https://..." --out /tmp/out.mp4 --lang ar
"""
import argparse, json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from edit_raw import plan, render, dur, hhmmss   # noqa: E402


def wav16k(video, work):
    out = os.path.join(work, "in16k.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-vn",
                    "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", out], check=True)
    return out


def transcribe(video, work, lang):
    from faster_whisper import WhisperModel
    model = WhisperModel("large-v3", device="cpu", compute_type="int8")
    segs, _ = model.transcribe(wav16k(video, work), language=lang, vad_filter=True, beam_size=5)
    return [{"start": s.start, "end": s.end, "text": s.text.strip()} for s in segs]


def sentences_from_segments(segs, total, max_len=14.0):
    """Whisper gives clauses; an editor cuts at full stops and long pauses."""
    out, cur = [], None
    for i, s in enumerate(segs):
        if cur is None:
            cur = {"start": s["start"], "end": s["end"], "text": s["text"]}
        else:
            cur["text"] += " " + s["text"]; cur["end"] = s["end"]
        nxt = segs[i + 1]["start"] if i + 1 < len(segs) else None
        pause = (nxt - s["end"]) if nxt is not None else 99
        ended = s["text"].rstrip().endswith((".", "؟", "!", "،", ":"))
        if (ended and (s["end"] - cur["start"]) > 2.0) or pause > 0.7 or (cur["end"] - cur["start"]) >= max_len:
            out.append(cur); cur = None
    if cur:
        out.append(cur)
    for i, r in enumerate(out):
        r["end"] = out[i + 1]["start"] if i + 1 < len(out) else total
    return [r for r in out if r["end"] - r["start"] > 0.4]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default="/tmp/editjob")
    ap.add_argument("--lang", default="ar")
    ap.add_argument("--shelf", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shelf", "index.json"))
    ap.add_argument("--threshold", type=float, default=2.4)
    ap.add_argument("--report", default="")
    a = ap.parse_args()

    os.makedirs(a.work, exist_ok=True)
    video = a.video
    if not video and a.url:
        video = os.path.join(a.work, "source.mp4")
        subprocess.run(["yt-dlp", "-f", "b", "--merge-output-format", "mp4",
                        "-o", video, a.url], check=True)
    if not video or not os.path.exists(video):
        raise SystemExit("no video to edit")

    total = dur(video)
    segs = transcribe(video, a.work, a.lang)
    sents = sentences_from_segments(segs, total)
    print(f"transcribed {len(segs)} clauses -> {len(sents)} sentences, {total:.1f}s")

    shelf = json.load(open(a.shelf, encoding="utf-8"))["clips"]
    rows = plan(sents, shelf, a.threshold)
    cuts = [r for r in rows if r["cutaway"]]
    print(f"{len(cuts)} of {len(rows)} sentences get a cutaway")
    for r in rows:
        print(f"  {hhmmss(r['start'])}  {'CUT ' + r['clip_title'][:40] if r['cutaway'] else 'speaker'}")

    n, made = render(video, rows, a.work, a.out, os.path.dirname(os.path.abspath(a.shelf)))
    report = {
        "source": os.path.basename(video), "source_seconds": round(total, 1),
        "out_seconds": round(dur(a.out), 1), "pieces": n,
        "sentences": len(rows), "cutaways": made,
        "lines": [{"t": hhmmss(r["start"]), "text": r["text"][:120],
                   "cutaway": r["clip_title"] if r["cutaway"] else None,
                   "score": r["score"]} for r in rows],
    }
    if a.report:
        json.dump(report, open(a.report, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"done: {a.out} {report['out_seconds']}s, {made} cutaways")

if __name__ == "__main__":
    main()
