#!/usr/bin/env python3
"""Choufli Hal Transcript RAG & Exact Short Clip Finder CLI (pure Python stdlib).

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
from array import array
from collections import Counter, defaultdict
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zlib

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_rag_index import TFIDF_MAGIC, build_index  # noqa: E402
from choufli_hal_domain import (  # noqa: E402
    CHARACTERS,
    CONCEPT_EXPANSIONS,
    build_alias_lookup,
    normalize_arabic,
)

DEFAULT_RELEASE_DATA_URL = (
    "https://github.com/Sigm0oid/chouflihal-rag/releases/latest/download/verified.tar.gz"
)
DEFAULT_REPO_ARCHIVE_URL = (
    "https://github.com/Sigm0oid/chouflihal-rag/archive/refs/heads/main.tar.gz"
)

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

_TFIDF_CACHE: dict[tuple[str, int, int], dict] = {}


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_test_{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def get_cache_dir() -> Path:
    env_cache = os.environ.get("CHOUFLI_CACHE_DIR")
    if env_cache:
        return Path(env_cache).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    candidate = base / "choufli-rag"
    if _is_writable_dir(candidate):
        return candidate
    return Path(tempfile.gettempdir()) / "choufli-rag"


def _detect_repo_root() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        if (parent / "data" / "verified").is_dir() and any((parent / "data" / "verified").glob("*.json")):
            return parent
    return None


def _find_bundled_archive() -> Path | None:
    candidates = [
        SKILL_ROOT / "assets" / "verified.tar.gz",
        SCRIPT_DIR / "verified.tar.gz",
        SKILL_ROOT / "verified.tar.gz",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def resolve_paths() -> dict[str, Path | bool | None]:
    """Resolve index storage dir and transcript source across clone, bundled skill, and global cache modes."""
    repo_root = _detect_repo_root()
    bundled_archive = _find_bundled_archive()

    env_data = os.environ.get("CHOUFLI_DATA_DIR")
    if env_data:
        data_dir = Path(env_data).expanduser()
        verified_dir = data_dir / "verified" if (data_dir / "verified").is_dir() else None
        archive = (data_dir / "verified.tar.gz") if (data_dir / "verified.tar.gz").is_file() else bundled_archive
        return {
            "repo_root": repo_root,
            "data_dir": data_dir,
            "db_path": data_dir / "choufli_hal_rag.db",
            "tfidf_path": data_dir / "scene_tfidf.bin",
            "verified_dir": verified_dir,
            "verified_archive": archive,
            "is_repo_mode": bool(verified_dir),
        }

    if repo_root is not None:
        data_dir = repo_root / "data"
        return {
            "repo_root": repo_root,
            "data_dir": data_dir,
            "db_path": data_dir / "choufli_hal_rag.db",
            "tfidf_path": data_dir / "scene_tfidf.bin",
            "verified_dir": data_dir / "verified",
            "verified_archive": bundled_archive,
            "is_repo_mode": True,
        }

    cache_dir = get_cache_dir()
    cached_verified = cache_dir / "verified"
    cached_archive = cache_dir / "verified.tar.gz"
    return {
        "repo_root": None,
        "data_dir": cache_dir,
        "db_path": cache_dir / "choufli_hal_rag.db",
        "tfidf_path": cache_dir / "scene_tfidf.bin",
        "verified_dir": cached_verified if cached_verified.is_dir() and any(cached_verified.glob("*.json")) else None,
        "verified_archive": bundled_archive or (cached_archive if cached_archive.is_file() else None),
        "is_repo_mode": False,
    }


def _download_verified_archive(dest_path: Path) -> Path:
    """Download verified.tar.gz from GitHub Releases, falling back to repo main tarball."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f"{dest_path.name}.{os.getpid()}.tmp")
    release_url = os.environ.get("CHOUFLI_DATA_URL", DEFAULT_RELEASE_DATA_URL)
    headers = {"User-Agent": "choufli-rag/1.0"}

    try:
        print(f"Downloading verified transcripts (~5 MB) from {release_url} ...", file=sys.stderr)
        req = urllib.request.Request(release_url, headers=headers)
        with urllib.request.urlopen(req, timeout=120) as resp:
            tmp_path.write_bytes(resp.read())
        os.replace(tmp_path, dest_path)
        return dest_path
    except (urllib.error.URLError, OSError) as exc:
        if tmp_path.exists():
            tmp_path.unlink()
        if "CHOUFLI_DATA_URL" in os.environ:
            raise RuntimeError(f"Failed to download transcript archive from {release_url}: {exc}") from exc
        print(
            f"Release asset unavailable ({exc}); falling back to repository archive {DEFAULT_REPO_ARCHIVE_URL} ...",
            file=sys.stderr,
        )

    repo_tmp = dest_path.with_name(f"repo_archive.{os.getpid()}.tar.gz")
    try:
        req = urllib.request.Request(DEFAULT_REPO_ARCHIVE_URL, headers=headers)
        with urllib.request.urlopen(req, timeout=180) as resp:
            with repo_tmp.open("wb") as out_f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out_f.write(chunk)

        count = 0
        with tarfile.open(repo_tmp, "r:gz") as src_tf, tarfile.open(tmp_path, "w:gz") as dst_tf:
            for member in src_tf.getmembers():
                if not member.isfile() or not member.name.endswith(".json"):
                    continue
                parts = Path(member.name).parts
                if len(parts) >= 3 and parts[-3] == "data" and parts[-2] == "verified":
                    fh = src_tf.extractfile(member)
                    if fh is None:
                        continue
                    raw = fh.read()
                    info = tarfile.TarInfo(name=f"verified/{parts[-1]}")
                    info.size = len(raw)
                    dst_tf.addfile(info, io.BytesIO(raw))
                    count += 1
        if count == 0:
            raise RuntimeError("No data/verified/*.json files found in downloaded repository archive.")
        os.replace(tmp_path, dest_path)
        return dest_path
    finally:
        for p in (repo_tmp, tmp_path):
            if p.exists():
                p.unlink()


def ensure_index(force_rebuild: bool = False) -> dict[str, Path | bool | None]:
    """Ensure SQLite DB and TF-IDF index exist (downloading/building once if needed)."""
    paths = resolve_paths()
    db_path = paths["db_path"]
    tfidf_path = paths["tfidf_path"]
    assert isinstance(db_path, Path) and isinstance(tfidf_path, Path)

    if not force_rebuild and db_path.is_file() and tfidf_path.is_file():
        return paths

    verified_dir = paths["verified_dir"]
    verified_archive = paths["verified_archive"]
    data_dir = paths["data_dir"]
    assert isinstance(data_dir, Path)

    if verified_dir is None and verified_archive is None:
        verified_archive = _download_verified_archive(data_dir / "verified.tar.gz")
        paths["verified_archive"] = verified_archive

    print("Index not found -> building local search index (one-time, ~15-30 s)...", file=sys.stderr)
    build_index(
        db_path=db_path,
        tfidf_path=tfidf_path,
        verified_dir=verified_dir if isinstance(verified_dir, Path) else None,
        verified_archive=verified_archive if isinstance(verified_archive, Path) else None,
        transcripts_dir=(data_dir / "transcripts") if paths["is_repo_mode"] else None,
        export_transcripts=bool(paths["is_repo_mode"]),
        log_stream=sys.stderr,
    )
    return paths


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


def _read_le_array(buf: memoryview, offset: int, typecode: str, count: int) -> tuple[array, int]:
    itemsize = array(typecode).itemsize
    end = offset + count * itemsize
    arr = array(typecode)
    arr.frombytes(buf[offset:end])
    if sys.byteorder != "little":
        arr.byteswap()
    return arr, end


def _load_tfidf(tfidf_path: Path) -> dict | None:
    if not tfidf_path.is_file():
        return None
    st = tfidf_path.stat()
    cache_key = (str(tfidf_path), st.st_mtime_ns, st.st_size)
    cached = _TFIDF_CACHE.get(cache_key)
    if cached is not None:
        return cached

    raw = tfidf_path.read_bytes()
    if not raw.startswith(TFIDF_MAGIC):
        return None
    data = zlib.decompress(raw[len(TFIDF_MAGIC):])
    mv = memoryview(data)
    (header_len,) = struct.unpack_from("<I", mv, 0)
    offset = 4
    header = json.loads(bytes(mv[offset : offset + header_len]).decode("utf-8"))
    offset += header_len

    n_docs = header["n_docs"]
    n_vocab = header["n_vocab"]
    n_nnz = header["n_nnz"]
    vocab = {tok: i for i, tok in enumerate(header["vocab"])}

    scene_ids, offset = _read_le_array(mv, offset, "i", n_docs)
    idf, offset = _read_le_array(mv, offset, "f", n_vocab)
    col_indptr, offset = _read_le_array(mv, offset, "i", n_vocab + 1)
    col_doc_idx, offset = _read_le_array(mv, offset, "i", n_nnz)
    col_weights, offset = _read_le_array(mv, offset, "f", n_nnz)

    loaded = {
        "scene_ids": scene_ids,
        "vocab": vocab,
        "idf": idf,
        "col_indptr": col_indptr,
        "col_doc_idx": col_doc_idx,
        "col_weights": col_weights,
    }
    _TFIDF_CACHE.clear()
    _TFIDF_CACHE[cache_key] = loaded
    return loaded


def tfidf_search_scenes(expanded_text: str, tfidf_path: Path, top_k: int = 40) -> list[tuple[int, float]]:
    index = _load_tfidf(tfidf_path)
    if index is None:
        return []

    vocab = index["vocab"]
    idf = index["idf"]
    scene_ids = index["scene_ids"]
    col_indptr = index["col_indptr"]
    col_doc_idx = index["col_doc_idx"]
    col_weights = index["col_weights"]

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
    q_weights: dict[int, float] = {}
    for tok, cnt in tf.items():
        vid = vocab.get(tok)
        if vid is not None:
            q_weights[vid] = (1.0 + math.log(cnt)) * idf[vid]
    if not q_weights:
        return []
    q_norm = math.sqrt(sum(v * v for v in q_weights.values()))
    if q_norm == 0.0:
        return []

    # Fast inverted-list sparse dot product (exact cosine similarity)
    acc: dict[int, float] = defaultdict(float)
    for vid, qw in q_weights.items():
        s = col_indptr[vid]
        e = col_indptr[vid + 1]
        for j in range(s, e):
            acc[col_doc_idx[j]] += qw * col_weights[j]

    scored = []
    for doc_i, dot in acc.items():
        sim = dot / q_norm
        if sim > 0.01:
            scored.append((sim, scene_ids[doc_i]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [(int(sid), float(sim)) for sim, sid in scored[:top_k]]


def search_rag(
    conn: sqlite3.Connection,
    query: str,
    top_k: int = 8,
    season: int | None = None,
    character: str | None = None,
    mode: str = "scenes",
    tfidf_path: Path | None = None,
    cli_prefix: str = "python3 choufli_rag.py",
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

    has_season = season is not None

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
        """.format(season_filter="AND e.season = ?" if has_season else "")
        params = [fts_q, season, top_k * 2] if has_season else [fts_q, top_k * 2]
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
                    "clip_cmd": f"{cli_prefix} clip {r[2]} {sec_to_ts(max(0, st - 5))} {sec_to_ts(en + 10)}",
                    "score": round(-float(r[12]), 3),
                }
            )
        return results

    rrf_k = 40.0
    scene_scores: dict[int, float] = defaultdict(float)
    best_window_by_scene: dict[int, dict] = {}

    sql_scenes = """
        SELECT s.scene_id, bm25(scenes_fts, 5.0, 3.0, 4.0, 2.5, 4.5, 3.0, 4.0, 2.0, 2.5) AS rank
        FROM scenes_fts
        JOIN scenes s ON scenes_fts.rowid = s.scene_id
        JOIN episodes e ON s.video_id = e.video_id
        WHERE scenes_fts MATCH ?
        {season_filter}
        ORDER BY rank
        LIMIT 80
    """.format(season_filter="AND e.season = ?" if has_season else "")
    s_params = [fts_q, season] if has_season else [fts_q]
    for rank_i, (sid, _) in enumerate(conn.execute(sql_scenes, s_params).fetchall(), start=1):
        scene_scores[sid] += 1.6 / (rrf_k + rank_i)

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
    """.format(season_filter="AND e.season = ?" if has_season else "")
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

    sql_lines = """
        SELECT l.scene_id, bm25(lines_fts, 2.0, 3.0, 1.0, 3.0) AS rank
        FROM lines_fts
        JOIN lines l ON lines_fts.rowid = l.line_uid
        JOIN episodes e ON l.video_id = e.video_id
        WHERE lines_fts MATCH ? AND l.scene_id IS NOT NULL
        {season_filter}
        ORDER BY rank
        LIMIT 200
    """.format(season_filter="AND e.season = ?" if has_season else "")
    seen_line_scenes = set()
    line_rank = 0
    for sid, _ in conn.execute(sql_lines, s_params).fetchall():
        if sid not in seen_line_scenes:
            seen_line_scenes.add(sid)
            line_rank += 1
            scene_scores[sid] += 0.9 / (rrf_k + line_rank)
            if line_rank >= 60:
                break

    if tfidf_path is not None:
        expanded_str = " ".join(qa["tokens"] + qa["expanded_terms"][:35])
        for rank_i, (sid, sim) in enumerate(tfidf_search_scenes(expanded_str, tfidf_path=tfidf_path, top_k=60), start=1):
            scene_scores[sid] += (1.1 + sim) / (rrf_k + rank_i)

    if not scene_scores:
        return []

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
        if has_season and r[19] != season:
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

        if character:
            c_canon = ALIAS_LOOKUP.get(normalize_arabic(character), (character, []))[0]
            if c_canon.lower() not in char_field and normalize_arabic(character) not in haystack:
                continue

        coverage_ratio = len(matched_concepts) / total_concepts
        char_hits = sum(1 for c in qa["characters"] if c.lower() in char_field)
        char_bonus = (0.04 * char_hits) + (0.06 if len(qa["characters"]) >= 2 and char_hits == len(qa["characters"]) else 0.0)
        title_loc_norm = normalize_arabic(f"{r[8] or ''} {r[9] or ''} {r[14] or ''}")
        title_loc_words = set(title_loc_norm.split())
        title_loc_hits = 0
        for label, terms in qa["concept_groups"]:
            if any(t in title_loc_words for t in terms[:12]):
                title_loc_hits += 1
        rrf_norm = scene_scores[sid] / max_rrf
        char_full = 1.0 if qa["characters"] and char_hits == len(qa["characters"]) else 0.0
        final_score = (
            0.55 * coverage_ratio ** 1.5
            + 0.30 * rrf_norm
            + 0.10 * (title_loc_hits / total_concepts)
            + 0.05 * char_full
            + 0.25 * char_bonus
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
                "clip_cmd": f"{cli_prefix} clip {r[2]} {sec_to_ts(clip_start)} {sec_to_ts(clip_end)}",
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
        raise ValueError(f"Episode not found: {ref}")
    return row[0], row[1], row[2]


def get_transcript_text(
    conn: sqlite3.Connection,
    episode: str,
    start: str | None = None,
    end: str | None = None,
) -> str:
    vid, ep_code, url = resolve_episode(conn, episode)
    st_ms = parse_ts_to_sec(start) * 1000 if start else 0
    en_ms = parse_ts_to_sec(end) * 1000 if end else 10**9
    rows = conn.execute(
        """SELECT start_ts, speaker, clean_text FROM lines
           WHERE video_id = ? AND start_ms >= ? AND start_ms <= ?
           ORDER BY start_ms""",
        (vid, st_ms, en_ms),
    ).fetchall()
    out = [f"# {ep_code} ({url}) — {len(rows)} lines\n"]
    for ts, spk, txt in rows:
        prefix = f"{spk}: " if spk and spk != "Unknown" else ""
        out.append(f"[{ts}] {prefix}{txt}")
    return "\n".join(out)


def list_episodes_data(conn: sqlite3.Connection, season: int | None = None) -> list[dict]:
    sql = "SELECT episode_code, video_id, season, duration_sec, source, scene_count, line_count, title_ar, url FROM episodes"
    params = []
    if season is not None:
        sql += " WHERE season = ?"
        params.append(season)
    sql += " ORDER BY episode_code"
    rows = conn.execute(sql, params).fetchall()
    return [
        {
            "episode_code": code,
            "video_id": vid,
            "season": s,
            "duration_sec": dur,
            "duration_ts": sec_to_ts(dur),
            "source": src,
            "scenes": sc,
            "lines": ln,
            "title_ar": title,
            "url": url,
        }
        for code, vid, s, dur, src, sc, ln, title, url in rows
    ]


def get_stats_data(conn: sqlite3.Connection, db_path: Path) -> dict:
    ep_n = conn.execute("SELECT COUNT(*), SUM(duration_sec) FROM episodes").fetchone()
    sc_n = conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
    win_n = conn.execute("SELECT COUNT(*) FROM windows").fetchone()[0]
    ln_n = conn.execute("SELECT COUNT(*) FROM lines").fetchone()[0]
    by_src = dict(conn.execute("SELECT source, COUNT(*) FROM episodes GROUP BY source").fetchall())
    by_s = [
        {"season": s, "episodes": n, "scenes": sc, "lines": ln}
        for s, n, sc, ln in conn.execute(
            "SELECT season, COUNT(*), SUM(scene_count), SUM(line_count) FROM episodes GROUP BY season ORDER BY season"
        ).fetchall()
    ]
    return {
        "database_path": str(db_path),
        "database_mb": round(db_path.stat().st_size / 1e6, 2),
        "episodes": ep_n[0],
        "hours": round((ep_n[1] or 0) / 3600, 2),
        "scenes": sc_n,
        "windows": win_n,
        "lines": ln_n,
        "sources": by_src,
        "by_season": by_s,
    }


def cmd_search(args: argparse.Namespace, paths: dict) -> None:
    conn = sqlite3.connect(str(paths["db_path"]))
    results = search_rag(
        conn,
        args.query,
        top_k=args.top,
        season=args.season,
        character=args.character,
        mode=args.mode,
        tfidf_path=paths["tfidf_path"],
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

        print("======================================================================")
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


def cmd_clip(args: argparse.Namespace, paths: dict) -> None:
    conn = sqlite3.connect(str(paths["db_path"]))
    try:
        vid, ep_code, url = resolve_episode(conn, args.episode)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        conn.close()

    st = parse_ts_to_sec(args.start)
    en = parse_ts_to_sec(args.end)
    if en <= st:
        raise SystemExit("End time must be after start time.")

    repo_root = paths["repo_root"]
    default_clips_dir = (repo_root / "clips") if isinstance(repo_root, Path) else (Path.cwd() / "clips")
    out_path = Path(args.out) if args.out else default_clips_dir / f"{ep_code}_{sec_to_ts(st).replace(':','-')}_to_{sec_to_ts(en).replace(':','-')}.mp4"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    videos_dir = (repo_root / "data" / "videos") if isinstance(repo_root, Path) else (paths["data_dir"] / "videos")
    local_vids = list(videos_dir.glob(f"*{vid}*")) if videos_dir.exists() else []
    if local_vids:
        cmd = [
            "ffmpeg", "-y", "-ss", str(st), "-to", str(en),
            "-i", str(local_vids[0]),
            "-c:v", "libx264", "-c:a", "aac", "-movflags", "+faststart",
            str(out_path),
        ]
    else:
        ytdlp_local = (repo_root / "bin" / "yt-dlp") if isinstance(repo_root, Path) else None
        deno_local = (repo_root / "bin" / "deno") if isinstance(repo_root, Path) else None
        ytdlp_bin = str(ytdlp_local) if ytdlp_local and ytdlp_local.exists() else "yt-dlp"
        cmd = [ytdlp_bin, "--no-update"]
        if deno_local and deno_local.exists():
            cmd.extend(["--js-runtimes", f"deno:{deno_local}"])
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


def cmd_transcript(args: argparse.Namespace, paths: dict) -> None:
    conn = sqlite3.connect(str(paths["db_path"]))
    try:
        print(get_transcript_text(conn, args.episode, start=args.start, end=args.end))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        conn.close()


def cmd_episodes(args: argparse.Namespace, paths: dict) -> None:
    conn = sqlite3.connect(str(paths["db_path"]))
    rows = list_episodes_data(conn, season=args.season)
    conn.close()
    print(f"{'Code':8s} {'VideoID':12s} {'Dur':6s} {'Scenes':6s} {'Lines':6s} {'Source':24s} Title")
    print("-" * 95)
    for ep in rows:
        print(f"{ep['episode_code']:8s} {ep['video_id']:12s} {ep['duration_ts']:6s} {ep['scenes']:6d} {ep['lines']:6d} {ep['source']:24s} {ep['title_ar']}")


def cmd_stats(_: argparse.Namespace, paths: dict) -> None:
    conn = sqlite3.connect(str(paths["db_path"]))
    stats = get_stats_data(conn, paths["db_path"])
    conn.close()
    print(f"Database : {stats['database_path']} ({stats['database_mb']:.2f} MB)")
    print(f"Episodes : {stats['episodes']} ({stats['hours']:.2f} hours)")
    print(f"Scenes   : {stats['scenes']:,}")
    print(f"Windows  : {stats['windows']:,} (overlapping 45s short-clip windows)")
    print(f"Lines    : {stats['lines']:,} (timestamped verified Tunisian+French dialogue lines)")
    print("Sources  :", ", ".join(f"{s}={n}" for s, n in stats["sources"].items()))
    print("By season:")
    for row in stats["by_season"]:
        print(f"  Season {row['season']}: {row['episodes']:2d} episodes | {row['scenes']:4d} scenes | {row['lines']:6d} lines")


def cmd_build(_: argparse.Namespace, _paths: dict) -> None:
    ensure_index(force_rebuild=True)


def main(argv: list[str] | None = None) -> None:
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

    pb = sub.add_parser("build", help="(Re)build SQLite/TF-IDF index + MD/SRT exports from verified transcripts")
    pb.set_defaults(func=cmd_build)

    args = p.parse_args(argv)
    if args.cmd == "build":
        cmd_build(args, {})
        return
    paths = ensure_index(force_rebuild=False)
    args.func(args, paths)


if __name__ == "__main__":
    main()
