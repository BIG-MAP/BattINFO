"""Shared constants, IRI regexes, and cross-cutting validation/ID helpers for the api package.

Split from the former monolithic ``battinfo/api.py`` (beta-hardening 4.2);
import the public surface from ``battinfo.api``, not from this module.
"""

from __future__ import annotations

import difflib
import json
import math
import re
import secrets
import warnings
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from battinfo._jsonio import read_record_json
from battinfo._util import _as_path, _now_unix
from battinfo.bundle import (
    BatteryTestType,
)
from battinfo.entities import (
    ENTITY_KINDS,
    PLACEHOLDER_UID,
    entity_id_from_doc,
    held_record_iri,
    iter_entity_files,
    kind_for_doc,
)
from battinfo.entities import UID_DASHED_RE as UID_DASHED_RE  # battinfo.api re-exports it
from battinfo.namespace import UID_PATTERN, record_iri, record_iri_pattern
from battinfo.validate.core import DEFAULT_POLICY, ValidationPolicy, ValidationReport
from battinfo.validate.friendly import format_report_errors
from battinfo.validate.publication import validate_publication_report
from battinfo.validate.record import validate_record_report
from battinfo.validate.schema import validate_schema_data

PathLike = str | Path
TestKind = BatteryTestType

UID_UNDASHED_RE = re.compile(r"^[0-9a-hjkmnp-tv-z]{16}$")
UID_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"

# Every recogniser takes both record shapes, the old form and /id/{prefix}/
# (IRI ruling of 22 October 2026, BIG-MAP/BattINFO#476).
SPEC_IRI_RE = record_iri_pattern("spec", both_shapes=True)
CELL_SPEC_IRI_RE = SPEC_IRI_RE
TEST_PROTOCOL_IRI_RE = SPEC_IRI_RE
CELL_IRI_RE = record_iri_pattern("cell", both_shapes=True)
DATASET_IRI_RE = record_iri_pattern("dataset", both_shapes=True)
TEST_IRI_RE = record_iri_pattern("test", both_shapes=True)
# spec/ is canonical; the superseded material-spec/ form stays accepted as
# input so pre-consolidation records keep loading (IDENTIFIER_POLICY 6.1).
MATERIAL_SPEC_IRI_RE = record_iri_pattern("spec", "material-spec", both_shapes=True)
MATERIAL_IRI_RE = record_iri_pattern("material", both_shapes=True)
# A field that references a product model (a cell's spec) or a material (a
# material spec) also takes a shared thing, https://w3id.org/battinfo/id/{uid},
# which only the registry mints. A record's own id never does.
CELL_SPEC_REF_IRI_RE = record_iri_pattern("spec", both_shapes=True, things=True)
MATERIAL_SPEC_REF_IRI_RE = record_iri_pattern("spec", "material-spec", both_shapes=True, things=True)

# The battinfo package root (this file lives in the api/ subpackage, one level down).
PACKAGE_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_ROOT = PACKAGE_ROOT / "data" / "examples"
SCHEMAS_ROOT = PACKAGE_ROOT / "data" / "schemas"
# The curated cell specs that ship inside the package. Built from the package
# directory, so it is the same folder in a source checkout and an installed wheel.
PACKAGED_LIBRARY_CELL_SPEC_DIR = PACKAGE_ROOT / "data" / "library" / "cell-spec"

DEFAULT_CELL_TYPES_DIR = EXAMPLES_ROOT / "cell-spec"
DEFAULT_CELL_INSTANCES_DIR = EXAMPLES_ROOT / "cell-instance"
DEFAULT_TEST_PROTOCOLS_DIR = EXAMPLES_ROOT / "test-protocol"
DEFAULT_TESTS_DIR = EXAMPLES_ROOT / "test"
DEFAULT_DATASETS_DIR = EXAMPLES_ROOT / "dataset"
DEFAULT_MATERIAL_SPECS_DIR = EXAMPLES_ROOT / "material-spec"
DEFAULT_MATERIALS_DIR = EXAMPLES_ROOT / "material"
DEFAULT_LIBRARY_CELL_TYPES_DIR = Path(".battinfo") / "library" / "cell-spec"
DEFAULT_LIBRARY_RDF_CELL_TYPES_DIR = Path(".battinfo") / "library-rdf" / "cell-spec"
DEFAULT_LIBRARY_AGGREGATE_JSONLD = Path(".battinfo") / "library" / "cell-spec.jsonld"
DEFAULT_LIBRARY_MANIFEST_JSON = Path(".battinfo") / "library-rdf" / "cell-spec.index.json"
# Where save_library_cell_spec syncs a packaged copy: a path relative to the
# current folder, meant for a source checkout. Code that reads the packaged
# library uses PACKAGED_LIBRARY_CELL_SPEC_DIR.
DEFAULT_PACKAGED_LIBRARY_CELL_TYPES_DIR = Path("src") / "battinfo" / "data" / "library" / "cell-spec"
DEFAULT_PUBLISH_SOURCES = tuple(EXAMPLES_ROOT / kind.subdir for kind in ENTITY_KINDS)
DEFAULT_INDEX_SOURCE_ROOT = EXAMPLES_ROOT
DEFAULT_REGISTRATION_SOURCE_ROOT = Path("examples")
TEMPLATE_UID = "0000000000000000"
TEMPLATE_CELL_SPEC_ID = record_iri("spec", PLACEHOLDER_UID)
TEMPLATE_CELL_ID = record_iri("cell", PLACEHOLDER_UID)

REGISTER_MODE_CREATE_ONLY = "create_only"
REGISTER_MODE_UPSERT = "upsert"
REGISTER_MODES = {REGISTER_MODE_CREATE_ONLY, REGISTER_MODE_UPSERT}

DUPLICATE_POLICY_ERROR = "error"
DUPLICATE_POLICY_RETURN_EXISTING = "return_existing"
DUPLICATE_POLICIES = {DUPLICATE_POLICY_ERROR, DUPLICATE_POLICY_RETURN_EXISTING}


def _to_unix_time(value: object) -> int | None:
    """Best-effort conversion to Unix seconds; ``None`` for anything unconvertible.

    Never raises — call sites decide whether an unconvertible *present* value is an
    error (see ``_resolved_time``).
    """
    if isinstance(value, bool):
        # bool is an int subclass; True/False are never meaningful timestamps.
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value)
    if isinstance(value, datetime):
        # Anchor naive datetimes to UTC (same rationale as for strings below).
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return int(value.timestamp())
    if isinstance(value, date):
        return int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp())
    if isinstance(value, str):
        txt = value.strip()
        if not txt:
            return None
        if txt.isdigit():
            # Digit runs shorter than 9 chars are ambiguous: "20240101" reads as a
            # calendar date, not epoch second 20,240,101. Require 9+ digits (i.e.
            # timestamps from 1973 onward) for a bare digit string to count as Unix
            # seconds; use an int, an ISO string, or a datetime for anything else.
            # str.isdigit() also accepts non-ASCII digits ("²") that int() rejects,
            # hence the try/except.
            if len(txt) < 9:
                return None
            try:
                return int(txt)
            except ValueError:
                return None
        try:
            parsed = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        except ValueError:
            return None
        # A bare date ("2022-01-15") or a time without an offset parses to a naive
        # datetime; .timestamp() would then read it in the machine's local zone, making
        # the resulting Unix time timezone-dependent (non-reproducible across machines).
        # Anchor naive values to UTC so the same input always yields the same timestamp.
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    return None


def _resolved_time(field_name: str, value: object, default: int) -> int:
    """Save-time canonicalization of an optional timestamp field: an absent value takes
    *default*; a present one converts to Unix seconds, raising (never silently substituting
    the default) when it cannot be parsed. Epoch zero is a valid timestamp."""
    if value is None:
        return default
    converted = _to_unix_time(value)
    if converted is None:
        raise ValueError(
            f"{field_name} must be a Unix timestamp (int), ISO 8601 datetime string, "
            f"or datetime/date object; got {value!r}."
        )
    return converted


def _resolved_retrieved_at(value: object) -> int:
    """Save-time canonicalization of provenance ``retrieved_at``: default a missing value to
    now; convert a provided one to Unix seconds, raising (never silently substituting the
    current time) when it cannot be parsed."""
    return _resolved_time("retrieved_at", value, _now_unix())


def _normalized_dashed_uid(value: str | None = None) -> str:
    if value is None:
        token = "".join(secrets.choice(UID_ALPHABET) for _ in range(16))
        return "-".join((token[:4], token[4:8], token[8:12], token[12:16]))

    token = value.strip().lower().replace("-", "")
    token = token.replace("o", "0").replace("i", "1").replace("l", "1")
    if not UID_UNDASHED_RE.fullmatch(token):
        raise ValueError("UID must be 16 Crockford Base32 characters (dashed or undashed).")
    return "-".join((token[:4], token[4:8], token[8:12], token[12:16]))


def _short_id_from_iri(iri: str) -> str:
    tail = iri.rstrip("/").split("/")[-1]
    return tail.replace("-", "")[:6]


def _str_eq(left: object, right: str | None) -> bool:
    if right is None:
        return True
    if left is None:
        return False
    return str(left).lower() == right.lower()


def _str_contains(value: object, needle: str | None) -> bool:
    if needle is None:
        return True
    if value is None:
        return False
    return needle.lower() in str(value).lower()


def _str_fuzzy_match(left: object, right: str | None, threshold: float = 0.80) -> bool:
    """Match a stored value against a query string with tolerance for name variants and typos.

    Passes when:
    - right is None (no filter)
    - either string is a substring of the other (case-insensitive) — catches "LG" vs
      "LG Chem", "Samsung" vs "Samsung SDI", etc.
    - difflib similarity ratio >= threshold — catches single-character typos and
      transpositions like "Energizer" vs "Enegizer"
    """
    if right is None:
        return True
    if left is None:
        return False
    left_s = str(left).lower().strip()
    r = right.lower().strip()
    if r in left_s or left_s in r:
        return True
    return difflib.SequenceMatcher(None, left_s, r).ratio() >= threshold


def _in_range(value: float | None, minimum: float | None, maximum: float | None) -> bool:
    if minimum is not None and (value is None or value < minimum):
        return False
    if maximum is not None and (value is None or value > maximum):
        return False
    return True


def _paginate(items: list[dict[str, Any]], limit: int, offset: int) -> list[dict[str, Any]]:
    if offset < 0:
        offset = 0
    if limit <= 0:
        return []
    return items[offset : offset + limit]


def _quantity_numeric_value(specs: Mapping[str, Any], key: str) -> float | None:
    """The number a quantity states: ``value``, else ``typical_value``, ``max_value``, ``min_value``."""
    item = specs.get(key)
    if not isinstance(item, Mapping):
        return None
    for candidate in ("value", "typical_value", "max_value", "min_value"):
        val = item.get(candidate)
        if isinstance(val, (int, float)):
            return float(val)
    return None


def _iter_json_files(directory: Path) -> Iterable[Path]:
    if not directory.exists():
        return []
    return sorted(directory.glob("*.json"))


# Origin labels attached to query hits so results always say where they came from.
QUERY_ORIGIN_LOCAL = "local"
QUERY_ORIGIN_PACKAGED = "packaged-example"


def _query_record_files(
    entity_type: str,
    *,
    source_root: PathLike | None,
    directory: PathLike | None,
    include_packaged_examples: bool,
    directory_param: str = "directory",
) -> list[tuple[Path, str]]:
    """Resolve which record files a ``query_*`` function searches, with origins.

    The default location is the user's own records under
    ``<cwd>/examples/<type-dir>`` — the same root the ``save_*`` functions write
    to by default — never the examples bundled inside the installed wheel.
    BattINFO's packaged demo records are only searched when the caller asks for
    them explicitly (``include_packaged_examples=True``), and those hits are
    labeled ``origin="packaged-example"`` so they can never masquerade as lab
    records. ``directory``/per-function dir kwargs remain as deprecated aliases
    pointing directly at a single record directory.
    """
    files: list[tuple[Path, str]] = []
    if directory is not None:
        if source_root is not None:
            raise ValueError(f"Pass either source_root= or {directory_param}=, not both.")
        warnings.warn(
            f"{directory_param}= is deprecated; pass source_root= pointing at the records "
            "root (the parent of the per-type directories) instead.",
            DeprecationWarning,
            stacklevel=3,
        )
        files.extend((path, QUERY_ORIGIN_LOCAL) for path in _iter_json_files(_as_path(directory)))
    else:
        root = _as_path(source_root) if source_root is not None else Path(DEFAULT_REGISTRATION_SOURCE_ROOT)
        files.extend((path, QUERY_ORIGIN_LOCAL) for path in iter_entity_files(entity_type, root))
    if include_packaged_examples:
        files.extend((path, QUERY_ORIGIN_PACKAGED) for path in iter_entity_files(entity_type, EXAMPLES_ROOT))
    return files


def _editorial_record_id(*values: object) -> str:
    tokens: list[str] = []
    for raw in values:
        text = str(raw).strip().lower()
        if not text:
            continue
        parts = re.split(r"-{2,}", text)
        for part in parts:
            normalized = re.sub(r"[^a-z0-9]+", "-", part).strip("-")
            if normalized:
                tokens.append(normalized)
    return "--".join(tokens) or "record"


def _comment_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        normalized = value.strip()
        return [normalized] if normalized else []
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    raise ValueError("comment/notes must be a string or list of strings.")


def _editorial_date_token(value: object) -> str | None:
    unix_time = _to_unix_time(value)
    if unix_time is None:
        return None
    return datetime.fromtimestamp(unix_time, tz=timezone.utc).strftime("%Y%m%d")


def _validate_schema(doc: dict[str, Any], schema_rel_path: str) -> None:
    schema = json.loads((SCHEMAS_ROOT / schema_rel_path).read_text(encoding="utf-8"))
    report = validate_schema_data(doc, schema)
    if report.ok:
        return
    raise ValueError(format_report_errors(report, prefix="Schema validation failed"))


def _validate_canonical_record(
    doc: dict[str, Any],
    *,
    source_root: Path | None = None,
    policy: ValidationPolicy | str = DEFAULT_POLICY,
) -> ValidationReport:
    """Validate *doc* and raise ``ValueError`` on any error; return the report, warnings and all."""
    report = validate_record_report(doc, source_root=source_root, policy=policy)
    if report.ok:
        return report
    first = report.errors[0]
    if first.code.startswith("schema."):
        prefix = "Schema validation failed"
    elif first.validator == "publication":
        prefix = "Publication validation failed"
    else:
        prefix = "Validation failed"
    raise ValueError(format_report_errors(report, prefix=prefix))


def _validate_publication_artifact(
    doc: dict[str, Any],
    *,
    policy: ValidationPolicy | str = DEFAULT_POLICY,
) -> None:
    report = validate_publication_report(doc, policy=policy)
    if report.ok:
        return
    raise ValueError(format_report_errors(report, prefix="Publication validation failed"))


def _logical_entity_type_from_doc(doc: Mapping[str, Any]) -> str:
    """Return the logical entity type from document structure, independent of IRI namespace."""
    kind = kind_for_doc(doc)
    if kind is None:
        raise ValueError(
            "Cannot determine entity type: expected cell_spec, cell_instance, test_spec, "
            "test, dataset, material_spec, or material key."
        )
    return kind.entity_type


def _entity_id(doc: dict[str, Any]) -> str:
    entity_id = entity_id_from_doc(doc)
    if entity_id is None:
        raise ValueError("Could not locate canonical entity id in document.")
    return entity_id


def _entity_schema_rel_path(doc: dict[str, Any]) -> str:
    kind = kind_for_doc(doc)
    if kind is None:
        raise ValueError(
            "Unsupported record type: expected cell_spec, cell_instance, test_spec, "
            "test, dataset, material_spec, or material."
        )
    return kind.schema_file


def _without_minted_identity(record: dict[str, Any], record_key: str | None = None) -> dict[str, Any]:
    """Leave a template's id out, so saving the filled-in record mints the real one.

    Drops ``id``, ``short_id`` and an ``identifier`` derived from the id from the
    record body (*record_key*, or the registered kind's key). A template built
    without a ``uid`` therefore carries no placeholder IRI for everyone who
    copies it to claim.
    """
    if record_key is None:
        kind = kind_for_doc(record)
        if kind is None:
            return record
        record_key = kind.record_key
    body = record.get(record_key)
    if not isinstance(body, dict):
        return record
    entity_id = body.pop("id", None)
    body.pop("short_id", None)
    uid = entity_id.rstrip("/").rsplit("/", 1)[-1] if isinstance(entity_id, str) else None
    identifier = body.get("identifier")
    if uid and isinstance(identifier, str) and identifier.endswith(uid):
        body.pop("identifier")
    return record


def _with_held_iri(record: dict[str, Any], source_root: PathLike | None) -> dict[str, Any]:
    """*record*, whose IRI a builder has just minted, with the IRI *source_root* already holds it under.

    A folder that already holds a record keeps that record's IRI (IRI ruling
    of 22 October 2026, decision 5): when the record file a save of *record*
    would write holds the same record under the other form of its IRI, such
    as the old form where the builder minted ``/id/1001/``, *record* takes
    that IRI (``entities.held_record_iri``). Otherwise, and without
    *source_root*, *record* is returned as it is. Only for an IRI the builder
    minted: an IRI the caller gave is never changed.
    """
    kind = kind_for_doc(record)
    body = record.get(kind.record_key) if kind is not None else None
    if kind is None or source_root is None or not isinstance(body, dict) or not isinstance(body.get("id"), str):
        return record
    held = held_record_iri(kind.entity_type, body["id"], [_as_path(source_root)])
    if held == body["id"]:
        return record
    return {**record, kind.record_key: {**body, "id": held}}


def _with_held_iris(doc: dict[str, Any], source_root: PathLike | None) -> dict[str, Any]:
    """*doc* with each ``/id/1001/`` IRI it names that *source_root* holds in the old form rewritten to that form.

    A folder that already holds a record keeps that record's IRI (IRI ruling
    of 22 October 2026, decision 5). A record saved into a folder of the old
    form, such as an importer run again into a folder written by 0.8.0rc2,
    adopts the old form there for its own IRI and for the IRIs of the records
    it names, so the folder never names one record in two forms. A uid never
    depends on the base, so a record keeps the file it was saved in. Only the
    file a save of each IRI would write is read (``entities.save_entity_path``).
    """
    from battinfo._adoption import minted_iris, rewrite_iris  # noqa: PLC0415
    from battinfo.entities import ENTITY_BY_TYPE, entity_types_for_namespace, save_entity_path  # noqa: PLC0415
    from battinfo.namespace import parse_record_iri, same_record  # noqa: PLC0415

    if source_root is None:
        return doc
    root = _as_path(source_root)
    adopted: dict[str, str] = {}
    for iri in sorted(minted_iris(doc)):
        parsed = parse_record_iri(iri)
        if parsed is None:
            continue
        for entity_type in entity_types_for_namespace(parsed.segment):
            path = save_entity_path(entity_type, parsed.uid, root) if entity_type in ENTITY_BY_TYPE else None
            if path is None or not path.is_file():
                continue
            try:
                held = entity_id_from_doc(read_record_json(path))
            except (OSError, ValueError):
                continue
            if held == iri:
                break
            if isinstance(held, str) and same_record(held, iri):
                adopted[iri] = held
                break
    return rewrite_iris(doc, adopted) if adopted else doc


def _iri_tail(iri: str) -> tuple[str, str]:
    parts = iri.rstrip("/").split("/")
    if len(parts) < 2:
        raise ValueError(f"Invalid IRI: {iri}")
    return parts[-2], parts[-1]


def _relative_or_absolute(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


# ── Generic component spec/instance factory ───────────────────────────────────
# Component families (electrode/electrolyte/separator/current-collector/housing) all
# follow one spec+instance shape that reuses an existing embedded holder. These generic
# functions are parameterized by family; thin per-family wrappers are generated below.

_UID_TAIL = UID_PATTERN


def _component_iri_re(namespace: str) -> re.Pattern[str]:
    return record_iri_pattern(namespace, both_shapes=True)


def _spec_iri_re(family_namespace: str) -> re.Pattern[str]:
    """Spec IRIs mint under the shared spec/ namespace (IDENTIFIER_POLICY 6.1);
    the superseded per-family '{family}-spec/' form stays accepted as input so
    records minted before the consolidation keep loading (never break an IRI)."""
    return record_iri_pattern("spec", family_namespace, both_shapes=True)
