#!/usr/bin/env python3
"""Compatibility wrapper for skills/choufli-hal-search/scripts/build_rag_index.py."""

from pathlib import Path
import sys

SKILL_SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "choufli-hal-search" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

from build_rag_index import *  # noqa: E402, F401, F403
from build_rag_index import main  # noqa: E402

if __name__ == "__main__":
    main()
