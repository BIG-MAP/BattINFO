"""A synonym never turns a cell spec that 0.8.3 accepted into one it refuses.

A record valid under one release stays valid under every later one, and loading
a cell spec validates it under strict. Synonyms (``synonym_of`` in
``entity_type_map.json``) map spellings that 0.8.3 left unmapped, so every check
that reads the vocabulary now judges them. This test validates each synonym
spelling, in case and separator variants, beside every key (label, older
spelling or synonym) of each other controlled field, in a full and in a half
cell, and requires its errors under strict and default to be a subset of the
errors 0.8.3 gave for the same document.

The 0.8.3 verdicts are frozen in ``tests/fixtures/vocabulary/semantic-errors-0.8.3.json``,
generated from an export of the v0.8.3 tag (6e357b9a) with::

    git archive v0.8.3 src | tar -x -C <dir>
    PYTHONPATH=<dir>/src python tests/test_vocabulary_compatibility.py --write

which validates the same documents with the 0.8.3 code. A change to the
vocabulary changes the documents, and the first test asks for the fixture to be
generated again. Only the semantic layer is compared: it is the layer that reads
the vocabulary. The schema takes these fields as free strings or as enums the
documents keep to, and the SHACL shapes only warn.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from battinfo.validate.semantic import validate_semantic_report

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / "assets" / "mappings" / "domain-battery" / "entity_type_map.json"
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


def _spellings(key: str) -> list[str]:
    """*key* as written, in upper case and capitalised, and with each separator the export reads as a hyphen."""
    found = {key, key.upper(), key.capitalize()}
    if "-" in key:
        found |= {key.replace("-", separator) for separator in (" ", "_", "/")}
        found.add(key.replace("-", " ").title())
    return sorted(found)


def _documents() -> Iterator[tuple[str, dict[str, Any]]]:
    """``(key, record)`` for each synonym spelling beside each value of another field."""
    sections = json.loads(MAPPING.read_text(encoding="utf-8"))["mappings"]
    values = {section: sorted(sections[section]) for section in FIELDS}
    for section in FIELDS:
        for synonym in sorted(key for key, entry in sections[section].items() if "synonym_of" in entry):
            for spelling in _spellings(synonym):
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


def test_the_fixture_holds_the_documents_this_vocabulary_gives() -> None:
    keys = [key for key, _doc in _documents()]
    fixture = _fixture()
    assert (len(keys), _digest(keys)) == (fixture["documents"], fixture["keys_sha256"]), (
        "the vocabulary changed: generate the 0.8.3 verdicts again (see the module docstring)"
    )


def test_no_synonym_spelling_gives_an_error_0_8_3_did_not_give() -> None:
    before = _fixture()["errors"]
    new: dict[str, list[tuple[str, str]]] = {}
    for key, doc in _documents():
        for policy in POLICIES:
            known = {tuple(error) for error in before.get(key, {}).get(policy, [])}
            extra = _errors(doc, policy) - known
            if extra:
                new[f"{policy}: {key}"] = sorted(extra)
    assert not new, f"{len(new)} documents gain an error 0.8.3 did not give, e.g. {dict(list(new.items())[:5])}"


def _write_fixture() -> None:
    import battinfo  # noqa: PLC0415

    package = Path(battinfo.__file__).resolve()
    if battinfo.__version__ != "0.8.3" or package.is_relative_to(ROOT):
        raise SystemExit(f"run this against an export of the 0.8.3 code, not {package}")
    keys: list[str] = []
    errors: dict[str, dict[str, list[list[str]]]] = {}
    for key, doc in _documents():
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
