"""What a record states and its JSON-LD export used to lose.

The times of records as comparable literals, a test's start and end, and a cell
chemistry outside the vocabulary.
"""

from __future__ import annotations

import json
import re
import warnings
from pathlib import Path

import pytest
import rdflib

import battinfo
from battinfo import jsonld
from battinfo._util import time_literal
from battinfo.transform.json_to_jsonld import _chemistry_text_node, _descriptor_specification_to_jsonld
from battinfo.ws import AuthoringWorkspace

XSD = rdflib.XSD
PROV = rdflib.PROV
TEST_IRI = "https://w3id.org/battinfo/test/0rp6-kncv-cyem-qwcd"
DATASET_IRI = "https://w3id.org/battinfo/dataset/0rp6-kncv-cyem-qwcd"
SPEC_IRI = "https://w3id.org/battinfo/spec/0rp6-kncv-cyem-qwcd"
PARAMETER_SETS = Path(__file__).resolve().parents[1] / "examples" / "parameter-set"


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
        # XSD takes offsets up to 14:00, and a year or an undelimited date is no count of seconds.
        ("2026-02-22T00:00:00+14:00", {"@type": "xsd:dateTime", "@value": "2026-02-22T00:00:00+14:00"}),
        ("2026-02-22T00:00:00+14:30", "2026-02-22T00:00:00+14:30"),
        ("2026", "2026"),
        ("202602", "202602"),
        ("2026053", "2026053"),
        ("20260222", "20260222"),
        ("\u00b2", "\u00b2"),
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


@pytest.mark.parametrize("field", ["created_at", "modified_at", "published_at"])
def test_a_dataset_time_in_milliseconds_is_left_out_with_a_warning(field: str) -> None:
    record = {"dataset": {"id": DATASET_IRI, "name": "D", field: 1771718400000}}
    with pytest.warns(UserWarning, match=f"{field} of dataset {DATASET_IRI}"):
        doc = jsonld.record_to_jsonld(record, "dataset")
    assert not {"dcterms:created", "dcterms:modified", "dcterms:issued", "schema:datePublished"} & set(doc)


def test_a_parameter_files_check_is_dated() -> None:
    [path, *_] = [p for p in sorted(PARAMETER_SETS.glob("*.json")) if '"checked_at"' in p.read_text(encoding="utf-8")]
    text = path.read_text(encoding="utf-8")
    doc = json.dumps(jsonld.record_to_jsonld(json.loads(text), "parameter-set"))
    stated = set(re.findall(r'"checked_at": "([^"]+)"', text))
    dated = [json.loads(node) for node in re.findall(r'"dcterms:date": (\{[^}]*\})', doc)]
    assert dated and all(node["@type"] == "xsd:date" for node in dated)
    assert {node["@value"] for node in dated} == stated
    assert doc.count('"dcterms:date"') == len(dated)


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


def test_a_chemistry_whose_classes_the_emitter_cannot_write_is_kept_as_text() -> None:
    assert _chemistry_text_node("Li-ion", known={"LithiumIonBattery"}) is None
    assert _chemistry_text_node("Li-ion", known=frozenset()) == {
        "@type": "schema:PropertyValue",
        "schema:propertyID": "chemistry",
        "schema:value": "Li-ion",
    }


def test_the_descriptor_emitter_keeps_the_chemistry_text_too() -> None:
    node = _descriptor_specification_to_jsonld({"model": "M", "chemistry": "NMC622 | Graphite"})
    assert node["schema:additionalProperty"]["schema:value"] == "NMC622 | Graphite"
    assert "schema:additionalProperty" not in _descriptor_specification_to_jsonld({"model": "M", "chemistry": "Li-ion"})


@pytest.mark.parametrize(
    "fields",
    [
        {"chemistry": "NMC622 | Graphite"},
        # The electrode bases alone would read back as li-mno2.
        {
            "chemistry": "Li foil | MnO2 paste",
            "positive_electrode_basis": "mno2",
            "negative_electrode_basis": "lithium",
        },
    ],
    ids=["no class", "a class the electrodes add"],
)
def test_a_free_text_chemistry_survives_a_deposit_round_trip(tmp_path: Path, fields: dict[str, str]) -> None:
    source = AuthoringWorkspace(root=tmp_path / "source", registry_url=None)
    source.license("cc-by-4.0")
    spec = battinfo.CellSpec(
        manufacturer="Example Lab",
        model="M1",
        format="cylindrical",
        properties={"nominal_voltage": {"value": 3.6, "unit": "V"}},
        **fields,
    )
    source.add("cell", spec=spec, serial_numbers=["M1-01"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        source.save()
        deposit = source.preview_jsonld()
        imported = AuthoringWorkspace(root=tmp_path / "imported", registry_url=None)
        imported.import_(str(deposit))
        imported.save()
    [path] = (tmp_path / "imported" / ".battinfo" / "records" / "cell-spec").glob("*.json")
    assert json.loads(path.read_text(encoding="utf-8"))["cell_spec"]["chemistry"] == fields["chemistry"]
