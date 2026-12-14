#!/usr/bin/env python3
"""Download YouTube auto-captions (ar-orig / ar, json3 format) for all episodes in manifest.json."""

import concurrent.futures
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.json"
RAW_DIR = ROOT / "data" / "raw_json3"
STATUS_PATH = ROOT / "data" / "download_status.json"


def find_existing_json3(video_id: str) -> Path | None:
    for suffix in (".ar-orig.json3", ".ar.json3"):
        p = RAW_DIR / f"{video_id}{suffix}"
        if p.exists() and p.stat().st_size > 100:
            return p
    return None


def download_one(ep: dict) -> dict:
    vid = ep["video_id"]
    ep_code = ep["episode_code"]
    existing = find_existing_json3(vid)
    if existing:
        return {"video_id": vid, "episode_code": ep_code, "status": "cached", "file": existing.name}

    out_tpl = str(RAW_DIR / f"{vid}.%(ext)s")
    url = ep["url"]

    for attempt in range(1, 4):
        cmd = [
            "yt-dlp",
            "--no-update",
            "--quiet",
            "--no-warnings",
            "--skip-download",
            "--write-auto-subs",
            "--write-subs",
            "--sub-langs",
            "ar-orig,ar",
            "--sub-format",
            "json3",
            "-o",
            out_tpl,
            url,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        found = find_existing_json3(vid)
        if found:
            # Prefer ar-orig; if both downloaded, keep ar-orig and remove duplicate ar to save space
            orig_p = RAW_DIR / f"{vid}.ar-orig.json3"
            ar_p = RAW_DIR / f"{vid}.ar.json3"
            if orig_p.exists() and ar_p.exists():
                ar_p.unlink()
                found = orig_p
            return {
                "video_id": vid,
                "episode_code": ep_code,
                "status": "downloaded",
                "file": found.name,
                "bytes": found.stat().st_size,
            }
        err = (res.stderr or res.stdout or "").strip()
        if "429" in err or "Too Many Requests" in err:
            time.sleep(5 * attempt)
        else:
            time.sleep(1.5 * attempt)

    return {
        "video_id": vid,
        "episode_code": ep_code,
        "status": "failed",
        "error": err[-300:] if err else "no json3 written",
    }


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    episodes = manifest["episodes"]

    # Reuse sample file if present
    sample = ROOT / "sample_v9MGD-KjCjU.ar-orig.json3"
    target = RAW_DIR / "v9MGD-KjCjU.ar-orig.json3"
    if sample.exists() and not target.exists():
        sample.replace(target)
    sample_ar = ROOT / "sample_v9MGD-KjCjU.ar.json3"
    if sample_ar.exists():
        sample_ar.unlink()

    max_workers = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    print(f"Downloading captions for {len(episodes)} episodes (workers={max_workers})...", flush=True)

    results = []
    done = 0
    failed = 0
    t0 = time.time()

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(download_one, ep): ep for ep in episodes}
        for fut in concurrent.futures.as_completed(future_map):
            r = fut.result()
            results.append(r)
            done += 1
            if r["status"] == "failed":
                failed += 1
                print(f"[{done:3d}/{len(episodes)}] FAIL {r['episode_code']} ({r['video_id']}): {r.get('error','')[:100]}", flush=True)
            elif done % 10 == 0 or done == len(episodes):
                elapsed = time.time() - t0
                print(f"[{done:3d}/{len(episodes)}] ok (failed={failed}, elapsed={elapsed:.1f}s)", flush=True)

    results.sort(key=lambda x: x["episode_code"])
    STATUS_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    ok_count = sum(1 for r in results if r["status"] in ("downloaded", "cached"))
    print(f"Finished: {ok_count}/{len(episodes)} transcripts available, {failed} failed.")


if __name__ == "__main__":
    main()
