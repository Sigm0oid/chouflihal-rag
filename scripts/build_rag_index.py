#!/usr/bin/env python3
"""Build the local Choufli Hal RAG SQLite database (FTS5 + TF-IDF vectors) and export MD/SRT transcripts."""

import json
import math
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from choufli_hal_domain import CHARACTERS, normalize_arabic  # noqa: E402

VERIFIED_DIR = ROOT / "data" / "verified"
TRANSCRIPTS_DIR = ROOT / "data" / "transcripts"
DB_PATH = ROOT / "data" / "choufli_hal_rag.db"
TFIDF_PATH = ROOT / "data" / "scene_tfidf.npz"


def sec_to_ts(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def ms_to_srt_ts(ms: int) -> str:
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


def expand_character_aliases(chars: list[str]) -> str:
    """Return canonical names + Arabic + common Latin aliases for high-recall indexing."""
    parts = []
    for c in chars:
        parts.append(c)
        for canon, info in CHARACTERS.items():
            if c.lower() == canon.lower() or c in info["aliases"] or c == info["ar"]:
                parts.append(canon)
                parts.append(info["ar"])
                parts.extend(info["aliases"][:6])
                break
    return " ".join(dict.fromkeys(parts))


def export_episode_files(ep: dict) -> None:
    """Export clean Markdown and SRT files for human reading and video editors."""
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{ep['episode_code']}_{ep['video_id']}"

    # 1. Markdown transcript with clickable YouTube scene TOC
    md = [
        f"# {ep['episode_code']} — {ep['title_ar']}",
        "",
        f"- **YouTube**: {ep['url']}",
        f"- **Season**: {ep['season']} | **Episode**: {ep['episode_number']} | **Duration**: {sec_to_ts(ep['duration_sec'])}",
        f"- **Transcript Source**: `{ep.get('source', 'verified')}`",
        f"- **Characters**: {', '.join(ep.get('characters', []))}",
        "",
    ]
    if ep.get("episode_summary_en"):
        md.append(f"**Summary (EN)**: {ep['episode_summary_en']}\n")
    if ep.get("episode_summary_fr"):
        md.append(f"**Résumé (FR)**: {ep['episode_summary_fr']}\n")

    md.append("## Scenes Index\n")
    for sc in ep.get("scenes", []):
        st = int(sc["start_sec"])
        en = int(sc["end_sec"])
        yt_jump = f"https://youtu.be/{ep['video_id']}?t={st}"
        chars = ", ".join(sc.get("characters", []))
        md.append(
            f"- **[{sec_to_ts(st)}–{sec_to_ts(en)}]({yt_jump})** — **{sc.get('title_en', '')}** "
            f"({sc.get('location', '')}; {chars})\n  - {sc.get('summary_en', '')}"
        )

    md.append("\n## Full Verified Transcript (Tunisian Dialect + French)\n")
    for line in ep.get("lines", []):
        st = line["start_ms"] // 1000
        ts = sec_to_ts(st)
        spk = line.get("speaker") or ""
        spk_prefix = f"**{spk}**: " if spk and spk != "Unknown" else ""
        md.append(f"- `[{ts}]` {spk_prefix}{line['clean_text']}")

    (TRANSCRIPTS_DIR / f"{stem}.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # 2. SRT file
    srt_blocks = []
    for idx, line in enumerate(ep.get("lines", []), start=1):
        spk = line.get("speaker") or ""
        txt = f"{spk}: {line['clean_text']}" if spk and spk != "Unknown" else line["clean_text"]
        srt_blocks.append(f"{idx}\n{ms_to_srt_ts(line['start_ms'])} --> {ms_to_srt_ts(line['end_ms'])}\n{txt}\n")
    (TRANSCRIPTS_DIR / f"{stem}.srt").write_text("\n".join(srt_blocks), encoding="utf-8")


def build_char_word_features(text: str) -> list[str]:
    """Generate word + 3-5 char n-gram tokens for resilient multilingual fuzzy matching."""
    norm = normalize_arabic(text)
    words = [w for w in norm.split() if len(w) >= 2]
    feats = list(words)
    for w in words:
        if len(w) >= 4:
            padded = f"<{w}>"
            for n in (3, 4):
                for i in range(len(padded) - n + 1):
                    feats.append(f"c{n}:{padded[i:i+n]}")
    return feats


def build_tfidf_index(scene_docs: list[tuple[int, str]]) -> None:
    """Build compact L2-normalized sparse TF-IDF (word + char n-gram) index for fast numpy cosine search."""
    if not scene_docs:
        return
    N = len(scene_docs)
    df = Counter()
    doc_tfs = []
    for _, text in scene_docs:
        feats = build_char_word_features(text)
        tf = Counter(feats)
        doc_tfs.append(tf)
        for tok in tf:
            df[tok] += 1

    # Keep informative tokens (min_df=1, max_df=0.85*N, top 45000 by df/info)
    max_df = max(3, int(0.85 * N))
    vocab_tokens = [tok for tok, c in df.items() if c <= max_df]
    if len(vocab_tokens) > 50000:
        vocab_tokens.sort(key=lambda t: (-df[t], t))
        vocab_tokens = vocab_tokens[:50000]
    vocab = {tok: i for i, tok in enumerate(vocab_tokens)}
    idf = np.array([math.log((1 + N) / (1 + df[tok])) + 1.0 for tok in vocab_tokens], dtype=np.float32)

    # Store CSR arrays for super fast dot-product retrieval in numpy
    indptr = [0]
    indices = []
    data = []
    scene_ids = np.array([sid for sid, _ in scene_docs], dtype=np.int32)

    for tf in doc_tfs:
        row_idx = []
        row_val = []
        for tok, cnt in tf.items():
            vid = vocab.get(tok)
            if vid is not None:
                row_idx.append(vid)
                row_val.append((1.0 + math.log(cnt)) * idf[vid])
        if row_val:
            arr = np.array(row_val, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 0:
                arr /= norm
            indices.extend(row_idx)
            data.extend(arr.tolist())
        indptr.append(len(indices))

    np.savez_compressed(
        TFIDF_PATH,
        scene_ids=scene_ids,
        vocab=np.array(vocab_tokens, dtype=object),
        idf=idf,
        indptr=np.array(indptr, dtype=np.int32),
        indices=np.array(indices, dtype=np.int32),
        data=np.array(data, dtype=np.float32),
    )


def build_windows(lines: list[dict], scenes: list[dict], win_sec: int = 45, stride_sec: int = 20) -> list[dict]:
    """Create overlapping ~45-second dialogue windows aligned to exact line boundaries for short-clip pinpointing."""
    if not lines:
        return []
    max_sec = max(l["end_ms"] // 1000 for l in lines)
    windows = []
    seen_ranges = set()
    t = 0
    while t <= max_sec:
        win_lines = [l for l in lines if (l["start_ms"] // 1000) < (t + win_sec) and (l["end_ms"] // 1000) >= t]
        if win_lines:
            start_ms = win_lines[0]["start_ms"]
            end_ms = win_lines[-1]["end_ms"]
            key = (start_ms, end_ms)
            if key not in seen_ranges:
                seen_ranges.add(key)
                mid_sec = (start_ms + end_ms) // 2000
                # Find enclosing scene
                parent_scene = None
                for sc in scenes:
                    if sc["start_sec"] <= mid_sec <= sc["end_sec"]:
                        parent_scene = sc
                        break
                if parent_scene is None and scenes:
                    parent_scene = min(scenes, key=lambda sc: abs(((sc["start_sec"] + sc["end_sec"]) // 2) - mid_sec))

                speakers = list(dict.fromkeys(l["speaker"] for l in win_lines if l.get("speaker") and l["speaker"] != "Unknown"))
                clean_text = "\n".join(
                    f"[{sec_to_ts(l['start_ms']//1000)}] {(l['speaker'] + ': ') if l.get('speaker') and l['speaker'] != 'Unknown' else ''}{l['clean_text']}"
                    for l in win_lines
                )
                windows.append(
                    {
                        "start_sec": start_ms // 1000,
                        "end_sec": max(end_ms // 1000, (start_ms // 1000) + 1),
                        "start_ts": sec_to_ts(start_ms // 1000),
                        "end_ts": sec_to_ts(end_ms // 1000),
                        "speakers": ", ".join(speakers),
                        "clean_text": clean_text,
                        "norm_ar": normalize_arabic(" ".join(l["clean_text"] for l in win_lines)),
                        "parent_scene_num": parent_scene["scene_num"] if parent_scene else None,
                    }
                )
        t += stride_sec
    return windows


def main() -> None:
    files = sorted(VERIFIED_DIR.glob("*.json"))
    if not files:
        print(f"No verified JSON files found in {VERIFIED_DIR}")
        sys.exit(1)

    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")

    conn.executescript(
        """
        CREATE TABLE episodes (
            video_id TEXT PRIMARY KEY,
            episode_code TEXT NOT NULL,
            season INTEGER,
            episode_number INTEGER,
            title_ar TEXT,
            duration_sec INTEGER,
            url TEXT,
            source TEXT,
            summary_en TEXT,
            summary_fr TEXT,
            characters TEXT,
            line_count INTEGER,
            scene_count INTEGER
        );

        CREATE TABLE scenes (
            scene_id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL,
            episode_code TEXT NOT NULL,
            scene_num INTEGER NOT NULL,
            start_sec INTEGER NOT NULL,
            end_sec INTEGER NOT NULL,
            start_ts TEXT NOT NULL,
            end_ts TEXT NOT NULL,
            title_en TEXT,
            title_fr TEXT,
            summary_en TEXT,
            summary_fr TEXT,
            characters TEXT,
            characters_expanded TEXT,
            location TEXT,
            tags TEXT,
            dialogue_text TEXT,
            dialogue_norm_ar TEXT,
            youtube_url TEXT,
            FOREIGN KEY (video_id) REFERENCES episodes(video_id)
        );

        CREATE TABLE lines (
            line_uid INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL,
            episode_code TEXT NOT NULL,
            line_num INTEGER NOT NULL,
            start_ms INTEGER NOT NULL,
            end_ms INTEGER NOT NULL,
            start_ts TEXT NOT NULL,
            end_ts TEXT NOT NULL,
            speaker TEXT,
            clean_text TEXT NOT NULL,
            raw_text TEXT,
            norm_ar TEXT,
            scene_id INTEGER,
            FOREIGN KEY (video_id) REFERENCES episodes(video_id),
            FOREIGN KEY (scene_id) REFERENCES scenes(scene_id)
        );

        CREATE TABLE windows (
            window_id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL,
            episode_code TEXT NOT NULL,
            scene_id INTEGER,
            start_sec INTEGER NOT NULL,
            end_sec INTEGER NOT NULL,
            start_ts TEXT NOT NULL,
            end_ts TEXT NOT NULL,
            speakers TEXT,
            scene_context TEXT,
            clean_text TEXT NOT NULL,
            norm_ar TEXT,
            youtube_url TEXT,
            FOREIGN KEY (video_id) REFERENCES episodes(video_id),
            FOREIGN KEY (scene_id) REFERENCES scenes(scene_id)
        );

        CREATE INDEX idx_scenes_vid ON scenes(video_id, start_sec);
        CREATE INDEX idx_lines_vid_ms ON lines(video_id, start_ms);
        CREATE INDEX idx_windows_vid ON windows(video_id, start_sec);

        CREATE VIRTUAL TABLE scenes_fts USING fts5(
            title_en, title_fr, summary_en, summary_fr,
            characters_expanded, location, tags, dialogue_text, dialogue_norm_ar,
            content='scenes', content_rowid='scene_id',
            tokenize='unicode61 remove_diacritics 2'
        );

        CREATE VIRTUAL TABLE windows_fts USING fts5(
            speakers, scene_context, clean_text, norm_ar,
            content='windows', content_rowid='window_id',
            tokenize='unicode61 remove_diacritics 2'
        );

        CREATE VIRTUAL TABLE lines_fts USING fts5(
            speaker, clean_text, raw_text, norm_ar,
            content='lines', content_rowid='line_uid',
            tokenize='unicode61 remove_diacritics 2'
        );
        """
    )

    scene_docs_for_tfidf = []
    total_scenes = 0
    total_lines = 0
    total_windows = 0

    for fpath in files:
        ep = json.loads(fpath.read_text(encoding="utf-8"))
        export_episode_files(ep)

        vid = ep["video_id"]
        ep_code = ep["episode_code"]
        lines = ep.get("lines", [])
        scenes = ep.get("scenes", [])

        conn.execute(
            """INSERT INTO episodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                vid,
                ep_code,
                ep.get("season"),
                ep.get("episode_number"),
                ep.get("title_ar"),
                ep.get("duration_sec"),
                ep.get("url"),
                ep.get("source", "verified"),
                ep.get("episode_summary_en", ""),
                ep.get("episode_summary_fr", ""),
                ", ".join(ep.get("characters", [])),
                len(lines),
                len(scenes),
            ),
        )

        scene_num_to_id = {}
        scene_context_by_id = {}

        for idx, sc in enumerate(scenes, start=1):
            sc_num = sc.get("scene_num", idx)
            sc["scene_num"] = sc_num
            st = int(sc["start_sec"])
            en = max(int(sc["end_sec"]), st + 1)
            sc_lines = [l for l in lines if (l["start_ms"] // 1000) >= max(0, st - 2) and (l["start_ms"] // 1000) <= en + 2]
            dialogue_text = "\n".join(
                f"[{sec_to_ts(l['start_ms']//1000)}] {(l['speaker'] + ': ') if l.get('speaker') and l['speaker'] != 'Unknown' else ''}{l['clean_text']}"
                for l in sc_lines
            )
            dialogue_norm = normalize_arabic(" ".join(l["clean_text"] for l in sc_lines))
            chars_list = sc.get("characters", [])
            chars_str = ", ".join(chars_list)
            chars_exp = expand_character_aliases(chars_list)
            tags_str = ", ".join(sc.get("tags", []))
            yt_url = f"https://youtu.be/{vid}?t={st}"

            cur = conn.execute(
                """INSERT INTO scenes (
                    video_id, episode_code, scene_num, start_sec, end_sec, start_ts, end_ts,
                    title_en, title_fr, summary_en, summary_fr, characters, characters_expanded,
                    location, tags, dialogue_text, dialogue_norm_ar, youtube_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    vid,
                    ep_code,
                    sc_num,
                    st,
                    en,
                    sec_to_ts(st),
                    sec_to_ts(en),
                    sc.get("title_en", ""),
                    sc.get("title_fr", ""),
                    sc.get("summary_en", ""),
                    sc.get("summary_fr", ""),
                    chars_str,
                    chars_exp,
                    sc.get("location", ""),
                    tags_str,
                    dialogue_text,
                    dialogue_norm,
                    yt_url,
                ),
            )
            sid = cur.lastrowid
            scene_num_to_id[sc_num] = sid
            ctx = f"{sc.get('title_en','')} | {sc.get('summary_en','')} | {chars_exp} | {sc.get('location','')} | {tags_str}"
            scene_context_by_id[sid] = ctx
            full_doc = " ".join(
                [
                    sc.get("title_en", ""),
                    sc.get("title_en", ""),
                    sc.get("title_fr", ""),
                    sc.get("summary_en", ""),
                    sc.get("summary_fr", ""),
                    chars_exp,
                    sc.get("location", ""),
                    tags_str,
                    dialogue_text,
                    dialogue_norm,
                ]
            )
            scene_docs_for_tfidf.append((sid, full_doc))
            total_scenes += 1

        # Insert lines
        for idx, l in enumerate(lines, start=1):
            st_sec = l["start_ms"] // 1000
            matched_sid = None
            for sc in scenes:
                if sc["start_sec"] <= st_sec <= sc["end_sec"]:
                    matched_sid = scene_num_to_id.get(sc["scene_num"])
                    break
            conn.execute(
                """INSERT INTO lines (
                    video_id, episode_code, line_num, start_ms, end_ms, start_ts, end_ts,
                    speaker, clean_text, raw_text, norm_ar, scene_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    vid,
                    ep_code,
                    l.get("id", idx),
                    int(l["start_ms"]),
                    int(l["end_ms"]),
                    sec_to_ts(l["start_ms"] // 1000),
                    sec_to_ts(l["end_ms"] // 1000),
                    l.get("speaker", ""),
                    l["clean_text"],
                    l.get("raw_text", ""),
                    normalize_arabic(l["clean_text"]),
                    matched_sid,
                ),
            )
            total_lines += 1

        # Insert overlapping 45s windows
        for w in build_windows(lines, scenes):
            sid = scene_num_to_id.get(w["parent_scene_num"])
            ctx = scene_context_by_id.get(sid, "") if sid else ""
            conn.execute(
                """INSERT INTO windows (
                    video_id, episode_code, scene_id, start_sec, end_sec, start_ts, end_ts,
                    speakers, scene_context, clean_text, norm_ar, youtube_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    vid,
                    ep_code,
                    sid,
                    w["start_sec"],
                    w["end_sec"],
                    w["start_ts"],
                    w["end_ts"],
                    w["speakers"],
                    ctx,
                    w["clean_text"],
                    w["norm_ar"],
                    f"https://youtu.be/{vid}?t={w['start_sec']}",
                ),
            )
            total_windows += 1

    # Populate FTS5 tables
    conn.executescript(
        """
        INSERT INTO scenes_fts(scenes_fts) VALUES('rebuild');
        INSERT INTO windows_fts(windows_fts) VALUES('rebuild');
        INSERT INTO lines_fts(lines_fts) VALUES('rebuild');
        ANALYZE;
        """
    )
    conn.commit()
    conn.close()

    build_tfidf_index(scene_docs_for_tfidf)
    print(f"Built {DB_PATH} ({DB_PATH.stat().st_size / 1e6:.2f} MB) + {TFIDF_PATH.name}")
    print(f"Indexed: {len(files)} episodes, {total_scenes} scenes, {total_windows} clip-windows, {total_lines} lines")


if __name__ == "__main__":
    main()
