"""A test record body expanded against the records contexts keeps its conditions and end time.

Each key of ``_MEASUREMENT_PARAMETER_TERMS`` not in ``UNMAPPED`` is a term of the v1
context and of the assembled ``records.context.json``, expanding to the class the
transform types the condition with, and ``ended_at`` expands to ``prov:endedAtTime``
like ``started_at`` to ``prov:startedAtTime``. Expansion runs offline: the v1 URL
resolves to the bundled copy through the validator's document loader.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pyld import jsonld as _jsonld
from rdflib import RDF, SKOS, Graph, Literal, Namespace, URIRef

from battinfo.jsonld import condition_quantity_node, record_to_jsonld
from battinfo.transform.cell_spec_node import cell_spec_property_nodes, label_to_compact
from battinfo.transform.json_to_jsonld import _MEASUREMENT_PARAMETER_TERMS
from battinfo.validate import validate_publication_report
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
CHARGING_P_RATE = ECHEM["electrochemistry_93f000d8_efc1_4364_896c_c9ebc4c7ce3a"]
DISCHARGING_P_RATE = ECHEM["electrochemistry_b6f33044_1892_41a4_ae89_8683d4225f8d"]
DEPTH_OF_DISCHARGE = ECHEM["electrochemistry_1acab8af_9798_45df_a64b_a7030c57a4de"]
WATT_PER_WATT_HOUR = ECHEM["WattPerWattHour"]
UNIT_ONE = URIRef("https://w3id.org/emmo#EMMO_5ebd5e01_0ed3_49a2_a30d_cd05cbe72978")
PERCENT_UNIT = ECHEM["electrochemistry_8430be19_6cae_4a15_a570_3c15d0d190eb"]
HAS_MEASUREMENT_PARAMETER = URIRef(
    "https://w3id.org/emmo/domain/characterisation-methodology/chameo#hasMeasurementParameter"
)
HAS_MEASUREMENT_UNIT = URIRef("https://w3id.org/emmo#EMMO_bed1d005_b04e_4a90_94cf_02bc678a8569")
HAS_PROPERTY = URIRef("https://w3id.org/emmo#EMMO_e1097637_70d2_4895_973f_2396f04fa204")
AMPERE_PER_AMPERE_HOUR = ECHEM["AmperePerAmpereHour"]
PROTOCOL_IRI = URIRef("https://example.org/protocol/0001")

# The P-rate and depth-of-discharge keys: (key, value, unit, class IRI, unit IRI).
# Depth of discharge is EMMO's charge ratio, stated in 1 or in %.
RATE_AND_DEPTH = [
    ("charging_p_rate", 0.5, "W/Wh", CHARGING_P_RATE, WATT_PER_WATT_HOUR),
    ("discharging_p_rate", 2, "W/Wh", DISCHARGING_P_RATE, WATT_PER_WATT_HOUR),
    ("depth_of_discharge", 0.8, "1", DEPTH_OF_DISCHARGE, UNIT_ONE),
    ("depth_of_discharge", 80, "%", DEPTH_OF_DISCHARGE, PERCENT_UNIT),
]
RATE_AND_DEPTH_IDS = [f"{key}-{unit}" for key, _, unit, _, _ in RATE_AND_DEPTH]

# Table keys the contexts leave out. A temperature takes CelsiusTemperature or, in
# kelvin, ThermodynamicTemperature (jsonld.temperature_class), and a term has one class.
# initial_state_of_charge has state_of_charge's class, so a record body that states
# both would give one node two values with nothing to tell them apart.
UNMAPPED = frozenset({"temperature", "initial_state_of_charge"})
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


@pytest.mark.parametrize("path", [V1, ASSEMBLED], ids=lambda path: path.name)
@pytest.mark.parametrize(
    ("key", "cls"),
    [
        ("charging_p_rate", CHARGING_P_RATE),
        ("discharging_p_rate", DISCHARGING_P_RATE),
        ("depth_of_discharge", DEPTH_OF_DISCHARGE),
    ],
)
def test_a_p_rate_or_depth_of_discharge_key_expands_to_its_class(path: Path, key: str, cls: URIRef) -> None:
    terms = _context_terms(path)
    assert URIRef(_expand(terms, terms[key])) == cls


@pytest.mark.parametrize("name", list(_CONTEXTS))
def test_p_rate_and_depth_of_discharge_conditions_expand_to_their_classes(name: str) -> None:
    _, context = _CONTEXTS[name]
    conditions = {
        "charging_p_rate": {"value": 0.5, "unit": "W/Wh"},
        "discharging_p_rate": {"value": 2, "unit": "W/Wh"},
        "depth_of_discharge": {"value": 0.8, "unit": "1"},
    }
    graph = _graph(_record(context(), conditions))
    holder = graph.value(TEST_IRI, CONDITIONS)

    by_predicate = {predicate: graph.value(node, SDO.value) for predicate, node in graph.predicate_objects(holder)}
    assert by_predicate == {
        CHARGING_P_RATE: Literal(0.5),
        DISCHARGING_P_RATE: Literal(2),
        DEPTH_OF_DISCHARGE: Literal(0.8),
    }


@pytest.mark.parametrize(("key", "value", "unit", "cls", "unit_iri"), RATE_AND_DEPTH, ids=RATE_AND_DEPTH_IDS)
def test_the_export_types_a_p_rate_or_depth_of_discharge_condition_with_its_class_and_unit(
    key: str, value: float, unit: str, cls: URIRef, unit_iri: URIRef
) -> None:
    record = {
        "test": {
            "id": str(TEST_IRI),
            "name": "Example cycling test",
            "kind": "cycling",
            "conditions": {key: {"value": value, "unit": unit}},
        }
    }
    graph = _graph(record_to_jsonld(record, "test"))

    [param] = graph.objects(TEST_IRI, HAS_MEASUREMENT_PARAMETER)
    assert cls in set(graph.objects(param, RDF.type))
    assert graph.value(param, HAS_MEASUREMENT_UNIT) == unit_iri
    assert graph.value(param, SKOS.prefLabel) == Literal(key)


@pytest.mark.parametrize(("key", "value", "unit", "cls", "unit_iri"), RATE_AND_DEPTH, ids=RATE_AND_DEPTH_IDS)
def test_a_protocol_types_a_p_rate_or_depth_of_discharge_condition_with_its_class_and_unit(
    key: str, value: float, unit: str, cls: URIRef, unit_iri: URIRef
) -> None:
    node = condition_quantity_node(key, value, unit)
    assert node is not None
    terms = _context_terms(V1)
    assert URIRef(_expand(terms, terms[node["@type"]])) == cls
    assert URIRef(_expand(terms, node["hasMeasurementUnit"]["@id"])) == unit_iri
    assert node["skos:prefLabel"] == key


@pytest.mark.parametrize("unit", ["C", "A/Ah"])
def test_a_protocol_types_its_directional_c_rates_and_warns_on_neither(unit: str) -> None:
    def protocol(conditions: dict) -> dict:
        record = {
            "test_spec": {"id": str(PROTOCOL_IRI), "name": "Example protocol", "kind": "cycling"},
            "conditions": conditions,
        }
        return record_to_jsonld(record, "test-protocol")

    rates = {"charging_c_rate": {"value": 0.5, "unit": unit}, "discharging_c_rate": {"value": 2, "unit": unit}}
    doc = protocol(rates)
    graph = _graph(doc)

    by_class = {}
    for node in graph.objects(PROTOCOL_IRI, HAS_PROPERTY):
        [cls] = graph.objects(node, RDF.type)
        by_class[cls] = (graph.value(node, SKOS.prefLabel), graph.value(node, HAS_MEASUREMENT_UNIT))
    assert by_class == {
        CHARGING_C_RATE: (Literal("charging_c_rate"), AMPERE_PER_AMPERE_HOUR),
        DISCHARGING_C_RATE: (Literal("discharging_c_rate"), AMPERE_PER_AMPERE_HOUR),
    }
    assert "schema:additionalProperty" not in doc

    def unmapped(doc: dict) -> list:
        report = validate_publication_report(copy.deepcopy(doc), policy="publisher")
        return [issue for issue in report.issues if issue.code == "publication.test_condition_unmapped"]

    assert not unmapped(doc)
    # The check does see a condition the table leaves out.
    assert unmapped(protocol({**rates, "cell_orientation": {"value": 1, "unit": "1"}}))


def _energy_under(key: str, value: float, unit: str, basis: str) -> dict:
    """A cell's discharging energy stated under one condition, on *basis*."""
    [node] = cell_spec_property_nodes(
        {
            "discharging_energy": {
                "value": 10.5,
                "unit": "Wh",
                "value_basis": basis,
                "conditions": {key: {"value": value, "unit": unit}},
            }
        },
        context_label="example",
    )
    return node


@pytest.mark.parametrize(("key", "value", "unit", "cls", "unit_iri"), RATE_AND_DEPTH, ids=RATE_AND_DEPTH_IDS)
def test_a_measured_value_types_a_p_rate_or_depth_of_discharge_parameter_with_its_class_and_unit(
    key: str, value: float, unit: str, cls: URIRef, unit_iri: URIRef
) -> None:
    param = _energy_under(key, value, unit, "Measured")["isOutputOf"]["hasMeasurementParameter"]
    terms = _context_terms(V1)
    assert URIRef(_expand(terms, terms[param["@type"][0]])) == cls
    assert URIRef(param["hasMeasurementUnit"]) == unit_iri
    assert param["hasNumericalPart"]["hasNumberValue"] == value
    assert param["skos:prefLabel"] == key


@pytest.mark.parametrize(("key", "value", "unit", "cls", "unit_iri"), RATE_AND_DEPTH, ids=RATE_AND_DEPTH_IDS)
def test_a_declared_value_names_a_p_rate_or_depth_of_discharge_condition_in_a_qualifier(
    key: str, value: float, unit: str, cls: URIRef, unit_iri: URIRef
) -> None:
    node = _energy_under(key, value, unit, "Rated")
    assert "isOutputOf" not in node
    assert node["schema:valueReference"] == {
        "@type": "schema:PropertyValue",
        "schema:propertyID": key,
        "schema:value": value,
        "schema:unitText": unit,
    }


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
