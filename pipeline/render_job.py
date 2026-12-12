#!/usr/bin/env python3
"""Render stage for the bot: word-by-word Arabic subtitles synced from the audio,
a fast-cut hook, per-scene B-roll, 720p h264/aac."""
import argparse, json, os, subprocess, sys, difflib, re

from luma import mean_luma, lift_filter
from check_audio import assert_audible

W, H, FPS, GAP = 1920, 1080, 30, 0.25
FONT = "Noto Sans Arabic"
HOOK_SHOTS = 5

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("ffmpeg failed: " + " ".join(cmd)[:300] + "\n" + r.stderr[-1200:])

def dur(p):
    return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",p],
                                capture_output=True,text=True).stdout.strip() or 0)

def ass_time(t):
    return f"{int(t//3600)}:{int((t%3600)//60):02d}:{t%60:05.2f}"

def norm(w):
    w = re.sub(r'[\u064B-\u0652\u0670\u0640]', '', w)
    w = w.replace('أ','ا').replace('إ','ا').replace('آ','ا').replace('ى','ي').replace('ة','ه')
    return re.sub(r'[^\w\u0600-\u06FF]', '', w)

def word_times(seg, audio, t0):
    """Word-level timings. Whisper when present; proportional is a labelled fallback."""
    words = [w for w in seg["text"].split() if w.strip()]
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        n = max(len(words), 1); step = seg["dur"]/n
        print("  WARNING: no whisper, word timings are proportional (approximate)")
        return [{"w": w, "s": round(t0+i*step,3), "e": round(t0+(i+1)*step,3)} for i, w in enumerate(words)], "proportional"
    m = _model()
    asr, _ = m.transcribe(audio, language="ar", word_timestamps=True, vad_filter=False, beam_size=5)
    aw = [{"w": x.word.strip(), "s": x.start, "e": x.end} for s in asr for x in (s.words or [])]
    # fuzzy alignment: an exact-match aligner gives zero-length times to every word the
    # recogniser spells differently, which makes subtitles flash or stall for seconds.
    from align import word_times as _wt
    ws, matched = _wt(words, aw, t0, seg["dur"])
    print(f"  seg{seg['i']:02d} aligned {matched}/{len(words)} words", end="")
    return ws, "whisper-fuzzy"
    A = [norm(x.word) for x in aw]; B = [norm(w) for w in words]
    sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
    times = [None]*len(B)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            times[blk.b+k] = {"s": round(t0+aw[blk.a+k].start,3), "e": round(t0+aw[blk.a+k].end,3)}
    known = [k for k,v in enumerate(times) if v]
    for k in range(len(times)):
        if times[k]: continue
        prev = max([j for j in known if j < k], default=None)
        nxt = min([j for j in known if j > k], default=None)
        if prev is not None and nxt is not None:
            p, n = times[prev], times[nxt]; frac = (k-prev)/(nxt-prev)
            st = p["e"] + (n["s"]-p["e"])*frac; times[k] = {"s": round(st,3), "e": round(st,3)}
        elif prev is not None: times[k] = {"s": times[prev]["e"], "e": times[prev]["e"]}
        else: times[k] = {"s": t0, "e": t0}
    for k in range(len(times)):
        if k+1 < len(times): times[k]["e"] = max(times[k]["s"]+0.10, times[k+1]["s"])
        else:
            ae = times[k].get("e", 0)
            times[k]["e"] = max(times[k]["s"]+0.30, min(ae if ae > times[k]["s"]+0.2 else times[k]["s"]+0.5, t0+seg["dur"]))
    return [{"w": words[k], **times[k]} for k in range(len(words))], "whisper"

_model_cache = {}
def _model():
    if "m" not in _model_cache:
        from faster_whisper import WhisperModel
        _model_cache["m"] = WhisperModel("small", device="cpu", compute_type="int8")
    return _model_cache["m"]

def chunk_words(words, max_words=3, min_words=2):
    """Group words into 2-3 word chunks, breaking at punctuation, so each line is a
    short phrase shown while it is spoken (Khaled's spec, Dec 6)."""
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        txt = w["w"]
        punct = any(c in txt for c in ".؟!:،")
        if punct or len(cur) >= max_words:
            chunks.append(cur); cur = []
    if cur:
        if len(cur) == 1 and chunks and len(chunks[-1]) < max_words: chunks[-1].append(cur[0])
        else: chunks.append(cur)
    out = []
    for c in chunks:
        out.append({"w": " ".join(x["w"] for x in c), "s": c[0]["s"], "e": max(c[-1]["e"], c[0]["s"]+0.35)})
    for k in range(len(out)-1):
        out[k]["e"] = max(out[k]["s"]+0.30, min(out[k]["e"], out[k+1]["s"]))
    return out

def build_ass(path, segs, cards, title, total):
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,{FONT},62,&H00FFFFFF,&H00FFFFFF,&H00121212,&H90000000,-1,0,0,0,100,100,0,0,1,3.2,1.6,2,80,80,84,1
Style: Card,{FONT},46,&H0000E5FF,&H0000E5FF,&H00000000,&HC8000000,-1,0,0,0,100,100,0,0,3,6,0,7,72,72,64,1
Style: Brand,{FONT},32,&H00D0D0D0,&H00D0D0D0,&H00000000,&H60000000,0,0,0,0,100,100,0,0,1,1,0,9,54,54,34,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [f"Dialogue: 0,{ass_time(0)},{ass_time(total)},Brand,,0,0,0,,{title}"]
    for s in segs:
        if s.get("card"):
            ev.append(f"Dialogue: 1,{ass_time(s['start'])},{ass_time(s['start']+s['dur'])},Card,,0,0,0,,{s['card']}")
        for c in chunk_words(s["words"]):
            ev.append(f"Dialogue: 2,{ass_time(c['s'])},{ass_time(c['e'])},Word,,0,0,0,,{c['w']}")
    open(path, "w", encoding="utf-8").write(head + "\n".join(ev) + "\n")

GRADE = ("eq=contrast=1.07:saturation=1.05:brightness=-0.02,vignette=angle=PI/5,"
         f"fps={FPS},format=yuv420p")

_norm_cache = {}
def norm_src(src, work):
    """4K stock decodes slowly; normalise each source to 1080p once and reuse it."""
    if src in _norm_cache: return _norm_cache[src]
    base = os.path.join(work, "norm")
    os.makedirs(base, exist_ok=True)
    out = os.path.join(base, os.path.splitext(os.path.basename(src))[0] + "_1080.mp4")
    if not (os.path.exists(out) and os.path.getsize(out) > 50000):
        # Render-level luma pass: a night clip with no mid-tones reads as a smudge
        # at phone size, so measure it once here and lift it for every shot that
        # uses this source. Cards and stills never come through this path.
        y = mean_luma(src)
        lift = lift_filter(y)
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}"
        if lift:
            vf += "," + lift
            print(f"    luma lift {os.path.basename(src)} meanY={y:.1f} {lift}")
        run(["ffmpeg","-y","-loglevel","error","-i",src,"-vf",vf,
             "-an","-c:v","libx264","-preset","ultrafast","-crf","20","-maxrate","12M","-bufsize","24M",out])
    _norm_cache[src] = out
    return out

def shot(src, d, out, motion, off=0.0):
    """One shot with real camera motion: pans crop across an over-scaled frame,
    push/pull use zoompan. off shifts the source so two shots never show the same
    moment of the same clip."""
    d = max(0.4, d)
    src = norm_src(src, os.path.dirname(out))
    pad = 1.16
    sw, sh = int(W*pad), int(H*pad)
    # zoompan made a push/pull cost ~10x a pan, and it is what blew the 45-minute
    # runner limit, so every move is now an animated crop: four directions plus
    # two diagonals, all cheap.
    if motion == "left":     x, y = f"(in_w-{W})*(1-t/{d:.3f})", f"(in_h-{H})/2"
    elif motion == "right":  x, y = f"(in_w-{W})*(t/{d:.3f})", f"(in_h-{H})/2"
    elif motion == "up":     x, y = f"(in_w-{W})/2", f"(in_h-{H})*(1-t/{d:.3f})"
    elif motion == "push":   x, y = f"(in_w-{W})*(t/{d:.3f})", f"(in_h-{H})*(t/{d:.3f})"
    elif motion == "pull":   x, y = f"(in_w-{W})*(1-t/{d:.3f})", f"(in_h-{H})*(1-t/{d:.3f})"
    else:                    x, y = f"(in_w-{W})/2", f"(in_h-{H})*(t/{d:.3f})"
    vf = (f"scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
          f"crop={W}:{H}:x='{x}':y='{y}',{GRADE}")
    run(["ffmpeg","-y","-loglevel","error","-stream_loop","-1","-ss",f"{off:.2f}","-t",f"{d:.3f}","-i",src,
         "-an","-vf",vf,"-c:v","libx264","-preset","ultrafast","-crf","19","-maxrate","14M","-bufsize","28M",out])

MOTIONS = ["left", "push", "right", "up", "pull", "down"]

def xfade(a, b, out, fade=0.22):
    da = dur(a)
    off = max(0.1, da - fade)
    run(["ffmpeg","-y","-loglevel","error","-i",a,"-i",b,"-filter_complex",
         f"[0:v][1:v]xfade=transition=fade:duration={fade}:offset={off:.3f}[v]",
         "-map","[v]","-c:v","libx264","-preset","ultrafast","-crf","19","-maxrate","14M","-bufsize","28M",out])

def assemble_shots(parts, out, crossfade_plan):
    cur = parts[0]
    for k, nxt in enumerate(parts[1:], start=1):
        tmp = out + f".p{k}.mp4"
        if crossfade_plan[k-1]:
            xfade(cur, nxt, tmp)
        else:
            lf = out + f".l{k}.txt"
            open(lf,"w").write("file '" + cur + "'\nfile '" + nxt + "'\n")
            run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",lf,
                 "-c:v","libx264","-preset","ultrafast","-crf","19","-maxrate","14M","-bufsize","28M","-an",tmp])
        cur = tmp
    run(["ffmpeg","-y","-loglevel","error","-i",cur,"-c:v","libx264","-preset","ultrafast","-crf","19","-maxrate","14M","-bufsize","28M","-an",out])

def scene_shots(seg, clips, work, n, d):
    """Split a scene into 2-3 shots of uneven length, cut at word boundaries,
    alternating clips and camera moves."""
    words = seg.get("words") or []
    idx = seg["i"]
    want = 1 if d < 5.0 else (2 if d < 12.5 else 3)
    want = max(1, min(want, max(1, len(words) - 1)))
    edge = max(1.6, 0.18 * d)
    cuts = [w["s"] - seg["start"] for w in words if edge < w["s"] - seg["start"] < d - edge]
    picks = []
    for k in range(1, want):
        target = d * k / want + (((idx * 7 + k * 13) % 5) - 2) * 0.22
        picks.append(min(cuts, key=lambda c: abs(c - target)) if cuts else target)
    bounds = [0.0] + sorted(picks) + [d]
    primary = clips.get(f"s{idx:02d}.mp4")
    secondary = clips.get(f"s{idx:02d}b.mp4")
    parts, plan = [], []
    for j in range(len(bounds) - 1):
        dur_j = bounds[j+1] - bounds[j]
        src = secondary if (secondary and j % 2 == 1) else primary
        motion = MOTIONS[(idx + j * 3) % len(MOTIONS)]
        off = 1.0 + ((idx * 3 + j * 5) % 6) * 1.1
        p = os.path.join(work, f"v{idx:02d}_{j}.mp4")
        print(f"  shot scene {idx} #{j} src={os.path.basename(src) if src else 'NONE'} d={dur_j:.2f} motion={motion} off={off}")
        shot(src, dur_j, p, motion, off)
        parts.append(p)
        if j: plan.append(((idx + j) % 3 == 0))
    out = os.path.join(work, f"v{idx:02d}.mp4")
    if len(parts) == 1:
        run(["ffmpeg","-y","-loglevel","error","-i",parts[0],"-c","copy",out])
    else:
        assemble_shots(parts, out, plan)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True); ap.add_argument("--vo", required=True)
    ap.add_argument("--clips", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--work", default="/tmp/build"); ap.add_argument("--no-hook", action="store_true")
    ap.add_argument("--stage", default="all", choices=["all","picture","final"])
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8"))
    tim = json.load(open(os.path.join(a.vo, "timings.json"), encoding="utf-8"))
    os.makedirs(a.work, exist_ok=True)
    cache = os.path.join(a.work, "words.json")
    t = 0.0; how = "cache"
    if os.path.exists(cache) and not a.no_cache:
        tim = json.load(open(cache, encoding="utf-8")); total = tim["total"]
        print("loaded word timings from cache, total", total)
    else:
        for s in tim["segments"]:
            s["start"] = round(t, 3)
            s["words"], how = word_times(s, s["file"], t)
            t += s["dur"] + GAP
        total = round(t, 3)
        json.dump({"total": total, "segments": tim["segments"]}, open(cache, "w"), ensure_ascii=False, indent=1)
        print("word timings:", how, "total", total)
    if a.stage == "final":
        pass
    # picture: hook = several clips over the first scene, then one clip per scene
    files = []
    clips = {s["i"]: os.path.join(a.clips, f"s{s['i']:02d}.mp4") for s in tim["segments"]}
    pending = []
    segs = tim["segments"] if a.stage != "final" else []
    for n, s in enumerate(segs):
        out = os.path.join(a.work, f"v{s['i']:02d}.mp4"); d = s["dur"] + GAP
        if os.path.exists(out) and os.path.getsize(out) > 50000:
            have = dur(out)
            if abs(have - d) <= 0.35:
                files.append(out); continue
            print(f"  scene {s['i']} was {have:.1f}s, expected {d:.1f}s -> re-rendering")
        pending.append((n, s, out, d))
    # scenes render in parallel: the runner has more than one core and one ffmpeg
    # per core is what keeps a 12-scene picture under the job timeout.
    import concurrent.futures as _cf
    workers = int(os.environ.get("RENDER_WORKERS", "2"))

    def _one(item):
        n, s, out, d = item
        if n == 0 and not a.no_hook:
            shots = [clips[k] for k in sorted(clips)[:HOOK_SHOTS]]
            weights = [1.25, 0.85, 1.1, 0.8, 1.0][:len(shots)]
            tot = sum(weights); parts = []
            for j, src in enumerate(shots):
                p = os.path.join(a.work, f"h{j}.mp4")
                shot(src, d*weights[j]/tot, p, MOTIONS[j % len(MOTIONS)], 1.0 + j*1.3); parts.append(p)
            open(os.path.join(a.work,"hl.txt"),"w").write("".join(f"file '{p}'\n" for p in parts))
            run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",os.path.join(a.work,"hl.txt"),
                 "-c:v","libx264","-preset","ultrafast","-crf","19","-maxrate","14M","-bufsize","28M","-an",out])
        else:
            i = s["i"]
            srcs = {f"s{i:02d}.mp4": clips[i]}
            alt = os.path.join(a.clips, f"s{i:02d}b.mp4")
            if os.path.exists(alt): srcs[f"s{i:02d}b.mp4"] = alt
            scene_shots(s, srcs, a.work, n, d)
        return out

    if pending:
        first = [p for p in pending if p[0] == 0]
        rest = [p for p in pending if p[0] != 0]
        for item in first: _one(item)
        if rest:
            with _cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
                for _ in ex.map(_one, rest): pass
        done = {p[2] for p in pending}
        files = [os.path.join(a.work, f"v{s['i']:02d}.mp4") for s in segs
                 if os.path.join(a.work, f"v{s['i']:02d}.mp4") in done] + files
        order = {os.path.join(a.work, f"v{s['i']:02d}.mp4"): n for n, s in enumerate(segs)}
        files.sort(key=lambda f: order.get(f, 0))
    if a.stage != "final":
        names = [os.path.basename(f) for f in files]
        if len(set(names)) != len(names):
            raise SystemExit(f"duplicate scene outputs, refusing to assemble: {names}")
        print("picture: assembling", len(files), "scene files", names[:4], "...")
        open(os.path.join(a.work,"vl.txt"),"w").write("".join(f"file '{p}'\n" for p in files))
        run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",os.path.join(a.work,"vl.txt"),
             "-c:v","libx264","-preset","ultrafast","-crf","19","-maxrate","14M","-bufsize","28M","-an",os.path.join(a.work,"video.mp4")])
    if a.stage == "picture":
        print("picture done"); return
    sil = os.path.join(a.work,"sil.wav")
    subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i","anullsrc=r=24000:cl=mono","-t",str(GAP),sil],check=True)
    al = []
    for s in tim["segments"]: al += [s["file"], sil]
    open(os.path.join(a.work,"al.txt"),"w").write("".join(f"file '{p}'\n" for p in al))
    run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",os.path.join(a.work,"al.txt"),
         "-af","loudnorm=I=-16:TP=-1.5:LRA=11","-ar","48000","-c:a","aac","-b:a","192k",os.path.join(a.work,"audio.m4a")])
    ass = os.path.join(a.work,"subs.ass"); build_ass(ass, tim["segments"], None, job["title"], total)
    run(["ffmpeg","-y","-loglevel","error","-i",os.path.join(a.work,"video.mp4"),"-i",os.path.join(a.work,"audio.m4a"),
         "-filter_complex",f"[0:v]ass={ass},fade=t=in:st=0:d=0.5[v]","-map","[v]","-map","1:a",
         "-c:v","libx264","-preset","medium","-crf","21","-c:a","aac","-b:a","160k",
         "-movflags","+faststart","-shortest",a.out])
    # A master with no narration is the worst thing this pipeline can produce, and
    # it happened twice: refuse to finish rather than hand over a silent video.
    assert_audible(a.out)
    print("rendered", a.out, os.path.getsize(a.out)//1024, "KB", round(total,1), "s")

if __name__ == "__main__":
    main()
