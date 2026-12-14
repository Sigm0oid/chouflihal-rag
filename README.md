# شوفلي حل · Choufli Hal Transcript RAG

Searchable, timestamped, **verified Tunisian-dialect transcripts** of the Tunisian sitcom
*Choufli Hal* (شوفلي حل). The French greetings and technical/medical terms that the characters use are kept in Latin script.
Built to **find the exact moment** of a discussion, e.g. *"Beji is fixing the lighting in
Slimen's house"*, and **cut it as a short clip**.

Source playlists (merged, deduplicated by episode code):
- Primary: <https://www.youtube.com/playlist?list=PLGVCmnMvZA2_q2ee6Q2VSRiYfImKHwUhe>
- Secondary, which fills episodes deleted/private in the primary: <https://www.youtube.com/playlist?list=PLPx6HWQk-A0h5Og71MXJnosuUkE_oPoJB>
- Season 2008: <https://www.youtube.com/playlist?list=PLJ42SUYk3_Q_n8dmyc_2QOwiP5sN2ax6D>

> [!NOTE]
> All transcripts are committed to this repo. Cloning it is enough to search; nothing has
> to be re-fetched from YouTube or re-transcribed.

---

## Quick start

```bash
git clone https://github.com/Sigm0oid/chouflihal-rag.git
cd chouflihal-rag
pip install -r requirements.txt          # just numpy

# Search. The SQLite/TF-IDF index auto-builds from data/verified on first run (~15 s)
python3 choufli_rag.py search "baji is fixing lighting in Slimen house"
python3 choufli_rag.py search "baji working as electrician at slimen new villa"   # -> S2008E02
python3 choufli_rag.py search "الباجي يصلح الضو" --character Beji
python3 choufli_rag.py search "psychiatre" --season 2007 --mode lines

# Read the transcript around a hit
python3 choufli_rag.py transcript S2005E21 --start 34:00 --end 37:00

# Cut the short (needs yt-dlp + ffmpeg, see "Clip cutting")
python3 choufli_rag.py clip S2005E21 34:56 35:48      # -> clips/S2005E21_34-56_to_35-48.mp4
```

Other commands: `episodes [--season N]`, `stats`, `build` (force index rebuild).
`search` options: `--top N`, `--season`, `--character`, `--mode scenes|lines`, `--compact`, `--json`.

Example output:

```
[1] S2005E21 — Beji Sets Up Champs-Élysées Lights and Gets Annoyed by Slimen's Réveillon Scoop  (match=5/5: Beji, fixing, lighting, Slimen, house)
    Scene range : 34:42 – 36:22  (https://youtu.be/KLedwnt5DaA?t=2082)
    Best short  : 34:56 – 35:48  (https://youtu.be/KLedwnt5DaA?t=2096)
    Characters  : Slimen, Beji, Zina  |  Location: Slimen's House
    Summary (EN): Slimen praises Beji's dazzling New Year's Eve lighting decorations, comparing them to the Champs-Élysées ...
    Cut short   : python3 choufli_rag.py clip S2005E21 34:56 35:48
```

---

## What's inside

| Item | Count |
|---|---|
| Playlist entries | 130 + 134 + 29 (three playlists, merged into 135 unique episodes) |
| Seasons | 2005 (31 eps), 2006 (29, E18 missing), 2007 (30), 2008 (29, E12 missing), 2009 (15), plus special `SP01` (New Year, 1 h 50) |
| Verified episodes in this repo | **135 / 135** available (86 hours) |
| Scenes (titled + summarized EN/FR) | 3,540 |
| Timestamped dialogue lines | 63,031 |
| 45 s overlapping clip windows | 15,045 |
| Source | 60 from verified YouTube captions, 75 transcribed from audio |

### Repository layout

```
choufli_rag.py                 CLI: search / transcript / clip / episodes / stats / build
requirements.txt
.agents/skills/choufli-hal-search/SKILL.md   Antigravity agent skill (auto-discovered)
scripts/
  choufli_hal_domain.py        characters, Arabic/Arabizi aliases, EN/FR/Tunisian concept expansions
  build_rag_index.py           data/verified -> SQLite (FTS5) + TF-IDF + MD/SRT exports
  parse_manifest.py            merges all playlist dumps -> data/manifest.json
  download_transcripts.py      YouTube ar auto-captions (json3)
  parse_raw_transcripts.py     json3 -> data/parsed
  prepare_episode_buckets.py   splits episodes into good captions vs broken ASR
  wf_verify_good_captions.py   LLM workflow: correct good YouTube captions into Tunisian + French
  download_broken_audio.py     audio for episodes whose YouTube ASR is broken
  split_audio_chunks.py        6-min mono mp3 chunks
  wf_transcribe_audio.py       LLM workflow: transcribe audio chunks (Gemini Flash)
data/
  verified/{EP}_{VID}.json     ★ SOURCE OF TRUTH: one file per episode
  transcripts/{EP}_{VID}.md    human-readable transcript with scene TOC + YouTube ?t= links
  transcripts/{EP}_{VID}.srt   subtitles (drop next to a video file)
  manifest.json                135 episodes (with source playlist) + unavailable entries
  playlist_meta.json           raw yt-dlp dump, primary playlist
  playlist2_meta.json          raw yt-dlp dump, secondary playlist
  playlist3_meta.json          raw yt-dlp dump, Season 2008 playlist
  episode_buckets.json         which episodes used captions vs audio
  raw_json3/, parsed/          original YouTube auto-captions (raw + parsed)
  good_cache/, chunk_cache/    raw per-slice / per-chunk LLM outputs (lets you resume or re-merge)
```

**Not committed** (see `.gitignore`): `data/audio*` (~1.6 GB, re-downloadable),
`data/videos/`, `clips/`, `bin/`, and the derived index `data/choufli_hal_rag.db` (~100 MB)
plus `data/scene_tfidf.npz`. The index is rebuilt automatically.

### Episode JSON schema (`data/verified/*.json`)

```jsonc
{
  "episode_code": "S2005E01", "video_id": "-98T_avi7-M", "season": 2005, "episode_number": 1,
  "title_ar": "...", "duration_sec": 1951, "url": "https://www.youtube.com/watch?v=...",
  "source": "audio_transcribed" | "youtube_captions_verified",
  "episode_summary_en": "...", "episode_summary_fr": "...", "characters": ["Slimen", ...],
  "scenes": [{ "start_sec": 0, "end_sec": 61, "title_en": "...", "title_fr": "...",
               "summary_en": "...", "summary_fr": "...", "characters": [...],
               "location": "...", "tags": [...] }],
  "lines":  [{ "id": 1, "start_ms": 62000, "end_ms": 65000, "start_ts": "01:02", "end_ts": "01:05",
               "speaker": "Zina", "clean_text": "أماني! فاطمة!", "raw_text": "" }]
}
```

---

## How the transcripts were made

1. **Fetch**: yt-dlp downloaded the Arabic auto-captions (`ar-orig`, json3) for all 135 available episodes.
2. **Triage**: 60 episodes had usable captions (≥1000 words). 75 had **broken YouTube ASR**:
   mostly `[موسيقى]` ("[music]") tags and under 5% of the dialogue, because YouTube's ASR doesn't handle Tunisian Darija.
3. **Verify (60 eps)**: Gemini Flash corrected the captions into authentic Tunisian dialect,
   with French terms in Latin script, speaker attribution, and scene segmentation.
   Source tag: `youtube_captions_verified`.
4. **Transcribe (75 eps)**: the audio was split into 6-min chunks and Gemini Flash transcribed each chunk
   (Tunisian Arabic script + inline French, speakers, scenes with EN/FR titles and summaries).
   Chunks were then merged with absolute timestamps. Source tag: `audio_transcribed`.
5. **Index**: SQLite with FTS5 over scenes, 45 s/20 s-stride clip windows, and lines, plus a
   word and char n-gram TF-IDF. Search uses hybrid reciprocal-rank fusion, then reranks by
   concept coverage (EN/FR/Tunisian synonym expansion), a character bonus, and a title/location bonus.

### Status

- ✅ All 135 available episodes verified and indexed (sanity-checked: timestamps within
  episode duration and in order, normal line density, Arabic-script dominant).
- To re-run any part of the pipeline: the caches in `data/good_cache/` and `data/chunk_cache/`
  mean the workflows only process missing pieces. After editing `data/verified/`, run `python3 choufli_rag.py build`.
- ❌ Not available anywhere: **S2006E18** and **S2008E12** (missing from all playlists). The 58 unavailable
  entries (28 + 30 private/deleted videos) are listed under `unavailable` in `data/manifest.json`.
- Episode codes: `S{season}E{nn}`. Specials use `SP{nn}` with season `0` (`--season 0`).

---

## Clip cutting

`clip` uses a local video from `data/videos/` (any file whose name contains the video id)
with ffmpeg if one is present. Otherwise it downloads just the requested section with yt-dlp.

YouTube often returns HTTP 403 for media downloads with older yt-dlp builds. What works:

```bash
mkdir -p bin
curl -L -o bin/yt-dlp https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp && chmod +x bin/yt-dlp
curl -fsSL https://deno.land/install.sh | DENO_INSTALL=$PWD/bin/.deno sh && ln -sf $PWD/bin/.deno/bin/deno bin/deno
```

The CLI picks up `bin/yt-dlp` and `bin/deno` (`--js-runtimes deno:bin/deno`) automatically.

## Using it from an AI agent

When you open this repo in Antigravity, the skill `.agents/skills/choufli-hal-search` is discovered automatically.
Ask *"find the scene where Sboui …"* and the agent runs search → transcript → clip.
Other agents can call `python3 choufli_rag.py search "<q>" --json`.

## License

Code and tooling are MIT (see `LICENSE`). The show, its audio/video and dialogue belong to their
respective rights holders. The transcripts are provided for personal research and search purposes.
