#!/usr/bin/env python3
"""The object a line is actually about, and whether a clip shows it.

The old matcher scored a clip on how many of a line's *themes* its tags shared,
which is why a line about earrings scored 6.3 for a cat sitting in a straw hat:
"hat" and "earrings" both touch the theme of a woman's appearance. A clip is
only usable if its own title or tags name the physical thing the sentence names.

So this module does one job: given a line of Arabic narration, return the
English object nouns it requires, and given a clip, say whether it carries one.
No object, no match - the caller must leave the scene empty rather than take the
least-bad clip.
"""
import re

# Arabic noun (normalised: no diacritics, alef/ya/ta-marbuta folded) -> English
# objects that would actually show that thing on screen. Several words per entry
# are alternatives, any one of them is enough.
OBJECTS = {
    # what she wore and carried
    "حلق": ["earring", "earrings"],
    "خاتم": ["ring", "rings"],
    "ساعه": ["watch", "wristwatch", "clock"],
    "جزمة": ["boot", "boots", "shoe", "shoes"],
    "جزمه": ["boot", "boots", "shoe", "shoes"],
    "هدوم": ["clothes", "clothing", "dress", "shirt", "jacket"],
    "بلوفر": ["sweater", "jumper", "knitwear", "wool"],
    "سكارف": ["scarf"],
    "قبعه": ["hat", "cap"],
    "فرو": ["fur"],
    "شنطه": ["suitcase", "bag", "luggage", "briefcase"],
    "باروكه": ["wig", "wigs", "hair"],
    "نضاره": ["glasses", "sunglasses", "spectacles"],
    "مكياج": ["makeup", "cosmetics", "lipstick"],
    "شمسيه": ["umbrella"],
    # paper and records
    "جواز": ["passport", "passports", "documents"],
    "استماره": ["form", "paper", "document", "documents"],
    "ورق": ["paper", "papers", "banknote", "money"],
    "دفتر": ["notebook", "notepad", "notebooks"],
    "خريطه": ["map", "maps"],
    "جدول": ["timetable", "schedule"],
    "صوره": ["photograph", "photo", "picture"],
    # the scene and the body
    "جثه": ["body", "corpse"],
    "نار": ["fire", "flames", "burning"],
    "بنزين": ["petrol", "gasoline", "fuel", "canister"],
    "صخر": ["rock", "rocks", "stone", "cliff"],
    "وادي": ["valley", "gorge", "ravine"],
    "جبل": ["mountain", "mountains", "peak"],
    "تراب": ["dirt", "soil", "ground", "earth"],
    "قرص": ["pill", "pills", "tablet", "tablets", "medicine"],
    "سنان": ["teeth", "tooth", "dental"],
    "فك": ["jaw", "teeth", "dental"],
    # travel and places
    "قطر": ["train", "railway", "railroad", "station"],
    "محطه": ["station", "platform", "railway"],
    "تاكسي": ["taxi", "cab", "car"],
    "فندق": ["hotel", "lobby", "reception"],
    "اوضه": ["room", "door", "corridor"],
    "مفتاح": ["key", "keys"],
    "مطار": ["airport", "airplane", "plane", "aircraft"],
    "طيارة": ["airplane", "plane", "aircraft", "wing"],
    "مركب": ["boat", "ship", "harbour", "harbor"],
    "قبر": ["grave", "graves", "cemetery", "tombstone", "burial"],
    "مقبره": ["cemetery", "graveyard", "graves"],
    "تابوت": ["coffin", "casket"],
    "جنازه": ["funeral", "mourners", "coffin"],
    # work and investigation
    "بوليس": ["police", "officer", "uniform"],
    "ملف": ["file", "files", "folder", "archive", "dossier"],
    "تحقيق": ["investigation", "detective", "evidence"],
    "قضيه": ["case", "file", "court"],
    "كاتب": ["typewriter", "writing", "pen", "paper"],
    "قلم": ["pen", "writing", "notebook"],
    "ختم": ["stamp", "seal"],
    "مختبر": ["laboratory", "lab", "microscope", "test"],
    "كاميرا": ["camera", "photographer"],
    "مايك": ["microphone", "studio", "podcast"],
    "كمبيوتر": ["computer", "keyboard", "laptop", "typing"],
    "صاروخ": ["rocket", "missile", "launch"],
    "رادار": ["radar", "antenna", "station"],
    # people and gestures (an action, not a mood)
    "ايد": ["hands", "hand", "fingers"],
    "وش": ["face"],
    "ست": ["woman"],
    "راجل": ["man", "men"],
    "بنت": ["girl", "child"],
    "اب": ["father", "man"],
    "صياد": ["fisherman", "fishing", "boat"],
    "سواق": ["driver", "taxi", "car"],
    "ضابط": ["officer", "uniform", "police"],
    # money
    "مارك": ["mark", "banknote", "money", "currency"],
    "كرونه": ["kroner", "money", "coins", "currency"],
    "عمله": ["coins", "currency", "money"],
    "فلوس": ["money", "cash", "banknote"],
    "دولار": ["dollar", "money", "banknote"],
}

# Words that carry no object and must never be the reason a clip is chosen.
STOP = set("""في من على عن الى إلى مع بعد قبل بين حتى عند كل بعض اللي اللي مش ما لا
هو هي هما انا احنا كان كانت كانوا يكون تكون ده دي دا كده برضه كمان لكن بس او أو
تاني تانية تالت تالتة الاول الاولى الاخير الاخيرة حوالى حوالي اكتر أكتر اقل أقل
سنه سنة يوم شهر عام السنه اليوم الشهر العام صبح ليل مسا الصبح الليل""".split())


def norm(w):
    w = re.sub(r"[\u064B-\u0652\u0640]", "", w)
    w = w.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    w = w.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return w.strip()


GENERIC = set("""woman women man men father girl child people person hand hands
face room door corridor hotel police officer uniform station car city street""".split())


def objects_for(text):
    """The English object nouns a line requires, most specific first."""
    out, generic = [], []
    for raw in re.split(r"[^\w\u0600-\u06FF]+", text or ""):
        w = norm(raw)
        if not w or w in STOP or len(w) < 2:
            continue
        for key, objs in OBJECTS.items():
            if key == w or (len(key) >= 4 and key in w):
                for o in objs:
                    bucket = generic if o in GENERIC else out
                    if o not in bucket:
                        bucket.append(o)
    return out + generic


def clip_carries(clip, objs):
    """True when the clip's own title or tags name one of the required objects."""
    if not objs:
        return False
    hay = " ".join([str(clip.get("title", ""))] + [str(t) for t in clip.get("tags", [])]).lower()
    for o in objs:
        o = o.lower()
        # whole-word match, with a plural-tolerant stem so "earrings" hits "earring"
        if re.search(r"(?<![a-z])" + re.escape(o.rstrip("s")) + r"s?(?![a-z])", hay):
            return True
    return False
