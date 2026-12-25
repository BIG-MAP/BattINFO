"""Synonyms in the controlled vocabularies: other spellings that mean exactly a label.

A synonym is an entry of ``entity_type_map.json`` with ``synonym_of``. It carries
a copy of its label's payload, so a reader that does not know the marker types
it as the label. It validates with no warning about its spelling, types the
JSON-LD like its label and is never a label in its own right. A cell spec's
chemistry enters its IRI seed through the table frozen with 0.8.0, which holds
no synonym, so a chemistry synonym gets the warning ``semantic.seeds_as_typed``
and keeps the IRI it had before synonyms existed.
"""

from __future__ import annotations

import json
import re
import warnings
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import battinfo
from battinfo.cli import app
from battinfo.entities import CHEMISTRY_SEED_KEYS, cell_spec_identity_seed, chemistry_seed_key, stable_uid
from battinfo.validate.semantic import _controlled_value_labels, validate_semantic_report

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / "src" / "battinfo" / "data" / "mappings" / "domain-battery" / "entity_type_map.json"
EXAMPLE = ROOT / "src" / "battinfo" / "data" / "examples" / "cell-spec" / "A123__ANR26650M1-B.json"
# What a synonym entry holds besides its label's payload.
MARKERS = frozenset({"synonym_of", "note"})
# The cell-spec field each validated section is read from.
RECORD_FIELD = {
    "format": "cell_format",
    "chemistry": "chemistry",
    "positive_electrode_basis": "positive_electrode_basis",
    "negative_electrode_basis": "negative_electrode_basis",
}
SEPARATORS = re.compile(r"[\s_,/-]+")


def _sections() -> dict[str, dict[str, dict[str, Any]]]:
    return json.loads(MAPPING.read_text(encoding="utf-8"))["mappings"]


SYNONYMS = [
    (section, key, entry["synonym_of"])
    for section, entries in _sections().items()
    for key, entry in entries.items()
    if "synonym_of" in entry
]
VALIDATED = [item for item in SYNONYMS if item[0] in RECORD_FIELD]


def _ids(items: list[tuple[str, str, str]]) -> list[str]:
    return [f"{section}:{key}" for section, key, _label in items]


def _cell_spec(section: str, value: str) -> dict[str, Any]:
    """The example cell spec with *value* in the field of *section*.

    An electrode basis is set under the chemistry its classes belong to, so a
    basis that adds a battery class adds it.
    """
    doc = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    body = doc["cell_spec"]
    body[RECORD_FIELD[section]] = value
    if section.endswith("_electrode_basis"):
        entry = _sections()[section][value.lower()]
        body["chemistry"] = entry.get("battery_types_chemistry", "li-ion")
    return doc


def test_the_vocabulary_has_the_synonyms_this_release_adds() -> None:
    found = {(section, key): label for section, key, label in SYNONYMS}
    assert found[("chemistry", "lithium-ion")] == "li-ion"
    assert found[("chemistry", "nimh")] == "ni-mh"
    assert found[("positive_electrode_basis", "lifepo4")] == "lfp"
    assert found[("negative_electrode_basis", "li4ti5o12")] == "lto"
    # NCM lists nickel, cobalt, manganese; NMC lists nickel, manganese, cobalt.
    assert found[("positive_electrode_basis", "ncm523")] == "nmc532"
    assert found[("positive_electrode_basis", "ncm811")] == "nmc811"
    assert ("positive_electrode_basis", "nmc523") not in found  # ambiguous, left out
    # domain-battery has LithiumIonPolymerBattery, so no polymer spelling is li-ion.
    assert not {key for _section, key, _label in SYNONYMS} & {"li-polymer", "lipo", "li-po", "lipoly"}


@pytest.mark.parametrize(("section", "key", "label"), SYNONYMS, ids=_ids(SYNONYMS))
def test_a_synonym_carries_the_payload_of_its_label(section: str, key: str, label: str) -> None:
    entries = _sections()[section]
    payload = {name: value for name, value in entries[key].items() if name not in MARKERS}
    assert payload == {name: value for name, value in entries[label].items() if name != "note"}


@pytest.mark.parametrize(("section", "key", "label"), SYNONYMS, ids=_ids(SYNONYMS))
def test_a_synonym_names_a_label(section: str, key: str, label: str) -> None:
    target = _sections()[section].get(label)
    assert target is not None, f"{section}.{key}: synonym_of names an unknown entry {label!r}"
    assert "alias_of" not in target, f"{section}.{key}: synonym_of names an older spelling"
    assert "synonym_of" not in target, f"{section}.{key}: synonym_of names another synonym"


@pytest.mark.parametrize(("section", "key", "label"), SYNONYMS, ids=_ids(SYNONYMS))
def test_a_synonym_collides_with_no_other_entry(section: str, key: str, label: str) -> None:
    sections = _sections()
    # Keys are lower case, and the JSON-LD export reaches the key as written:
    # it rewrites spaces, underscores, commas and slashes to hyphens.
    assert key == key.strip().lower()
    assert re.sub(r"[\s_,/]+", "-", key) == key
    # No other section knows the spelling, so an electrode kind looked up on
    # either side, or a field read against the wrong section, cannot reach it.
    assert not [other for other in sections if other != section and key in sections[other]]
    # Written without case and separators, it equals only spellings of its own label.
    for other, entry in sections[section].items():
        if other != key and SEPARATORS.sub("", other) == SEPARATORS.sub("", key):
            assert label in (other, entry.get("alias_of"), entry.get("synonym_of")), other
    if section == "chemistry":
        # Not in the seed table frozen with 0.8.0, so a cell spec keeps the IRI it
        # had before the synonym existed, and validation says so.
        assert key not in CHEMISTRY_SEED_KEYS


@pytest.mark.parametrize("section", sorted({section for section, _key, _label in SYNONYMS}))
def test_a_synonym_is_never_listed_as_a_label(section: str) -> None:
    labels = _controlled_value_labels(section)
    synonyms = {key for other, key, _label in SYNONYMS if other == section}
    assert labels
    assert not synonyms & set(labels)


@pytest.mark.parametrize(("section", "key", "label"), VALIDATED, ids=_ids(VALIDATED))
@pytest.mark.parametrize("policy", ["default", "strict", "publisher"])
def test_a_synonym_validates_without_a_spelling_warning(section: str, key: str, label: str, policy: str) -> None:
    field = RECORD_FIELD[section]
    report = validate_semantic_report(_cell_spec(section, key.upper()), policy=policy)
    found = [issue for issue in report.issues if issue.path == f"cell_spec.{field}"]
    if section != "chemistry":
        # An electrode basis is no identity field, so its synonyms get no warning at all.
        assert found == []
        return
    [issue] = found
    assert (issue.code, issue.severity) == ("semantic.seeds_as_typed", "warning")
    assert f"types the JSON-LD as '{label}'" in issue.message
    assert f"Write '{label}' to share it." in issue.message


@pytest.mark.parametrize(("section", "key", "label"), VALIDATED, ids=_ids(VALIDATED))
def test_a_synonym_types_the_jsonld_like_its_label(section: str, key: str, label: str) -> None:
    def export(value: str) -> str:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return json.dumps(battinfo.record_to_jsonld(_cell_spec(section, value), "cell_spec"), sort_keys=True)

    assert export(key) == export(label)


def test_synonyms_together_give_the_classes_of_their_labels() -> None:
    # The electrode bases add their classes only under their own chemistry, so a
    # chemistry synonym has to stand for its label in the broader chain too.
    from battinfo.transform.json_to_jsonld import chemistry_lineage, electrode_basis_battery_types

    assert chemistry_lineage("Lithium-Ion") == ("li-ion",)
    cell = {"chemistry": "lithium-ion", "positive_electrode_basis": "LiFePO4", "negative_electrode_basis": "Li4Ti5O12"}
    assert electrode_basis_battery_types(cell) == ["LithiumIonIronPhosphateBattery", "LithiumIonTitanateBattery"]


def test_a_synonym_chemistry_still_meets_the_electrode_rule() -> None:
    doc = _cell_spec("chemistry", "lithium-ion")
    doc["cell_spec"]["negative_electrode_basis"] = "Li"  # a synonym of lithium
    report = validate_semantic_report(doc, policy="strict")
    [issue] = [issue for issue in report.issues if issue.code == "semantic.chemistry_electrode_conflict"]
    assert issue.severity == "error"
    assert "the negative electrode of li-metal cells" in issue.message


def test_a_value_read_as_a_synonym_is_told_the_label() -> None:
    report = validate_semantic_report(_cell_spec("chemistry", "Lithium ion"))
    codes = {issue.code: issue for issue in report.issues if issue.path == "cell_spec.chemistry"}
    assert set(codes) == {"semantic.controlled_value_unmapped", "semantic.seeds_as_typed"}
    message = codes["semantic.controlled_value_unmapped"].message
    assert "write 'li-ion'" in message
    assert "reads it as 'lithium-ion', a synonym of 'li-ion'" in message


def test_a_chemistry_synonym_keeps_the_iri_it_had_before_synonyms() -> None:
    # The seed reads the chemistry as written, case kept, so lithium-ion mints
    # what it minted in 0.8.3 and earlier, not the IRI of li-ion.
    assert chemistry_seed_key("lithium-ion") == "lithium-ion"
    assert chemistry_seed_key("Lithium-Ion") == "Lithium-Ion"

    def uid(chemistry: str) -> str:
        return stable_uid(
            cell_spec_identity_seed(
                manufacturer="Example Cells Ltd", model="EX-P5X", format="pouch", chemistry=chemistry
            )
        )

    assert uid("lithium-ion") == "2jv7-x9x8-x31b-xj1h"
    assert uid("li-ion") == uid("Li-ion") == "dxqp-ejch-gtan-8a94"


def test_the_warning_is_printed_before_the_iri_is_minted() -> None:
    from battinfo.api._records import _cell_spec_draft_issues

    spec = battinfo.CellSpec(
        manufacturer="Example Cells Ltd",
        model="EX-P5X",
        format="pouch",
        chemistry="lithium-ion",
        positive_electrode_basis="NCM811",
        negative_electrode_basis="graphite",
    )
    assert [issue.code for issue in _cell_spec_draft_issues(spec)] == ["semantic.seeds_as_typed"]
    assert spec.id is None


# ── battinfo values ─────────────────────────────────────────────────────────

runner = CliRunner()


def test_values_lists_every_field_with_its_synonyms() -> None:
    result = runner.invoke(app, ["values", "--format", "json"])
    assert result.exit_code == 0, result.output
    listing = json.loads(result.output)
    assert list(listing) == [
        "format",
        "chemistry",
        "positive_electrode_basis",
        "negative_electrode_basis",
        "cell_configuration",
        "iec_code",
    ]
    for section, key, label in SYNONYMS:
        rows = {row["label"]: row for row in listing[section]["labels"]}
        assert key not in rows
        assert key in rows[label]["synonyms"]
    li_metal = next(row for row in listing["chemistry"]["labels"] if row["label"] == "li-metal")
    assert li_metal["older_spellings"] == ["li-primary"]
    assert listing["format"]["path"] == "cell_spec.cell_format"
    # The record's value, which the schema takes, not the vocabulary's key.
    assert [row["label"] for row in listing["cell_configuration"]["labels"]] == [
        "full_cell",
        "half_cell",
        "three_electrode_cell",
    ]


def test_values_of_one_field_as_a_table() -> None:
    result = runner.invoke(app, ["values", "positive_electrode_basis"])
    assert result.exit_code == 0, result.output
    assert result.output.startswith("positive_electrode_basis (cell_spec.positive_electrode_basis), 13 labels")
    row = next(line for line in result.output.splitlines() if line.startswith("nmc532 "))
    assert "ncm523" in row
    assert "chemistry" not in result.output


@pytest.mark.parametrize("name", ["cell_format", "Format", "positive-electrode-basis"])
def test_values_takes_the_record_field_name(name: str) -> None:
    result = runner.invoke(app, ["values", name, "--format", "json"])
    assert result.exit_code == 0, result.output
    assert len(json.loads(result.output)) == 1


def test_values_refuses_a_field_without_a_vocabulary() -> None:
    result = runner.invoke(app, ["values", "manufacturer"])
    assert result.exit_code != 0
    text = " ".join(result.output.split())
    assert "has no controlled vocabulary" in text
    assert "chemistry" in text and "iec_code" in text


def test_the_unmapped_warning_points_at_values() -> None:
    report = validate_semantic_report(_cell_spec("chemistry", "mystery couple"))
    [issue] = [issue for issue in report.issues if issue.code == "semantic.controlled_value_unmapped"]
    assert "'battinfo values chemistry' lists the chemistry labels" in issue.message
