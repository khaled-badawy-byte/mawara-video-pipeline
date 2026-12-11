#!/usr/bin/env python3
"""Generate a whole video's narration in ONE Gemini TTS request, then split it
into per-scene files. The free tier allows 10 requests per day, so one request
per video is the difference between two videos a day and none.

Scenes are joined with a newline. split_vo.py then cuts the track back into
scenes by aligning the known script against the audio, so no scene text is ever
spoken by a different call and the delivery cannot drift between scenes.

    GEMINI_API_KEY=... python3 gen_vo_bulk.py --job jobs/onecoin.json \
        --out /downloads/work/vo_onecoin_bulk --dry-run
    ... then without --dry-run, then:
    python3 split_vo.py --job jobs/onecoin.json --audio <out>/narration.wav \
        --outdir /downloads/work/vo_onecoin
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_vo import synth, dur

STYLE = ("اقرأ النص التالي بصوت راوٍ وثائقي مصري، هادي وواثق، بإيقاع طبيعي، "
         "مع وقفة قصيرة قبل المفاجآت، ومن غير أي مبالغة.")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--voice", default="Achird")
    ap.add_argument("--style", default=STYLE)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    job = json.load(open(a.job, encoding="utf-8"))
    narration = "\n".join(s["text"].strip() for s in job["scenes"])
    print(f"scenes {len(job['scenes'])}  narration {len(narration)} chars  (limit 4096)")
    if len(narration) > 4096:
        sys.exit("narration is over 4096 characters: split the video into two calls")
    os.makedirs(a.out, exist_ok=True)
    out = os.path.join(a.out, "narration.wav")
    if a.dry_run:
        open(os.path.join(a.out, "narration.txt"), "w", encoding="utf-8").write(narration)
        print("dry run: wrote narration.txt, nothing sent")
        return
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("GEMINI_API_KEY missing (it lives in /downloads/secrets/video-bot.env)")
    d = synth(narration, key, a.voice, a.style, out)
    print(f"narration.wav {d:.1f}s -> {out}")
    if d < 10:
        sys.exit("narration came back too short, treat as a failure")

if __name__ == "__main__":
    main()
