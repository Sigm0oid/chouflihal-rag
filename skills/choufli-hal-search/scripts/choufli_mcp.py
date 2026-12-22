#!/usr/bin/env python3
"""Zero-dependency stdio MCP server for Choufli Hal Transcript RAG.

Implements Model Context Protocol (JSON-RPC 2.0 over newline-delimited stdio)
using only the Python standard library. Responds to `initialize` and `tools/list`
immediately and lazily initializes/caches the local SQLite + TF-IDF index on the
first tool call so clients never time out during handshake.
"""

import json
from pathlib import Path
import sqlite3
import sys
import traceback

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from choufli_rag import (  # noqa: E402
    ensure_index,
    get_stats_data,
    get_transcript_text,
    list_episodes_data,
    search_rag,
)

SERVER_INFO = {"name": "choufli-hal", "version": "1.0.0"}
SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

TOOLS = [
    {
        "name": "search_scenes",
        "description": (
            "Search verified transcripts of the Tunisian sitcom Choufli Hal (2005-2009, 135 episodes) "
            "by moment, character, object, location, or quote. Accepts English, French, Tunisian Arabic, "
            "or Arabizi. Returns episode codes, scene/short timestamps, YouTube ?t= links, summaries, "
            "and dialogue excerpts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query in English, French, Tunisian Arabic, or Arabizi.",
                },
                "top": {
                    "type": "integer",
                    "description": "Maximum number of results to return (default 5, max 20).",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 20,
                },
                "season": {
                    "type": "integer",
                    "description": "Optional season filter: 2005, 2006, 2007, 2008, 2009, or 0 for specials.",
                },
                "character": {
                    "type": "string",
                    "description": "Optional character filter (e.g. Beji, Slimen, Sboui, Fadhila, Zina, Azza, Dalenda, Janet).",
                },
                "mode": {
                    "type": "string",
                    "enum": ["scenes", "lines"],
                    "default": "scenes",
                    "description": "'scenes' returns ranked scenes with best 45s short window; 'lines' locates exact dialogue quotes.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_transcript",
        "description": (
            "Read the verified Tunisian Arabic + French transcript for a Choufli Hal episode "
            "(by episode code like S2008E02, SP01, or YouTube video ID), optionally sliced by start/end timestamps."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode": {
                    "type": "string",
                    "description": "Episode code (e.g. S2008E02, SP01) or YouTube video ID.",
                },
                "start": {
                    "type": "string",
                    "description": "Optional start timestamp (MM:SS, HH:MM:SS, or seconds).",
                },
                "end": {
                    "type": "string",
                    "description": "Optional end timestamp (MM:SS, HH:MM:SS, or seconds).",
                },
            },
            "required": ["episode"],
        },
    },
    {
        "name": "list_episodes",
        "description": "List indexed Choufli Hal episodes with video IDs, durations, scene/line counts, and YouTube URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "season": {
                    "type": "integer",
                    "description": "Optional season filter (2005-2009, or 0 for specials).",
                },
            },
        },
    },
    {
        "name": "get_rag_stats",
        "description": "Return index coverage statistics (episode, scene, window, and line counts per season).",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
]


class _State:
    def __init__(self) -> None:
        self.paths: dict | None = None
        self.conn: sqlite3.Connection | None = None

    def ready(self) -> tuple[sqlite3.Connection, dict]:
        if self.paths is None:
            self.paths = ensure_index(force_rebuild=False)
        if self.conn is None:
            self.conn = sqlite3.connect(str(self.paths["db_path"]))
        return self.conn, self.paths

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None


STATE = _State()


def _handle_tool_call(name: str, arguments: dict) -> dict:
    conn, paths = STATE.ready()

    if name == "search_scenes":
        query = str(arguments.get("query", "")).strip()
        if not query:
            raise ValueError("Missing required parameter: query")
        top = max(1, min(20, int(arguments.get("top", 5))))
        season_raw = arguments.get("season")
        season = int(season_raw) if season_raw is not None else None
        character = arguments.get("character")
        mode = arguments.get("mode", "scenes")
        if mode not in ("scenes", "lines"):
            raise ValueError("mode must be 'scenes' or 'lines'")

        results = search_rag(
            conn,
            query=query,
            top_k=top,
            season=season,
            character=character,
            mode=mode,
            tfidf_path=paths["tfidf_path"],
        )
        # Keep response compact by omitting full multi-minute scene_dialogue (use get_transcript for full text)
        compact = []
        for item in results:
            trimmed = {k: v for k, v in item.items() if k != "scene_dialogue"}
            compact.append(trimmed)
        return {
            "content": [
                {"type": "text", "text": json.dumps(compact, ensure_ascii=False, indent=2)}
            ]
        }

    if name == "get_transcript":
        episode = str(arguments.get("episode", "")).strip()
        if not episode:
            raise ValueError("Missing required parameter: episode")
        text = get_transcript_text(
            conn,
            episode=episode,
            start=arguments.get("start"),
            end=arguments.get("end"),
        )
        return {"content": [{"type": "text", "text": text}]}

    if name == "list_episodes":
        season_raw = arguments.get("season")
        season = int(season_raw) if season_raw is not None else None
        episodes = list_episodes_data(conn, season=season)
        return {
            "content": [
                {"type": "text", "text": json.dumps(episodes, ensure_ascii=False, indent=2)}
            ]
        }

    if name == "get_rag_stats":
        stats = get_stats_data(conn, paths["db_path"])
        return {
            "content": [
                {"type": "text", "text": json.dumps(stats, ensure_ascii=False, indent=2)}
            ]
        }

    raise KeyError(f"Unknown tool: {name}")


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _dispatch(msg: dict) -> dict | None:
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications have no id and expect no response
    if req_id is None:
        return None

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            result = _handle_tool_call(tool_name, arguments)
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    if method in ("resources/list", "prompts/list"):
        key = "resources" if method.startswith("resources") else "prompts"
        return {"jsonrpc": "2.0", "id": req_id, "result": {key: []}}

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": f"Parse error: {exc}"},
                    }
                )
                continue
            resp = _dispatch(msg)
            if resp is not None:
                _send(resp)
    finally:
        STATE.close()


if __name__ == "__main__":
    main()
