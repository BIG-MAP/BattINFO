"""A record is submitted with its own JSON-LD.

The registry serves its own envelope at a record's IRI. So that it can serve
the record's own statements there too, each submission carries
``resource.record_jsonld``: ``record_to_jsonld(record)`` with its default
context, beside ``semantic_payload``. Its ``@id`` is the record's IRI as sent,
also after an ``/id/1001/`` IRI is adopted in the old form. A record that
cannot be exported is refused before anything is sent; the emitter's warnings stop nothing.

The registry is answered in memory; nothing goes on the network.
"""

from __future__ import annotations

import copy
import io
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import warnings
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import battinfo  # noqa: E402
import battinfo.api  # noqa: E402
import battinfo.jsonld  # noqa: E402
from battinfo import api  # noqa: E402
from battinfo.api import build_curated_cell_spec_submission, build_submission_envelope  # noqa: E402
from battinfo.api._staging import _submission_record_jsonld  # noqa: E402
from battinfo.entities import ENTITY_KINDS, EntityKind, cell_spec_uid  # noqa: E402
from battinfo.interop import bpx_file_distribution, from_bpx_parameters  # noqa: E402
from battinfo.jsonld import record_to_jsonld  # noqa: E402
from battinfo.namespace import parse_record_iri, record_iri  # noqa: E402
from battinfo.ws import (  # noqa: E402
    AuthoringWorkspace,
    SubmitError,
    _cell_instance_submission_payload,
    _cell_spec_submission_payload,
    _record_jsonld_error,
    _simple_submission_payload,
)

EXAMPLES = ROOT / "src" / "battinfo" / "data" / "examples"
CELL_SPEC_FILE = ROOT / "examples" / "cell-spec" / "A123__ANR26650M1-B.json"
BPX_FIXTURE = ROOT / "tests" / "fixtures" / "interop" / "bpx-dfn-full.bpx.json"
SOURCE_URL = "https://files.example.org/parameter_sets/x/source.bpx.json"
CONTEXT_URL = "https://w3id.org/battinfo/context/records/v1.json"
REGISTRY = "https://registry.example"
CREDS = {"registry_url": REGISTRY, "api_key": "k", "workspace_id": "w", "publisher_id": "p"}
SPEC_FIELDS = {"manufacturer": "Example Lab", "model": "R2032", "format": "coin", "chemistry": "li-ion"}
SPEC_UID = cell_spec_uid({**SPEC_FIELDS, "size_code": None})
SPEC_OLD = record_iri("spec", SPEC_UID)
SPEC_NEW = record_iri("spec", SPEC_UID, "1001")
ENVELOPE_ARGS = {"wid": "w", "pid": "p", "ver": "v1", "source_local_id": "x", "title": "t"}


def _example(folder: str) -> dict:
    path = sorted((EXAMPLES / folder).glob("*.json"))[0]
    return json.loads(path.read_text(encoding="utf-8"))


def _cell_spec() -> dict:
    return json.loads(CELL_SPEC_FILE.read_text(encoding="utf-8"))


def _parameter_set(**kwargs: Any) -> dict:
    """A file-backed parameter set: the BPX fixture's record with its source file."""
    source = bpx_file_distribution(BPX_FIXTURE, content_url=SOURCE_URL)
    kwargs.setdefault("virtual_cell", True)
    return from_bpx_parameters(BPX_FIXTURE).to_parameter_set(distributions=[source], **kwargs)


def _parameter_set_payload(record: dict) -> dict:
    return _simple_submission_payload(
        record, resource_type="parameter_set", rdf_type="ParameterSet", record_key="parameter_set", **ENVELOPE_ARGS
    )


class _Reply(io.BytesIO):
    def __init__(self, payload: object) -> None:
        super().__init__(json.dumps(payload).encode("utf-8"))

    def __enter__(self) -> _Reply:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def getcode(self) -> int:
        return 200


class FakeRegistry:
    """Holds the records in ``held`` (``"segment/uid"`` -> IRI) and keeps the packages POSTed to it."""

    def __init__(self) -> None:
        self.held: dict[str, str] = {}
        self.lookups: list[str] = []
        self.posted: list[dict] = []
        self.report: dict | None = None

    def __call__(self, request: Any, timeout: float | None = None) -> _Reply:
        url = request.full_url if isinstance(request, urllib.request.Request) else str(request)
        method = request.get_method() if isinstance(request, urllib.request.Request) else "GET"
        assert url.startswith(REGISTRY), f"unexpected request: {method} {url}"
        path = urllib.parse.urlparse(url).path
        if method == "POST" and path == "/publication-packages":
            self.posted.append(json.loads(request.data))
            resource = {"canonical_iri": "iri", **({"record_jsonld_report": self.report} if self.report else {})}
            return _Reply({"status": "validated", "resources": [resource]})
        self.lookups.append(path)
        key = path.removeprefix("/resources/")
        if key in self.held:
            return _Reply({"canonical_iri": self.held[key], "canonical_id": key.rsplit("/", 1)[1]})
        raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO(b'{"detail": "Resource not found."}'))  # type: ignore[arg-type]

    def resources(self, resource_type: str) -> list[dict]:
        return [p["resource"] for p in self.posted if p["resource"]["resource_type"] == resource_type]


@pytest.fixture()
def registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeRegistry:
    fake = FakeRegistry()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(battinfo.api, "urlopen", fake)
    monkeypatch.delenv("BATTINFO_REGISTRY_URL", raising=False)
    monkeypatch.setattr("battinfo.config.USER_CONFIG_PATH", tmp_path / "home" / ".battinfo" / "config.yaml")
    return fake


def _assert_carries_its_export(resource: dict, record_key: str, record_type: str) -> None:
    """The resource's record_jsonld is the export of the record it carries, under that record's IRI."""
    record = resource["semantic_payload"]["battinfo_records"][record_key]
    export = resource["record_jsonld"]
    assert export["@id"] == record[record_key]["id"]
    assert export["@context"] == CONTEXT_URL
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        assert export == record_to_jsonld(record, record_type)
    assert "record_jsonld" not in resource["semantic_payload"]


# ── The envelope ─────────────────────────────────────────────────────────────


def test_a_parameter_set_envelope_carries_its_own_jsonld() -> None:
    record = _parameter_set()
    before = copy.deepcopy(record)

    resource = _parameter_set_payload(record)["resource"]

    _assert_carries_its_export(resource, "parameter_set", "parameter-set")
    assert resource["record_jsonld"]["@id"] == before["parameter_set"]["id"]
    assert resource["semantic_payload"]["battinfo_records"]["parameter_set"] == before
    assert record == before


def test_a_cell_spec_envelope_carries_its_own_jsonld() -> None:
    record = _cell_spec()

    authoring = _cell_spec_submission_payload(record, **ENVELOPE_ARGS)["resource"]
    curated = build_curated_cell_spec_submission(
        CELL_SPEC_FILE, workspace_id="w", publisher_id="p", source_version="v1", source_local_id="x"
    )["resource"]

    for resource in (authoring, curated):
        _assert_carries_its_export(resource, "cell_spec", "cell-spec")
        assert resource["record_jsonld"]["@id"] == record["cell_spec"]["id"]


@pytest.mark.parametrize("kind", ENTITY_KINDS, ids=lambda kind: kind.entity_type)
def test_every_record_kind_is_submitted_with_its_export(kind: EntityKind) -> None:
    record = _example(kind.subdir)
    resource = _simple_submission_payload(
        record, resource_type=kind.record_key, rdf_type="Thing", record_key=kind.record_key, **ENVELOPE_ARGS
    )["resource"]
    _assert_carries_its_export(resource, kind.record_key, kind.subdir)


def test_a_cell_is_submitted_with_its_own_export_beside_its_spec() -> None:
    """A cell's resource type is its entity type, and its envelope embeds the spec too."""
    cell = _example("cell-instance")
    resource = _cell_instance_submission_payload(cell, spec_record=_cell_spec(), **ENVELOPE_ARGS)["resource"]
    assert resource["resource_type"] == "cell"
    assert "cell_spec" in resource["semantic_payload"]["battinfo_records"]
    assert resource["record_jsonld"]["@id"] == cell["cell_instance"]["id"]
    assert resource["record_jsonld"] == record_to_jsonld(cell, "cell-instance")


def test_a_resource_type_that_is_no_record_kind_carries_none() -> None:
    assert _submission_record_jsonld("battery_passport", _cell_spec()) is None


def test_the_emitter_warnings_stop_nothing() -> None:
    record = _cell_spec()  # its cycle_life has only value_text, which the emitter warns about
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        resource = _cell_spec_submission_payload(record, **ENVELOPE_ARGS)["resource"]
    assert resource["record_jsonld"]["@id"] == record["cell_spec"]["id"]


def test_a_record_that_cannot_be_exported_is_refused_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(record: dict, record_type: str, **kwargs: Any) -> dict:
        raise ValueError("json-ld validation failed: no such class")

    monkeypatch.setattr(battinfo.jsonld, "record_to_jsonld", broken)
    record = _cell_spec()
    with pytest.raises(ValueError, match="cannot be exported as JSON-LD") as refused:
        build_submission_envelope(
            resource_type="cell_spec",
            records={"cell_spec": record},
            rdf_type="CellSpec",
            workspace_id="w",
            publisher_id="p",
            source_version="v1",
            source_local_id="x",
            title="t",
            publication_mode="staged-publication",
            source_system="s",
            workflow_name="w",
        )
    assert record["cell_spec"]["id"] in str(refused.value)
    assert "no such class" in str(refused.value)


def test_other_warnings_stay_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    def deprecated(record: dict, record_type: str, **kwargs: Any) -> dict:
        warnings.warn("an old key", DeprecationWarning, stacklevel=2)
        return {"@id": "x"}

    monkeypatch.setattr(battinfo.jsonld, "record_to_jsonld", deprecated)
    with pytest.warns(DeprecationWarning, match="an old key"):
        assert _submission_record_jsonld("cell_spec", _cell_spec()) == {"@id": "x"}


def test_submit_checks_the_records_of_every_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(record: dict, record_type: str, **kwargs: Any) -> dict:
        raise ValueError("broken")

    monkeypatch.setattr(battinfo.jsonld, "record_to_jsonld", broken)
    for kind in ENTITY_KINDS:
        assert "broken" in str(_record_jsonld_error({}, kind.subdir)), kind.entity_type
    assert _record_jsonld_error({}, "no-such-folder") is None


# ── Adoption: the export names the record's IRI as sent ──────────────────────


@pytest.mark.parametrize("kind", ["cell_spec", "parameter_set"])
def test_an_adopted_iri_is_sent_in_the_old_form_in_the_export_too(registry: FakeRegistry, kind: str) -> None:
    if kind == "cell_spec":
        record = _cell_spec()
        record["cell_spec"]["id"] = record_iri("spec", parse_record_iri(record["cell_spec"]["id"]).uid, "1001")  # type: ignore[union-attr]
        payload = _cell_spec_submission_payload(record, **ENVELOPE_ARGS)
        record_type = "cell-spec"
    else:
        record = _parameter_set()
        payload = _parameter_set_payload(record)
        record_type = "parameter-set"
    new = record[kind]["id"]
    parsed = parse_record_iri(new)
    assert parsed is not None and parsed.prefix == "1001"
    old = record_iri(parsed.segment, parsed.uid)
    registry.held[f"{parsed.segment}/{parsed.uid}"] = old
    assert payload["resource"]["record_jsonld"]["@id"] == new

    result = api.submit_publication_package(payload, registry_base_url=REGISTRY, api_key="k")

    assert result["adopted"] == {new: old}
    (posted,) = registry.posted
    resource = posted["resource"]
    assert resource["semantic_payload"]["battinfo_records"][kind][kind]["id"] == old
    _assert_carries_its_export(resource, kind, record_type)
    assert new not in json.dumps(resource["record_jsonld"])
    if kind == "cell_spec":
        assert resource["record_jsonld"]["isDescriptionFor"]["@id"] == f"{old}#described"
    # The export named no IRI the record does not, so nothing more was asked.
    assert registry.lookups == [f"/resources/{parsed.segment}/{parsed.uid}"]


def test_a_curated_cell_spec_is_published_with_its_export(tmp_path: Path, registry: FakeRegistry) -> None:
    record = _cell_spec()
    uid = parse_record_iri(record["cell_spec"]["id"]).uid  # type: ignore[union-attr]
    record["cell_spec"]["id"] = record_iri("spec", uid, "1001")
    source = tmp_path / "a123" / "record.json"
    source.parent.mkdir()
    source.write_text(json.dumps(record), encoding="utf-8")
    registry.held[f"spec/{uid}"] = record_iri("spec", uid)

    result = api.publish_curated_cell_spec(
        source,
        workspace_id="w",
        publisher_id="p",
        source_version="v1",
        registry_base_url=REGISTRY,
        api_key="k",
    )

    assert result["status"] == "ok"
    ((resource,),) = [registry.resources("cell_spec")]
    _assert_carries_its_export(resource, "cell_spec", "cell-spec")
    assert resource["record_jsonld"]["@id"] == record_iri("spec", uid)


# ── ws.submit() ──────────────────────────────────────────────────────────────


def _workspace(root: Path) -> AuthoringWorkspace:
    """A workspace that mints under /id/1001/: a cell spec, a cell, and a parameter file about the spec."""
    ws = AuthoringWorkspace(root=root, registry_url=REGISTRY)
    ws.license("cc-by-4.0")
    ws.add("cell", spec=battinfo.CellSpec(**SPEC_FIELDS), serial_numbers=["C01"])
    ws.add("parameter_set", record=_parameter_set(virtual_cell=False, cell_spec_id=SPEC_NEW))
    ws.save()
    return ws


def test_submit_sends_each_record_with_its_export(tmp_path: Path, registry: FakeRegistry) -> None:
    ws = _workspace(tmp_path)
    registry.held[f"spec/{SPEC_UID}"] = SPEC_OLD

    outcomes = ws.submit(**CREDS)

    assert outcomes and all(outcome["ok"] for outcome in outcomes)
    ((spec,),) = [registry.resources("cell_spec")]
    ((parameters,),) = [registry.resources("parameter_set")]
    _assert_carries_its_export(spec, "cell_spec", "cell-spec")
    _assert_carries_its_export(parameters, "parameter_set", "parameter-set")
    # The spec IRI the registry holds in the old form is the one each export names.
    assert spec["record_jsonld"]["@id"] == SPEC_OLD
    assert parameters["semantic_payload"]["battinfo_records"]["parameter_set"]["parameter_set"]["cell_spec_id"] == (
        SPEC_OLD
    )
    assert SPEC_NEW not in json.dumps(registry.posted)
    ((cell,),) = [registry.resources("cell")]
    assert cell["record_jsonld"]["@id"] == cell["semantic_payload"]["battinfo_records"]["cell"]["cell_instance"]["id"]
    assert SPEC_OLD in json.dumps(cell["record_jsonld"])
    # Each IRI was asked about once: the exports added none to ask about.
    assert len(registry.lookups) == len(set(registry.lookups))


@pytest.mark.parametrize("broken_kind", ["cell-spec", "parameter-set"])
def test_submit_refuses_a_record_it_cannot_export_before_anything_is_sent(
    tmp_path: Path, registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch, broken_kind: str
) -> None:
    ws = _workspace(tmp_path)
    exported = battinfo.jsonld.record_to_jsonld

    def broken_for_one_kind(record: dict, record_type: str, **kwargs: Any) -> dict:
        if record_type == broken_kind:
            raise TypeError("cannot read the record")
        return exported(record, record_type, **kwargs)

    monkeypatch.setattr(battinfo.jsonld, "record_to_jsonld", broken_for_one_kind)

    with pytest.raises(SubmitError) as refused:
        ws.submit(**CREDS)

    (failed,) = refused.value.failed
    assert failed["status"] == "invalid"
    assert f"the {broken_kind} record" in failed["error"]
    assert "cannot be exported as JSON-LD" in failed["error"]
    assert "cannot read the record" in failed["error"]
    if broken_kind == "cell-spec":
        assert failed["iri"] == SPEC_NEW
    else:
        assert failed["iri"].startswith("https://w3id.org/battinfo/id/1001/dataset/")
    assert registry.posted == []
    assert registry.lookups == []


def test_an_export_that_fails_after_the_iri_lookups_fails_that_record_only(
    tmp_path: Path, registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The up-front check passed, and the export of the record as adopted fails: it is reported, not raised."""
    ws = _workspace(tmp_path)
    registry.held[f"spec/{SPEC_UID}"] = SPEC_OLD
    exported = battinfo.jsonld.record_to_jsonld

    def broken_once_adopted(record: dict, record_type: str, **kwargs: Any) -> dict:
        if record_type == "cell-spec" and record["cell_spec"]["id"] == SPEC_OLD:
            raise TypeError("cannot read the record")
        return exported(record, record_type, **kwargs)

    monkeypatch.setattr(battinfo.jsonld, "record_to_jsonld", broken_once_adopted)

    with pytest.raises(SubmitError) as refused:
        ws.submit(**CREDS)

    (failed,) = refused.value.failed
    assert failed["status"] == "invalid"
    assert failed["iri"] == SPEC_OLD
    assert "cannot be exported as JSON-LD" in failed["error"]
    assert registry.resources("cell_spec") == []
    assert [len(registry.resources(kind)) for kind in ("parameter_set", "cell")] == [1, 1]


@pytest.mark.parametrize("late_kind", ["cell-instance", "test-protocol", "test", "dataset"])
def test_a_late_export_failure_of_any_kind_is_reported_and_the_batch_goes_on(
    tmp_path: Path, registry: FakeRegistry, monkeypatch: pytest.MonkeyPatch, late_kind: str
) -> None:
    ws = _workspace(tmp_path)
    (tmp_path / "C01.csv").write_text(
        "Test Time / s,Voltage / V,Current / A\n0,3.0,0.1\n60,3.5,0.1\n", encoding="utf-8"
    )
    ws.add("test", type="capacity_check", cell="C01", data="C01.csv")
    ws.save()
    protocols = tmp_path / ".battinfo" / "records" / "test-protocol"
    protocols.mkdir(parents=True, exist_ok=True)
    (protocols / "p.json").write_text(json.dumps(_example("test-protocol")), encoding="utf-8")
    exported = battinfo.jsonld.record_to_jsonld
    seen: list[str] = []

    def broken_the_second_time(record: dict, record_type: str, **kwargs: Any) -> dict:
        seen.append(record_type)
        if record_type == late_kind and seen.count(late_kind) > 1:
            raise TypeError("cannot read the record")
        return exported(record, record_type, **kwargs)

    monkeypatch.setattr(battinfo.jsonld, "record_to_jsonld", broken_the_second_time)

    later = AuthoringWorkspace(root=tmp_path, registry_url=REGISTRY)  # a new session submits what is on disk
    outcomes = later.submit(**CREDS, allow_partial=True, allow_local_files=True, submit_all=True)

    sent = {"cell-instance": "cell", "test-protocol": "test_spec"}
    (failed,) = [outcome for outcome in outcomes if not outcome["ok"]]
    assert failed["status"] == "invalid" and "cannot be exported as JSON-LD" in failed["error"]
    assert {outcome["jsonld_reason"] for outcome in outcomes} == {None}
    assert registry.resources(sent.get(late_kind, late_kind)) == []
    posted = {p["resource"]["resource_type"] for p in registry.posted}
    everything = {"cell_spec", "cell", "test_spec", "test", "dataset", "parameter_set"}
    assert posted == everything - {sent.get(late_kind, late_kind)}


def test_the_outcome_says_why_the_registry_serves_no_export(
    tmp_path: Path, registry: FakeRegistry, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    registry.report = {"reason": "record_jsonld is 300000 bytes, more than the limit"}
    outcomes = ws.submit(**CREDS)
    assert {outcome["jsonld_reason"] for outcome in outcomes} == {"record_jsonld is 300000 bytes, more than the limit"}
    shown = capsys.readouterr().out
    assert shown.count("does not serve this record's own JSON-LD") == len(outcomes)
    assert "300000" not in shown  # no registry text in the log


def test_an_export_the_registry_serves_gives_no_reason(
    tmp_path: Path, registry: FakeRegistry, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = _workspace(tmp_path)
    registry.report = {"reason": None, "unmapped_keys": []}
    assert {outcome["jsonld_reason"] for outcome in ws.submit(**CREDS)} == {None}
    assert "does not serve" not in capsys.readouterr().out
