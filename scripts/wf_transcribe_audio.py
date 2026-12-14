"""Workflow script: transcribe 6-minute audio chunks in Tunisian dialect + French and extract scenes for broken-caption episodes."""

import json
import time
from pathlib import Path

ROOT = Path("/usr/local/google/home/hamzarhibi/Desktop/choufli_hal")
BUCKETS_PATH = ROOT / "data" / "episode_buckets.json"
CHUNKS_DIR = ROOT / "data" / "audio_chunks"
CACHE_DIR = ROOT / "data" / "chunk_cache"
VERIFIED_DIR = ROOT / "data" / "verified"

CHUNK_SEC = 360
WAVE_SIZE = int(args.get("wave_size", 20)) if isinstance(args, dict) else 20
SEASONS_FILTER = args.get("seasons") if isinstance(args, dict) else None  # optional list of ints e.g. [2005, 2006]

CHUNK_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_sec": {"type": "integer"},
                    "end_sec": {"type": "integer"},
                    "speaker": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["start_sec", "end_sec", "speaker", "text"],
            },
        },
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_sec": {"type": "integer"},
                    "end_sec": {"type": "integer"},
                    "title_en": {"type": "string"},
                    "title_fr": {"type": "string"},
                    "summary_en": {"type": "string"},
                    "summary_fr": {"type": "string"},
                    "characters": {"type": "array", "items": {"type": "string"}},
                    "location": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": [
                    "start_sec",
                    "end_sec",
                    "title_en",
                    "summary_en",
                    "characters",
                    "location",
                    "tags",
                ],
            },
        },
    },
    "required": ["lines", "scenes"],
}


def sec_to_ts(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def build_prompt(ep: dict, chunk_idx: int, total_chunks: int, chunk_path: Path) -> str:
    abs_start = sec_to_ts(chunk_idx * CHUNK_SEC)
    abs_end = sec_to_ts(min(ep["duration_sec"], (chunk_idx + 1) * CHUNK_SEC))
    return f"""Transcribe this Tunisian sitcom audio chunk from "Choufli Hal" ({ep['episode_code']} - {ep['title_ar']}, chunk {chunk_idx+1}/{total_chunks}, covering episode timestamps {abs_start} to {abs_end}).

FIRST call read_file on: {chunk_path}

Known recurring characters (use these EXACT canonical English names in speaker & characters fields):
Slimen (سليمان - psychotherapist, husband of Zina, son of Fadhila),
Sboui (السبوعي - Slimen's brother & clinic receptionist, calls Slimen سيدي خويا),
Zina (زينة/زينب - Slimen's wife),
Fadhila (فضيلة - Slimen & Sboui's mother),
Janet (جنات / خالتي جنات - Fadhila's sister, fortune teller),
Beji (الباجي / الباجي ماتريكس - local handyman/electrician/plumber/fixer),
Azza (عزة - Janet's daughter, Sboui's wife/fiancée),
Dalenda (دلندة / ددو - Slimen's secretary),
Amani (أماني - Slimen's older daughter),
Fatma (فاطمة - Slimen's younger daughter),
Houssem (حسام), Chokri (شكري), Faouzi (فوزي), Kalthoum (كلثوم), Beya (بية), Mouldi (المولدي), Fraj (فرج), Wided (وداد), or Patient/Client/Guest/Unknown.

Transcription & indexing rules:
1. Transcribe ALL spoken dialogue verbatim in authentic Tunisian Arabic dialect (الدارجة التونسية) in Arabic script. Do NOT convert Tunisian dialect to Modern Standard Arabic.
2. Write French greetings, medical, technical, and everyday French words/phrases in proper French spelling (Latin script) inline where spoken (e.g., Bonjour, docteur, cabinet, rendez-vous, pas du tout, tout de suite, ordonnance, mademoiselle, madame, monsieur, publicité, d'accord, merci, problème, électricité, psychiatre, psychothérapeute, etc.).
3. Use timestamps in seconds RELATIVE TO THE START OF THIS AUDIO CHUNK (0 to {CHUNK_SEC}). Keep lines 1-2 utterances (3-12 seconds each) for accurate short-clip cutting.
4. Segment this chunk into logical scenes/discussions with start_sec and end_sec (relative to this chunk, 0 to {CHUNK_SEC}), rich English title & detailed 2-3 sentence summary (mentioning specific actions, objects, repairs, jokes, topics so queries like "Beji fixing lighting in Slimen house" find it immediately!), French title & summary, canonical characters list, location, and 8-15 multilingual search tags (English + French + Tunisian Arabic + Franco-Tunisian Arabizi).
5. Call finish with the JSON result. Do not write any files."""


async def process_chunk(task: dict) -> dict:
    out_file = Path(task["cache_file"])
    if out_file.exists():
        return {"ok": True, "cached": True, "key": task["key"]}
    try:
        res = await agent(
            task["prompt"],
            schema=CHUNK_SCHEMA,
            role=f"Transcribe {task['key']}",
            model="flash",
        )
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "cached": False, "key": task["key"], "lines": len(res["lines"]), "scenes": len(res["scenes"])}
    except Exception as e:
        return {"ok": False, "key": task["key"], "error": str(e)[:300]}


def merge_audio_episode(ep: dict) -> bool:
    stem = f"{ep['episode_code']}_{ep['video_id']}"
    chunk_files = sorted((CHUNKS_DIR / stem).glob("chunk_*.mp3"))
    if not chunk_files:
        return False

    ep_cache = CACHE_DIR / stem
    all_lines = []
    all_scenes = []
    line_id = 1

    for idx, _ in enumerate(chunk_files):
        cf = ep_cache / f"chunk_{idx:02d}.json"
        if not cf.exists():
            return False
        cdata = json.loads(cf.read_text(encoding="utf-8"))
        offset = idx * CHUNK_SEC

        for l in cdata.get("lines", []):
            st = max(0, int(l.get("start_sec", 0))) + offset
            en = max(st + 1, int(l.get("end_sec", st + 2)) + offset)
            # Guard against model accidentally outputting absolute timestamps on chunk > 0
            if idx > 0 and int(l.get("start_sec", 0)) >= offset - 15:
                st = int(l.get("start_sec", 0))
                en = max(st + 1, int(l.get("end_sec", st + 2)))
            st = min(st, ep["duration_sec"])
            en = min(max(en, st + 1), ep["duration_sec"])
            txt = (l.get("text") or "").strip()
            if not txt:
                continue
            all_lines.append(
                {
                    "id": line_id,
                    "start_ms": st * 1000,
                    "end_ms": en * 1000,
                    "start_ts": sec_to_ts(st),
                    "end_ts": sec_to_ts(en),
                    "speaker": l.get("speaker") or "Unknown",
                    "clean_text": txt,
                    "raw_text": "",
                }
            )
            line_id += 1

        for sc in cdata.get("scenes", []):
            raw_st = max(0, int(sc.get("start_sec", 0)))
            raw_en = max(raw_st + 1, int(sc.get("end_sec", raw_st + 10)))
            if idx > 0 and raw_st >= offset - 15:
                st, en = raw_st, raw_en
            else:
                st, en = raw_st + offset, raw_en + offset
            st = min(st, ep["duration_sec"])
            en = min(max(en, st + 1), ep["duration_sec"])
            all_scenes.append(
                {
                    "start_sec": st,
                    "end_sec": en,
                    "title_en": sc.get("title_en", ""),
                    "title_fr": sc.get("title_fr", ""),
                    "summary_en": sc.get("summary_en", ""),
                    "summary_fr": sc.get("summary_fr", ""),
                    "characters": sc.get("characters", []),
                    "location": sc.get("location", ""),
                    "tags": sc.get("tags", []),
                }
            )

    all_lines.sort(key=lambda x: x["start_ms"])
    for i, l in enumerate(all_lines, start=1):
        l["id"] = i

    all_scenes.sort(key=lambda s: s["start_sec"])
    for i, sc in enumerate(all_scenes, start=1):
        sc["scene_num"] = i

    all_chars = list(
        dict.fromkeys(
            c for sc in all_scenes for c in sc.get("characters", []) if c and c != "Unknown"
        )
    )

    verified = {
        "episode_code": ep["episode_code"],
        "video_id": ep["video_id"],
        "season": ep["season"],
        "episode_number": ep["episode_number"],
        "title_ar": ep["title_ar"],
        "duration_sec": ep["duration_sec"],
        "url": ep["url"],
        "source": "audio_transcribed",
        "episode_summary_en": " ".join(sc.get("title_en", "") for sc in all_scenes[:8]),
        "episode_summary_fr": " ".join(sc.get("title_fr", "") for sc in all_scenes[:8] if sc.get("title_fr")),
        "characters": all_chars,
        "scenes": all_scenes,
        "lines": all_lines,
    }
    VERIFIED_DIR.mkdir(parents=True, exist_ok=True)
    (VERIFIED_DIR / f"{stem}.json").write_text(
        json.dumps(verified, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return True


phase("Collect pending audio chunks")
buckets = json.loads(BUCKETS_PATH.read_text(encoding="utf-8"))
audio_eps = buckets["needs_audio"]
if SEASONS_FILTER:
    audio_eps = [e for e in audio_eps if e["season"] in SEASONS_FILTER]

tasks = []
for ep in audio_eps:
    stem = f"{ep['episode_code']}_{ep['video_id']}"
    cdir = CHUNKS_DIR / stem
    chunk_files = sorted(cdir.glob("chunk_*.mp3"))
    for idx, cf in enumerate(chunk_files):
        cache_file = CACHE_DIR / stem / f"chunk_{idx:02d}.json"
        if not cache_file.exists():
            tasks.append(
                {
                    "key": f"{ep['episode_code']}c{idx:02d}/{len(chunk_files)}",
                    "cache_file": str(cache_file),
                    "prompt": build_prompt(ep, idx, len(chunk_files), cf),
                }
            )

log(f"Target episodes: {len(audio_eps)}, pending audio chunks: {len(tasks)}, wave_size={WAVE_SIZE}")

phase("Transcribe audio chunks in parallel waves")
t0 = time.time()
failed_tasks = []
for w_start in range(0, len(tasks), WAVE_SIZE):
    wave = tasks[w_start : w_start + WAVE_SIZE]
    wave_num = w_start // WAVE_SIZE + 1
    total_waves = (len(tasks) + WAVE_SIZE - 1) // WAVE_SIZE
    log(f"Wave {wave_num}/{total_waves}: launching {len(wave)} chunks...")
    res_list = await parallel(wave, process_chunk)
    ok_n = sum(1 for r in res_list if r["ok"])
    fail_n = len(res_list) - ok_n
    for r, t in zip(res_list, wave):
        if not r["ok"]:
            failed_tasks.append((t, r.get("error", "")))
    log(f"Wave {wave_num}/{total_waves} done: {ok_n} ok, {fail_n} failed ({time.time()-t0:.1f}s elapsed)")

if failed_tasks:
    phase("Retry failed chunks")
    log(f"Retrying {len(failed_tasks)} failed chunks...")
    retry_res = await parallel([t for t, _ in failed_tasks], process_chunk)
    still_failed = [r for r in retry_res if not r["ok"]]
    log(f"Retry complete: {len(retry_res) - len(still_failed)} recovered, {len(still_failed)} still failed")

phase("Merge transcribed episodes")
merged = 0
incomplete = []
for ep in audio_eps:
    if merge_audio_episode(ep):
        merged += 1
    else:
        incomplete.append(ep["episode_code"])

summary = {
    "transcribed_episodes": merged,
    "target_episodes": len(audio_eps),
    "incomplete": incomplete,
    "elapsed_sec": round(time.time() - t0, 1),
}
log(f"Merged {merged}/{len(audio_eps)} audio-transcribed episodes in {summary['elapsed_sec']}s")
print(json.dumps(summary, indent=2))
