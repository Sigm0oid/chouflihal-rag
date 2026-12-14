---
name: choufli-hal-search
description: >-
  Find exact scenes/moments in the Tunisian sitcom "Choufli Hal" (شوفلي حل) from its
  verified Tunisian-dialect transcripts, and cut the matching video short. Use when the
  user asks things like "find the scene where Beji fixes the lighting in Slimen's house",
  wants a timestamp/quote/transcript from a Choufli Hal episode, or wants a clip cut.
---

# Choufli Hal transcript search & clip cutting

All data is local in this repo. Transcripts are Tunisian Darija in Arabic script with
French terms in Latin script. Never re-download transcripts; `data/verified/` is the
source of truth.

## Steps

1. **Search** (index auto-builds on first run, ~15 s):
   ```bash
   python3 choufli_rag.py search "<query>" --top 8
   ```
   - Queries work in English, French, Tunisian Arabic, or Arabizi
     (e.g. `"baji is fixing lighting in Slimen house"`, `"الباجي يصلح الضو"`, `"psychiatre"`).
   - Filters: `--season 2005|2006|2007|2008|2009|0` (0 = specials), `--character Beji|Slimen|Sboui|Fadhila|Azza|Dalenda|Janet|...`.
   - `--mode lines` to locate an exact quote; `--json` for machine-readable output.
   - If results are weak, retry with Tunisian/Arabic keywords and character names
     (see `scripts/choufli_hal_domain.py` for aliases and concept expansions).
2. **Verify** the moment by reading the transcript around the hit:
   ```bash
   python3 choufli_rag.py transcript S2005E21 --start 34:00 --end 37:00
   ```
   Tighten start/end to the actual exchange (add ~2 s padding on each side).
3. **Cut the short** (needs network + yt-dlp/deno, or a local file in `data/videos/`):
   ```bash
   python3 choufli_rag.py clip S2005E21 34:56 35:48
   ```
   Output goes to `clips/`.
4. Report to the user: episode code, title, YouTube link with `?t=`, time range, a few
   dialogue lines, and the clip path.

Other commands: `episodes [--season N]`, `stats`, `build`.
Per-episode readable transcripts: `data/transcripts/{EPCODE}_{VIDEOID}.md` / `.srt`.
