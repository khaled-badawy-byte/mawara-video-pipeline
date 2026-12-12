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
import argparse, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://commons.wikimedia.org/w/api.php"
UA = "mawara-video-pipeline/1.0 (+https://github.com/khaled-badawy-byte/mawara-video-pipeline; video production)"
LAST = {"t": 0.0}
BAD_WORDS = ("logo", "diagram", "chart", "icon", "coat of arms", "signature")
# Subjects that must never appear in this channel's films, whatever the search.
BANNED = ("nazi", "sturmf", "hitler", "wehrmacht", "waffen", "propaganda", "swastika",
          "ss-", "gestapo", "himmler", "goebbels")


def api(params):
    """One query, politely: Commons answers 429 if you hammer it."""
    params = dict(params, format="json")
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        wait = 1.2 - (time.time() - LAST["t"])
        if wait > 0:
            time.sleep(wait)
        LAST["t"] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    return {}


def _year(meta):
    """The year the photo records for itself, when it records one at all."""
    for key in ("DateTimeOriginal", "DateTime", "DateTimeDigitized"):
        raw = str(meta.get(key, {}).get("value", ""))
        m = re.search(r"(1[89]\d\d|20\d\d)", raw)
        if m:
            return int(m.group(1))
    return 0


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
        hay = (title + " " + str(meta.get("ImageDescription", {}).get("value", ""))).lower()
        if any(b in title.lower() for b in BAD_WORDS):
            continue
        if any(b in hay for b in BANNED):
            continue
        out.append({
            "title": title,
            "description": re.sub(r"<[^>]+>", " ", str(meta.get("ImageDescription", {}).get("value", ""))),
            "url": info.get("thumburl") or info.get("url"),
            "page": info.get("descriptionurl", ""),
            "author": re.sub(r"<[^>]+>", "", str(meta.get("Artist", {}).get("value", "unknown"))).strip(),
            "license": str(meta.get("LicenseShortName", {}).get("value", "unknown")),
            "year": _year(meta),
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
            if len(w) > 4 and w[:1].isupper() and w.lower() not in PLACES
            and not w.isdigit()]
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
    ap.add_argument("--terms", default="",
                    help="JSON file: {scene_i: [search terms]}; omit to plan from the job")
    ap.add_argument("--before-year", type=int, default=0,
                    help="reject photos whose recorded date is after this year (0 = no filter)")
    ap.add_argument("--skip", default="", help="comma separated scene numbers to leave empty")
    ap.add_argument("--manifest", default="")
    a = ap.parse_args()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from objects import objects_for
    job = json.load(open(a.job, encoding="utf-8"))
    terms = json.load(open(a.terms, encoding="utf-8")) if a.terms else {}
    skip = {int(x) for x in a.skip.split(",") if x.strip().isdigit()}
    os.makedirs(a.outdir, exist_ok=True)
    used, manifest = set(), []
    for s in job["scenes"]:
        objs = objects_for(s["text"])
        want = terms.get(str(s["i"])) or terms.get(s["i"])
        # No auto-planning from the scene's objects. Searching Commons for a bare
        # object ("coffin", "jaw") returns photographs that carry the object and
        # have nothing to do with the story - an 1880 actress's coffin for a 1970
        # Bergen burial. Archival stills are only usable when the term is specific
        # to this story: the actual place, building or named thing.
        if s["i"] in skip or not want:
            continue
        chosen = None
        for term in want:
            cands = [c for c in search(term) if c["page"] not in used]
            if a.before_year:
                cands = [c for c in cands if not c.get("year") or c["year"] <= a.before_year]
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
