"""Render validation reports in the authoring vocabulary, aggregated.

Validation collects every issue, but the save/publish raise sites used to surface only
the FIRST error, phrased in canonical record paths (``cell_spec.cell_format``) that don't
match what the author actually typed (``format=``). This module turns a report into one
actionable message: all errors at once, canonical paths translated back to authoring
kwargs, and quantity-shape errors carrying a copy-pasteable example.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from battinfo.validate.core import ValidationIssue, ValidationReport

# Canonical record path → the authoring kwarg the user actually typed. Longest-prefix
# match, so "cell_spec.manufacturer.name" wins over "cell_spec.manufacturer".
_AUTHORING_KWARGS: dict[str, str] = {
    "cell_spec.cell_format": "format=",
    "cell_spec.manufacturer.name": "manufacturer=",
    "cell_spec.manufacturer": "manufacturer=",
    "cell_spec.model": "model_name=",
    "cell_spec.positive_electrode_basis": "positive_electrode_basis=",
    "cell_spec.negative_electrode_basis": "negative_electrode_basis=",
    "cell_instance.cell_spec_id": "cell_spec_id=",
    "cell_instance.serial_number": "serial_number=",
    "test.cell_id": "cell_id=",
    "test.kind": "kind=",
    "test_spec.kind": "kind=",
    "dataset.name": "title=",
    "dataset.access_url": "access_url=",
    "provenance.source_type": "source_type=",
    "provenance.source_url": "source_url=",
    "provenance.source_file": "source_file=",
    "provenance.source_name": "source_name=",
    "provenance.retrieved_at": "retrieved_at=",
    "provenance.citation": "citation=",
    "provenance.file_hash": "file_hash=",
    "provenance.curated_by": "curated_by=",
}

_REQUIRED_KEY_RE = re.compile(r"'([^']+)' is a required property")


def _full_path(issue: ValidationIssue) -> str:
    """Required-property errors anchor at the PARENT object; extend the path with the
    missing key from the message so translation and reading both point at the field."""
    path = issue.path or ""
    match = _REQUIRED_KEY_RE.match(issue.message)
    if match:
        key = match.group(1)
        return f"{path}.{key}" if path else key
    return path


def _authoring_kwarg(path: str) -> str | None:
    while path:
        if path in _AUTHORING_KWARGS:
            return _AUTHORING_KWARGS[path]
        if "." not in path:
            return None
        path = path.rsplit(".", 1)[0]
    return None


def _quantity_hint(path: str) -> str | None:
    """For errors under properties.<name>, show the accepted quantity shape."""
    parts = path.split(".")
    if len(parts) < 2 or parts[0] != "properties":
        return None
    prop = parts[1]
    from battinfo.validate.semantic import SPEC_UNIT_COMPATIBILITY  # noqa: PLC0415

    units = SPEC_UNIT_COMPATIBILITY.get(prop)
    unit = units[0] if units else "<unit>"  # the first symbol is the example, with a unit IRI where one exists
    example = json.dumps({prop: {"value": 0.0, "unit": unit}}, ensure_ascii=False)
    hint = f"pass a quantity object, e.g. {example}"
    if units:
        hint += f"; run `battinfo properties show {prop}` for accepted units"
    return hint


def render_issue(issue: ValidationIssue) -> str:
    """One line for one issue: path (translated where possible), message, actionable hint."""
    path = _full_path(issue)
    line = f"{path}: {issue.message}" if path else issue.message
    extras: list[str] = []
    kwarg = _authoring_kwarg(path)
    if kwarg:
        extras.append(f"authoring field: {kwarg}")
    # The quantity example answers a shape error. A semantic issue on a quantity (a unit
    # of the wrong dimension, say) names the accepted units and the fix itself.
    quantity = _quantity_hint(path) if issue.validator != "semantic" else None
    if quantity:
        extras.append(quantity)
    if issue.hint:
        extras.append(issue.hint)
    if extras:
        line += " (" + "; ".join(extras) + ")"
    return line


def print_line(text: str) -> None:
    """``print``, with the characters the output encoding lacks escaped instead of raising."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(encoding, errors="backslashreplace").decode(encoding))


def warning_items(report: ValidationReport) -> list[dict[str, str]]:
    """The report's warnings as ``{"code", "path", "message"}`` dicts, the form a save result carries."""
    return [{"code": issue.code, "path": issue.path, "message": issue.message} for issue in report.warnings]


def _located_message(item: Mapping[str, Any]) -> str:
    path = item.get("path") or ""
    message = str(item.get("message", ""))
    return f"{path}: {message}" if path else message


def render_warning(item: Mapping[str, Any]) -> str:
    """One line for one warning item: ``[code] path: message``."""
    return f"[{item.get('code', '')}] {_located_message(item)}"


def warnings_by_code(per_record: Iterable[Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The warnings of many records counted per code, for a bulk save.

    *per_record* holds the warning items of each record. Each entry gives the
    ``code``, the ``count`` of its warnings, how many ``records`` carry it, and
    the ``path`` and ``message`` of its first warning.
    """
    summary: dict[str, dict[str, Any]] = {}
    for items in per_record:
        codes: set[str] = set()
        for item in items:
            code = str(item.get("code", ""))
            entry = summary.setdefault(
                code,
                {
                    "code": code,
                    "count": 0,
                    "records": 0,
                    "path": item.get("path", ""),
                    "message": item.get("message", ""),
                },
            )
            entry["count"] += 1
            if code not in codes:
                entry["records"] += 1
                codes.add(code)
    return list(summary.values())


def warning_summary_lines(per_record: Iterable[Sequence[Mapping[str, Any]]]) -> list[str]:
    """One line per warning code over the warnings of many records (see :func:`warnings_by_code`)."""
    return [render_warning_count(entry) for entry in warnings_by_code(per_record)]


def render_warning_count(entry: Mapping[str, Any]) -> str:
    """One line for one entry of :func:`warnings_by_code`."""
    return (
        f"[{entry['code']}] {entry['count']} warning(s) in {entry['records']} record(s), "
        f"first: {_located_message(entry)}"
    )


def format_report_errors(report: ValidationReport, *, prefix: str = "Validation failed") -> str:
    """Aggregate EVERY error in the report into one message (never just the first)."""
    errors = report.errors
    if not errors:
        return prefix
    if len(errors) == 1:
        return f"{prefix}: {render_issue(errors[0])}"
    lines = "\n".join(f"  - {render_issue(issue)}" for issue in errors)
    return f"{prefix} with {len(errors)} errors:\n{lines}"
