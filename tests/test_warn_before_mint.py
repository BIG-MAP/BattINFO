"""A cell spec's controlled values and units are checked when it is authored.

``ws.add("cell", spec=...)``, ``ws.load()`` of a cell-spec draft and
``battinfo.publish()`` print the findings of the controlled-value and unit
checks before the spec is saved, with a line on how to correct a value.
Nothing is refused, and ``CellSpec(...)`` runs none of these checks. The tests
check codes and counts, never the wording of a finding's message.
"""

from __future__ import annotations

import copy
import io
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

import battinfo
from battinfo.api._records import _cell_spec_draft_issues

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
HEADER = "checked before it is saved:"


def _printed_codes(out: str, severity: str = "warning") -> Counter:
    lines = [line.strip() for line in out.splitlines() if line.strip().startswith(f"{severity} [")]
    return Counter(line.split("[", 1)[1].split("]", 1)[0] for line in lines)


def test_the_draft_check_reads_a_spec_without_minting() -> None:
    spec = battinfo.CellSpec(**TYPO_SPEC)
    issues = _cell_spec_draft_issues(spec)
    assert Counter(issue.code for issue in issues) == EXPECTED
    assert {issue.severity for issue in issues} == {"warning"}
    assert spec.id is None


def test_the_draft_check_finds_nothing_in_a_clean_spec() -> None:
    assert _cell_spec_draft_issues(battinfo.CellSpec(**CLEAN_SPEC)) == []


def test_the_draft_check_skips_a_spec_that_cannot_be_serialized_yet() -> None:
    spec = battinfo.CellSpec(**TYPO_SPEC)
    spec.name = None  # to_record() refuses a spec without a name
    assert _cell_spec_draft_issues(spec) == []


def test_a_failing_check_warns_and_authoring_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import battinfo.validate.semantic as semantic

    def broken(*args: object, **kwargs: object) -> None:
        raise KeyError("mapping table")

    monkeypatch.setattr(semantic, "validate_semantic_report", broken)
    ws = battinfo.workspace(tmp_path, registry_url=None)
    with pytest.warns(UserWarning, match="did not run"):
        cells = ws.add("cell", spec=battinfo.CellSpec(**TYPO_SPEC), serial_numbers=["EX-0001"])
    assert len(cells) == 1


def test_constructing_a_spec_prints_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    battinfo.CellSpec(**TYPO_SPEC)
    assert capsys.readouterr().out == ""


def test_ws_add_prints_the_warnings_before_anything_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = battinfo.CellSpec(**TYPO_SPEC)
    ws.add("cell", spec=spec, serial_numbers=["EX-0001"])
    out = capsys.readouterr().out
    assert _printed_codes(out) == EXPECTED
    assert HEADER in out
    assert "set it on this spec before ws.save()" in out
    assert "Nothing is refused yet" not in out  # every finding is a warning
    assert spec.id is None
    assert not list(tmp_path.rglob("cell-spec-*.json"))


def test_setting_the_value_on_the_spec_corrects_it_without_a_second_spec(tmp_path: Path) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = battinfo.CellSpec(**copy.deepcopy(TYPO_SPEC))  # the quantity below is changed in place
    ws.add("cell", spec=spec, serial_numbers=["EX-0001"])
    spec.chemistry = "Li-ion"
    spec.positive_electrode_basis = "NMC811"
    spec.negative_electrode_basis = "graphite"
    spec.properties["nominal_capacity"]["unit"] = "mAh"
    summary = ws.save()
    assert len(summary["cell_specs"]) == 1 and len(summary["cell_instances"]) == 1
    assert summary["cell_specs"][0]["warnings"] == []


def test_ws_add_of_the_same_spec_again_prints_nothing_new(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = battinfo.CellSpec(**TYPO_SPEC)
    ws.add("cell", spec=spec, serial_numbers=["EX-0001"])
    capsys.readouterr()
    ws.add("cell", spec=spec, serial_numbers=["EX-0002"])
    ws.add("cell", spec=battinfo.CellSpec(**TYPO_SPEC), serial_numbers=["EX-0003"])  # an equal spec, re-run
    assert _printed_codes(capsys.readouterr().out) == Counter()


def test_ws_add_of_a_clean_spec_prints_no_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    ws.add("cell", spec=battinfo.CellSpec(**CLEAN_SPEC), serial_numbers=["EX-0001"])
    out = capsys.readouterr().out
    assert "warning [" not in out and HEADER not in out


def test_ws_add_refuses_nothing_when_a_unit_has_the_wrong_dimension(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = battinfo.CellSpec(**dict(CLEAN_SPEC, nominal_capacity={"value": 5, "unit": "V"}))
    cells = ws.add("cell", spec=spec, serial_numbers=["EX-0001"])
    assert len(cells) == 1
    # The strict save refuses this unit, so the authoring check prints it as an error and says so.
    out = capsys.readouterr().out
    assert _printed_codes(out, "error") == Counter({"semantic.unit_mismatch": 1})
    assert "Nothing is refused yet. The save refuses an error under the strict policy." in out


def test_ws_load_of_a_draft_prints_the_warnings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    draft = tmp_path / "ex-p5.cell-spec.json"
    draft.write_text(json.dumps(TYPO_SPEC), encoding="utf-8")
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = ws.load(draft.name)
    out = capsys.readouterr().out
    assert _printed_codes(out) == EXPECTED
    assert "set it on this spec before ws.save()" in out
    assert spec.id is None

    ws.load(draft.name)  # a notebook cell run again
    assert _printed_codes(capsys.readouterr().out) == Counter()


def test_a_pinned_draft_is_checked_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    draft = tmp_path / "ex-p5.cell-spec.json"
    pinned = "https://w3id.org/battinfo/id/1001/spec/7d9k-2m4p-8t3x-6nq5"
    draft.write_text(json.dumps(dict(TYPO_SPEC, id=pinned)), encoding="utf-8")
    spec = battinfo.workspace(tmp_path, registry_url=None).load(draft.name)
    out = capsys.readouterr().out
    assert spec.id == pinned
    assert _printed_codes(out) == EXPECTED and HEADER in out


def test_ws_load_of_a_clean_draft_prints_no_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    draft = tmp_path / "ex-p5.cell-spec.json"
    draft.write_text(json.dumps(CLEAN_SPEC), encoding="utf-8")
    battinfo.workspace(tmp_path, registry_url=None).load(draft.name)
    assert "warning [" not in capsys.readouterr().out


def test_publish_prints_the_warnings_before_it_mints(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import battinfo._publish as publish_module

    printed_before_mint: list[str] = []
    mint = publish_module._record_from_cell_spec

    def watch(*args: object, **kwargs: object) -> dict:
        printed_before_mint.append(capsys.readouterr().out)
        return mint(*args, **kwargs)

    monkeypatch.setattr(publish_module, "_record_from_cell_spec", watch)
    result = battinfo.publish(battinfo.CellSpec(**TYPO_SPEC), destination="local", root=tmp_path / "lib")
    assert printed_before_mint and _printed_codes(printed_before_mint[0]) == EXPECTED
    assert "publish again with force=True" in printed_before_mint[0]
    assert Counter(item["code"] for item in result.warnings) == EXPECTED


def test_publishing_the_corrected_spec_with_force_leaves_only_it(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    battinfo.publish(battinfo.CellSpec(**TYPO_SPEC), destination="local", root=root)
    result = battinfo.publish(battinfo.CellSpec(**CLEAN_SPEC), destination="local", root=root, force=True)
    assert result.warnings == []
    assert len(list(root.rglob("cell-spec-*.json"))) == 1


def test_publish_of_a_clean_spec_prints_no_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = battinfo.publish(battinfo.CellSpec(**CLEAN_SPEC), destination="local", root=tmp_path / "lib")
    assert result.warnings == []
    assert "warning [" not in capsys.readouterr().out


def test_a_legacy_output_encoding_does_not_break_authoring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A piped stdout on Windows encodes cp1252, which has no subscript digits.
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    spec = dict(TYPO_SPEC, positive_electrode_basis="LiNi\u2080.\u2088Mn\u2080.\u2081Co\u2080.\u2081O\u2082")

    ws = battinfo.workspace(tmp_path / "ws", registry_url=None)
    assert len(ws.add("cell", spec=battinfo.CellSpec(**spec), serial_numbers=["EX-0001"])) == 1
    draft = tmp_path / "ws" / "ex-p6.cell-spec.json"
    draft.write_text(json.dumps(dict(spec, model="EX-P6")), encoding="utf-8")
    assert ws.load(draft.name).model == "EX-P6"
    result = battinfo.publish(battinfo.CellSpec(**spec), destination="local", root=tmp_path / "lib")
    assert Counter(item["code"] for item in result.warnings) == EXPECTED
    stdout.flush()
    assert "\\u2080" in stdout.buffer.getvalue().decode("cp1252")
