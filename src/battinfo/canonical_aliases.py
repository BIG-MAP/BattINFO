from __future__ import annotations

import copy
from typing import Any, Mapping

from battinfo._util import number_from_text

_CELL_TYPE_PRODUCT_TO_SNAKE = {
    "cellFormat": "cell_format",
    "positiveElectrodeBasis": "positive_electrode_basis",
    "negativeElectrodeBasis": "negative_electrode_basis",
    "sizeCode": "size_code",
    "iecCode": "iec_code",
    "countryOfOrigin": "country_of_origin",
    "datasheetRevision": "datasheet_revision",
    "productType": "product_type",
    "additionalType": "additional_type",
    "manufacturingPlace": "manufacturing_place",
    "batteryCategory": "battery_category",
    "referenceElectrode": "reference_electrode",
    "cellConfiguration": "cell_configuration",
}

_DATASET_TO_SNAKE = {
    "sameAs": "same_as",
    "additionalType": "additional_type",
    "creator": "creators",
    "funder": "funders",
    "citation": "citations",
    "measurementTechnique": "measurement_techniques",
    "measurementMethod": "measurement_methods",
    "variableMeasured": "variable_measured",
    "isAccessibleForFree": "is_accessible_for_free",
    "conditionsOfAccess": "conditions_of_access",
    "inLanguage": "in_language",
    "url": "access_url",
    "dateCreated": "created_at",
    "dateModified": "modified_at",
    "datePublished": "published_at",
    "temporalCoverage": "temporal_coverage",
    "spatialCoverage": "spatial_coverage",
    "isBasedOn": "is_based_on",
    "seriesId": "series_id",
    "includedInDataCatalog": "included_in_data_catalog",
    "mainEntity": "main_entity",
    "distribution": "distributions",
}

_AGENT_TO_SNAKE = {"sameAs": "same_as"}
# Organization records predate the snake_case migration; the camelCase keys
# stay accepted forever and normalize here on round-trip.
_ORGANIZATION_TO_SNAKE = {
    "legalName": "legal_name",
    "alternateName": "alternate_name",
    "foundingDate": "founding_date",
    "dissolutionDate": "dissolution_date",
    "parentOrganization": "parent_organization",
    "sameAs": "same_as",
}
_ORG_LOCATION_TO_SNAKE = {
    "addressCountry": "address_country",
    "addressRegion": "address_region",
    "addressLocality": "address_locality",
}
_DATA_CATALOG_TO_SNAKE = {"sameAs": "same_as"}
_VARIABLE_TO_SNAKE = {"sameAs": "same_as"}
_DISTRIBUTION_TO_SNAKE = {
    "contentUrl": "content_url",
    "archivedAt": "archived_at",
    "encodingFormat": "encoding_format",
    "contentSize": "content_size",
    "accessLevel": "access_level",
}
_TABLE_SCHEMA_TO_SNAKE = {"primaryKey": "primary_key"}
_CSVW_TABLE_TO_SNAKE = {"tableSchema": "table_schema"}
_TABLE_GROUP_TO_SNAKE = {"table": "tables"}


def record_to_snake_aliases(record: Mapping[str, Any]) -> dict[str, Any]:
    normalized = copy.deepcopy(dict(record))
    if isinstance(normalized.get("cell_spec"), Mapping):
        normalized["cell_spec"] = _map_keys(dict(normalized["cell_spec"]), _CELL_TYPE_PRODUCT_TO_SNAKE)
    if isinstance(normalized.get("dataset"), Mapping):
        normalized["dataset"] = _dataset_to_snake(dict(normalized["dataset"]))
    if isinstance(normalized.get("organization"), Mapping):
        normalized["organization"] = _organization_to_snake(dict(normalized["organization"]))
    return normalized


def _organization_to_snake(organization: dict[str, Any]) -> dict[str, Any]:
    normalized = _map_keys(organization, _ORGANIZATION_TO_SNAKE)
    if isinstance(normalized.get("location"), Mapping):
        normalized["location"] = _map_keys(dict(normalized["location"]), _ORG_LOCATION_TO_SNAKE)
    if isinstance(normalized.get("parent_organization"), Mapping):
        normalized["parent_organization"] = _map_keys(dict(normalized["parent_organization"]), _ORGANIZATION_TO_SNAKE)
    return normalized


def _map_keys(payload: dict[str, Any], mapping: Mapping[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in payload.items():
        target = mapping.get(key, key)
        # If a record carries BOTH a legacy camelCase alias and its already-migrated
        # snake_case key, they collide on the same output key. Deterministically keep
        # the canonical (snake_case) value rather than letting dict iteration order
        # decide which one wins (silent, order-dependent data loss).
        if target in out and key in mapping:
            continue  # `key` is an alias; the canonical value is already present
        out[target] = value
    return out


def _dataset_to_snake(dataset: dict[str, Any]) -> dict[str, Any]:
    normalized = _map_keys(dataset, _DATASET_TO_SNAKE)
    if isinstance(normalized.get("creators"), list):
        normalized["creators"] = [_agent_to_snake(item) for item in normalized["creators"] if isinstance(item, Mapping)]
    if isinstance(normalized.get("publisher"), Mapping):
        normalized["publisher"] = _agent_to_snake(normalized["publisher"])
    if isinstance(normalized.get("funders"), list):
        normalized["funders"] = [_agent_to_snake(item) for item in normalized["funders"] if isinstance(item, Mapping)]
    if isinstance(normalized.get("included_in_data_catalog"), Mapping):
        normalized["included_in_data_catalog"] = _data_catalog_to_snake(normalized["included_in_data_catalog"])
    if isinstance(normalized.get("citations"), list):
        normalized["citations"] = [
            copy.deepcopy(dict(item)) for item in normalized["citations"] if isinstance(item, Mapping)
        ]
    if isinstance(normalized.get("variable_measured"), list):
        normalized["variable_measured"] = [
            _variable_to_snake(item) for item in normalized["variable_measured"] if isinstance(item, Mapping)
        ]
    if isinstance(normalized.get("distributions"), list):
        normalized["distributions"] = [
            _distribution_to_snake(item) for item in normalized["distributions"] if isinstance(item, Mapping)
        ]
    if isinstance(normalized.get("main_entity"), list):
        normalized["main_entity"] = [
            _main_entity_to_snake(item) for item in normalized["main_entity"] if isinstance(item, Mapping)
        ]
    return normalized


def _agent_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    return _map_keys(dict(value), _AGENT_TO_SNAKE)


def _data_catalog_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    return _map_keys(dict(value), _DATA_CATALOG_TO_SNAKE)


def _variable_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    return _map_keys(dict(value), _VARIABLE_TO_SNAKE)


def _distribution_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    normalized = _map_keys(dict(value), _DISTRIBUTION_TO_SNAKE)
    checksum = normalized.get("checksum")
    if isinstance(checksum, Mapping):
        normalized["checksum"] = copy.deepcopy(dict(checksum))
    return normalized


def _table_schema_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    normalized = _map_keys(dict(value), _TABLE_SCHEMA_TO_SNAKE)
    columns = normalized.get("columns")
    if isinstance(columns, list):
        normalized["columns"] = [_table_column_to_snake(item) for item in columns if isinstance(item, Mapping)]
    return normalized


def _table_column_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    return _map_keys(dict(value), _VARIABLE_TO_SNAKE)


def _csvw_table_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    normalized = _map_keys(dict(value), _CSVW_TABLE_TO_SNAKE)
    table_schema = normalized.get("table_schema")
    if isinstance(table_schema, Mapping):
        normalized["table_schema"] = _table_schema_to_snake(table_schema)
    return normalized


def _main_entity_to_snake(value: Mapping[str, Any]) -> dict[str, Any]:
    normalized = _map_keys(dict(value), _TABLE_GROUP_TO_SNAKE)
    if normalized.get("type") == "Table":
        return _csvw_table_to_snake(normalized)
    tables = normalized.get("tables")
    if isinstance(tables, list):
        normalized["tables"] = [_csvw_table_to_snake(item) for item in tables if isinstance(item, Mapping)]
    return normalized


# Every key a quantity object can carry: the shared quantity module, the
# cell-spec SpecItem (unit_code, raw) and the base schema's Quantity (unit_uri).
# An object with a string ``value`` and no other keys than these is a quantity;
# a checksum ({algorithm, value}) or an identifier ({property_id, value}) is not.
_QUANTITY_KEYS = frozenset(
    {
        "value",
        "min_value",
        "max_value",
        "typical_value",
        "value_text",
        "standard_deviation",
        "sample_count",
        "unit",
        "unit_text",
        "unit_code",
        "unit_uri",
        "value_basis",
        "co_type",
        "conditions",
        "raw",
    }
)


def migrate_quantity_values(node: Any, path: str = "") -> list[str]:
    """Move text out of the quantity ``value`` fields under *node*, in place.

    Before 0.8.0 most record types accepted text in a quantity's ``value``; it
    now holds a number only, and text belongs in ``value_text``. This brings an
    older record, or any part of one, up to date as it is read back: a numeric
    string (``"2.5"``) becomes the number, and other text moves to
    ``value_text``. When ``value_text`` already holds different text, the two
    are joined, the text from ``value`` first (``"3.6-3.7; at 25 C"``), so
    nothing the record said is lost; blank text is dropped.
    Conditions maps and lists are walked as well.

    Returns one line for each text value moved or dropped, naming its path
    under *path*, for the caller to warn with; a numeric string becomes a
    number without one. Validation never calls this, so a record that still
    holds text in ``value`` fails it.
    """
    notes: list[str] = []
    _migrate_quantities(node, path, notes)
    return notes


def _migrate_quantities(node: Any, path: str, notes: list[str]) -> None:
    if isinstance(node, list):
        for index, item in enumerate(node):
            _migrate_quantities(item, f"{path}.{index}" if path else str(index), notes)
        return
    if not isinstance(node, dict):
        return
    text = node.get("value")
    if isinstance(text, str) and node.keys() <= _QUANTITY_KEYS:
        _migrate_text_value(node, text, f"{path}.value" if path else "value", notes)
    for key, child in node.items():
        if isinstance(child, (dict, list)):
            _migrate_quantities(child, f"{path}.{key}" if path else str(key), notes)


def _migrate_text_value(quantity: dict[str, Any], text: str, where: str, notes: list[str]) -> None:
    number = number_from_text(text)
    if number is not None:
        quantity["value"] = number
        return
    held = quantity.get("value_text")
    if not text.strip():
        notes.append(f"{where}: dropped the blank text {text!r}")
        target = None
    elif isinstance(held, str) and held.strip() and held != text:
        target = f"{text}; {held}"
        notes.append(f"{where}: joined the text {text!r} to value_text, which now reads {target!r}")
    else:
        notes.append(f"{where}: moved the text {text!r} to value_text")
        target = text
    # Rebuild in place so value_text takes the place value had in the object.
    items = [(key, item) for key, item in quantity.items() if key != "value_text"]
    quantity.clear()
    for key, item in items:
        if key != "value":
            quantity[key] = item
        elif target is not None:
            quantity["value_text"] = target
        elif isinstance(held, str):
            quantity["value_text"] = held


__all__ = ["migrate_quantity_values", "record_to_snake_aliases"]
