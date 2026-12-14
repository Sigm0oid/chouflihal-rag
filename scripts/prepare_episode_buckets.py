#!/usr/bin/env python3
"""Split the 102 parsed episodes into 'good_captions' (>=1000 words) and 'needs_audio' (<1000 words)."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT_PATH = ROOT / "data" / "parse_report.json"
MANIFEST_PATH = ROOT / "data" / "manifest.json"
BUCKETS_PATH = ROOT / "data" / "episode_buckets.json"


def main() -> None:
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    meta_by_vid = {e["video_id"]: e for e in manifest["episodes"]}

    good = []
    needs_audio = []
    for ep in report["episodes"]:
        entry = {**meta_by_vid[ep["video_id"]], **ep}
        if ep["word_count"] >= 1000:
            good.append(entry)
        else:
            needs_audio.append(entry)

    good.sort(key=lambda x: x["episode_code"])
    needs_audio.sort(key=lambda x: x["episode_code"])

    out = {
        "good_captions_count": len(good),
        "needs_audio_count": len(needs_audio),
        "good_captions": good,
        "needs_audio": needs_audio,
    }
    BUCKETS_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Good captions: {len(good)} episodes")
    print(f"Needs audio transcription: {len(needs_audio)} episodes ({sum(e['duration_sec'] for e in needs_audio)/3600:.1f} hrs)")


if __name__ == "__main__":
    main()
