"""A dataset file's archived copy, and the rule that a published file URL is never an archive.

Every published file of a dataset can be downloaded on its own. A deposit that
zips its files, as a Zenodo record with more files than its default limit
does, holds each one inside the archive, and the dataset record says where that
copy is in ``archived_at`` (``schema:archivedAt``): the archive's URL with the
file's name in the archive as the fragment. ``content_url`` stays the URL of
the file itself.

The 0.8.0 dataset schema is frozen and does not take ``archived_at``, so the
field arrives with version 2 of the schema (IDENTIFIER_POLICY 11.1), which
takes every record the 0.8.0 schema takes. Validation flags a ``content_url``
that downloads an archive or points into one (``semantic.file_url_is_archive``).
It is an error under the publisher policy, which ``ws.submit()`` applies, and a
warning under the others, so local work, imports and ``ws.save()`` carry on, as
for a parameter file with no source file.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import tempfile
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph, URIRef

import battinfo
from battinfo import zenodo as zenodo_module
from battinfo._util import archive_named_by, is_archive_media_type
from battinfo.api import save_dataset
from battinfo.api._resolver import _schema_distribution_value
from battinfo.bundle import Dataset
from battinfo.canonical_aliases import record_to_snake_aliases
from battinfo.entities import kind_for_type
from battinfo.jsonld import dataset_to_jsonld, record_to_jsonld
from battinfo.publication import _schema_distribution_node
from battinfo.registry import Registry
from battinfo.validate import validate_record_report
from battinfo.validate.schema import schema_for_rel_path, validate_schema_data
from battinfo.validate.semantic import validate_semantic_report
from battinfo.ws import AuthoringWorkspace

ROOT = Path(__file__).resolve().parents[1]
CONTEXTS = ROOT / "src" / "battinfo" / "data" / "context"
EXAMPLES = ROOT / "examples"

CODE = "semantic.file_url_is_archive"
ARCHIVED_AT = "https://zenodo.org/records/123/files/data.zip#C01.bdf.parquet"
FILE_URL = "https://example.org/files/aaaa-bbbb-cccc-dddd/C01.bdf.parquet"
SCHEMA_ORG_ARCHIVED_AT = URIRef("https://schema.org/archivedAt")
CSV = "test_time_second,voltage_volt,current_ampere\n0,3.0,0\n60,3.5,0.001\n"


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
            return {k: without_annotations(v) for k, v in node.items() if k not in ("description", "$id", "$comment")}
        if isinstance(node, list):
            return [without_annotations(v) for v in node]
        return node

    old = without_annotations(schema_for_rel_path("dataset.schema.json"))
    new = without_annotations(schema_for_rel_path("v2/dataset.schema.json"))
    added = new["$defs"]["DataDistribution"]["properties"].pop("archived_at")
    assert added == {"type": "string", "format": "uri"}
    assert new == old
    # content_url stays required: every file a record describes has a URL of its own.
    assert schema_for_rel_path("v2/dataset.schema.json")["$defs"]["DataDistribution"]["required"] == [
        "content_url",
        "encoding_format",
    ]


def test_datasets_validate_against_version_2() -> None:
    assert kind_for_type("dataset").schema_file == "v2/dataset.schema.json"
    report = validate_record_report(_record(_file(archived_at=ARCHIVED_AT)), policy="publisher")
    assert report.ok, [issue.render() for issue in report.errors]


# ── The model, the aliases and the JSON-LD ────────────────────────────────────


def test_the_dataset_model_keeps_archived_at() -> None:
    record = _record(_file(archived_at=ARCHIVED_AT))
    assert Dataset.from_record(record).to_record()["dataset"]["distributions"] == record["dataset"]["distributions"]


def test_a_saved_dataset_keeps_archived_at_on_disk(tmp_path: Path) -> None:
    save_dataset(_record(_file(archived_at=ARCHIVED_AT)), source_root=tmp_path, resolve_references=False)
    (saved,) = [json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.rglob("*.json") if "dataset" in p.parts]
    assert saved["dataset"]["distributions"][0]["archived_at"] == ARCHIVED_AT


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


def test_the_publication_graph_and_the_resolver_carry_the_archived_copy() -> None:
    node = _schema_distribution_node(_file(archived_at=ARCHIVED_AT), part_of_id="file:///data/")
    assert node is not None and node["schema:archivedAt"] == ARCHIVED_AT
    resolved = _schema_distribution_value(_file(archived_at=ARCHIVED_AT), part_of_id="https://example.org/d")
    assert resolved is not None and resolved["schema:archivedAt"] == ARCHIVED_AT


# ── A published file URL is never an archive ──────────────────────────────────


@pytest.mark.parametrize(
    ("location", "archive"),
    [
        ("https://zenodo.org/records/1/files/data.zip", "data.zip"),
        ("https://zenodo.org/records/1/files/data.zip#C01.csv", "data.zip"),
        ("https://zenodo.org/records/1/files/DATA.ZIP?download=1", "DATA.ZIP"),
        ("https://zenodo.org/api/records/1/files/data.zip/content", "data.zip"),
        ("https://zenodo.org/api/records/1/files-archive", "files-archive"),
        ("https://api.github.com/repos/lab/data/zipball/v1.0", "zipball"),
        ("https://api.github.com/repos/lab/data/tarball", "tarball"),
        ("https://example.org/tarball/data.csv", None),
        ("https://data.mendeley.com/public-api/zip/abc123/download/1", "zip"),
        ("https://example.org/files/run%201.tar.gz", "run 1.tar.gz"),
        ("https://example.org/files/run.tgz", "run.tgz"),
        ("https://example.org/files/run.tar.zst", "run.tar.zst"),
        ("https://example.org/files/run.7z", "run.7z"),
        ("https://example.org/files/run.rar", "run.rar"),
        ("https://example.org/files/run.csv", None),
        ("https://example.org/files/run.csv.gz", None),
        ("https://example.org/files/cell.ndax", None),
        ("https://example.org/download?file=data.zip", None),
        ("https://zenodo.org/api/records/1/files/run.parquet/content", None),
        ("http://[bad/x.zip", None),
        ("", None),
        (None, None),
    ],
)
def test_archive_named_by(location: object, archive: str | None) -> None:
    assert archive_named_by(location) == archive


def test_archive_media_types() -> None:
    assert is_archive_media_type("application/zip")
    assert is_archive_media_type("Application/X-7z-Compressed; charset=binary")
    assert is_archive_media_type("application/x-gtar")
    assert is_archive_media_type("zip")
    assert not is_archive_media_type("application/gzip")
    assert not is_archive_media_type("application/vnd.apache.parquet")
    assert not is_archive_media_type(None)


@pytest.mark.parametrize(
    "content_url",
    [
        "https://zenodo.org/records/123/files/data.zip",
        ARCHIVED_AT,
        "https://zenodo.org/api/records/123/files/data.zip/content",
        "https://doi.org/10.5281/zenodo.123#dir/C01.csv",
    ],
)
def test_a_file_url_that_downloads_or_points_into_an_archive_fails_only_the_publisher_policy(
    content_url: str,
) -> None:
    record = _record(_file(content_url))
    for policy in ("default", "strict", "ingest"):
        report = validate_record_report(record, policy=policy)
        assert report.ok, [issue.render() for issue in report.errors]
        assert _flagged(report) == [("warning", "dataset.distributions[0].content_url")]
    report = validate_record_report(record, policy="publisher")
    assert not report.ok
    assert _flagged(report) == [("error", "dataset.distributions[0].content_url")]


def test_a_file_stated_to_be_an_archive_is_flagged_whatever_its_url() -> None:
    record = _record(_file("https://example.org/download?id=7", encoding_format="application/zip"))
    assert _flagged(validate_record_report(record, policy="publisher")) == [
        ("error", "dataset.distributions[0].content_url")
    ]


def test_the_message_says_where_the_archived_copy_goes() -> None:
    report = validate_record_report(_record(_file("https://zenodo.org/records/1/files/data.zip")), policy="strict")
    (issue,) = [issue for issue in report.issues if issue.code == CODE]
    assert "data.zip" in issue.message and "archived_at" in issue.message
    report = validate_record_report(_record(_file("https://doi.org/10.5281/zenodo.1#d/C01.csv")), policy="strict")
    (issue,) = [issue for issue in report.issues if issue.code == CODE]
    assert "points into another download (#d/C01.csv)" in issue.message


def test_an_archived_copy_in_a_zip_is_fine_beside_a_file_url() -> None:
    report = validate_record_report(_record(_file(archived_at=ARCHIVED_AT)), policy="publisher")
    assert report.ok and _flagged(report) == []


@pytest.mark.parametrize("location", ["file:///C:/lab/C01.zip", "C:\\lab\\C01.zip", "data/C01.zip"])
def test_a_local_archive_is_left_to_the_submit_check(location: str) -> None:
    record = _record(_file(location), access_url=location)
    assert _flagged(validate_record_report(record, policy="publisher")) == []


def test_a_dataset_whose_access_url_downloads_an_archive_is_flagged() -> None:
    record = _record(_file(), access_url="https://zenodo.org/records/123/files/data.zip")
    assert _flagged(validate_record_report(record, policy="publisher")) == [("error", "dataset.access_url")]


def test_an_archive_named_by_a_file_and_by_the_access_url_is_reported_once() -> None:
    zipped = "https://zenodo.org/records/123/files/data.zip"
    record = _record(_file(f"{zipped}#C01.bdf.parquet"), access_url=zipped)
    assert _flagged(validate_record_report(record, policy="publisher")) == [
        ("error", "dataset.distributions[0].content_url")
    ]


def test_a_collection_keeps_its_landing_page_but_not_an_archive_as_a_file() -> None:
    """A collection has no file of its own, so its access_url is its landing page; a file it lists is held to the rule."""
    record = _record(access_url="https://zenodo.org/records/123/files/data.zip", additional_type=["DatasetSeries"])
    del record["dataset"]["about"]
    del record["dataset"]["distributions"]
    assert _flagged(validate_record_report(record, policy="publisher")) == []
    record["dataset"]["distributions"] = [_file("https://zenodo.org/records/123/files/data.zip")]
    assert _flagged(validate_record_report(record, policy="publisher")) == [
        ("error", "dataset.distributions[0].content_url")
    ]


def test_the_synthetic_example_shows_archived_copies_and_validates_for_publishing() -> None:
    record = json.loads((EXAMPLES / "dataset/dataset-nns1-gh5p-v5n1-td17.json").read_text(encoding="utf-8"))
    report = validate_record_report(record, source_root=EXAMPLES, policy="publisher")
    assert report.ok, [issue.render() for issue in report.errors]
    distributions = record["dataset"]["distributions"]
    assert all(archive_named_by(d["content_url"]) is None for d in distributions)
    assert all(archive_named_by(d["archived_at"]) == "files.zip" for d in distributions)


# ── Paths BattINFO itself takes ───────────────────────────────────────────────


def _workspace(root: Path, serials: tuple[str, ...]) -> AuthoringWorkspace:
    ws = AuthoringWorkspace(root=root, registry_url=None)
    ws.license("cc-by-4.0")
    spec = battinfo.CellSpec(manufacturer="Example Lab", model="R2032", format="coin", chemistry="li-ion")
    ws.add("cell", spec=spec, serial_numbers=list(serials))
    return ws


def test_a_local_archive_given_as_data_still_saves(tmp_path: Path) -> None:
    (tmp_path / "C01.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    ws = _workspace(tmp_path, ("C01",))
    ws.add("test", type="cycling", cell="C01", data="C01.zip")
    ws.save()  # strict by default
    (record_path,) = (tmp_path / ".battinfo" / "records" / "dataset").glob("*.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert _flagged(validate_record_report(record, policy="strict")) == []


def test_a_zipped_deposit_imported_saves_and_is_refused_only_for_publishing(tmp_path: Path) -> None:
    """The deposit graph of a zipped deposit points each file at the archive, so the import keeps that URL."""
    source = tmp_path / "source"
    for serial in ("C01", "C02"):
        data = source / serial / "cycling.csv"
        data.parent.mkdir(parents=True)
        data.write_text(CSV + f"# {serial}\n", encoding="utf-8")
    ws = _workspace(source, ("C01", "C02"))
    for serial in ("C01", "C02"):
        ws.add("test", type="cycling", cell=serial, data=f"{serial}/cycling.csv")
    ws.save()
    preview = ws.preview_jsonld(creators=[{"name": "Doe, Jane"}], bundle="single")
    published = tmp_path / "published.battinfo.json"
    published.write_text(Path(preview).read_text(encoding="utf-8").replace("RECORD_ID", "123"), encoding="utf-8")

    target = Path(tempfile.mkdtemp(dir=tmp_path))
    imported = AuthoringWorkspace(root=target, registry_url=None)
    imported.import_(str(published))
    imported.save()  # strict by default: a warning, not a refusal
    records = [
        json.loads(p.read_text(encoding="utf-8")) for p in (target / ".battinfo" / "records" / "dataset").glob("*.json")
    ]
    assert len(records) == 2
    for record in records:
        assert _flagged(validate_record_report(record, policy="strict"))
        assert all(severity == "warning" for severity, _ in _flagged(validate_record_report(record, policy="strict")))
        assert all(severity == "error" for severity, _ in _flagged(validate_record_report(record, policy="publisher")))


def test_a_malformed_url_does_not_break_the_rule() -> None:
    report = validate_semantic_report(_record(_file("http://[bad/x.zip")), policy="publisher")
    assert [issue.code for issue in report.issues if issue.code == CODE] == []


class _FakeZenodo:
    """Just enough of the Zenodo client for one deposit, recording what reached it."""

    def __init__(self) -> None:
        self.uploaded: dict[str, bytes] = {}
        self.published = False

    def client(self, *args: object, **kwargs: object) -> _FakeZenodo:
        return self

    def create_empty_deposit(self) -> dict:
        return {"id": 7, "record_id": 7, "metadata": {"prereserve_doi": {"doi": "10.5281/zenodo.7"}}}

    def sync_files(self, deposit_id: int, upload_map: dict, *, keep: object = None) -> dict:
        self.uploaded = {name: Path(path).read_bytes() for path, name in upload_map.items()}
        return {"uploaded": sorted(self.uploaded), "kept": [], "removed": []}

    def list_files(self, deposit_id: int) -> list[dict]:
        return [{"filename": n, "checksum": hashlib.md5(d).hexdigest()} for n, d in self.uploaded.items()]

    def update_metadata(self, deposit_id: int, metadata: dict) -> dict:
        return {}

    def publish_deposit(self, deposit_id: int) -> dict:
        self.published = True
        return {"doi": "10.5281/zenodo.7"}


@pytest.fixture()
def fake_zenodo(monkeypatch: pytest.MonkeyPatch) -> _FakeZenodo:
    fake = _FakeZenodo()
    monkeypatch.setattr(zenodo_module, "ZenodoClient", fake.client)
    monkeypatch.setenv("ZENODO_API_TOKEN", "placeholder")
    monkeypatch.delenv("R2_ENDPOINT", raising=False)

    def not_held(self: Registry, record: object, **kwargs: object) -> None:
        raise urllib.error.HTTPError(str(record), 404, "Not Found", None, io.BytesIO(b'{"detail": "not found"}'))  # type: ignore[arg-type]

    monkeypatch.setattr(Registry, "get", not_held)
    return fake


def _raw_zip_workspace(root: Path) -> AuthoringWorkspace:
    (root / "C01.bdf.csv").write_text(CSV, encoding="utf-8")
    (root / "C01_raw.zip").write_bytes(b"PK\x05\x06" + b"\0" * 19)
    ws = AuthoringWorkspace(root=root, registry_url="https://registry.example")
    ws.license("cc-by-4.0")
    ws.login(api_key="k")
    spec = battinfo.CellSpec(manufacturer="Example Lab", model="R2032", format="coin", chemistry="li-ion")
    ws.add("cell", spec=spec, serial_numbers=["C01"])
    ws.add("test", type="cycling", cell="C01", data="C01.bdf.csv", raw="C01_raw.zip")
    return ws


def test_publishing_refuses_a_data_file_that_is_an_archive_before_anything_is_deposited(
    tmp_path: Path, fake_zenodo: _FakeZenodo
) -> None:
    ws = _raw_zip_workspace(tmp_path)
    with pytest.raises(ValueError, match="Refusing to publish: C01_raw.zip is an archive"):
        ws.publish(zenodo=True, creators=[{"name": "Doe, Jane"}], allow_unchecked_iris=True)
    assert fake_zenodo.uploaded == {} and not fake_zenodo.published


def test_a_zenodo_deposit_of_a_data_file_that_is_an_archive_warns_and_goes_ahead(
    tmp_path: Path, fake_zenodo: _FakeZenodo
) -> None:
    ws = _raw_zip_workspace(tmp_path)
    ws.save()
    with pytest.warns(UserWarning, match="C01_raw.zip is an archive given as a dataset's data or raw file"):
        ws.zenodo(creators=[{"name": "Doe, Jane"}], allow_unchecked_iris=True)
    assert "C01_raw.zip" in fake_zenodo.uploaded


def test_publishing_refuses_a_saved_record_that_gives_a_remote_archive(tmp_path: Path) -> None:
    """An imported record can already point at a remote archive; the refusal comes before the deposit, not after."""
    from battinfo._deposit_files import build_deposit_file_plan

    ws = AuthoringWorkspace(root=tmp_path, registry_url=None)
    ds_dir = ws._ws.source_root / "dataset"
    ds_dir.mkdir(parents=True, exist_ok=True)
    record = _record(_file("https://example.org/archive/data.zip#C01.bdf.parquet"))
    (ds_dir / "aaaa-bbbb-cccc-dddd.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="gives an archive as a file URL"):
        ws._refuse_archive_data_files(build_deposit_file_plan([], root=tmp_path))
    (ds_dir / "aaaa-bbbb-cccc-dddd.json").write_text(json.dumps(_record(_file())), encoding="utf-8")
    ws._refuse_archive_data_files(build_deposit_file_plan([], root=tmp_path))  # a file URL of its own passes
