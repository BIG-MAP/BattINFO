from __future__ import annotations

import html
import json
import re
import shutil
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from battinfo._adoption import RetiredRecord, adopt_model_iris
from battinfo._deposit_files import UnsafeLocation, location_path
from battinfo._emmo_instruments import _instrument_node
from battinfo._jsonio import read_record_json as _load_json
from battinfo._jsonio import write_json as _write_json
from battinfo._util import (
    _as_path,
    _citation_doi_from_url,
    _now_iso,
    _now_unix,
    _sha256,
    file_media_type,
    file_uri_to_path,
    is_dataset_series,
    is_file_uri,
    is_real_number,
    orcid_id,
    registered_media_type,
    url_segment,
)
from battinfo.api._shared import PACKAGED_LIBRARY_CELL_SPEC_DIR
from battinfo.bundle import (
    ZENODO_CELL_RECORD_FILENAME,
    BattinfoBundle,
    Cell,
    CellSpec,
    Dataset,
    ProtocolInfo,
    ProvenanceInfo,
    Test,
    ZenodoCellRecord,
)
from battinfo.entities import (
    cell_instance_identity_seed,
    cell_spec_identity_seed,
    dataset_locator_seed,
    given_test_name,
    seed_iri,
    seed_text,
    stable_uid,
    test_identity_seed,
)
from battinfo.jsonld import dataset_series_edges, electrode_role_links, schema_checksum_terms, test_node_types
from battinfo.namespace import (
    BATTINFO_ROOT,
    DEFAULT_RECORD_BASE,
    base_prefix,
    parse_record_iri,
    record_iri,
    same_record,
)
from battinfo.validate.core import PUBLISHER_POLICY, ValidationPolicy
from battinfo.validate.publication import validate_publication_report
from battinfo.validate.pydantic import validate_json

PathLike = str | Path


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def plan_artifact_inclusion(
    records: Sequence[Mapping[str, Any]],
    workspace_root: Path,
) -> tuple[list[Path], list[str]]:
    """Decide which actionable-artifact files travel with a publication.

    Only files the user has explicitly placed inside the workspace are included.
    A remote (http/https) locator needs no upload. A local locator that does not
    resolve to a file inside *workspace_root* is NOT copied automatically — it
    yields a non-blocking warning telling the user to place the file in the
    workspace if they want it published. Returns ``(files_to_include, warnings)``.

    A locator is read as a deposit reads a data file location
    (:func:`battinfo._deposit_files.location_path`): a ``file:`` URI or a path,
    screened from its text before the file system is asked about it. A network
    path outside the workspace, or a path that goes up a folder with ``..``,
    is never looked up, and gets the warning too.
    """
    root = Path(workspace_root)
    included: list[Path] = []
    warnings_out: list[str] = []
    seen: set[str] = set()
    for record in records:
        for art in record.get("artifacts") or []:
            if not isinstance(art, Mapping):
                continue
            loc = art.get("locator")
            if not loc:
                continue
            text = str(loc)
            if text.startswith(("http://", "https://")):
                continue  # already hosted elsewhere — nothing to upload
            try:
                resolved = location_path(text, root)
            except UnsafeLocation as exc:
                warnings_out.append(
                    f"Artifact {text!r} (format {art.get('format', 'unknown')!r}) {exc.reason}, so it "
                    f"was not read and will NOT be included in the publication. Place the file under "
                    f"{root} to publish it."
                )
                continue
            if resolved is not None and resolved.is_file() and _is_within(resolved, root):
                key = resolved.resolve().as_posix()
                if key not in seen:
                    seen.add(key)
                    included.append(resolved)
            else:
                warnings_out.append(
                    f"Artifact {text!r} (format {art.get('format', 'unknown')!r}) is not in the "
                    f"workspace and will NOT be included in the publication. Place the file under "
                    f"{root} to publish it."
                )
    return included, warnings_out


# format -> (importer attribute on battinfo.interop.protocols)
_ARTIFACT_IMPORTERS: dict[str, str] = {
    "aurora-unicycler-json": "import_aurora_unicycler",
    "pybamm-experiment": "import_pybamm_experiment",
    "bmgen-jsonld": "import_bmgen_jsonld",
}
# Facet keys compared when checking the descriptive method against its artifact.
_CONFORMANCE_FACETS = ("modes", "directions", "c_rates", "voltage_window_V", "has_cv_hold", "has_rest", "has_eis")


def check_artifact_conformance(
    spec_record: Mapping[str, Any],
    workspace_root: Path,
) -> list[str]:
    """Re-derive facets from each parseable linked artifact and warn (never block)
    when the descriptive method diverges from the executable source of truth.

    Only artifacts whose format has an importer and whose file resolves inside the
    workspace are checked; everything else is silently skipped, and a locator the
    screen of :func:`battinfo._deposit_files.location_path` refuses (a network
    path outside the workspace, or a path that goes up a folder) is never looked
    up. Returns warnings."""
    from battinfo.interop import protocols as _protocols  # noqa: PLC0415

    root = Path(workspace_root)
    spec_facets = spec_record.get("facets") if isinstance(spec_record.get("facets"), Mapping) else {}
    out: list[str] = []
    for art in spec_record.get("artifacts") or []:
        if not isinstance(art, Mapping):
            continue
        importer_name = _ARTIFACT_IMPORTERS.get(art.get("format"))
        loc = art.get("locator")
        if not importer_name or not loc or str(loc).startswith(("http://", "https://")):
            continue
        try:
            resolved = location_path(str(loc), root)
        except UnsafeLocation:
            continue
        if resolved is None or not (resolved.is_file() and _is_within(resolved, root)):
            continue
        try:
            imported = getattr(_protocols, importer_name)(resolved)
            artifact_facets = imported.facets()
        except Exception as exc:  # importer failure must not block publication
            out.append(f"Artifact {loc!r} could not be parsed for conformance check: {exc}.")
            continue
        diverged = [
            k
            for k in _CONFORMANCE_FACETS
            if spec_facets.get(k) not in (None, [], {}) and spec_facets.get(k) != artifact_facets.get(k)
        ]
        if diverged:
            out.append(
                f"Descriptive method diverges from linked artifact {loc!r} on "
                f"{', '.join(diverged)} — the artifact is the executable source of truth; "
                f"regenerate the method from it or reconcile the difference."
            )
    return out


DEFAULT_CR2032_DATASHEET = Path("ENERGIZER__CR2032.pdf")
DEFAULT_CR2032_LIBRARY_SPEC = PACKAGED_LIBRARY_CELL_SPEC_DIR / "ENERGIZER__CR2032.json"
DEFAULT_CR2032_DATASET_DIRS: tuple[Path, ...] = ()
DEFAULT_PUBLISH_FILENAME = "battinfo.publish.jsonld"
DEFAULT_RO_CRATE_METADATA_FILENAME = "ro-crate-metadata.json"
DEFAULT_DATACITE_METADATA_FILENAME = "datacite-metadata.json"
DEFAULT_DCAT_EXPORT_FILENAME = "battinfo.dcat.jsonld"
DEFAULT_PUBLICATION_REPORT_FILENAME = "battinfo-publication-report.json"
DEFAULT_CR2032_REPORT_FILENAME = "cr2032-publication-report.json"
DEFAULT_REPORT_FILENAME = DEFAULT_CR2032_REPORT_FILENAME
DOMAIN_BATTERY_CONTEXT_URL = "https://w3id.org/emmo/domain/battery/context"
RO_CRATE_CONTEXT_URL = "https://w3id.org/ro/crate/1.2/context"
RO_CRATE_PROFILE_URL = "https://w3id.org/ro/crate/1.2"
OWL_CLASS_IRI = "http://www.w3.org/2002/07/owl#Class"
RDFS_SUBCLASS_OF_IRI = "http://www.w3.org/2000/01/rdf-schema#subClassOf"

PROPERTY_TYPE_MAP = {
    "diameter": "Diameter",
    "height": "Height",
    "mass": "Mass",
    "nominal_capacity": "NominalCapacity",
    "nominal_energy": "NominalEnergy",
    "typical_energy": "NominalEnergy",
    "rated_energy": "RatedEnergy",
    "nominal_voltage": "NominalVoltage",
}
UNIT_IRI_MAP = {
    "Ah": "https://qudt.org/vocab/unit/AmpereHour",
    "V": "https://qudt.org/vocab/unit/Volt",
    "g": "https://qudt.org/vocab/unit/Gram",
    "mm": "https://qudt.org/vocab/unit/MilliMetre",
}
CELL_SUBCLASS_MAP = {
    "coin": "CoinCell",
    "cylindrical": "CylindricalBattery",
    "pouch": "PouchCell",
    "prismatic": "PrismaticBattery",
}
DOI_URL_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/(10\.\S+)$", re.IGNORECASE)
DOI_LITERAL_RE = re.compile(r"^(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)$")


def _triple_count(payload: Mapping[str, Any]) -> int:
    from rdflib import Dataset as RdfDataset  # noqa: PLC0415 - deferred so `import battinfo` stays fast

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=DeprecationWarning, module="rdflib")
        dataset = RdfDataset()
        dataset.parse(data=json.dumps(payload), format="json-ld")
    return len(dataset)


def _tail_id(entity_id: str) -> str:
    return entity_id.rstrip("/").split("/")[-1]


_PUB_IRI_NAMESPACE: dict[str, str] = {
    "cell-spec": "spec",
    "cell": "cell",
    "test-protocol": "spec",
    "test": "test",
    "dataset": "dataset",
    "organization": "organization",
    "electrode": "electrode",
    "material": "material",
}


def _entity_iri(entity_type: str, seed: str, *, base: str = DEFAULT_RECORD_BASE) -> str:
    """The IRI an identity seed mints under *base*, through the shared primitive ``entities.stable_uid``."""
    namespace = _PUB_IRI_NAMESPACE.get(entity_type, entity_type)
    return record_iri(namespace, stable_uid(seed), base_prefix(base))


def _cell_specification_iri(entity_id: str, *, base: str = DEFAULT_RECORD_BASE) -> str:
    if entity_id.startswith(BATTINFO_ROOT):
        return entity_id
    return _entity_iri("cell-specification", entity_id, base=base)


def _cell_spec_iri(entity_id: str, *, base: str = DEFAULT_RECORD_BASE) -> str:
    if entity_id.startswith(BATTINFO_ROOT):
        return entity_id
    return _entity_iri("cell-spec", entity_id, base=base)


def _as_minted(iri: str) -> str:
    """*iri* unchanged: the IRI a finalizer mints is kept when no folder holds the record."""
    return iri


def _string_values(value: Any) -> list[str]:
    """Every string anywhere in *value*, a parsed JSON document."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [text for item in value.values() for text in _string_values(item)]
    if isinstance(value, list):
        return [text for item in value for text in _string_values(item)]
    return []


def _held_publication_iris(dataset_dir: Path, publish_filename: str) -> Callable[[str], str]:
    """How the records a package mints keep the IRIs a package already in *dataset_dir* gave them.

    A folder that already holds a record keeps that record's IRI (IRI ruling
    of 22 October 2026, decision 5). The returned function maps an IRI just
    minted to the other form of it, the old form or ``/id/1001/``, when the
    publication graph already written in *dataset_dir* (``publish_filename``)
    names the record under that form; otherwise it returns the IRI as minted.
    """
    path = dataset_dir / publish_filename
    if not path.is_file():
        return _as_minted
    try:
        document = _load_json(path)
    except (OSError, ValueError):
        return _as_minted
    saved: dict[tuple[str, str], list[str]] = {}
    for value in _string_values(document):
        text = value.partition("#")[0]  # a node of the record, such as its #described part
        parsed = parse_record_iri(text)
        if parsed is not None and text not in saved.get((parsed.segment, parsed.uid), []):
            saved.setdefault((parsed.segment, parsed.uid), []).append(text)

    def held(iri: str) -> str:
        parsed = parse_record_iri(iri)
        if parsed is None:
            return iri
        return next((text for text in saved.get((parsed.segment, parsed.uid), []) if same_record(text, iri)), iri)

    return held


def _with_default(value: str | None, fallback: str) -> str:
    text = (value or "").strip()
    return text or fallback


def _seed_text_or(value: Any, fallback: str) -> str:
    """A free-text identity field as it enters a seed (``entities.seed_text``), else *fallback*."""
    return seed_text(value) or fallback


def _without_none(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


def _citation_url_value(source: ProvenanceInfo) -> str | None:
    if source.citation:
        extracted = _citation_doi_from_url(source.citation)
        if extracted is not None:
            return f"https://doi.org/{extracted}"
        if DOI_LITERAL_RE.fullmatch(source.citation):
            return f"https://doi.org/{source.citation}"
        return source.citation
    return None


def _citation_doi_value(source: ProvenanceInfo) -> str | None:
    return _citation_doi_from_url(_citation_url_value(source))


def _upsert_graph_node(graph: list[dict[str, Any]], node: dict[str, Any]) -> None:
    node_id = node.get("@id")
    if not isinstance(node_id, str):
        graph.append(node)
        return
    for existing in graph:
        if existing.get("@id") == node_id:
            existing.update(node)
            return
    graph.append(node)


_SPEC_ITEM_VALUE_KEYS = ("value", "typical_value", "min_value", "max_value", "value_text")


def _quantity_to_spec_item(quantity: Any) -> dict[str, Any] | None:
    """A library property as a cell-spec SpecItem: its value keys and unit, under the same names."""
    if not isinstance(quantity, Mapping):
        return None
    out = {key: quantity[key] for key in (*_SPEC_ITEM_VALUE_KEYS, "unit") if key in quantity}
    has_value = any(key in out for key in _SPEC_ITEM_VALUE_KEYS)
    if not has_value or "unit" not in out:
        return None
    return out


def _specification_properties_to_cell_spec_specs(properties: Any) -> dict[str, Any]:
    if not isinstance(properties, Mapping):
        return {}
    out: dict[str, Any] = {}
    for key, value in properties.items():
        cleaned = _quantity_to_spec_item(value)
        if cleaned is not None:
            out[str(key)] = cleaned
    return out


class _FormatDict(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _format_template(template: str | None, context: Mapping[str, str]) -> str | None:
    if template is None:
        return None
    return template.format_map(_FormatDict({key: str(value) for key, value in context.items()})).strip()


def _append_unique(values: list[str], value: str | None) -> list[str]:
    out = list(values)
    if value is not None and value not in out:
        out.append(value)
    return out


def _path_from_file_uri(uri: str) -> Path | None:
    """The path a ``file:`` URI names (see :func:`battinfo._util.file_uri_to_path`), or ``None``."""
    return file_uri_to_path(uri) if is_file_uri(uri) else None


def _resolve_dataset_dir(dataset: Dataset) -> Path:
    if dataset.dataset_path:
        return _as_path(dataset.dataset_path)
    if dataset.access_url:
        path = _path_from_file_uri(dataset.access_url)
        if path is not None:
            return path
    raise ValueError("Dataset must define a local path via Dataset(path=...) or dataset_path before publication.")


def _discover_dataset_files(dataset_dir: Path, dataset_glob: str, publish_filename: str) -> list[Path]:
    return [
        path
        for path in sorted(dataset_dir.glob(dataset_glob))
        if path.is_file() and "battinfo" not in path.parts and path.name != publish_filename
    ]


def _distribution_entries(dataset_dir: Path, files: list[Path]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in files:
        guessed_format = file_media_type(path.name)
        entries.append(
            {
                "@type": "schema:DataDownload",
                "schema:name": path.name,
                "schema:contentUrl": path.resolve().as_uri(),
                "schema:encodingFormat": guessed_format or "application/octet-stream",
                "schema:sha256": _sha256(path),
                "schema:isPartOf": {"@id": dataset_dir.resolve().as_uri()},
            }
        )
    return entries


def _schema_distribution_node(value: Mapping[str, Any], *, part_of_id: str) -> dict[str, Any] | None:
    content_url = value.get("content_url") or value.get("contentUrl")
    encoding_format = value.get("encoding_format") or value.get("encodingFormat")
    checksum = value.get("checksum")
    if not isinstance(content_url, str) and not isinstance(encoding_format, str) and not isinstance(checksum, Mapping):
        return None
    node: dict[str, Any] = {"@type": "schema:DataDownload"}
    name = value.get("name")
    if isinstance(name, str):
        node["schema:name"] = name
    description = value.get("description")
    if isinstance(description, str):
        node["schema:description"] = description
    if isinstance(content_url, str):
        node["schema:contentUrl"] = content_url
    archived_at = value.get("archived_at") or value.get("archivedAt")
    if isinstance(archived_at, str) and archived_at:
        node["schema:archivedAt"] = archived_at
    if isinstance(encoding_format, str):
        node["schema:encodingFormat"] = registered_media_type(encoding_format)
    content_size = value.get("content_size") or value.get("contentSize")
    if isinstance(content_size, str):
        node["schema:contentSize"] = content_size
    access_level = value.get("access_level") or value.get("accessLevel")
    if isinstance(access_level, str):
        node["schema:accessLevel"] = access_level
    node["schema:isPartOf"] = {"@id": part_of_id}
    node.update(schema_checksum_terms(checksum))
    return node


def _publication_distribution_entries(dataset: Dataset, dataset_dir: Path, files: list[Path]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen_content_urls: set[str] = set()
    for item in dataset.distributions:
        node = _schema_distribution_node(item, part_of_id=dataset_dir.resolve().as_uri())
        if node is None:
            continue
        content_url = node.get("schema:contentUrl")
        if isinstance(content_url, str):
            seen_content_urls.add(content_url)
        entries.append(node)
    for node in _distribution_entries(dataset_dir, files):
        content_url = node.get("schema:contentUrl")
        if isinstance(content_url, str) and content_url in seen_content_urls:
            continue
        entries.append(node)
    return entries


def _schema_identifier_value(value: Any) -> Any:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        property_id = value.get("property_id")
        prop_value = value.get("value")
        if isinstance(property_id, str) and isinstance(prop_value, str):
            return {
                "@type": "schema:PropertyValue",
                "schema:propertyID": property_id,
                "schema:value": prop_value,
            }
        return None
    if isinstance(value, list):
        out: list[Any] = []
        for item in value:
            converted = _schema_identifier_value(item)
            if converted is not None:
                out.append(converted)
        return out or None
    return None


def _schema_agent_node(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    agent_type = value.get("type")
    if not isinstance(agent_type, str):
        agent_type = "Organization"
    if agent_type not in {"Person", "Organization"}:
        agent_type = "Organization"
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    node: dict[str, Any] = {
        "@type": f"schema:{agent_type}",
        "schema:name": name,
    }
    url = value.get("url")
    if isinstance(url, str):
        node["schema:url"] = url
    email = value.get("email")
    if isinstance(email, str):
        node["schema:email"] = email
    given_name = value.get("given_name")
    if isinstance(given_name, str):
        node["schema:givenName"] = given_name
    family_name = value.get("family_name")
    if isinstance(family_name, str):
        node["schema:familyName"] = family_name
    same_as = value.get("same_as") or value.get("sameAs")
    if isinstance(same_as, str):
        node["schema:sameAs"] = same_as
    # One affiliation, or a list of them.
    affiliations = value.get("affiliation")
    if isinstance(affiliations, Mapping):
        affiliations = [affiliations]
    if isinstance(affiliations, list):
        nested = [org for item in affiliations if (org := _schema_agent_node(item)) is not None]
        if nested:
            node["schema:affiliation"] = nested[0] if len(nested) == 1 else nested
    return node


def _schema_country_node(value: Any) -> dict[str, Any] | str | None:
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name:
        return None
    return {
        "@type": "schema:Country",
        "schema:name": name,
    }


def _schema_release_date_from_year(value: Any) -> str | None:
    if isinstance(value, int):
        return f"{value:04d}-01-01"
    return None


def _schema_data_catalog_node(value: Any) -> Any:
    if isinstance(value, str):
        return {"@id": value} if "://" in value else value
    if not isinstance(value, Mapping):
        return None
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    node: dict[str, Any] = {
        "@type": "schema:DataCatalog",
        "schema:name": name,
    }
    node_id = value.get("id")
    if isinstance(node_id, str):
        node["@id"] = node_id
    url = value.get("url")
    if isinstance(url, str):
        node["schema:url"] = url
    same_as = value.get("same_as") or value.get("sameAs")
    if isinstance(same_as, str):
        node["schema:sameAs"] = same_as
    description = value.get("description")
    if isinstance(description, str):
        node["schema:description"] = description
    return node


def _schema_citation_value(value: Any) -> Any:
    if isinstance(value, str):
        return value
    if not isinstance(value, Mapping):
        return None
    node: dict[str, Any] = {"@type": "schema:CreativeWork"}
    url = value.get("url")
    if isinstance(url, str):
        node["@id"] = url
        node["schema:url"] = url
    name = value.get("name")
    if isinstance(name, str):
        node["schema:name"] = name
    kind = value.get("kind")
    if isinstance(kind, str):
        node["schema:additionalType"] = kind
    doi = value.get("doi")
    if isinstance(doi, str):
        node["bibo:doi"] = doi
    citation_key = value.get("citation_key")
    if isinstance(citation_key, str):
        node["schema:identifier"] = citation_key
    return node


def _schema_variable_measured(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for value in values:
        name = value.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        node: dict[str, Any] = {
            "@type": "schema:PropertyValue",
            "schema:name": name,
        }
        description = value.get("description")
        if isinstance(description, str):
            node["schema:description"] = description
        unit_text = value.get("unit_text")
        if isinstance(unit_text, str):
            node["schema:unitText"] = unit_text
        same_as = value.get("same_as") or value.get("sameAs")
        if isinstance(same_as, str):
            node["schema:sameAs"] = same_as
            node["schema:propertyID"] = same_as
        out.append(node)
    return out


def _schema_table_column_node(value: Mapping[str, Any]) -> dict[str, Any] | None:
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    node: dict[str, Any] = {
        "@type": "csvw:Column",
        "csvw:name": name,
    }
    titles = value.get("titles")
    if isinstance(titles, str):
        node["csvw:titles"] = titles
    elif isinstance(titles, list):
        title_values = [item for item in titles if isinstance(item, str)]
        if title_values:
            node["csvw:titles"] = title_values
    description = value.get("description")
    if isinstance(description, str):
        node["schema:description"] = description
    datatype = value.get("datatype")
    if isinstance(datatype, str):
        node["csvw:datatype"] = datatype
    unit_text = value.get("unit_text")
    if isinstance(unit_text, str):
        node["schema:unitText"] = unit_text
    same_as = value.get("same_as") or value.get("sameAs")
    if isinstance(same_as, str):
        node["schema:sameAs"] = same_as
        node["schema:propertyID"] = same_as
    required = value.get("required")
    if isinstance(required, bool):
        node["csvw:required"] = required
    return node


def _schema_table_schema_node(value: Any) -> dict[str, Any] | str | None:
    if isinstance(value, str):
        return value
    if not isinstance(value, Mapping):
        return None
    columns = value.get("columns")
    if not isinstance(columns, list):
        return None
    column_nodes = [
        column
        for item in columns
        if isinstance(item, Mapping) and (column := _schema_table_column_node(item)) is not None
    ]
    if not column_nodes:
        return None
    node: dict[str, Any] = {
        "@type": "csvw:Schema",
        "csvw:column": column_nodes,
    }
    if isinstance(value.get("id"), str):
        node["@id"] = value["id"]
    if isinstance(value.get("name"), str):
        node["schema:name"] = value["name"]
    if isinstance(value.get("description"), str):
        node["schema:description"] = value["description"]
    primary_key = value.get("primary_key") or value.get("primaryKey")
    if isinstance(primary_key, str):
        node["csvw:primaryKey"] = primary_key
    elif isinstance(primary_key, list):
        values = [item for item in primary_key if isinstance(item, str)]
        if values:
            node["csvw:primaryKey"] = values
    return node


def _schema_main_entity_node(value: Mapping[str, Any]) -> dict[str, Any] | None:
    node_type = value.get("type")
    if isinstance(node_type, str) and ":" in node_type:
        node_type = node_type.split(":", 1)[1]
    if node_type == "Table":
        url = value.get("url")
        table_schema = value.get("table_schema") or value.get("tableSchema")
        resolved_table_schema = _schema_table_schema_node(table_schema)
        if not isinstance(url, str) or resolved_table_schema is None:
            return None
        node: dict[str, Any] = {
            "@type": "csvw:Table",
            "csvw:url": url,
            "csvw:tableSchema": resolved_table_schema,
        }
        if isinstance(value.get("id"), str):
            node["@id"] = value["id"]
        if isinstance(value.get("name"), str):
            node["schema:name"] = value["name"]
        if isinstance(value.get("description"), str):
            node["schema:description"] = value["description"]
        return node
    if node_type == "TableGroup":
        table_items = value.get("tables") or value.get("table")
        if not isinstance(table_items, list):
            return None
        tables = [
            table
            for item in table_items
            if isinstance(item, Mapping) and (table := _schema_main_entity_node(item)) is not None
        ]
        if not tables:
            return None
        node = {
            "@type": "csvw:TableGroup",
            "csvw:table": tables,
        }
        if isinstance(value.get("id"), str):
            node["@id"] = value["id"]
        if isinstance(value.get("url"), str):
            node["csvw:url"] = value["url"]
        if isinstance(value.get("name"), str):
            node["schema:name"] = value["name"]
        if isinstance(value.get("description"), str):
            node["schema:description"] = value["description"]
        return node
    return None


_SCRIPT_JSON_ESCAPES = {ord("<"): "\\u003c", ord(">"): "\\u003e", ord("&"): "\\u0026"}


def _publication_html(payload: Mapping[str, Any], *, title: str | None = None) -> str:
    graph = payload.get("@graph")
    if isinstance(graph, list):
        dataset_node = next(
            (
                node
                for node in graph
                if isinstance(node, Mapping)
                and (
                    node.get("@type") == "schema:Dataset"
                    or (isinstance(node.get("@type"), list) and "schema:Dataset" in node.get("@type"))
                )
            ),
            None,
        )
    else:
        dataset_node = payload if isinstance(payload, Mapping) else None
    doc_title = title
    if doc_title is None and isinstance(dataset_node, Mapping):
        name = dataset_node.get("schema:name")
        if isinstance(name, str):
            doc_title = name
    if doc_title is None:
        doc_title = "BattINFO Publication"
    # The JSON sits inside a <script> element, which ends at the first
    # "</script" in any record text. Writing <, > and & as JSON escapes leaves
    # every value the same for a JSON-LD reader and no markup in the page.
    payload_json = json.dumps(payload, ensure_ascii=False, indent=2).translate(_SCRIPT_JSON_ESCAPES)
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        f"  <title>{html.escape(doc_title)}</title>\n"
        '  <meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        '  <script type="application/ld+json">\n'
        f"{payload_json}\n"
        "  </script>\n"
        "</head>\n"
        "<body></body>\n"
        "</html>\n"
    )


def save_publication_html(
    payload: Mapping[str, Any] | PathLike,
    out_path: PathLike,
    *,
    title: str | None = None,
) -> Path:
    data = _load_json(_as_path(payload)) if isinstance(payload, (str, Path)) else dict(payload)
    out = _as_path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_publication_html(data, title=title), encoding="utf-8")
    return out


def _iso_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, int):
        return datetime.fromtimestamp(value, tz=timezone.utc).date().isoformat()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if len(text) >= 10:
            return text[:10]
    return None


def _publication_year(value: Any) -> str:
    iso_date = _iso_date(value)
    if iso_date is not None:
        return iso_date[:4]
    return str(datetime.now(timezone.utc).year)


def _agent_name(agent: Mapping[str, Any] | None) -> str | None:
    if not isinstance(agent, Mapping):
        return None
    name = agent.get("name") or agent.get("schema:name")
    return str(name) if isinstance(name, str) and name.strip() else None


def _agent_affiliations(agent: Mapping[str, Any]) -> list[dict[str, str]]:
    value = agent.get("affiliation")
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out: list[dict[str, str]] = []
    for item in items:
        if isinstance(item, Mapping):
            name = _agent_name(item)
            if name is not None:
                out.append({"name": name})
    return out


def _agent_same_as(agent: Mapping[str, Any]) -> str | None:
    # The models store same_as; the other two spellings are read for agents built by hand.
    value = agent.get("same_as") or agent.get("sameAs") or agent.get("schema:sameAs")
    return str(value) if isinstance(value, str) and value.strip() else None


def _datacite_creators(dataset: Dataset) -> list[dict[str, Any]]:
    creators: list[dict[str, Any]] = []
    for agent in dataset.creators:
        if not isinstance(agent, Mapping):
            continue
        name = _agent_name(agent)
        if name is None:
            continue
        creator: dict[str, Any] = {"name": name}
        same_as = _agent_same_as(agent)
        if orcid_id(same_as) is not None:
            creator["nameIdentifiers"] = [
                {
                    "nameIdentifier": same_as,
                    "nameIdentifierScheme": "ORCID",
                    "schemeUri": "https://orcid.org",
                }
            ]
        affiliations = _agent_affiliations(agent)
        if affiliations:
            creator["affiliation"] = affiliations
        creators.append(creator)
    return creators


def _datacite_publisher(dataset: Dataset) -> str:
    publisher = _agent_name(dataset.publisher) if isinstance(dataset.publisher, Mapping) else None
    return publisher or "BattINFO"


def _datacite_metadata(dataset: Dataset, *, dataset_dir: Path) -> dict[str, Any]:
    publication_year = _publication_year(dataset.published_at or dataset.created_at)
    metadata: dict[str, Any] = {
        "types": {
            "resourceType": "Battery test dataset",
            "resourceTypeGeneral": "Dataset",
        },
        "titles": [{"title": dataset.name or dataset_dir.name}],
        "creators": _datacite_creators(dataset),
        "publisher": _datacite_publisher(dataset),
        "publicationYear": publication_year,
        "url": dataset.access_url or dataset_dir.resolve().as_uri(),
    }
    if dataset.description is not None:
        metadata["descriptions"] = [{"description": dataset.description, "descriptionType": "Abstract"}]
    if dataset.license is not None:
        rights: dict[str, Any] = {"rights": dataset.license}
        if dataset.license.startswith("http://") or dataset.license.startswith("https://"):
            rights["rightsUri"] = dataset.license
        metadata["rightsList"] = [rights]
    if dataset.keywords:
        metadata["subjects"] = [{"subject": keyword} for keyword in dataset.keywords]
    if dataset.version is not None:
        metadata["version"] = dataset.version
    if dataset.data_format is not None:
        metadata["formats"] = [dataset.data_format]
    return metadata


def _publication_file_nodes(
    dataset_dir: Path, *, publish_filename: str, datacite_filename: str, dcat_filename: str | None
) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for filename, media_type in (
        (publish_filename, "application/ld+json"),
        (DEFAULT_RO_CRATE_METADATA_FILENAME, "application/ld+json"),
        (datacite_filename, "application/json"),
        (dcat_filename, "application/ld+json" if dcat_filename is not None else None),
    ):
        if filename is None or media_type is None:
            continue
        path = dataset_dir / filename
        if not path.exists():
            continue
        nodes.append(
            {
                "@id": filename,
                "@type": "File",
                "name": path.name,
                "encodingFormat": media_type,
                "contentSize": path.stat().st_size,
                "sha256": _sha256(path),
            }
        )
    return nodes


def _ro_crate_metadata(
    dataset: Dataset,
    *,
    dataset_dir: Path,
    dataset_files: list[Path],
    publish_filename: str,
    datacite_filename: str,
    dcat_filename: str | None = None,
) -> dict[str, Any]:
    has_part = [{"@id": path.relative_to(dataset_dir).as_posix()} for path in dataset_files]
    has_part.extend(
        {"@id": node["@id"]}
        for node in _publication_file_nodes(
            dataset_dir,
            publish_filename=publish_filename,
            datacite_filename=datacite_filename,
            dcat_filename=dcat_filename,
        )
    )
    root_dataset: dict[str, Any] = {
        "@id": "./",
        "@type": "Dataset",
        "name": dataset.name or dataset_dir.name,
        "description": dataset.description,
        "license": dataset.license,
        "hasPart": has_part,
    }
    if dataset.creators:
        creators = [creator for creator in dataset.creators if isinstance(creator, Mapping)]
        if creators:
            root_dataset["creator"] = creators
    if isinstance(dataset.publisher, Mapping):
        root_dataset["publisher"] = dict(dataset.publisher)
    if dataset.keywords:
        root_dataset["keywords"] = list(dataset.keywords)
    if dataset.version is not None:
        root_dataset["version"] = dataset.version

    graph: list[dict[str, Any]] = [
        {
            "@id": DEFAULT_RO_CRATE_METADATA_FILENAME,
            "@type": "CreativeWork",
            "about": {"@id": "./"},
            "conformsTo": {"@id": RO_CRATE_PROFILE_URL},
        },
        _without_none(root_dataset),
    ]
    for path in dataset_files:
        relpath = path.relative_to(dataset_dir).as_posix()
        graph.append(
            {
                "@id": relpath,
                "@type": "File",
                "name": path.name,
                "encodingFormat": file_media_type(path.name) or "application/octet-stream",
                "contentSize": path.stat().st_size,
                "sha256": _sha256(path),
            }
        )
    graph.extend(
        _publication_file_nodes(
            dataset_dir,
            publish_filename=publish_filename,
            datacite_filename=datacite_filename,
            dcat_filename=dcat_filename,
        )
    )
    return {
        "@context": RO_CRATE_CONTEXT_URL,
        "@graph": graph,
    }


def _dcat_agent_node(agent: Mapping[str, Any] | None) -> dict[str, Any] | None:
    name = _agent_name(agent)
    if name is None:
        return None
    node: dict[str, Any] = {"@type": "foaf:Agent", "foaf:name": name}
    same_as = _agent_same_as(agent) if isinstance(agent, Mapping) else None
    if same_as is not None:
        node["foaf:page"] = {"@id": same_as}
    return node


def _dcat_export(dataset: Dataset, *, dataset_dir: Path, dataset_files: list[Path]) -> dict[str, Any]:
    dataset_id = dataset.id or dataset_dir.resolve().as_uri()
    graph: list[dict[str, Any]] = []
    distribution_refs: list[dict[str, str]] = []
    for index, path in enumerate(dataset_files, start=1):
        dist_id = f"{dataset_id}#distribution-{index}"
        distribution_refs.append({"@id": dist_id})
        graph.append(
            {
                "@id": dist_id,
                "@type": "dcat:Distribution",
                "dct:title": path.name,
                "dcat:accessURL": {"@id": path.resolve().as_uri()},
                "dcat:downloadURL": {"@id": path.resolve().as_uri()},
                "dcat:mediaType": file_media_type(path.name) or "application/octet-stream",
                "dcat:byteSize": path.stat().st_size,
            }
        )
    dataset_node: dict[str, Any] = {
        "@id": dataset_id,
        "@type": "dcat:Dataset",
        "dct:title": dataset.name or dataset_dir.name,
        "dcat:landingPage": {"@id": dataset.access_url or dataset_dir.resolve().as_uri()},
        "dcat:distribution": distribution_refs,
    }
    if dataset.description is not None:
        dataset_node["dct:description"] = dataset.description
    if dataset.license is not None:
        dataset_node["dct:license"] = (
            {"@id": dataset.license} if dataset.license.startswith(("http://", "https://")) else dataset.license
        )
    if dataset.keywords:
        dataset_node["dcat:keyword"] = list(dataset.keywords)
    if dataset.created_at is not None:
        dataset_node["dct:issued"] = _iso_date(dataset.created_at)
    if dataset.modified_at is not None:
        dataset_node["dct:modified"] = _iso_date(dataset.modified_at)
    creator = _dcat_agent_node(dataset.creators[0]) if dataset.creators else None
    if creator is not None:
        dataset_node["dct:creator"] = creator
    publisher = _dcat_agent_node(dataset.publisher) if isinstance(dataset.publisher, Mapping) else None
    if publisher is not None:
        dataset_node["dct:publisher"] = publisher
    graph.insert(0, _without_none(dataset_node))
    return {
        "@context": ["https://www.w3.org/ns/dcat.jsonld", {"foaf": "http://xmlns.com/foaf/0.1/"}],
        "@graph": graph,
    }


def _dataset_jsonld_node(
    dataset: Dataset,
    files: list[Path],
    dataset_dir: Path,
    test_id: str,
    cell_id: str,
    *,
    distribution_entries: list[dict[str, Any]] | None = None,
    url_override: str | None = None,
) -> dict[str, Any]:
    about_refs = [{"@id": cell_id}, {"@id": test_id}]
    node_types = ["BatteryTestResult", "schema:Dataset"]
    if is_dataset_series(dataset.additional_type):
        node_types.append("dcat:DatasetSeries")
    node: dict[str, Any] = {
        "@id": dataset.id,
        "@type": node_types,
        "schema:identifier": _schema_identifier_value(dataset.identifier),
        "schema:name": dataset.name,
        "schema:description": dataset.description,
        "schema:url": url_override or dataset.access_url or dataset_dir.resolve().as_uri(),
        "schema:about": about_refs,
        "schema:distribution": distribution_entries
        if distribution_entries is not None
        else _publication_distribution_entries(dataset, dataset_dir, files),
    }
    if dataset.license is not None:
        node["schema:license"] = dataset.license
    if dataset.same_as:
        node["schema:sameAs"] = list(dataset.same_as)
    if dataset.additional_type:
        node["schema:additionalType"] = list(dataset.additional_type)
    if dataset.version is not None:
        node["schema:version"] = dataset.version
    if dataset.keywords:
        node["schema:keywords"] = list(dataset.keywords)
    if dataset.creators:
        creators = [creator for item in dataset.creators if (creator := _schema_agent_node(item)) is not None]
        if creators:
            node["schema:creator"] = creators
    if dataset.publisher is not None:
        publisher = _schema_agent_node(dataset.publisher)
        if publisher is not None:
            node["schema:publisher"] = publisher
    if dataset.funders:
        funders = [funder for item in dataset.funders if (funder := _schema_agent_node(item)) is not None]
        if funders:
            node["schema:funder"] = funders
    if dataset.citations:
        citations = [citation for item in dataset.citations if (citation := _schema_citation_value(item)) is not None]
        if citations:
            node["schema:citation"] = citations
    if dataset.measurement_techniques:
        node["schema:measurementTechnique"] = list(dataset.measurement_techniques)
    if dataset.measurement_methods:
        node["schema:measurementMethod"] = list(dataset.measurement_methods)
    if dataset.variable_measured:
        variable_measured = _schema_variable_measured(dataset.variable_measured)
        if variable_measured:
            node["schema:variableMeasured"] = variable_measured
    if dataset.is_accessible_for_free is not None:
        node["schema:isAccessibleForFree"] = dataset.is_accessible_for_free
    if dataset.conditions_of_access is not None:
        node["schema:conditionsOfAccess"] = dataset.conditions_of_access
    if dataset.in_language is not None:
        node["schema:inLanguage"] = dataset.in_language
    if dataset.created_at is not None:
        node["schema:dateCreated"] = dataset.created_at
    if dataset.modified_at is not None:
        node["schema:dateModified"] = dataset.modified_at
    if dataset.published_at is not None:
        node["schema:datePublished"] = dataset.published_at
    if dataset.temporal_coverage is not None:
        node["schema:temporalCoverage"] = dataset.temporal_coverage
    if dataset.spatial_coverage is not None:
        node["schema:spatialCoverage"] = dataset.spatial_coverage
    if dataset.is_based_on:
        node["schema:isBasedOn"] = list(dataset.is_based_on)
    node.update(dataset_series_edges(dataset.series_id))
    if dataset.included_in_data_catalog is not None:
        included_in_data_catalog = _schema_data_catalog_node(dataset.included_in_data_catalog)
        if included_in_data_catalog is not None:
            node["schema:includedInDataCatalog"] = included_in_data_catalog
    if dataset.main_entity:
        main_entity = [
            main_entity_node
            for item in dataset.main_entity
            if (main_entity_node := _schema_main_entity_node(item)) is not None
        ]
        if main_entity:
            node["schema:mainEntity"] = main_entity
    return _without_none(node)


def _test_jsonld_node(test_record: Mapping[str, Any], dataset_id: str) -> dict[str, Any]:
    test = test_record["test"]
    description_value = test.get("description")
    protocol_name = test.get("protocol_name")
    if description_value is None and protocol_name is not None:
        description_value = f"Protocol: {protocol_name}"
    elif description_value is not None and protocol_name is not None:
        description_value = [description_value, f"Protocol: {protocol_name}"]
    cell_ref = {"@id": test["cell_id"]}
    dataset_ref = {"@id": dataset_id}
    node: dict[str, Any] = {
        "@id": test["id"],
        "@type": test_node_types(test.get("kind")),
        "schema:identifier": test.get("identifier"),
        "schema:name": test.get("name"),
        "schema:description": description_value,
        "hasTestObject": cell_ref,
        "schema:object": cell_ref,
        "hasOutput": dataset_ref,
        "schema:result": dataset_ref,
    }
    instrument_name = test.get("instrument_name")
    if instrument_name is not None:
        equip_node = _instrument_node(instrument_name)
        node["hasTestEquipment"] = equip_node
        node["schema:instrument"] = equip_node
    if test.get("status") is not None:
        node["schema:actionStatus"] = test.get("status")
    if test.get("kind") is not None:
        node["schema:additionalType"] = test.get("kind")
    if test.get("started_at") is not None:
        node["schema:startTime"] = test["started_at"]
    return _without_none(node)


def _cell_instance_summary_node(
    cell_instance_record: Mapping[str, Any], label: str, cell_spec: CellSpec
) -> dict[str, Any]:
    inst = cell_instance_record["cell_instance"]
    type_list = ["BatteryCell", "schema:IndividualProduct"]
    subclass_term = CELL_SUBCLASS_MAP.get(cell_spec.format)
    if subclass_term is not None:
        type_list.append(subclass_term)
    node: dict[str, Any] = {
        "@id": inst["id"],
        "@type": type_list,
        "schema:identifier": inst.get("short_id"),
        "schema:name": label,
        "schema:description": "Dataset-local cell instance included in the publication graph.",
        "hasDescription": {"@id": inst["cell_spec_id"]},
        "schema:isVariantOf": {"@id": inst["cell_spec_id"]},
    }
    if inst.get("serial_number"):
        node["schema:serialNumber"] = inst["serial_number"]
    # The electrodes built into this cell. The spec is an argument here, so the
    # half-cell reading (counter electrode is also the reference) is available.
    node.update(electrode_role_links(inst, {"cell_configuration": cell_spec.cell_configuration}))
    return _without_none(node)


def _schema_source_node(source: ProvenanceInfo) -> dict[str, Any] | None:
    node: dict[str, Any] = {}
    if source.url is not None:
        node["@id"] = source.url
        node["schema:url"] = source.url
    if source.type is not None:
        node["schema:additionalType"] = source.type
    if source.name is not None:
        node["schema:name"] = source.name
    if source.file is not None:
        node["schema:identifier"] = source.file
    if source.retrieved_at is not None:
        node["schema:dateModified"] = source.retrieved_at
    if source.workflow_version is not None:
        node["schema:version"] = source.workflow_version
    if source.comment is not None:
        node["schema:description"] = source.comment
    return node or None


def _schema_citation_node(source: ProvenanceInfo) -> dict[str, Any] | None:
    citation_url = _citation_url_value(source)
    if citation_url is None:
        return None
    node: dict[str, Any] = {"@id": citation_url, "@type": "schema:CreativeWork"}
    citation_doi = _citation_doi_value(source)
    if citation_doi is not None:
        node["bibo:doi"] = citation_doi
    return node


def _cell_spec_property_node(name: str, quantity: Any) -> dict[str, Any] | None:
    if not isinstance(quantity, Mapping):
        return None
    type_name = PROPERTY_TYPE_MAP.get(name)
    if type_name is None:
        return None
    value = next(
        (quantity[key] for key in ("value", "typical_value", "max_value", "min_value") if key in quantity),
        None,
    )
    unit = quantity.get("unit")
    if value is None or not isinstance(unit, str):
        return None
    node: dict[str, Any] = {"@type": type_name}
    # hasNumberValue carries a finite real number only; text stays text.
    if is_real_number(value):
        node["hasNumericalPart"] = {"@type": "RealData", "hasNumberValue": value}
    elif isinstance(value, str) and value.strip():
        node["hasStringValue"] = value
    else:
        return None
    unit_iri = UNIT_IRI_MAP.get(unit)
    if unit_iri:
        node["hasMeasurementUnit"] = unit_iri
    elif unit:
        # Unmapped unit: emit a plain-text literal rather than a bare symbol under the @id-typed
        # hasMeasurementUnit (which would export to a cwd-relative file:// IRI). D-2.
        node["schema:unitText"] = unit
    return node


def _publication_graph(
    *,
    cell_spec: CellSpec,
    cell_specification: CellSpec | None,
    cell_instance_record: dict[str, Any],
    test_record: dict[str, Any],
    dataset_record: dict[str, Any],
    dataset: Dataset,
    dataset_dir: Path,
    dataset_files: list[Path],
    instance_label: str,
) -> dict[str, Any]:
    """Build the local single-dataset publication graph via the shared gold-standard
    builder (``AuthoringWorkspace._assemble_zenodo_jsonld``).

    All publication paths now share ONE graph builder and emit the same gold-standard
    node shapes (PROV-complete tests, EMMO quantities, typed dates, DCAT+schema.org
    dual distributions, structured conformance). The only differences here are the
    container's base URL — a local ``file://`` dataset directory with no DOI — and the
    CSVW tabular schema, re-attached below. The registry ``cell_spec`` and the library
    ``cell_specification`` describe the same entity (a BatteryCellSpecification), so a
    single spec node represents both.
    """
    import hashlib

    from battinfo.ws import AuthoringWorkspace  # local import avoids an import cycle

    # cell-spec record, with the specification's detailed properties folded into specs
    # so the shared builder emits one fully-described BatteryCellSpecification node.
    ct_record = cell_spec.to_record()
    if cell_specification is not None:
        specs = dict(ct_record.get("properties") or {})
        for key, value in cell_specification.properties.items():
            v = getattr(value, "value", None)
            if str(key) not in specs and v is not None:
                specs[str(key)] = {"value": v, "unit": getattr(value, "unit", "") or ""}
        ct_record["properties"] = specs

    # Distributions: the dataset's already-declared distributions (which may reference
    # remote/hosted URLs) PLUS the files actually present in the dataset directory.
    ds_inner = dataset_record.setdefault("dataset", {})
    declared = list(ds_inner.get("distributions") or [])
    declared_names = {Path(str(d.get("content_url") or "")).name for d in declared}
    discovered: list[dict] = []
    for f in dataset_files:
        if f.name in declared_names:
            continue  # already declared explicitly
        fmt = file_media_type(f.name) or "application/octet-stream"
        try:
            checksum = hashlib.sha256(f.read_bytes()).hexdigest()
        except OSError:
            checksum = ""
        discovered.append(
            {
                "content_url": f.name,
                "encoding_format": fmt,
                "role": "processed" if ".bdf." in f.name else "raw",
                "checksum": {"algorithm": "sha256", "value": checksum} if checksum else {},
            }
        )
    all_dists = declared + discovered
    ds_inner["distributions"] = all_dists
    # The dataset's access URL for a local directory publication is the directory itself.
    ds_inner.setdefault("access_url", dataset_dir.resolve().as_uri())

    # Files uploaded under the dataset directory (everything except already-remote URLs)
    # so the shared builder rewrites their download URLs to files_base_url; remote URLs
    # are used verbatim.
    data_filenames = [
        Path(str(d.get("content_url") or "")).name
        for d in all_dists
        if not str(d.get("content_url") or "").startswith(("http://", "https://"))
    ]

    # Forward test→dataset link the shared builder expects for provenance.
    test_record.setdefault("test", {})["dataset_ids"] = [ds_inner.get("id")]

    record_sets = {
        "cell-spec": [ct_record],
        "cell-instance": [cell_instance_record],
        "test": [test_record],
        "test-protocol": [],
        "dataset": [dataset_record],
    }

    base_uri = dataset_dir.resolve().as_uri()
    doc = AuthoringWorkspace._assemble_zenodo_jsonld(
        record_sets,
        zenodo_record_id=0,
        prereserved_doi="",  # local directory publication carries no DOI
        record_url=base_uri,
        files_base_url=base_uri,  # files live directly in the dataset directory
        data_filenames=data_filenames,
        title=dataset.name or instance_label,
        description=dataset.description or "",
    )

    # Locate the member dataset node to attach the local path's richer Dataset
    # discoverability metadata (creators, publisher, funders, citations,
    # variableMeasured, CSVW mainEntity, …). These are shaped by the existing
    # _dataset_jsonld_node helper and merged in (without overwriting what the shared
    # builder already set), so no shaping logic is duplicated.
    member_node = next((n for n in doc["@graph"] if n.get("@id") == ds_inner.get("id")), None)
    if member_node is not None:
        # Local directory publication: the member's access URL is the directory itself
        # (a file:// URL is appropriate here, unlike the hosted Zenodo paths).
        member_node.setdefault("schema:url", base_uri)
        rich = _dataset_jsonld_node(
            dataset,
            files=[],
            dataset_dir=dataset_dir,
            test_id=test_record["test"]["id"],
            cell_id=cell_instance_record["cell_instance"]["id"],
            distribution_entries=[],  # distributions already emitted by the shared builder
        )
        for key in (
            "schema:license",
            "schema:keywords",
            "schema:version",
            "schema:sameAs",
            "schema:additionalType",
            "schema:creator",
            "schema:publisher",
            "schema:funder",
            "schema:citation",
            "schema:measurementTechnique",
            "schema:measurementMethod",
            "schema:variableMeasured",
            "schema:isAccessibleForFree",
            "schema:conditionsOfAccess",
            "schema:inLanguage",
            "schema:dateCreated",
            "schema:dateModified",
            "schema:datePublished",
            "schema:temporalCoverage",
            "schema:spatialCoverage",
            "schema:isBasedOn",
            "schema:includedInDataCatalog",
        ):
            if key in rich and key not in member_node:
                member_node[key] = rich[key]

        # CSVW tabular schema (a local-publication feature), declaring the csvw prefix.
        if dataset.main_entity:
            main_entity = [node for item in dataset.main_entity if (node := _schema_main_entity_node(item)) is not None]
            if main_entity:
                ctx = doc.get("@context")
                if isinstance(ctx, dict):
                    ctx.setdefault("csvw", "http://www.w3.org/ns/csvw#")
                member_node["schema:mainEntity"] = main_entity
    return doc


def _normalize_cell_specification(
    source: CellSpec | Mapping[str, Any] | PathLike,
    *,
    datasheet_path: Path | None = None,
    base: str = DEFAULT_RECORD_BASE,
    held: Callable[[str], str] = _as_minted,
) -> CellSpec:
    """*source* as a cell specification; an id that is not an IRI seeds one minted under *base*.

    *held* maps a minted IRI to the one a folder already holds the record
    under (:func:`_held_publication_iris`).
    """
    if isinstance(source, CellSpec):
        spec = source.model_copy(deep=True)
    else:
        payload = _load_json(_as_path(source)) if isinstance(source, (str, Path)) else dict(source)
        if isinstance(payload.get("cell_spec"), Mapping):
            result = validate_json(payload, profile="cell-spec")
            if not result.ok:
                raise ValueError(f"cell specification validation failed: {'; '.join(result.errors)}")
            spec = CellSpec.from_library_record(payload)
        elif isinstance(payload.get("specification"), Mapping):
            # Internal specification-format record — bypass cell-spec schema validation.
            spec = CellSpec.from_library_record(payload)
        else:
            spec = CellSpec.from_json(payload)
    if datasheet_path is not None:
        spec.source = spec.source.model_copy(
            update={
                "type": "datasheet",
                "name": datasheet_path.name,
                "file": str(datasheet_path),
                "url": datasheet_path.resolve().as_uri(),
                "retrieved_at": _now_unix(),
            }
        )
    minted = _cell_specification_iri(spec.id, base=base)
    spec.id = minted if minted == spec.id else held(minted)
    return spec


def _normalize_cell_spec(source: CellSpec | Mapping[str, Any] | PathLike) -> CellSpec:
    if isinstance(source, CellSpec):
        return source.model_copy(deep=True)
    payload = _load_json(_as_path(source)) if isinstance(source, (str, Path)) else dict(source)
    if isinstance(payload.get("cell_spec"), Mapping):
        return CellSpec.from_record(payload)
    return CellSpec.from_json(payload)


def _build_cell_spec_from_specification(cell_specification: CellSpec, *, base: str = DEFAULT_RECORD_BASE) -> CellSpec:
    return CellSpec(
        id=_cell_spec_iri(cell_specification.id, base=base),
        name=f"{cell_specification.manufacturer} {cell_specification.model}",
        manufacturer=cell_specification.manufacturer,
        model=cell_specification.model,
        chemistry=cell_specification.chemistry,
        format=cell_specification.format,
        product_type=cell_specification.product_type,
        positive_electrode_basis=cell_specification.positive_electrode_basis,
        negative_electrode_basis=cell_specification.negative_electrode_basis,
        size_code=cell_specification.size_code,
        cell_specification_id=cell_specification.id,
        properties=_specification_properties_to_cell_spec_specs(cell_specification.properties),
        source=ProvenanceInfo(
            type=cell_specification.source.type,
            name=cell_specification.source.name,
            file=cell_specification.source.file,
            url=cell_specification.source.url,
            retrieved_at=cell_specification.source.retrieved_at,
            workflow_version=cell_specification.source.workflow_version,
            comment=cell_specification.source.comment,
        ),
        comment=["Generated from the linked CellSpec for publication packaging."],
    )


def derive_cell_spec(
    source: CellSpec | Mapping[str, Any] | PathLike,
    *,
    datasheet_path: PathLike | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> CellSpec:
    """The cell spec a cell specification describes, an IRI it lacks minted under *base*."""
    datasheet = _as_path(datasheet_path) if datasheet_path is not None else None
    normalized = _normalize_cell_specification(source, datasheet_path=datasheet, base=base)
    return _finalize_cell_spec(
        _build_cell_spec_from_specification(normalized, base=base),
        cell_specification=normalized,
        base=base,
    )


def _finalize_cell_spec(
    cell_spec: CellSpec,
    *,
    cell_specification: CellSpec | None = None,
    base: str = DEFAULT_RECORD_BASE,
    held: Callable[[str], str] = _as_minted,
) -> CellSpec:
    """A finalized copy of *cell_spec*, an IRI it lacks minted under *base*.

    *held* maps a minted IRI to the one a folder already holds the record
    under (:func:`_held_publication_iris`).
    """
    finalized = cell_spec.model_copy(deep=True)
    if finalized.id is None:
        finalized.id = held(
            _cell_spec_iri(cell_specification.id, base=base)
            if cell_specification is not None
            else _entity_iri(
                "cell-spec",
                cell_spec_identity_seed(
                    manufacturer=finalized.manufacturer,
                    model=finalized.model,
                    format=finalized.format,
                    chemistry=finalized.chemistry,
                    size_code=finalized.size_code,
                ),
                base=base,
            )
        )
    if finalized.name is None:
        finalized.name = f"{finalized.manufacturer} {finalized.model}"
    if cell_specification is not None and finalized.source == ProvenanceInfo():
        finalized.source = cell_specification.source.model_copy(deep=True)
    if cell_specification is not None and finalized.cell_specification_id is None:
        finalized.cell_specification_id = cell_specification.id
    return finalized


def _finalize_cell_instance(
    cell_instance: Cell,
    *,
    cell_spec: CellSpec,
    dataset_dir: Path,
    dataset_id: str | None = None,
    base: str = DEFAULT_RECORD_BASE,
    held: Callable[[str], str] = _as_minted,
) -> Cell:
    """A finalized copy of *cell_instance*, an IRI it lacks minted under *base* (see :func:`_finalize_cell_spec`)."""
    finalized = cell_instance.model_copy(deep=True, update={"cell_spec": None})
    if finalized.cell_spec_id is None:
        finalized.cell_spec_id = cell_spec.id
    if finalized.name is None:
        finalized.name = finalized.serial_number or finalized.batch_id or dataset_dir.name
    if finalized.id is None:
        # The cell identity every surface shares (entities.cell_instance_identity_seed):
        # the serial first, so renaming a cell that has one keeps its IRI, then the
        # name, then the batch. A cell whose serial, batch and name are all blank is
        # seeded from its dataset folder's name, as before.
        seed = cell_instance_identity_seed(
            cell_spec_id=finalized.cell_spec_id,
            serial_number=finalized.serial_number,
            batch_id=finalized.batch_id,
            name=finalized.name,
        )
        if seed is None:
            seed = "::".join(
                [
                    seed_iri(_with_default(finalized.cell_spec_id, "unknown-cell-spec")),
                    "",
                    "",
                    seed_text(dataset_dir.name),
                ]
            )
        finalized.id = held(_entity_iri("cell", seed, base=base))
    finalized.dataset_ids = _append_unique(finalized.dataset_ids, dataset_id)
    source = finalized.source.model_copy(deep=True)
    if source.type is None:
        source.type = "measurement"
    if source.url is None:
        source.url = dataset_dir.resolve().as_uri()
    if source.retrieved_at is None:
        source.retrieved_at = _now_unix()
    finalized.source = source
    return finalized


def _finalize_test(
    test: Test,
    *,
    cell_instance: Cell,
    dataset_dir: Path,
    data_locator: str,
    dataset_id: str | None = None,
    base: str = DEFAULT_RECORD_BASE,
    held: Callable[[str], str] = _as_minted,
) -> Test:
    """A finalized copy of *test*, its IRI minted under *base* from its identity when it has none.

    *data_locator* is the location of the run's data (``entities.dataset_locator_seed``),
    which tells it apart from another run of one kind on one cell
    (``entities.test_identity_seed``); ``""`` when the run has none.
    """
    finalized = test.model_copy(deep=True, update={"cell": None})
    if finalized.cell_instance_id is None:
        finalized.cell_instance_id = cell_instance.id
    protocol_name = finalized.protocol.name or "test"
    given_name = given_test_name(
        finalized.name,
        kind=finalized.test_kind,
        protocol_name=finalized.protocol.name,
        cell_labels=(cell_instance.name, cell_instance.serial_number, cell_instance.batch_id),
    )
    if finalized.name is None:
        finalized.name = f"{cell_instance.name} {protocol_name}"
    if finalized.id is None:
        # The test seed every surface shares: cell, kind, protocol (its IRI, else its
        # name) and the run, here the data's location, so the name does not enter.
        finalized.id = held(
            _entity_iri(
                "test",
                test_identity_seed(
                    cell_id=finalized.cell_instance_id,
                    kind=finalized.test_kind,
                    protocol_id=finalized.protocol_id,
                    protocol_name=finalized.protocol.name,
                    data_locator=data_locator,
                    started_at=finalized.started_at,
                    name=given_name,
                ),
                base=base,
            )
        )
    finalized.dataset_ids = _append_unique(finalized.dataset_ids, dataset_id)
    source = finalized.source.model_copy(deep=True)
    if source.type is None:
        source.type = "measurement"
    if source.url is None:
        source.url = dataset_dir.resolve().as_uri()
    if source.retrieved_at is None:
        source.retrieved_at = _now_unix()
    finalized.source = source
    return finalized


def _dataset_locator(dataset: Dataset, dataset_dir: Path) -> str:
    """The location part of a publication dataset's seed: an explicit remote URL, else the dataset folder.

    The dataset's own seed and the run part of its test's seed both take it.
    """
    return dataset_locator_seed(
        access_url=dataset.access_url or dataset_dir.resolve().as_uri(),
        download_url=dataset.download_url,
        dataset_path=dataset_dir,
    )


def _finalize_dataset(
    dataset: Dataset,
    *,
    cell_instance: Cell,
    test: Test,
    dataset_dir: Path,
    base: str = DEFAULT_RECORD_BASE,
    held: Callable[[str], str] = _as_minted,
) -> Dataset:
    """A finalized copy of *dataset*, an IRI it lacks minted under *base* (see :func:`_finalize_cell_spec`)."""
    finalized = dataset.model_copy(deep=True, update={"cell": None, "test": None})
    if finalized.dataset_path is None:
        finalized.dataset_path = str(dataset_dir)
    if finalized.access_url is None:
        finalized.access_url = dataset_dir.resolve().as_uri()
    if finalized.cell_instance_id is None:
        finalized.cell_instance_id = cell_instance.id
    if finalized.test_id is None:
        finalized.test_id = test.id
    if finalized.name is None:
        finalized.name = dataset_dir.name
    if finalized.created_at is None:
        finalized.created_at = _now_unix()
    if finalized.id is None:
        # Seeded like every other dataset IRI (the workspace and save_dataset): cell,
        # test, a locator that does not depend on where the folder sits (an explicit
        # remote URL, otherwise the folder's name; see dataset_locator_seed), and name.
        finalized.id = held(
            _entity_iri(
                "dataset",
                "::".join(
                    [
                        seed_iri(_with_default(finalized.cell_instance_id, "unknown-cell")),
                        seed_iri(finalized.test_id or ""),
                        _dataset_locator(finalized, dataset_dir),
                        _seed_text_or(finalized.name, seed_text(dataset_dir.name)),
                    ]
                ),
                base=base,
            )
        )
    source = finalized.source.model_copy(deep=True)
    if source.type is None:
        source.type = "measurement"
    if source.url is None:
        source.url = dataset_dir.resolve().as_uri()
    if source.retrieved_at is None:
        source.retrieved_at = finalized.created_at
    finalized.source = source
    return finalized


def _finalize_publication_bundle(
    *,
    cell_spec: CellSpec,
    cell_instance: Cell,
    test: Test,
    dataset: Dataset,
    cell_specification: CellSpec | None = None,
    base: str = DEFAULT_RECORD_BASE,
    publish_filename: str = DEFAULT_PUBLISH_FILENAME,
    held: Callable[[str], str] | None = None,
) -> tuple[BattinfoBundle, Path]:
    """The bundle of one publication package, the IRIs it lacks minted under *base*.

    A record the dataset folder's publication graph (*publish_filename*)
    already names keeps the IRI it has there, in either form
    (:func:`_held_publication_iris`); *held* replaces that lookup.
    """
    dataset_dir = _resolve_dataset_dir(dataset)
    if held is None:
        held = _held_publication_iris(dataset_dir, publish_filename)
    finalized_cell_spec = _finalize_cell_spec(cell_spec, cell_specification=cell_specification, base=base, held=held)
    finalized_cell_instance = _finalize_cell_instance(
        cell_instance,
        cell_spec=finalized_cell_spec,
        dataset_dir=dataset_dir,
        base=base,
        held=held,
    )
    finalized_test = _finalize_test(
        test,
        cell_instance=finalized_cell_instance,
        dataset_dir=dataset_dir,
        data_locator=_dataset_locator(dataset, dataset_dir),
        base=base,
        held=held,
    )
    finalized_dataset = _finalize_dataset(
        dataset,
        cell_instance=finalized_cell_instance,
        test=finalized_test,
        dataset_dir=dataset_dir,
        base=base,
        held=held,
    )
    finalized_cell_instance.dataset_ids = _append_unique(finalized_cell_instance.dataset_ids, finalized_dataset.id)
    finalized_test.dataset_ids = _append_unique(finalized_test.dataset_ids, finalized_dataset.id)

    bundle_name = dataset_dir.name
    return (
        BattinfoBundle(
            bundle_name=bundle_name,
            cell_spec=finalized_cell_spec,
            cell_instance=finalized_cell_instance,
            test=finalized_test,
            dataset=finalized_dataset,
            comment=["Bundle generated for dataset publication."],
        ),
        dataset_dir,
    )


def publish(
    *,
    cell_spec: CellSpec,
    cell_instance: Cell,
    test: Test,
    dataset: Dataset,
    cell_specification: CellSpec | Mapping[str, Any] | PathLike | None = None,
    datasheet_path: PathLike | None = None,
    publish_filename: str = DEFAULT_PUBLISH_FILENAME,
    html_filename: str = "index.html",
    dataset_glob: str = "**/*",
    emit_bundle_dir: bool = False,
    emit_html_page: bool = False,
    emit_ro_crate_metadata: bool = True,
    emit_datacite_metadata: bool = True,
    emit_dcat_export: bool = False,
    ro_crate_filename: str = DEFAULT_RO_CRATE_METADATA_FILENAME,
    datacite_filename: str = DEFAULT_DATACITE_METADATA_FILENAME,
    dcat_filename: str = DEFAULT_DCAT_EXPORT_FILENAME,
    validation_policy: ValidationPolicy | str = PUBLISHER_POLICY,
    base: str = DEFAULT_RECORD_BASE,
    registry_url: str | None = None,
    allow_unchecked_iris: bool = False,
    checked_iris: Mapping[str, str | RetiredRecord] | None = None,
) -> dict[str, Any]:
    """Build the publication package of one cell spec, cell, test and dataset folder.

    A record without an IRI gets one minted under ``base``:
    ``https://w3id.org/battinfo/id/1001/`` unless another is given, such as
    ``"https://w3id.org/battinfo/"`` for the old form. A record that the
    dataset folder's publication graph already names keeps the IRI it has
    there.

    The package is built on this machine and asks no registry, unless it is
    given one: ``registry_url``, else ``BATTINFO_REGISTRY_URL``. Then a record
    that registry already holds in the old form keeps that IRI (``adopted`` in
    the result lists it), and a registry that cannot be asked raises
    ``UncheckedIrisError`` unless ``allow_unchecked_iris=True``. A record it
    holds as superseded or withdrawn raises ``RetiredIrisError``, whatever
    ``allow_unchecked_iris`` says. *checked_iris* maps IRIs already looked up
    in that registry to the IRI to use for each, or to the ``RetiredRecord``
    that stops it.
    """
    datasheet = _as_path(datasheet_path) if datasheet_path is not None else None
    if datasheet is not None and not datasheet.exists():
        raise FileNotFoundError(f"datasheet does not exist: {datasheet}")

    held = _held_publication_iris(_resolve_dataset_dir(dataset), publish_filename)
    normalized_cell_specification = (
        _normalize_cell_specification(cell_specification, datasheet_path=datasheet, base=base, held=held)
        if cell_specification is not None
        else None
    )
    if (
        normalized_cell_specification is not None
        and cell_spec.id is not None
        and cell_spec.id != _cell_spec_iri(normalized_cell_specification.id, base=base)
    ):
        raise ValueError(
            "cell_spec.id must match the class IRI derived from cell_specification.id when both are provided."
        )

    bundle, dataset_dir = _finalize_publication_bundle(
        cell_spec=cell_spec,
        cell_instance=cell_instance,
        test=test,
        dataset=dataset,
        cell_specification=normalized_cell_specification,
        base=base,
        held=held,
    )
    if not dataset_dir.exists():
        raise FileNotFoundError(f"dataset_dir does not exist: {dataset_dir}")
    # One record, one IRI: a record the registry already holds in the old form
    # keeps that IRI in the package (IRI ruling, decision 5).
    adopted = adopt_model_iris(
        [bundle, *([normalized_cell_specification] if normalized_cell_specification is not None else [])],
        registry_url=registry_url,
        action="publish()",
        allow_unchecked_iris=allow_unchecked_iris,
        answers=dict(checked_iris or {}),
    )

    dataset_files = _discover_dataset_files(dataset_dir, dataset_glob, publish_filename)
    publish_payload = _publication_graph(
        cell_spec=bundle.cell_spec,
        cell_specification=normalized_cell_specification,
        cell_instance_record=bundle.cell_instance.to_record(),
        test_record=bundle.test.to_record(),
        dataset_record=bundle.dataset.to_record(),
        dataset=bundle.dataset,
        dataset_dir=dataset_dir,
        dataset_files=dataset_files,
        instance_label=bundle.cell_instance.name or dataset_dir.name,
    )
    validation = validate_publication_report(publish_payload, policy=validation_policy)
    if not validation.ok:
        raise ValueError(f"Publication validation failed: {'; '.join(validation.render_errors())}")
    publish_path = dataset_dir / publish_filename
    _write_json(publish_path, publish_payload)

    datacite_path = None
    if emit_datacite_metadata:
        datacite_path = dataset_dir / datacite_filename
        _write_json(datacite_path, _datacite_metadata(bundle.dataset, dataset_dir=dataset_dir))

    dcat_path = None
    if emit_dcat_export:
        dcat_path = dataset_dir / dcat_filename
        _write_json(dcat_path, _dcat_export(bundle.dataset, dataset_dir=dataset_dir, dataset_files=dataset_files))

    ro_crate_path = None
    if emit_ro_crate_metadata:
        ro_crate_path = dataset_dir / ro_crate_filename
        _write_json(
            ro_crate_path,
            _ro_crate_metadata(
                bundle.dataset,
                dataset_dir=dataset_dir,
                dataset_files=dataset_files,
                publish_filename=publish_filename,
                datacite_filename=datacite_filename,
                dcat_filename=dcat_filename if emit_dcat_export else None,
            ),
        )

    result = {
        "status": "ok",
        "generated_at": _now_iso(),
        "dataset_dir": str(dataset_dir),
        "dataset_files": [str(path) for path in dataset_files],
        "publish_path": str(publish_path),
        "triple_count": _triple_count(publish_payload),
        "cell_spec_id": bundle.cell_spec.id,
        "cell_instance_id": bundle.cell_instance.id,
        "test_id": bundle.test.id,
        "dataset_id": bundle.dataset.id,
        "ro_crate_path": str(ro_crate_path) if ro_crate_path is not None else None,
        "datacite_metadata_path": str(datacite_path) if datacite_path is not None else None,
        "dcat_export_path": str(dcat_path) if dcat_path is not None else None,
        "adopted": adopted,
    }
    if emit_html_page:
        html_path = save_publication_html(
            publish_payload,
            dataset_dir / html_filename,
            title=bundle.dataset.name or bundle.bundle_name,
        )
        result["html_path"] = str(html_path)
    if normalized_cell_specification is not None:
        result["cell_specification_id"] = normalized_cell_specification.id
    if emit_bundle_dir:
        bundle_with_spec = (
            bundle.model_copy(update={"cell_specification": normalized_cell_specification})
            if normalized_cell_specification is not None
            else bundle
        )
        bundle_dir = bundle_with_spec.to_directory(dataset_dir / "battinfo")
        result["bundle_dir"] = str(bundle_dir)
        result["bundle_manifest_path"] = str(bundle_dir / "bundle.json")
    return result


def build_publication_package(
    *,
    cell_spec: CellSpec,
    cell_instance: Cell,
    test: Test,
    dataset: Dataset,
    cell_specification: CellSpec | Mapping[str, Any] | PathLike | None = None,
    datasheet_path: PathLike | None = None,
    publish_filename: str = DEFAULT_PUBLISH_FILENAME,
    html_filename: str = "index.html",
    dataset_glob: str = "**/*",
    emit_bundle_dir: bool = False,
    emit_html_page: bool = False,
    emit_ro_crate_metadata: bool = True,
    emit_datacite_metadata: bool = True,
    emit_dcat_export: bool = False,
    ro_crate_filename: str = DEFAULT_RO_CRATE_METADATA_FILENAME,
    datacite_filename: str = DEFAULT_DATACITE_METADATA_FILENAME,
    dcat_filename: str = DEFAULT_DCAT_EXPORT_FILENAME,
    validation_policy: ValidationPolicy | str = PUBLISHER_POLICY,
    base: str = DEFAULT_RECORD_BASE,
    registry_url: str | None = None,
    allow_unchecked_iris: bool = False,
) -> dict[str, Any]:
    """Preferred name for locally building a publication package on disk (see :func:`publish`)."""

    return publish(
        cell_spec=cell_spec,
        cell_instance=cell_instance,
        test=test,
        dataset=dataset,
        cell_specification=cell_specification,
        datasheet_path=datasheet_path,
        publish_filename=publish_filename,
        html_filename=html_filename,
        dataset_glob=dataset_glob,
        emit_bundle_dir=emit_bundle_dir,
        emit_html_page=emit_html_page,
        emit_ro_crate_metadata=emit_ro_crate_metadata,
        emit_datacite_metadata=emit_datacite_metadata,
        emit_dcat_export=emit_dcat_export,
        ro_crate_filename=ro_crate_filename,
        datacite_filename=datacite_filename,
        dcat_filename=dcat_filename,
        validation_policy=validation_policy,
        base=base,
        registry_url=registry_url,
        allow_unchecked_iris=allow_unchecked_iris,
    )


def publish_dataset_metadata(
    *,
    dataset_dirs: list[PathLike],
    staging_root: PathLike,
    cell_spec: CellSpec | Mapping[str, Any] | PathLike | None = None,
    cell_specification: CellSpec | Mapping[str, Any] | PathLike | None = None,
    datasheet_path: PathLike | None = None,
    test_kind: str = "other",
    protocol_name: str | None = None,
    instrument_name: str | None = None,
    test_status: str | None = "completed",
    instance_name_template: str = "{dataset_key}",
    serial_number_template: str | None = "{dataset_key}",
    batch_id_template: str | None = "{dataset_key}",
    test_name_template: str | None = None,
    dataset_name_template: str | None = None,
    dataset_description_template: str | None = None,
    dataset_license: str | None = None,
    dataset_format: str = "application/vnd.battinfo.dataset-directory",
    publish_filename: str = DEFAULT_PUBLISH_FILENAME,
    html_filename: str = "index.html",
    report_filename: str = DEFAULT_PUBLICATION_REPORT_FILENAME,
    dataset_glob: str = "**/*",
    emit_bundle_dir: bool = False,
    emit_html_page: bool = False,
    validation_policy: ValidationPolicy | str = PUBLISHER_POLICY,
    base: str = DEFAULT_RECORD_BASE,
    registry_url: str | None = None,
    allow_unchecked_iris: bool = False,
) -> dict[str, Any]:
    """Build a publication package in each of *dataset_dirs*, the IRIs they lack minted under *base* (see :func:`publish`).

    Given a registry, the shared cell spec and each package keep the old form
    of an IRI that registry already holds, as :func:`publish` does.
    """
    staging_root = _as_path(staging_root)
    dataset_dir_paths = [_as_path(path) for path in dataset_dirs]
    datasheet = _as_path(datasheet_path) if datasheet_path is not None else None

    if datasheet is not None and not datasheet.exists():
        raise FileNotFoundError(f"datasheet does not exist: {datasheet}")
    if not dataset_dir_paths:
        raise ValueError("At least one dataset directory must be provided.")
    for dataset_dir in dataset_dir_paths:
        if not dataset_dir.exists():
            raise FileNotFoundError(f"dataset_dir does not exist: {dataset_dir}")

    if cell_specification is None and cell_spec is None:
        raise ValueError("Provide either cell_specification or cell_spec.")

    # The cell spec is shared by every package: it keeps the IRI any of their
    # folders already gives it (_held_publication_iris).
    in_folders = [_held_publication_iris(dataset_dir, publish_filename) for dataset_dir in dataset_dir_paths]

    def held_in_any(iri: str) -> str:
        return next((kept for kept in (held(iri) for held in in_folders) if kept != iri), iri)

    normalized_cell_specification = (
        _normalize_cell_specification(cell_specification, datasheet_path=datasheet, base=base, held=held_in_any)
        if cell_specification is not None
        else None
    )
    normalized_cell_spec = (
        _normalize_cell_spec(cell_spec)
        if cell_spec is not None
        else _build_cell_spec_from_specification(normalized_cell_specification, base=base)
    )
    normalized_cell_spec = _finalize_cell_spec(
        normalized_cell_spec,
        cell_specification=normalized_cell_specification,
        base=base,
        held=held_in_any,
    )
    if normalized_cell_specification is not None and normalized_cell_spec.id != _cell_spec_iri(
        normalized_cell_specification.id, base=base
    ):
        raise ValueError(
            "cell_spec.id must match the class IRI derived from cell_specification.id when both are provided."
        )
    # Given a registry, the shared spec takes the old form it holds before it is
    # written, and each package reuses the answer.
    spec_answers: dict[str, str | RetiredRecord] = {}
    adopt_model_iris(
        [normalized_cell_spec, *([normalized_cell_specification] if normalized_cell_specification is not None else [])],
        registry_url=registry_url,
        action="publish_dataset_metadata()",
        allow_unchecked_iris=allow_unchecked_iris,
        answers=spec_answers,
    )

    report_path = staging_root / report_filename
    shared_root = staging_root / "shared"
    cell_spec_path = normalized_cell_spec.to_path(shared_root / "cell-spec.json")
    cell_spec_id = normalized_cell_spec.id

    dataset_results: list[dict[str, Any]] = []
    for dataset_dir in dataset_dir_paths:
        dataset_key = dataset_dir.name
        context = {
            "dataset_key": dataset_key,
            "cell_spec_id": normalized_cell_spec.id,
            "cell_spec_name": normalized_cell_spec.name,
            "manufacturer": normalized_cell_spec.manufacturer,
            "model": normalized_cell_spec.model,
            "protocol_name": protocol_name or "test",
            "instrument_name": instrument_name or "",
            "test_kind": test_kind,
        }
        instance_name = _format_template(instance_name_template, context) or dataset_key
        serial_number = _format_template(serial_number_template, context)
        batch_id = _format_template(batch_id_template, context)
        resolved_test_name = _format_template(test_name_template, context) or f"{dataset_key} {protocol_name or 'test'}"
        resolved_dataset_name = (
            _format_template(dataset_name_template, context) or f"{normalized_cell_spec.name} dataset {dataset_key}"
        )
        resolved_dataset_description = (
            _format_template(dataset_description_template, context)
            or f"Dataset directory packaged with self-contained BattINFO publication metadata for {normalized_cell_spec.name}."
        )

        retrieved_at = _now_unix()
        source = ProvenanceInfo(type="measurement", url=dataset_dir.resolve().as_uri(), retrieved_at=retrieved_at)
        cell_instance = Cell(
            name=instance_name,
            cell_spec=normalized_cell_spec,
            serial_number=serial_number,
            batch_id=batch_id,
            source=source,
            comment=[f"Generated from dataset directory {dataset_dir.name}."],
        )
        test = Test(
            name=resolved_test_name,
            test_kind=test_kind,
            cell=cell_instance,
            status=test_status,
            protocol=ProtocolInfo(name=protocol_name),
            instrument=instrument_name,
            source=source.model_copy(deep=True),
            comment=["Generated from the BattINFO publication helper."],
        )
        dataset = Dataset(
            path=str(dataset_dir),
            name=resolved_dataset_name,
            description=resolved_dataset_description,
            license=dataset_license,
            data_format=dataset_format,
            created_at=retrieved_at,
            cell=cell_instance,
            test=test,
            source=source.model_copy(deep=True),
            comment=["Generated from the BattINFO publication helper."],
        )
        publish_result = publish(
            cell_spec=normalized_cell_spec,
            cell_specification=normalized_cell_specification,
            cell_instance=cell_instance,
            test=test,
            dataset=dataset,
            publish_filename=publish_filename,
            html_filename=html_filename,
            dataset_glob=dataset_glob,
            emit_bundle_dir=emit_bundle_dir,
            emit_html_page=emit_html_page,
            validation_policy=validation_policy,
            base=base,
            registry_url=registry_url,
            allow_unchecked_iris=allow_unchecked_iris,
            checked_iris=spec_answers,
        )

        result_entry = {
            "dataset_dir": str(dataset_dir),
            "dataset_files": list(publish_result["dataset_files"]),
            "cell_instance_id": publish_result["cell_instance_id"],
            "test_id": publish_result["test_id"],
            "dataset_id": publish_result["dataset_id"],
            "publish_path": publish_result["publish_path"],
        }
        if emit_html_page:
            result_entry["html_path"] = publish_result["html_path"]
        if emit_bundle_dir:
            result_entry.update(
                {
                    "bundle_dir": publish_result["bundle_dir"],
                    "bundle_manifest_path": publish_result["bundle_manifest_path"],
                    "cell_spec_path": str(Path(publish_result["bundle_dir"]) / "cell-spec.json"),
                    "cell_instance_path": str(Path(publish_result["bundle_dir"]) / "cell-instance.json"),
                    "test_path": str(Path(publish_result["bundle_dir"]) / "test.json"),
                    "dataset_path": str(Path(publish_result["bundle_dir"]) / "dataset.json"),
                }
            )
            if normalized_cell_specification is not None:
                result_entry["cell_specification_path"] = str(
                    Path(publish_result["bundle_dir"]) / "cell-specification.json"
                )
        dataset_results.append(result_entry)

    report = {
        "status": "ok",
        "generated_at": _now_iso(),
        "staging_root": str(staging_root),
        "cell_spec_id": cell_spec_id,
        "cell_spec_path": str(cell_spec_path),
        "dataset_count": len(dataset_results),
        "datasets": dataset_results,
    }
    if datasheet is not None:
        report["datasheet"] = str(datasheet)
    if normalized_cell_specification is not None:
        report["cell_specification_id"] = normalized_cell_specification.id
    _write_json(report_path, report)
    report["report_path"] = str(report_path)
    return report


def publish_cr2032_dataset_metadata(
    *,
    datasheet_path: PathLike = DEFAULT_CR2032_DATASHEET,
    dataset_dirs: list[PathLike] | None = None,
    staging_root: PathLike,
    library_spec_path: PathLike = DEFAULT_CR2032_LIBRARY_SPEC,
    publish_filename: str = DEFAULT_PUBLISH_FILENAME,
    html_filename: str = "index.html",
    report_filename: str = DEFAULT_CR2032_REPORT_FILENAME,
    dataset_glob: str = "**/*",
    emit_bundle_dir: bool = False,
    emit_html_page: bool = False,
    validation_policy: ValidationPolicy | str = PUBLISHER_POLICY,
    base: str = DEFAULT_RECORD_BASE,
    registry_url: str | None = None,
    allow_unchecked_iris: bool = False,
) -> dict[str, Any]:
    dataset_dir_paths = [_as_path(path) for path in (dataset_dirs or DEFAULT_CR2032_DATASET_DIRS)]
    if not dataset_dir_paths:
        raise ValueError("publish_cr2032_dataset_metadata() requires at least one dataset directory.")
    return publish_dataset_metadata(
        cell_specification=library_spec_path,
        datasheet_path=datasheet_path,
        dataset_dirs=dataset_dir_paths,
        staging_root=staging_root,
        test_kind="capacity_check",
        protocol_name="constant current discharging",
        instrument_name="short Landt cycler",
        test_status="completed",
        instance_name_template="{dataset_key}",
        serial_number_template="{dataset_key}",
        batch_id_template="{dataset_key}",
        test_name_template="{dataset_key} constant current discharging",
        dataset_name_template="{cell_spec_name} dataset {dataset_key}",
        dataset_description_template=(
            "Dataset directory packaged with self-contained BattINFO publication metadata for one "
            "{cell_spec_name} constant-current discharge run."
        ),
        publish_filename=publish_filename,
        html_filename=html_filename,
        report_filename=report_filename,
        dataset_glob=dataset_glob,
        emit_bundle_dir=emit_bundle_dir,
        emit_html_page=emit_html_page,
        validation_policy=validation_policy,
        base=base,
        registry_url=registry_url,
        allow_unchecked_iris=allow_unchecked_iris,
    )


def load_publication(path: PathLike) -> BattinfoBundle:
    return BattinfoBundle.from_jsonld(path)


def load_publication_package(path: PathLike) -> BattinfoBundle:
    """Load a locally built publication package back into record objects.

    Units come back as they were written (``mAh`` stays ``mAh``). Of the cell
    spec's properties, the dimensions, mass, nominal capacity and nominal
    voltage are read back; the chemistry comes back as ``"unknown"``.
    """

    return load_publication(path)


# ── Zenodo package builder ─────────────────────────────────────────────────────


def _zenodo_distribution_entry(path: Path, files_base_url: str) -> dict[str, Any]:
    guessed_format = file_media_type(path.name) or "application/octet-stream"
    return {
        "@type": "schema:DataDownload",
        "schema:name": path.name,
        "schema:contentUrl": f"{files_base_url}/{url_segment(path.name)}",
        "schema:encodingFormat": guessed_format,
        "schema:contentSize": str(path.stat().st_size),
        "schema:sha256": _sha256(path),
    }


def _record_sets_from_zenodo_record(
    record: ZenodoCellRecord,
    entry_files: list[list[Path]],
    zenodo_record_url: str,
) -> tuple[dict[str, list[dict]], list[str]]:
    """Map a ``ZenodoCellRecord`` to the canonical ``record_sets`` the shared builder
    consumes, plus the list of staged data filenames.

    Bridges two model differences vs the workspace's on-disk records:
      * the test→dataset link is stored here as ``dataset.test_id`` (inverse), so we
        inject ``test.dataset_ids`` for the builder's provenance linkage; and
      * distributions are rebuilt from the actually-staged files (canonical
        ``dataset-NNN`` names) so download URLs and checksums reflect the upload.
    The cell specification's detailed properties are folded into the cell-spec
    record's ``specs`` so the builder emits one BatteryCellSpecification node.
    """
    import hashlib

    ct_record = record.cell_spec.to_record()
    if record.cell_specification is not None:
        specs = dict(ct_record.get("properties") or {})
        for key, value in record.cell_specification.properties.items():
            v = getattr(value, "value", None)
            if str(key) not in specs and v is not None:
                specs[str(key)] = {"value": v, "unit": getattr(value, "unit", "") or ""}
        ct_record["properties"] = specs

    record_sets: dict[str, list[dict]] = {
        "cell-spec": [ct_record],
        "cell-instance": [],
        "test": [],
        "test-protocol": [],
        "dataset": [],
    }
    data_filenames: list[str] = []

    for i, entry in enumerate(record.datasets):
        for ci in entry.cell_instances:
            record_sets["cell-instance"].append(ci.to_record())

        test_record = entry.test.to_record()
        # Inject the forward test→dataset link the builder expects.
        test_record["test"]["dataset_ids"] = [entry.dataset.id]
        record_sets["test"].append(test_record)

        # A dataset without an access URL lands at the (placeholder) Zenodo record URL,
        # which patch_zenodo_urls() rewrites to the real record after upload.
        dataset = entry.dataset
        if dataset.access_url is None and dataset.source.url is None:
            dataset = dataset.model_copy(update={"access_url": zenodo_record_url})
        dataset_record = dataset.to_record()
        dists: list[dict] = []
        for f in entry_files[i]:
            fmt = file_media_type(f.name) or "application/octet-stream"
            dists.append(
                {
                    "content_url": f.name,
                    "encoding_format": fmt,
                    "role": "processed" if ".bdf." in f.name else "raw",
                    "checksum": {"algorithm": "sha256", "value": hashlib.sha256(f.read_bytes()).hexdigest()},
                }
            )
            data_filenames.append(f.name)
        dataset_record.setdefault("dataset", {})["distributions"] = dists
        record_sets["dataset"].append(dataset_record)

    return record_sets, data_filenames


def _zenodo_publication_graph(
    record: ZenodoCellRecord,
    entry_files: list[list[Path]],
    zenodo_record_url: str,
) -> dict[str, Any]:
    """Build the deposit JSON-LD via the single shared, gold-standard graph builder
    (``AuthoringWorkspace._assemble_zenodo_jsonld``), so the programmatic contribution
    path and the interactive authoring path emit identical graph structures."""
    from battinfo.ws import AuthoringWorkspace  # local import avoids an import cycle
    from battinfo.zenodo import _cell_record_deposit_title  # noqa: PLC0415

    record_sets, data_filenames = _record_sets_from_zenodo_record(record, entry_files, zenodo_record_url)
    record_id = zenodo_record_url.rstrip("/").split("/")[-1]
    return AuthoringWorkspace._assemble_zenodo_jsonld(
        record_sets,
        zenodo_record_id=0,
        prereserved_doi=f"10.5281/zenodo.{record_id}",
        record_url=zenodo_record_url,
        data_filenames=data_filenames,
        # The title the deposit's Zenodo metadata gets when upload_zenodo_package
        # is given none, so the catalog node is named the same.
        title=_cell_record_deposit_title(record),
    )


def _zenodo_ro_crate(
    record: ZenodoCellRecord,
    all_data_files: list[Path],
    staging_dir: Path,
    zenodo_record_url: str,
    *,
    publish_filename: str,
    bundle_filename: str,
    ro_crate_filename: str,
) -> dict[str, Any]:
    from battinfo.zenodo import _cell_record_deposit_title  # noqa: PLC0415

    files_base_url = f"{zenodo_record_url}/files"

    meta_filenames = [publish_filename, bundle_filename]
    has_part = [{"@id": url_segment(f.name)} for f in all_data_files] + [
        {"@id": url_segment(fname)} for fname in meta_filenames
    ]

    root_dataset: dict[str, Any] = _without_none(
        {
            "@id": "./",
            "@type": "Dataset",
            "name": _cell_record_deposit_title(record),
            "url": zenodo_record_url,
            "hasPart": has_part,
        }
    )
    if record.cell_spec.manufacturer:
        root_dataset["publisher"] = {"@type": "Organization", "name": record.cell_spec.manufacturer}

    graph: list[dict[str, Any]] = [
        {
            "@id": ro_crate_filename,
            "@type": "CreativeWork",
            "about": {"@id": "./"},
            "conformsTo": {"@id": RO_CRATE_PROFILE_URL},
        },
        root_dataset,
    ]

    for path in all_data_files:
        guessed_format = file_media_type(path.name) or "application/octet-stream"
        graph.append(
            {
                "@id": url_segment(path.name),
                "@type": "File",
                "name": path.name,
                "encodingFormat": guessed_format,
                "contentSize": path.stat().st_size,
                "sha256": _sha256(path),
                "url": f"{files_base_url}/{url_segment(path.name)}",
            }
        )

    for fname, media_type in (
        (publish_filename, "application/ld+json"),
        (bundle_filename, "application/json"),
    ):
        fpath = staging_dir / fname
        if fpath.exists():
            graph.append(
                {
                    "@id": url_segment(fname),
                    "@type": "File",
                    "name": fname,
                    "encodingFormat": media_type,
                    "contentSize": fpath.stat().st_size,
                    "sha256": _sha256(fpath),
                    "url": f"{files_base_url}/{url_segment(fname)}",
                }
            )

    return {"@context": RO_CRATE_CONTEXT_URL, "@graph": graph}


def build_zenodo_package(
    record: ZenodoCellRecord,
    staging_dir: PathLike,
    file_sets: list[tuple[PathLike | None, PathLike | None]],
    *,
    zenodo_record_id_placeholder: str = "ZENODO_RECORD_ID",
    publish_filename: str = DEFAULT_PUBLISH_FILENAME,
    ro_crate_filename: str = DEFAULT_RO_CRATE_METADATA_FILENAME,
) -> dict[str, Any]:
    """Build a flat Zenodo upload package from a ZenodoCellRecord.

    Writes to staging_dir:
      - battinfo.bundle.json            (harvest ingestion target)
      - battinfo.publish.jsonld         (full semantic graph)
      - ro-crate-metadata.json          (file inventory with placeholder Zenodo URLs)
      - dataset-001.{ext}               (raw cycler file, canonical name)
      - dataset-001.bdf.parquet         (BDF converted, canonical name)
      - dataset-002.{ext}, ...

    Distribution URLs use zenodo_record_id_placeholder as the Zenodo record ID.
    After upload, call patch_zenodo_urls() to substitute the real record ID.

    Args:
        record: ZenodoCellRecord with all entities already having IDs.
        staging_dir: Output directory (created if absent).
        file_sets: One (raw_path, bdf_path) tuple per record.datasets entry.
                   Either member may be None when not available.
        zenodo_record_id_placeholder: Token used in placeholder URLs.
        publish_filename: Override for the JSON-LD output filename.
        ro_crate_filename: Override for the RO-Crate output filename.
    """
    if len(file_sets) != len(record.datasets):
        raise ValueError(
            f"file_sets length ({len(file_sets)}) must match record.datasets length ({len(record.datasets)})."
        )

    # Fail closed if two distinct records minted the same test/dataset IRI: writing both
    # to one @id silently overwrites one on harvest/ingest (the archive is source of
    # truth). Cells legitimately repeat across entries (one cell, many tests), so only
    # test and dataset @ids — which must be globally distinct — are checked here.
    minted_iris: dict[str, str] = {}
    for entry in record.datasets:
        for kind, obj in (("test", entry.test), ("dataset", entry.dataset)):
            iri = getattr(obj, "id", None)
            if iri is None:
                continue
            if iri in minted_iris:
                raise ValueError(
                    f"Duplicate {kind} IRI {iri}: two records would overwrite each other on "
                    "ingest. Ensure cells have unique serials and data files within a cell "
                    "have distinct names."
                )
            minted_iris[iri] = kind

    staging = _as_path(staging_dir)
    staging.mkdir(parents=True, exist_ok=True)

    zenodo_record_url = f"https://zenodo.org/records/{zenodo_record_id_placeholder}"
    files_base_url = f"{zenodo_record_url}/files"

    entry_files: list[list[Path]] = [[] for _ in record.datasets]
    for i, (raw, bdf) in enumerate(file_sets, start=1):
        if raw is not None:
            raw_path = _as_path(raw)
            staged = staging / f"dataset-{i:03d}{raw_path.suffix}"
            shutil.copy2(raw_path, staged)
            entry_files[i - 1].append(staged)
        if bdf is not None:
            staged_bdf = staging / f"dataset-{i:03d}.bdf.parquet"
            shutil.copy2(_as_path(bdf), staged_bdf)
            entry_files[i - 1].append(staged_bdf)

    all_data_files: list[Path] = [f for files in entry_files for f in files]

    bundle_path = staging / ZENODO_CELL_RECORD_FILENAME
    record.to_path(bundle_path, zenodo_record_url=zenodo_record_url)

    publish_payload = _zenodo_publication_graph(record, entry_files, zenodo_record_url)
    publish_path = staging / publish_filename
    _write_json(publish_path, publish_payload)

    ro_crate_path = staging / ro_crate_filename
    _write_json(
        ro_crate_path,
        _zenodo_ro_crate(
            record,
            all_data_files,
            staging,
            zenodo_record_url,
            publish_filename=publish_filename,
            bundle_filename=ZENODO_CELL_RECORD_FILENAME,
            ro_crate_filename=ro_crate_filename,
        ),
    )

    file_url_map: dict[str, str] = {f.name: f"{files_base_url}/{url_segment(f.name)}" for f in all_data_files}
    for fname in (publish_filename, ZENODO_CELL_RECORD_FILENAME, ro_crate_filename):
        file_url_map[fname] = f"{files_base_url}/{url_segment(fname)}"

    return {
        "status": "ok",
        "staging_dir": str(staging),
        "bundle_path": str(bundle_path),
        "publish_path": str(publish_path),
        "ro_crate_path": str(ro_crate_path),
        "staged_data_files": [str(f) for f in all_data_files],
        "file_url_map": file_url_map,
        "zenodo_record_id_placeholder": zenodo_record_id_placeholder,
        "zenodo_record_url": zenodo_record_url,
        "cell_spec_id": record.cell_spec.id,
        "dataset_count": len(record.datasets),
    }


__all__ = [
    "DEFAULT_CR2032_DATASET_DIRS",
    "DEFAULT_CR2032_DATASHEET",
    "DEFAULT_CR2032_LIBRARY_SPEC",
    "DEFAULT_DATACITE_METADATA_FILENAME",
    "DEFAULT_DCAT_EXPORT_FILENAME",
    "DEFAULT_CR2032_REPORT_FILENAME",
    "DEFAULT_PUBLISH_FILENAME",
    "DEFAULT_PUBLICATION_REPORT_FILENAME",
    "DEFAULT_REPORT_FILENAME",
    "DEFAULT_RO_CRATE_METADATA_FILENAME",
    "build_publication_package",
    "build_zenodo_package",
    "derive_cell_spec",
    "load_publication",
    "load_publication_package",
    "publish",
    "publish_cr2032_dataset_metadata",
    "publish_dataset_metadata",
    "save_publication_html",
]
