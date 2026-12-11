#!/usr/bin/env python3
"""Narration stage using Gemini TTS (voice Achird) directly over the API.
Identical voice, model and style prefix on every call so delivery cannot drift
between scenes. Writes segNN.wav + timings.json for render_job.py."""
import argparse, base64, json, os, subprocess, sys, time, urllib.request

MODEL = "gemini-2.5-flash-preview-tts"

def dur(p):
    return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                                 "-of","default=nw=1:nk=1",p], capture_output=True, text=True).stdout.strip() or 0)

def synth(text, key, voice, style, out):
    full = f"{style}\n\n{text}" if style else text
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={key}"
    body = {"contents":[{"parts":[{"text":full}]}],
            "generationConfig":{"responseModalities":["AUDIO"],
              "speechConfig":{"voiceConfig":{"prebuiltVoiceConfig":{"voiceName":voice}}}}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"content-type":"application/json"})
    r = urllib.request.urlopen(req, timeout=180)
    j = json.loads(r.read())
    part = j["candidates"][0]["content"]["parts"][0]["inlineData"]
    raw = base64.b64decode(part["data"])
    pcm = "/tmp/tts.pcm"
    open(pcm, "wb").write(raw)
    rate = 24000
    m = part.get("mimeType","")
    if "rate=" in m:
        try: rate = int(m.split("rate=")[1].split(";")[0])
        except Exception: pass
    subprocess.run(["ffmpeg","-y","-loglevel","error","-f","s16le","-ar",str(rate),"-ac","1",
                    "-i",pcm,out], check=True)
    return dur(out)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True); ap.add_argument("--outdir", required=True)
    ap.add_argument("--voice", default="Achird")
    ap.add_argument("--style", default="")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    key = os.environ.get("GEMINI_API_KEY","").strip()
    if not key: sys.exit("GEMINI_API_KEY missing")
    job = json.load(open(a.job, encoding="utf-8"))
    os.makedirs(a.outdir, exist_ok=True)
    segs, t = [], 0.0
    for s in job["scenes"]:
        p = os.path.join(a.outdir, f"seg{s['i']:02d}.wav")
        ok = a.reuse and os.path.exists(p) and dur(p) > 0.4
        if not ok:
            for attempt in range(4):
                try:
                    d = synth(s["text"], key, a.voice, a.style, p)
                    if d > 0.5: ok = True; break
                except Exception as e:
                    print(f"  seg{s['i']:02d} attempt {attempt}: {type(e).__name__} {str(e)[:120]}", file=sys.stderr)
                    time.sleep(4 + 3*attempt)
        d = dur(p) if ok else 0.0
        print(f"seg{s['i']:02d} {d:.2f}s {'ok' if ok else 'FAILED'}")
        if not ok: sys.exit(f"scene {s['i']} failed")
        segs.append({"i": s["i"], "file": p, "dur": round(d,3), "text": s["text"],
                     "card": s.get("card"), "query": s.get("query")})
        t += d
        time.sleep(1.5)
    json.dump({"total": round(t,3), "segments": segs},
              open(os.path.join(a.outdir,"timings.json"),"w"), ensure_ascii=False, indent=1)
    print("TOTAL", round(t,1), "s over", len(segs), "scenes")

if __name__ == "__main__":
    main()
