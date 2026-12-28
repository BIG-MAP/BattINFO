"""The maintainers of each publisher prefix: def/{prefix}/README.md and scripts/check_prefix_maintainers.py."""

from __future__ import annotations

import base64
import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "def-vocabularies" / "def"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from battinfo.namespace import PUBLISHER_PREFIXES  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "check_prefix_maintainers", ROOT / "scripts" / "check_prefix_maintainers.py"
)
assert spec and spec.loader
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
vocabularies = sys.modules["check_def_vocabularies"]

HEAD = "b" * 40


def _review(login: str, state: str = "APPROVED", commit: str = HEAD) -> dict[str, Any]:
    return {"user": {"login": login}, "state": state, "commit_id": commit}


def _readme(def_dir: Path, prefix: str, *logins: str) -> None:
    path = def_dir / prefix / "README.md"
    path.parent.mkdir(parents=True)
    items = "".join(f"- [Someone](https://github.com/{login})\n" for login in logins)
    path.write_text(f"# Prefix {prefix}\n\nHolder: A publisher\n\n## Maintainers\n\n{items}", encoding="utf-8")


@pytest.fixture
def def_dir(tmp_path: Path) -> Path:
    _readme(tmp_path, "1000", "root-keeper")
    _readme(tmp_path, "1234", "Ann-Example", "bob")
    return tmp_path


def test_every_allocated_prefix_lists_a_maintainer() -> None:
    for prefix in PUBLISHER_PREFIXES:
        assert gate.maintainers_of(prefix), prefix


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("Holder: BattINFO", "Holder: Someone else", "has no one line 'Holder: BattINFO'"),
        ("Holder: BattINFO", "Holder: BattINFO\nHolder: BattINFO", "has no one line 'Holder: BattINFO'"),
        ("- [A Maintainer](https://github.com/a-maintainer)\n", "", "lists nobody"),
        ("## Maintainers", "## People", "lists nobody"),
        ("(https://github.com/a-maintainer)", "(https://example.org/a-maintainer)", "is not written"),
        ("(https://github.com/a-maintainer)", "(https://github.com/-a)", "is not written"),
        ("[A Maintainer]", "[ ]", "is not written"),
    ],
)
def test_a_prefix_readme_that_breaks_the_rules_is_reported(tmp_path: Path, old: str, new: str, problem: str) -> None:
    copy = shutil.copytree(FIXTURE, tmp_path / "def")
    path = copy / "1000" / "README.md"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    problems = vocabularies.check(copy)
    assert len(problems) == 1
    assert problems[0].startswith("def/1000/README.md: ") and problem in problems[0]


def test_a_prefix_without_a_readme_is_reported(tmp_path: Path) -> None:
    copy = shutil.copytree(FIXTURE, tmp_path / "def")
    (copy / "1000" / "README.md").unlink()
    assert vocabularies.check(copy) == ["def/1000: has no README.md, which names its holder and maintainers"]


def test_only_the_maintainers_section_counts() -> None:
    text = (
        "# Prefix 1234\n\n- [No](https://github.com/no)\n\n## Maintainers\n\n"
        "- [Ann](https://github.com/ann), interim\n\n## Thanks\n\n- [Nor](https://github.com/nor)\n"
    )
    assert vocabularies.listed_maintainers(text) == (["ann"], [])


def test_the_prefixes_a_change_touches() -> None:
    paths = ["def/1234/1.0.0/vocab.ttl", "def/README.md", "tests/def/1000/x", "def/1000/README.md"]
    assert gate.prefixes_of(paths) == {"1000", "1234"}
    before = {"prefixes": [{"prefix": "1000", "holder": "A"}, {"prefix": "1234", "holder": "B"}]}
    after = {"prefixes": [{"prefix": "1000", "holder": "A"}, {"prefix": "1234", "holder": "C"}, {"prefix": "1235"}]}
    assert gate.changed_entries(before, after) == {"1234", "1235"}


def test_an_approval_counts_while_it_is_the_last_verdict_on_the_newest_commit() -> None:
    reviews = [
        _review("Ann"),
        _review("ann", "COMMENTED"),
        _review("bob", commit="a" * 40),
        _review("cy"),
        _review("cy", "CHANGES_REQUESTED"),
        _review("dee", "DISMISSED"),
        {**_review("x"), "user": None},
    ]
    assert gate.approvers(reviews, HEAD) == {"ann"}


@pytest.mark.parametrize(
    ("prefixes", "people", "failing"),
    [
        (set(), {"stranger"}, []),
        ({"1234"}, {"ann-example"}, []),
        ({"1234"}, {"stranger"}, ["1234"]),
        ({"1234"}, {"root-keeper"}, ["1234"]),
        ({"1235"}, {"root-keeper"}, []),
        ({"1235"}, {"bob"}, ["1235"]),
        ({"1000", "1234"}, {"bob"}, ["1000"]),
    ],
)
def test_each_changed_prefix_needs_one_of_its_maintainers(
    def_dir: Path, prefixes: set[str], people: set[str], failing: list[str]
) -> None:
    problems = gate.unapproved(prefixes, people, def_dir)
    assert [problem.split()[1] for problem in problems] == failing


@pytest.mark.parametrize(
    ("author", "reviews", "files", "status"),
    [
        ("stranger", [], 1, 1),
        ("jsimonclark", [], 1, 0),
        ("stranger", [_review("jsimonclark")], 1, 0),
        ("jsimonclark", [], 2, 1),
    ],
)
def test_a_pull_request_that_changes_the_register(
    monkeypatch: pytest.MonkeyPatch, author: str, reviews: list[dict[str, Any]], files: int, status: int
) -> None:
    """The register is compared with the commit the pull request branched from; a file GitHub leaves out fails."""

    def answer(path: str, *, pages: bool = False) -> Any:
        if path.endswith("/files?per_page=100"):
            return [{"filename": gate.REGISTER}]
        if path.endswith("/reviews?per_page=100"):
            return reviews
        if "/compare/" in path:
            return {"merge_base_commit": {"sha": "fork"}}
        if "/contents/" in path:
            holder = "Old" if path.endswith("ref=fork") else "New"
            text = json.dumps({"prefixes": [{"prefix": "1002", "holder": holder}]})
            return {"content": base64.b64encode(text.encode()).decode()}
        return {"changed_files": files, "head": {"sha": HEAD}, "base": {"sha": "base"}, "user": {"login": author}}

    monkeypatch.setattr(gate, "_api", answer)
    assert gate.main(["owner/repository", "1"]) == status
