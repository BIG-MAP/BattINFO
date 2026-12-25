"""A spelling 0.8.3 did not map never turns a cell spec it accepted into one it refuses.

A record valid under one release stays valid under every later one, and loading
a cell spec validates it under strict. The vocabulary now maps spellings that
0.8.3 left unmapped (its synonyms, and any key added later), so every check that
reads the vocabulary judges them. ``semantic.VOCABULARY_KEYS_0_8_3`` holds the
keys 0.8.3 shipped. This test validates each key outside that set, in case and
separator variants, beside every key of each other controlled field, in a full
and in a half cell, and requires its errors under strict and default to be a
subset of the errors 0.8.3 gave for the same document.

The 0.8.3 verdicts are frozen in ``tests/fixtures/vocabulary/semantic-errors-0.8.3.json``,
generated from an export of the v0.8.3 tag (6e357b9a) with::

    git archive v0.8.3 src | tar -x -C <dir>
    PYTHONPATH=<dir>/src python tests/test_vocabulary_compatibility.py --write

which validates the same documents with the 0.8.3 code, and refuses to run
unless the imported package's files are the tag's (``V0_8_3_FILES``). A change
to the vocabulary changes the documents, and the first test asks for the fixture
to be generated again. Only the semantic layer is compared: it is the layer that
reads the vocabulary. The schema takes these fields as free strings or as enums
the documents keep to, and the SHACL shapes only warn.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from battinfo.validate.semantic import validate_semantic_report

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / "assets" / "mappings" / "domain-battery" / "entity_type_map.json"
PACKAGED_MAPPING = "data/mappings/domain-battery/entity_type_map.json"
FIXTURE = ROOT / "tests" / "fixtures" / "vocabulary" / "semantic-errors-0.8.3.json"
# Each controlled vocabulary section and the cell-spec field it is read from.
FIELDS = {
    "format": "cell_format",
    "chemistry": "chemistry",
    "positive_electrode_basis": "positive_electrode_basis",
    "negative_electrode_basis": "negative_electrode_basis",
}
CONFIGURATIONS = ("full_cell", "half_cell")
POLICIES = ("strict", "default")
# The files of the battinfo package that decide these verdicts, as the v0.8.3 tag
# holds them: sha256 of the text with LF line endings, from `git show v0.8.3:src/battinfo/<path>`.
V0_8_3_FILES = {
    "validate/core.py": "aee536248c2f358dd915f8148e11dc0e0ae79f5ac3e8da1743d785926a3a0269",
    "validate/semantic.py": "be9c484ccd6e35353f7c36b1280413f1344021c3a30852d5d03892c4b9f331b4",
    "transform/json_to_jsonld.py": "84b5791c4ef37f5f355aa3f7e14c679d2dbe65e694bbad4a756199be3a43bb45",
    PACKAGED_MAPPING: "b9b261c7dab7f4731615b9e7c19c0f5b78ac65b16479ada94e605f6e70752ead",
}
# VOCABULARY_KEYS_0_8_3 as JSON, each section's keys sorted, hashed. It is the
# key set of the v0.8.3 vocabulary and never changes.
VOCABULARY_KEYS_0_8_3_SHA256 = "303bbe9f62d73199dd372f06638a93576e56e29d589398831e71a4b26650c145"


def _lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _keys_digest(keys: Mapping[str, Collection[str]]) -> str:
    text = json.dumps({section: sorted(keys[section]) for section in FIELDS}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spellings(key: str) -> list[str]:
    """*key* as written, in upper case and capitalised, and with each separator the export reads as a hyphen."""
    found = {key, key.upper(), key.capitalize()}
    if "-" in key:
        found |= {key.replace("-", separator) for separator in (" ", "_", "/")}
        found.add(key.replace("-", " ").title())
    return sorted(found)


def _documents(known: Mapping[str, Collection[str]]) -> Iterator[tuple[str, dict[str, Any]]]:
    """``(key, record)`` for each spelling of a key outside *known*, beside each value of another field."""
    sections = json.loads(MAPPING.read_text(encoding="utf-8"))["mappings"]
    values = {section: sorted(sections[section]) for section in FIELDS}
    for section in FIELDS:
        for new_key in sorted(key for key in sections[section] if key not in known[section]):
            for spelling in _spellings(new_key):
                for other in FIELDS:
                    if other == section:
                        continue
                    for value in values[other]:
                        for configuration in CONFIGURATIONS:
                            body: dict[str, Any] = {
                                "id": "https://w3id.org/battinfo/id/1001/spec/7d9k-2m4p-8t3x-6nq5",
                                "name": "Example Cells Ltd EX-P5X",
                                "model": "EX-P5X",
                                "manufacturer": {"type": "Organization", "name": "Example Cells Ltd"},
                                "cell_format": "pouch",
                                "chemistry": "unknown",
                                "cell_configuration": configuration,
                            }
                            body[FIELDS[section]] = spelling
                            body[FIELDS[other]] = value
                            key = f"{FIELDS[section]}={spelling}|{FIELDS[other]}={value}|{configuration}"
                            yield key, {"schema_version": "0.2.0", "cell_spec": body}


def _errors(doc: dict[str, Any], policy: str) -> set[tuple[str, str]]:
    return {(issue.code, issue.path) for issue in validate_semantic_report(doc, policy=policy).errors}


def _digest(keys: list[str]) -> str:
    return hashlib.sha256("\n".join(keys).encode("utf-8")).hexdigest()


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _known_keys() -> Mapping[str, Collection[str]]:
    from battinfo.validate.semantic import VOCABULARY_KEYS_0_8_3  # noqa: PLC0415

    return VOCABULARY_KEYS_0_8_3


def test_the_0_8_3_key_set_is_frozen() -> None:
    assert _keys_digest(_known_keys()) == VOCABULARY_KEYS_0_8_3_SHA256, (
        "VOCABULARY_KEYS_0_8_3 is the key set of the v0.8.3 vocabulary and does not change"
    )


def test_the_0_8_3_key_set_is_the_tag_s_vocabulary() -> None:
    if shutil.which("git") is None:
        pytest.skip("needs git")
    shown = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"v0.8.3:src/battinfo/{PACKAGED_MAPPING}"], capture_output=True, check=False
    )
    if shown.returncode != 0:
        pytest.skip("this checkout has no v0.8.3 tag")
    sections = json.loads(shown.stdout.decode("utf-8"))["mappings"]
    tagged = {section: {key.strip().lower() for key in sections[section]} for section in FIELDS}
    assert {section: set(keys) for section, keys in _known_keys().items()} == tagged


def test_the_fixture_holds_the_documents_this_vocabulary_gives() -> None:
    keys = [key for key, _doc in _documents(_known_keys())]
    fixture = _fixture()
    assert (len(keys), _digest(keys)) == (fixture["documents"], fixture["keys_sha256"]), (
        "the vocabulary changed: generate the 0.8.3 verdicts again (see the module docstring)"
    )
    # 0.8.3 mapped none of the probed spellings, so it judged them with nothing
    # beyond the unmapped warning and cannot have given an error.
    assert fixture["errors"] == {}


def test_no_spelling_0_8_3_did_not_map_gives_an_error_0_8_3_did_not_give() -> None:
    before = _fixture()["errors"]
    new: dict[str, list[tuple[str, str]]] = {}
    for key, doc in _documents(_known_keys()):
        for policy in POLICIES:
            known = {tuple(error) for error in before.get(key, {}).get(policy, [])}
            extra = _errors(doc, policy) - known
            if extra:
                new[f"{policy}: {key}"] = sorted(extra)
    assert not new, f"{len(new)} documents gain an error 0.8.3 did not give, e.g. {dict(list(new.items())[:5])}"


def _write_fixture() -> None:
    import battinfo  # noqa: PLC0415

    package = Path(battinfo.__file__).resolve().parent
    differ = [path for path, digest in V0_8_3_FILES.items() if _lf_sha256(package / path) != digest]
    if differ:
        raise SystemExit(f"run this against an export of the v0.8.3 tag; {package} differs in {', '.join(differ)}")
    # The keys 0.8.3 shipped, read from the package being run, whose vocabulary is the tag's.
    sections = json.loads((package / PACKAGED_MAPPING).read_text(encoding="utf-8"))["mappings"]
    known = {section: {key.strip().lower() for key in sections[section]} for section in FIELDS}
    keys: list[str] = []
    errors: dict[str, dict[str, list[list[str]]]] = {}
    for key, doc in _documents(known):
        keys.append(key)
        verdict = {policy: sorted([list(error) for error in _errors(doc, policy)]) for policy in POLICIES}
        if any(verdict.values()):
            errors[key] = verdict
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    fixture = {
        "generated_with": "battinfo 0.8.3 (tag v0.8.3, commit 6e357b9a)",
        "documents": len(keys),
        "keys_sha256": _digest(keys),
        "errors": errors,
    }
    FIXTURE.write_text(json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {FIXTURE} from {package} ({len(keys)} documents, {len(errors)} with errors)")


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        raise SystemExit("usage: PYTHONPATH=<v0.8.3 export>/src python tests/test_vocabulary_compatibility.py --write")
    _write_fixture()
