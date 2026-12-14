"""Workflow script: verify & fix Tunisian+French transcripts and extract scenes for the 31 full-caption episodes."""

import json
import time
from pathlib import Path

ROOT = Path("/usr/local/google/home/hamzarhibi/Desktop/choufli_hal")
BUCKETS_PATH = ROOT / "data" / "episode_buckets.json"
PARSED_DIR = ROOT / "data" / "parsed"
CACHE_DIR = ROOT / "data" / "good_cache"
VERIFIED_DIR = ROOT / "data" / "verified"

SLICE_SIZE = 200
WAVE_SIZE = 16

SLICE_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "speaker": {"type": "string"},
                    "clean_text": {"type": "string"},
                },
                "required": ["id", "speaker", "clean_text"],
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


def build_prompt(ep: dict, slice_idx: int, total_slices: int, slice_lines: list[dict]) -> str:
    formatted = "\n".join(
        f"{l['id']}|{l['start_ms']//1000}|{l['start_ts']}|{l['raw_text']}" for l in slice_lines
    )
    t_start = slice_lines[0]["start_ts"]
    t_end = slice_lines[-1]["end_ts"]
    return f"""You are verifying and correcting YouTube Arabic auto-captions for the iconic Tunisian sitcom "Choufli Hal" (شوفلي حل).
Episode: {ep['episode_code']} ({ep['title_ar']}) — Slice {slice_idx + 1}/{total_slices} ({t_start} to {t_end}).

Known recurring characters (use these EXACT canonical English names in speaker & characters fields):
Slimen (سليمان - psychotherapist, calls mother أمي, Sboui calls him سيدي خويا),
Sboui (السبوعي - Slimen's brother & clinic receptionist, ASR often mishears as اسبوعي/الأسبوعي),
Zina (زينة/زينب - Slimen's wife),
Fadhila (فضيلة - Slimen & Sboui's mother),
Janet (جنات / خالتي جنات / خالتك جنات - Fadhila's sister, fortune teller عرافة, ASR often mishears as خك جنات/جاوخ جنات),
Beji (الباجي / الباجي ماتريكس - local handyman/electrician/plumber/fixer),
Azza (عزة - Janet's daughter, Sboui's love interest/wife),
Dalenda (دلندة / ددو - Slimen's clinic secretary),
Amani (أماني - Slimen's older daughter),
Fatma (فاطمة - Slimen's younger daughter),
Houssem (حسام), Chokri (شكري), Faouzi (فوزي), Kalthoum (كلثوم), Beya (بية), Mouldi (المولدي), Fraj (فرج), Wided (وداد), or Patient/Client/Guest/Unknown.

Instructions:
1. Return EVERY line ID provided below (do not drop or merge IDs!).
2. Fix all YouTube ASR mistakes into authentic Tunisian Arabic dialect (الدارجة التونسية) in Arabic script. Do NOT turn Tunisian dialect into Modern Standard Arabic.
3. Convert phonetically transliterated French greetings, medical, technical, and everyday French terms into proper French spelling (Latin script) inline where spoken (e.g., كابينيه -> cabinet, رونديفو -> rendez-vous, بادي تو -> pas du tout, توت سويت -> tout de suite, مادموزال -> mademoiselle, بونجور -> bonjour, بيبليسيتي -> publicité, أوردونونس -> ordonnance, دكتور -> docteur, كومبرومي -> comprimé, سيرو -> sirop, بروبلام -> problème, داكور -> d'accord, ميرسي -> merci, مادام -> madame, موسيو -> monsieur, تريسيتي -> électricité / تريسيتي). Fix mangled character names (اسبوعي -> السبوعي, خك جنات -> خالتك جنات, etc.).
4. Infer the speaker for each line from context & catchphrases (use "Unknown" only when genuinely unclear).
5. Segment this slice into logical scenes/discussions with accurate start_sec and end_sec (in episode seconds, matching the second column below), rich English title & detailed 2-3 sentence summary (mentioning specific objects, repairs, jokes, topics, conflicts so someone searching e.g. "Beji fixing lighting in Slimen house" finds it immediately!), French title & summary, canonical characters list, location, and 8-15 multilingual search tags (English + French + Tunisian Arabic + Franco-Tunisian Arabizi).
6. Call finish with the JSON object. Do not read or write any files.

Lines (format: id|seconds|MM:SS|raw_asr_text):
{formatted}"""


async def process_slice(task: dict) -> dict:
    out_file = Path(task["cache_file"])
    if out_file.exists():
        return {"ok": True, "cached": True, "key": task["key"]}
    try:
        res = await agent(
            task["prompt"],
            schema=SLICE_SCHEMA,
            role=f"Verify {task['key']}",
            model="flash",
        )
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "cached": False, "key": task["key"], "lines": len(res["lines"]), "scenes": len(res["scenes"])}
    except Exception as e:
        return {"ok": False, "key": task["key"], "error": str(e)[:300]}


def merge_episode(ep: dict, parsed: dict) -> bool:
    stem = f"{ep['episode_code']}_{ep['video_id']}"
    ep_cache = CACHE_DIR / stem
    speech_lines = [l for l in parsed["lines"] if not l.get("is_tag")]
    num_slices = (len(speech_lines) + SLICE_SIZE - 1) // SLICE_SIZE

    fixed_by_id = {}
    all_scenes = []
    for idx in range(num_slices):
        sf = ep_cache / f"slice_{idx:02d}.json"
        if not sf.exists():
            return False
        sdata = json.loads(sf.read_text(encoding="utf-8"))
        for fl in sdata.get("lines", []):
            fixed_by_id[int(fl["id"])] = fl
        all_scenes.extend(sdata.get("scenes", []))

    merged_lines = []
    for l in speech_lines:
        lid = int(l["id"])
        fl = fixed_by_id.get(lid)
        merged_lines.append(
            {
                "id": lid,
                "start_ms": l["start_ms"],
                "end_ms": l["end_ms"],
                "start_ts": l["start_ts"],
                "end_ts": l["end_ts"],
                "speaker": (fl.get("speaker") if fl else "") or "Unknown",
                "clean_text": (fl.get("clean_text") if fl else "") or l["raw_text"],
                "raw_text": l["raw_text"],
            }
        )

    all_scenes.sort(key=lambda s: int(s.get("start_sec", 0)))
    for i, sc in enumerate(all_scenes, start=1):
        sc["scene_num"] = i

    all_chars = list(
        dict.fromkeys(
            c
            for sc in all_scenes
            for c in sc.get("characters", [])
            if c and c != "Unknown"
        )
    )

    ep_summary_en = " ".join(sc.get("title_en", "") for sc in all_scenes[:8])
    ep_summary_fr = " ".join(sc.get("title_fr", "") for sc in all_scenes[:8] if sc.get("title_fr"))

    verified = {
        "episode_code": ep["episode_code"],
        "video_id": ep["video_id"],
        "season": ep["season"],
        "episode_number": ep["episode_number"],
        "title_ar": ep["title_ar"],
        "duration_sec": ep["duration_sec"],
        "url": ep["url"],
        "source": "youtube_captions_verified",
        "episode_summary_en": ep_summary_en,
        "episode_summary_fr": ep_summary_fr,
        "characters": all_chars,
        "scenes": all_scenes,
        "lines": merged_lines,
    }
    VERIFIED_DIR.mkdir(parents=True, exist_ok=True)
    (VERIFIED_DIR / f"{stem}.json").write_text(
        json.dumps(verified, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return True


phase("Prepare 31 good-caption episodes")
buckets = json.loads(BUCKETS_PATH.read_text(encoding="utf-8"))
good_eps = buckets["good_captions"]

tasks = []
parsed_map = {}
for ep in good_eps:
    stem = f"{ep['episode_code']}_{ep['video_id']}"
    parsed = json.loads((PARSED_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    parsed_map[stem] = (ep, parsed)
    speech_lines = [l for l in parsed["lines"] if not l.get("is_tag")]
    slices = [speech_lines[i : i + SLICE_SIZE] for i in range(0, len(speech_lines), SLICE_SIZE)]
    for idx, sl in enumerate(slices):
        cache_file = CACHE_DIR / stem / f"slice_{idx:02d}.json"
        if not cache_file.exists():
            tasks.append(
                {
                    "key": f"{ep['episode_code']}#{idx+1}/{len(slices)}",
                    "cache_file": str(cache_file),
                    "prompt": build_prompt(ep, idx, len(slices), sl),
                }
            )

log(f"Total pending slices across {len(good_eps)} episodes: {len(tasks)}")

phase("Verify Tunisian+French captions in parallel waves")
t0 = time.time()
failed_tasks = []
for w_start in range(0, len(tasks), WAVE_SIZE):
    wave = tasks[w_start : w_start + WAVE_SIZE]
    wave_num = w_start // WAVE_SIZE + 1
    total_waves = (len(tasks) + WAVE_SIZE - 1) // WAVE_SIZE
    log(f"Wave {wave_num}/{total_waves}: launching {len(wave)} slices...")
    res_list = await parallel(wave, process_slice)
    ok_n = sum(1 for r in res_list if r["ok"])
    fail_n = len(res_list) - ok_n
    for r, t in zip(res_list, wave):
        if not r["ok"]:
            failed_tasks.append((t, r.get("error", "")))
    log(f"Wave {wave_num}/{total_waves} done: {ok_n} ok, {fail_n} failed ({time.time()-t0:.1f}s elapsed)")

if failed_tasks:
    phase("Retry failed slices")
    log(f"Retrying {len(failed_tasks)} failed slices...")
    retry_list = [t for t, _ in failed_tasks]
    retry_res = await parallel(retry_list, process_slice)
    still_failed = [r for r in retry_res if not r["ok"]]
    log(f"Retry complete: {len(retry_res) - len(still_failed)} recovered, {len(still_failed)} still failed")

phase("Merge verified episodes")
merged = 0
incomplete = []
for stem, (ep, parsed) in parsed_map.items():
    if merge_episode(ep, parsed):
        merged += 1
    else:
        incomplete.append(stem)

summary = {
    "verified_episodes": merged,
    "total_good_episodes": len(good_eps),
    "incomplete": incomplete,
    "elapsed_sec": round(time.time() - t0, 1),
}
log(f"Merged {merged}/{len(good_eps)} good-caption episodes in {summary['elapsed_sec']}s")
print(json.dumps(summary, indent=2))
