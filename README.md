# شوفلي حل · Choufli Hal Transcript RAG

Searchable, timestamped, **verified Tunisian-dialect transcripts** for every available
episode of the Tunisian sitcom *Choufli Hal* (شوفلي حل, 2005–2009). French greetings and
technical/medical terms are kept in Latin script, the way the characters actually say them.

Describe a moment in **English, French, Tunisian Arabic or Arabizi**. You get back the
episode, the exact timestamps, a YouTube link and a one-line command that **cuts the short**.

```text
$ python3 choufli_rag.py search "baji working as electrician at slimen new villa" --top 2 --compact

[1] S2008E02 — Beji Volunteers as Electrician for Slimen's New House  (match=4/6: Beji, electrician, Slimen, new)
    Best short  : 04:35 – 05:26  (https://youtu.be/enN5BsGBA-w?t=275)
    Cut short   : python3 choufli_rag.py clip S2008E02 04:35 05:26

[2] S2008E02 — Beji Fixes the Lighting at Slimen's New House & Clashes with Kalthoum  (match=4/6: ...)
    Best short  : 25:37 – 26:28  (https://youtu.be/enN5BsGBA-w?t=1537)
    Cut short   : python3 choufli_rag.py clip S2008E02 25:37 26:28
```

> [!NOTE]
> All transcripts are committed to this repo, so cloning it is enough. Nothing is re-fetched
> from YouTube or re-transcribed. The search index rebuilds locally from the transcripts in about 20 s.

---

## Contents

- [Install as an AI Agent Skill or MCP](#install-as-an-ai-agent-skill-or-mcp)
- [Quick start](#quick-start)
- [Example searches](#example-searches)
- [CLI reference](#cli-reference)
- [Coverage](#coverage)
- [Repository layout](#repository-layout)
- [Episode JSON schema](#episode-json-schema)
- [How the transcripts were made](#how-the-transcripts-were-made)
- [Adding more episodes / playlists](#adding-more-episodes--playlists)
- [Clip cutting setup](#clip-cutting-setup)
- [Using it from an AI agent](#using-it-from-an-ai-agent)
- [Known limitations](#known-limitations)

---

## Install as an AI Agent Skill or MCP

Zero external Python dependencies (pure Python 3.10+ stdlib only — no `pip install`, no server,
runs 100% locally).

**Claude Code, Gemini CLI, Kimi Code, Codex CLI, Cursor (Agent Skill)**

```bash
npx skills add Sigm0oid/chouflihal-rag -g
```

On first use, the skill automatically downloads the ~5 MB verified transcript archive into
`~/.cache/choufli-rag/` and builds the local index once (~20 s). Every search after that runs
offline in milliseconds.

**Gemini CLI (Extension: Skill + Local MCP)**

```bash
gemini extensions install https://github.com/Sigm0oid/chouflihal-rag
```

**Claude Desktop (One-click Local MCP Bundle)**

Download `choufli-hal.mcpb` from [GitHub Releases](https://github.com/Sigm0oid/chouflihal-rag/releases)
and drag-and-drop it into **Claude Desktop → Settings → Extensions**. The bundle includes the
compressed transcripts (~5 MB), so it works offline with zero extra setup.

**Claude Custom Skills (Offline ZIP)**

Download `choufli-hal-search-skill.zip` (~5 MB) from [GitHub Releases](https://github.com/Sigm0oid/chouflihal-rag/releases)
to upload as a custom skill or unzip into `~/.claude/skills/` or `~/.gemini/skills/`.

**Manual local MCP config** (any stdio MCP client)

```json
{
  "mcpServers": {
    "choufli-hal": {
      "command": "python3",
      "args": ["/path/to/chouflihal-rag/skills/choufli-hal-search/scripts/choufli_mcp.py"]
    }
  }
}
```

---

## Quick start

```bash
git clone https://github.com/Sigm0oid/chouflihal-rag.git
cd chouflihal-rag

python3 choufli_rag.py search "Beji installs the alarm code"     # first run builds the index (~20 s)
python3 choufli_rag.py transcript S2008E04 --start 27:30 --end 29:30
python3 choufli_rag.py clip S2008E04 27:42 28:26                  # -> clips/S2008E04_27-42_to_28-26.mp4
```

---

## Example searches

Real results from the current index (top hit shown):

| Query | Top hit | Short |
|---|---|---|
| `baji working as electrician at slimen new villa` | **S2008E02**: Beji volunteers as electrician for Slimen's new house | [04:35–05:26](https://youtu.be/enN5BsGBA-w?t=275) |
| `baji fixing light at slimen house` | **S2005E21**: Beji's Champs-Élysées neon lights at Slimen's house | [34:56–35:48](https://youtu.be/KLedwnt5DaA?t=2096) |
| `الباجي يصلح الضو` (Tunisian) | **S2005E21**, then **S2008E02**: Beji fixes the villa lighting | [25:37–26:28](https://youtu.be/enN5BsGBA-w?t=1537) |
| `Beji installs the alarm code` | **S2008E04**: Beji installs the alarm and struggles with the Arabic manual | [27:42–28:26](https://youtu.be/5Pk6Cz-EYy8?t=1662) |
| `Sboui twins diapers Azza` | **S2008E10**: Sboui and Azza argue over diapers and working | [05:37–06:29](https://youtu.be/QRdSBD4o6xE?t=337) |
| `Slimen therapy session with a patient` | **S2009E11**: a patient feeling unwanted and lacking affection | [23:57–24:53](https://youtu.be/f12ysggyRZw?t=1437) |
| `Janet fortune telling` | **S2007E16**: a jealous husband consults Janet about his wife | [21:59–22:46](https://youtu.be/spAB3SXl5m4?t=1319) |
| `Dalenda wedding` | **S2009E15**: Dalenda announces her marriage and departure | [23:33–24:05](https://youtu.be/0m0hfdqXs48?t=1413) |
| `New Year party at the hotel` | **SP01**: hotel New Year's Eve party (special episode) | [1:42:34–1:43:25](https://youtu.be/V139ksZwcCA?t=6154) |
| `ربّي يستر` with `--mode lines` | **S2008E02** 29:04, Slimen: "لا، ربي يستر، ربي يستر!" | [29:04](https://youtu.be/enN5BsGBA-w?t=1742) |

More ways to narrow results:

```bash
python3 choufli_rag.py search "Beji fixing electricity" --season 2009
python3 choufli_rag.py search "lighting" --character Beji
python3 choufli_rag.py search "psychiatre" --mode lines --top 10      # exact quote search
python3 choufli_rag.py search "Sboui wedding" --json                  # machine-readable output
```

**Tips**
- Name characters (Beji, Slimen, Sboui, Fadhila, Zina, Azza, Dalenda, Janet, Fouchika, Kalthoum…).
  Arabic and Arabizi spellings such as `الباجي`, `baji`, `سليمان` and `slimen` are resolved automatically.
- Add a place or object (`villa`, `clinic`, `alarm`, `fax`, `parabole`). Scene titles and locations get a boost.
- If an English query is weak, retry with the Tunisian/French words the characters would use,
  e.g. `الضو`, `électricien`, `réveillon`.

---

## CLI reference

| Command | Description |
|---|---|
| `search QUERY [--top N] [--season S] [--character C] [--mode scenes\|lines] [--compact] [--json]` | Hybrid search. Returns scenes with the best 45 s short, or exact dialogue lines (`--mode lines`). |
| `transcript EP [--start MM:SS] [--end MM:SS]` | Print the verified transcript for an episode or time range. |
| `clip EP START END [--out file.mp4]` | Cut a short from `data/videos/` if present, otherwise download just that section from YouTube. |
| `episodes [--season S]` | List indexed episodes with duration, scenes, lines and source. |
| `stats` | Index statistics. |
| `build` | Force a rebuild of the SQLite/TF-IDF index and the MD/SRT exports from `data/verified/`. |

Episode codes: `S{season}E{nn}` (e.g. `S2008E02`). Specials: `SP{nn}` with season `0` (`--season 0`).
A YouTube video id also works wherever an episode code is accepted.

---

## Coverage

| Season | Episodes | Scenes | Lines | Source | Missing |
|---|---|---|---|---|---|
| 2005 | 31 | 666 | 14,923 | captions + audio | none |
| 2006 | 29 | 816 | 12,119 | captions + audio | **E18** |
| 2007 | 30 | 955 | 13,639 | captions + audio | none |
| 2008 | 29 | 593 | 13,661 | verified captions | **E12** |
| 2009 | 15 | 439 | 7,606 | captions + audio | none |
| Special `SP01` (New Year, 1 h 50) | 1 | 71 | 1,083 | audio | none |
| **Total** | **135** (≈ 86 h) | **3,540** | **63,031** | 60 captions · 75 audio | 2 |

There are also **15,045** overlapping 45 s "short" windows (20 s stride) used to pick the best clip inside a scene.

Source playlists, merged and deduplicated by episode code:
1. Primary: <https://www.youtube.com/playlist?list=PLGVCmnMvZA2_q2ee6Q2VSRiYfImKHwUhe>
2. Secondary, which fills episodes deleted/private in the primary: <https://www.youtube.com/playlist?list=PLPx6HWQk-A0h5Og71MXJnosuUkE_oPoJB>
3. Season 2008: <https://www.youtube.com/playlist?list=PLJ42SUYk3_Q_n8dmyc_2QOwiP5sN2ax6D>

Together they have 293 entries: 135 unique available episodes, 58 private/deleted videos (listed under
`unavailable` in `data/manifest.json`), and the rest duplicates. **S2006E18** and **S2008E12** are not available in any of them.

---

## Repository layout

```
choufli_rag.py                 Root CLI wrapper -> skills/choufli-hal-search/scripts/choufli_rag.py
gemini-extension.json          Gemini CLI extension manifest (Skill + local stdio MCP)
.claude-plugin/plugin.json     Claude Code plugin manifest (Skill + local stdio MCP)
mcpb/manifest.json             Claude Desktop MCP Bundle (.mcpb) manifest
skills/choufli-hal-search/
  SKILL.md                     Cross-agent skill (Claude Code, Gemini CLI, Kimi, Codex, Cursor)
  scripts/
    choufli_rag.py             Zero-dependency CLI & library (auto-caches index)
    choufli_mcp.py             Zero-dependency stdio MCP server
    build_rag_index.py         verified JSON/tar.gz -> SQLite (FTS5) + stdlib CSC TF-IDF
    choufli_hal_domain.py      characters, Arabic/Arabizi aliases, EN/FR/Tunisian concept expansions
scripts/
  package_release.py           Builds dist/{verified.tar.gz, choufli-hal-search-skill.zip, choufli-hal.mcpb}
  parse_manifest.py            merges all playlist dumps -> data/manifest.json
  download_transcripts.py      YouTube Arabic auto-captions (json3)
  parse_raw_transcripts.py     json3 -> data/parsed
  prepare_episode_buckets.py   splits episodes into good captions vs broken ASR
  wf_verify_good_captions.py   LLM workflow: correct good captions into Tunisian + French
  download_broken_audio.py     audio for episodes whose YouTube ASR is broken
  split_audio_chunks.py        6-min mono mp3 chunks
  wf_transcribe_audio.py       LLM workflow: transcribe audio chunks (Gemini Flash)
data/
  verified/{EP}_{VID}.json     ★ SOURCE OF TRUTH: one file per episode
  transcripts/{EP}_{VID}.md    readable transcript with scene TOC + YouTube ?t= links
  transcripts/{EP}_{VID}.srt   subtitles (drop next to a video file)
  manifest.json                135 episodes (with source playlist) + unavailable entries
  playlist*_meta.json          raw yt-dlp playlist dumps (primary, secondary, 2008)
  episode_buckets.json         which episodes used captions vs audio
  raw_json3/, parsed/          original YouTube auto-captions (raw + parsed)
  good_cache/, chunk_cache/    raw per-slice / per-chunk LLM outputs (resume / re-merge without re-running)
```

**Not committed** (see `.gitignore`):
- `data/audio*`: about 1.7 GB of audio, which can be downloaded again.
- `data/videos/`, `clips/` and `bin/`.
- The derived index, `data/choufli_hal_rag.db` (about 120 MB, over GitHub's 100 MB per-file limit) and `data/scene_tfidf.bin`. Any command rebuilds them automatically.

## Episode JSON schema

```jsonc
// data/verified/S2008E02_enN5BsGBA-w.json
{
  "episode_code": "S2008E02", "video_id": "enN5BsGBA-w", "season": 2008, "episode_number": 2,
  "title_ar": "مسلسل شوفلي حل - الموسم 2008 - الحلقة الثانية", "duration_sec": 2095,
  "url": "https://www.youtube.com/watch?v=enN5BsGBA-w",
  "source": "youtube_captions_verified",            // or "audio_transcribed"
  "episode_summary_en": "...", "episode_summary_fr": "...", "characters": ["Slimen", "Beji", ...],
  "scenes": [{ "start_sec": 241, "end_sec": 370,
               "title_en": "Beji Volunteers as Electrician for Slimen's New House", "title_fr": "...",
               "summary_en": "...", "summary_fr": "...", "characters": ["Slimen", "Beji", ...],
               "location": "Slimen's Clinic (Cabinet)", "tags": [...] }],
  "lines":  [{ "id": 72, "start_ms": 343520, "end_ms": 349919, "start_ts": "05:43", "end_ts": "05:49",
               "speaker": "Beji", "clean_text": "تخلّص؟ برّا، أنت صاحبي وعشيري نحسبلك 50 دينار، شـ...", "raw_text": "..." }]
}
```

---

## How the transcripts were made

```mermaid
flowchart LR
  A["YouTube playlists (3)"] --> B["yt-dlp: ar auto-captions"]
  B --> C{"≥1000 words?"}
  C -- "yes (60 eps)" --> D["Gemini Flash: correct into Tunisian + French, speakers, scenes"]
  C -- "no, broken ASR (75 eps)" --> E["Download audio → 6-min chunks"]
  E --> F["Gemini Flash: transcribe audio, speakers, scenes"]
  D --> G["data/verified/*.json"]
  F --> G
  G --> H["build_rag_index.py: SQLite FTS5 + TF-IDF + MD/SRT"]
  H --> I["choufli_rag.py search / transcript / clip"]
```

1. **Fetch**: yt-dlp downloads the Arabic auto-captions (`ar-orig`, json3) for every available episode.
2. **Triage**: 60 episodes had usable captions (≥1000 words). The other 75 had **broken YouTube ASR**:
   mostly `[موسيقى]` ("[music]") tags and under 5% of the dialogue, because YouTube's ASR doesn't handle Tunisian Darija.
3. **Verify (60 episodes, including all of Season 2008)**: Gemini Flash corrects the captions into authentic
   Tunisian dialect with French terms in Latin script, and adds speaker attribution and scene segmentation with EN/FR titles and summaries.
4. **Transcribe (75 episodes)**: the audio is split into 6-min chunks. Gemini Flash transcribes each chunk
   (Tunisian Arabic script + inline French, speakers, scenes), and the chunks are merged with absolute timestamps.
5. **Index**: SQLite FTS5 over scenes, 45 s windows and lines, plus a word and char n-gram TF-IDF.
   Search uses hybrid reciprocal-rank fusion, then reranks with **concept coverage** dominating
   (EN/FR/Tunisian synonym expansion and light English stemming), plus title/location and character bonuses.
6. **Sanity checks** (all 135 pass): timestamps stay within the episode duration and in order, line density is normal, and the text is mostly Arabic script.

## Adding more episodes / playlists

```bash
# 1. dump the playlist
./bin/yt-dlp --flat-playlist -J "https://www.youtube.com/playlist?list=<ID>" > data/playlist4_meta.json
# 2. register it in PLAYLISTS in scripts/parse_manifest.py, then:
python3 scripts/parse_manifest.py
python3 scripts/download_transcripts.py
python3 scripts/parse_raw_transcripts.py
python3 scripts/prepare_episode_buckets.py
# 3. good captions -> run scripts/wf_verify_good_captions.py (Antigravity run_workflow)
#    broken ASR    -> python3 scripts/download_broken_audio.py && python3 scripts/split_audio_chunks.py
#                     then run scripts/wf_transcribe_audio.py with Args {"seasons": [...]}
# 4. rebuild
python3 choufli_rag.py build
```

Both workflows cache every slice/chunk, so they only process what's missing and are safe to re-run.

## Clip cutting setup

`clip` uses a local video from `data/videos/` (any file whose name contains the video id) with ffmpeg if one is present.
Otherwise it downloads just the requested section with yt-dlp. Older yt-dlp builds often get HTTP 403 from YouTube.
What works:

```bash
mkdir -p bin
curl -L -o bin/yt-dlp https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp && chmod +x bin/yt-dlp
curl -fsSL https://deno.land/install.sh | DENO_INSTALL=$PWD/bin/.deno sh && ln -sf $PWD/bin/.deno/bin/deno bin/deno
# ffmpeg must be on PATH (e.g. sudo apt install ffmpeg)
```

The CLI picks up `bin/yt-dlp` and `bin/deno` (`--js-runtimes deno:bin/deno`) automatically.

## Using it from an AI agent

See [Install as an AI Agent Skill or MCP](#install-as-an-ai-agent-skill-or-mcp) above. Ask
*"find the scene where Beji installs the alarm at Slimen's villa"* and the agent runs
search → transcript (and optionally `clip` when running locally with `yt-dlp`/`ffmpeg`).
Other tools can call `python3 choufli_rag.py search "<q>" --json` or connect to
`skills/choufli-hal-search/scripts/choufli_mcp.py` over stdio MCP.

## Known limitations

- **Line granularity differs by source.** Caption-based episodes, including all of Season 2008, keep YouTube's
  caption timing, so one line can be a fragment or contain two speakers separated by `—`.
  Audio-transcribed episodes have one utterance per line.
- **Speaker labels** are model-inferred: about 5–10% are `Unknown`, and minor characters are often labelled `Guest`/`Client`/`Patient`.
- **Timestamps** are accurate to a few seconds. `clip` adds no padding, so widen the range by 1–2 s if a cut feels tight.
- The search is lexical/TF-IDF plus concept expansion, not neural embeddings. Very abstract queries work better when rephrased
  with concrete characters, places or objects.

## License

Code and tooling are MIT (see `LICENSE`). The show, its audio/video and its dialogue belong to their respective
rights holders. The transcripts are provided for personal research and search purposes.
