"""A dataset file's archived copy, and the rule that a file URL is never an archive.

Every file of a dataset can be downloaded on its own. A deposit that zips its
files, as a Zenodo record of more than its file limit must, keeps a copy of
each one inside the archive, and the dataset record says where that copy is
in ``archived_at`` (``schema:archivedAt``): the archive's URL with the file's
name in the archive as the fragment. ``content_url`` stays the URL of the file
itself.

The 0.8.0 dataset schema is frozen and does not take ``archived_at``, so the
field arrives with version 2 of the schema (IDENTIFIER_POLICY 11.1), which
takes every record the 0.8.0 schema takes. Validation flags a ``content_url``
that downloads an archive (``semantic.file_url_is_archive``): a warning under
the default and ingest policies, an error under strict and publisher, so
``ws.save()`` and ``ws.submit()`` refuse it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph, URIRef

from battinfo._util import archive_named_by, is_archive_media_type
from battinfo.bundle import Dataset
from battinfo.canonical_aliases import record_to_snake_aliases
from battinfo.entities import kind_for_type
from battinfo.jsonld import dataset_to_jsonld, record_to_jsonld
from battinfo.publication import _schema_distribution_node
from battinfo.validate import validate_record_report
from battinfo.validate.schema import schema_for_rel_path, validate_schema_data

ROOT = Path(__file__).resolve().parents[1]
CONTEXTS = ROOT / "src" / "battinfo" / "data" / "context"

CODE = "semantic.file_url_is_archive"
ARCHIVED_AT = "https://zenodo.org/records/123/files/data.zip#C01.bdf.parquet"
FILE_URL = "https://data.battery-genome.org/datasets/aaaa-bbbb-cccc-dddd/C01.bdf.parquet"
SCHEMA_ORG_ARCHIVED_AT = URIRef("https://schema.org/archivedAt")


def _record(*distributions: dict[str, Any], **body: Any) -> dict[str, Any]:
    """A small valid dataset record with *distributions*, and *body* added to its ``dataset`` object."""
    return {
        "schema_version": "0.2.0",
        "dataset": {
            "id": "https://w3id.org/battinfo/dataset/aaaa-bbbb-cccc-dddd",
            "short_id": "aaaabb",
            "identifier": "dataset:aaaa-bbbb-cccc-dddd",
            "name": "Cycling data of cell C01",
            "access_url": "https://doi.org/10.5281/zenodo.123",
            "about": ["https://w3id.org/battinfo/cell/aaaa-aaaa-aaaa-aaaa"],
            "distributions": [copy.deepcopy(d) for d in distributions],
            **body,
        },
        "provenance": {"source_type": "measurement", "retrieved_at": 1767225600, "battinfo_version": "0.8.0"},
    }


def _file(content_url: str = FILE_URL, **fields: Any) -> dict[str, Any]:
    return {
        "type": "DataDownload",
        "name": "C01.bdf.parquet",
        "content_url": content_url,
        "encoding_format": "application/vnd.apache.parquet",
        "role": "processed",
        **fields,
    }


def _flagged(report) -> list[tuple[str, str]]:
    return [(issue.severity, issue.path) for issue in report.issues if issue.code == CODE]


# ── The schema ────────────────────────────────────────────────────────────────


def test_version_2_of_the_schema_takes_archived_at_and_the_0_8_0_schema_does_not() -> None:
    record = _record(_file(archived_at=ARCHIVED_AT))
    assert validate_schema_data(record, schema_for_rel_path("v2/dataset.schema.json")).issues == ()
    issues = validate_schema_data(record, schema_for_rel_path("dataset.schema.json")).issues
    assert issues and any("archived_at" in issue.message for issue in issues)


def test_version_2_differs_from_the_0_8_0_schema_only_by_archived_at() -> None:
    """Every record the 0.8.0 schema takes, version 2 takes too: the only new rule is one optional property."""

    def without_annotations(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: without_annotations(v) for k, v in node.items() if k not in ("description", "$id")}
        if isinstance(node, list):
            return [without_annotations(v) for v in node]
        return node

    old = without_annotations(schema_for_rel_path("dataset.schema.json"))
    new = without_annotations(schema_for_rel_path("v2/dataset.schema.json"))
    added = new["$defs"]["DataDistribution"]["properties"].pop("archived_at")
    assert added == {"type": "string", "format": "uri"}
    assert new == old


def test_datasets_validate_against_version_2() -> None:
    assert kind_for_type("dataset").schema_file == "v2/dataset.schema.json"
    report = validate_record_report(_record(_file(archived_at=ARCHIVED_AT)), policy="publisher")
    assert report.ok, [issue.render() for issue in report.errors]


# ── The model, the aliases and the JSON-LD ────────────────────────────────────


def test_the_dataset_model_keeps_archived_at() -> None:
    record = _record(_file(archived_at=ARCHIVED_AT))
    assert Dataset.from_record(record).to_record()["dataset"]["distributions"] == record["dataset"]["distributions"]


def test_the_camel_case_spelling_is_read_as_archived_at() -> None:
    record = _record(_file(archivedAt=ARCHIVED_AT))
    (distribution,) = record_to_snake_aliases(record)["dataset"]["distributions"]
    assert distribution["archived_at"] == ARCHIVED_AT and "archivedAt" not in distribution


def test_the_json_ld_gives_the_archived_copy_as_schema_archived_at() -> None:
    record = _record(_file(archived_at=ARCHIVED_AT))
    (distribution,) = dataset_to_jsonld(record)["dcat:distribution"]
    assert distribution["dcat:downloadURL"] == {"@id": FILE_URL}
    assert distribution["schema:archivedAt"] == {"@id": ARCHIVED_AT}
    graph = Graph().parse(data=json.dumps(record_to_jsonld(record, "dataset", context="inline")), format="json-ld")
    assert list(graph.objects(None, SCHEMA_ORG_ARCHIVED_AT)) == [URIRef(ARCHIVED_AT)]


def test_a_file_without_an_archived_copy_gets_no_archived_at() -> None:
    (distribution,) = dataset_to_jsonld(_record(_file()))["dcat:distribution"]
    assert "schema:archivedAt" not in distribution


@pytest.mark.parametrize("context", ["records.context.json", "records.context.v1.json"])
def test_both_record_contexts_map_archived_at_to_schema_org(context: str) -> None:
    terms = json.loads((CONTEXTS / context).read_text(encoding="utf-8"))["@context"]
    assert terms["archived_at"] == {"@id": "schema:archivedAt", "@type": "@id"}


def test_the_publication_graph_carries_the_archived_copy() -> None:
    node = _schema_distribution_node(_file(archived_at=ARCHIVED_AT), part_of_id="file:///data/")
    assert node is not None and node["schema:archivedAt"] == ARCHIVED_AT


# ── A file URL is never an archive ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("location", "archive"),
    [
        ("https://zenodo.org/records/1/files/data.zip", "data.zip"),
        ("https://zenodo.org/records/1/files/data.zip#C01.csv", "data.zip"),
        ("https://zenodo.org/records/1/files/DATA.ZIP?download=1", "DATA.ZIP"),
        ("https://zenodo.org/api/records/1/files/data.zip/content", "data.zip"),
        ("https://example.org/files/run%201.tar.gz", "run 1.tar.gz"),
        ("https://example.org/files/run.tgz", "run.tgz"),
        ("https://example.org/files/run.7z", "run.7z"),
        ("https://example.org/files/run.csv", None),
        ("https://example.org/files/run.csv.gz", None),
        ("https://example.org/files/cell.ndax", None),
        ("https://example.org/download?file=data.zip", None),
        ("https://zenodo.org/api/records/1/files/run.parquet/content", None),
        ("", None),
        (None, None),
    ],
)
def test_archive_named_by(location: object, archive: str | None) -> None:
    assert archive_named_by(location) == archive


def test_archive_media_types() -> None:
    assert is_archive_media_type("application/zip")
    assert is_archive_media_type("Application/X-7z-Compressed; charset=binary")
    assert not is_archive_media_type("application/gzip")
    assert not is_archive_media_type("application/vnd.apache.parquet")
    assert not is_archive_media_type(None)


@pytest.mark.parametrize(
    "content_url",
    [
        "https://zenodo.org/records/123/files/data.zip",
        ARCHIVED_AT,
        "https://zenodo.org/api/records/123/files/data.zip/content",
    ],
)
def test_a_file_url_that_downloads_an_archive_warns_by_default_and_fails_strict_and_publisher(content_url: str) -> None:
    record = _record(_file(content_url))
    for policy in ("default", "ingest"):
        report = validate_record_report(record, policy=policy)
        assert report.ok, [issue.render() for issue in report.errors]
        assert _flagged(report) == [("warning", "dataset.distributions[0].content_url")]
    for policy in ("strict", "publisher"):
        report = validate_record_report(record, policy=policy)
        assert not report.ok
        assert _flagged(report) == [("error", "dataset.distributions[0].content_url")]


def test_a_file_stated_to_be_an_archive_is_flagged_whatever_its_url() -> None:
    record = _record(_file("https://example.org/download?id=7", encoding_format="application/zip"))
    assert _flagged(validate_record_report(record, policy="strict")) == [
        ("error", "dataset.distributions[0].content_url")
    ]


def test_the_message_says_where_the_archived_copy_goes() -> None:
    report = validate_record_report(_record(_file("https://zenodo.org/records/1/files/data.zip")), policy="strict")
    (issue,) = [issue for issue in report.issues if issue.code == CODE]
    assert "data.zip" in issue.message and "archived_at" in issue.message


def test_an_archived_copy_in_a_zip_is_fine_beside_a_file_url() -> None:
    report = validate_record_report(_record(_file(archived_at=ARCHIVED_AT)), policy="strict")
    assert report.ok and _flagged(report) == []


def test_a_member_dataset_whose_access_url_downloads_an_archive_is_flagged() -> None:
    record = _record(_file(), access_url="https://zenodo.org/records/123/files/data.zip")
    assert _flagged(validate_record_report(record, policy="strict")) == [("error", "dataset.access_url")]


def test_a_collection_keeps_its_access_url() -> None:
    """A collection's access_url is its landing page and is frozen into its IRI, so it is left alone."""
    record = _record(access_url="https://zenodo.org/records/123/files/data.zip", additional_type=["DatasetSeries"])
    del record["dataset"]["about"]
    del record["dataset"]["distributions"]
    assert _flagged(validate_record_report(record, policy="strict")) == []


def test_the_packaged_example_with_archived_copies_validates_strictly() -> None:
    examples = ROOT / "examples"
    record = json.loads((examples / "dataset/dataset-tfzq-e0gq-f8xd-m6h2.json").read_text(encoding="utf-8"))
    report = validate_record_report(record, source_root=examples, policy="strict")
    assert report.ok, [issue.render() for issue in report.errors]
    distributions = record["dataset"]["distributions"]
    assert all(archive_named_by(d["content_url"]) is None for d in distributions)
    assert all(archive_named_by(d["archived_at"]) == "Dataset-rocrate.zip" for d in distributions)
