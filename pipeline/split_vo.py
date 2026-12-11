#!/usr/bin/env python3
"""Split one long narration track into per-scene audio using the known script.

The narration is generated in a single TTS call (one request for a whole video),
then aligned word by word against the written script, and cut at scene
boundaries derived from the audio itself. No proportional guessing: a scene
starts where its first word is actually spoken and ends where the next scene's
first word begins.
"""
import argparse, difflib, json, os, re, subprocess, sys

def dur(p):
    return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                                 "-of","default=nw=1:nk=1",p], capture_output=True, text=True).stdout.strip() or 0)

def norm(w):
    w = re.sub(r'[\u064B-\u0652\u0670\u0640]', '', w)
    w = w.replace('أ','ا').replace('إ','ا').replace('آ','ا').replace('ى','ي').replace('ة','ه')
    return re.sub(r'[^\w\u0600-\u06FF]', '', w)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True); ap.add_argument("--audio", required=True)
    ap.add_argument("--outdir", required=True); ap.add_argument("--model", default="small")
    ap.add_argument("--pad-head", type=float, default=0.0,
                    help="seconds of lead-in to keep in front of scene 1")
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8"))
    os.makedirs(a.outdir, exist_ok=True)
    total = dur(a.audio)

    script_words, scene_of = [], []
    for s in job["scenes"]:
        for w in s["text"].split():
            if w.strip():
                script_words.append(w); scene_of.append(s["i"])

    from faster_whisper import WhisperModel
    m = WhisperModel(a.model, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(a.audio, language="ar", word_timestamps=True, vad_filter=False, beam_size=5)
    asr = [w for s in segs for w in (s.words or [])]
    if not asr: sys.exit("no speech found in the narration track")

    A = [norm(w.word) for w in asr]; B = [norm(w) for w in script_words]
    sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
    times = [None] * len(B)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            times[blk.b + k] = (asr[blk.a + k].start, asr[blk.a + k].end)
    matched = sum(1 for t in times if t)
    known = [k for k, t in enumerate(times) if t]
    if not known: sys.exit("alignment failed: no word matched")
    for k in range(len(times)):
        if times[k]: continue
        prev = max([j for j in known if j < k], default=None)
        nxt = min([j for j in known if j > k], default=None)
        if prev is not None and nxt is not None:
            p, n = times[prev], times[nxt]; frac = (k - prev) / (nxt - prev)
            st = p[1] + (n[0] - p[1]) * frac
            times[k] = (st, st)
        elif prev is not None: times[k] = (times[prev][1], times[prev][1])
        else: times[k] = (0.0, 0.0)

    starts = {}
    for i, s in enumerate(job["scenes"]):
        idx = next(k for k in range(len(scene_of)) if scene_of[k] == s["i"])
        starts[s["i"]] = max(0.0, times[idx][0] - a.pad_head)
    order = [s["i"] for s in job["scenes"]]
    cuts = []
    for n, i in enumerate(order):
        st = starts[i]
        en = starts[order[n + 1]] if n + 1 < len(order) else total
        cuts.append((i, round(st, 3), round(en - st, 3)))

    out = []
    for i, st, d in cuts:
        p = os.path.join(a.outdir, f"seg{i:02d}.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{st:.3f}", "-t", f"{d:.3f}",
                        "-i", a.audio, "-ar", "24000", "-ac", "1", p], check=True)
        real = dur(p)
        sc = next(s for s in job["scenes"] if s["i"] == i)
        out.append({"i": i, "file": p, "dur": round(real, 3), "start": st, "text": sc["text"],
                    "card": sc.get("card"), "query": sc.get("query")})
        print(f"seg{i:02d} start {st:7.2f}s  dur {real:6.2f}s")
    json.dump({"total": round(total, 3), "segments": out, "alignment_matched": matched,
               "alignment_total": len(B)},
              open(os.path.join(a.outdir, "timings.json"), "w"), ensure_ascii=False, indent=1)
    print(f"matched {matched}/{len(B)} script words; audio {total:.1f}s -> {len(out)} scenes")

if __name__ == "__main__":
    main()
