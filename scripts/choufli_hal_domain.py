"""Domain knowledge, character aliases, Arabic normalization, and query expansion for Choufli Hal."""

import re
import unicodedata

# Canonical characters in Choufli Hal (2005-2009)
CHARACTERS = {
    "Slimen": {
        "ar": "سليمان",
        "aliases": ["slimen", "slimane", "slimene", "sliman", "dr slimen", "docteur slimen", "سليمان", "سي سليمان", "دكتور سليمان", "سيدي خويا"],
        "role": "Psychotherapist (docteur), husband of Zina, son of Fadhila, brother of Sboui",
    },
    "Sboui": {
        "ar": "السبوعي",
        "aliases": ["sboui", "sbui", "sbou3i", "esboui", "esbou3i", "سبوعي", "السبوعي", "اسبوعي", "لسبوعي"],
        "role": "Slimen's brother and clinic receptionist, married to Azza",
    },
    "Zina": {
        "ar": "زينة",
        "aliases": ["zina", "zeineb", "zineb", "zayneb", "زينة", "زينب", "مدام زينة", "مدام زينب"],
        "role": "Slimen's wife, mother of Amani and Fatma",
    },
    "Fadhila": {
        "ar": "فضيلة",
        "aliases": ["fadhila", "fadila", "fadhyla", "omi fadhila", "ommi fadhila", "فضيلة", "أمي فضيلة", "امي فضيلة", "ماما فضيلة"],
        "role": "Mother of Slimen and Sboui, sister of Janet",
    },
    "Janet": {
        "ar": "جنات",
        "aliases": ["janet", "jannet", "jannat", "khalti janet", "khaltk janet", "جنات", "خالتي جنات", "خالتك جنات", "خالتنا جنات"],
        "role": "Fadhila's sister, fortune teller (عرافة), mother of Azza",
    },
    "Beji": {
        "ar": "الباجي",
        "aliases": ["beji", "baji", "beji matrix", "baji matrix", "matrix", "el beji", "el baji", "الباجي", "باجي", "باجي ماتريكس", "الباجي ماتريكس", "ماتريكس"],
        "role": "Local handyman, electrician, plumber, fixer (Beji Matrix)",
    },
    "Azza": {
        "ar": "عزة",
        "aliases": ["azza", "3azza", "aza", "عزة", "عزه"],
        "role": "Janet's daughter, Sboui's love interest / wife",
    },
    "Dalenda": {
        "ar": "دلندة",
        "aliases": ["dalenda", "daddou", "dadou", "dalinda", "دلندة", "دلنده", "ددو", "دادو"],
        "role": "Secretary at Slimen's clinic (cabinet)",
    },
    "Amani": {
        "ar": "أماني",
        "aliases": ["amani", "amany", "أماني", "اماني"],
        "role": "Slimen and Zina's older daughter",
    },
    "Fatma": {
        "ar": "فاطمة",
        "aliases": ["fatma", "fatima", "fattouma", "فاطمة", "فاطمه", "فطومة"],
        "role": "Slimen and Zina's younger daughter",
    },
    "Houssem": {
        "ar": "حسام",
        "aliases": ["houssem", "houssém", "hossam", "husam", "حسام"],
        "role": "Neighbor / friend in the building",
    },
    "Chokri": {
        "ar": "شكري",
        "aliases": ["chokri", "shokri", "chukri", "شكري"],
        "role": "Recurring friend / character",
    },
    "Faouzi": {
        "ar": "فوزي",
        "aliases": ["faouzi", "fawzi", "فوزي"],
        "role": "Recurring friend / character",
    },
    "Kalthoum": {
        "ar": "كلثوم",
        "aliases": ["kalthoum", "kalthum", "kaltoum", "كلثوم"],
        "role": "Recurring neighbor / character",
    },
    "Beya": {
        "ar": "بية",
        "aliases": ["beya", "baya", "بية", "بيه", "باية"],
        "role": "Recurring neighbor / character",
    },
    "Mouldi": {
        "ar": "المولدي",
        "aliases": ["mouldi", "moldi", "مولدي", "المولدي"],
        "role": "Recurring character",
    },
    "Fraj": {
        "ar": "فرج",
        "aliases": ["fraj", "faraj", "فرج"],
        "role": "Recurring character",
    },
    "Wided": {
        "ar": "وداد",
        "aliases": ["wided", "widad", "وداد"],
        "role": "Recurring character",
    },
}

# Cross-lingual concept expansions for search (English/French/Arabizi <-> Tunisian Arabic)
CONCEPT_EXPANSIONS = {
    "lighting": ["light", "lights", "lamp", "lamps", "neon", "flash", "chandelier", "electricity", "electric", "bulb", "switch", "wire", "wiring", "lumière", "lumineuses", "électricité", "ampoule", "lampe", "ضو", "الضو", "تريسيتي", "بولة", "لامبة", "فازيبل", "خيط", "كونتاكت", "مصباح", "ثرية"],
    "light": ["lighting", "lights", "lamp", "electricity", "ضو", "الضو", "بولة", "لامبة", "تريسيتي"],
    "electricity": ["lighting", "lights", "electric", "power", "outage", "électricité", "تريسيتي", "ضو", "الضو", "فيزيبل", "خيط"],
    "fixing": ["fix", "repair", "repairing", "install", "installing", "setup", "sets", "setting", "wiring", "broken", "handyman", "bricolage", "bricoleur", "réparer", "réparation", "بريكولاج", "يصلح", "نصلح", "تصليح", "صلاح", "يركب", "تركيب", "مكسر", "طاح"],
    "fix": ["fixing", "repair", "install", "يصلح", "نصلح", "تصليح", "يركب", "بريكولاج"],
    "repair": ["fixing", "fix", "réparer", "يصلح", "تصليح"],
    "house": ["home", "apartment", "salon", "kitchen", "maison", "دار", "الدار", "بيت", "كوجينة", "صالة"],
    "home": ["house", "maison", "دار", "الدار"],
    "clinic": ["office", "cabinet", "waiting room", "patient", "doctor", "كابيني", "كابينيه", "عيادة", "بيرو", "دكتور", "طبيب", "رونديفو"],
    "doctor": ["psychotherapist", "clinic", "patient", "docteur", "دكتور", "طبيب", "كابيني"],
    "fortune": ["cards", "coffee", "tarot", "magic", "voyante", "عرافة", "كارطة", "فنجال", "بخت", "سحر", "تابعة"],
    "wedding": ["marriage", "marry", "fiance", "mariage", "عرس", "زواج", "خطبة", "يعرس", "عرست"],
    "marriage": ["wedding", "marry", "عرس", "زواج", "يعرس"],
    "money": ["cash", "pay", "debt", "salary", "argent", "فلوس", "مصروف", "دينار", "كريدي", "خلاص", "شيك"],
    "car": ["drive", "driving", "accident", "mechanic", "voiture", "كرهبة", "الكرهبة", "طوموبيل", "ميكانيسيان"],
    "food": ["eat", "eating", "cook", "cooking", "dinner", "lunch", "cuisine", "ماكلة", "فطور", "عشاء", "كوجينة", "تطيب", "كسكسي"],
    "plumbing": ["water", "pipe", "leak", "faucet", "plumber", "plombier", "ماء", "الماء", "سبالة", "جعب", "فويت"],
    "phone": ["call", "telephone", "mobile", "téléphone", "تليفون", "بورتابل", "نومرو", "يطلب"],
    "school": ["exam", "study", "homework", "teacher", "école", "قراية", "امتحان", "مكتب", "أستاذ", "باك"],
    "sick": ["ill", "pain", "medicine", "hospital", "malade", "مريض", "مرض", "دواء", "سبيطار", "وجيعة", "أوردونونس"],
    "fight": ["argue", "argument", "angry", "shout", "dispute", "عركة", "متعاركين", "غاضب", "صياح", "مشكلة"],
    "police": ["cop", "station", "arrest", "مركز", "شرطة", "حاكم", "بوليس"],
    "tv": ["television", "satellite", "dish", "antenna", "télé", "تلفزة", "بارابول", "أنتين"],
    "ac": ["air conditioner", "climatiseur", "heat", "hot", "كليماتيزور", "سخانة"],
    "fridge": ["refrigerator", "frigo", "فريجيدار", "ثلاجة"],
    "paint": ["painting", "wall", "peinture", "دهن", "دهين", "حيط"],
}

ARABIC_DIACRITICS_RE = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")


def normalize_arabic(text: str) -> str:
    """Normalize Arabic text for forgiving FTS5 matching (keeps Latin/French words lowercased)."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = ARABIC_DIACRITICS_RE.sub("", s)
    s = re.sub(r"[أإآٱ]", "ا", s)
    s = s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    s = s.lower()
    s = re.sub(r"[^\w\s\u0600-\u06FF]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def build_alias_lookup() -> dict[str, tuple[str, list[str]]]:
    """Map every lowercased/normalized alias to (canonical_name, expansion_terms)."""
    lookup = {}
    for canonical, info in CHARACTERS.items():
        terms = [canonical, info["ar"]] + info["aliases"]
        norm_terms = list(dict.fromkeys([t.lower() for t in terms] + [normalize_arabic(t) for t in terms if t]))
        for t in norm_terms:
            lookup[t] = (canonical, norm_terms)
    return lookup
