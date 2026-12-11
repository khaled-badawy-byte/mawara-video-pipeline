#!/usr/bin/env python3
"""Gate the FINISHED mp4, not just the WAV folder: cut each scene's window out of the
video's own audio track, transcribe it, and compare it to that scene's script."""
import argparse, json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from faster_whisper import WhisperModel
from align import align

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True); ap.add_argument("--job", required=True)
    ap.add_argument("--build", required=True); ap.add_argument("--min-match", type=float, default=0.55)
    ap.add_argument("--model", default="small")
    a = ap.parse_args()
    tim = json.load(open(os.path.join(a.build, "words.json"), encoding="utf-8"))
    job = json.load(open(a.job, encoding="utf-8"))
    texts = {s["i"]: s["text"] for s in job["scenes"]}
    m = WhisperModel(a.model, device="cpu", compute_type="int8")
    tmp = "/tmp/finalcheck"; os.makedirs(tmp, exist_ok=True)
    worst, bad = 1.0, []
    for s in tim["segments"]:
        w = os.path.join(tmp, f"s{s['i']:02d}.wav")
        subprocess.run(["ffmpeg","-y","-loglevel","error","-ss",f"{s['start']:.3f}",
                        "-t",f"{s['dur']:.3f}","-i",a.video,"-vn","-ac","1","-ar","16000",w],check=True)
        segs, _ = m.transcribe(w, language="ar", word_timestamps=True, vad_filter=False, beam_size=5)
        asr = [{"w": x.word.strip(), "s": x.start, "e": x.end} for z in segs for x in (z.words or [])]
        words = [x for x in texts[s["i"]].split() if x.strip()]
        pairs = align(words, asr)
        matched = sum(1 for _, sim in pairs if sim >= 0.62)
        ratio = matched / max(1, len(words))
        worst = min(worst, ratio)
        ok = ratio >= a.min_match
        print(f"seg{s['i']:02d} {'OK      ' if ok else 'MISMATCH'} {matched}/{len(words)} ({ratio:.0%})", flush=True)
        if not ok:
            bad.append(s["i"])
            print("   script:", " ".join(words)[:110])
            print("   audio :", " ".join(x["w"] for x in asr)[:110])
    if bad:
        sys.exit(f"FINISHED VIDEO AUDIO DOES NOT MATCH SCRIPT in scenes {bad}")
    print(f"finished video: all scenes match their script (worst {worst:.0%})")

if __name__ == "__main__":
    main()
