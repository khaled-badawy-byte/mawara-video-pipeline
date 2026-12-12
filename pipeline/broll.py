#!/usr/bin/env python3
"""B-roll stage for the bot. Pexels API when PEXELS_API_KEY is set (best relevance,
free key, no card), otherwise Mixkit scraping (no key, weaker search). Landscape
clips only, brightness floor so a dead black frame never lands in the cut."""
import argparse, json, os, re, shutil, subprocess, sys, time, urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SYN = {"plane":"airplane","planes":"airplane","aircraft":"airplane","sea":"ocean","water":"ocean",
       "waves":"ocean","car":"car","road":"road","forest":"forest","snow":"snow","city":"city",
       "night":"night","stars":"stars","sky":"sky","hands":"hands","man":"man","pilot":"pilot",
       "radio":"radio","metal":"metal","rocks":"rocks","tower":"tower","rain":"rain","fog":"fog"}

def probe(p):
    o = subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
                        "stream=width,height:format=duration","-of","json",p], capture_output=True, text=True).stdout
    try:
        j = json.loads(o); s = j["streams"][0]
        return int(s["width"]), int(s["height"]), float(j["format"]["duration"])
    except Exception:
        return 0, 0, 0.0

def mean_luma(p):
    raw = subprocess.run(["ffmpeg","-v","error","-ss","2","-i",p,"-frames:v","1","-vf","scale=64:36",
                          "-f","rawvideo","-pix_fmt","gray","-"], capture_output=True).stdout
    return sum(raw)/len(raw) if raw else 0.0

def fetch(url, dest, headers=None):
    h = {"User-Agent": UA}; h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=90) as r, open(dest, "wb") as f:
        f.write(r.read())

def pexels(query, key, limit=6):
    import requests
    r = requests.get("https://api.pexels.com/videos/search",
                     params={"query":query,"orientation":"landscape","per_page":limit,"size":"medium"},
                     headers={"Authorization": key}, timeout=40)
    r.raise_for_status()
    out = []
    for v in r.json().get("videos", []):
        files = sorted([f for f in v["video_files"] if f.get("width") and f["width"] >= f.get("height",1)],
                       key=lambda f: -min(f.get("width",0), 1920))
        if files:
            out.append({"id": str(v["id"]), "url": files[0]["link"], "title": (v.get("url") or "")})
    return out

def mixkit(query, limit=6):
    out, seen = [], set()
    words = [w for w in re.split(r"\W+", query.lower()) if w]
    slugs = [SYN.get(w, w) for w in words] + ["-".join(SYN.get(w,w) for w in words[i:i+2]) for i in range(len(words)-1)]
    for slug in slugs:
        try:
            page = urllib.request.urlopen(urllib.request.Request(
                f"https://mixkit.co/free-stock-video/{slug}/", headers={"User-Agent": UA}), timeout=25).read().decode("utf-8","ignore")
        except Exception:
            time.sleep(2); continue
        for m in re.finditer(r'\{"@type":"VideoObject".*?"contentUrl":"(https://assets\.mixkit\.co/videos/(\d+)/\2-1080\.mp4)"', page):
            vid = m.group(2)
            if vid in seen: continue
            seen.add(vid)
            out.append({"id": vid, "url": m.group(1), "title": slug})
            if len(out) >= limit: return out
        time.sleep(2)
    return out

SHELF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shelf", "index.json")
SHELF_URL = "https://github.com/khaled-badawy-byte/mawara-video-pipeline/releases/download/shelf-v2/shelf.tgz"

def ensure_shelf():
    """The curated shelf is published as a release asset so the repo stays small."""
    root = os.path.dirname(os.path.abspath(SHELF))
    if os.path.exists(SHELF): return True
    try:
        import tarfile, io
        os.makedirs(root, exist_ok=True)
        req = urllib.request.Request(SHELF_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=300) as r:
            blob = r.read()
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
            tf.extractall(root)
        print("shelf downloaded", len(os.listdir(os.path.join(root, "clips"))), "clips")
        return os.path.exists(SHELF)
    except Exception as e:
        print("shelf unavailable", e, file=sys.stderr)
        return False

def shelf_pick(query, used, min_luma, text=""):
    """Pick from the curated shelf by scoring every clip against the spoken line.

    The old version only compared the search query to the tags, which is how a
    line about a crypto queen got ocean waves: the query was generic and nothing
    looked at the words. match.score_clip weighs the sentence's ideas, so the
    pick follows what is actually being said.
    """
    path = os.path.abspath(SHELF)
    if not os.path.exists(path) and not ensure_shelf(): return None, None
    try: idx = json.load(open(path, encoding="utf-8"))
    except Exception: return None, None
    stop = {"night","dark","video","aerial","view","person","shot","footage","close","blurry","abstract"}
    qw = [w for w in re.split(r"\W+", (query or "").lower()) if len(w) > 3 and w not in stop]
    try:
        from match import concepts_for, score_clip
    except Exception:
        concepts_for, score_clip = (lambda t: {}), (lambda c, w, q: (0.0, []))
    wanted = concepts_for(text or query or "")
    scored = []
    for c in idx.get("clips", []):
        if c["id"] in used: continue
        f = os.path.join(os.path.dirname(path), c["file"])
        if not os.path.exists(f): continue
        sc, hit = score_clip(c, wanted, qw)
        if sc >= 1.2:
            scored.append((sc, hit, c, f))
    scored.sort(key=lambda x: -x[0])
    for sc, hit, c, f in scored[:4]:
        if mean_luma(f) >= min_luma:
            print(f"    shelf score {sc:.1f} {c.get('title','')[:40]} matched={','.join(hit[:3])}")
            return c, f
    return None, None

def variants(q):
    words = [w for w in re.split(r"\W+", (q or "").lower()) if w]
    out = [q]
    if len(words) > 2: out.append(" ".join(words[:2]))
    if words: out.append(words[0])
    return out

def retry_query(text, query):
    """A second query for a scene whose best clip scored low.

    Built from the sentence's own ideas rather than from the stock query the
    writer guessed, so the retry asks for what the line actually says.
    """
    try:
        from match import concepts_for
        tags = sorted(concepts_for(text or "").items(), key=lambda kv: -kv[1])
        q = " ".join(t for t, _ in tags[:3])
        if q:
            return q
    except Exception:
        pass
    words = [w for w in re.split(r"\W+", (query or "").lower()) if len(w) > 2]
    return " ".join(words[1:]) or (query or "")

def pick(cands, used, query, min_luma, relax=False):
    best, best_score, chosen = None, -1.0, None
    qw = [x for x in re.split(r"\W+", (query or "").lower()) if len(x) > 2]
    tried = 0
    for c in cands:
        if c["id"] in used: continue
        if tried >= 2: break
        tried += 1
        tmp = f"/tmp/cand_{c['id']}.mp4"
        try: fetch(c["url"], tmp)
        except Exception: continue
        w, h, d = probe(tmp); luma = mean_luma(tmp)
        ok = (d >= 3 and w > 0) if relax else (w > h and d >= 4 and luma >= min_luma)
        if not ok:
            try: os.remove(tmp)
            except Exception: pass
            continue
        sc = (2.0 if w >= 1920 else 0.0) + (2.0 if d >= 8 else 0.0) + (1.0 if 40 <= luma <= 200 else 0.0)
        hits = sum(1 for x in qw if x in (c.get("title") or "").lower())
        sc += 4.0 * hits / max(1, len(qw))
        if qw and hits == 0: sc -= 1.5
        if sc > best_score:
            if best:
                try: os.remove(best)
                except Exception: pass
            best_score, best, chosen = sc, tmp, c
        else:
            try: os.remove(tmp)
            except Exception: pass
    return chosen, best, best_score

def gather(query, key):
    cands = []
    if key:
        try: cands = pexels(query, key)
        except Exception as e: print("pexels failed", e, file=sys.stderr)
    if not cands: cands = mixkit(query)
    if len(cands) < 4:
        for v in variants(query)[1:]:
            if len(cands) >= 6: break
            try: cands += [c for c in mixkit(v) if c["id"] not in {x["id"] for x in cands}]
            except Exception as e: print("mixkit variant failed", v, e, file=sys.stderr)
    return cands

def period_stage(job, outdir):
    """Stills and designed cards first, for a story that has a library.

    A period story's pictures are the real record plus designed cards for the
    facts; stock is the last resort, not the first. The library lives in
    library/<story>/ with anchors.json and cards.json beside the images.
    """
    story = job.get("story")
    if not story:
        return 0
    lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "library", story)
    anchors = os.path.join(lib, "anchors.json")
    cards = os.path.join(lib, "cards.json")
    if not os.path.exists(anchors):
        print(f"story {story}: no library anchors, falling back to stock")
        return 0
    made = 0
    stills_dir = os.path.join(outdir, "_stills")
    os.makedirs(stills_dir, exist_ok=True)
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "stills.py"),
                    "--job", job["_path"], "--outdir", stills_dir, "--terms", anchors], check=False)
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "stills_to_clips.py"),
                    "--stills", stills_dir, "--outdir", outdir, "--seconds", "9"], check=False)
    made += len([f for f in os.listdir(outdir) if f.endswith(".mp4")])
    if os.path.exists(cards):
        subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "doc_cards.py"),
                        "--spec", cards, "--outdir", outdir, "--job", job["_path"]], check=False)
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True); ap.add_argument("--outdir", required=True)
    ap.add_argument("--min-luma", type=float, default=55.0,
                    help="a darker clip is refused unless it is a card or a still: it reads as a smudge at phone size")
    ap.add_argument("--min-score", type=float, default=5.5,
                    help="a scene whose best clip scores below this gets one retry with a different query")
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8")); os.makedirs(a.outdir, exist_ok=True)
    job["_path"] = a.job
    period_stage(job, a.outdir)
    for sc in job["scenes"]:
        i = sc["i"]
        if os.path.exists(os.path.join(a.outdir, f"s{i:02d}.mp4")):
            _kind = "still" if os.path.exists(os.path.join(a.outdir, f"s{i:02d}b.mp4")) else "card"
            _prov[i] = {"source": _kind}
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    _shelf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shelf", "index.json")
    _shelf, _used, prev_dest = [], set(), None
    _prov = {}   # scene -> where its picture came from, for the contact sheet
    if job.get("story") and os.path.exists(_shelf_path):
        _data = json.load(open(_shelf_path, encoding="utf-8"))
        _shelf = _data.get("clips", _data) if isinstance(_data, dict) else _data
        from broll_period import is_modern as _is_modern
    else:
        _is_modern = lambda c: False
    picks, used = {}, set()
    retried, weak = 0, 0
    for s in job["scenes"]:
        dest = os.path.join(a.outdir, f"s{s['i']:02d}.mp4")
        if os.path.exists(dest):
            print(f"scene {s['i']:02d}: already has its picture from the story library")
            prev_dest = dest
            continue
        if job.get("story"):
            # period mode: live search across the free libraries for the line's
            # own words, several candidates, best one placed - and only if it
            # names the object, is not a woman alone, is not modern, and has not
            # been used. Otherwise hold on the previous shot.
            from objects import objects_for as _objs, clip_carries as _carries
            from sources import gather as _gather, woman_alone as _woman, is_modern as _modern, keys_from_env
            want = _objs(s["text"])
            got = None
            if want:
                cands = _gather(s.get("query", "") or " ".join(want[:2]), keys_from_env())
                ok = [c for c in cands
                      if c["id"] not in _used and not _woman(c) and not _modern(c) and _carries(c, want)]
                if ok:
                    got = ok[0]
                    tmp = os.path.join(a.outdir, f"_dl{s['i']:02d}.mp4")
                    try:
                        urllib.request.urlretrieve(got["url"], tmp)
                        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp,
                                        "-t", "9", "-an", "-c:v", "libx264", "-preset", "veryfast",
                                        "-crf", "22", "-pix_fmt", "yuv420p", dest], check=True)
                        os.remove(tmp)
                        _used.add(got["id"])
                        _prov[s["i"]] = {"source": got["source"], "id": got["id"], "url": got["url"],
                                         "objects": want[:3]}
                        print(f"scene {s['i']:02d}: {got['source']} {got['id']} for {want[:2]}")
                        prev_dest = dest
                        continue
                    except Exception as e:
                        print(f"scene {s['i']:02d}: download failed {e}")
            if prev_dest and os.path.exists(prev_dest):
                shutil.copyfile(prev_dest, dest)
                _prov[s["i"]] = {"source": "hold", "objects": want[:3]}
                print(f"scene {s['i']:02d}: hold on the previous shot (no honest picture for {want[:2]})")
                continue
        destb = os.path.join(a.outdir, f"s{s['i']:02d}b.mp4")
        sc_clip, sc_file = shelf_pick(s["query"], used, a.min_luma, s.get("text", ""))
        if sc_file:
            shutil.copyfile(sc_file, dest); used.add(sc_clip["id"]); picks[s["i"]] = dest
            print(f"scene {s['i']:02d} {s['query']!r} -> shelf {sc_clip['id']} {sc_clip.get('title','')[:40]}")
            chosen, best, score = sc_clip, None, 9.9
        else:
            cands = gather(s["query"], key)
            chosen, best, score = pick(cands, used, s["query"], a.min_luma)
            if best is not None and score < a.min_score:
                retried += 1
                q2 = retry_query(s.get("text", ""), s["query"])
                print(f"scene {s['i']:02d} weak {score:.1f} < {a.min_score}, retrying with {q2!r}")
                cands_r = gather(q2, key)
                chosen_r, best_r, score_r = pick(cands_r, used, q2, a.min_luma)
                if best_r is not None and score_r > score:
                    chosen, best, score = chosen_r, best_r, score_r
                    print(f"scene {s['i']:02d} retry -> {score:.1f}")
                else:
                    print(f"scene {s['i']:02d} retry did not beat {score:.1f}, keeping it")
                if score < a.min_score:
                    weak += 1
        if best is None and not sc_file:
            chosen, best, score = pick(cands, used, s["query"], a.min_luma, relax=True)
        if best:
            os.replace(best, dest); used.add(chosen["id"])
        if sc_file:
            shutil.copyfile(sc_file, destb)
            print(f"scene {s['i']:02d} alt from shelf")
            continue
        alt_q = " ".join([w for w in re.split(r"\W+", (s["query"] or "").lower()) if len(w) > 2][1:]) or (s["query"] or "")
        cands2 = gather(alt_q, key)
        chosen2, best2, score2 = pick(cands2, used, s["query"], a.min_luma)
        if best2 is None:
            chosen2, best2, score2 = pick(cands, used, s["query"], a.min_luma, relax=True)
        if best2:
            os.replace(best2, destb); used.add(chosen2["id"])
        print(f"scene {s['i']:02d} {s['query']!r} -> {chosen['id'] if chosen else 'NONE'} score={score:.1f} | alt {chosen2['id'] if chosen2 else '-'} score={score2:.1f}")
        if chosen: picks[s["i"]] = dest
        elif picks:
            src = next(iter(picks.values()))
            shutil.copyfile(src, dest); picks[s["i"]] = dest
            print(f"scene {s['i']:02d} reused {os.path.basename(src)}")
    json.dump(picks, open(os.path.join(a.outdir, "picks.json"), "w"), indent=1)
    if _prov:
        json.dump(_prov, open(os.path.join(a.outdir, "provenance.json"), "w"),
                  ensure_ascii=False, indent=1)
        print("provenance:", {k: v["source"] for k, v in sorted(_prov.items())})
    # a clip counts if it is on disk: the period stage writes files directly
    missing = [s["i"] for s in job["scenes"]
               if not os.path.exists(os.path.join(a.outdir, f"s{s['i']:02d}.mp4"))]
    print("clips:", len(picks), "missing:", missing)
    print(f"weak matches: {retried} scenes retried, {weak} still under {a.min_score}")
    if missing: sys.exit(1)

if __name__ == "__main__":
    main()
