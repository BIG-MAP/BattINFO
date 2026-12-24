"""A cell spec's controlled values and units are checked when it is authored.

``ws.add("cell", spec=...)``, ``ws.load()`` of a cell-spec draft and
``battinfo.publish()`` print the findings of the controlled-value and unit
checks before an IRI is minted or a file is written. Nothing is refused, and
``CellSpec(...)`` itself checks nothing. The tests check codes and counts,
never the wording of a message.
"""

from __future__ import annotations

import json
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
    positive_electrode_basis="NCM811",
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
    assert spec.id is None
    assert not list(tmp_path.rglob("cell-spec-*.json"))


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
    assert "warning" not in out.lower() and "checked before" not in out


def test_ws_add_refuses_nothing_when_a_unit_has_the_wrong_dimension(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = battinfo.CellSpec(**dict(CLEAN_SPEC, nominal_capacity={"value": 5, "unit": "V"}))
    cells = ws.add("cell", spec=spec, serial_numbers=["EX-0001"])
    assert len(cells) == 1
    # The strict save refuses this unit, so the authoring check prints it as an error.
    assert _printed_codes(capsys.readouterr().out, "error") == Counter({"semantic.unit_mismatch": 1})


def test_ws_load_of_a_draft_prints_the_warnings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    draft = tmp_path / "ex-p5.cell-spec.json"
    draft.write_text(json.dumps(TYPO_SPEC), encoding="utf-8")
    ws = battinfo.workspace(tmp_path, registry_url=None)
    spec = ws.load(draft.name)
    assert _printed_codes(capsys.readouterr().out) == EXPECTED
    assert spec.id is None

    ws.load(draft.name)  # a notebook cell run again
    assert _printed_codes(capsys.readouterr().out) == Counter()


def test_ws_load_of_a_clean_draft_prints_no_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    draft = tmp_path / "ex-p5.cell-spec.json"
    draft.write_text(json.dumps(CLEAN_SPEC), encoding="utf-8")
    battinfo.workspace(tmp_path, registry_url=None).load(draft.name)
    assert "warning" not in capsys.readouterr().out.lower()


def test_publish_prints_the_warnings_before_it_mints(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import battinfo._publish as publish_module

    printed_before_mint: list[Counter] = []
    mint = publish_module._record_from_cell_spec

    def watch(*args: object, **kwargs: object) -> dict:
        printed_before_mint.append(_printed_codes(capsys.readouterr().out))
        return mint(*args, **kwargs)

    monkeypatch.setattr(publish_module, "_record_from_cell_spec", watch)
    result = battinfo.publish(battinfo.CellSpec(**TYPO_SPEC), destination="local", root=tmp_path / "lib")
    assert printed_before_mint and printed_before_mint[0] == EXPECTED
    assert Counter(item["code"] for item in result.warnings) == EXPECTED


def test_publish_of_a_clean_spec_prints_no_warning(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = battinfo.publish(battinfo.CellSpec(**CLEAN_SPEC), destination="local", root=tmp_path / "lib")
    assert result.warnings == []
    assert "warning" not in capsys.readouterr().out.lower()
