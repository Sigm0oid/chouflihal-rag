#!/usr/bin/env python3
"""Build distributable release artifacts for Choufli Hal RAG (pure Python stdlib).

Generates in dist/:
  1. verified.tar.gz              (~5 MB)  All verified episode JSONs (auto-downloaded by remote skills)
  2. choufli-hal-search-skill.zip (~5 MB)  Self-contained offline Agent Skill bundle (Claude/Gemini/Kimi/Codex)
  3. choufli-hal.mcpb             (~5 MB)  Self-contained offline MCP Bundle for Claude Desktop drag-and-drop
"""

import argparse
from pathlib import Path
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
VERIFIED_DIR = ROOT / "data" / "verified"
SKILL_DIR = ROOT / "skills" / "choufli-hal-search"
MCPB_MANIFEST = ROOT / "mcpb" / "manifest.json"
SKILL_SCRIPTS = (
    "choufli_hal_domain.py",
    "build_rag_index.py",
    "choufli_rag.py",
    "choufli_mcp.py",
)


def build_verified_tarball(out_path: Path) -> Path:
    files = sorted(VERIFIED_DIR.glob("*.json"))
    if not files:
        raise FileNotFoundError(f"No verified JSON files found in {VERIFIED_DIR}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_path, "w:gz") as tf:
        for f in files:
            tf.add(f, arcname=f"verified/{f.name}")
    return out_path


def build_skill_zip(out_path: Path, verified_tarball: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prefix = "choufli-hal-search"
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(SKILL_DIR / "SKILL.md", f"{prefix}/SKILL.md")
        for script_name in SKILL_SCRIPTS:
            zf.write(SKILL_DIR / "scripts" / script_name, f"{prefix}/scripts/{script_name}")
        # Store already-gzipped archive uncompressed inside zip for speed
        zf.write(verified_tarball, f"{prefix}/assets/verified.tar.gz", compress_type=zipfile.ZIP_STORED)
    return out_path


def build_mcpb_bundle(out_path: Path, verified_tarball: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(MCPB_MANIFEST, "manifest.json")
        if (ROOT / "LICENSE").is_file():
            zf.write(ROOT / "LICENSE", "LICENSE")
        for script_name in SKILL_SCRIPTS:
            zf.write(SKILL_DIR / "scripts" / script_name, f"scripts/{script_name}")
        zf.write(verified_tarball, "assets/verified.tar.gz", compress_type=zipfile.ZIP_STORED)
    return out_path


def main() -> None:
    p = argparse.ArgumentParser(description="Package Choufli Hal RAG release bundles")
    p.add_argument("--out-dir", type=Path, default=ROOT / "dist", help="Output directory (default: dist/)")
    args = p.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    verified_tar = build_verified_tarball(out_dir / "verified.tar.gz")
    skill_zip = build_skill_zip(out_dir / "choufli-hal-search-skill.zip", verified_tar)
    mcpb_file = build_mcpb_bundle(out_dir / "choufli-hal.mcpb", verified_tar)

    for artifact in (verified_tar, skill_zip, mcpb_file):
        print(f"Built {artifact} ({artifact.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
