#!/usr/bin/env python3
"""Parse playlist_meta.json into a clean structured data/manifest.json."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAYLIST_META = ROOT / "data" / "playlist_meta.json"
OUT_MANIFEST = ROOT / "data" / "manifest.json"

ARABIC_ORDINAL_MAP = [
    ("الحادية والثلاثون", 31),
    ("الواحدة والثلاثون", 31),
    ("الثلاثون", 30),
    ("التاسعة والعشرون", 29),
    ("الثامنة والعشرون", 28),
    ("السابعة والعشرون", 27),
    ("السادسة والعشرون", 26),
    ("الخامسة والعشرون", 25),
    ("الرابعة والعشرون", 24),
    ("الثالثة والعشرون", 23),
    ("الثانية والعشرون", 22),
    ("الحادية والعشرون", 21),
    ("الواحدة والعشرون", 21),
    ("العشرون", 20),
    ("التاسعة عشر", 19),
    ("الثامنة عشر", 18),
    ("السابعة عشر", 17),
    ("السادسة عشر", 16),
    ("الخامسة عشر", 15),
    ("الرابعة عشر", 14),
    ("الثالثة عشر", 13),
    ("الثانية عشر", 12),
    ("الحادية عشر", 11),
    ("العاشرة", 10),
    ("التاسعة", 9),
    ("الثامنة", 8),
    ("السابعة", 7),
    ("السادسة", 6),
    ("الخامسة", 5),
    ("الرابعة", 4),
    ("الثالثة", 3),
    ("الثانية", 2),
    ("الأولى", 1),
    ("الاولى", 1),
]


def parse_season_and_episode(title: str | None, playlist_index: int) -> tuple[int | None, int | None]:
    if not title:
        return None, None
    season_match = re.search(r"200[5-9]", title)
    if season_match:
        season = int(season_match.group(0))
    else:
        # Episodes 1-29 in this playlist without year in title belong to Season 2005
        season = 2005 if playlist_index <= 29 else None

    ep_num = None
    for phrase, num in ARABIC_ORDINAL_MAP:
        if phrase in title:
            ep_num = num
            break
    if ep_num is None:
        m = re.search(r"الحلقة\s*(\d+)", title)
        if m:
            ep_num = int(m.group(1))
    return season, ep_num


def main() -> None:
    raw = json.loads(PLAYLIST_META.read_text(encoding="utf-8"))
    entries = raw.get("entries", [])
    episodes = []
    unavailable = []

    for idx, entry in enumerate(entries, start=1):
        vid = entry.get("id")
        title = entry.get("title")
        duration = entry.get("duration")
        if not title or not duration:
            unavailable.append(
                {
                    "playlist_index": idx,
                    "video_id": vid,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "status": "unavailable",
                    "raw_title": title,
                }
            )
            continue

        season, ep_num = parse_season_and_episode(title, idx)
        # Fallback season inference from neighbors if missing
        if season is None and episodes:
            season = episodes[-1]["season"]

        ep_code = f"S{season}E{ep_num:02d}" if (season and ep_num) else f"P{idx:03d}"
        episodes.append(
            {
                "playlist_index": idx,
                "video_id": vid,
                "episode_code": ep_code,
                "season": season,
                "episode_number": ep_num,
                "title_ar": title.strip(),
                "duration_sec": int(duration),
                "url": f"https://www.youtube.com/watch?v={vid}",
                "status": "available",
            }
        )

    manifest = {
        "playlist_id": raw.get("id"),
        "playlist_title": raw.get("title"),
        "playlist_url": "https://www.youtube.com/playlist?list=PLGVCmnMvZA2_q2ee6Q2VSRiYfImKHwUhe",
        "total_entries": len(entries),
        "available_count": len(episodes),
        "unavailable_count": len(unavailable),
        "total_duration_sec": sum(e["duration_sec"] for e in episodes),
        "episodes": episodes,
        "unavailable": unavailable,
    }

    OUT_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    OUT_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {OUT_MANIFEST}")
    print(f"Available: {len(episodes)}, Unavailable: {len(unavailable)}")
    by_season = {}
    for e in episodes:
        by_season.setdefault(e["season"], []).append(e["episode_number"])
    for s in sorted(by_season, key=lambda x: x or 0):
        nums = sorted(n for n in by_season[s] if n is not None)
        missing = [n for n in range(1, max(nums) + 1) if n not in nums] if nums else []
        print(f"  Season {s}: {len(by_season[s])} eps (missing numbers: {missing})")
    unparsed = [e for e in episodes if e["episode_number"] is None]
    if unparsed:
        print("  Unparsed titles:", [(e["playlist_index"], e["title_ar"]) for e in unparsed])


if __name__ == "__main__":
    main()
