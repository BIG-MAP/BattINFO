"""Every save returns the validation warnings of the record it writes, and prints them.

A warning never stops a save. ``save_record`` and the ``save_*`` functions give
them under ``warnings``, ``publish()`` in ``PublishResult.warnings``, ``ws.save()``
prints them under the record's line, and the CLI save commands print them in
text output. Bulk paths count them per code instead of printing one line per
record. The tests check codes and counts, never the wording of a message.
"""

from __future__ import annotations

import io
import json
import sys
from collections import Counter
from pathlib import Path

import pytest
from typer.testing import CliRunner

import battinfo
from battinfo import api
from battinfo._publish import PublishResult
from battinfo._record_index import bulk_save_session
from battinfo.cli import app

UNMAPPED = "semantic.controlled_value_unmapped"
UNIT = "semantic.unit_unmapped"
# A chemistry, two electrode bases and a unit that no mapping knows: four warnings.
TYPO_SPEC = dict(
    manufacturer="Example Cells Ltd",
    model="EX-P5",
    format="pouch",
    chemistry="Li-ino",
    positive_electrode_basis="NCM-811",
    negative_electrode_basis="graphit",
    nominal_capacity={"value": 5000, "unit": "mah"},
)
CLEAN_SPEC = dict(
    TYPO_SPEC,
    chemistry="Li-ion",
    positive_electrode_basis="NMC811",
    negative_electrode_basis="graphite",
    nominal_capacity={"value": 5000, "unit": "mAh"},
)
EXPECTED = Counter({UNMAPPED: 3, UNIT: 1})
# The keys a save result had before it carried warnings.
SAVE_KEYS = {"status", "id", "entity_type", "path", "mode", "content_changed", "published"}
EXISTS_KEYS = {"status", "id", "entity_type", "path", "mode", "published"}


def _codes(warnings: list[dict]) -> Counter:
    assert all(set(item) == {"code", "path", "message"} for item in warnings)
    return Counter(item["code"] for item in warnings)


def _spec(**changes: object) -> battinfo.CellSpec:
    return battinfo.CellSpec(**{**TYPO_SPEC, **changes})


def test_publish_returns_the_four_warnings(tmp_path: Path) -> None:
    result = battinfo.publish(_spec(), destination="local", root=tmp_path / "lib")
    assert isinstance(result, PublishResult)
    assert _codes(result.warnings) == EXPECTED
    assert result.canonical_iri  # saved all the same


def test_publish_result_keeps_its_fields_and_adds_warnings() -> None:
    before = {
        "status",
        "destination",
        "resource_type",
        "canonical_id",
        "canonical_iri",
        "page_url",
        "registry_resource_url",
        "source_local_id",
        "workspace_id",
        "publisher_id",
        "source_version",
        "debug_paths",
        "submission_response",
    }
    fields = set(PublishResult.model_fields)
    assert before <= fields
    assert fields - before == {"warnings"}
    assert PublishResult(status="ok", destination="local", resource_type="cell_spec").warnings == []


def test_save_cell_spec_returns_the_four_warnings(tmp_path: Path) -> None:
    result = api.save_cell_spec(_spec(), source_root=tmp_path)
    assert SAVE_KEYS <= set(result)
    assert set(result) - SAVE_KEYS == {"warnings"}
    assert _codes(result["warnings"]) == EXPECTED
    assert Path(result["path"]).is_file()


def test_every_result_of_save_record_carries_warnings(tmp_path: Path) -> None:
    saved = api.save_cell_spec(_spec(), source_root=tmp_path)
    record = json.loads(Path(saved["path"]).read_text(encoding="utf-8"))

    exists = api.save_record(record, source_root=tmp_path, duplicate_policy="return_existing")
    assert exists["status"] == "exists"
    assert set(exists) - EXISTS_KEYS == {"warnings"} and EXISTS_KEYS <= set(exists)
    assert _codes(exists["warnings"]) == EXPECTED

    dry = api.save_record(record, source_root=tmp_path, mode="upsert", dry_run=True)
    assert _codes(dry["warnings"]) == EXPECTED

    unchecked = api.save_record(record, source_root=tmp_path, mode="upsert", validate=False)
    assert unchecked["warnings"] == []


def test_a_clean_spec_saves_with_no_warnings(tmp_path: Path) -> None:
    assert api.save_cell_spec(_spec(**CLEAN_SPEC), source_root=tmp_path)["warnings"] == []


def test_the_stored_record_is_unchanged_by_reporting(tmp_path: Path) -> None:
    with_report = api.save_cell_spec(_spec(), source_root=tmp_path / "a")
    record = json.loads(Path(with_report["path"]).read_text(encoding="utf-8"))
    assert "warnings" not in record and "warnings" not in record["cell_spec"]
    assert record["cell_spec"]["chemistry"] == "Li-ino"


def test_ws_save_prints_the_warnings_under_the_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    ws.add("cell", spec=_spec(), serial_numbers=["EX-0001"])
    capsys.readouterr()  # what ws.add() printed; only the save's output is read below
    summary = ws.save()
    out = capsys.readouterr().out.splitlines()

    assert _codes(summary["cell_specs"][0]["warnings"]) == EXPECTED
    assert summary["cell_instances"][0]["warnings"] == []
    spec_line = next(i for i, line in enumerate(out) if "EX-P5" in line and "[created]" in line)
    below = out[spec_line + 1 : spec_line + 5]
    assert all(line.strip().startswith("warning [") for line in below)
    assert Counter(line.split("[", 1)[1].split("]", 1)[0] for line in below) == EXPECTED
    assert sum(line.strip().startswith("warning [") for line in out) == 4


def test_ws_save_of_a_clean_spec_prints_no_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    ws.add("cell", spec=_spec(**CLEAN_SPEC), serial_numbers=["EX-0001"])
    summary = ws.save()
    out = capsys.readouterr().out
    assert "warning [" not in out
    assert all(item["warnings"] == [] for key in ("cell_specs", "cell_instances") for item in summary[key])


def test_ws_save_counts_warnings_per_code_past_ten_records(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    for i in range(11):
        ws.add("cell", spec=_spec(model=f"EX-{i:02d}"), serial_numbers=[f"EX-{i:02d}-1"])
    capsys.readouterr()  # what ws.add() printed; only the save's output is read below
    summary = ws.save()
    out = capsys.readouterr().out.splitlines()

    assert all(_codes(item["warnings"]) == EXPECTED for item in summary["cell_specs"])
    assert not any(line.strip().startswith("warning [") for line in out)
    code_lines = [line for line in out if line.strip().startswith("[semantic.")]
    assert sorted(line.split("]", 1)[0].strip(" [") for line in code_lines) == [UNMAPPED, UNIT]
    assert "33 warning(s) in 11 record(s)" in next(line for line in code_lines if UNMAPPED in line)


def test_a_thousand_warned_records_print_a_summary_not_a_thousand_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    warnings = [
        {"code": UNMAPPED, "path": "a", "message": "m"},
        {"code": UNIT, "path": "b", "message": "m"},
    ]
    items = [
        {
            "status": "created",
            "id": f"https://w3id.org/battinfo/id/1001/spec/{i:04d}",
            "entity_type": "cell_spec",
            "path": str(tmp_path / f"cell-spec-{i:04d}.json"),
            "mode": "upsert",
            "content_changed": False,
            "published": False,
            "warnings": warnings,
        }
        for i in range(1000)
    ]
    keys = ("cell_specs", "cell_instances", "test_specs", "tests", "datasets")
    monkeypatch.setattr(ws._ws, "save", lambda **_: {**{key: [] for key in keys}, "cell_specs": items})
    ws.save()
    out = capsys.readouterr().out.splitlines()
    assert len(out) < 25
    assert sum("1000 warning(s) in 1000 record(s)" in line for line in out) == 2


def test_a_bulk_session_prints_one_line_per_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with bulk_save_session(tmp_path) as session:
        results = [api.save_cell_spec(_spec(model=f"EX-{i}"), source_root=tmp_path) for i in range(3)]
        assert capsys.readouterr().out == ""
    out = capsys.readouterr().out.splitlines()
    assert all(_codes(result["warnings"]) == EXPECTED for result in results)
    assert len(session.warnings) == 3
    assert out[0].startswith("3 record(s) saved with warnings")
    assert [line.split("]", 1)[0].strip(" [") for line in out[1:]] == [UNMAPPED, UNIT]
    assert "9 warning(s) in 3 record(s)" in out[1]


def test_a_quiet_bulk_session_prints_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with bulk_save_session(tmp_path, report_warnings=False):
        api.save_cell_spec(_spec(), source_root=tmp_path)
    assert capsys.readouterr().out == ""


def _write_records(folder: Path, count: int) -> None:
    """*count* canonical cell-spec records in *folder*, saved first in a scratch folder beside it."""
    folder.mkdir(parents=True)
    for i in range(count):
        saved = api.save_cell_spec(_spec(model=f"EX-{i}"), source_root=folder.parent / "scratch")
        (folder / f"spec-{i}.json").write_bytes(Path(saved["path"]).read_bytes())


def test_save_batch_counts_warnings_per_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_records(tmp_path / "in", 3)
    result = api.save_batch(source_dirs=[tmp_path / "in"], source_root=tmp_path / "records", resolve_references=False)
    assert result["created"] == 3
    by_code = {entry["code"]: entry for entry in result["warnings_by_code"]}
    assert set(by_code) == {UNMAPPED, UNIT}
    assert (by_code[UNMAPPED]["count"], by_code[UNMAPPED]["records"]) == (9, 3)
    assert (by_code[UNIT]["count"], by_code[UNIT]["records"]) == (3, 3)
    assert capsys.readouterr().out == ""


def test_cli_save_batch_prints_one_line_per_code(tmp_path: Path) -> None:
    _write_records(tmp_path / "in", 3)
    args = ["save", "batch", "--source-dir", str(tmp_path / "in"), "--source-root", str(tmp_path / "records")]
    result = CliRunner().invoke(app, [*args, "--no-resolve-references", "--format", "table"])
    assert result.exit_code == 0, result.output
    lines = [line for line in result.output.splitlines() if line.startswith("- [semantic.")]
    assert [line.split("]", 1)[0][3:] for line in lines] == [UNMAPPED, UNIT]


def test_cli_save_cell_spec_prints_the_warnings(tmp_path: Path) -> None:
    draft = tmp_path / "draft.json"
    draft.write_text(json.dumps(TYPO_SPEC), encoding="utf-8")
    args = ["save", "cell-spec", "--input", str(draft), "--source-root", str(tmp_path / "records")]

    table = CliRunner().invoke(app, [*args, "--format", "table"])
    assert table.exit_code == 0, table.output
    lines = [line for line in table.output.splitlines() if line.startswith("- [semantic.")]
    assert Counter(line.split("]", 1)[0][3:] for line in lines) == EXPECTED

    as_json = CliRunner().invoke(app, [*args, "--mode", "upsert", "--format", "json"])
    assert as_json.exit_code == 0, as_json.output
    assert _codes(json.loads(as_json.output)["warnings"]) == EXPECTED


def _publish_cell_spec_cli(tmp_path: Path, *extra: str) -> str:
    draft = tmp_path / "draft.json"
    draft.write_text(json.dumps(TYPO_SPEC), encoding="utf-8")
    args = ["publish", "cell-spec", "--input", str(draft), "--root", str(tmp_path / "lib"), *extra]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    return result.stdout


def test_cli_publish_cell_spec_gives_the_warnings_in_its_json(tmp_path: Path) -> None:
    assert _codes(json.loads(_publish_cell_spec_cli(tmp_path))["warnings"]) == EXPECTED


def test_cli_publish_cell_spec_prints_each_warning_once_as_text(tmp_path: Path) -> None:
    out = _publish_cell_spec_cli(tmp_path, "--format", "text")
    assert sum("[semantic." in line for line in out.splitlines()) == 4


def test_a_legacy_output_encoding_does_not_break_a_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A piped stdout on Windows encodes cp1252, which has no subscript digits.
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    basis = "LiNi\u2080.\u2088Mn\u2080.\u2081Co\u2080.\u2081O\u2082"

    ws = battinfo.workspace(tmp_path / "ws", registry_url=None)
    ws.add("cell", spec=_spec(positive_electrode_basis=basis), serial_numbers=["EX-0001"])
    summary = ws.save()
    assert _codes(summary["cell_specs"][0]["warnings"]) == EXPECTED

    with bulk_save_session(tmp_path / "records"):
        api.save_cell_spec(_spec(positive_electrode_basis=basis), source_root=tmp_path / "records")
    stdout.flush()
    assert "\\u2080" in stdout.buffer.getvalue().decode("cp1252")
