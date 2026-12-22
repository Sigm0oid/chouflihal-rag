"""Compatibility re-export for skills/choufli-hal-search/scripts/choufli_hal_domain.py."""

from pathlib import Path
import sys

SKILL_SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "choufli-hal-search" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

from choufli_hal_domain import *  # noqa: E402, F401, F403
