#!/usr/bin/env python3
"""Build candidate quotes for the 'Who said it?' (شكون قالها؟) quiz mode.

Reads data/verified/*.json and outputs a review file containing candidate
quotes from main characters only:
  - 4 to 18 words
  - no character name inside the quote
  - no duplicates
  - no opening/closing credit scenes

Speaker labels in transcripts are model-inferred and some may be wrong.
Review the generated file, set "approved": true on verified rows, and run:
    python3 scripts/build_quotes.py --export-approved
to write android/app/src/main/assets/quotes.json.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFIED_DIR = ROOT / "data" / "verified"
DEFAULT_REVIEW_OUT = ROOT / "data" / "quotes_review.json"
DEFAULT_ASSET_OUT = ROOT / "android" / "app" / "src" / "main" / "assets" / "quotes.json"

MAIN_CHARACTERS = {
    "Slimen": "سليمان",
    "Sboui": "سبوعي",
    "Zina": "زينة",
    "Fadhila": "فضيلة",
    "Janet": "جنات",
    "Beji": "الباجي",
    "Azza": "عزة",
    "Dalenda": "دلندة",
    "Amani": "أماني",
    "Fatma": "فاطمة",
    "Houssem": "حسام",
    "Chokri": "شكري",
    "Faouzi": "فوزي",
    "Kalthoum": "كلثوم",
    "Beya": "بية",
    "Mouldi": "المولدي",
    "Fraj": "فرج",
    "Wided": "وداد",
    "Fouchika": "فوشيكة",
}

BANNED_NAME_TOKENS = {
    "سليمان", "سليمن", "سبوكي", "سبوعي", "صبوعي", "زينة", "زينه",
    "فضيلة", "فضيله", "جنات", "الباجي", "باجي", "عزة", "عزه",
    "دلندة", "دلنده", "أماني", "اماني", "فاطمة", "فاطمه", "حسام",
    "شكري", "فوزي", "كلثوم", "بية", "بيه", "المولدي", "مولدي",
    "فرج", "وداد", "فوشيكة", "فوشيكه",
    "slimen", "sboui", "zina", "fadhila", "janet", "beji", "azza",
    "dalenda", "amani", "fatma", "houssem", "chokri", "faouzi",
    "kalthoum", "beya", "mouldi", "fraj", "wided", "fouchika",
}

CREDIT_RE = re.compile(
    r"g[eé]n[eé]rique|opening credits|closing credits|end credits|theme song",
    re.I,
)
DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")


def normalize_for_dedup(text: str) -> str:
    t = DIACRITICS_RE.sub("", text)
    t = re.sub(r"[^\w\s]", "", t).lower()
    return re.sub(r"\s+", " ", t).strip()


def contains_character_name(text: str) -> bool:
    norm = DIACRITICS_RE.sub("", text).lower()
    tokens = set(re.findall(r"[\w\u0600-\u06FF]+", norm))
    return any(tok in tokens or (tok.startswith("ال") and tok[2:] in tokens) for tok in BANNED_NAME_TOKENS)


def is_in_credit_scene(sec: float, credit_ranges: list[tuple[int, int]]) -> bool:
    return any(start <= sec <= end for start, end in credit_ranges)


def build_candidates(max_candidates: int = 500) -> list[dict]:
    seen: set[str] = set()
    by_speaker: dict[str, list[dict]] = {}

    for path in sorted(VERIFIED_DIR.glob("*.json")):
        with path.open("r", encoding="utf-8") as f:
            ep = json.load(f)

        credit_ranges = []
        for sc in ep.get("scenes", []):
            blob = " ".join([
                sc.get("title_fr", ""),
                sc.get("summary_fr", ""),
                sc.get("title_en", ""),
                sc.get("summary_en", ""),
            ])
            if CREDIT_RE.search(blob):
                credit_ranges.append((sc.get("start_sec", 0), sc.get("end_sec", 0)))

        code = ep.get("episode_code", "")
        video_id = ep.get("video_id", "")

        for line in ep.get("lines", []):
            speaker = (line.get("speaker") or "").strip()
            if speaker not in MAIN_CHARACTERS:
                continue

            text = (line.get("clean_text") or "").strip()
            if not text:
                continue

            words = text.split()
            if not (4 <= len(words) <= 18):
                continue

            if contains_character_name(text):
                continue

            start_sec = int((line.get("start_ms") or 0) // 1000)
            if is_in_credit_scene(start_sec, credit_ranges):
                continue

            dedup_key = normalize_for_dedup(text)
            if not dedup_key or dedup_key in seen:
                continue
            seen.add(dedup_key)

            by_speaker.setdefault(speaker, []).append({
                "id": f"{code}_{start_sec}_{len(seen)}",
                "quote": text,
                "speaker": speaker,
                "speaker_ar": MAIN_CHARACTERS[speaker],
                "code": code,
                "video": video_id,
                "sec": start_sec,
                "approved": False,
            })

    # Round-robin across speakers for balanced variety
    result: list[dict] = []
    speakers = sorted(by_speaker.keys(), key=lambda s: -len(by_speaker[s]))
    idx = 0
    while len(result) < max_candidates:
        added = False
        for sp in speakers:
            bucket = by_speaker[sp]
            if idx < len(bucket):
                result.append(bucket[idx])
                added = True
                if len(result) >= max_candidates:
                    break
        if not added:
            break
        idx += 1

    return result


def export_approved(review_path: Path, asset_path: Path) -> int:
    with review_path.open("r", encoding="utf-8") as f:
        rows = json.load(f)
    approved = [
        {
            "id": r["id"],
            "quote": r["quote"],
            "speaker": r["speaker"],
            "speaker_ar": r["speaker_ar"],
            "code": r["code"],
            "video": r["video"],
            "sec": r["sec"],
        }
        for r in rows
        if r.get("approved") is True
    ]
    asset_path.parent.mkdir(parents=True, exist_ok=True)
    with asset_path.open("w", encoding="utf-8") as f:
        json.dump(approved, f, ensure_ascii=False, indent=2)
    return len(approved)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build candidate quotes for Who Said It quiz.")
    parser.add_argument("--out", type=Path, default=DEFAULT_REVIEW_OUT)
    parser.add_argument("--limit", type=int, default=450)
    parser.add_argument("--export-approved", action="store_true")
    parser.add_argument("--asset-out", type=Path, default=DEFAULT_ASSET_OUT)
    args = parser.parse_args()

    if args.export_approved:
        count = export_approved(args.out, args.asset_out)
        print(f"Exported {count} approved quotes to {args.asset_out}")
        return

    candidates = build_candidates(args.limit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(candidates, f, ensure_ascii=False, indent=2)

    speaker_counts: dict[str, int] = {}
    for c in candidates:
        speaker_counts[c["speaker"]] = speaker_counts.get(c["speaker"], 0) + 1
    print(f"Wrote {len(candidates)} candidate quotes to {args.out}")
    print("Speaker distribution:", dict(sorted(speaker_counts.items(), key=lambda x: -x[1])))


if __name__ == "__main__":
    main()
