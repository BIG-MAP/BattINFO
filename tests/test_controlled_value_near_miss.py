"""A misspelled controlled value is refused for publishing (semantic.controlled_value_near_miss).

A cell spec's format, chemistry or electrode basis outside the vocabulary is a
warning under every policy (``semantic.controlled_value_unmapped``), since free
text such as ``NMC622 | Graphite`` is a valid value. A value that is a spelling
slip of exactly one label, carries no pairing marker of free text (``|``,
``+``) and is not already read as a label by the JSON-LD export is also an
error under the publisher policy, which ``ws.submit()`` applies. Nothing new is
reported under the other policies, so ``ws.save()`` (strict) is unchanged.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

import battinfo
from battinfo import zenodo as zenodo_module
from battinfo.api._records import _cell_spec_draft_issues
from battinfo.registry import Registry
from battinfo.validate import semantic
from battinfo.validate.record import validate_record
from battinfo.validate.semantic import validate_semantic_report
from battinfo.ws import AuthoringWorkspace, SubmitError

NEAR_MISS = "semantic.controlled_value_near_miss"
UNMAPPED = "semantic.controlled_value_unmapped"
TERM_ROUTE = "https://github.com/BIG-MAP/BattINFO/issues/new/choose"
REFUSED_SENTENCE = "ws.submit() and the publisher policy refuse the value until it is corrected."
OTHER_POLICIES = ("default", "strict", "ingest")

SPEC = dict(
    manufacturer="Example Cells Ltd",
    model="EX-P5X",
    format="pouch",
    chemistry="li-ion",
    positive_electrode_basis="nmc811",
    negative_electrode_basis="graphite",
    nominal_capacity={"value": 5, "unit": "Ah"},
)


def _doc(field: str, value: Any) -> dict[str, Any]:
    body = {
        "cell_format": "pouch",
        "chemistry": "li-ion",
        "positive_electrode_basis": "nmc811",
        "negative_electrode_basis": "graphite",
    }
    body[field] = value
    return {"cell_spec": body}


def _issues(field: str, value: Any, policy: str, code: str) -> list:
    report = validate_semantic_report(_doc(field, value), policy=policy)
    return [issue for issue in report.issues if issue.code == code]


# The matcher resolves each of these to exactly one label: two adjacent letters
# swapped, one letter dropped, or equal once case and separators are ignored.
NEAR_MISSES = [
    ("chemistry", "Li-ino", "li-ion"),
    ("chemistry", "NiMH", "ni-mh"),
    ("negative_electrode_basis", "graphit", "graphite"),
    ("positive_electrode_basis", "NCM811", "nmc811"),
    ("positive_electrode_basis", "NMC-811", "nmc811"),
    ("positive_electrode_basis", "NCMA", "nmca"),
    ("cell_format", "pouhc", "pouch"),
]


@pytest.mark.parametrize(("field", "value", "label"), NEAR_MISSES)
def test_the_matcher_resolves_each_case(field: str, value: str, label: str) -> None:
    mapping_key = "format" if field == "cell_format" else field
    assert semantic._controlled_value_suggestion(mapping_key, value) == label


@pytest.mark.parametrize(("field", "value", "label"), NEAR_MISSES)
def test_a_near_miss_is_an_error_under_the_publisher_policy(field: str, value: str, label: str) -> None:
    [issue] = _issues(field, value, "publisher", NEAR_MISS)
    assert issue.severity == "error"
    assert issue.path == f"cell_spec.{field}"
    assert f"'{label}'" in issue.message
    assert "Publishing refuses it" in issue.message
    assert "request a new term" in issue.message and TERM_ROUTE in issue.message
    authoring = "format" if field == "cell_format" else field
    assert issue.message.startswith(f"{authoring} '{value}'")


@pytest.mark.parametrize("policy", OTHER_POLICIES)
@pytest.mark.parametrize(("field", "value", "label"), NEAR_MISSES)
def test_a_near_miss_adds_nothing_under_the_other_policies(field: str, value: str, label: str, policy: str) -> None:
    report = validate_semantic_report(_doc(field, value), policy=policy)
    assert [issue.code for issue in report.issues if issue.code.startswith("semantic.controlled_value")] == [UNMAPPED]
    assert report.ok


@pytest.mark.parametrize("policy", ("publisher", *OTHER_POLICIES))
@pytest.mark.parametrize(("field", "value", "label"), NEAR_MISSES)
def test_the_unmapped_warning_stays_under_every_policy(field: str, value: str, label: str, policy: str) -> None:
    [issue] = _issues(field, value, policy, UNMAPPED)
    assert issue.severity == "warning"
    assert issue.path == f"cell_spec.{field}"
    assert f"Did you mean '{label}'? {REFUSED_SENTENCE}" in issue.message


def test_the_format_near_miss_names_the_authoring_field() -> None:
    [issue] = _issues("cell_format", "pouhc", "publisher", NEAR_MISS)
    assert issue.message.startswith("format 'pouhc' (cell_spec.cell_format) is not a label")


@pytest.mark.parametrize(
    ("field", "form"),
    [
        ("chemistry", "New battery term"),
        ("cell_format", "New battery term"),
        ("negative_electrode_basis", "New electrochemistry term"),
    ],
)
def test_the_near_miss_names_the_new_term_form_of_its_field(field: str, form: str) -> None:
    value = {"chemistry": "Li-ino", "cell_format": "pouhc", "negative_electrode_basis": "graphit"}[field]
    [issue] = _issues(field, value, "publisher", NEAR_MISS)
    assert f"with the {form} form at {TERM_ROUTE}" in issue.message


@pytest.mark.parametrize(
    ("value", "older", "label"),
    [
        ("li-primry", "li-primary", "li-metal"),
        ("alkalne", "alkaline", "alkaline-zn-mno2"),
    ],
)
def test_a_slip_of_an_older_spelling_names_the_label_it_points_at(value: str, older: str, label: str) -> None:
    [issue] = _issues("chemistry", value, "publisher", NEAR_MISS)
    assert f"'{older}', an older spelling of the label '{label}'" in issue.message
    assert f"corrected to '{label}'" in issue.message
    [warning] = _issues("chemistry", value, "publisher", UNMAPPED)
    assert f"Did you mean '{label}'?" in warning.message


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("chemistry", "NMC622 | Graphite"),
        ("chemistry", "LFP + graphite"),
        ("chemistry", "Zn-ion"),
        ("chemistry", "VeryNewChem"),
        ("negative_electrode_basis", "hard carbon"),
        ("negative_electrode_basis", "Graphite/Si"),
        ("chemistry", "li primary"),
        ("chemistry", "unknown"),
        ("chemistry", "Unknown"),
        ("chemistry", ""),
        ("chemistry", "   "),
        ("chemistry", "Li-ion"),
        ("chemistry", "znmno2"),
        ("negative_electrode_basis", "Graphite"),
        ("cell_format", "pouch"),
    ],
)
def test_no_near_miss_for_free_text_a_read_label_unknown_empty_or_a_label(field: str, value: str) -> None:
    assert _issues(field, value, "publisher", NEAR_MISS) == []


@pytest.mark.parametrize("value", ["NMC622 | Graphite", "Zn-ion", "hard carbon"])
def test_the_unmapped_message_says_nothing_of_a_refusal_without_a_near_miss(value: str) -> None:
    field = "negative_electrode_basis" if value == "hard carbon" else "chemistry"
    [issue] = _issues(field, value, "publisher", UNMAPPED)
    assert REFUSED_SENTENCE not in issue.message


def test_a_pairing_marker_keeps_a_value_free_text_whatever_the_matcher_says(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(semantic, "_controlled_value_suggestion", lambda mapping_key, value: "li-ion")
    assert semantic._controlled_value_near_miss("chemistry", "NMC622 | Graphite") is None
    assert semantic._controlled_value_near_miss("chemistry", "LFP + graphite") is None
    assert semantic._controlled_value_near_miss("chemistry", "Li-ino") == "li-ion"


def test_a_value_the_export_reads_as_a_label_is_no_near_miss_whatever_the_matcher_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(semantic, "_controlled_value_suggestion", lambda mapping_key, value: "hard-carbon")
    assert semantic._controlled_value_near_miss("negative_electrode_basis", "hard carbon") is None


def test_a_policy_object_named_publisher_reports_the_near_miss() -> None:
    from battinfo.validate.core import PUBLISHER_POLICY

    report = validate_semantic_report(_doc("chemistry", "Li-ino"), policy=PUBLISHER_POLICY)
    assert [issue.code for issue in report.issues if issue.code == NEAR_MISS] == [NEAR_MISS]


# ── The record check ws.submit() runs, and the authoring paths ────────────────


def _workspace(root: Path, **changes: Any) -> AuthoringWorkspace:
    ws = AuthoringWorkspace(root=root, registry_url=None)
    ws.license("cc-by-4.0")
    ws.add("cell", spec=battinfo.CellSpec(**dict(SPEC, **changes)), serial_numbers=["EX-0001"])
    return ws


def test_the_publisher_record_check_refuses_a_near_miss_and_strict_does_not(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    ws.save()
    (path,) = (tmp_path / ".battinfo" / "records" / "cell-spec").glob("*.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    assert validate_record(record, policy="publisher").ok
    record["cell_spec"]["chemistry"] = "Li-ino"
    publisher = validate_record(record, policy="publisher")
    assert not publisher.ok
    assert any("Publishing refuses it until it is corrected to 'li-ion'" in error for error in publisher.errors)
    assert validate_record(record, policy="strict").ok


def test_the_draft_check_reports_a_near_miss_under_the_publisher_policy_only() -> None:
    spec = battinfo.CellSpec(**dict(SPEC, chemistry="Li-ino"))
    assert NEAR_MISS not in {issue.code for issue in _cell_spec_draft_issues(spec)}
    issues = _cell_spec_draft_issues(spec, policy="publisher")
    assert [(issue.code, issue.severity) for issue in issues if issue.code == NEAR_MISS] == [(NEAR_MISS, "error")]


def test_a_strict_save_keeps_a_near_miss_as_written(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, chemistry="Li-ino")
    ws.save()
    (path,) = (tmp_path / ".battinfo" / "records" / "cell-spec").glob("*.json")
    assert json.loads(path.read_text(encoding="utf-8"))["cell_spec"]["chemistry"] == "Li-ino"


class _FakeRegistry:
    """Stand-in for api.submit_publication_package that records what reached it."""

    def __init__(self) -> None:
        self.payloads: list[dict] = []

    def __call__(self, payload: dict, **kwargs: Any) -> dict:
        self.payloads.append(copy.deepcopy(payload))
        return {
            "status": "ok",
            "url": "https://registry.example",
            "status_code": 200,
            "response": {"status": "validated", "resources": [{"canonical_iri": "iri-1"}]},
        }


def _holds_none(request: Any, timeout: Any = None) -> Any:
    url = request.full_url if isinstance(request, urllib.request.Request) else str(request)
    raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO(b'{"detail": "Resource not found."}'))  # type: ignore[arg-type]


def _no_network(request: Any, timeout: Any = None) -> Any:
    raise AssertionError(f"no network call was expected, got {request!r}")


CREDS = dict(registry_url="https://registry.example", api_key="k", workspace_id="w", publisher_id="p")


def test_submit_sends_the_same_workspace_with_the_label(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRegistry()
    monkeypatch.setattr("battinfo.api.submit_publication_package", fake)
    monkeypatch.setattr(urllib.request, "urlopen", _holds_none)
    ws = _workspace(tmp_path)
    ws.save()
    ws.submit(**CREDS)
    assert fake.payloads


def test_submit_refuses_a_near_miss_before_any_network_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRegistry()
    monkeypatch.setattr("battinfo.api.submit_publication_package", fake)
    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    ws = _workspace(tmp_path, chemistry="Li-ino")
    ws.save()
    with pytest.raises(SubmitError, match="nothing was sent") as exc_info:
        ws.submit(**CREDS)
    assert fake.payloads == []
    [failed] = exc_info.value.failed
    assert failed["status"] == "invalid"
    assert "corrected to 'li-ion'" in failed["error"]


class _FakeZenodo:
    """Just enough of the Zenodo client for one deposit, recording what reached it."""

    def __init__(self) -> None:
        self.uploaded: dict[str, bytes] = {}
        self.created = False
        self.published = False

    def client(self, *args: object, **kwargs: object) -> _FakeZenodo:
        return self

    def create_empty_deposit(self) -> dict:
        self.created = True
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


def test_publish_with_zenodo_refuses_a_near_miss_before_anything_is_deposited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_zenodo = _FakeZenodo()
    fake_registry = _FakeRegistry()
    monkeypatch.setattr(zenodo_module, "ZenodoClient", fake_zenodo.client)
    monkeypatch.setenv("ZENODO_API_TOKEN", "placeholder")
    monkeypatch.delenv("R2_ENDPOINT", raising=False)
    monkeypatch.setattr("battinfo.api.submit_publication_package", fake_registry)
    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    monkeypatch.setattr(Registry, "get", _no_network)
    ws = AuthoringWorkspace(root=tmp_path, registry_url="https://registry.example")
    ws.license("cc-by-4.0")
    ws.login(api_key="k")
    ws.add("cell", spec=battinfo.CellSpec(**dict(SPEC, chemistry="Li-ino")), serial_numbers=["EX-0001"])
    with pytest.raises(ValueError, match=r"Refusing to publish: .*semantic\.controlled_value_near_miss") as exc_info:
        ws.publish(zenodo=True, creators=[{"name": "Doe, Jane"}])
    assert "Nothing was uploaded, deposited or sent." in str(exc_info.value)
    assert "corrected to 'li-ion'" in str(exc_info.value)
    assert not fake_zenodo.created and not fake_zenodo.published and fake_zenodo.uploaded == {}
    assert fake_registry.payloads == []


def test_the_pre_deposit_check_passes_a_workspace_without_a_near_miss(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, chemistry="NMC622 | Graphite")
    ws.save()
    ws._refuse_near_miss_values()
