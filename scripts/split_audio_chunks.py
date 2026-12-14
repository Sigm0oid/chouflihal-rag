#!/usr/bin/env python3
"""Split downloaded audio files into 6-minute 32kbps mono MP3 chunks for fast transcription."""

import concurrent.futures
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIO_DIR = ROOT / "data" / "audio"
CHUNKS_DIR = ROOT / "data" / "audio_chunks"
CHUNK_SEC = 360  # 6 minutes per chunk (~1.4 MB each)


def split_one(audio_file: Path) -> dict:
    stem = audio_file.stem
    out_dir = CHUNKS_DIR / stem
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(out_dir.glob("chunk_*.mp3"))
    if existing and all(p.stat().st_size > 10_000 for p in existing):
        return {"stem": stem, "status": "cached", "chunks": len(existing)}

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(audio_file),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "32k",
        "-f",
        "segment",
        "-segment_time",
        str(CHUNK_SEC),
        str(out_dir / "chunk_%02d.mp3"),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    chunks = sorted(out_dir.glob("chunk_*.mp3"))
    if res.returncode != 0 or not chunks:
        return {"stem": stem, "status": "failed", "error": res.stderr[-200:]}
    return {"stem": stem, "status": "split", "chunks": len(chunks)}


def main() -> None:
    CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in AUDIO_DIR.iterdir() if p.is_file() and p.suffix in (".m4a", ".webm", ".opus", ".mp4"))
    t0 = time.time()
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for r in pool.map(split_one, files):
            results.append(r)
    total_chunks = sum(r.get("chunks", 0) for r in results)
    failed = [r for r in results if r["status"] == "failed"]
    print(f"Split {len(results)} audio files into {total_chunks} chunks in {time.time()-t0:.1f}s (failed={len(failed)})")
    if failed:
        for f in failed:
            print("  FAIL:", f)


if __name__ == "__main__":
    main()
