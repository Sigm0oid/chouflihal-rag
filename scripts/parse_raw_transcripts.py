#!/usr/bin/env python3
"""Parse raw YouTube json3 auto-captions into clean per-episode structured JSON files."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.json"
RAW_DIR = ROOT / "data" / "raw_json3"
PARSED_DIR = ROOT / "data" / "parsed"
REPORT_PATH = ROOT / "data" / "parse_report.json"

BRACKET_TAG_RE = re.compile(r"^[\[\(].*[\]\)]$")


def ms_to_ts(ms: int) -> str:
    total_sec = max(0, ms // 1000)
    h, rem = divmod(total_sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def find_raw_file(video_id: str) -> Path | None:
    for suffix in (".ar-orig.json3", ".ar.json3"):
        p = RAW_DIR / f"{video_id}{suffix}"
        if p.exists() and p.stat().st_size > 100:
            return p
    return None


def parse_json3(path: Path, duration_sec: int) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_lines = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        text = "".join(s.get("utf8", "") for s in segs)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        t_start = int(ev.get("tStartMs", 0))
        d_dur = int(ev.get("dDurationMs", 0))
        max_offset = max((int(s.get("tOffsetMs", 0)) for s in segs), default=0)
        speaker_change = any(bool(s.get("isSpeakerChange")) for s in segs)
        raw_lines.append(
            {
                "start_ms": t_start,
                "raw_dur_ms": d_dur,
                "last_word_ms": t_start + max_offset,
                "text": text,
                "speaker_change": speaker_change,
            }
        )

    raw_lines.sort(key=lambda x: x["start_ms"])

    lines = []
    max_ms = duration_sec * 1000
    for i, item in enumerate(raw_lines):
        start_ms = item["start_ms"]
        next_start = raw_lines[i + 1]["start_ms"] if i + 1 < len(raw_lines) else max_ms
        # Estimate true end of utterance: after last word offset + 600ms, bounded by next cue or raw_dur
        est_end = max(item["last_word_ms"] + 600, start_ms + 800)
        raw_end = start_ms + item["raw_dur_ms"] if item["raw_dur_ms"] > 0 else est_end
        end_ms = min(raw_end, next_start) if next_start > start_ms else min(raw_end, est_end)
        if end_ms <= start_ms:
            end_ms = min(max_ms, start_ms + 1000)

        txt = item["text"]
        is_tag = bool(BRACKET_TAG_RE.match(txt))
        lines.append(
            {
                "id": i + 1,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "start_ts": ms_to_ts(start_ms),
                "end_ts": ms_to_ts(end_ms),
                "raw_text": txt,
                "is_tag": is_tag,
                "speaker_change": item["speaker_change"],
            }
        )
    return lines


def main() -> None:
    PARSED_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    report = []
    missing = []
    total_lines = 0
    total_words = 0

    for ep in manifest["episodes"]:
        vid = ep["video_id"]
        ep_code = ep["episode_code"]
        raw_file = find_raw_file(vid)
        if not raw_file:
            missing.append({"episode_code": ep_code, "video_id": vid})
            continue

        lines = parse_json3(raw_file, ep["duration_sec"])
        speech_lines = [l for l in lines if not l["is_tag"]]
        words = sum(len(l["raw_text"].split()) for l in speech_lines)
        total_lines += len(lines)
        total_words += words

        last_ts_sec = (lines[-1]["end_ms"] / 1000.0) if lines else 0.0
        coverage_pct = round(100.0 * last_ts_sec / ep["duration_sec"], 1) if ep["duration_sec"] else 0.0

        out_obj = {
            **ep,
            "source_file": raw_file.name,
            "line_count": len(lines),
            "speech_line_count": len(speech_lines),
            "word_count": words,
            "coverage_pct": coverage_pct,
            "lines": lines,
        }
        out_path = PARSED_DIR / f"{ep_code}_{vid}.json"
        out_path.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2), encoding="utf-8")

        report.append(
            {
                "episode_code": ep_code,
                "video_id": vid,
                "duration_sec": ep["duration_sec"],
                "line_count": len(lines),
                "speech_line_count": len(speech_lines),
                "word_count": words,
                "coverage_pct": coverage_pct,
            }
        )

    summary = {
        "parsed_episodes": len(report),
        "missing_episodes": missing,
        "total_lines": total_lines,
        "total_words": total_words,
        "low_coverage": [r for r in report if r["coverage_pct"] < 80 or r["speech_line_count"] < 150],
        "episodes": report,
    }
    REPORT_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Parsed {len(report)}/{len(manifest['episodes'])} episodes")
    print(f"Total lines: {total_lines:,}, Total words: {total_words:,}")
    print(f"Missing: {len(missing)}, Low coverage: {len(summary['low_coverage'])}")
    if summary["low_coverage"]:
        for r in summary["low_coverage"]:
            print("  LOW:", r)


if __name__ == "__main__":
    main()
