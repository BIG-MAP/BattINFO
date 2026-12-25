"""save_*/query_* record-store operations, record minting, and bulk-save integration.

Split from the former monolithic ``battinfo/api.py`` (beta-hardening 4.2);
import the public surface from ``battinfo.api``, not from this module.
"""

from __future__ import annotations

import copy
import re
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any, Mapping, Sequence

from battinfo._fs_guard import require_apart
from battinfo._jsonio import read_json as _read_json
from battinfo._jsonio import read_record_json as _load_json
from battinfo._jsonio import write_json as _write_json
from battinfo._record_index import active_record_cache, bulk_save_session
from battinfo._util import _as_path, _citation_url_value, _now_unix, workspace_layout_root
from battinfo.api._index import build_index
from battinfo.api._resolver import publish_record
from battinfo.api._shared import (
    CELL_IRI_RE,
    CELL_SPEC_IRI_RE,
    CELL_SPEC_REF_IRI_RE,
    DATASET_IRI_RE,
    DEFAULT_LIBRARY_AGGREGATE_JSONLD,
    DEFAULT_LIBRARY_CELL_TYPES_DIR,
    DEFAULT_LIBRARY_MANIFEST_JSON,
    DEFAULT_LIBRARY_RDF_CELL_TYPES_DIR,
    DEFAULT_PACKAGED_LIBRARY_CELL_TYPES_DIR,
    DEFAULT_PUBLISH_SOURCES,
    DEFAULT_REGISTRATION_SOURCE_ROOT,
    DUPLICATE_POLICIES,
    DUPLICATE_POLICY_ERROR,
    DUPLICATE_POLICY_RETURN_EXISTING,
    REGISTER_MODE_CREATE_ONLY,
    REGISTER_MODE_UPSERT,
    REGISTER_MODES,
    TEMPLATE_CELL_SPEC_ID,
    TEST_IRI_RE,
    TEST_PROTOCOL_IRI_RE,
    PathLike,
    _entity_id,
    _in_range,
    _iri_tail,
    _iter_json_files,
    _logical_entity_type_from_doc,
    _normalized_dashed_uid,
    _paginate,
    _quantity_numeric_value,
    _query_record_files,
    _resolved_retrieved_at,
    _resolved_time,
    _short_id_from_iri,
    _spec_iri_re,
    _str_contains,
    _str_eq,
    _str_fuzzy_match,
    _to_unix_time,
    _validate_canonical_record,
    _validate_schema,
    _with_held_iri,
    _with_held_iris,
)
from battinfo.bundle import (
    SCHEMA_VERSION,
    Cell,
    CellSpec,
    Dataset,
    Test,
    TestSpec,
    stamp_provenance,
)
from battinfo.canonical_aliases import migrate_quantity_values
from battinfo.entities import (
    dataset_locator_seed,
    entity_files_for_uid,
    entity_types_for_namespace,
    held_record_iri,
    is_placeholder_iri,
    iter_entity_files,
    kind_for_doc,
    save_entity_path,
    saved_record_body,
    seed_iri,
)
from battinfo.namespace import (
    DEFAULT_RECORD_BASE,
    base_prefix,
    parse_record_iri,
    record_base,
    record_iri,
    record_iri_forms,
    same_record,
)
from battinfo.validate.core import DEFAULT_POLICY, ValidationIssue, ValidationPolicy, get_validation_policy
from battinfo.validate.friendly import (
    format_report_errors,
    print_line,
    render_warning,
    warning_items,
    warnings_by_code,
)
from battinfo.validate.pydantic import validate_json
from battinfo.validate.references import validate_references_report
from battinfo.workflows.map import run_mapping


def _find_library_descriptor_path_by_id(entity_id: str, library_root: Path) -> Path | None:
    for path in _iter_json_files(library_root):
        try:
            doc = _load_json(path)
        except Exception:  # noqa: BLE001
            continue
        specification = doc.get("specification")
        if isinstance(specification, Mapping) and specification.get("id") == entity_id:
            return path
    return None


def _validate_cell_specification(doc: dict[str, Any]) -> None:
    # Specification-format docs (internal library format) are not validated against the
    # cell-spec schema — their structure is enforced by the cell-spec model upstream.
    if isinstance(doc.get("specification"), Mapping):
        return
    result = validate_json(doc, profile="cell-spec")
    if result.ok:
        return
    raise ValueError(f"cell-specification validation failed: {'; '.join(result.errors)}")


def _cell_spec_record_to_library_format(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert a cell-spec format record (product key) to the internal specification format."""
    if "specification" in doc or "cell_spec" not in doc:
        return doc
    product = doc.get("cell_spec", {})
    mfr = product.get("manufacturer", {})
    mfr_name = mfr.get("name") if isinstance(mfr, Mapping) else str(mfr) if mfr else ""
    specification: dict[str, Any] = {
        "id": product.get("id"),
        "manufacturer": mfr_name,
        "model": product.get("model", ""),
        "format": product.get("cell_format", "unknown"),
        "chemistry": product.get("chemistry", "unknown"),
    }
    for src, dst in [
        ("name", "name"),
        ("rechargeable", "rechargeable"),
        ("positive_electrode_basis", "positive_electrode_basis"),
        ("negative_electrode_basis", "negative_electrode_basis"),
        ("size_code", "size_code"),
        ("product_type", "product_type"),
    ]:
        if product.get(src) is not None:
            specification[dst] = product[src]
    if "properties" in doc:
        specification["property"] = doc["properties"]
    for field in (
        "construction",
        "positive_electrode",
        "negative_electrode",
        "working_electrode",
        "counter_electrode",
        "electrolyte",
        "separator",
        "housing",
    ):
        if field in doc:
            specification[field] = doc[field]
    if "notes" in doc:
        specification["comment"] = doc["notes"]
    return {
        "schema_version": doc.get("schema_version") or SCHEMA_VERSION,
        "specification": specification,
        "provenance": doc.get("provenance"),
        "comment": doc.get("notes"),
    }


def _sync_library_packaged_copy(source_path: Path, package_root: Path) -> Path:
    package_root.mkdir(parents=True, exist_ok=True)
    target_path = package_root / source_path.name
    target_path.write_text(source_path.read_text(encoding="utf-8"), encoding="utf-8")
    return target_path


def _library_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9-]+", "_", value.strip())
    token = re.sub(r"_+", "_", token).strip("_-")
    return token or "UNKNOWN"


def _library_cell_spec_filename(manufacturer: str, model: str) -> str:
    return f"{_library_token(manufacturer)}__{_library_token(model)}.json"


def _library_cell_spec_iri(
    specification: Mapping[str, Any], library_root: Path, *, base: str = DEFAULT_RECORD_BASE
) -> str | None:
    """The IRI a library cell specification without an id mints from its natural key, under *base*.

    The library keeps one file per manufacturer and model. When that file holds
    the same spec under the IRI the seeds of before 0.8.0 gave it, the spec keeps
    that IRI (``entities.cell_spec_uid``), and when it holds the spec under the
    other form of its IRI (the old form, or ``/id/1001/``), the spec keeps that
    form. ``None`` without a manufacturer or model.
    """
    from battinfo.entities import cell_spec_seed_fields, cell_spec_uid, seed_text  # noqa: PLC0415

    fields = cell_spec_seed_fields(specification)
    manufacturer, model = fields["manufacturer"], fields["model"]
    if not (seed_text(manufacturer) or seed_text(model)):
        return None
    path = library_root / _library_cell_spec_filename(str(manufacturer or ""), str(model or ""))

    def saved(uid: str) -> Mapping[str, Any] | None:
        if not path.is_file():
            return None
        try:
            doc = _load_json(path)
        except (OSError, ValueError):
            return None
        held = doc.get("specification") if isinstance(doc, Mapping) else None
        if isinstance(held, Mapping) and same_record(held.get("id"), record_iri("spec", uid)):
            return held
        return None

    uid = cell_spec_uid(fields, saved=saved)
    minted = record_iri("spec", uid, base_prefix(base))
    held = saved(uid)
    held_id = held.get("id") if held is not None else None
    return held_id if isinstance(held_id, str) and same_record(held_id, minted) else minted


# Specification fields carried through from a flat library-input dict. Unlike the retired
# CellDatasheetInput, this accepts the FULL physical structure, not just construction/property.
_LIBRARY_SPEC_OPTIONAL_FIELDS = (
    "size_code",
    "construction",
    "property",
    "positive_electrode",
    "negative_electrode",
    "working_electrode",
    "counter_electrode",
    "electrolyte",
    "separator",
    "housing",
)


def _library_record_from_input(draft: Mapping[str, Any], *, base: str = DEFAULT_RECORD_BASE) -> dict[str, Any]:
    """Build a library cell-spec record from a flat dict of specification fields.

    Accepts the full specification surface (manufacturer/model/identity + construction,
    property, and the electrode/electrolyte/separator/housing structure). Detailed specs
    are normally authored via ``cell_description()`` and saved as a ``CellSpec``
    bundle; this is the dict/CLI entry point for the same library record.
    """
    draft_id = draft.get("id")
    uid = draft.get("uid")
    if draft_id is not None:
        if not CELL_SPEC_IRI_RE.fullmatch(draft_id):
            raise ValueError(f"cell specification id must match {record_iri_forms('spec')}.")
        if uid is not None:
            _assert_id_matches_uid(draft_id, _normalized_dashed_uid(uid))
        entity_id = draft_id
    else:
        entity_id = record_iri("spec", _normalized_dashed_uid(uid), base_prefix(base))

    specification: dict[str, Any] = {
        "id": entity_id,
        "manufacturer": draft.get("manufacturer"),
        "model": draft.get("model"),
        "format": draft.get("format"),
        "chemistry": draft.get("chemistry"),
        "positive_electrode_basis": draft.get("positive_electrode_basis"),
        "negative_electrode_basis": draft.get("negative_electrode_basis"),
    }
    for key in _LIBRARY_SPEC_OPTIONAL_FIELDS:
        value = draft.get(key)
        if value:
            specification[key] = value
    if draft.get("specification_comment"):
        specification["comment"] = list(draft["specification_comment"])

    # source_file/source_type are recorded only when provided — no fabricated placeholders.
    provenance: dict[str, Any] = {
        "retrieved_at": _resolved_retrieved_at(draft.get("retrieved_at")),
    }
    if draft.get("source_file") is not None:
        provenance["source_file"] = draft["source_file"]
    if draft.get("source_type"):
        provenance["source_type"] = draft["source_type"]
    if draft.get("source_name") is not None:
        provenance["source_name"] = draft["source_name"]
    if draft.get("source_url") is not None:
        provenance["source_url"] = draft["source_url"]
    citation = _citation_url_value(draft.get("citation"))
    if citation is not None:
        provenance["citation"] = citation
    if draft.get("workflow_version") is not None:
        provenance["workflow_version"] = draft["workflow_version"]
    if draft.get("provenance_comment") is not None:
        provenance["comment"] = draft["provenance_comment"]

    record: dict[str, Any] = {
        "schema_version": draft.get("schema_version") or SCHEMA_VERSION,
        "specification": specification,
        "provenance": provenance,
    }
    if draft.get("comment"):
        record["comment"] = list(draft["comment"])
    return record


def _names_record(iri: str, saved_id: object) -> bool:
    """True when *iri*, the ``id=`` a query asks for, names the record saved as *saved_id*.

    It does when the two are equal, and when they are the two forms of one
    record, the old form and the ``/id/1001/`` form of one segment and uid
    (``namespace.same_record``). Under any other prefix the same uid is
    another record.
    """
    return saved_id == iri or same_record(saved_id, iri)


def query_library_cell_specs(
    *,
    id: str | None = None,
    manufacturer: str | None = None,
    model_contains: str | None = None,
    chemistry: str | None = None,
    format: str | None = None,
    size_code: str | None = None,
    positive_electrode_basis: str | None = None,
    negative_electrode_basis: str | None = None,
    nominal_capacity_min: float | None = None,
    nominal_capacity_max: float | None = None,
    nominal_voltage_min: float | None = None,
    nominal_voltage_max: float | None = None,
    property_filters: Mapping[str, tuple[float | None, float | None]] | None = None,
    directory: PathLike = DEFAULT_LIBRARY_CELL_TYPES_DIR,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query reusable library cell-spec specifications."""
    records: list[dict[str, Any]] = []

    for path in _iter_json_files(_as_path(directory)):
        doc = _load_json(path)
        specification = doc.get("specification", {})
        provenance = doc.get("provenance", {})
        if not isinstance(specification, Mapping):
            continue

        entity_id = specification.get("id")
        properties = specification.get("property", {})
        rec = {
            "id": entity_id,
            "short_id": _short_id_from_iri(entity_id) if isinstance(entity_id, str) else None,
            "manufacturer": specification.get("manufacturer"),
            "model": specification.get("model"),
            "model_name": specification.get("model"),
            "chemistry": specification.get("chemistry"),
            "format": specification.get("format"),
            "size_code": specification.get("size_code"),
            "construction": specification.get("construction"),
            "housing": specification.get("housing"),
            "positive_electrode_basis": specification.get("positive_electrode_basis"),
            "negative_electrode_basis": specification.get("negative_electrode_basis"),
            "nominal_capacity": _quantity_numeric_value(properties, "nominal_capacity")
            if isinstance(properties, Mapping)
            else None,
            "nominal_voltage": _quantity_numeric_value(properties, "nominal_voltage")
            if isinstance(properties, Mapping)
            else None,
            "source_type": provenance.get("source_type") if isinstance(provenance, Mapping) else None,
            "source_name": provenance.get("source_name") if isinstance(provenance, Mapping) else None,
            "source_file": provenance.get("source_file") if isinstance(provenance, Mapping) else None,
            "path": str(path),
            "property": properties if isinstance(properties, Mapping) else {},
            "record": doc,
        }
        records.append(rec)

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and not _names_record(id, rec.get("id")):
            continue
        if not _str_fuzzy_match(rec.get("manufacturer"), manufacturer):
            continue
        if not _str_contains(rec.get("model"), model_contains):
            continue
        if not _str_eq(rec.get("chemistry"), chemistry):
            continue
        if not _str_eq(rec.get("format"), format):
            continue
        if not _str_eq(rec.get("size_code"), size_code):
            continue
        if not _str_eq(rec.get("positive_electrode_basis"), positive_electrode_basis):
            continue
        if not _str_eq(rec.get("negative_electrode_basis"), negative_electrode_basis):
            continue
        if not _in_range(rec.get("nominal_capacity"), nominal_capacity_min, nominal_capacity_max):
            continue
        if not _in_range(rec.get("nominal_voltage"), nominal_voltage_min, nominal_voltage_max):
            continue
        if property_filters:
            properties = rec.get("property")
            if not isinstance(properties, Mapping):
                continue
            failed_property_filter = False
            for key, (minimum, maximum) in property_filters.items():
                if not _in_range(_quantity_numeric_value(properties, key), minimum, maximum):
                    failed_property_filter = True
                    break
            if failed_property_filter:
                continue
        filtered.append(rec)

    return _paginate(filtered, limit=limit, offset=offset)


def query_cell_specs(
    *,
    id: str | None = None,
    manufacturer: str | None = None,
    chemistry: str | None = None,
    format: str | None = None,
    model_name_contains: str | None = None,
    nominal_capacity_min: float | None = None,
    nominal_capacity_max: float | None = None,
    nominal_voltage_min: float | None = None,
    nominal_voltage_max: float | None = None,
    spec_filters: Mapping[str, tuple[float | None, float | None]] | None = None,
    source_root: PathLike | None = None,
    cell_specs_dir: PathLike | None = None,
    include_packaged_examples: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query cell types using practical metadata/property filters.

    Searches YOUR records under ``source_root`` (default: ``./examples``, the
    same root ``save_cell_spec`` writes to). BattINFO's bundled demo fleet is
    only searched with ``include_packaged_examples=True``; those hits carry
    ``origin="packaged-example"``. ``cell_specs_dir=`` is a deprecated alias
    pointing directly at one record directory.
    """
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for path, origin in _query_record_files(
        "cell-spec",
        source_root=source_root,
        directory=cell_specs_dir,
        include_packaged_examples=include_packaged_examples,
        directory_param="cell_specs_dir",
    ):
        doc = _load_json(path)
        product = doc.get("cell_spec", {})
        specs = doc.get("properties", {})
        if isinstance(product, Mapping):
            cell_id = product.get("id")
            manufacturer_obj = product.get("manufacturer")
            manufacturer_name = (
                manufacturer_obj.get("name") if isinstance(manufacturer_obj, Mapping) else manufacturer_obj
            )
            model_name = product.get("model")
            format_name = product.get("cell_format") or product.get("cell_format")
            size_code = product.get("size_code") or product.get("size_code")
            iec_code = product.get("iec_code") or product.get("iec_code")
            country_of_origin = product.get("country_of_origin") or product.get("country_of_origin")
            year = product.get("year")
            chemistry_name = product.get("chemistry")
            short_id = product.get("short_id")
        else:
            legacy = doc.get("cell_spec", {})
            if not isinstance(legacy, Mapping):
                continue
            cell_id = legacy.get("id")
            manufacturer_name = legacy.get("manufacturer")
            model_name = legacy.get("model_name")
            format_name = legacy.get("format")
            size_code = legacy.get("size_code")
            iec_code = legacy.get("iec_code")
            country_of_origin = legacy.get("country_of_origin")
            year = legacy.get("year")
            chemistry_name = legacy.get("chemistry")
            short_id = legacy.get("short_id")
        if not isinstance(cell_id, str) or cell_id in seen_ids:
            continue
        seen_ids.add(cell_id)
        records.append(
            {
                "id": cell_id,
                "short_id": short_id or _short_id_from_iri(cell_id),
                "model_name": model_name,
                "manufacturer": manufacturer_name,
                "chemistry": chemistry_name,
                "format": format_name,
                "size_code": size_code,
                "iec_code": iec_code,
                "country_of_origin": country_of_origin,
                "year": year,
                "nominal_capacity": _quantity_numeric_value(specs, "nominal_capacity"),
                "nominal_voltage": _quantity_numeric_value(specs, "nominal_voltage"),
                "properties": specs,
                "source": "cell-spec",
                "origin": origin,
                "path": str(path),
            }
        )

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and not _names_record(id, rec.get("id")):
            continue
        if not _str_fuzzy_match(rec.get("manufacturer"), manufacturer):
            continue
        if not _str_eq(rec.get("chemistry"), chemistry):
            continue
        if not _str_eq(rec.get("format"), format):
            continue
        if not _str_contains(rec.get("model_name"), model_name_contains):
            continue
        if not _in_range(rec.get("nominal_capacity"), nominal_capacity_min, nominal_capacity_max):
            continue
        if not _in_range(rec.get("nominal_voltage"), nominal_voltage_min, nominal_voltage_max):
            continue

        if spec_filters:
            specs = rec.get("properties", {})
            if not isinstance(specs, Mapping):
                continue
            matches = True
            for key, bounds in spec_filters.items():
                minimum, maximum = bounds
                if not _in_range(_quantity_numeric_value(specs, key), minimum, maximum):
                    matches = False
                    break
            if not matches:
                continue

        filtered.append(rec)

    return _paginate(filtered, limit=limit, offset=offset)


def query_cell_instances(
    *,
    id: str | None = None,
    cell_spec_id: str | None = None,
    short_id_prefix: str | None = None,
    serial_number: str | None = None,
    has_dataset: bool | None = None,
    dataset_id: str | None = None,
    source_type: str | None = None,
    source_root: PathLike | None = None,
    directory: PathLike | None = None,
    include_packaged_examples: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query physical cell instances.

    Searches YOUR records under ``source_root`` (default: ``./examples``);
    bundled demo records only with ``include_packaged_examples=True`` (hits
    labeled ``origin="packaged-example"``). ``directory=`` is a deprecated alias.
    """
    records: list[dict[str, Any]] = []
    for path, origin in _query_record_files(
        "cell",
        source_root=source_root,
        directory=directory,
        include_packaged_examples=include_packaged_examples,
    ):
        doc = _load_json(path)
        inst = doc.get("cell_instance", {})
        prov = doc.get("provenance", {})
        dataset_links = doc.get("datasets", [])
        if not isinstance(inst, Mapping):
            continue
        linked_dataset_ids: list[str] = []
        if isinstance(dataset_links, list):
            linked_dataset_ids = [
                item["id"] for item in dataset_links if isinstance(item, Mapping) and isinstance(item.get("id"), str)
            ]
        elif isinstance(prov, Mapping):
            # Backward compatibility for legacy records that stored dataset links under provenance.
            if isinstance(prov.get("dataset_ids"), list):
                linked_dataset_ids = [item for item in prov["dataset_ids"] if isinstance(item, str)]
            elif isinstance(prov.get("dataset_id"), str):
                linked_dataset_ids = [prov["dataset_id"]]
        rec = {
            "id": inst.get("id"),
            "cell_spec_id": inst.get("cell_spec_id"),
            "short_id": inst.get("short_id"),
            "serial_number": inst.get("serial_number"),
            "dataset_id": linked_dataset_ids[0] if linked_dataset_ids else None,
            "dataset_ids": linked_dataset_ids,
            "source_type": prov.get("source_type") if isinstance(prov, Mapping) else None,
            "origin": origin,
            "path": str(path),
            "record": doc,
        }
        records.append(rec)

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and not _names_record(id, rec.get("id")):
            continue
        if cell_spec_id is not None and rec.get("cell_spec_id") != cell_spec_id:
            continue
        if short_id_prefix and not str(rec.get("short_id", "")).lower().startswith(short_id_prefix.lower()):
            continue
        if not _str_eq(rec.get("serial_number"), serial_number):
            continue
        if not _str_eq(rec.get("source_type"), source_type):
            continue
        if dataset_id is not None and rec.get("dataset_id") != dataset_id:
            continue
        if has_dataset is True and not rec.get("dataset_id"):
            continue
        if has_dataset is False and rec.get("dataset_id"):
            continue
        filtered.append(rec)

    return _paginate(filtered, limit=limit, offset=offset)


def query_datasets(
    *,
    id: str | None = None,
    title_contains: str | None = None,
    related_cell_id: str | None = None,
    related_test_id: str | None = None,
    source_type: str | None = None,
    format: str | None = None,
    license: str | None = None,
    source_root: PathLike | None = None,
    directory: PathLike | None = None,
    include_packaged_examples: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query dataset metadata records.

    Searches YOUR records under ``source_root`` (default: ``./examples``);
    bundled demo records only with ``include_packaged_examples=True`` (hits
    labeled ``origin="packaged-example"``). ``directory=`` is a deprecated alias.
    """
    records: list[dict[str, Any]] = []
    for path, origin in _query_record_files(
        "dataset",
        source_root=source_root,
        directory=directory,
        include_packaged_examples=include_packaged_examples,
    ):
        doc = _load_json(path)
        dataset = doc.get("dataset", {})
        prov = doc.get("provenance", {})
        if not isinstance(dataset, Mapping):
            continue
        related_cells: list[str] = []
        about = dataset.get("about")
        if isinstance(about, list):
            related_cells = [item for item in about if isinstance(item, str) and CELL_IRI_RE.fullmatch(item)]
        elif isinstance(dataset.get("related_entities"), Mapping):
            related = dataset["related_entities"].get("cell_ids")
            if isinstance(related, list):
                related_cells = [item for item in related if isinstance(item, str)]

        dist_format = None
        distribution = dataset.get("distributions") or dataset.get("distribution")
        if isinstance(distribution, list):
            for entry in distribution:
                if isinstance(entry, Mapping) and isinstance(entry.get("encoding_format"), str):
                    dist_format = entry.get("encoding_format")
                    break
                if isinstance(entry, Mapping) and isinstance(entry.get("encodingFormat"), str):
                    dist_format = entry.get("encodingFormat")
                    break

        rec = {
            "id": dataset.get("id"),
            "short_id": dataset.get("short_id"),
            "title": dataset.get("name") or dataset.get("title"),
            "name": dataset.get("name") or dataset.get("title"),
            "format": dist_format or dataset.get("format"),
            "license": dataset.get("license"),
            "access_url": dataset.get("access_url") or dataset.get("url"),
            "related_cell_ids": related_cells,
            "related_test_ids": [item for item in about if isinstance(item, str) and TEST_IRI_RE.fullmatch(item)]
            if isinstance(about, list)
            else [],
            "source_type": prov.get("source_type") if isinstance(prov, Mapping) else None,
            "origin": origin,
            "path": str(path),
            "record": doc,
        }
        records.append(rec)

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and not _names_record(id, rec.get("id")):
            continue
        if not _str_contains(rec.get("title"), title_contains):
            continue
        if related_cell_id is not None and related_cell_id not in rec.get("related_cell_ids", []):
            continue
        if related_test_id is not None and related_test_id not in rec.get("related_test_ids", []):
            continue
        if not _str_eq(rec.get("source_type"), source_type):
            continue
        if not _str_eq(rec.get("format"), format):
            continue
        if not _str_eq(rec.get("license"), license):
            continue
        filtered.append(rec)

    return _paginate(filtered, limit=limit, offset=offset)


def query_tests(
    *,
    id: str | None = None,
    cell_id: str | None = None,
    dataset_id: str | None = None,
    kind: str | None = None,
    source_type: str | None = None,
    source_root: PathLike | None = None,
    directory: PathLike | None = None,
    include_packaged_examples: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query canonical test metadata records.

    Searches YOUR records under ``source_root`` (default: ``./examples``);
    bundled demo records only with ``include_packaged_examples=True`` (hits
    labeled ``origin="packaged-example"``). ``directory=`` is a deprecated alias.
    """
    records: list[dict[str, Any]] = []
    for path, origin in _query_record_files(
        "test",
        source_root=source_root,
        directory=directory,
        include_packaged_examples=include_packaged_examples,
    ):
        doc = _load_json(path)
        test = doc.get("test", {})
        prov = doc.get("provenance", {})
        if not isinstance(test, Mapping):
            continue
        dataset_ids = test.get("dataset_ids")
        if not isinstance(dataset_ids, list):
            dataset_ids = []
        records.append(
            {
                "id": test.get("id"),
                "cell_id": test.get("cell_id"),
                "protocol_id": test.get("protocol_id"),
                "short_id": test.get("short_id"),
                "name": test.get("name"),
                "kind": test.get("kind"),
                "status": test.get("status"),
                "conformance": test.get("conformance"),
                "dataset_ids": [item for item in dataset_ids if isinstance(item, str)],
                "source_type": prov.get("source_type") if isinstance(prov, Mapping) else None,
                "origin": origin,
                "path": str(path),
                "record": doc,
            }
        )

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and not _names_record(id, rec.get("id")):
            continue
        if cell_id is not None and rec.get("cell_id") != cell_id:
            continue
        if dataset_id is not None and dataset_id not in rec.get("dataset_ids", []):
            continue
        if not _str_eq(rec.get("kind"), kind):
            continue
        if not _str_eq(rec.get("source_type"), source_type):
            continue
        filtered.append(rec)

    return _paginate(filtered, limit=limit, offset=offset)


def query_test_specs(
    *,
    id: str | None = None,
    kind: str | None = None,
    name_contains: str | None = None,
    source_type: str | None = None,
    mode: str | None = None,
    direction: str | None = None,
    tag: str | None = None,
    c_rate: float | None = None,
    has_cv_hold: bool | None = None,
    has_rest: bool | None = None,
    has_eis: bool | None = None,
    source_root: PathLike | None = None,
    directory: PathLike | None = None,
    include_packaged_examples: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query canonical reusable test-protocol metadata records.

    Beyond identity filters, the ``mode`` / ``direction`` / ``tag`` / ``c_rate`` /
    ``has_cv_hold`` / ``has_rest`` / ``has_eis`` filters match against the derived
    ``facets`` rollup, so an agent can find protocols by what their method *does*
    (e.g. all specs with a CV hold, or any using C/2).

    Searches YOUR records under ``source_root`` (default: ``./examples``);
    bundled demo records only with ``include_packaged_examples=True`` (hits
    labeled ``origin="packaged-example"``). ``directory=`` is a deprecated alias.
    """
    records: list[dict[str, Any]] = []
    for path, origin in _query_record_files(
        "test-protocol",
        source_root=source_root,
        directory=directory,
        include_packaged_examples=include_packaged_examples,
    ):
        doc = _load_json(path)
        protocol = doc.get("test_spec", {})
        prov = doc.get("provenance", {})
        if not isinstance(protocol, Mapping):
            continue
        records.append(
            {
                "id": protocol.get("id"),
                "short_id": protocol.get("short_id"),
                "name": protocol.get("name"),
                "kind": protocol.get("kind"),
                "version": protocol.get("version"),
                "protocol_url": protocol.get("protocol_url"),
                "source_type": prov.get("source_type") if isinstance(prov, Mapping) else None,
                "facets": doc.get("facets") if isinstance(doc.get("facets"), Mapping) else {},
                "origin": origin,
                "path": str(path),
                "record": doc,
            }
        )

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and not _names_record(id, rec.get("id")):
            continue
        if not _str_eq(rec.get("kind"), kind):
            continue
        if not _str_contains(rec.get("name"), name_contains):
            continue
        if not _str_eq(rec.get("source_type"), source_type):
            continue
        if not _matches_facets(
            rec.get("facets") or {},
            mode=mode,
            direction=direction,
            tag=tag,
            c_rate=c_rate,
            has_cv_hold=has_cv_hold,
            has_rest=has_rest,
            has_eis=has_eis,
        ):
            continue
        filtered.append(rec)

    return _paginate(filtered, limit=limit, offset=offset)


def _matches_facets(
    facets: Mapping[str, Any],
    *,
    mode: str | None,
    direction: str | None,
    tag: str | None,
    c_rate: float | None,
    has_cv_hold: bool | None,
    has_rest: bool | None,
    has_eis: bool | None,
) -> bool:
    """True if the derived facets satisfy every supplied method-shape filter."""
    if mode is not None and mode not in (facets.get("modes") or []):
        return False
    if direction is not None and direction not in (facets.get("directions") or []):
        return False
    if tag is not None and tag not in (facets.get("tags") or []):
        return False
    if c_rate is not None and not any(abs(float(c) - float(c_rate)) < 1e-9 for c in (facets.get("c_rates") or [])):
        return False
    for flag, key in ((has_cv_hold, "has_cv_hold"), (has_rest, "has_rest"), (has_eis, "has_eis")):
        if flag is not None and bool(facets.get(key)) != bool(flag):
            return False
    return True


def query(kind: str, /, **filters: Any) -> list[dict[str, Any]]:
    """Query BattINFO resources by explicit kind."""
    normalized = kind.strip().lower().replace("-", "_")

    if normalized in {"cell_spec", "cell_specs"}:
        return query_cell_specs(**filters)
    if normalized in {"cell", "cells", "cell_instance", "cell_instances"}:
        return query_cell_instances(**filters)
    if normalized in {"test_spec", "test_specs"}:
        return query_test_specs(**filters)
    if normalized in {"test", "tests"}:
        return query_tests(**filters)
    if normalized in {"dataset", "datasets"}:
        return query_datasets(**filters)
    if normalized in {"description", "descriptions", "library_cell_spec", "library_cell_specs"}:
        return query_library_cell_specs(**filters)

    raise ValueError("kind must be one of: cell_specs, cells, test_specs, tests, datasets, descriptions.")


def resolve_cell_spec_id(
    *,
    cell_spec_id: str | None = None,
    model_name: str | None = None,
    manufacturer: str | None = None,
    chemistry: str | None = None,
    format: str | None = None,
    exact_model: bool = True,
    source_root: PathLike | None = None,
    include_packaged_examples: bool = False,
    limit: int = 50,
) -> str:
    """Resolve a unique `cell-spec` IRI from metadata filters.

    Metadata filters resolve against YOUR records (see ``query_cell_specs``);
    pass ``include_packaged_examples=True`` to also match BattINFO's bundled
    demo fleet.
    """
    if cell_spec_id is not None:
        if not CELL_SPEC_REF_IRI_RE.fullmatch(cell_spec_id):
            raise ValueError(f"cell_spec_id must match {record_iri_forms('spec', things=True)}.")
        return cell_spec_id

    matches = query_cell_specs(
        manufacturer=manufacturer,
        chemistry=chemistry,
        format=format,
        model_name_contains=model_name,
        source_root=source_root,
        include_packaged_examples=include_packaged_examples,
        limit=limit,
        offset=0,
    )
    if model_name and exact_model:
        matches = [m for m in matches if _str_eq(m.get("model_name"), model_name)]

    if not matches:
        raise ValueError("No cell-spec match found. Refine metadata filters or pass cell_spec_id explicitly.")

    if len(matches) > 1:
        ids = [str(m.get("id")) for m in matches[:5]]
        raise ValueError(f"Multiple cell-spec matches found. Add more filters or pass cell_spec_id. Examples: {ids}")
    only = matches[0].get("id")
    if not isinstance(only, str):
        raise ValueError("Resolved match does not contain a valid id.")
    return only


def create_cell_instance(
    *,
    cell_spec_id: str | None = None,
    spec_id: str | None = None,
    cell_spec: dict[str, Any] | PathLike | None = None,
    model_name: str | None = None,
    manufacturer: str | None = None,
    chemistry: str | None = None,
    format: str | None = None,
    serial_number: str | None = None,
    dataset_id: str | None = None,
    source_type: str = "measurement",
    uid: str | None = None,
    source_root: PathLike | None = None,
    include_packaged_examples: bool = False,
    out_path: PathLike | None = None,
    validate: bool = True,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Create a physical cell-instance document.

    You can pass a canonical `spec_id` (or its prefixed spelling `cell_spec_id`),
    a `cell_spec` document/path, or metadata filters (`model_name`,
    `manufacturer`, ...) to resolve the type. Metadata filters resolve against
    YOUR records under ``source_root`` (default ``./examples``); pass
    ``include_packaged_examples=True`` to also match the bundled demo fleet.

    The cell's IRI is minted under ``base``: ``https://w3id.org/battinfo/id/1001/``
    unless another is given, such as ``"https://w3id.org/battinfo/"`` for the old form.
    """
    if spec_id is not None:
        if cell_spec_id not in (None, spec_id):
            raise ValueError("spec_id and cell_spec_id disagree.")
        cell_spec_id = spec_id
    resolved_cell_spec_id = cell_spec_id

    if cell_spec is not None:
        cell_spec_doc: dict[str, Any]
        if isinstance(cell_spec, (str, Path)):
            cell_spec_doc = _load_json(_as_path(cell_spec))
        else:
            cell_spec_doc = cell_spec
        product_obj = cell_spec_doc.get("cell_spec", {})
        if not isinstance(product_obj, Mapping):
            raise ValueError("cell_spec document must contain a 'cell_spec' object.")
        embedded_id = product_obj.get("id")
        if not isinstance(embedded_id, str):
            raise ValueError("cell-spec id missing in provided cell_spec document.")
        if resolved_cell_spec_id is not None and embedded_id != resolved_cell_spec_id:
            raise ValueError("Provided cell_spec_id does not match cell-spec id.")
        resolved_cell_spec_id = embedded_id

    resolved_cell_spec_id = resolve_cell_spec_id(
        cell_spec_id=resolved_cell_spec_id,
        model_name=model_name,
        manufacturer=manufacturer,
        chemistry=chemistry,
        format=format,
        source_root=source_root,
        include_packaged_examples=include_packaged_examples,
    )

    if source_type not in {"measurement", "lab", "bms", "other"}:
        raise ValueError("source_type must be one of: measurement, lab, bms, other.")

    if dataset_id is not None and not DATASET_IRI_RE.fullmatch(dataset_id):
        raise ValueError(f"dataset_id must match {record_iri_forms('dataset')}.")

    if uid is None:
        # Mint through the shared cell-instance identity policy so the same
        # (spec IRI, serial) yields the same IRI here, in save_cell_instance,
        # and in the workspace — not a fresh random identity per surface.
        from battinfo.entities import cell_instance_identity_seed, stable_uid  # noqa: PLC0415

        identity_seed = cell_instance_identity_seed(cell_spec_id=resolved_cell_spec_id, serial_number=serial_number)
        dashed_uid = stable_uid(identity_seed) if identity_seed is not None else _normalized_dashed_uid(None)
    else:
        dashed_uid = _normalized_dashed_uid(uid)
    instance_id = record_iri("cell", dashed_uid, base_prefix(base))

    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "cell_instance": {
            "id": instance_id,
            "cell_spec_id": resolved_cell_spec_id,
            "short_id": dashed_uid.replace("-", "")[:6],
        },
        "provenance": stamp_provenance(
            {
                "source_type": source_type,
                "retrieved_at": _now_unix(),
            }
        ),
    }
    if serial_number:
        out["cell_instance"]["serial_number"] = serial_number
    if dataset_id:
        out["datasets"] = [{"id": dataset_id, "role": "raw"}]

    if validate:
        _validate_schema(out, "cell-instance.schema.json")

    if out_path is not None:
        _write_json(_as_path(out_path), out)
    return out


def _save_entity_path(entity_type: str, uid: str, source_root: Path) -> Path:
    return save_entity_path(entity_type, uid, source_root)


def _iter_entity_files(entity_type: str, source_root: Path) -> list[Path]:
    return iter_entity_files(entity_type, source_root)


def _candidate_types_for_namespace(namespace: str) -> list[str]:
    """Map an IRI namespace to the candidate internal entity types to search."""
    return entity_types_for_namespace(namespace)


def _find_record_by_id(entity_id: str, source_root: Path) -> tuple[Path, str] | None:
    """The file under *source_root* holding *entity_id*, and the kind of record in it."""
    namespace, uid = _iri_tail(entity_id)
    cache = active_record_cache(source_root)
    if cache is not None:
        return cache.lookup(entity_id, _candidate_types_for_namespace(namespace))

    def _holds(path: Path) -> tuple[Path, str] | None:
        try:
            doc = _load_json(path)
            if _entity_id(doc) != entity_id:
                return None
        except Exception:  # noqa: BLE001
            return None
        kind = kind_for_doc(doc)
        return (path, kind.entity_type) if kind is not None else None

    for entity_type in _candidate_types_for_namespace(namespace):
        for path in entity_files_for_uid(entity_type, uid, source_root):
            if (found := _holds(path)) is not None:
                return found
    return None


def _find_record_path_by_id(entity_id: str, source_root: Path) -> Path | None:
    found = _find_record_by_id(entity_id, source_root)
    return found[0] if found is not None else None


def _validate_save_mode(mode: str) -> str:
    mode_normalized = mode.strip().lower()
    if mode_normalized not in REGISTER_MODES:
        raise ValueError(f"mode must be one of: {', '.join(sorted(REGISTER_MODES))}")
    return mode_normalized


def _validate_duplicate_policy(duplicate_policy: str) -> str:
    policy = duplicate_policy.strip().lower()
    if policy not in DUPLICATE_POLICIES:
        raise ValueError(f"duplicate_policy must be one of: {', '.join(sorted(DUPLICATE_POLICIES))}")
    return policy


def _assert_id_matches_uid(entity_id: str, uid: str) -> None:
    _, parsed_uid = _iri_tail(entity_id)
    if parsed_uid != uid:
        raise ValueError("Provided id and uid do not match.")


_COMPONENT_SPEC_REF_NAMESPACES = {
    "positive_electrode_spec_id": "electrode-spec",
    "negative_electrode_spec_id": "electrode-spec",
    "working_electrode_spec_id": "electrode-spec",
    "counter_electrode_spec_id": "electrode-spec",
    "electrolyte_spec_id": "electrolyte-spec",
    "separator_spec_id": "separator-spec",
    "housing_spec_id": "housing-spec",
}


def _record_from_cell_spec(
    spec: CellSpec, *, source_root: PathLike | None = None, base: str = DEFAULT_RECORD_BASE
) -> dict[str, Any]:
    """The canonical record of *spec*, its IRI minted under *base* from its natural key when it has none.

    With *source_root* (the records folder a save writes to), a spec saved
    there under the IRI the seeds of before 0.8.0 gave it keeps that IRI.
    """
    # Validate component-spec reference IRIs at the input boundary. Canonical
    # form is spec/ (IDENTIFIER_POLICY 6.1); the superseded per-family form is
    # accepted so pre-consolidation references keep loading.
    for field_name, namespace in _COMPONENT_SPEC_REF_NAMESPACES.items():
        value = getattr(spec, field_name)
        if value is not None and not _spec_iri_re(namespace).fullmatch(value):
            raise ValueError(f"{field_name} must match {record_iri_forms('spec')}.")
    # Mint / validate the canonical IRI — the one piece of canonicalization the model does not do.
    return _mint_cell_spec_record(spec, source_root=source_root, base=base)


# The checks that read only a cell spec's own values, so they can run before the
# spec has an IRI: its format, chemistry and electrode bases against the
# controlled vocabulary, a chemistry synonym that seeds the IRI as written, and
# the units of its quantities. A near miss is reported under the publisher
# policy only.
_CELL_SPEC_DRAFT_CODES = frozenset(
    {
        "semantic.controlled_value_unmapped",
        "semantic.controlled_value_superseded",
        "semantic.controlled_value_near_miss",
        "semantic.seeds_as_written",
        "semantic.unit_unmapped",
        "semantic.unit_mismatch",
    }
)


# The closing line under the findings. A session corrects the spec it holds;
# publish(force=True) rebuilds the local folder from the corrected spec.
_SESSION_FIX_HINT = (
    "To fix a value, set it on this spec before ws.save(); a new CellSpec would be saved as a second one."
)
_PUBLISH_FIX_HINT = (
    "To fix a value, correct the spec and publish again with force=True, so the folder holds the corrected spec only."
)


def _cell_spec_draft_issues(spec: CellSpec, *, policy: ValidationPolicy | str = "strict") -> list[ValidationIssue]:
    """The controlled-value and unit findings of *spec*, with no IRI minted and nothing written.

    The checks read a copy of the spec under the placeholder IRI. A spec whose
    record cannot be built yet gives no findings here; its save reports the problem.
    """
    from battinfo.validate.semantic import validate_semantic_report  # noqa: PLC0415

    draft = spec.model_copy(deep=True)
    if not draft.id:
        draft.id = TEMPLATE_CELL_SPEC_ID
    try:
        record = draft.to_record()
    except (ValueError, TypeError, AttributeError):
        return []  # not serializable yet; the save reports it
    try:
        report = validate_semantic_report(record, policy=policy)
    except Exception as exc:  # noqa: BLE001 - authoring goes on; the save validates the record
        warnings.warn(f"The check of cell spec {spec.name!r} before its save did not run: {exc!r}", stacklevel=3)
        return []
    return [issue for issue in report.issues if issue.code in _CELL_SPEC_DRAFT_CODES]


def _print_cell_spec_draft_issues(
    spec: CellSpec, *, policy: ValidationPolicy | str = "strict", fix_hint: str | None = None
) -> list[ValidationIssue]:
    """Print the controlled-value and unit findings of *spec* under its name, and return them.

    Nothing is refused: the save validates the record again under *policy*. When a
    finding is an error under it, a line says the save refuses it; *fix_hint*, when
    given, closes the findings.
    """
    issues = _cell_spec_draft_issues(spec, policy=policy)
    if issues:
        print_line(f"  Cell spec {spec.name or 'without a name'}, checked before it is saved:")
        for issue in issues:
            item = {"code": issue.code, "path": issue.path, "message": issue.message}
            print_line(f"      {issue.severity} {render_warning(item)}")
        if any(issue.severity == "error" for issue in issues):
            name = get_validation_policy(policy).name if isinstance(policy, str) else policy.name
            print_line(f"  Nothing is refused yet. The save refuses an error under the {name} policy.")
        if fix_hint:
            print_line(f"  {fix_hint}")
    return issues


def _seed_part(value: str | None, fallback: str = "") -> str:
    text = (value or "").strip()
    return text or fallback


def _seed_text_part(value: Any, fallback: str = "") -> str:
    """A free-text identity field as it enters a seed (``entities.seed_text``), else *fallback*."""
    from battinfo.entities import seed_text  # noqa: PLC0415

    return seed_text(value) or fallback


def _identity_seed(entity_kind: str, entity: Any, *, workspace_root: PathLike | None = None) -> str | None:
    """The identity seed of a record's natural key, or ``None`` when it has none (3.3).

    Seeds mirror the ``Workspace._finalize_*`` minting exactly, so a record
    authored through the workspace and the same record saved through ``save_*``
    land on the same IRI — and re-running an identical ingest is a no-op
    (``status: exists`` / ``updated`` with ``content_changed: False``) instead
    of a duplicate corpus.

    Natural keys per record type (free-text parts normalised by
    ``entities.seed_text``):
    - cell-spec:      manufacturer :: model :: format :: chemistry :: size_code,
      the chemistry as its vocabulary key (``entities.cell_spec_identity_seed``)
    - cell:           cell_spec_id :: serial_number :: batch_id :: name
    - test-protocol:  test_kind :: name :: version
    - test:           cell_instance_id :: test_kind :: protocol :: run
      (``entities.test_identity_seed``): the protocol's IRI, else its name; a
      ``Test`` names no data file, so its run is the ``started_at`` it gives,
      else its name (``entities.given_test_name``).
    - dataset:        cell_instance_id :: test_id :: locator :: name, where the
      locator is the remote access/download URL, or a local data file's path
      relative to *workspace_root* (its folder and file name outside it); see
      ``entities.dataset_locator_seed``

    A record with NO distinguishing identity at all (e.g. a cell instance with
    no serial, batch, or name) has no seed (``None``): the builders then mint a
    random uid, since two anonymous but physically distinct records must never
    silently dedup into one, and a save of an id-less record refuses it.
    """
    if entity_kind == "cell-spec":
        from battinfo.entities import cell_spec_identity_seed  # noqa: PLC0415

        if not (_seed_text_part(entity.manufacturer) or _seed_text_part(entity.model)):
            return None
        seed = cell_spec_identity_seed(
            manufacturer=entity.manufacturer,
            model=entity.model,
            format=entity.format,
            chemistry=entity.chemistry,
            size_code=entity.size_code,
        )
    elif entity_kind == "cell":
        from battinfo.entities import cell_instance_identity_seed  # noqa: PLC0415

        # Single shared identity policy for cell instances (see entities.py):
        # the workspace finalizer and both low-level save surfaces mint from it.
        shared_seed = cell_instance_identity_seed(
            cell_spec_id=entity.cell_spec_id,
            serial_number=entity.serial_number,
            batch_id=entity.batch_id,
            name=entity.name,
        )
        if shared_seed is None:
            return None
        seed = shared_seed
    elif entity_kind == "test-protocol":
        if not (_seed_text_part(entity.name) or _seed_text_part(entity.version)):
            return None
        seed = "::".join(
            [
                _seed_part(getattr(entity, "test_kind", None), "other"),
                _seed_text_part(entity.name, "test-protocol"),
                _seed_text_part(entity.version),
            ]
        )
    elif entity_kind == "test":
        from battinfo.entities import given_test_name, test_identity_seed  # noqa: PLC0415

        if not _seed_part(entity.cell_instance_id):
            return None
        protocol = getattr(entity, "protocol", None)
        protocol_name = getattr(protocol, "name", None) if protocol is not None else None
        # A title generated from the cell (C01 cycling) is not a name the caller gave;
        # the cell's labels are known here only when the test holds the Cell object.
        cell = getattr(entity, "cell", None)
        cell_labels = [getattr(cell, field, None) for field in ("name", "serial_number", "batch_id")] if cell else []
        seed = test_identity_seed(
            cell_id=entity.cell_instance_id,
            kind=getattr(entity, "test_kind", None),
            protocol_id=getattr(entity, "protocol_id", None),
            protocol_name=protocol_name,
            started_at=getattr(entity, "started_at", None),
            name=given_test_name(
                getattr(entity, "name", None),
                kind=getattr(entity, "test_kind", None),
                protocol_name=protocol_name,
                cell_labels=cell_labels,
            ),
        )
    elif entity_kind == "dataset":
        locator = dataset_locator_seed(
            access_url=entity.access_url,
            download_url=entity.download_url,
            dataset_path=entity.dataset_path,
            workspace_root=workspace_root,
        )
        if not (_seed_text_part(entity.name) or _seed_part(locator) or _seed_part(entity.test_id)):
            return None
        # The name is free text; without one, the path or URL stands in, kept as
        # a locator is (stripped only).
        name = _seed_text_part(entity.name) or _seed_part(entity.dataset_path or entity.access_url, "dataset")
        seed = "::".join(
            [
                seed_iri(_seed_part(entity.cell_instance_id, "unknown-cell")),
                seed_iri(entity.test_id or ""),
                locator,
                name,
            ]
        )
    else:  # pragma: no cover — programming error, not user input
        raise ValueError(f"No identity-minting policy for entity kind {entity_kind!r}.")
    return seed


def _identity_minted_uid(entity_kind: str, entity: Any, *, workspace_root: PathLike | None = None) -> str:
    """Mint a deterministic uid from the record's natural identity (see ``_identity_seed``);
    a random one for a record with no distinguishing identity at all."""
    from battinfo.entities import stable_uid  # noqa: PLC0415

    seed = _identity_seed(entity_kind, entity, workspace_root=workspace_root)
    return stable_uid(seed) if seed is not None else _normalized_dashed_uid(None)


def _legacy_test_seed(test: Any) -> str | None:
    """The identity seed a test had before 0.8.0, or ``None`` when it had none (no name and no protocol name)."""
    from battinfo.entities import legacy_test_identity_seed  # noqa: PLC0415

    protocol = getattr(test, "protocol", None)
    protocol_name = getattr(protocol, "name", None) if protocol is not None else None
    if not (_seed_part(test.name) or _seed_part(protocol_name)):
        return None
    return legacy_test_identity_seed(
        cell_id=test.cell_instance_id,
        kind=getattr(test, "test_kind", None),
        protocol_name=protocol_name,
        name=test.name or protocol_name or "test",
    )


def _is_same_test_run(body: Mapping[str, Any], test: Any) -> bool:
    """Whether *body*, a saved test, records the run *test* describes.

    The same cell, kind and protocol, the same start time (the run part of the
    seed for a test without data files) and the same datasets.
    """
    return (
        _seed_part(body.get("cell_id")) == _seed_part(test.cell_instance_id)
        and _seed_part(body.get("kind")) == _seed_part(getattr(test, "test_kind", None))
        and (body.get("protocol_id") or None) == (getattr(test, "protocol_id", None) or None)
        and _to_unix_time(body.get("started_at")) == _to_unix_time(getattr(test, "started_at", None))
        and sorted(map(str, body.get("dataset_ids") or []))
        == sorted(map(str, getattr(test, "dataset_ids", None) or []))
    )


def _test_minted_uid(test: Any, *, record_roots: Sequence[PathLike] = ()) -> str:
    """The uid a test without an id mints from its identity (``_identity_seed``); a random one without one.

    The test seed changed in 0.8.0. A test saved under one of *record_roots*
    with the IRI the seed of before 0.8.0 gives the same fields keeps that IRI
    when the saved test is the same run (``_is_same_test_run``) and nothing
    is saved under the new one (``entities.keep_legacy_uid``).
    """
    from battinfo.entities import keep_legacy_uid, legacy_stable_uid, saved_record_body, stable_uid  # noqa: PLC0415

    seed = _identity_seed("test", test)
    if seed is None:
        return _normalized_dashed_uid(None)
    uid = stable_uid(seed)
    legacy = _legacy_test_seed(test)
    roots = [_as_path(root) for root in record_roots]
    if legacy is None or not roots:
        return uid
    return keep_legacy_uid(
        uid,
        legacy_stable_uid(legacy),
        saved=lambda candidate: saved_record_body("test", candidate, roots),
        same_identity=lambda body: _is_same_test_run(body, test),
    )


def _cell_spec_minted_uid(spec: Any, *, source_root: PathLike | None = None) -> str:
    """The uid a cell spec without an id mints from its natural key; a random one without a key.

    A spec saved under *source_root* with the IRI the seeds of before 0.8.0
    gave the same identity keeps it (``entities.cell_spec_uid``).
    """
    from battinfo.entities import cell_spec_uid  # noqa: PLC0415

    if _identity_seed("cell-spec", spec) is None:
        return _normalized_dashed_uid(None)
    fields = {
        "manufacturer": spec.manufacturer,
        "model": spec.model,
        "format": spec.format,
        "chemistry": spec.chemistry,
        "size_code": spec.size_code,
    }
    return cell_spec_uid(fields, roots=[_as_path(source_root)] if source_root is not None else [])


def _mint_cell_spec_record(
    spec: CellSpec, *, source_root: PathLike | None = None, base: str = DEFAULT_RECORD_BASE
) -> dict[str, Any]:
    if spec.id is not None:
        if not CELL_SPEC_IRI_RE.fullmatch(spec.id):
            raise ValueError(f"cell spec id must match {record_iri_forms('spec')}.")
        if spec.uid is not None:
            _assert_id_matches_uid(spec.id, _normalized_dashed_uid(spec.uid))
        entity_id = spec.id
    else:
        dashed = (
            _normalized_dashed_uid(spec.uid)
            if spec.uid is not None
            else _cell_spec_minted_uid(spec, source_root=source_root)
        )
        entity_id = record_iri("spec", dashed, base_prefix(base))
    # Finalize a copy (mint the id, apply save-time provenance defaults) without mutating the
    # caller. source_type is schema-required, so an unprovided one takes the documented
    # category default; source_file is optional and is recorded only when the author provided
    # it — a fabricated placeholder ("manual.json") would masquerade as real provenance.
    finalized = spec.model_copy(deep=True)
    finalized.id = entity_id
    if finalized.source.type is None:
        finalized.source.type = "datasheet"
    finalized.source.retrieved_at = _resolved_retrieved_at(finalized.source.retrieved_at)
    return finalized.to_record()


def _record_from_cell_instance(instance: Cell, *, base: str = DEFAULT_RECORD_BASE) -> dict[str, Any]:
    if instance.cell_spec_id is None or not CELL_SPEC_REF_IRI_RE.fullmatch(instance.cell_spec_id):
        raise ValueError(f"cell_spec_id must match {record_iri_forms('spec', things=True)}.")
    for dataset_id in instance.dataset_ids:
        if not DATASET_IRI_RE.fullmatch(dataset_id):
            raise ValueError(f"dataset_ids entries must match {record_iri_forms('dataset')}.")
    if instance.id is not None:
        if not CELL_IRI_RE.fullmatch(instance.id):
            raise ValueError(f"cell-instance id must match {record_iri_forms('cell')}.")
        if instance.uid is not None:
            _assert_id_matches_uid(instance.id, _normalized_dashed_uid(instance.uid))
        entity_id = instance.id
    else:
        dashed = (
            _normalized_dashed_uid(instance.uid) if instance.uid is not None else _identity_minted_uid("cell", instance)
        )
        entity_id = record_iri("cell", dashed, base_prefix(base))
    # Finalize a copy (mint the id, convert timestamps, apply save-time provenance defaults).
    finalized = instance.model_copy(deep=True)
    finalized.id = entity_id
    for _time_field in ("manufactured_at", "expires_at"):
        value = getattr(finalized, _time_field)
        if value is not None:
            setattr(finalized, _time_field, _resolved_time(_time_field, value, 0))
    if finalized.source.type is None:
        finalized.source.type = "measurement"  # schema-required; documented category default
    finalized.source.retrieved_at = _resolved_retrieved_at(finalized.source.retrieved_at)
    return finalized.to_record()


# Kinds whose canonical body carries an ``identifier`` derived from the id
# ("<prefix>:<uid>"); a minted id gets the matching identifier.
_DERIVED_IDENTIFIER_PREFIX = {
    "cell-spec": "cell-spec",
    "test-protocol": "test-protocol",
    "test": "test",
    "dataset": "dataset",
}


# What a record of each kind needs for a save to mint its IRI from its natural
# key. A kind not listed here has none: its builders mint a random uid.
_NATURAL_KEY_FIELDS = {
    "cell-spec": "manufacturer or model",
    "cell": "serial_number, batch_id or name",
    "test-protocol": "name or version",
    "test": "cell_id and kind",
    "dataset": "name or access_url",
    "parameter-set": (
        "name and material_kind, material_spec_id or cell_spec_id (a claim batch), "
        "or parameters_sha256 (a parameter file)"
    ),
    "organization": "name",
    "channel": "equipment_id and index",
}


def _canonical_identity_uid(
    entity_type: str,
    body: Mapping[str, Any],
    *,
    workspace_root: PathLike | None,
    record_roots: Sequence[PathLike] = (),
) -> str | None:
    """The uid a builder would mint for this canonical record body, from the same natural key.

    Each kind is seeded exactly as its ``create_*`` / ``_record_from_*`` builder
    seeds it (see those builders), read back from the canonical field names, so a
    filled-in template saved without an id lands on the IRI the same record gets
    when built from its fields. A material or electrode spec's kind is resolved
    through the curated vocabulary, falling back to its name and product, as the
    builders resolve it. ``None`` when there is no natural key to seed
    from: the kinds whose builders mint a random uid (the component families and
    equipment), and a record whose key fields are empty. A random IRI there
    would turn every re-run of the save into a duplicate, so the save refuses it.

    A cell spec saved under one of *record_roots* with the IRI the seeds of
    before 0.8.0 gave the same identity keeps that IRI (``entities.cell_spec_uid``),
    and so does a test saved there under its earlier IRI as the same run
    (``_test_minted_uid``).
    """
    from types import SimpleNamespace  # noqa: PLC0415

    from battinfo.entities import (  # noqa: PLC0415
        cell_spec_seed_fields,
        cell_spec_uid,
        electrode_identity_seed,
        seed_text,
        stable_uid,
    )

    seed: str | None = None
    if entity_type == "cell-spec":
        fields = cell_spec_seed_fields(body)
        if not (seed_text(fields["manufacturer"]) or seed_text(fields["model"])):
            return None
        return cell_spec_uid(fields, roots=[_as_path(root) for root in record_roots])
    elif entity_type == "cell":
        seed = _identity_seed(
            "cell",
            SimpleNamespace(
                cell_spec_id=body.get("cell_spec_id"),
                serial_number=body.get("serial_number"),
                batch_id=body.get("batch_id"),
                name=body.get("name"),
            ),
        )
    elif entity_type == "test-protocol":
        seed = _identity_seed(
            "test-protocol",
            SimpleNamespace(
                name=body.get("name"),
                version=body.get("version"),
                test_kind=body.get("kind"),
            ),
        )
    elif entity_type == "test":
        test = SimpleNamespace(
            name=body.get("name"),
            cell_instance_id=body.get("cell_id"),
            test_kind=body.get("kind"),
            protocol_id=body.get("protocol_id"),
            protocol=SimpleNamespace(name=body.get("protocol_name")),
            started_at=body.get("started_at"),
            dataset_ids=body.get("dataset_ids") or [],
        )
        if _identity_seed("test", test) is None:
            return None
        return _test_minted_uid(test, record_roots=record_roots)
    elif entity_type == "dataset":
        # The about list does not say which cell and test are the dataset's primary
        # ones, and a template lists its cells and tests as related ones, which the
        # builder leaves out of the seed. They stay out here too, so a saved
        # template gets the IRI the builder gives the same template inputs.
        distributions = body.get("distributions") or []
        first = distributions[0] if distributions and isinstance(distributions[0], Mapping) else {}
        seed = _identity_seed(
            "dataset",
            SimpleNamespace(
                name=body.get("name"),
                access_url=body.get("access_url"),
                download_url=first.get("content_url"),
                dataset_path=None,
                cell_instance_id=None,
                test_id=None,
            ),
            workspace_root=workspace_root,
        )
    elif entity_type == "material-spec":
        from battinfo.api._components import (  # noqa: PLC0415
            _material_spec_identity_uid,
            _resolve_kind_or_raise,
        )

        return _material_spec_identity_uid(
            SimpleNamespace(  # type: ignore[arg-type]
                manufacturer=body.get("manufacturer"),
                product_id=body.get("product_id"),
                name=body.get("name"),
                grade=body.get("grade"),
            ),
            _resolve_kind_or_raise(body.get("kind"), body.get("name"), body.get("product_id")),
        )
    elif entity_type == "material":
        from battinfo.api._components import _material_identity_seed  # noqa: PLC0415

        lot = body.get("lot_id") or body.get("batch_id") or body.get("name")
        seed = _material_identity_seed(str(body.get("material_spec_id") or ""), lot)
    elif entity_type == "electrode-spec":
        from battinfo.api._components import (  # noqa: PLC0415
            _electrode_spec_identity_uid,
            _resolve_electrode_kind_or_raise,
        )

        return _electrode_spec_identity_uid(
            SimpleNamespace(  # type: ignore[arg-type]
                manufacturer=body.get("manufacturer"),
                processing=body.get("processing"),
                product_id=body.get("product_id"),
                name=body.get("name"),
                grade=body.get("grade"),
            ),
            _resolve_electrode_kind_or_raise(
                body.get("active_material_kind") or body.get("kind"), body.get("name"), body.get("product_id")
            ),
        )
    elif entity_type == "electrode":
        seed = electrode_identity_seed(
            electrode_spec_id=body.get("electrode_spec_id"),
            batch=body.get("batch_id") or body.get("lot_id") or body.get("name") or "",
            parent_id=body.get("parent_id"),
            piece_id=body.get("piece_id"),
        )
    elif entity_type == "parameter-set":
        # One recipe for both flavours, shared with the builder (IDENTIFIER_POLICY 6.3).
        from battinfo.api._parameters import parameter_set_uid  # noqa: PLC0415

        return parameter_set_uid(body)
    elif entity_type == "organization":
        from battinfo.api._organizations import organization_identity_seed  # noqa: PLC0415

        name = body.get("name")
        if isinstance(name, str) and seed_text(name):
            seed = organization_identity_seed(name)
    elif entity_type == "channel":
        equipment_id, index = body.get("equipment_id"), body.get("index")
        if (
            isinstance(equipment_id, str)
            and "/" in equipment_id
            and isinstance(index, int)
            and not isinstance(index, bool)
        ):
            seed = f"channel:{_iri_tail(equipment_id)[1]}:{index}"
    return stable_uid(seed) if seed is not None else None


def _unmintable_record_message(entity_type: str, record_key: str) -> str:
    """Why a record saved without an id gets none, and what to do instead."""
    fields = _NATURAL_KEY_FIELDS.get(entity_type)
    article = "an" if entity_type[:1] in "aeiou" else "a"
    give_uid = (
        "give it a uid (uid= when you build the template or the record, --uid on battinfo "
        f"template), or set {record_key}.id to the IRI it was published under"
    )
    if fields is None:
        return (
            f"Cannot save {article} {entity_type} record without an id: {entity_type} records "
            "have no natural key to mint an IRI from, and a random one would turn every re-run "
            f"of the save into a duplicate record. To save it, {give_uid}."
        )
    return (
        f"Cannot save {article} {entity_type} record without an id: fill in its {fields} so "
        f"the save can mint the IRI from them, or {give_uid}. A random IRI would turn every "
        "re-run of the save into a duplicate record."
    )


def _with_minted_id(
    doc: dict[str, Any], *, source_root: PathLike | None = None, base: str = DEFAULT_RECORD_BASE
) -> dict[str, Any]:
    """Give a canonical record saved without an ``id`` its minted IRI, under *base*.

    Templates leave the id out (an all-zero placeholder used to be written and
    everyone who saved an unedited template claimed it), so saving the filled-in
    record mints the IRI here from its natural key: ``id``, ``short_id`` and, for
    kinds that carry one, the derived ``identifier``. A record with no natural
    key (see ``_canonical_identity_uid``) is refused rather than given a random
    IRI. A record that has an id is returned unchanged. A record that
    *source_root* already holds under the other form of the minted IRI keeps
    the IRI it is saved under (``entities.held_record_iri``).
    """
    kind = kind_for_doc(doc)
    body = doc.get(kind.record_key) if kind is not None else None
    if kind is None or not isinstance(body, Mapping) or body.get("id"):
        return doc
    workspace_root = workspace_layout_root(source_root) if source_root is not None else None
    record_roots = [_as_path(source_root)] if source_root is not None else []
    uid = _canonical_identity_uid(kind.entity_type, body, workspace_root=workspace_root, record_roots=record_roots)
    if uid is None:
        raise ValueError(_unmintable_record_message(kind.entity_type, kind.record_key))
    entity_id = held_record_iri(kind.entity_type, record_iri(kind.iri_namespace, uid, base_prefix(base)), record_roots)
    minted: dict[str, Any] = {"id": entity_id, "short_id": _short_id_from_iri(entity_id)}
    prefix = _DERIVED_IDENTIFIER_PREFIX.get(kind.entity_type)
    if prefix is not None and not body.get("identifier"):
        minted["identifier"] = f"{prefix}:{uid}"
    minted.update({key: value for key, value in body.items() if key not in minted})
    return {**doc, kind.record_key: minted}


def _record_from_dataset(
    dataset: Dataset, *, workspace_root: PathLike | None = None, base: str = DEFAULT_RECORD_BASE
) -> dict[str, Any]:
    """Finalize a Dataset into its canonical record, minting the id under *base* when absent.

    *workspace_root* is the folder a local data file's path is taken relative
    to in the identity seed (see ``entities.dataset_locator_seed``)."""
    if dataset.id is not None:
        if not DATASET_IRI_RE.fullmatch(dataset.id):
            raise ValueError(f"dataset id must match {record_iri_forms('dataset')}.")
        entity_id = dataset.id
    else:
        dashed = (
            _normalized_dashed_uid(dataset.uid)
            if dataset.uid is not None
            else _identity_minted_uid("dataset", dataset, workspace_root=workspace_root)
        )
        entity_id = record_iri("dataset", dashed, base_prefix(base))

    related_cells = [*dataset.related_cell_ids, *([dataset.cell_instance_id] if dataset.cell_instance_id else [])]
    for cell_id in related_cells:
        if not CELL_IRI_RE.fullmatch(cell_id):
            raise ValueError(f"related_cell_ids entries must match {record_iri_forms('cell')}.")
    related_tests = [*dataset.related_test_ids, *([dataset.test_id] if dataset.test_id else [])]
    for test_id in related_tests:
        if not TEST_IRI_RE.fullmatch(test_id):
            raise ValueError(f"related_test_ids entries must match {record_iri_forms('test')}.")

    finalized = dataset.model_copy(deep=True)
    finalized.id = entity_id
    # Save-time canonicalization: dates default to now and convert to Unix; provenance
    # gets the schema-required source_type category default and a retrieval timestamp. The
    # model's to_record() handles the schema.org field mapping and distribution assembly.
    # published_at gets no default, since a dataset is not published by being saved.
    # ws.zenodo() sets it when a deposit is published.
    # A dataset that states when it was published but not when it was created (a new
    # version of a published record, read back with from_record) existed by then, so its
    # created_at defaults to published_at, not to now, which would fall after it. This
    # save is then a modification: without its own modified_at it takes the save time,
    # not the old publication time.
    published = (
        _resolved_time("published_at", finalized.published_at, 0) if finalized.published_at is not None else None
    )
    created_from_published = finalized.created_at is None and published is not None
    created = _resolved_time("created_at", finalized.created_at, published if published is not None else _now_unix())
    finalized.created_at = created
    finalized.modified_at = _resolved_time(
        "modified_at", finalized.modified_at, _now_unix() if created_from_published else created
    )
    finalized.published_at = published
    if finalized.source.type is None:
        finalized.source.type = "other"
    finalized.source.retrieved_at = _resolved_retrieved_at(finalized.source.retrieved_at)
    return finalized.to_record()


def _with_saved_published_at(record: dict[str, Any], source_root: PathLike) -> dict[str, Any]:
    """*record*, a dataset record that states no ``published_at``, with the one its saved record holds.

    A dataset is published once, and its ``published_at`` is the time of
    that first publication. ``ws.zenodo()`` writes it to the saved record,
    so a session that describes the dataset again, such as an authoring
    script run a second time, does not state it. The record saved under the
    same IRI in *source_root* does, and the save keeps it. A dataset
    published then existed by then, so a ``created_at`` after that time,
    which such a session stamps at its save, gives way to the saved
    ``created_at``, or to the publication time when the saved record states
    no earlier one.

    A saved ``published_at`` equal to the saved ``created_at`` is not kept.
    That is the value 0.8.0 gave every dataset at its save, which dated a
    publication that had not happened, and such a record sheds it when it
    is saved again. Without a saved record, or one that states no
    ``published_at``, *record* is returned as it is.
    """
    body = record.get("dataset")
    parsed = parse_record_iri(body.get("id")) if isinstance(body, Mapping) else None
    if not isinstance(body, Mapping) or parsed is None or body.get("published_at") is not None:
        return record
    saved = saved_record_body("dataset", parsed.uid, [_as_path(source_root)])
    published = saved.get("published_at") if saved is not None else None
    if saved is None or not isinstance(published, int) or isinstance(published, bool):
        return record
    if published == saved.get("created_at"):
        return record
    kept = {**body, "published_at": published}
    created = kept.get("created_at")
    if isinstance(created, int) and created > published:
        earlier = saved.get("created_at")
        known = isinstance(earlier, int) and not isinstance(earlier, bool) and earlier <= published
        kept["created_at"] = earlier if known else published
    return {**record, "dataset": kept}


def _record_from_test(
    test: Test, *, source_root: PathLike | None = None, base: str = DEFAULT_RECORD_BASE
) -> dict[str, Any]:
    """The canonical record of *test*, its IRI minted under *base* from its identity when it has none.

    With *source_root* (the records folder a save writes to), a test saved
    there under the IRI the seed of before 0.8.0 gave the same run keeps that
    IRI (``_test_minted_uid``).
    """
    if test.cell_instance_id is None or not CELL_IRI_RE.fullmatch(test.cell_instance_id):
        raise ValueError(f"cell_id must match {record_iri_forms('cell')}.")
    if test.protocol_id is not None and not TEST_PROTOCOL_IRI_RE.fullmatch(test.protocol_id):
        raise ValueError(f"protocol_id must match {record_iri_forms('spec')}.")
    for dataset_id in test.dataset_ids:
        if not DATASET_IRI_RE.fullmatch(dataset_id):
            raise ValueError(f"dataset_ids entries must match {record_iri_forms('dataset')}.")
    if test.id is not None:
        if not TEST_IRI_RE.fullmatch(test.id):
            raise ValueError(f"test id must match {record_iri_forms('test')}.")
        if test.uid is not None:
            _assert_id_matches_uid(test.id, _normalized_dashed_uid(test.uid))
        entity_id = test.id
    else:
        dashed = (
            _normalized_dashed_uid(test.uid)
            if test.uid is not None
            else _test_minted_uid(test, record_roots=[source_root] if source_root is not None else [])
        )
        entity_id = record_iri("test", dashed, base_prefix(base))
    # Finalize a copy (mint the id, convert timestamps, apply save-time provenance defaults).
    finalized = test.model_copy(deep=True)
    finalized.id = entity_id
    for _time_field in ("started_at", "ended_at"):
        value = getattr(finalized, _time_field)
        if value is not None:
            setattr(finalized, _time_field, _resolved_time(_time_field, value, 0))
    if finalized.source.type is None:
        finalized.source.type = "measurement"  # schema-required; documented category default
    finalized.source.retrieved_at = _resolved_retrieved_at(finalized.source.retrieved_at)
    return finalized.to_record()


def _record_from_test_protocol(spec: TestSpec, *, base: str = DEFAULT_RECORD_BASE) -> dict[str, Any]:
    if spec.id is not None:
        if not TEST_PROTOCOL_IRI_RE.fullmatch(spec.id):
            raise ValueError(f"test protocol id must match {record_iri_forms('spec')}.")
        entity_id = spec.id
    else:
        dashed = (
            _normalized_dashed_uid(spec.uid) if spec.uid is not None else _identity_minted_uid("test-protocol", spec)
        )
        entity_id = record_iri("spec", dashed, base_prefix(base))

    # The model already parses the PyBaMM-style experiment/steps authoring input into the
    # canonical `method` and computes `facets` in to_record(); the builder only mints the id
    # and applies save-time provenance defaults.
    finalized = spec.model_copy(deep=True)
    finalized.id = entity_id
    if finalized.source.type is None:
        finalized.source.type = "manual"  # schema-required; documented category default
    finalized.source.retrieved_at = _resolved_retrieved_at(finalized.source.retrieved_at)
    return finalized.to_record()


def _resolve_references_for_save(doc: dict[str, Any], source_root: Path) -> None:
    """Reference gate for the save path (default ON via ``resolve_references=True``).

    Cross-record references (``cell_spec_id``, component/material ``*_spec_id``,
    ``protocol_id``, dataset links, ...) must resolve to records that exist under
    *source_root* — a dangling reference is an error, not a silent success.
    Staged workflows that intentionally save the referencing record first can
    opt out with ``resolve_references=False``.
    """
    report = validate_references_report(doc, source_root, allow_missing=False)
    if report.ok:
        return
    raise ValueError(format_report_errors(report, prefix="Reference validation failed"))


def _compare_with_saved(existing_path: PathLike, new_doc: Mapping[str, Any]) -> tuple[bool, bool]:
    """``(content_changed, saved_copy_outdated)`` for an upsert over the record at *existing_path*.

    The saved record is read back the way 0.8.0 reads an older record: text in a
    quantity's ``value`` moves to ``value_text`` and a numeric string becomes the
    number (``migrate_quantity_values``) before the comparison, so a record saved
    with ``"2.5"`` and saved again with ``2.5`` compares as unchanged.
    ``saved_copy_outdated`` is True when that changed the saved copy, which then
    has to be rewritten although its content did not change. Volatile timestamps
    and the record's own ``id`` (see ``_strip_volatile``) are ignored; an edit to a
    nested ``id`` (a dataset link, an organisation IRI) is a change. A missing or
    unreadable file differs."""
    return _compare_with_saved_copy(existing_path, new_doc)[:2]


def _compare_with_saved_copy(existing_path: PathLike, new_doc: Mapping[str, Any]) -> tuple[bool, bool, list[str]]:
    """``_compare_with_saved`` plus the notes ``migrate_quantity_values`` gave on the saved copy."""
    from battinfo._workspace import _strip_volatile

    try:
        existing = _load_json(_as_path(existing_path))
    except (OSError, ValueError):
        return True, False, []
    migrated = copy.deepcopy(existing)
    notes = migrate_quantity_values(migrated)
    return _strip_volatile(migrated) != _strip_volatile(dict(new_doc)), migrated != existing, notes


def _record_content_differs(existing_path: PathLike, new_doc: Mapping[str, Any]) -> bool:
    """True if the record already on disk differs from *new_doc* in a meaningful way.

    Volatile timestamps and the record's own ``id`` (see ``_strip_volatile``) are ignored, so an
    idempotent re-save of unchanged content reports False and a real edit reports True, an edit
    to a nested ``id`` (a dataset link, an organisation IRI) included. The saved record is read
    the way 0.8.0 reads an older one (see ``_compare_with_saved``). A missing or unreadable
    existing file is treated as "differs" (the write is not a no-op)."""
    return _compare_with_saved(existing_path, new_doc)[0]


def save_record(
    record: dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save one canonical BattINFO resource into local source storage and optional resolver artifacts.

    Minting policy: records that arrive without an ``id``/``uid`` are minted
    deterministically from their natural identity key (see
    ``_identity_minted_uid``), so re-running an identical ingest lands on the
    existing records — use ``mode="upsert"`` (no-op re-save reports
    ``content_changed: False``) or ``duplicate_policy="return_existing"``
    for idempotent pipelines. Records with no distinguishing identity fall
    back to a random uid and never silently dedup. A canonical record saved
    without an ``id`` (a filled-in template) is minted the same way
    (``_with_minted_id``).

    A minted IRI takes ``base``: ``https://w3id.org/battinfo/id/1001/`` unless
    another is given, such as ``"https://w3id.org/battinfo/"`` for the old
    form. A record that ``source_root`` already holds keeps the IRI it is
    saved under, in either form. An ``/id/1001/`` IRI that the folder holds in
    the old form, the record's own or one the record names, is saved in the
    old form, such as when an importer runs again into a folder written
    before the switch.
    """
    mode_normalized = _validate_save_mode(mode)
    duplicate_policy_normalized = _validate_duplicate_policy(duplicate_policy)
    source_root_path = _as_path(source_root)

    doc = _load_json(_as_path(record)) if isinstance(record, (str, Path)) else record
    doc = _with_minted_id(doc, source_root=source_root_path, base=base)
    doc = _with_held_iris(doc, source_root_path)
    # A parameter file 0.8.0 saved under the whole-file fingerprint keeps its IRI (IDENTIFIER_POLICY 6.3).
    from battinfo.api._parameters import _with_saved_parameter_file  # noqa: PLC0415 - it imports this module

    doc = _with_saved_parameter_file(doc, source_root_path)
    # Warnings never stop a save: every result carries them, a bulk session counts them.
    found_warnings: list[dict[str, str]] = []
    if validate:
        found_warnings = warning_items(_validate_canonical_record(doc, policy=validation_policy))

    entity_id = _entity_id(doc)
    _, uid = _iri_tail(entity_id)
    entity_type = _logical_entity_type_from_doc(doc)
    existing = _find_record_by_id(entity_id, source_root_path)
    if existing is not None and existing[1] != entity_type:
        # Two kinds share some namespaces (dataset/ holds datasets and parameter
        # sets), so an IRI found on disk may name another kind of record. An IRI
        # names one record: never overwrite it with a record of another kind.
        raise ValueError(
            f"Cannot save this {entity_type} record: {entity_id} is already the IRI of the "
            f"{existing[1]} record at {existing[0]}. An IRI names one record, so a {entity_type} "
            f"cannot replace a {existing[1]}; give the {entity_type} its own IRI."
        )
    existing_path = existing[0] if existing is not None else None
    target_path = existing_path if existing_path is not None else _save_entity_path(entity_type, uid, source_root_path)
    if existing_path is None and target_path.exists():
        # Files are named by uid alone, while the lookup above matches the
        # full IRI. A record under another namespace with the same uid (a
        # parameter set minted under spec/ before the move to dataset/) lives
        # at this path; writing would replace it without a word. A uid is
        # never reused across namespaces (IDENTIFIER_POLICY 6.3), as the
        # registry refuses with parameter_set_uid_taken.
        try:
            held_id = _entity_id(_load_json(target_path))
        except Exception:  # noqa: BLE001 - an unreadable file is still not ours to overwrite
            held_id = None
        held_form = parse_record_iri(held_id) if held_id != entity_id and same_record(held_id, entity_id) else None
        if held_form is not None:
            # The other form of the same record, the old form beside a file of the
            # /id/1001/ form (the other way round is adopted above): the record
            # keeps the IRI it is saved under.
            raise ValueError(
                f"Cannot save {entity_id}: {target_path} already holds this record as {held_id}, "
                f"the IRI it keeps. Save it with id {held_id!r}, or mint it with "
                f"base={record_base(held_form.prefix)!r}."
            )
        if held_id != entity_id:
            held = f"the record {held_id}" if held_id else "a record that could not be read"
            raise ValueError(
                f"Cannot save {entity_id}: {target_path} already holds {held}, which has the same "
                f"uid ({uid}) under another IRI. A uid is never reused across namespaces "
                "(IDENTIFIER_POLICY 6.3). For a parameter set published under spec/, "
                "supersede_parameter_set() mints the replacement a uid of its own."
            )

    if resolve_references:
        _resolve_references_for_save(doc, source_root_path)

    # Apply any caller-supplied stamp (e.g. workspace contributor/funding) to the
    # candidate BEFORE the content comparison and write, so a byte-identical
    # re-save of an already-stamped record is correctly seen as unchanged (and is
    # not needlessly rewritten). Applying it here — rather than rewriting the file
    # after the fact — keeps the content_changed decision and the on-disk bytes in
    # agreement.
    if stamp is not None:
        stamp(doc)

    if existing_path is not None and mode_normalized == REGISTER_MODE_CREATE_ONLY:
        if duplicate_policy_normalized == DUPLICATE_POLICY_RETURN_EXISTING:
            return {
                "status": "exists",
                "id": entity_id,
                "entity_type": entity_type,
                "path": str(existing_path),
                "mode": mode_normalized,
                "published": False,
                "warnings": found_warnings,
            }
        raise ValueError(
            f"Resource already exists at {existing_path}. Use mode='upsert' or duplicate_policy='return_existing'."
        )

    operation = "updated" if existing_path is not None else "created"
    # An upsert that replaces an existing record with genuinely different content (ignoring
    # volatile timestamps) is reported explicitly, so a same-IRI overwrite is never silent —
    # the caller can surface it or choose mode='create_only' to refuse it. (A-4)
    content_changed = False
    saved_copy_outdated = False
    moved_text: list[str] = []
    if existing_path is not None and mode_normalized == REGISTER_MODE_UPSERT:
        content_changed, saved_copy_outdated, moved_text = _compare_with_saved_copy(existing_path, doc)
    payload: dict[str, Any] = {
        "status": "dry-run" if dry_run else operation,
        "id": entity_id,
        "entity_type": entity_type,
        "path": str(target_path),
        "mode": mode_normalized,
        "content_changed": content_changed,
        "published": False,
        "warnings": found_warnings,
    }

    if dry_run:
        return payload

    cache = active_record_cache(source_root_path)
    # Inside a bulk session the per-file fsync is skipped: the batch is
    # re-runnable (identical re-saves are no-ops), so a power loss is repaired
    # by re-running the ingest, not by 6 ms of fsync per record.
    #
    # An in-place upsert whose content did not change (ignoring volatile
    # timestamps) is a genuine no-op: leave the file — and its mtime — untouched
    # rather than churning identical bytes on every save. The record is still
    # registered with the bulk cache so the index is rebuilt as usual. A saved
    # copy that still holds text in a quantity's value is rewritten all the
    # same, so the file on disk validates.
    unchanged_upsert = existing_path is not None and mode_normalized == REGISTER_MODE_UPSERT and not content_changed
    if not unchanged_upsert or saved_copy_outdated:
        _write_json(target_path, doc, durable=cache is None)
    if unchanged_upsert and moved_text:
        warnings.warn(
            f"{_as_path(existing_path).name} held text in a quantity's value, which takes a number only "
            f"from 0.8.0 on: {'; '.join(moved_text)}. The saved copy was rewritten with it in value_text.",
            stacklevel=2,
        )
    if cache is not None:
        cache.record_saved(entity_id, target_path, entity_type, warnings=found_warnings)

    if publish:
        publish_result = publish_record(
            doc,
            target_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
        )
        payload["published"] = True
        payload["publish_result"] = publish_result

    return payload


def save_cell_spec(
    draft: CellSpec | dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a cell-spec from either draft payload or canonical record.

    Drafts without ``id``/``uid`` mint deterministically from the natural key
    (manufacturer :: model :: format :: chemistry :: size_code), so an identical
    re-save names the same IRI. Under the default ``mode="create_only"`` that
    re-save raises ``ValueError``, or returns ``status: "exists"`` with
    ``duplicate_policy="return_existing"``. Under ``mode="upsert"`` it writes
    nothing and reports ``content_changed: False``, and a revised datasheet
    updates the record in place. See ``save_record`` for the full minting
    policy.
    """
    from battinfo.bundle import CellSpec as CellSpecificationBundle

    if isinstance(draft, (str, Path)):
        loaded = _load_json(_as_path(draft))
        return save_cell_spec(
            loaded,
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    if isinstance(draft, Mapping) and isinstance(draft.get("cell_spec"), Mapping):
        return save_record(
            dict(draft),
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    spec = draft if isinstance(draft, CellSpecificationBundle) else CellSpecificationBundle(**dict(draft))
    record = _record_from_cell_spec(spec, source_root=source_root, base=base)
    if spec.id is None:
        record = _with_held_iri(record, source_root)
    return save_record(
        record,
        source_root=source_root,
        mode=mode,
        duplicate_policy=duplicate_policy,
        resolve_references=resolve_references,
        publish=publish,
        publish_root=publish_root,
        build_jsonld=build_jsonld,
        build_html=build_html,
        validate=validate,
        validation_policy=validation_policy,
        dry_run=dry_run,
        stamp=stamp,
        base=base,
    )


def save_cell_instance(
    draft: Cell | dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a cell-instance from either draft payload or canonical record.

    Drafts without ``id``/``uid`` mint deterministically from the natural key
    (cell_spec_id :: serial_number :: batch_id :: label), where the label is the
    serial when there is one, otherwise the name, otherwise the batch, so
    renaming a cell with a serial keeps its IRI. Instances with no serial,
    batch, or name mint randomly so distinct anonymous cells never dedup. See
    ``save_record`` for the full minting policy.
    """
    from battinfo.bundle import Cell as CellInstanceBundle

    if isinstance(draft, (str, Path)):
        loaded = _load_json(_as_path(draft))
        return save_cell_instance(
            loaded,
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    if isinstance(draft, Mapping) and isinstance(draft.get("cell_instance"), Mapping):
        return save_record(
            dict(draft),
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    instance = draft if isinstance(draft, CellInstanceBundle) else CellInstanceBundle(**dict(draft))
    record = _record_from_cell_instance(instance, base=base)
    if instance.id is None:
        record = _with_held_iri(record, source_root)
    return save_record(
        record,
        source_root=source_root,
        mode=mode,
        duplicate_policy=duplicate_policy,
        resolve_references=resolve_references,
        publish=publish,
        publish_root=publish_root,
        build_jsonld=build_jsonld,
        build_html=build_html,
        validate=validate,
        validation_policy=validation_policy,
        dry_run=dry_run,
        stamp=stamp,
        base=base,
    )


def save_dataset(
    draft: Dataset | dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a dataset record into a records folder and return what was written.

    *draft* is a :class:`battinfo.Dataset`, a dict of its fields, a canonical
    record (``{"schema_version": ..., "dataset": {...}}``) or the path of a JSON
    file holding either. A draft without an ``id`` gets an IRI minted from its
    identity (see :func:`save_record`), so saving the same dataset again lands
    on the same IRI.

    A :class:`battinfo.Dataset`, or a dict of its fields, that states no
    ``published_at`` keeps the one the record already saved under its IRI
    holds, the time the dataset was first published, with a ``created_at``
    that is not later. A saved ``published_at`` equal to the saved
    ``created_at``, which 0.8.0 wrote at every save, is not kept. A
    canonical record is saved as it is given.

    Parameters
    ----------
    source_root:
        The records folder to save into, for a workspace
        ``<root>/.battinfo/records``. References are resolved against it.
    mode:
        ``"create_only"`` (default) refuses a record whose IRI is already
        saved there; ``"upsert"`` updates it in place, and an unchanged
        re-save writes nothing and reports ``content_changed: False``.
    duplicate_policy:
        What ``"create_only"`` does with a record that already exists:
        ``"error"`` (default) raises ``ValueError``; ``"return_existing"``
        returns the saved record's id and path with ``status: "exists"``.
    resolve_references:
        ``True`` (default) requires the cells and tests in the dataset's
        ``about`` list to be saved under *source_root*, and raises
        ``ValueError`` naming each one that is not. ``False`` skips that
        check, for a dataset saved before the records it points at.
        ``series_id`` is not checked here.
    validate, validation_policy:
        Validate the record before writing it, under the named policy
        (``"default"``, ``"strict"``, ``"publisher"`` or ``"ingest"``); an
        error raises ``ValueError`` and nothing is written.
    publish, publish_root, build_jsonld, build_html:
        Also write resolver artifacts for the record under *publish_root*.
    dry_run:
        Report what would be written without writing.
    stamp:
        A function applied to the record before it is compared and written
        (the workspace uses it for funding and contributor stamps).

    Returns a dict with ``status``, ``id``, ``entity_type``, ``path``, ``mode``
    and ``published``. By status:

    - ``"created"``: a new record was written. ``content_changed`` is
      ``False``; it only describes a record that was already there.
    - ``"updated"`` (``mode="upsert"`` over a saved record):
      ``content_changed`` is ``True`` when the record differs from the saved
      one and ``False`` when it does not, in which case nothing is rewritten
      unless the saved copy holds text in a quantity's ``value``, which is
      read as ``value_text`` for the comparison and then rewritten, with a
      warning that names each text value moved (a numeric string is read as
      the number without one).
      The comparison ignores the record's own ``id``, ``uid`` and the ``created_at``,
      ``modified_at``, ``retrieved_at``, ``generated_at`` and ``imported_at``
      timestamps.
    - ``"exists"`` (``mode="create_only"`` with
      ``duplicate_policy="return_existing"``): nothing was written; ``path``
      is the saved record and there is no ``content_changed`` key.
    - ``"dry-run"``: nothing was written; ``content_changed`` is as it would
      be for the real save.

    With ``publish=True``, a ``"created"`` or ``"updated"`` result also
    carries ``publish_result`` and ``published`` is ``True``; otherwise
    ``published`` is ``False``.
    """
    from battinfo.bundle import Dataset as DatasetBundle

    if isinstance(draft, (str, Path)):
        loaded = _load_json(_as_path(draft))
        return save_dataset(
            loaded,
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    if isinstance(draft, Mapping) and isinstance(draft.get("dataset"), Mapping):
        return save_record(
            dict(draft),
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    dataset = draft if isinstance(draft, DatasetBundle) else DatasetBundle(**dict(draft))
    # Saved into a workspace's records folder, a local data file seeds the IRI by its
    # path relative to that workspace, as ws.add("test", data=...) does.
    record = _record_from_dataset(dataset, workspace_root=workspace_layout_root(source_root), base=base)
    if dataset.id is None:
        record = _with_held_iri(record, source_root)
    if dataset.published_at is None:
        record = _with_saved_published_at(record, source_root)
    return save_record(
        record,
        source_root=source_root,
        mode=mode,
        duplicate_policy=duplicate_policy,
        resolve_references=resolve_references,
        publish=publish,
        publish_root=publish_root,
        build_jsonld=build_jsonld,
        build_html=build_html,
        validate=validate,
        validation_policy=validation_policy,
        dry_run=dry_run,
        stamp=stamp,
        base=base,
    )


def save_test(
    draft: Test | dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a test from either draft payload or canonical record."""
    from battinfo.bundle import Test as TestBundle

    if isinstance(draft, (str, Path)):
        loaded = _load_json(_as_path(draft))
        return save_test(
            loaded,
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    if isinstance(draft, Mapping) and isinstance(draft.get("test"), Mapping):
        return save_record(
            dict(draft),
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    test = draft if isinstance(draft, TestBundle) else TestBundle(**dict(draft))
    record = _record_from_test(test, source_root=source_root, base=base)
    if test.id is None:
        record = _with_held_iri(record, source_root)
    return save_record(
        record,
        source_root=source_root,
        mode=mode,
        duplicate_policy=duplicate_policy,
        resolve_references=resolve_references,
        publish=publish,
        publish_root=publish_root,
        build_jsonld=build_jsonld,
        build_html=build_html,
        validate=validate,
        validation_policy=validation_policy,
        dry_run=dry_run,
        stamp=stamp,
        base=base,
    )


def save_test_spec(
    draft: TestSpec | dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a test protocol from either draft payload or canonical record."""
    from battinfo.bundle import TestSpec

    if isinstance(draft, (str, Path)):
        loaded = _load_json(_as_path(draft))
        return save_test_spec(
            loaded,
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    if isinstance(draft, Mapping) and isinstance(draft.get("test_spec"), Mapping):
        return save_record(
            dict(draft),
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            publish=publish,
            publish_root=publish_root,
            build_jsonld=build_jsonld,
            build_html=build_html,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    spec = draft if isinstance(draft, TestSpec) else TestSpec(**dict(draft))
    record = _record_from_test_protocol(spec, base=base)
    if spec.id is None:
        record = _with_held_iri(record, source_root)
    return save_record(
        record,
        source_root=source_root,
        mode=mode,
        duplicate_policy=duplicate_policy,
        resolve_references=resolve_references,
        publish=publish,
        publish_root=publish_root,
        build_jsonld=build_jsonld,
        build_html=build_html,
        validate=validate,
        validation_policy=validation_policy,
        dry_run=dry_run,
        stamp=stamp,
        base=base,
    )


def _previous_library_outputs(manifest_json: Path, output_dir: Path) -> list[Path]:
    """The JSON-LD files the previous library build wrote into ``output_dir``, as its manifest lists them.

    A listed file counts only when it is a ``.jsonld`` file directly inside
    ``output_dir``. A manifest that is missing or unreadable lists nothing.
    """
    try:
        previous = _read_json(manifest_json)
    except (OSError, ValueError):
        return []
    entries = previous.get("entries") if isinstance(previous, dict) else None
    if not isinstance(entries, list):
        return []
    folder = output_dir.resolve()
    listed: list[Path] = []
    for entry in entries:
        value = entry.get("output_jsonld") if isinstance(entry, dict) else None
        if not isinstance(value, str):
            continue
        path = Path(value)
        if path.suffix == ".jsonld" and path.is_file() and path.resolve().parent == folder:
            listed.append(path)
    return listed


def build_cell_spec_library_rdf(
    *,
    input_dir: PathLike = DEFAULT_LIBRARY_CELL_TYPES_DIR,
    output_jsonld_dir: PathLike = DEFAULT_LIBRARY_RDF_CELL_TYPES_DIR,
    aggregate_jsonld: PathLike = DEFAULT_LIBRARY_AGGREGATE_JSONLD,
    manifest_json: PathLike = DEFAULT_LIBRARY_MANIFEST_JSON,
    glob: str = "*.json",
    clean_output: bool = False,
) -> dict[str, Any]:
    """Validate reusable cell-spec specifications and build domain-battery JSON-LD artifacts.

    ``clean_output=True`` first deletes the JSON-LD files that the previous
    build listed in ``manifest_json``, so the output of a specification that
    has since been removed does not linger. It deletes nothing else, and it is
    refused (``UnsafeDeleteError``, a ``ValueError``) when
    ``output_jsonld_dir`` is, holds or lies inside ``input_dir``.
    """
    input_dir_path = _as_path(input_dir)
    output_jsonld_dir_path = _as_path(output_jsonld_dir)
    aggregate_jsonld_path = _as_path(aggregate_jsonld)
    manifest_json_path = _as_path(manifest_json)

    if not input_dir_path.exists():
        raise FileNotFoundError(f"input_dir does not exist: {input_dir_path}")
    if clean_output:
        require_apart(output_jsonld_dir_path, [input_dir_path], action="clean")

    output_jsonld_dir_path.mkdir(parents=True, exist_ok=True)
    aggregate_jsonld_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_json_path.parent.mkdir(parents=True, exist_ok=True)

    if clean_output:
        for path in _previous_library_outputs(manifest_json_path, output_jsonld_dir_path):
            path.unlink()

    descriptor_paths = sorted(
        path for path in input_dir_path.glob(glob) if path.is_file() and path.name.lower() != "readme.md"
    )

    manifest_entries: list[dict[str, Any]] = []
    aggregate_graph: list[dict[str, Any]] = []
    aggregate_context: Any = None

    for path in descriptor_paths:
        descriptor = _load_json(path)
        try:
            _validate_cell_specification(descriptor)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc

        try:
            mapped = run_mapping(descriptor, target="domain-battery")
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        out_path = output_jsonld_dir_path / f"{path.stem}.jsonld"
        _write_json(out_path, mapped)

        if aggregate_context is None and "@context" in mapped:
            aggregate_context = mapped.get("@context")

        graph_nodes = mapped.get("@graph")
        if isinstance(graph_nodes, list):
            aggregate_graph.extend([node for node in graph_nodes if isinstance(node, Mapping)])

        normalised = _cell_spec_record_to_library_format(descriptor)
        specification = normalised.get("specification", {})
        if not isinstance(specification, Mapping):
            specification = {}

        manifest_entries.append(
            {
                "source_json": str(path),
                "output_jsonld": str(out_path),
                "id": specification.get("id"),
                "manufacturer": specification.get("manufacturer"),
                "model": specification.get("model"),
                "format": specification.get("format"),
                "chemistry": specification.get("chemistry"),
            }
        )

    aggregate_payload: dict[str, Any] = {
        "@context": aggregate_context or [],
        "@graph": aggregate_graph,
    }
    manifest_payload = {
        "library_type": "battinfo-cell-spec-library",
        "entry_count": len(manifest_entries),
        "source_dir": str(input_dir_path),
        "output_jsonld_dir": str(output_jsonld_dir_path),
        "aggregate_jsonld": str(aggregate_jsonld_path),
        "entries": manifest_entries,
    }

    _write_json(aggregate_jsonld_path, aggregate_payload)
    _write_json(manifest_json_path, manifest_payload)

    return {
        "status": "ok",
        "entry_count": len(manifest_entries),
        "aggregate_jsonld": str(aggregate_jsonld_path),
        "manifest_json": str(manifest_json_path),
        "output_jsonld_dir": str(output_jsonld_dir_path),
    }


def save_library_cell_spec(
    draft: "CellSpec | dict[str, Any] | PathLike",
    *,
    library_root: PathLike = DEFAULT_LIBRARY_CELL_TYPES_DIR,
    package_root: PathLike = DEFAULT_PACKAGED_LIBRARY_CELL_TYPES_DIR,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    validate: bool = True,
    sync_packaged_copy: bool = True,
    build_rdf: bool = False,
    output_jsonld_dir: PathLike = DEFAULT_LIBRARY_RDF_CELL_TYPES_DIR,
    aggregate_jsonld: PathLike = DEFAULT_LIBRARY_AGGREGATE_JSONLD,
    manifest_json: PathLike = DEFAULT_LIBRARY_MANIFEST_JSON,
    glob: str = "*.json",
    clean_output: bool = False,
    dry_run: bool = False,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a reusable cell specification into the curated library.

    A specification without an id gets one minted under ``base``,
    ``https://w3id.org/battinfo/id/1001/`` unless another is given; one the
    library already holds keeps the IRI it is saved under.
    """
    from battinfo.bundle import CellSpec as CellSpecificationBundle

    if isinstance(draft, (str, Path)):
        loaded = _load_json(_as_path(draft))
        return save_library_cell_spec(
            loaded,
            library_root=library_root,
            package_root=package_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            validate=validate,
            sync_packaged_copy=sync_packaged_copy,
            build_rdf=build_rdf,
            output_jsonld_dir=output_jsonld_dir,
            aggregate_jsonld=aggregate_jsonld,
            manifest_json=manifest_json,
            glob=glob,
            clean_output=clean_output,
            dry_run=dry_run,
            base=base,
        )

    if isinstance(draft, CellSpecificationBundle):
        doc = draft.to_library_record()
    elif isinstance(draft, Mapping) and isinstance(draft.get("cell_spec"), Mapping):
        # Cell-type format: validate first, then normalise to the internal specification format.
        if validate:
            _validate_cell_specification(dict(draft))
        doc = _cell_spec_record_to_library_format(dict(draft))
    elif isinstance(draft, Mapping) and isinstance(draft.get("specification"), Mapping):
        doc = dict(draft)
    else:
        # Flat dict of specification fields (CLI inline options / hand-authored JSON).
        doc = _library_record_from_input(dict(draft), base=base)

    if validate and not isinstance(doc.get("specification"), Mapping):
        _validate_cell_specification(doc)

    mode_normalized = _validate_save_mode(mode)
    duplicate_policy_normalized = _validate_duplicate_policy(duplicate_policy)
    library_root_path = _as_path(library_root)
    package_root_path = _as_path(package_root)

    specification = doc.get("specification", {})
    if not isinstance(specification, Mapping):
        raise ValueError("cell specification record must contain a 'specification' object.")
    if not specification.get("id"):
        # A filled-in library template carries no id: mint it from the same natural
        # key as a cell spec (manufacturer, model, format, chemistry, size code).
        minted_iri = _library_cell_spec_iri(specification, library_root_path, base=base)
        if minted_iri is None:
            raise ValueError(_unmintable_record_message("cell-spec", "specification"))
        specification = {"id": minted_iri, **specification}
        doc = {**doc, "specification": specification}
    elif is_placeholder_iri(specification.get("id")):
        raise ValueError(
            f"{specification.get('id')} is a template placeholder, not a real IRI: every record made "
            "from an unedited template would claim it. Remove specification.id so the save mints "
            "the IRI, or set the IRI this record was published under."
        )

    entity_id = specification.get("id")
    manufacturer = specification.get("manufacturer")
    model = specification.get("model")
    if not isinstance(entity_id, str) or not CELL_SPEC_IRI_RE.fullmatch(entity_id):
        raise ValueError(f"cell specification field 'specification.id' must match {record_iri_forms('spec')}.")
    if not isinstance(manufacturer, str) or not manufacturer.strip():
        raise ValueError("cell specification field 'specification.manufacturer' must be a non-empty string.")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("cell specification field 'specification.model' must be a non-empty string.")

    expected_path = library_root_path / _library_cell_spec_filename(manufacturer, model)
    existing_path = _find_library_descriptor_path_by_id(entity_id, library_root_path)

    if expected_path.exists() and expected_path != existing_path:
        existing_at_target = _load_json(expected_path)
        existing_target_spec = existing_at_target.get("specification", {})
        existing_target_id = existing_target_spec.get("id") if isinstance(existing_target_spec, Mapping) else None
        if existing_target_id == entity_id:
            existing_path = expected_path
        else:
            raise ValueError(
                f"Library target path already exists with a different record id: {expected_path} ({existing_target_id})."
            )

    if existing_path is not None and existing_path != expected_path:
        raise ValueError(
            f"Library record already exists at {existing_path}, but this manufacturer/model maps to {expected_path}. "
            "Rename the existing file manually before updating the descriptor identity."
        )

    target_path = existing_path if existing_path is not None else expected_path
    package_path = package_root_path / target_path.name

    if existing_path is not None and mode_normalized == REGISTER_MODE_CREATE_ONLY:
        if duplicate_policy_normalized == DUPLICATE_POLICY_RETURN_EXISTING:
            return {
                "status": "exists",
                "id": entity_id,
                "entity_type": "cell-spec",
                "path": str(existing_path),
                "package_path": str(package_path) if sync_packaged_copy else None,
                "mode": mode_normalized,
                "synced_package": False,
                "built_rdf": False,
            }
        raise ValueError(
            f"Library record already exists at {existing_path}. "
            "Use mode='upsert' or duplicate_policy='return_existing'."
        )

    operation = "updated" if existing_path is not None else "created"
    payload: dict[str, Any] = {
        "status": "dry-run" if dry_run else operation,
        "id": entity_id,
        "entity_type": "cell-spec",
        "path": str(target_path),
        "package_path": str(package_path) if sync_packaged_copy else None,
        "mode": mode_normalized,
        "synced_package": False,
        "built_rdf": False,
    }

    if dry_run:
        return payload

    _write_json(target_path, doc)

    if sync_packaged_copy:
        packaged_copy = _sync_library_packaged_copy(target_path, package_root_path)
        payload["package_path"] = str(packaged_copy)
        payload["synced_package"] = True

    if build_rdf:
        rdf_result = build_cell_spec_library_rdf(
            input_dir=library_root_path,
            output_jsonld_dir=output_jsonld_dir,
            aggregate_jsonld=aggregate_jsonld,
            manifest_json=manifest_json,
            glob=glob,
            clean_output=clean_output,
        )
        payload["built_rdf"] = True
        payload["rdf_result"] = rdf_result

    return payload


def save_batch(
    *,
    source_dirs: Sequence[PathLike] = DEFAULT_PUBLISH_SOURCES,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    glob: str = "*.json",
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    publish: bool = False,
    publish_root: PathLike = ".battinfo/resolver-site",
    build_jsonld: bool = True,
    build_html: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a deterministic batch of canonical resources.

    A record without an id gets one minted under ``base`` (see :func:`save_record`).
    ``warnings_by_code`` in the result counts the validation warnings of the saved
    records per code, with the first of each.
    """
    mode_normalized = _validate_save_mode(mode)
    duplicate_policy_normalized = _validate_duplicate_policy(duplicate_policy)

    failures: list[dict[str, str]] = []
    processed = 0
    created = 0
    updated = 0
    exists = 0
    dry_run_count = 0
    record_warnings: list[list[dict[str, str]]] = []

    # One id->path scan for the whole batch instead of one per record (3.4).
    # The batch result counts the warnings, so the session does not print them.
    with bulk_save_session(_as_path(source_root), report_warnings=False):
        for src_dir in source_dirs:
            src_path = _as_path(src_dir)
            if not src_path.exists():
                continue
            for path in sorted(src_path.glob(glob)):
                processed += 1
                try:
                    payload = save_record(
                        path,
                        source_root=source_root,
                        mode=mode_normalized,
                        duplicate_policy=duplicate_policy_normalized,
                        # Per-record reference checks are deferred inside the
                        # batch (records in a set may legitimately reference
                        # each other in any order, even circularly); when
                        # resolve_references=True the COMPLETED set is
                        # link-validated below, so a dangling reference still
                        # fails the batch — just not half-way through it.
                        resolve_references=False,
                        publish=publish,
                        publish_root=publish_root,
                        build_jsonld=build_jsonld,
                        build_html=build_html,
                        validate=validate,
                        validation_policy=validation_policy,
                        dry_run=dry_run,
                        base=base,
                    )
                    status = payload.get("status")
                    record_warnings.append(payload["warnings"])
                    if status == "created":
                        created += 1
                    elif status == "updated":
                        updated += 1
                    elif status == "exists":
                        exists += 1
                    elif status == "dry-run":
                        dry_run_count += 1
                except Exception as exc:  # noqa: BLE001
                    failures.append({"file": str(path), "error": str(exc)})

    if resolve_references and validate and not dry_run:
        link_report = build_index(
            source_root=source_root,
            validate=True,
            validation_policy=validation_policy,
        )
        for failure in link_report["failures"]:
            failures.append(
                {
                    "file": str(failure["file"]),
                    "error": str(failure["error"]),
                }
            )

    return {
        "status": "ok" if not failures else "partial",
        "processed": processed,
        "created": created,
        "updated": updated,
        "exists": exists,
        "dry_run": dry_run_count,
        "failed": len(failures),
        "failures": failures,
        "warnings_by_code": warnings_by_code(record_warnings),
    }
