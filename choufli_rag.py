#!/usr/bin/env python3
"""Choufli Hal Transcript RAG & Exact Short Clip Finder CLI.

Usage:
  python3 choufli_rag.py search "baji is fixing lighting in Slimen house"
  python3 choufli_rag.py search "الباجي يصلح في الضو" --top 5
  python3 choufli_rag.py search "psychothérapeute" --mode lines
  python3 choufli_rag.py clip S2005E01 01:08 02:18 --out clips/slimen_morning.mp4
  python3 choufli_rag.py transcript S2005E01 --start 01:00 --end 04:00
  python3 choufli_rag.py episodes --season 2005
  python3 choufli_rag.py stats
"""

import argparse
import json
import math
import re
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from choufli_hal_domain import (  # noqa: E402
    CHARACTERS,
    CONCEPT_EXPANSIONS,
    build_alias_lookup,
    normalize_arabic,
)

DB_PATH = ROOT / "data" / "choufli_hal_rag.db"
TFIDF_PATH = ROOT / "data" / "scene_tfidf.npz"
YTDLP = ROOT / "bin" / "yt-dlp"
DENO = ROOT / "bin" / "deno"

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "to", "for",
    "of", "and", "or", "with", "about", "from", "by", "as", "into", "that", "this",
    "it", "its", "he", "she", "they", "his", "her", "their", "when", "where", "who",
    "what", "how", "scene", "episode", "clip", "short", "part", "moment", "discussion",
    "go", "goes", "going", "went", "gets", "get", "has", "have", "had", "be", "been", "does", "do",
    "someone", "something", "while", "him", "them", "himself", "herself",
    "le", "la", "les", "un", "une", "des", "du", "de", "et", "ou", "en", "dans", "sur",
    "avec", "pour", "par", "est", "sont", "qui", "que", "au", "aux", "chez",
    "في", "من", "على", "عن", "الي", "إلى", "و", "او", "أو", "اللي", "لي", "متاع", "تاع", "يا",
}

ALIAS_LOOKUP = build_alias_lookup()


def sec_to_ts(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_ts_to_sec(ts: str) -> int:
    ts = ts.strip()
    if ts.isdigit():
        return int(ts)
    parts = [int(p) for p in ts.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    raise ValueError(f"Invalid timestamp: {ts}")


def fts_escape(term: str) -> str:
    clean = re.sub(r"[^\w\u0600-\u06FF]", "", term)
    return f'"{clean}"' if clean else ""


def analyze_query(query: str) -> dict:
    """Extract canonical characters, concept groups, and expanded search terms."""
    norm = normalize_arabic(query)
    raw_tokens = [t for t in norm.split() if len(t) >= 2 and t not in STOPWORDS]

    matched_chars = []
    concept_groups: list[tuple[str, list[str]]] = []
    used_tokens = set()

    # Check 2-word character aliases first (e.g. "baji matrix", "khalti janet")
    for i in range(len(raw_tokens) - 1):
        bigram = f"{raw_tokens[i]} {raw_tokens[i+1]}"
        if bigram in ALIAS_LOOKUP:
            canon, terms = ALIAS_LOOKUP[bigram]
            if canon not in matched_chars:
                matched_chars.append(canon)
                concept_groups.append((f"char:{canon}", terms))
            used_tokens.add(i)
            used_tokens.add(i + 1)

    for i, tok in enumerate(raw_tokens):
        if i in used_tokens:
            continue
        if tok in ALIAS_LOOKUP:
            canon, terms = ALIAS_LOOKUP[tok]
            if canon not in matched_chars:
                matched_chars.append(canon)
                concept_groups.append((f"char:{canon}", terms))
            continue

        group_terms = [tok]
        # Light English stemming so "repairs"/"fixed"/"argues" hit the same expansions
        stem_cands = [tok]
        for suf in ("ing", "ies", "es", "ed", "s"):
            if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                base = tok[: -len(suf)]
                stem_cands += [base, base + "e", base + "y", base + "ing"]
        exp_key = next((c for c in stem_cands if c in CONCEPT_EXPANSIONS), None)
        if exp_key:
            group_terms.append(exp_key)
            group_terms.extend(CONCEPT_EXPANSIONS[exp_key])
        else:
            # Also check reverse expansion (e.g. Arabic/French query word inside expansion lists)
            for key, exps in CONCEPT_EXPANSIONS.items():
                norm_exps = [normalize_arabic(x) for x in exps]
                if tok in norm_exps or tok == key:
                    group_terms.append(key)
                    group_terms.extend(exps[:10])
                    break
        dedup = list(dict.fromkeys(normalize_arabic(t) for t in group_terms if t))
        concept_groups.append((tok, [t for t in dedup if t]))

    all_terms = []
    for _, grp in concept_groups:
        all_terms.extend(grp)
    all_terms = list(dict.fromkeys(all_terms))

    return {
        "original": query,
        "norm": norm,
        "tokens": raw_tokens,
        "characters": matched_chars,
        "concept_groups": concept_groups,
        "expanded_terms": all_terms,
    }


def build_fts_or_query(terms: list[str], max_terms: int = 40) -> str:
    escaped = []
    for t in terms[:max_terms]:
        e = fts_escape(t)
        if e and e not in escaped:
            escaped.append(e)
    return " OR ".join(escaped)


def tfidf_search_scenes(expanded_text: str, top_k: int = 40) -> list[tuple[int, float]]:
    if not TFIDF_PATH.exists():
        return []
    npz = np.load(TFIDF_PATH, allow_pickle=True)
    scene_ids = npz["scene_ids"]
    vocab_arr = npz["vocab"]
    idf = npz["idf"]
    indptr = npz["indptr"]
    indices = npz["indices"]
    data = npz["data"]

    vocab = {str(tok): i for i, tok in enumerate(vocab_arr)}

    # Build query features (words + 3/4 char n-grams)
    norm = normalize_arabic(expanded_text)
    words = [w for w in norm.split() if len(w) >= 2]
    feats = list(words)
    for w in words:
        if len(w) >= 4:
            padded = f"<{w}>"
            for n in (3, 4):
                for i in range(len(padded) - n + 1):
                    feats.append(f"c{n}:{padded[i:i+n]}")
    tf = Counter(feats)
    q_weights = {}
    for tok, cnt in tf.items():
        vid = vocab.get(tok)
        if vid is not None:
            q_weights[vid] = (1.0 + math.log(cnt)) * float(idf[vid])
    if not q_weights:
        return []
    q_norm = math.sqrt(sum(v * v for v in q_weights.values()))
    if q_norm == 0:
        return []

    # Fast sparse dot product
    scores = np.zeros(len(scene_ids), dtype=np.float32)
    for doc_i in range(len(scene_ids)):
        s, e = indptr[doc_i], indptr[doc_i + 1]
        acc = 0.0
        for j in range(s, e):
            w = q_weights.get(int(indices[j]))
            if w:
                acc += w * float(data[j])
        if acc > 0:
            scores[doc_i] = acc / q_norm

    top_idx = np.argsort(-scores)[:top_k]
    return [(int(scene_ids[i]), float(scores[i])) for i in top_idx if scores[i] > 0.01]


def search_rag(
    conn: sqlite3.Connection,
    query: str,
    top_k: int = 8,
    season: int | None = None,
    character: str | None = None,
    mode: str = "scenes",
) -> list[dict]:
    qa = analyze_query(query)
    if character:
        c_norm = normalize_arabic(character)
        if c_norm in ALIAS_LOOKUP:
            canon, terms = ALIAS_LOOKUP[c_norm]
            if canon not in qa["characters"]:
                qa["characters"].append(canon)
                qa["concept_groups"].append((f"char:{canon}", terms))
                qa["expanded_terms"].extend(terms)

    fts_q = build_fts_or_query(qa["expanded_terms"])
    if not fts_q:
        return []

    if mode == "lines":
        sql = """
            SELECT l.line_uid, l.video_id, l.episode_code, l.start_ms, l.end_ms, l.start_ts, l.end_ts,
                   l.speaker, l.clean_text, l.scene_id, e.season, e.title_ar,
                   bm25(lines_fts, 2.0, 3.0, 1.0, 3.0) AS rank
            FROM lines_fts
            JOIN lines l ON lines_fts.rowid = l.line_uid
            JOIN episodes e ON l.video_id = e.video_id
            WHERE lines_fts MATCH ?
            {season_filter}
            ORDER BY rank
            LIMIT ?
        """.format(season_filter="AND e.season = ?" if season else "")
        params = [fts_q, season, top_k * 2] if season else [fts_q, top_k * 2]
        rows = conn.execute(sql, params).fetchall()
        results = []
        for r in rows[:top_k]:
            st = r[3] // 1000
            en = max(st + 1, r[4] // 1000)
            results.append(
                {
                    "type": "line",
                    "episode_code": r[2],
                    "video_id": r[1],
                    "season": r[10],
                    "title_ar": r[11],
                    "start_sec": st,
                    "end_sec": en,
                    "start_ts": r[5],
                    "end_ts": r[6],
                    "speaker": r[7],
                    "text": r[8],
                    "youtube_url": f"https://youtu.be/{r[1]}?t={max(0, st - 2)}",
                    "clip_cmd": f"python3 choufli_rag.py clip {r[2]} {sec_to_ts(max(0, st - 5))} {sec_to_ts(en + 10)}",
                    "score": round(-float(r[12]), 3),
                }
            )
        return results

    # Multi-channel Hybrid RRF over Scenes + Clip Windows + Lines + Char/Word TF-IDF
    rrf_k = 40.0
    scene_scores: dict[int, float] = defaultdict(float)
    best_window_by_scene: dict[int, dict] = {}

    # Channel 1: Scenes FTS5 BM25
    sql_scenes = """
        SELECT s.scene_id, bm25(scenes_fts, 5.0, 3.0, 4.0, 2.5, 4.5, 3.0, 4.0, 2.0, 2.5) AS rank
        FROM scenes_fts
        JOIN scenes s ON scenes_fts.rowid = s.scene_id
        JOIN episodes e ON s.video_id = e.video_id
        WHERE scenes_fts MATCH ?
        {season_filter}
        ORDER BY rank
        LIMIT 80
    """.format(season_filter="AND e.season = ?" if season else "")
    s_params = [fts_q, season] if season else [fts_q]
    for rank_i, (sid, _) in enumerate(conn.execute(sql_scenes, s_params).fetchall(), start=1):
        scene_scores[sid] += 1.6 / (rrf_k + rank_i)

    # Channel 2: 45-second Clip Windows FTS5 BM25 (pinpoints exact short inside scene!)
    sql_win = """
        SELECT w.window_id, w.scene_id, w.video_id, w.episode_code, w.start_sec, w.end_sec,
               w.start_ts, w.end_ts, w.speakers, w.clean_text,
               bm25(windows_fts, 2.5, 3.5, 3.0, 3.0) AS rank
        FROM windows_fts
        JOIN windows w ON windows_fts.rowid = w.window_id
        JOIN episodes e ON w.video_id = e.video_id
        WHERE windows_fts MATCH ?
        {season_filter}
        ORDER BY rank
        LIMIT 80
    """.format(season_filter="AND e.season = ?" if season else "")
    for rank_i, row in enumerate(conn.execute(sql_win, s_params).fetchall(), start=1):
        sid = row[1]
        if sid is not None:
            scene_scores[sid] += 1.2 / (rrf_k + rank_i)
            if sid not in best_window_by_scene:
                best_window_by_scene[sid] = {
                    "window_id": row[0],
                    "start_sec": row[4],
                    "end_sec": row[5],
                    "start_ts": row[6],
                    "end_ts": row[7],
                    "speakers": row[8],
                    "clean_text": row[9],
                }

    # Channel 3: Exact Lines FTS5 BM25
    sql_lines = """
        SELECT l.scene_id, bm25(lines_fts, 2.0, 3.0, 1.0, 3.0) AS rank
        FROM lines_fts
        JOIN lines l ON lines_fts.rowid = l.line_uid
        JOIN episodes e ON l.video_id = e.video_id
        WHERE lines_fts MATCH ? AND l.scene_id IS NOT NULL
        {season_filter}
        ORDER BY rank
        LIMIT 200
    """.format(season_filter="AND e.season = ?" if season else "")
    seen_line_scenes = set()
    line_rank = 0
    for sid, _ in conn.execute(sql_lines, s_params).fetchall():
        if sid not in seen_line_scenes:
            seen_line_scenes.add(sid)
            line_rank += 1
            scene_scores[sid] += 0.9 / (rrf_k + line_rank)
            if line_rank >= 60:
                break

    # Channel 4: Char+Word TF-IDF cosine similarity (resilient to Tunisian/Arabizi spelling variants)
    expanded_str = " ".join(qa["tokens"] + qa["expanded_terms"][:35])
    for rank_i, (sid, sim) in enumerate(tfidf_search_scenes(expanded_str, top_k=60), start=1):
        scene_scores[sid] += (1.1 + sim) / (rrf_k + rank_i)

    if not scene_scores:
        return []

    # Fetch candidate scenes and rerank with Concept Coverage + Character Synergy
    cand_ids = sorted(scene_scores, key=lambda sid: -scene_scores[sid])[:60]
    placeholders = ",".join("?" for _ in cand_ids)
    rows = conn.execute(
        f"""
        SELECT s.scene_id, s.video_id, s.episode_code, s.scene_num, s.start_sec, s.end_sec,
               s.start_ts, s.end_ts, s.title_en, s.title_fr, s.summary_en, s.summary_fr,
               s.characters, s.characters_expanded, s.location, s.tags, s.dialogue_text,
               s.dialogue_norm_ar, s.youtube_url, e.season, e.title_ar
        FROM scenes s
        JOIN episodes e ON s.video_id = e.video_id
        WHERE s.scene_id IN ({placeholders})
        """,
        cand_ids,
    ).fetchall()

    reranked = []
    total_concepts = max(1, len(qa["concept_groups"]))
    max_rrf = max(scene_scores[sid] for sid in cand_ids) or 1.0
    for r in rows:
        if season and r[19] != season:
            continue
        sid = r[0]
        haystack = normalize_arabic(
            " ".join([r[8] or "", r[9] or "", r[10] or "", r[11] or "", r[13] or "", r[14] or "", r[15] or "", r[16] or "", r[17] or ""])
        )
        hay_words = set(haystack.split())
        char_field = (r[12] or "").lower()

        matched_concepts = []
        for label, terms in qa["concept_groups"]:
            if label.startswith("char:"):
                cname = label.split(":", 1)[1].lower()
                if cname in char_field or any(t in hay_words for t in terms):
                    matched_concepts.append(label.split(":", 1)[1])
            else:
                if any(t in hay_words or (len(t) >= 4 and t in haystack) for t in terms):
                    matched_concepts.append(label)

        # Character filter if explicitly passed
        if character:
            c_canon = ALIAS_LOOKUP.get(normalize_arabic(character), (character, []))[0]
            if c_canon.lower() not in char_field and normalize_arabic(character) not in haystack:
                continue

        coverage_ratio = len(matched_concepts) / total_concepts
        char_hits = sum(1 for c in qa["characters"] if c.lower() in char_field)
        char_bonus = (0.04 * char_hits) + (0.06 if len(qa["characters"]) >= 2 and char_hits == len(qa["characters"]) else 0.0)
        # Precision boost when query concepts appear directly in the scene title or location
        title_loc_norm = normalize_arabic(f"{r[8] or ''} {r[9] or ''} {r[14] or ''}")
        title_loc_words = set(title_loc_norm.split())
        title_loc_hits = 0
        for label, terms in qa["concept_groups"]:
            if any(t in title_loc_words for t in terms[:12]):
                title_loc_hits += 1
        # Score blend: concept coverage dominates (a scene that matches ALL query concepts
        # should beat a lexically-strong scene that misses some), retrieval rank (RRF,
        # normalised to [0,1] over candidates) breaks ties, title/location + characters refine.
        rrf_norm = scene_scores[sid] / max_rrf
        char_full = 1.0 if qa["characters"] and char_hits == len(qa["characters"]) else 0.0
        final_score = (
            0.55 * coverage_ratio ** 1.5
            + 0.30 * rrf_norm
            + 0.10 * (title_loc_hits / total_concepts)
            + 0.05 * char_full
            + 0.25 * char_bonus  # small residual per-character signal
        )

        best_win = best_window_by_scene.get(sid)
        clip_start = best_win["start_sec"] if best_win else r[4]
        clip_end = best_win["end_sec"] if best_win else r[5]

        reranked.append(
            {
                "type": "scene",
                "scene_id": sid,
                "score": round(final_score, 4),
                "matched_concepts": matched_concepts,
                "concept_coverage": f"{len(matched_concepts)}/{total_concepts}",
                "episode_code": r[2],
                "video_id": r[1],
                "season": r[19],
                "title_ar": r[20],
                "scene_num": r[3],
                "scene_start_sec": r[4],
                "scene_end_sec": r[5],
                "scene_start_ts": r[6],
                "scene_end_ts": r[7],
                "short_start_sec": clip_start,
                "short_end_sec": clip_end,
                "short_start_ts": sec_to_ts(clip_start),
                "short_end_ts": sec_to_ts(clip_end),
                "title_en": r[8],
                "title_fr": r[9],
                "summary_en": r[10],
                "summary_fr": r[11],
                "characters": r[12],
                "location": r[14],
                "tags": r[15],
                "youtube_scene_url": r[18],
                "youtube_short_url": f"https://youtu.be/{r[1]}?t={clip_start}",
                "clip_cmd": f"python3 choufli_rag.py clip {r[2]} {sec_to_ts(clip_start)} {sec_to_ts(clip_end)}",
                "best_window_dialogue": best_win["clean_text"] if best_win else "\n".join((r[16] or "").splitlines()[:12]),
                "scene_dialogue": r[16] or "",
            }
        )

    reranked.sort(key=lambda x: -x["score"])
    return reranked[:top_k]


def resolve_episode(conn: sqlite3.Connection, ref: str) -> tuple[str, str, str]:
    row = conn.execute(
        "SELECT video_id, episode_code, url FROM episodes WHERE UPPER(episode_code) = UPPER(?) OR video_id = ?",
        (ref, ref),
    ).fetchone()
    if not row:
        raise SystemExit(f"Episode not found: {ref}")
    return row[0], row[1], row[2]


def cmd_search(args: argparse.Namespace) -> None:
    conn = sqlite3.connect(str(DB_PATH))
    results = search_rag(
        conn,
        args.query,
        top_k=args.top,
        season=args.season,
        character=args.character,
        mode=args.mode,
    )
    conn.close()

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    if not results:
        print("No matching scenes found.")
        return

    for idx, r in enumerate(results, start=1):
        if r["type"] == "line":
            print(f"[{idx}] {r['episode_code']} ({r['start_ts']}–{r['end_ts']}) | score={r['score']}")
            print(f"    {r['speaker']}: {r['text']}")
            print(f"    YouTube : {r['youtube_url']}")
            print(f"    Cut clip: {r['clip_cmd']}\n")
            continue

        print(f"======================================================================")
        print(f"[{idx}] {r['episode_code']} — {r['title_en']}  (score={r['score']}, match={r['concept_coverage']}: {', '.join(r['matched_concepts'])})")
        print(f"    Scene range : {r['scene_start_ts']} – {r['scene_end_ts']}  ({r['youtube_scene_url']})")
        print(f"    Best short  : {r['short_start_ts']} – {r['short_end_ts']}  ({r['youtube_short_url']})")
        print(f"    Characters  : {r['characters']}  |  Location: {r['location']}")
        print(f"    Summary (EN): {r['summary_en']}")
        if r.get("summary_fr"):
            print(f"    Résumé  (FR): {r['summary_fr']}")
        print(f"    Cut short   : {r['clip_cmd']}")
        if not args.compact:
            print("    --- Dialogue Excerpt ---")
            for line in (r["best_window_dialogue"] or "").splitlines()[:10]:
                print(f"      {line}")
        print()


def cmd_clip(args: argparse.Namespace) -> None:
    conn = sqlite3.connect(str(DB_PATH))
    vid, ep_code, url = resolve_episode(conn, args.episode)
    conn.close()

    st = parse_ts_to_sec(args.start)
    en = parse_ts_to_sec(args.end)
    if en <= st:
        raise SystemExit("End time must be after start time.")

    out_path = Path(args.out) if args.out else ROOT / "clips" / f"{ep_code}_{sec_to_ts(st).replace(':','-')}_to_{sec_to_ts(en).replace(':','-')}.mp4"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Check if local video exists first
    local_vids = list((ROOT / "data" / "videos").glob(f"*{vid}*")) if (ROOT / "data" / "videos").exists() else []
    if local_vids:
        cmd = [
            "ffmpeg", "-y", "-ss", str(st), "-to", str(en),
            "-i", str(local_vids[0]),
            "-c:v", "libx264", "-c:a", "aac", "-movflags", "+faststart",
            str(out_path),
        ]
    else:
        ytdlp_bin = str(YTDLP) if YTDLP.exists() else "yt-dlp"
        cmd = [ytdlp_bin, "--no-update"]
        if DENO.exists():
            cmd.extend(["--js-runtimes", f"deno:{DENO}"])
        cmd.extend([
            "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "--download-sections", f"*{st}-{en}",
            "--force-keyframes-at-cuts",
            "--merge-output-format", "mp4",
            "-o", str(out_path),
            url,
        ])

    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd)
    if res.returncode != 0:
        raise SystemExit(res.returncode)
    print(f"Saved clip to: {out_path}")


def cmd_transcript(args: argparse.Namespace) -> None:
    conn = sqlite3.connect(str(DB_PATH))
    vid, ep_code, url = resolve_episode(conn, args.episode)
    st_ms = parse_ts_to_sec(args.start) * 1000 if args.start else 0
    en_ms = parse_ts_to_sec(args.end) * 1000 if args.end else 10**9
    rows = conn.execute(
        """SELECT start_ts, speaker, clean_text FROM lines
           WHERE video_id = ? AND start_ms >= ? AND start_ms <= ?
           ORDER BY start_ms""",
        (vid, st_ms, en_ms),
    ).fetchall()
    conn.close()
    print(f"# {ep_code} ({url}) — {len(rows)} lines\n")
    for ts, spk, txt in rows:
        prefix = f"{spk}: " if spk and spk != "Unknown" else ""
        print(f"[{ts}] {prefix}{txt}")


def cmd_episodes(args: argparse.Namespace) -> None:
    conn = sqlite3.connect(str(DB_PATH))
    sql = "SELECT episode_code, video_id, season, duration_sec, source, scene_count, line_count, title_ar FROM episodes"
    params = []
    if args.season:
        sql += " WHERE season = ?"
        params.append(args.season)
    sql += " ORDER BY episode_code"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    print(f"{'Code':8s} {'VideoID':12s} {'Dur':6s} {'Scenes':6s} {'Lines':6s} {'Source':24s} Title")
    print("-" * 95)
    for code, vid, _, dur, src, sc, ln, title in rows:
        print(f"{code:8s} {vid:12s} {sec_to_ts(dur):6s} {sc:6d} {ln:6d} {src:24s} {title}")


def cmd_stats(_: argparse.Namespace) -> None:
    conn = sqlite3.connect(str(DB_PATH))
    ep_n = conn.execute("SELECT COUNT(*), SUM(duration_sec) FROM episodes").fetchone()
    sc_n = conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
    win_n = conn.execute("SELECT COUNT(*) FROM windows").fetchone()[0]
    ln_n = conn.execute("SELECT COUNT(*) FROM lines").fetchone()[0]
    by_src = conn.execute("SELECT source, COUNT(*) FROM episodes GROUP BY source").fetchall()
    by_s = conn.execute("SELECT season, COUNT(*), SUM(scene_count), SUM(line_count) FROM episodes GROUP BY season ORDER BY season").fetchall()
    conn.close()
    print(f"Database : {DB_PATH} ({DB_PATH.stat().st_size / 1e6:.2f} MB)")
    print(f"Episodes : {ep_n[0]} ({(ep_n[1] or 0)/3600:.2f} hours)")
    print(f"Scenes   : {sc_n:,}")
    print(f"Windows  : {win_n:,} (overlapping 45s short-clip windows)")
    print(f"Lines    : {ln_n:,} (timestamped verified Tunisian+French dialogue lines)")
    print("Sources  :", ", ".join(f"{s}={n}" for s, n in by_src))
    print("By season:")
    for s, n, sc, ln in by_s:
        print(f"  Season {s}: {n:2d} episodes | {sc:4d} scenes | {ln:6d} lines")


def cmd_build(_: argparse.Namespace) -> None:
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_rag_index.py")])
    if res.returncode != 0:
        raise SystemExit(res.returncode)


def main() -> None:
    p = argparse.ArgumentParser(description="Choufli Hal Transcript RAG & Clip Finder")
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("search", help="Search scenes, short clip windows, or exact dialogue lines")
    ps.add_argument("query", help="Search query in English, French, Tunisian Arabic, or Arabizi")
    ps.add_argument("--top", type=int, default=6, help="Number of results (default 6)")
    ps.add_argument("--season", type=int, help="Filter by season (2005, 2006, 2007, 2008, 2009; 0 = specials)")
    ps.add_argument("--character", help="Filter by character name (e.g. Beji, Slimen, Sboui)")
    ps.add_argument("--mode", choices=["scenes", "lines"], default="scenes", help="Search mode")
    ps.add_argument("--compact", action="store_true", help="Hide dialogue excerpts")
    ps.add_argument("--json", action="store_true", help="Output JSON")
    ps.set_defaults(func=cmd_search)

    pc = sub.add_parser("clip", help="Cut an exact video short from YouTube or local video")
    pc.add_argument("episode", help="Episode code (e.g. S2005E02) or YouTube video_id")
    pc.add_argument("start", help="Start time (MM:SS or seconds)")
    pc.add_argument("end", help="End time (MM:SS or seconds)")
    pc.add_argument("--out", help="Output MP4 file path")
    pc.set_defaults(func=cmd_clip)

    pt = sub.add_parser("transcript", help="View verified transcript for an episode/time range")
    pt.add_argument("episode", help="Episode code (e.g. S2005E02) or YouTube video_id")
    pt.add_argument("--start", help="Start time (MM:SS or seconds)")
    pt.add_argument("--end", help="End time (MM:SS or seconds)")
    pt.set_defaults(func=cmd_transcript)

    pe = sub.add_parser("episodes", help="List all indexed episodes")
    pe.add_argument("--season", type=int, help="Filter by season")
    pe.set_defaults(func=cmd_episodes)

    pst = sub.add_parser("stats", help="Show RAG database statistics")
    pst.set_defaults(func=cmd_stats)

    pb = sub.add_parser("build", help="(Re)build SQLite/TF-IDF index + MD/SRT exports from data/verified")
    pb.set_defaults(func=cmd_build)

    args = p.parse_args()
    if args.cmd != "build" and (not DB_PATH.exists() or not TFIDF_PATH.exists()):
        print("Index not found -> building it from data/verified (one-time, ~1 min)...", file=sys.stderr)
        cmd_build(args)
    args.func(args)


if __name__ == "__main__":
    main()
