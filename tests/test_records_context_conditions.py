"""A test record body expanded against the records contexts keeps its conditions and end time.

Each key of ``_MEASUREMENT_PARAMETER_TERMS`` but ``temperature`` is a term of the v1
context and of the assembled ``records.context.json``, expanding to the class the
transform types the condition with, and ``ended_at`` expands to ``prov:endedAtTime``
like ``started_at`` to ``prov:startedAtTime``. Expansion runs offline: the v1 URL
resolves to the bundled copy through the validator's document loader.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pyld import jsonld as _jsonld
from rdflib import Graph, Literal, Namespace, URIRef

from battinfo.transform.cell_spec_node import label_to_compact
from battinfo.transform.json_to_jsonld import _MEASUREMENT_PARAMETER_TERMS
from battinfo.validate.jsonld import _BATTINFO_RECORDS_CONTEXT_URL, _pyld_document_loader

ROOT = Path(__file__).resolve().parents[1]
CONTEXT_DIR = ROOT / "src" / "battinfo" / "data" / "context"
V1 = CONTEXT_DIR / "records.context.v1.json"
ASSEMBLED = CONTEXT_DIR / "records.context.json"

PROV = Namespace("http://www.w3.org/ns/prov#")
XSD_INTEGER = URIRef("http://www.w3.org/2001/XMLSchema#integer")
SDO = Namespace("https://schema.org/")
ECHEM = Namespace("https://w3id.org/emmo/domain/electrochemistry#")
CONDITIONS = URIRef("https://w3id.org/battinfo/conditions")
TEST_IRI = URIRef("https://example.org/test/0001")
STARTED, ENDED = 1700000000, 1700086400

C_RATE = ECHEM["electrochemistry_e1fd84eb_acdb_4b2c_b90c_e899d552a3ee"]
CHARGING_C_RATE = ECHEM["electrochemistry_a7dc73e2_d4aa_4dfc_8b4d_cb611f1501fb"]
DISCHARGING_C_RATE = ECHEM["electrochemistry_25e20915_c35d_4bee_ad31_736235a79780"]

# Table keys the contexts leave out. A temperature takes CelsiusTemperature or, in
# kelvin, ThermodynamicTemperature (jsonld.temperature_class), and a term has one class.
UNMAPPED = frozenset({"temperature"})
MAPPED = [key for key in _MEASUREMENT_PARAMETER_TERMS if key not in UNMAPPED]


def _context_terms(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["@context"]


def _expand(terms: dict, compact: object) -> str:
    """A term value as a full IRI, through the prefixes *terms* declares."""
    value = compact.get("@id") if isinstance(compact, dict) else compact
    assert isinstance(value, str)
    prefix, sep, local = value.partition(":")
    base = terms.get(prefix) if sep else None
    return base + local if isinstance(base, str) and base.endswith(("#", "/")) else value


def _record(context: object, conditions: dict) -> dict:
    """A test record body as the registry renders it."""
    return {
        "@context": context,
        "@id": str(TEST_IRI),
        "test": {
            "name": "Example cycling test",
            "kind": "cycling",
            "started_at": STARTED,
            "ended_at": ENDED,
            "conditions": conditions,
        },
    }


def _graph(doc: dict) -> Graph:
    nquads = _jsonld.to_rdf(doc, {"format": "application/n-quads", "documentLoader": _pyld_document_loader})
    return Graph().parse(data=nquads, format="nt")


# How a record names each context: v1 by its URL, as the registry does, and the
# assembled context inline, since no URL serves it.
_CONTEXTS = {
    "v1": (V1, lambda: [_BATTINFO_RECORDS_CONTEXT_URL]),
    "assembled": (ASSEMBLED, lambda: _context_terms(ASSEMBLED)),
}


@pytest.mark.parametrize("name", list(_CONTEXTS))
def test_every_mapped_condition_expands(name: str) -> None:
    path, context = _CONTEXTS[name]
    conditions = {key: {"value": index + 1, "unit": "u"} for index, key in enumerate(MAPPED)}
    graph = _graph(_record(context(), conditions))
    terms = _context_terms(path)
    holder = graph.value(TEST_IRI, CONDITIONS)
    assert holder is not None

    missing = []
    for index, key in enumerate(MAPPED):
        predicate = URIRef(_expand(terms, terms[key]))
        values = {graph.value(node, SDO.value) for node in graph.objects(holder, predicate)}
        if Literal(index + 1) not in values:
            missing.append(key)
    assert not missing, f"conditions dropped at expansion: {missing}"


@pytest.mark.parametrize("name", list(_CONTEXTS))
def test_a_charging_and_a_discharging_c_rate_expand_to_distinct_predicates(name: str) -> None:
    _, context = _CONTEXTS[name]
    conditions = {"charging_c_rate": {"value": 0.5, "unit": "C"}, "discharging_c_rate": {"value": 2, "unit": "C"}}
    graph = _graph(_record(context(), conditions))
    holder = graph.value(TEST_IRI, CONDITIONS)

    by_predicate = {predicate: graph.value(node, SDO.value) for predicate, node in graph.predicate_objects(holder)}
    assert by_predicate == {CHARGING_C_RATE: Literal(0.5), DISCHARGING_C_RATE: Literal(2)}
    assert C_RATE not in by_predicate


@pytest.mark.parametrize("name", list(_CONTEXTS))
def test_ended_at_expands_to_prov_ended_at_time_as_an_integer(name: str) -> None:
    _, context = _CONTEXTS[name]
    graph = _graph(_record(context(), {}))

    ended = graph.value(TEST_IRI, PROV.endedAtTime)
    started = graph.value(TEST_IRI, PROV.startedAtTime)
    assert ended == Literal(ENDED, datatype=XSD_INTEGER)
    assert started == Literal(STARTED, datatype=XSD_INTEGER)


@pytest.mark.parametrize("path", [V1, ASSEMBLED], ids=lambda path: path.name)
def test_both_contexts_map_ended_at_like_started_at(path: Path) -> None:
    terms = _context_terms(path)
    assert terms["started_at"] == "prov:startedAtTime"
    assert terms["ended_at"] == "prov:endedAtTime"


@pytest.mark.parametrize("path", [V1, ASSEMBLED], ids=lambda path: path.name)
def test_each_condition_key_expands_to_the_class_the_transform_types_it_with(path: Path) -> None:
    terms = _context_terms(path)
    table = label_to_compact()
    wrong = {
        key: terms.get(key)
        for key in MAPPED
        if key not in terms or _expand(terms, terms[key]) != _expand(terms, table[_MEASUREMENT_PARAMETER_TERMS[key]])
    }
    assert not wrong, (
        f"{path.name} does not map these test-condition keys to the class _MEASUREMENT_PARAMETER_TERMS names. "
        f"v1 is append-only, so a key it already defines keeps its class: {wrong}"
    )
    assert not UNMAPPED & set(terms)
