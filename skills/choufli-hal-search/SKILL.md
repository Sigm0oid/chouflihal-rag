---
name: choufli-hal-search
description: >-
  Find exact scenes, quotes, and timestamps in the Tunisian sitcom "Choufli Hal" (شوفلي حل,
  2005-2009) from verified Tunisian-dialect transcripts, and optionally cut the matching video
  short. Use when the user asks to find a Choufli Hal scene, character moment, quote, episode,
  YouTube timestamp link, transcript excerpt, or short clip.
---

# Choufli Hal transcript search & clip cutting

Verified Tunisian Darija + French transcripts for 135 episodes (seasons 2005–2009 + New Year
special `SP01`). Runs locally with pure Python 3 stdlib (zero external Python dependencies).

If the `choufli-hal` MCP tools (`search_scenes`, `get_transcript`, `list_episodes`, `get_rag_stats`)
are available in your session, prefer calling them directly. Otherwise run the bundled script
`scripts/choufli_rag.py` located in this skill's directory (on first run outside a repo clone, it
automatically downloads the ~5 MB verified transcripts archive into `~/.cache/choufli-rag/` and
builds the local search index once in ~20 s).

## Workflow

1. **Search** for the scene or quote:
   - MCP: `search_scenes(query="<query>", top=8)` (optional `season`, `character`, `mode="lines"`).
   - CLI (run from any directory using this skill's script path):
     ```bash
     python3 <skill_dir>/scripts/choufli_rag.py search "<query>" --top 8
     ```
   - Queries work in English, French, Tunisian Arabic, or Arabizi
     (e.g. `"baji working as electrician at slimen new villa"`, `"الباجي يصلح الضو"`, `"psychiatre"`).
   - Filters: `--season 2005|2006|2007|2008|2009|0` (`0` = specials),
     `--character Beji|Slimen|Sboui|Fadhila|Zina|Azza|Dalenda|Janet|...`.
   - Use `--mode lines` to locate an exact quote; `--json` for structured output.
   - If English results are weak, retry with Tunisian/French words the characters actually say
     (see `<skill_dir>/scripts/choufli_hal_domain.py` for character aliases and concept expansions).

2. **Verify** the exact moment by reading the transcript around the hit:
   - MCP: `get_transcript(episode="S2008E02", start="04:20", end="06:00")`.
   - CLI:
     ```bash
     python3 <skill_dir>/scripts/choufli_rag.py transcript S2008E02 --start 04:20 --end 06:00
     ```
   - Tighten start/end around the actual exchange (add ~2 s padding on each side when cutting).

3. **Optionally cut the short** (only if the user asked for a video file; requires `yt-dlp` + `ffmpeg`
   or local videos):
   ```bash
   python3 <skill_dir>/scripts/choufli_rag.py clip S2008E02 04:35 05:26
   ```

4. **Reply** with the episode code, scene title, clickable YouTube `?t=` link, timestamp range,
   a few key dialogue lines, and the clip path if cut.

Other CLI commands: `episodes [--season N]`, `stats`, `build`.
