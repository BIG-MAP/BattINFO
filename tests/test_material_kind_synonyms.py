"""Material-kind synonyms and older spellings keep every saved IRI where it was.

``ncm523`` names NMC532 in NCM order and is a synonym of ``nmc532``: an explicit
kind written with it lands on the kind and IRI ``nmc532`` gives. A spec without a
kind never takes one from a synonym in its name, so the IRI it had stays.
``ncm532`` is an older spelling: it resolves to ``nmc532`` as before, and
authoring and validation warn. The IRIs below are the ones 0.8.4 minted.
"""

from __future__ import annotations

import copy
import json
import warnings
from pathlib import Path

import pytest

from battinfo.api import create_parameter_set
from battinfo.api._components import create_electrode_spec, create_material_spec
from battinfo.materials import (
    _material_kind_name_index,
    material_kind_older_spelling,
    material_kinds,
    resolve_material_kind,
    resolve_material_kind_from_name,
)
from battinfo.validate import validate_record_report

MAKER = "Probe Co"
SPEC = "https://w3id.org/battinfo/id/1001/spec/"
# Minted by battinfo 0.8.4 for the same inputs.
MATERIAL_NMC532 = SPEC + "0s6q-qw4b-t50d-7xnn"  # name="Probe powder", kind nmc532
ELECTRODE_NMC532 = SPEC + "fet7-250h-yvm1-77as"  # name="Probe electrode", kind nmc532
MATERIAL_NAMED_NCM523 = SPEC + "4htm-cfke-6665-gec4"  # name="NCM523", no kind
ELECTRODE_NAMED_NCM523 = SPEC + "ycdr-9dxw-5sa7-ey0p"
MATERIAL_NAMED_NCM532 = SPEC + "ngyn-thge-q5t3-qnaw"  # name="NCM532", kind read from it
ELECTRODE_NAMED_NCM532 = SPEC + "nge1-shbs-5st7-7j5d"

DENSITY_CLAIM = {"parameter": "density", "quantity": {"value": 4.7, "unit": "g/cm3"}, "provenance_class": "literature"}


def _quiet(fn):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = fn()
    return result, [str(w.message) for w in caught if issubclass(w.category, UserWarning)]


@pytest.mark.parametrize("spelling", ["ncm523", "NCM523", "NCM 523", "LiNi0.5Co0.2Mn0.3O2"])
def test_an_explicit_kind_written_as_a_synonym_lands_on_nmc532(spelling: str) -> None:
    material, mwarn = _quiet(lambda: create_material_spec(name="Probe powder", kind=spelling, manufacturer=MAKER))
    electrode, ewarn = _quiet(
        lambda: create_electrode_spec(name="Probe electrode", active_material_kind=spelling, manufacturer=MAKER)
    )
    assert material["material_spec"]["kind"] == "nmc532"
    assert material["material_spec"]["id"] == MATERIAL_NMC532
    assert electrode["electrode_spec"]["active_material_kind"] == "nmc532"
    assert electrode["electrode_spec"]["id"] == ELECTRODE_NMC532
    assert not mwarn and not ewarn


def test_a_parameter_set_target_written_as_a_synonym_lands_on_nmc532() -> None:
    synonym = create_parameter_set(name="A - NMC532", material_kind="NCM523", claims=[DENSITY_CLAIM])
    label = create_parameter_set(name="A - NMC532", material_kind="nmc532", claims=[DENSITY_CLAIM])
    assert synonym["parameter_set"]["material_kind"] == "nmc532"
    assert synonym["parameter_set"]["id"] == label["parameter_set"]["id"]


@pytest.mark.parametrize("name", ["NCM523", "ncm523"])
def test_a_spec_without_a_kind_takes_none_from_a_synonym_and_keeps_its_iri(name: str) -> None:
    material = create_material_spec(name=name, manufacturer=MAKER)["material_spec"]
    electrode = create_electrode_spec(name=name, manufacturer=MAKER)["electrode_spec"]
    assert material.get("kind") is None and material["id"] == MATERIAL_NAMED_NCM523
    assert electrode.get("active_material_kind") is None and electrode["id"] == ELECTRODE_NAMED_NCM523


@pytest.mark.parametrize("spelling", ["ncm532", "NCM532"])
def test_an_older_spelling_still_resolves_and_warns(spelling: str) -> None:
    material, mwarn = _quiet(lambda: create_material_spec(name="Probe powder", kind=spelling, manufacturer=MAKER))
    electrode, ewarn = _quiet(
        lambda: create_electrode_spec(name="Probe electrode", active_material_kind=spelling, manufacturer=MAKER)
    )
    assert material["material_spec"]["id"] == MATERIAL_NMC532
    assert electrode["electrode_spec"]["id"] == ELECTRODE_NMC532
    for caught in (mwarn, ewarn):
        assert len(caught) == 1 and "LiNi0.5Co0.3Mn0.2O2" in caught[0] and "'nmc532'" in caught[0]


def test_a_name_that_is_an_older_spelling_keeps_its_iri_and_warns() -> None:
    material, mwarn = _quiet(lambda: create_material_spec(name="NCM532", manufacturer=MAKER))
    electrode, ewarn = _quiet(lambda: create_electrode_spec(name="NCM532", manufacturer=MAKER))
    assert material["material_spec"]["kind"] == "nmc532" and material["material_spec"]["id"] == MATERIAL_NAMED_NCM532
    assert electrode["electrode_spec"]["id"] == ELECTRODE_NAMED_NCM532
    assert len(mwarn) == 1 and "has no kind" in mwarn[0]
    assert len(ewarn) == 1 and "has no kind" in ewarn[0]


def test_setting_the_kind_silences_the_name_warning_and_keeps_the_iri() -> None:
    material, caught = _quiet(lambda: create_material_spec(name="NCM532", kind="nmc532", manufacturer=MAKER))
    assert material["material_spec"]["id"] == MATERIAL_NAMED_NCM532
    assert not caught


def _codes(doc: dict) -> dict[str, str]:
    report = validate_record_report(doc)
    return {issue.code: issue.severity for issue in report.issues}


def test_validation_flags_a_stored_older_spelling_and_accepts_a_synonym() -> None:
    record = create_material_spec(name="Probe powder", kind="nmc532", manufacturer=MAKER)
    older = copy.deepcopy(record)
    older["material_spec"]["kind"] = "ncm532"
    synonym = copy.deepcopy(record)
    synonym["material_spec"]["kind"] = "ncm523"
    assert _codes(older).get("semantic.material_kind_older_spelling") == "warning"
    assert "semantic.material_kind_unknown" not in _codes(synonym)
    assert "semantic.material_kind_older_spelling" not in _codes(record)

    electrode = create_electrode_spec(name="Probe electrode", active_material_kind="nmc532", manufacturer=MAKER)
    older_electrode = copy.deepcopy(electrode)
    older_electrode["electrode_spec"]["active_material_kind"] = "ncm532"
    assert _codes(older_electrode).get("semantic.material_kind_older_spelling") == "warning"


def test_every_older_spelling_is_an_alias_of_its_kind() -> None:
    """The registry's copy of the vocabulary reads ``aliases`` only, so an older
    spelling must stay there to keep resolving in the registry too."""
    for key, entry in material_kinds()["kinds"].items():
        aliases = {a.lower() for a in entry.get("aliases", [])}
        for spelling in entry.get("older_spellings", {}):
            assert spelling.lower() in aliases, (key, spelling)
            assert material_kind_older_spelling(spelling) is not None


def test_a_synonym_never_changes_how_a_name_resolves() -> None:
    names = _material_kind_name_index()
    for key, entry in material_kinds()["kinds"].items():
        for synonym in entry.get("synonyms", []):
            assert synonym.lower() not in names, (key, synonym)
            assert resolve_material_kind(synonym) == key
            assert resolve_material_kind_from_name(synonym) is None
    for spelling, key in names.items():
        assert resolve_material_kind(spelling) == key == resolve_material_kind_from_name(spelling)


# ── Parameter sets saved as written, queries, the workspace and the JSON-LD ──


def _stored_as(kind: str) -> dict:
    """A parameter set whose target is written *kind*, as a hand-written record may store it."""
    record = create_parameter_set(name="A - NMC532", material_kind="nmc532", claims=[DENSITY_CLAIM])
    record = copy.deepcopy(record)
    record["parameter_set"]["material_kind"] = kind
    return record


def test_a_parameter_set_stored_as_a_synonym_answers_both_spellings(tmp_path) -> None:
    from battinfo.api import query_parameter_sets, save_parameter_set
    from battinfo.parameters import collate_claims

    record = _stored_as("ncm523")
    for spelling in ("ncm523", "nmc532", "NCM 523"):
        assert collate_claims([record], material_kind=spelling).get("density"), spelling
    save_parameter_set(record, source_root=tmp_path)
    for spelling in ("ncm523", "nmc532"):
        assert len(query_parameter_sets(source_root=tmp_path, material_kind=spelling)) == 1, spelling


def test_validation_tells_a_parameter_set_target_stored_as_a_synonym_or_older_spelling() -> None:
    synonym = _codes(_stored_as("ncm523"))
    assert synonym.get("semantic.seeds_as_written") == "warning"
    assert "semantic.material_kind_older_spelling" not in synonym
    older = _codes(_stored_as("ncm532"))
    assert older.get("semantic.material_kind_older_spelling") == "warning"
    assert "semantic.seeds_as_written" not in older
    assert not {"semantic.seeds_as_written", "semantic.material_kind_older_spelling"} & set(
        _codes(_stored_as("nmc532"))
    )


def test_ws_add_reads_a_synonym_as_material_and_warns_on_an_older_spelling(tmp_path) -> None:
    import battinfo

    ws = battinfo.workspace(tmp_path / "lab", registry_url=None)
    built, caught = _quiet(
        lambda: ws.add("parameter_set", name="A - NMC532", material="NCM523", claims=[DENSITY_CLAIM])
    )
    assert built[0]["parameter_set"]["material_kind"] == "nmc532"
    assert not caught
    _, caught = _quiet(lambda: ws.add("parameter_set", name="B - NMC532", material="ncm532", claims=[DENSITY_CLAIM]))
    assert len(caught) == 1 and "LiNi0.5Co0.3Mn0.2O2" in caught[0]


def test_a_session_spec_named_like_a_synonym_still_wins_over_the_kind(tmp_path) -> None:
    import battinfo

    ws = battinfo.workspace(tmp_path / "lab", registry_url=None)
    spec = ws.add("material_spec", name="NCM523", kind="nmc532", manufacturer=MAKER)[0]
    built = ws.add("parameter_set", name="A - NCM523", material="NCM523", claims=[DENSITY_CLAIM])
    assert built[0]["parameter_set"].get("material_spec_id") == spec["material_spec"]["id"]
    assert "material_kind" not in built[0]["parameter_set"]


def test_a_stored_electrode_kind_spelled_another_way_gets_the_electrode_class() -> None:
    from battinfo.jsonld import record_to_jsonld

    record = create_electrode_spec(name="Probe electrode", active_material_kind="nmc532", manufacturer=MAKER)
    for spelling in ("ncm523", "NCM 523", "LiNi0.5Co0.2Mn0.3O2", "nmc 532"):
        stored = copy.deepcopy(record)
        stored["electrode_spec"]["active_material_kind"] = spelling
        graph = record_to_jsonld(stored, "electrode-spec")
        types = json.dumps(graph)
        assert "LithiumNickelManganeseCobaltOxideElectrode" in types, spelling


def test_the_warning_points_at_the_callers_code_and_names_the_field() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        create_material_spec(name="Probe powder", product_id="NCM532", manufacturer=MAKER)
    [warning] = [w for w in caught if issubclass(w.category, UserWarning)]
    assert Path(warning.filename).resolve() == Path(__file__).resolve()
    assert "its product 'NCM532'" in str(warning.message)
