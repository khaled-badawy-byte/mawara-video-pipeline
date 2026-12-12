#!/usr/bin/env python3
"""A real photograph for a scene no stock clip can honestly fill.

Stock libraries have no 1970 Bergen, no Isdalen valley, no Hordaheimen hotel
room. Wikimedia Commons does, and those are real photographs under a real
licence, which is what the channel asked for - never a generated image.

The same object rule applies as for footage: the photo has to be about the thing
the line is about. A photo of the wrong valley is worse than a generic mountain,
because it looks authoritative and is wrong.

Every file used carries its author and licence out in a manifest, because the
licence has to reach the video description.
"""
import argparse, json, os, re, sys, urllib.parse, urllib.request

API = "https://commons.wikimedia.org/w/api.php"
UA = "mawara-video-pipeline/1.0 (video production; contact via github)"
BAD_WORDS = ("logo", "map", "diagram", "chart", "icon", "coat of arms", "signature")


def api(params):
    params = dict(params, format="json")
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.load(r)


def search(term, limit=12):
    """File candidates for a search term, with the metadata the licence needs."""
    data = api({
        "action": "query", "generator": "search", "gsrsearch": f"filetype:bitmap {term}",
        "gsrnamespace": "6", "gsrlimit": str(limit), "prop": "imageinfo",
        "iiprop": "url|extmetadata|size", "iiurlwidth": "1920",
    })
    out = []
    for page in (data.get("query", {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {}) or {}
        title = page.get("title", "").replace("File:", "")
        if any(b in title.lower() for b in BAD_WORDS):
            continue
        out.append({
            "title": title,
            "description": re.sub(r"<[^>]+>", " ", str(meta.get("ImageDescription", {}).get("value", ""))),
            "url": info.get("thumburl") or info.get("url"),
            "page": info.get("descriptionurl", ""),
            "author": re.sub(r"<[^>]+>", "", str(meta.get("Artist", {}).get("value", "unknown"))).strip(),
            "license": str(meta.get("LicenseShortName", {}).get("value", "unknown")),
            "width": info.get("thumbwidth") or info.get("width"),
        })
    return [c for c in out if c["url"]]


def pick(cands, objs, term=""):
    """First photo whose own title or description names one of the objects.

    A proper noun from the search term also counts: a photo titled "Isdalen,
    Bergen" IS the valley even though the word valley is not in the title.
    """
    if not objs:
        return None
    # a capitalised word from the term is the subject's name, unless it is just
    # the place we happen to be searching in ("Bergen" once matched a hospital)
    PLACES = {"bergen", "norway", "norge", "oslo", "paris", "europe", "germany",
              "france", "stavanger", "trondheim", "brussels", "belgium"}
    rare = [w.lower() for w in re.split(r"\W+", term)
            if len(w) > 4 and w[:1].isupper() and w.lower() not in PLACES]
    for c in cands:
        hay = (c["title"] + " " + c["description"]).lower()
        for o in objs:
            if re.search(r"(?<![a-z])" + re.escape(o.rstrip("s").lower()) + r"s?(?![a-z])", hay):
                return c
        if any(w in hay for w in rare):
            return c
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--terms", required=True,
                    help="JSON file: {scene_i: [search terms]}")
    ap.add_argument("--manifest", default="")
    a = ap.parse_args()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from objects import objects_for
    job = json.load(open(a.job, encoding="utf-8"))
    terms = json.load(open(a.terms, encoding="utf-8"))
    os.makedirs(a.outdir, exist_ok=True)
    used, manifest = set(), []
    for s in job["scenes"]:
        want = terms.get(str(s["i"])) or terms.get(s["i"])
        if not want:
            continue
        objs = objects_for(s["text"])
        chosen = None
        for term in want:
            cands = [c for c in search(term) if c["page"] not in used]
            chosen = pick(cands, objs, term)
            if chosen:
                break
        if not chosen:
            print(f"scene {s['i']:02d}: no photo for {want} matching {objs[:3]}")
            continue
        dest = os.path.join(a.outdir, f"still{s['i']:02d}.jpg")
        req = urllib.request.Request(chosen["url"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=90) as r, open(dest, "wb") as f:
            f.write(r.read())
        used.add(chosen["page"])
        manifest.append({"scene": s["i"], "file": dest, "title": chosen["title"],
                         "author": chosen["author"], "license": chosen["license"],
                         "page": chosen["page"]})
        print(f"scene {s['i']:02d}: {chosen['title'][:60]} ({chosen['license']})")
    if a.manifest:
        json.dump(manifest, open(a.manifest, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{len(manifest)} stills -> {a.manifest}")


if __name__ == "__main__":
    main()
