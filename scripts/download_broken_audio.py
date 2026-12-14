#!/usr/bin/env python3
"""Download low-bitrate audio (format 139, ~11MB/ep) for episodes with broken YouTube captions."""

import concurrent.futures
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUCKETS_PATH = ROOT / "data" / "episode_buckets.json"
AUDIO_DIR = ROOT / "data" / "audio"
YTDLP = str(ROOT / "bin" / "yt-dlp")
DENO = f"deno:{ROOT / 'bin' / 'deno'}"


def download_one(ep: dict) -> dict:
    stem = f"{ep['episode_code']}_{ep['video_id']}"
    # Check if already downloaded
    for ext in (".m4a", ".webm", ".opus", ".mp4"):
        p = AUDIO_DIR / f"{stem}{ext}"
        if p.exists() and p.stat().st_size > 100_000:
            return {"stem": stem, "status": "cached", "file": p.name, "bytes": p.stat().st_size}

    out_tpl = str(AUDIO_DIR / f"{stem}.%(ext)s")
    last_err = ""
    for attempt in range(1, 4):
        cmd = [
            YTDLP,
            "--no-update",
            "--quiet",
            "--no-warnings",
            "--js-runtimes",
            DENO,
            "-f",
            "139/249/bestaudio",
            "-o",
            out_tpl,
            ep["url"],
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        for ext in (".m4a", ".webm", ".opus", ".mp4"):
            p = AUDIO_DIR / f"{stem}{ext}"
            if p.exists() and p.stat().st_size > 100_000:
                return {"stem": stem, "status": "downloaded", "file": p.name, "bytes": p.stat().st_size}
        last_err = (res.stderr or res.stdout or "").strip()
        time.sleep(2 * attempt)

    return {"stem": stem, "status": "failed", "error": last_err[-200:]}


def main() -> None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    buckets = json.loads(BUCKETS_PATH.read_text(encoding="utf-8"))
    eps = buckets["needs_audio"]
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    print(f"Downloading audio for {len(eps)} episodes (workers={workers})...", flush=True)

    done = 0
    failed = 0
    total_bytes = 0
    t0 = time.time()
    results = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(download_one, ep): ep for ep in eps}
        for fut in concurrent.futures.as_completed(futs):
            r = fut.result()
            results.append(r)
            done += 1
            total_bytes += r.get("bytes", 0)
            if r["status"] == "failed":
                failed += 1
                print(f"[{done:2d}/{len(eps)}] FAIL {r['stem']}: {r.get('error','')}", flush=True)
            elif done % 10 == 0 or done == len(eps):
                print(
                    f"[{done:2d}/{len(eps)}] ok (failed={failed}, {total_bytes/1e6:.1f} MB, {time.time()-t0:.1f}s)",
                    flush=True,
                )

    (ROOT / "data" / "audio_download_status.json").write_text(
        json.dumps(sorted(results, key=lambda x: x["stem"]), indent=2), encoding="utf-8"
    )
    print(f"Done: {done - failed}/{len(eps)} audio files ready ({total_bytes/1e6:.1f} MB).")


if __name__ == "__main__":
    main()
