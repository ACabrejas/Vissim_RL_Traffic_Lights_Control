"""Keep the feature indexes discoverable in both checkout and source archive."""
from pathlib import Path
import re

import pytest

from junctionrl.experiments.algorithms import REGISTRY
from junctionrl.reward_catalog import REWARD_CATALOG

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def test_navigation_and_local_images():
    nav = (ROOT / "mkdocs.yml").read_text(encoding="utf8")
    for chapter in DOCS.glob("*.md"):
        assert chapter.name in nav, chapter
        text = chapter.read_text(encoding="utf8")
        for target in re.findall(r"!\[[^\]]*\]\(([^ )]+)", text):
            if not target.startswith("https://"):
                assert (chapter.parent / target).is_file(), (chapter, target)


def test_online_method_reference():
    text = (DOCS / "methods.md").read_text(encoding="utf8")
    assert set(REGISTRY) <= set(re.findall(r"\| `([a-z0-9_]+)` \|", text))


def test_all_reward_headings():
    text = (DOCS / "reward-reference.md").read_text(encoding="utf8")
    names = re.findall(r"^## ([a-z0-9_]+)$", text, re.MULTILINE)
    assert len(names) == len(REWARD_CATALOG)
    assert set(names) == set(REWARD_CATALOG)


def test_reward_formulas_and_examples_current():
    pytest.importorskip("gymnasium")
    pytest.importorskip("traci")
    from examples.reward_reference import entries, markdown
    data = list(entries())
    assert markdown(data) == (DOCS / "reward-reference.md").read_text(encoding="utf8")
    assert sum(x["online"] == "Vehicle or mixed" for x in data) == 37
    assert sum(x["online"] == "External measurements" for x in data) == 8
