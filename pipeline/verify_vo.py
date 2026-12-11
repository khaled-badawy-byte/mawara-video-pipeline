#!/usr/bin/env python3
"""Guard against the wrong audio landing under the wrong script.

Transcribes every narration segment and compares it to that scene's written text.
Fails loudly if any scene's audio does not match its own script, which is the one
check that picture length and subtitle text cannot make.
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from faster_whisper import WhisperModel
from align import align

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True); ap.add_argument("--vo", required=True)
    ap.add_argument("--min-match", type=float, default=0.55)
    ap.add_argument("--model", default="small")
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8"))
    tim = json.load(open(f"{a.vo}/timings.json", encoding="utf-8"))
    m = WhisperModel(a.model, device="cpu", compute_type="int8")
    worst, bad = 1.0, []
    for s in tim["segments"]:
        segs, _ = m.transcribe(s["file"], language="ar", word_timestamps=True, vad_filter=False, beam_size=5)
        asr = [{"w": w.word.strip(), "s": w.start, "e": w.end} for x in segs for w in (x.words or [])]
        words = [w for w in s["text"].split() if w.strip()]
        pairs = align(words, asr)
        matched = sum(1 for _, sim in pairs if sim >= 0.62)
        ratio = matched / max(1, len(words))
        worst = min(worst, ratio)
        print(f"seg{s['i']:02d} {'OK      ' if ratio >= a.min_match else 'MISMATCH'} {matched}/{len(words)} ({ratio:.0%})", flush=True)
        if ratio < a.min_match:
            bad.append(s["i"])
            print("   script:", " ".join(words)[:110])
            print("   audio :", " ".join(w["w"] for w in asr)[:110])
    if bad:
        sys.exit(f"AUDIO DOES NOT MATCH SCRIPT in scenes {bad}")
    print(f"all scenes match their script (worst {worst:.0%})")

if __name__ == "__main__":
    main()
