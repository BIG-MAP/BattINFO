"""What a record states and its JSON-LD export used to lose.

The times of records as comparable literals, a test's start and end, and a cell
chemistry outside the vocabulary.
"""

from __future__ import annotations

import json
import warnings

import pytest
import rdflib

from battinfo import jsonld
from battinfo._util import time_literal
from battinfo.transform.cell_spec_node import label_to_compact
from battinfo.transform.json_to_jsonld import _entity_type_map

XSD = rdflib.XSD
PROV = rdflib.PROV
TEST_IRI = "https://w3id.org/battinfo/test/0rp6-kncv-cyem-qwcd"
DATASET_IRI = "https://w3id.org/battinfo/dataset/0rp6-kncv-cyem-qwcd"
SPEC_IRI = "https://w3id.org/battinfo/spec/0rp6-kncv-cyem-qwcd"


def _graph(doc: dict) -> rdflib.Graph:
    graph = rdflib.Graph()
    graph.parse(data=json.dumps(doc), format="json-ld")
    return graph


# ── Times ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1771718400, {"@type": "xsd:dateTime", "@value": "2026-02-22T00:00:00Z"}),
        ("1771718400", {"@type": "xsd:dateTime", "@value": "2026-02-22T00:00:00Z"}),
        ("2026-02-22T00:00:00Z", {"@type": "xsd:dateTime", "@value": "2026-02-22T00:00:00Z"}),
        ("2026-02-22T01:00:00.5+01:00", {"@type": "xsd:dateTime", "@value": "2026-02-22T01:00:00.5+01:00"}),
        ("2026-02-22", {"@type": "xsd:date", "@value": "2026-02-22"}),
        # Text no xsd type holds keeps its words and claims no type.
        ("2026-02-30", "2026-02-30"),
        ("2026-02-22T25:00:00Z", "2026-02-22T25:00:00Z"),
        ("2026-02-22 10:00", "2026-02-22 10:00"),
        ("early 2026", "early 2026"),
        (None, None),
        ("", None),
        (True, None),
    ],
)
def test_a_time_is_typed_only_when_the_type_holds(value: object, expected: object) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert time_literal(value) == expected  # type: ignore[arg-type]


def test_a_tests_start_and_end_reach_the_export() -> None:
    doc = jsonld.record_to_jsonld(
        {"test": {"id": TEST_IRI, "name": "T", "started_at": 1771718400, "ended_at": 1771804800}},
        "test",
        context="inline",
    )
    graph = _graph(doc)
    subject = rdflib.URIRef(TEST_IRI)
    assert graph.value(subject, PROV.startedAtTime) == rdflib.Literal("2026-02-22T00:00:00Z", datatype=XSD.dateTime)
    assert graph.value(subject, PROV.endedAtTime) == rdflib.Literal("2026-02-23T00:00:00Z", datatype=XSD.dateTime)
    assert doc["schema:startTime"] == "2026-02-22T00:00:00Z"
    assert doc["schema:endTime"] == "2026-02-23T00:00:00Z"


def test_a_test_without_times_states_none() -> None:
    doc = jsonld.record_to_jsonld({"test": {"id": TEST_IRI, "name": "T"}}, "test")
    assert not {"prov:startedAtTime", "prov:endedAtTime", "schema:startTime", "schema:endTime"} & set(doc)


def test_a_test_time_in_milliseconds_is_left_out_with_a_warning() -> None:
    record = {"test": {"id": TEST_IRI, "name": "T", "started_at": 1771718400000}}
    with pytest.warns(UserWarning, match=f"started_at of test {TEST_IRI}"):
        doc = jsonld.record_to_jsonld(record, "test")
    assert "prov:startedAtTime" not in doc and "schema:startTime" not in doc


def test_dates_can_be_compared_in_a_query() -> None:
    doc = jsonld.record_to_jsonld(
        {
            "dataset": {"id": DATASET_IRI, "name": "D", "created_at": 1771718400},
            "provenance": {"source_type": "measurement", "retrieved_at": 1771718400},
        },
        "dataset",
        context="inline",
    )
    graph = _graph(doc)
    query = """
        PREFIX dcterms: <http://purl.org/dc/terms/>
        PREFIX prov: <http://www.w3.org/ns/prov#>
        PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
        ASK { ?d dcterms:created ?c ; dcterms:source/prov:generatedAtTime ?g .
              FILTER(?c > "2026-01-01T00:00:00Z"^^xsd:dateTime && ?g < "2027-01-01T00:00:00Z"^^xsd:dateTime) }
    """
    assert graph.query(query).askAnswer


# ── Chemistry ──────────────────────────────────────────────────


def _cell_spec(**fields: object) -> dict:
    return jsonld.record_to_jsonld(
        {"cell_spec": {"id": SPEC_IRI, "name": "Cell", "model": "M", "cell_format": "cylindrical", **fields}},
        "cell-spec",
    )


def test_a_chemistry_outside_the_vocabulary_is_kept_as_text() -> None:
    doc = _cell_spec(chemistry="NMC622 | Graphite")
    assert doc["schema:additionalProperty"] == {
        "@type": "schema:PropertyValue",
        "schema:propertyID": "chemistry",
        "schema:value": "NMC622 | Graphite",
    }


@pytest.mark.parametrize("chemistry", ["Li-ion", "li-primary", "unknown", " ", None])
def test_a_chemistry_a_class_states_or_nobody_knows_adds_no_text(chemistry: str | None) -> None:
    assert "schema:additionalProperty" not in _cell_spec(chemistry=chemistry)


def test_every_recognised_chemistry_is_stated_by_a_class_or_as_text() -> None:
    """A label whose classes the emitter cannot write falls back to text, so none is lost."""
    for label in _entity_type_map()["chemistry"]:
        doc = _cell_spec(chemistry=label)
        stated = set(_entity_type_map()["chemistry"][label]["battery_types"]) & set(label_to_compact())
        types = doc["isDescriptionFor"]["@type"]
        assert stated & set([types] if isinstance(types, str) else types) or "schema:additionalProperty" in doc, label
