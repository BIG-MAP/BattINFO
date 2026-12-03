"""A quantity's ``value_text`` reaches the RDF as ``schema:description``, in the export and in a record body.

The schema.org copy of a quantity gives a non-blank ``value_text`` as ``schema:description``,
beside the number in ``schema:value`` or, for a text-only quantity, beside the same text in
``schema:value``. The EMMO node of an as-run condition gives the number and the text as
``hasNumberValue`` and ``hasStringValue``. The records contexts map ``value_text`` to
``schema:description`` wherever it appears. ``typical_value`` has no context term, since a
quantity may also carry ``value`` and the two would share ``schema:value``. Expansion runs
offline through the validator's document loader.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pyld import jsonld as _jsonld
from rdflib import RDF, Graph, Literal, Namespace, URIRef

from battinfo.jsonld import record_to_jsonld
from battinfo.transform.json_to_jsonld import (
    _condition_qualifier,
    _descriptor_property_nodes,
    schema_quantity_fields,
)
from battinfo.validate.jsonld import _BATTINFO_RECORDS_CONTEXT_URL, _pyld_document_loader

ROOT = Path(__file__).resolve().parents[1]
CONTEXT_DIR = ROOT / "src" / "battinfo" / "data" / "context"
V1 = CONTEXT_DIR / "records.context.v1.json"
ASSEMBLED = CONTEXT_DIR / "records.context.json"

SDO = Namespace("https://schema.org/")
EMMO = Namespace("https://w3id.org/emmo#")
ECHEM = Namespace("https://w3id.org/emmo/domain/electrochemistry#")
HAS_MEASUREMENT_PARAMETER = URIRef(
    "https://w3id.org/emmo/domain/characterisation-methodology/chameo#hasMeasurementParameter"
)
HAS_NUMERICAL_PART = EMMO["EMMO_8ef3cd6d_ae58_4a8d_9fc0_ad8f49015cd0"]
HAS_NUMBER_VALUE = EMMO["EMMO_faf79f53_749d_40b2_807c_d34244c192f4"]
HAS_STRING_VALUE = EMMO["EMMO_02face50_43a1_40ce_a909_dfe54d5e186b"]
AMBIENT_CELSIUS_TEMPERATURE = ECHEM["electrochemistry_abd08921_6f3b_4a48_811e_7685c58aec0b"]
CYCLE_LIFE = ECHEM["electrochemistry_ae782b14_88ce_4cdd_9418_12aca00be937"]
CONDITIONS = URIRef("https://w3id.org/battinfo/conditions")
TEST_IRI = URIRef("https://example.org/test/0001")
SPEC_IRI = URIRef("https://example.org/spec/0001")

TEXT = "room temperature"
ROOM_TEMPERATURE = {"value_text": TEXT, "typical_value": 25, "unit": "degC", "value_basis": "Conventional"}


def _context(name: str) -> object:
    """v1 by its URL, as the registry names it, and the assembled context inline."""
    if name == "v1":
        return [_BATTINFO_RECORDS_CONTEXT_URL]
    return json.loads(ASSEMBLED.read_text(encoding="utf-8"))["@context"]


def _graph(doc: dict) -> Graph:
    nquads = _jsonld.to_rdf(doc, {"format": "application/n-quads", "documentLoader": _pyld_document_loader})
    return Graph().parse(data=nquads, format="nt")


def _property_value(graph: Graph, subject: URIRef, name: str) -> object:
    [node] = [
        node for node in graph.objects(subject, SDO.additionalProperty) if graph.value(node, SDO.name) == Literal(name)
    ]
    return node


def test_a_test_condition_keeps_its_number_and_its_text_in_both_layers() -> None:
    record = {
        "test": {
            "id": str(TEST_IRI),
            "name": "Example cycling test",
            "kind": "cycling",
            "conditions": {"ambient_temperature": dict(ROOM_TEMPERATURE)},
        }
    }
    graph = _graph(record_to_jsonld(record, "test"))

    pv = _property_value(graph, TEST_IRI, "ambient_temperature")
    assert graph.value(pv, SDO.value).toPython() == 25
    assert graph.value(pv, SDO.description) == Literal(TEXT)
    assert graph.value(pv, SDO.unitText) == Literal("degC")

    [param] = graph.objects(TEST_IRI, HAS_MEASUREMENT_PARAMETER)
    assert AMBIENT_CELSIUS_TEMPERATURE in set(graph.objects(param, RDF.type))
    assert graph.value(graph.value(param, HAS_NUMERICAL_PART), HAS_NUMBER_VALUE).toPython() == 25
    assert graph.value(param, HAS_STRING_VALUE) == Literal(TEXT)


def test_a_condition_on_a_declared_value_keeps_its_text() -> None:
    (node,) = _descriptor_property_nodes(
        {
            "porosity": {
                "value": 0.4,
                "unit": "1",
                "value_basis": "Conventional",
                "conditions": {"temperature": {"value": 25, "unit": "degC", "value_text": TEXT}},
            }
        }
    )
    qualifier = node["schema:valueReference"]
    assert qualifier["schema:value"] == 25
    assert qualifier["schema:description"] == TEXT


@pytest.mark.parametrize(
    ("quantity", "expected"),
    [
        (
            {"value_text": ">1000", "unit": "count"},
            {"schema:value": ">1000", "schema:description": ">1000", "schema:unitText": "count"},
        ),
        ({"value": 25, "value_text": TEXT}, {"schema:value": 25, "schema:description": TEXT}),
        ({"typical_value": 25, "value_text": " "}, {"schema:value": 25}),
    ],
    ids=["text-only", "number-and-text", "blank-text"],
)
def test_the_schema_org_fields_describe_a_quantity_with_its_text(quantity: dict, expected: dict) -> None:
    assert schema_quantity_fields(quantity) == expected


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ({"value_text": TEXT}, {"schema:value": TEXT, "schema:description": TEXT}),
        ({"value": 25, "unit": "degC", "value_text": " "}, {"schema:value": 25, "schema:unitText": "degC"}),
        (
            {"typical_value": 25, "unit": "degC", "value_text": TEXT},
            {"schema:value": 25, "schema:description": TEXT, "schema:unitText": "degC"},
        ),
    ],
    ids=["text-only", "blank-text", "typical-value-and-text"],
)
def test_a_declared_value_qualifier_describes_its_condition_with_its_text(condition: dict, expected: dict) -> None:
    qualifier = _condition_qualifier("temperature", condition)
    assert qualifier == {"@type": "schema:PropertyValue", "schema:propertyID": "temperature", **expected}


@pytest.mark.parametrize("name", ["v1", "assembled"])
def test_a_record_body_keeps_a_conditions_text(name: str) -> None:
    doc = {
        "@context": _context(name),
        "@id": str(TEST_IRI),
        "test": {"name": "Example cycling test", "conditions": {"ambient_temperature": dict(ROOM_TEMPERATURE)}},
    }
    graph = _graph(doc)

    node = graph.value(graph.value(TEST_IRI, CONDITIONS), AMBIENT_CELSIUS_TEMPERATURE)
    assert graph.value(node, SDO.description) == Literal(TEXT)
    assert graph.value(node, SDO.unitText) == Literal("degC")


@pytest.mark.parametrize("name", ["v1", "assembled"])
def test_a_record_body_keeps_a_text_only_quantity(name: str) -> None:
    doc = {
        "@context": _context(name),
        "@id": str(SPEC_IRI),
        "cell_spec": {"properties": {"cycle_life": {"value_text": ">1000", "unit": "count"}}},
    }
    graph = _graph(doc)

    node = graph.value(SPEC_IRI, CYCLE_LIFE)
    assert graph.value(node, SDO.description) == Literal(">1000")
    assert graph.value(node, SDO.unitText) == Literal("count")
    assert graph.value(node, SDO.value) is None


@pytest.mark.parametrize("path", [V1, ASSEMBLED], ids=lambda path: path.name)
def test_value_text_is_a_term_and_typical_value_and_value_basis_are_not(path: Path) -> None:
    terms = json.loads(path.read_text(encoding="utf-8"))["@context"]
    assert terms["value_text"] == "schema:description"
    assert "typical_value" not in terms
    assert "value_basis" not in terms
