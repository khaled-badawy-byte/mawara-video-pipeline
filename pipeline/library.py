#!/usr/bin/env python3
"""Gather the archival image set for one story, once, with its licences.

A story's pictures should not be scraped again on every render. This collects
them into one folder plus a manifest (title, author, licence, page, year), so
the film, the two shorts cut from it, and any later rebuild all draw on the same
set and the licence text travels with the image.

Sources, in order: Wikimedia Commons, which mirrors the National Library of
Norway's digitiser, Bergen city archive material and press photographs whose
terms allow reuse. Anything whose licence is not recorded is kept out of the
library rather than guessed at.
"""
import argparse, json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from stills import search, UA  # same polite, rate-limited Commons client


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True, help="JSON: [{term, note, max}]")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--max-per-term", type=int, default=3)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    plan = json.load(open(a.plan, encoding="utf-8"))
    seen, manifest = set(), []
    for item in plan:
        term = item["term"]
        got = 0
        try:
            cands = search(term, limit=14)
        except Exception as e:
            print(f"{term}: search failed {e}")
            continue
        for c in cands:
            if got >= item.get("max", a.max_per_term):
                break
            if c["page"] in seen or not c["url"]:
                continue
            name = f"{len(manifest)+1:03d}_{term.replace(' ', '_')[:28]}.jpg"
            dest = os.path.join(a.outdir, name)
            try:
                req = urllib.request.Request(c["url"], headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=90) as r, open(dest, "wb") as f:
                    f.write(r.read())
            except Exception as e:
                print(f"  download failed: {c['title'][:40]} {e}")
                continue
            seen.add(c["page"])
            got += 1
            manifest.append({
                "file": name, "term": term, "note": item.get("note", ""),
                "title": c["title"], "author": c["author"], "license": c["license"],
                "page": c["page"], "year": c.get("year", 0),
            })
            print(f"  {name}: {c['title'][:60]} ({c['license']}, year {c.get('year') or 'unknown'})")
        if not got:
            print(f"{term}: nothing usable")
    json.dump(manifest, open(a.manifest, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\nlibrary: {len(manifest)} images -> {a.outdir}")
    print(f"manifest: {a.manifest}")


if __name__ == "__main__":
    main()
