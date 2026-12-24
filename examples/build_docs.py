"""Build a portable MkDocs site from the public guides."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote

from mkdocs.commands.build import build
from mkdocs.config import load_config


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/ACabrejas/JunctionRL/blob/main"
LINK = re.compile(r"(!?\[[^\]]*\]\()([^\s)]+)(\))")


def _repo_url(target: str) -> str:
    path, marker, fragment = target.partition("#")
    normalized = path.replace("\\", "/")
    url = f"{REPOSITORY}/{quote(normalized, safe='/')}"
    return url + (marker + fragment if marker else "")


def _rewrite_markdown(source: Path, destination: Path, staged_root: Path):
    text = source.read_text(encoding="utf-8")
    relative = source.relative_to(ROOT).as_posix()
    base = source.parent

    def replace(match):
        target = match.group(2)
        if target.startswith(("https://", "http://", "mailto:", "#", "/")):
            return match.group(0)
        local = (base / target.split("#", 1)[0]).resolve()
        try:
            local.relative_to(ROOT)
        except ValueError:
            return match.group(1) + _repo_url(relative) + match.group(3)
        staged = staged_root / local.relative_to(ROOT)
        if staged.exists():
            internal = os.path.relpath(staged, destination.parent).replace("\\", "/")
            if "#" in target:
                internal += "#" + target.split("#", 1)[1]
            return match.group(1) + internal + match.group(3)
        return match.group(1) + _repo_url(local.relative_to(ROOT).as_posix()) + (
            ("#" + target.split("#", 1)[1]) if "#" in target else ""
        ) + match.group(3)

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(LINK.sub(replace, text), encoding="utf-8")


def stage(destination: Path):
    docs = ROOT / "docs"
    target = destination / "docs"
    shutil.copytree(docs, target, ignore=shutil.ignore_patterns(".*", "__pycache__"))
    (target / "index.md").unlink()
    for source in docs.glob("*.md"):
        output = destination if source.name == "index.md" else target
        _rewrite_markdown(source, output / source.name, destination)


def main():
    output = ROOT / ".venv" / "site"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="junctionrl-docs-") as temp:
        staged = Path(temp) / "source"
        staged.mkdir()
        stage(staged)
        config = load_config(
            config_file=str(ROOT / "mkdocs.yml"),
            docs_dir=str(staged),
            site_dir=str(output),
            strict=True,
        )
        build(config)
    print(f"Built {output}")


if __name__ == "__main__":
    main()
