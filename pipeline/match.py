#!/usr/bin/env python3
"""Pick footage per sentence, and score how well it matches the words.

The old b-roll step searched one loose query per scene and took the first hit,
which is why the footage so often had nothing to do with the line. This scores
every clip in the shelf against the actual words of the sentence, and prints the
score next to the line so a human can see which lines are well covered and which
ones are a stretch.

  python3 match.py --job jobs/oc_1080.json --shelf shelf/index.json --out /tmp/match.json
  python3 match.py --job jobs/oc_1080.json --shelf shelf/index.json --min-score 2.0
"""
import argparse, json, os, re, sys

# Arabic narration words -> the English idea a stock library is tagged with.
# Not a translator: just the concepts that actually turn up in these scripts.
CONCEPTS = {
    "طيار": ["airplane", "plane", "flight", "airport", "aircraft"],
    "مطار": ["airport", "plane", "terminal"],
    "طيارة": ["airplane", "plane", "flight", "airport"],
    "سيدة": ["woman", "businesswoman"],
    "ست": ["woman"], "بنت": ["girl", "woman"], "راجل": ["man"], "رجل": ["man"],
    "ملكة": ["queen", "woman", "royal", "crown"],
    # "عمله" is also the everyday word for "I made it", so the singular is left out
    # on purpose; the plural and the named currencies carry the meaning instead.
    "عملات": ["crypto", "coin", "bitcoin", "currency"],
    "رقمية": ["digital", "crypto", "technology"],
    "كريبتو": ["crypto", "bitcoin"],
    "بلوكشين": ["blockchain", "crypto", "network"],
    "بيتكوين": ["bitcoin", "crypto"],
    "فلوس": ["money", "cash", "banknotes"],
    "أموال": ["money", "cash"],
    "ملايين": ["money", "wealth"],
    "بنك": ["bank", "finance", "building"],
    "شركة": ["office", "business", "corporate", "company"],
    "مكتب": ["office", "desk", "work"],
    "كمبيوتر": ["computer", "laptop", "keyboard"],
    "لابتوب": ["laptop", "computer"],
    "هاتف": ["phone", "smartphone", "mobile"],
    "تليفون": ["phone", "smartphone"],
    "موبايل": ["phone", "smartphone"],
    "شاشة": ["screen", "monitor", "display"],
    "إنترنت": ["internet", "network", "cables"],
    "انترنت": ["internet", "network", "cables"],
    "مدينة": ["city", "skyline", "urban", "street"],
    "شارع": ["street", "road", "traffic"],
    "طريق": ["road", "highway", "street"],
    "ليل": ["night", "dark", "city lights"],
    "نهار": ["day", "sunlight"],
    "مطر": ["rain", "storm"],
    "بحر": ["ocean", "sea", "waves"],
    "سماء": ["sky", "clouds"],
    "جبل": ["mountain", "peak"],
    "صحراء": ["desert", "sand"],
    "غابة": ["forest", "trees"],
    "قصر": ["palace", "mansion", "luxury"],
    "فندق": ["hotel", "lobby", "luxury"],
    "غرفة": ["room", "interior"],
    "باب": ["door", "entrance"],
    "سجن": ["prison", "jail", "bars"],
    "شرطة": ["police", "officer", "car"],
    "محكمة": ["court", "justice", "gavel"],
    "قانون": ["law", "justice", "gavel"],
    "محامي": ["lawyer", "law", "court"],
    "جريمة": ["crime", "police", "dark"],
    "اختفاء": ["missing", "disappear", "empty", "dark"],
    "اختفت": ["missing", "disappear", "empty"],
    "مات": ["death", "grave", "dark"],
    "موت": ["death", "grave", "dark"],
    "حرب": ["war", "soldier", "conflict"],
    "جنود": ["soldier", "army"],
    "سيارة": ["car", "driving", "road"],
    "عربية": ["car", "driving"],
    "قطار": ["train", "railway", "station"],
    "سفينة": ["ship", "boat", "sea"],
    "يخت": ["yacht", "boat", "sea"],
    "ورق": ["paper", "documents", "desk"],
    "أوراق": ["paper", "documents", "desk"],
    "مستندات": ["documents", "paper", "files"],
    "توقيع": ["signature", "signing", "paper"],
    "صورة": ["photo", "camera", "picture"],
    "كاميرا": ["camera", "filming", "lens"],
    "خريطة": ["map", "world", "globe"],
    "عالم": ["world", "globe", "earth"],
    "ساعة": ["clock", "watch", "time"],
    "وقت": ["clock", "time"],
    "سوق": ["market", "trading", "stock"],
    "بورصة": ["stock", "trading", "charts"],
    "رسم بياني": ["chart", "graph", "data"],
    "بيانات": ["data", "server", "code"],
    "سيرفر": ["server", "data center"],
    "مصنع": ["factory", "industrial", "machinery"],
    "عمال": ["workers", "factory"],
    "طبيب": ["doctor", "hospital", "medical"],
    "مستشفى": ["hospital", "medical", "doctor"],
    "مرض": ["medical", "hospital"],
    "سفر": ["travel", "suitcase", "airport"],
    "حقيبة": ["suitcase", "luggage", "bag"],
    "جواز": ["passport", "travel", "documents"],
    "مطاردة": ["chase", "running", "police"],
    "سر": ["secret", "mystery", "dark"],
    "غامض": ["mystery", "dark", "fog"],
    "ضوء": ["light", "lamp", "glow"],
    "نار": ["fire", "flames", "burning"],
    "دخان": ["smoke", "fog"],
    "زحمة": ["traffic", "crowd", "city"],
    "ناس": ["people", "crowd", "walking"],
    "قرار": ["decision", "thinking", "desk"],
    "خطر": ["danger", "risk", "dark"],
    "نجاح": ["success", "growth", "sunrise"],
    "خسارة": ["loss", "decline", "rain"],
    "جنيه": ["money", "cash", "banknotes", "pound"],
    "دولار": ["money", "dollar", "cash"],
    "ذهب": ["gold", "luxury", "shiny"],
    "مجوهرات": ["jewelry", "gold", "diamond"],
    "قانوني": ["legal", "law", "documents"],
}

STOP = set("""في من على عن إلى الى مع هذا هذه ذلك التي الذي اللي كان كانت يكون ان أن
إن ما لا مش هو هي انا أنا احنا إحنا بعد قبل بين كل بعض اي أي كده كذا ده دي زي
عشان علشان بس لسه ثم او أو ولكن لكن فيه فيها عليه عليها منه منها له لها""".split())

def norm(w):
    w = re.sub(r'[\u064B-\u0652\u0670\u0640]', '', w)
    w = w.replace('أ', 'ا').replace('إ', 'ا').replace('آ', 'ا').replace('ى', 'ي').replace('ة', 'ه')
    return w

CONCEPT_NORM = {norm(k): v for k, v in CONCEPTS.items()}

def concepts_for(text):
    """The English ideas a line of Arabic narration points at."""
    out = {}
    for raw in re.split(r"[^\w\u0600-\u06FF]+", text):
        w = norm(raw)
        if not w or w in STOP or len(w) < 2:
            continue
        for key, tags in CONCEPT_NORM.items():
            # exact, or a longer word that contains the key. A 3-letter key inside a
            # longer word matched "عملتها" (I made it) to عملة (currency) and cut to
            # bitcoin footage on a line about a thousand pounds.
            if key == w or (len(key) >= 5 and key in w):
                for t in tags:
                    out[t] = out.get(t, 0) + (2.0 if key == w else 1.0)
    return out

def score_clip(clip, wanted, query_words):
    tags = [t.lower() for t in clip.get("tags", [])]
    title = clip.get("title", "").lower()
    s, hit = 0.0, []
    for tag in tags:
        for want, weight in wanted.items():
            if want in tag or tag in want:
                s += 1.6 * weight
                hit.append(want)
    for w in query_words:
        if w in title or any(w in t for t in tags):
            s += 1.2
            hit.append(w)
    return s, sorted(set(hit))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--shelf", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--min-score", type=float, default=1.6)
    ap.add_argument("--max-reuse", type=int, default=2)
    a = ap.parse_args()

    job = json.load(open(a.job, encoding="utf-8"))
    shelf = json.load(open(a.shelf, encoding="utf-8"))["clips"]
    used, assign = {}, []

    for sc in job["scenes"]:
        wanted = concepts_for(sc.get("text", ""))
        qwords = [w.lower() for w in re.split(r"\W+", sc.get("query", "")) if len(w) > 2]
        ranked = []
        for c in shelf:
            s, hit = score_clip(c, wanted, qwords)
            s -= used.get(c["id"], 0) * 2.5          # keep the video from repeating itself
            ranked.append((s, hit, c))
        ranked.sort(key=lambda x: -x[0])
        best = next(((s, hit, c) for s, hit, c in ranked if used.get(c["id"], 0) < a.max_reuse), ranked[0])
        s, hit, clip = best
        used[clip["id"]] = used.get(clip["id"], 0) + 1
        assign.append({
            "scene": sc["i"], "text": sc.get("text", "")[:90], "clip": clip["file"],
            "clip_title": clip["title"], "score": round(s, 2),
            "matched": hit, "wanted": sorted(wanted)[:8],
            "ok": s >= a.min_score,
        })
        flag = "" if s >= a.min_score else "   <-- weak"
        print(f"s{sc['i']:02d} {s:5.2f}  {clip['title'][:44]:44s} matched={','.join(hit[:4])}{flag}")
        print(f"      «{sc.get('text','')[:80]}»  wants={','.join(sorted(wanted)[:6])}")

    good = sum(1 for x in assign if x["ok"])
    print(f"\n{good}/{len(assign)} lines matched above {a.min_score}")
    if a.out:
        json.dump(assign, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("wrote", a.out)

if __name__ == "__main__":
    main()
