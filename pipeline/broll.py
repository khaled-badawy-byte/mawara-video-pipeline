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

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True); ap.add_argument("--outdir", required=True)
    ap.add_argument("--min-luma", type=float, default=22.0)
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8")); os.makedirs(a.outdir, exist_ok=True)
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    picks = {}
    used = set()
    for s in job["scenes"]:
        dest = os.path.join(a.outdir, f"s{s['i']:02d}.mp4")
        if os.path.exists(dest) and probe(dest)[0] > 0:
            picks[s["i"]] = dest; continue
        cands = []
        if key:
            try: cands = pexels(s["query"], key)
            except Exception as e: print("pexels failed", e, file=sys.stderr)
        if len(cands) < 4:
            words = [w for w in re.split(r"\W+", (s["query"] or "").lower()) if w]
            for v in [" ".join(words[:2]), (words[0] if words else "")]:
                if not v or v == s["query"]: continue
                if len(cands) >= 4: break
                try: cands += [c for c in mixkit(v) if c["id"] not in {x["id"] for x in cands}]
                except Exception as e: print("mixkit variant failed", v, e, file=sys.stderr)
        if not cands: cands = mixkit(s["query"])
        chosen, best, best_score = None, None, -1.0
        tried = 0
        for idx, c in enumerate(cands):
            if c["id"] in used: continue
            if tried >= 4: break
            tried += 1
            tmp = f"/tmp/cand_{s['i']:02d}_{idx}.mp4"
            try: fetch(c["url"], tmp)
            except Exception: continue
            w, h, d = probe(tmp)
            luma = mean_luma(tmp)
            if not (w > h and d >= 4 and luma >= a.min_luma):
                try: os.remove(tmp)
                except Exception: pass
                continue
            score = 0.0
            if w >= 1920: score += 2.0
            if d >= 8: score += 2.0
            if 40 <= luma <= 200: score += 1.0
            qwords = [x for x in re.split(r"\W+", (s["query"] or "").lower()) if len(x) > 2]
            title = (c.get("title") or "").lower()
            hits = sum(1 for x in qwords if x in title)
            score += 4.0 * hits / max(1, len(qwords))
            if qwords and hits == 0: score -= 1.5
            if score > best_score:
                if best:
                    try: os.remove(best)
                    except Exception: pass
                best_score, best, chosen = score, tmp, c
            else:
                try: os.remove(tmp)
                except Exception: pass
        if best is None:
            for idx, c in enumerate(cands):
                if c["id"] in used: continue
                tmp = f"/tmp/relax_{s['i']:02d}_{idx}.mp4"
                try: fetch(c["url"], tmp)
                except Exception: continue
                w, h, d = probe(tmp)
                if d < 3 or w == 0:
                    try: os.remove(tmp)
                    except Exception: pass
                    continue
                sc = (2.0 if w >= 1920 else 0.0) + (1.0 if d >= 8 else 0.0) + mean_luma(tmp) / 100.0
                if sc > best_score:
                    if best:
                        try: os.remove(best)
                        except Exception: pass
                    best_score, best, chosen = sc, tmp, c
                else:
                    try: os.remove(tmp)
                    except Exception: pass
        if best:
            os.replace(best, dest); used.add(chosen["id"])
        print(f"scene {s['i']:02d} {s['query']!r} -> {chosen['id'] if chosen else 'NONE'} score={best_score:.1f}")
        if chosen: picks[s["i"]] = dest
        elif picks:
            src = next(iter(picks.values()))
            shutil.copyfile(src, dest); picks[s["i"]] = dest
            print(f"scene {s['i']:02d} reused {os.path.basename(src)}")
    json.dump(picks, open(os.path.join(a.outdir, "picks.json"), "w"), indent=1)
    missing = [s["i"] for s in job["scenes"] if s["i"] not in picks]
    print("clips:", len(picks), "missing:", missing)
    if missing: sys.exit(1)

if __name__ == "__main__":
    main()
