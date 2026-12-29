"""A misspelled controlled value is refused by registry submissions (semantic.controlled_value_near_miss).

A cell spec's format, chemistry or electrode basis outside the vocabulary is a
warning under every policy (``semantic.controlled_value_unmapped``), since free
text such as ``NMC622 | Graphite`` is a valid value. A value that is a spelling
slip of exactly one label, carries no pairing marker of free text (``|``,
``+``) and is not already read as a label by the JSON-LD export is also an
error under the publisher policy, which ``ws.submit()`` applies. Nothing new is
reported under the other policies, so ``ws.save()`` (strict) is unchanged.

``ws.publish(zenodo=True)`` refuses a near miss before anything is deposited,
``ws.zenodo()`` deposits one with a warning, and ``battinfo.publish()`` to a
registry and the curated cell-spec submission refuse one before anything is
sent.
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
import yaml
from typer.testing import CliRunner

import battinfo
import battinfo._publish as publish_module
import battinfo.api._registry as registry_api
from battinfo import zenodo as zenodo_module
from battinfo.api import build_curated_cell_spec_submission, publish_curated_cell_spec
from battinfo.api._records import _cell_spec_draft_issues
from battinfo.cli import app
from battinfo.registry import Registry
from battinfo.validate import semantic
from battinfo.validate.record import validate_record
from battinfo.validate.semantic import validate_semantic_report
from battinfo.ws import AuthoringWorkspace, SubmitError

ROOT = Path(__file__).resolve().parents[1]
NEAR_MISS = "semantic.controlled_value_near_miss"
UNMAPPED = "semantic.controlled_value_unmapped"
TERM_ROUTE = "https://github.com/BIG-MAP/BattINFO/issues/new/choose"
REFUSED_SENTENCE = "ws.submit() and the publisher policy refuse the value until it is corrected."
SUBMISSION_REFUSES = "A registry submission (ws.submit()) refuses it"
OTHER_POLICIES = ("default", "strict", "ingest")
CREATORS = [{"name": "Doe, Jane"}]
CSV = "test_time_second,voltage_volt,current_ampere\n0,3.0,0\n60,3.5,0.001\n"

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
    ("chemistry", "li-mtal", "li-metal"),
    ("negative_electrode_basis", "graphit", "graphite"),
    ("negative_electrode_basis", "Lihtium", "lithium"),
    ("positive_electrode_basis", "NMC-811", "nmc811"),
    ("positive_electrode_basis", "LFMP", "lmfp"),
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
    assert f"{SUBMISSION_REFUSES} until it is corrected to '{label}'" in issue.message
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


def test_the_near_miss_message_quotes_the_value_without_its_surrounding_spaces() -> None:
    [issue] = _issues("chemistry", "  Li-ino ", "publisher", NEAR_MISS)
    assert issue.message.startswith("chemistry 'Li-ino' is not a label")
    assert "If 'Li-ino' is meant as written" in issue.message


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


def test_the_new_term_forms_are_the_contact_links_of_the_issue_chooser() -> None:
    config = yaml.safe_load((ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8"))
    links = {link["name"]: link["url"] for link in config.get("contact_links") or []}
    expected = {
        "New battery term": "https://github.com/emmo-repo/domain-battery/issues/new?template=request-new-term.md",
        "New electrochemistry term": (
            "https://github.com/emmo-repo/domain-electrochemistry/issues/new?template=request-new-term.md"
        ),
    }
    assert set(semantic._NEW_TERM_FORM.values()) == set(expected)
    assert set(semantic._NEW_TERM_FORM) == {
        "format",
        "chemistry",
        "positive_electrode_basis",
        "negative_electrode_basis",
    }
    for name, url in expected.items():
        assert links.get(name) == url, links
    assert semantic._NEW_TERM_ROUTE == TERM_ROUTE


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
    ("field", "value", "synonym", "label"),
    [
        ("positive_electrode_basis", "NCM-811", "ncm811", "nmc811"),
        ("chemistry", "SodiumIon", "sodium-ion", "na-ion"),
    ],
)
def test_a_separator_variant_of_a_synonym_names_the_synonym_and_its_label(
    field: str, value: str, synonym: str, label: str
) -> None:
    [issue] = _issues(field, value, "publisher", NEAR_MISS)
    assert f"'{synonym}', a synonym of the label '{label}'" in issue.message
    assert f"corrected to '{label}'" in issue.message


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("positive_electrode_basis", "NCM532"),
        ("chemistry", "lithium-iron"),
        ("positive_electrode_basis", "NCM811"),
        ("chemistry", "NiMH"),
    ],
)
def test_a_synonym_or_another_grade_is_no_near_miss(field: str, value: str) -> None:
    assert _issues(field, value, "publisher", NEAR_MISS) == []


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


def test_a_slip_of_two_labels_is_no_near_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    """'graphit' drops a letter of 'graphite'; with 'graphiti' in the vocabulary too, two labels fit."""
    assert [issue.code for issue in _issues("negative_electrode_basis", "graphit", "publisher", NEAR_MISS)] == [
        NEAR_MISS
    ]
    vocabulary = {key: set(labels) for key, labels in semantic._controlled_value_map().items()}
    vocabulary["negative_electrode_basis"].add("graphiti")
    monkeypatch.setattr(semantic, "_controlled_value_map", lambda: vocabulary)
    assert semantic._controlled_value_slips("negative_electrode_basis", "graphit") == {"graphite", "graphiti"}
    assert semantic._controlled_value_suggestion("negative_electrode_basis", "graphit") is None
    assert _issues("negative_electrode_basis", "graphit", "publisher", NEAR_MISS) == []
    [warning] = _issues("negative_electrode_basis", "graphit", "publisher", UNMAPPED)
    assert "Did you mean" not in warning.message and REFUSED_SENTENCE not in warning.message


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


def _saved_spec(root: Path) -> tuple[Path, dict[str, Any]]:
    (path,) = (root / ".battinfo" / "records" / "cell-spec").glob("*.json")
    return path, json.loads(path.read_text(encoding="utf-8"))


def test_the_publisher_record_check_refuses_a_near_miss_and_strict_does_not(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    ws.save()
    _, record = _saved_spec(tmp_path)
    assert validate_record(record, policy="publisher").ok
    record["cell_spec"]["chemistry"] = "Li-ino"
    publisher = validate_record(record, policy="publisher")
    assert not publisher.ok
    assert any(f"{SUBMISSION_REFUSES} until it is corrected to 'li-ion'" in error for error in publisher.errors)
    assert validate_record(record, policy="strict").ok


def test_a_format_slip_is_a_schema_error_under_every_policy_and_a_near_miss_under_publisher(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    ws.save()
    _, record = _saved_spec(tmp_path)
    record["cell_spec"]["cell_format"] = "pouhc"
    for policy in ("publisher", *OTHER_POLICIES):
        errors = {issue.code for issue in validate_record(record, policy=policy).issues if issue.severity == "error"}
        assert errors == ({"schema.enum", NEAR_MISS} if policy == "publisher" else {"schema.enum"}), policy


def test_the_draft_check_reports_a_near_miss_under_the_publisher_policy_only() -> None:
    spec = battinfo.CellSpec(**dict(SPEC, chemistry="Li-ino"))
    assert NEAR_MISS not in {issue.code for issue in _cell_spec_draft_issues(spec)}
    issues = _cell_spec_draft_issues(spec, policy="publisher")
    assert [(issue.code, issue.severity) for issue in issues if issue.code == NEAR_MISS] == [(NEAR_MISS, "error")]


def test_a_strict_save_keeps_a_near_miss_as_written(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, chemistry="Li-ino")
    ws.save()
    assert _saved_spec(tmp_path)[1]["cell_spec"]["chemistry"] == "Li-ino"


# ── ws.submit() and ws.publish() ──────────────────────────────────────────────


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

    def resource_types(self) -> list[str]:
        return [payload["resource"]["resource_type"] for payload in self.payloads]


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

    def reached(self) -> bool:
        return self.created or self.published or bool(self.uploaded)


class _Env:
    """The faked registry, Zenodo and registry lookups of one test, recording what reached each."""

    def __init__(self) -> None:
        self.registry = _FakeRegistry()
        self.zenodo = _FakeZenodo()
        self.lookups: list[str] = []

    def not_held(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        url = request.full_url if isinstance(request, urllib.request.Request) else str(request)
        self.lookups.append(url)
        raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO(b'{"detail": "Resource not found."}'))  # type: ignore[arg-type]

    def nothing_reached(self) -> bool:
        return not self.zenodo.reached() and not self.registry.payloads and not self.lookups


@pytest.fixture()
def env(monkeypatch: pytest.MonkeyPatch) -> _Env:
    faked = _Env()
    monkeypatch.setattr(zenodo_module, "ZenodoClient", faked.zenodo.client)
    monkeypatch.setenv("ZENODO_API_TOKEN", "placeholder")
    monkeypatch.delenv("R2_ENDPOINT", raising=False)
    monkeypatch.setattr("battinfo.api.submit_publication_package", faked.registry)
    monkeypatch.setattr(urllib.request, "urlopen", faked.not_held)
    monkeypatch.setattr(Registry, "get", lambda self, record, **kwargs: faked.not_held(str(record)))
    return faked


def _deposit_ws(root: Path, chemistry: str, env: _Env) -> tuple[AuthoringWorkspace, battinfo.CellSpec]:
    """A workspace a deposit takes: a cell spec, a cell, and a test with a data file.

    The lookup ``ws.login()`` makes is forgotten, so *env* records only what the call under test reaches.
    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "C01.bdf.csv").write_text(CSV, encoding="utf-8")
    ws = AuthoringWorkspace(root=root, registry_url="https://registry.example")
    ws.license("cc-by-4.0")
    ws.login(api_key="k")
    spec = battinfo.CellSpec(**dict(SPEC, chemistry=chemistry))
    ws.add("cell", spec=spec, serial_numbers=["C01"])
    ws.add("test", type="cycling", cell="C01", data="C01.bdf.csv")
    env.lookups.clear()
    return ws, spec


def _spec_files(root: Path) -> list[str]:
    folder = root / ".battinfo" / "records" / "cell-spec"
    return sorted(p.name for p in folder.glob("*.json")) if folder.is_dir() else []


def _deposited_chemistries(env: _Env) -> set[str]:
    graph = json.loads(env.zenodo.uploaded["battinfo.json"].decode("utf-8"))
    text = json.dumps(graph)
    return {chemistry for chemistry in ("li-ion", "Li-ino") if f'"{chemistry}"' in text}


CREDS = dict(registry_url="https://registry.example", api_key="k", workspace_id="w", publisher_id="p")


def test_submit_sends_the_same_workspace_with_the_label(tmp_path: Path, env: _Env) -> None:
    ws = _workspace(tmp_path)
    ws.save()
    ws.submit(**CREDS)
    assert "cell_spec" in env.registry.resource_types()


def test_submit_refuses_a_near_miss_before_any_network_call(tmp_path: Path, env: _Env) -> None:
    ws = _workspace(tmp_path, chemistry="Li-ino")
    ws.save()
    with pytest.raises(SubmitError, match="nothing was sent") as exc_info:
        ws.submit(**CREDS)
    assert env.nothing_reached()
    [failed] = exc_info.value.failed
    assert failed["status"] == "invalid"
    assert "corrected to 'li-ion'" in failed["error"]


def test_submit_with_allow_partial_sends_the_other_records_but_not_the_near_miss(tmp_path: Path, env: _Env) -> None:
    ws = _workspace(tmp_path, chemistry="Li-ino")
    ws.save()
    outcomes = ws.submit(allow_partial=True, **CREDS)
    assert "cell_spec" not in env.registry.resource_types()
    assert [outcome["status"] for outcome in outcomes if not outcome["ok"]] == ["invalid"]


def test_submit_only_the_cell_spec_refuses_it_and_only_the_cell_leaves_it_unsent(tmp_path: Path, env: _Env) -> None:
    ws = _workspace(tmp_path, chemistry="Li-ino")
    ws.save()
    with pytest.raises(SubmitError):
        ws.submit(only="cell-spec", **CREDS)
    assert env.registry.payloads == []
    ws.submit(only="cell-instance", **CREDS)
    assert env.registry.resource_types() == ["cell"]


def test_publish_with_zenodo_deposits_and_submits_the_label(tmp_path: Path, env: _Env) -> None:
    ws, _ = _deposit_ws(tmp_path, "li-ion", env)
    ws.publish(zenodo=True, creators=CREATORS)
    assert env.zenodo.published
    assert _deposited_chemistries(env) == {"li-ion"}
    assert "cell_spec" in env.registry.resource_types()


def test_publish_with_zenodo_refuses_a_near_miss_before_anything_is_saved_or_deposited(
    tmp_path: Path, env: _Env
) -> None:
    ws, _ = _deposit_ws(tmp_path, "Li-ino", env)
    with pytest.raises(ValueError, match=r"Refusing to publish: .*semantic\.controlled_value_near_miss") as exc_info:
        ws.publish(zenodo=True, creators=CREATORS)
    message = str(exc_info.value)
    assert "This call saved, uploaded, deposited and sent nothing." in message
    assert "corrected to 'li-ion'" in message
    assert env.nothing_reached()
    assert _spec_files(tmp_path) == []


@pytest.mark.parametrize("options", [{"allow_partial": True}, {"only": "cell-instance"}])
def test_publish_with_zenodo_refuses_a_near_miss_whatever_the_submit_options(
    tmp_path: Path, env: _Env, options: dict[str, Any]
) -> None:
    ws, _ = _deposit_ws(tmp_path, "Li-ino", env)
    with pytest.raises(ValueError, match=r"semantic\.controlled_value_near_miss"):
        ws.publish(zenodo=True, creators=CREATORS, **options)
    assert env.nothing_reached()
    assert _spec_files(tmp_path) == []


def test_a_refused_publish_corrected_on_the_spec_publishes_in_the_same_session(tmp_path: Path, env: _Env) -> None:
    ws, spec = _deposit_ws(tmp_path, "Li-ino", env)
    with pytest.raises(ValueError, match=r"semantic\.controlled_value_near_miss"):
        ws.publish(zenodo=True, creators=CREATORS)
    spec.chemistry = "li-ion"
    ws.publish(zenodo=True, creators=CREATORS)
    assert env.zenodo.published
    assert _deposited_chemistries(env) == {"li-ion"}
    assert len(_spec_files(tmp_path)) == 1


def test_a_refused_publish_corrected_in_the_script_publishes_on_the_next_run(tmp_path: Path, env: _Env) -> None:
    ws, _ = _deposit_ws(tmp_path, "Li-ino", env)
    with pytest.raises(ValueError, match=r"semantic\.controlled_value_near_miss"):
        ws.publish(zenodo=True, creators=CREATORS)
    ws, _ = _deposit_ws(tmp_path, "li-ion", env)
    ws.publish(zenodo=True, creators=CREATORS)
    assert env.zenodo.published
    assert _deposited_chemistries(env) == {"li-ion"}
    assert len(_spec_files(tmp_path)) == 1


def test_publish_names_a_near_miss_an_earlier_save_left_and_publishes_once_it_is_corrected(
    tmp_path: Path, env: _Env
) -> None:
    earlier, _ = _deposit_ws(tmp_path, "Li-ino", env)
    earlier.save()  # strict: saved with the warning
    [stale] = _spec_files(tmp_path)
    ws, _ = _deposit_ws(tmp_path, "li-ion", env)
    with pytest.raises(ValueError, match="Refusing to publish") as exc_info:
        ws.publish(zenodo=True, creators=CREATORS)
    message = str(exc_info.value)
    assert f".battinfo/records/cell-spec/{stale}: chemistry 'Li-ino'" in message
    assert "the deposit would carry" in message
    assert "An earlier save left these" in message and "Correct the value in each file." in message
    assert "would leave the cells, tests and datasets saved with it in the deposit" in message
    assert "ws.submit() would refuse" not in message
    assert env.nothing_reached()

    stale_path = tmp_path / ".battinfo" / "records" / "cell-spec" / stale
    record = json.loads(stale_path.read_text(encoding="utf-8"))
    record["cell_spec"]["chemistry"] = "li-ion"  # corrected in the file, as the message says
    stale_path.write_text(json.dumps(record), encoding="utf-8")
    ws, _ = _deposit_ws(tmp_path, "li-ion", env)
    ws.publish(zenodo=True, creators=CREATORS)
    assert env.zenodo.published
    assert _deposited_chemistries(env) == {"li-ion"}


def test_the_deposit_check_says_submit_refuses_a_near_miss_this_session_saved(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    ws.save()
    path, record = _saved_spec(tmp_path)
    record["cell_spec"]["chemistry"] = "Li-ino"  # edited by hand after the save
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="This session saved these, and ws.submit\\(\\) would refuse them"):
        ws._refuse_near_miss_values()


def test_the_deposit_check_passes_a_workspace_without_a_near_miss(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, chemistry="NMC622 | Graphite")
    ws.save()
    ws._refuse_near_miss_values()
    ws._refuse_session_near_misses()


@pytest.mark.parametrize("publish", [False, True])
def test_a_zenodo_deposit_of_a_near_miss_warns_and_goes_ahead(tmp_path: Path, env: _Env, publish: bool) -> None:
    ws, _ = _deposit_ws(tmp_path, "Li-ino", env)
    ws.save()
    with pytest.warns(UserWarning, match=r"semantic\.controlled_value_near_miss") as caught:
        ws.zenodo(publish=publish, creators=CREATORS)
    [warning] = [w for w in caught if NEAR_MISS in str(w.message)]
    assert "chemistry 'Li-ino'" in str(warning.message) and "'li-ion'" in str(warning.message)
    assert "ws.submit() will refuse the cell specs until they are corrected" in str(warning.message)
    assert env.zenodo.created and env.zenodo.published is publish
    assert _deposited_chemistries(env) == {"Li-ino"}


def test_a_zenodo_deposit_of_the_label_does_not_warn(
    tmp_path: Path, env: _Env, recwarn: pytest.WarningsRecorder
) -> None:
    ws, _ = _deposit_ws(tmp_path, "li-ion", env)
    ws.save()
    ws.zenodo(creators=CREATORS)
    assert not [w for w in recwarn if NEAR_MISS in str(w.message)]


# ── battinfo.publish() and the curated cell-spec submission ───────────────────

REGISTRY = dict(registry_base_url="https://registry.example", api_key="k", workspace_id="w", publisher_id="p")


@pytest.fixture()
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    payloads: list[dict] = []

    def fake_submit(payload: dict, **kwargs: Any) -> dict:
        payloads.append(copy.deepcopy(payload))
        local_id = payload["resource"]["source_local_id"]
        return {
            "status": "ok",
            "url": kwargs.get("registry_base_url"),
            "status_code": 200,
            "response": {"canonical_id_map": {local_id: "x"}, "canonical_iri_map": {local_id: "iri-1"}},
        }

    monkeypatch.setattr(publish_module, "submit_publication_package", fake_submit)
    monkeypatch.setattr(registry_api, "submit_publication_package", fake_submit)
    return payloads


@pytest.mark.parametrize("policy", ["strict", "default", "publisher"])
def test_publish_to_the_registry_refuses_a_near_miss_before_the_iri_is_minted(
    tmp_path: Path, sent: list[dict], policy: str
) -> None:
    spec = battinfo.CellSpec(**dict(SPEC, chemistry="Li-ino"))
    root = tmp_path / "publish"
    with pytest.raises(ValueError, match=r"Refusing to publish: .*semantic\.controlled_value_near_miss") as exc_info:
        battinfo.publish(spec, destination="registry", root=root, validation_policy=policy, **REGISTRY)
    assert "Nothing was saved or sent." in str(exc_info.value)
    assert "corrected to 'li-ion'" in str(exc_info.value)
    assert sent == [] and spec.id is None and not root.exists()


def test_publish_to_the_registry_sends_the_label(tmp_path: Path, sent: list[dict]) -> None:
    result = battinfo.publish(battinfo.CellSpec(**SPEC), destination="registry", root=tmp_path / "publish", **REGISTRY)
    assert result.status == "ok" and len(sent) == 1


def test_a_local_publish_keeps_a_near_miss_under_the_strict_policy(tmp_path: Path, sent: list[dict]) -> None:
    result = battinfo.publish(battinfo.CellSpec(**dict(SPEC, chemistry="Li-ino")), root=tmp_path / "publish")
    assert result.status == "ok" and sent == []
    assert UNMAPPED in {warning["code"] for warning in result.warnings}


def _curated_record(tmp_path: Path, chemistry: str) -> Path:
    ws = _workspace(tmp_path / "ws", chemistry=chemistry)
    ws.save()
    path, record = _saved_spec(tmp_path / "ws")
    target = tmp_path / "curated" / "example-cells-ex-p5x" / "record.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(record), encoding="utf-8")
    return target


CURATED = dict(workspace_id="w", publisher_id="p", source_version="2026-01-01")


@pytest.mark.parametrize("policy", ["default", "strict"])
def test_the_curated_submission_refuses_a_near_miss_whatever_the_policy(tmp_path: Path, policy: str) -> None:
    record = _curated_record(tmp_path, "Li-ino")
    with pytest.raises(
        ValueError, match=r"curated cell-spec submission refused \(semantic\.controlled_value_near_miss\)"
    ):
        build_curated_cell_spec_submission(record, validation_policy=policy, **CURATED)
    clean = _curated_record(tmp_path / "clean", "li-ion")
    assert build_curated_cell_spec_submission(clean, validation_policy=policy, **CURATED)["resource"]


def test_publish_curated_cell_spec_refuses_a_near_miss_before_sending(tmp_path: Path, sent: list[dict]) -> None:
    record = _curated_record(tmp_path, "Li-ino")
    with pytest.raises(ValueError, match=r"semantic\.controlled_value_near_miss"):
        publish_curated_cell_spec(record, registry_base_url="https://registry.example", api_key="k", **CURATED)
    assert sent == []


@pytest.mark.parametrize("command", ["publish-curated-cell-spec", "build-curated-cell-spec-submission"])
def test_the_curated_cli_commands_refuse_a_near_miss(tmp_path: Path, sent: list[dict], command: str) -> None:
    record = _curated_record(tmp_path, "Li-ino")
    args = ["editorial", command, "--input", str(record), "--workspace-id", "w", "--publisher-id", "p"]
    args += ["--source-version", "2026-01-01"]
    if command == "publish-curated-cell-spec":
        args += ["--registry-url", "https://registry.example", "--api-key", "k"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1, result.output
    assert NEAR_MISS in result.output
    assert sent == []
