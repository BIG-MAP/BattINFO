"""Synonyms in the controlled vocabularies: other spellings that mean exactly a label.

A synonym is an entry of ``entity_type_map.json`` with ``synonym_of``. It carries
a copy of its label's payload, so a reader that does not know the marker types
it as the label. It validates with no warning about its spelling, types the
JSON-LD like its label and is never a label in its own right. A cell spec's
chemistry enters its IRI seed through the table frozen with battinfo 0.8.0,
which holds no synonym, so a chemistry synonym gets the warning
``semantic.seeds_as_written`` and keeps the IRI it had before synonyms existed.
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
from battinfo.api._records import _record_from_cell_spec
from battinfo.cli import app
from battinfo.entities import CHEMISTRY_SEED_KEYS, cell_spec_identity_seed, chemistry_seed_key, stable_uid
from battinfo.validate.semantic import _controlled_value_labels, validate_semantic_report
from battinfo.ws import AuthoringWorkspace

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
    assert (issue.code, issue.severity) == ("semantic.seeds_as_written", "warning")
    assert f"is a synonym of '{label}'" in issue.message
    # The advice holds for a new cell spec; a saved one keeps its IRI.
    assert f"A new cell spec written '{label}' shares it" in issue.message
    assert "already saved keeps its IRI" in issue.message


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


def _conflicts(chemistry: str, negative: str, policy: str) -> list[Any]:
    doc = _cell_spec("chemistry", chemistry)
    doc["cell_spec"]["negative_electrode_basis"] = negative
    doc["cell_spec"].pop("cell_configuration", None)  # a full cell
    report = validate_semantic_report(doc, policy=policy)
    return [issue for issue in report.issues if issue.code == "semantic.chemistry_electrode_conflict"]


@pytest.mark.parametrize(
    ("chemistry", "negative", "owner"),
    [
        ("lithium-ion", "lithium", "the negative electrode of li-metal cells"),
        ("li-ion", "Li", "the negative electrode of li-metal cells"),
        ("NiMH", "lithium", "the negative electrode of li-metal cells"),
        ("li-mno2", "Li4Ti5O12", "whose negative electrode is lithium"),
    ],
)
@pytest.mark.parametrize("policy", ["default", "strict", "publisher"])
def test_a_conflict_read_through_a_synonym_is_a_warning(chemistry: str, negative: str, owner: str, policy: str) -> None:
    # 0.8.3 did not map one of the two spellings, so it saved the record with an
    # unmapped warning and no judgement. The conflict is reported now, as a
    # warning, so that record still loads and saves under strict.
    [issue] = _conflicts(chemistry, negative, policy)
    assert issue.severity == "warning"
    assert owner in issue.message


@pytest.mark.parametrize(
    ("chemistry", "negative"),
    [("li-ion", "lithium"), ("Li-ion", "Lithium-metal"), ("li-primary", "graphite"), ("li-mno2", "lto")],
)
def test_a_conflict_between_labels_keeps_the_strict_error(chemistry: str, negative: str) -> None:
    # Labels and older spellings are judged as 0.8.3 judged them.
    [strict] = _conflicts(chemistry, negative, "strict")
    [default] = _conflicts(chemistry, negative, "default")
    assert (strict.severity, default.severity) == ("error", "warning")


def test_the_downgrade_follows_the_keys_0_8_3_shipped(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keyed on the frozen 0.8.3 key set, not on synonym_of: a label added after
    # 0.8.3 (stood in for here by taking li-ion out of the set) is judged with a
    # warning too, and a synonym promoted to a label would stay one.
    from battinfo.validate import semantic

    frozen = dict(semantic.VOCABULARY_KEYS_0_8_3)
    frozen["chemistry"] = frozen["chemistry"] - {"li-ion"}
    monkeypatch.setattr(semantic, "VOCABULARY_KEYS_0_8_3", frozen)
    [issue] = _conflicts("li-ion", "lithium", "strict")
    assert issue.severity == "warning"


def test_a_value_read_as_a_synonym_is_told_the_label_once() -> None:
    # 'Lithium ion' is no synonym as written, only once its space is a hyphen. It
    # gets the unmapped warning, which names the label, as 'Li ion' does, and no
    # second warning about its seed.
    for value in ("Lithium ion", "Li ion"):
        report = validate_semantic_report(_cell_spec("chemistry", value))
        [issue] = [issue for issue in report.issues if issue.path == "cell_spec.chemistry"]
        assert issue.code == "semantic.controlled_value_unmapped"
        assert "write 'li-ion'" in issue.message
    message = _first_chemistry_message("Lithium ion")
    assert "reads it as 'lithium-ion', a synonym of 'li-ion'" in message


def _first_chemistry_message(value: str) -> str:
    report = validate_semantic_report(_cell_spec("chemistry", value))
    return next(issue.message for issue in report.issues if issue.path == "cell_spec.chemistry")


@pytest.mark.parametrize(
    ("kind", "polarity", "electrode_class"),
    [
        ("LiFePO4", "positive", "LithiumIronPhosphateElectrode"),
        ("LiCoO2", "positive", "LithiumCobaltOxideElectrode"),
        ("LiMn2O4", "positive", "LithiumManganeseOxideElectrode"),
        ("ncm811", "positive", "LithiumNickelManganeseCobaltOxideElectrode"),
        ("Li4Ti5O12", "negative", "LithiumTitanateElectrode"),
        ("Li", "negative", "LithiumElectrode"),
    ],
)
def test_an_electrode_kind_written_as_a_synonym_gets_the_electrode_class(
    kind: str, polarity: str, electrode_class: str
) -> None:
    # An electrode spec's active_material_kind is looked up in the electrode
    # basis sections. The builders store the material kind's key ('lfp'), but a
    # record written by hand keeps the spelling, which 0.8.3 typed as a bare
    # PositiveElectrode or NegativeElectrode.
    doc = json.loads((ROOT / "src/battinfo/data/examples/electrode-spec/277n-cp9k-3g4m-w40y.json").read_text("utf-8"))
    doc["electrode_spec"].update(active_material_kind=kind, polarity=polarity)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        node = battinfo.record_to_jsonld(doc, "electrode_spec")
    assert _electrode_node_types(node) == [electrode_class, f"{polarity.capitalize()}Electrode"]


def _electrode_node_types(value: Any) -> list[str] | None:
    """The @type of the first node in *value* typed with an electrode class."""
    if isinstance(value, dict):
        types = value.get("@type")
        types = [types] if isinstance(types, str) else list(types or [])
        if any(name.endswith("Electrode") for name in types):
            return types
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            found = _electrode_node_types(item)
            if found:
                return found
    return None


def _import_spec(tmp_path: Path, described: dict[str, Any], model: str = "EX-P5X") -> tuple[Any, ...]:
    """Import a deposit holding one cell spec whose battery is *described*."""
    deposit = {
        "@context": {"schema": "https://schema.org/"},
        "@graph": [
            {
                "@id": "https://w3id.org/battinfo/id/1001/spec/7d9k-2m4p-8t3x-6nq5",
                "@type": ["BatteryCellSpecification", "schema:ProductModel", "schema:CreativeWork"],
                "schema:name": f"Example Cells Ltd {model}",
                "schema:model": model,
                "schema:manufacturer": {"@type": "schema:Organization", "schema:name": "Example Cells Ltd"},
                "isDescriptionFor": described,
            }
        ],
    }
    path = tmp_path / "battinfo.json"
    path.write_text(json.dumps(deposit), encoding="utf-8")
    ws = AuthoringWorkspace(root=tmp_path / "ws", registry_url=None)
    ws.import_(str(path))
    [spec] = ws._ws.cell_specs
    return spec.chemistry, spec.positive_electrode_basis, spec.negative_electrode_basis


def test_a_deposit_naming_its_bases_by_battery_class_imports_the_labels(tmp_path: Path) -> None:
    # No electrode nodes: the battery classes are all that name the bases. A
    # synonym shares its label's class, and one class with two claimants would
    # name neither.
    stack = [
        "BatteryCell",
        "PouchCell",
        "LithiumIonBattery",
        "LithiumIonIronPhosphateBattery",
        "LithiumIonTitanateBattery",
    ]
    assert _import_spec(tmp_path, {"@type": stack}) == ("li-ion", "lfp", "lto")


def test_a_spec_written_with_synonyms_imports_with_its_labels(tmp_path: Path) -> None:
    spec = battinfo.CellSpec(
        manufacturer="Example Cells Ltd",
        model="EX-P5X",
        format="pouch",
        chemistry="lithium-ion",
        positive_electrode_basis="LiFePO4",
        negative_electrode_basis="Li4Ti5O12",
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        record = _record_from_cell_spec(spec)
        described = battinfo.record_to_jsonld(record, "cell_spec")["isDescriptionFor"]
    assert _import_spec(tmp_path, described) == ("li-ion", "lfp", "lto")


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
    assert [issue.code for issue in _cell_spec_draft_issues(spec)] == ["semantic.seeds_as_written"]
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
    ]
    for section, key, label in SYNONYMS:
        rows = {row["label"]: row for row in listing[section]["labels"]}
        assert key not in rows
        assert key in rows[label]["synonyms"]
    # 'unknown' states nothing, and validation takes it in each of these fields.
    for field in ("format", "chemistry", "positive_electrode_basis", "negative_electrode_basis"):
        assert listing[field]["labels"][-1]["label"] == "unknown"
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
    # 'unknown' closes the list but is not counted.
    assert result.output.startswith("positive_electrode_basis (cell_spec.positive_electrode_basis), 13 labels")
    row = next(line for line in result.output.splitlines() if line.startswith("nmc532 "))
    assert "ncm523" in row
    assert "chemistry" not in result.output


@pytest.mark.parametrize("name", ["cell_format", "Format", "positive-electrode-basis"])
def test_values_takes_the_record_field_name(name: str) -> None:
    result = runner.invoke(app, ["values", name, "--format", "json"])
    assert result.exit_code == 0, result.output
    assert len(json.loads(result.output)) == 1


@pytest.mark.parametrize("name", ["manufacturer", "iec_code"])
def test_values_refuses_a_field_without_a_checked_vocabulary(name: str) -> None:
    # No check reads iec_code, so its codes are not offered as labels.
    result = runner.invoke(app, ["values", name])
    assert result.exit_code != 0
    # Without the colour codes and the box rich draws when it sees a terminal (GitHub Actions).
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    text = " ".join(re.sub(r"[\u2500-\u257f]", " ", plain).split())
    assert "is not a field with a checked vocabulary" in text
    assert "chemistry" in text and "cell_configuration" in text


def test_the_unmapped_warning_points_at_values() -> None:
    report = validate_semantic_report(_cell_spec("chemistry", "mystery couple"))
    [issue] = [issue for issue in report.issues if issue.code == "semantic.controlled_value_unmapped"]
    assert "'battinfo values chemistry' lists the chemistry labels" in issue.message
