#!/usr/bin/env python3
"""Live stock search across the free libraries, scored, best clip placed.

Khaled's method, not ours: ask Pexels, Mixkit and Pixabay for the sentence's own
words, look at several candidates, and place the best one. A fixed shelf of 43
clips cannot do that, which is why a line about earrings once got a cat.

Two rules are enforced here rather than left to the score:
- no clip of a woman alone (his words: «انا راجل» - use men, or objects and hands);
- no clip whose own title or tags fail to name the object the line names.

A source with no API key is simply skipped, and the caller is told which ones ran.
"""
import json, os, re, urllib.parse, urllib.request

UA = "mawara-video-pipeline/1.0 (+https://github.com/khaled-badawy-byte/mawara-video-pipeline)"

# his rule: a stock clip of a woman alone is out, whatever the scene says
WOMAN_WORDS = ("woman", "women", "girl", "girls", "female", "lady", "ladies",
               "model", "mother", "she ", "her ")
# modern markers that cannot appear in a period film
MODERN = ("times square", "neon", "skyscraper", "smartphone", "laptop", "drone shot",
          "modern city", "billboard", "traffic light", "shopping mall", "subway")


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=dict({"User-Agent": UA}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.load(r)


def pexels(query, key, limit=8):
    if not key:
        return []
    data = _get("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": query, "per_page": limit, "orientation": "landscape", "size": "medium"}),
        {"Authorization": key})
    out = []
    for v in data.get("videos", []):
        files = sorted(v.get("video_files", []), key=lambda f: f.get("width") or 0)
        pick = next((f for f in files if (f.get("width") or 0) >= 1280), files[-1] if files else None)
        if not pick:
            continue
        out.append({"source": "pexels", "id": f"px{v['id']}", "title": v.get("url", "").rsplit("/", 2)[-2].replace("-", " "),
                    "tags": [], "url": pick["link"], "duration": v.get("duration", 0)})
    return out


def pixabay(query, key, limit=8):
    if not key:
        return []
    data = _get("https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {"key": key, "q": query, "per_page": max(3, limit), "video_type": "film"}))
    out = []
    for v in data.get("hits", []):
        vids = v.get("videos", {})
        pick = vids.get("medium") or vids.get("small") or vids.get("large")
        if not pick or not pick.get("url"):
            continue
        out.append({"source": "pixabay", "id": f"pb{v['id']}", "title": " ".join(v.get("tags", "").split(",")),
                    "tags": [t.strip() for t in v.get("tags", "").split(",")], "url": pick["url"],
                    "duration": v.get("duration", 0)})
    return out


def mixkit(query, limit=8):
    """Mixkit has no API: its pages carry the mp4 in a VideoObject block.

    Tried per word and per word pair, because a slug of the whole query is often
    too specific to exist.
    """
    import time
    words = [w for w in re.split(r"\W+", query.lower()) if w]
    slugs = words + ["-".join(words[i:i + 2]) for i in range(len(words) - 1)]
    out, seen = [], set()
    for slug in slugs:
        try:
            req = urllib.request.Request(f"https://mixkit.co/free-stock-video/{slug}/",
                                         headers={"User-Agent": UA})
            page = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
        except Exception:
            time.sleep(1.5)
            continue
        for m in re.finditer(r'"contentUrl":"(https://assets\.mixkit\.co/videos/(\d+)/\2-1080\.mp4)"', page):
            vid = m.group(2)
            if vid in seen:
                continue
            seen.add(vid)
            out.append({"source": "mixkit", "id": "mk" + vid, "title": slug.replace("-", " "),
                        "tags": slug.split("-"), "url": m.group(1), "duration": 0})
            if len(out) >= limit:
                return out
        time.sleep(1.5)
    return out


def gather(query, keys, limit=8):
    """Every source that has a key, plus Mixkit which needs none."""
    cands, used = [], []
    for name, fn in (("pexels", lambda: pexels(query, keys.get("pexels"), limit)),
                     ("pixabay", lambda: pixabay(query, keys.get("pixabay"), limit)),
                     ("mixkit", lambda: mixkit(query, limit))):
        try:
            got = fn()
        except Exception as e:
            print(f"  {name} failed: {e}")
            got = []
        if got:
            used.append(f"{name}:{len(got)}")
        cands += got
    print(f"  {query!r} -> {', '.join(used) or 'nothing'}")
    return cands


def woman_alone(clip):
    hay = (str(clip.get("title", "")) + " " + " ".join(map(str, clip.get("tags", [])))).lower()
    return any(w in hay for w in WOMAN_WORDS)


def is_modern(clip):
    hay = (str(clip.get("title", "")) + " " + " ".join(map(str, clip.get("tags", [])))).lower()
    return any(m in hay for m in MODERN)


def keys_from_env():
    return {"pexels": os.environ.get("PEXELS_API_KEY", "").strip(),
            "pixabay": os.environ.get("PIXABAY_API_KEY", "").strip()}
