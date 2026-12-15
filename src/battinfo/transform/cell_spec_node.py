"""Canonical BatteryCellSpecification JSON-LD node builder (emitter convergence).

One builder produces the cell-spec node used by BOTH publication emitters:

- the resolver artifact path (``battinfo.api`` ``publish_record`` -> ``index.jsonld``)
- the Zenodo / local publication graph (``AuthoringWorkspace._assemble_zenodo_jsonld``
  and ``publication.build_publication_package``)

so the two paths emit byte-identical spec nodes for the same canonical record.

The node shape is the canonical target shape:

- ``@type: ["BatteryCellSpecification", "schema:ProductModel", "schema:CreativeWork"]``
  — the spec is an information artifact (EMMO Description subclass), a catalogue
  entry (schema.org ProductModel) and a record (schema.org CreativeWork); never a
  physical battery.
- ``isDescriptionFor`` carries the described battery: the physical EMMO class stack
  derived from the descriptors (format / chemistry / electrode bases / IEC code /
  rechargeable) via ``entity_type_map.json``, the electrode bases adding only the
  classes of the declared chemistry — chemistry and format are expressed
  through @type stacking, not as literal predicates — plus the ``hasProperty``
  quantities, composition and construction. No physical relation stays on the
  spec node.
- Quantities use the EMMO ``hasProperty`` pattern via
  :func:`battinfo.transform.json_to_jsonld._descriptor_quantity_node`
  (list ``@type`` of ``[PropertyClass, co-type]``, ``hasNumericalPart`` typed
  ``RealData``, ``hasMeasurementUnit`` as a bare unit IRI, and the bounds of a
  range as ``schema:minValue`` / ``schema:maxValue``).
- Provenance uses standard vocabularies only (dcterms / PROV-O) — no new
  ``battinfo:`` terms are minted.
"""

from __future__ import annotations

import json
import warnings
from functools import lru_cache
from importlib import resources
from typing import Any, Mapping

from battinfo._util import time_literal
from battinfo.transform.json_to_jsonld import (
    _ASSEMBLY_QUANTITY_TERMS,
    _CC_FORM_FACTOR_MAP,
    _CC_MATERIAL_MAP,
    _DESCRIPTOR_COATING_PROPERTY_TERMS,
    _DESCRIPTOR_PROPERTY_TERMS,
    _ELECTROLYTE_FAMILY_TYPES,
    _FORMAT_CASE_TYPE,
    _FRACTION_PROPERTY_TERMS,
    _HARDWARE_PART_TYPE,
    _MEASUREMENT_PARAMETER_TERMS,
    _agent_text_node,
    _apply_specification_composition,
    _apply_specification_structure_and_refs,
    _cell_configuration_key,
    _chemistry_text_node,
    _descriptor_quantity_node,
    _entity_mapping,
    _load_mapping_file,
    _material_name_map,
    _property_type_map,
    described_iri,
    electrode_basis_battery_types,
    schema_dimension_nodes,
)

# Public registry page for a cell spec (human-resolvable mirror of the IRI).
REGISTRY_SPEC_URL_BASE = "https://www.battery-genome.org/registry/spec/"

_COMPACT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("battery:", "https://w3id.org/emmo/domain/battery#"),
    ("electrochemistry:", "https://w3id.org/emmo/domain/electrochemistry#"),
    ("emmo:", "https://w3id.org/emmo#"),
)


def compact_iri(iri: str) -> str:
    """Shorten a full EMMO-family IRI to its compact (prefixed) form."""
    for prefix, base in _COMPACT_PREFIXES:
        if iri.startswith(base):
            return prefix + iri[len(base) :]
    return iri


@lru_cache(maxsize=1)
def _domain_battery_context() -> dict[str, Any]:
    """The bundled copy of the https://w3id.org/emmo/domain/battery/context terms."""
    path = resources.files("battinfo").joinpath("data", "context", "domain-battery.context.json")
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    context = data.get("@context", data)
    return context if isinstance(context, dict) else {}


# Core classes emitted by the builders whose prefLabels must resolve in an inline
# (records) context.  The kept static table mirrors the table formerly maintained
# inline in AuthoringWorkspace._assemble_zenodo_jsonld.
_STATIC_LABEL_TO_COMPACT: dict[str, str] = {
    "BatteryTest": "battery:battery_dca7729a_421a_4921_90cf_9692bb9eb081",
    "BatteryCell": "battery:battery_68ed592a_7924_45d0_a108_94d6275d57f0",
    "BatteryCellSpecification": "battery:battery_1cfbba6c_8824_4932_a23e_2141483acef7",
    "CylindricalBattery": "battery:battery_ac604ecd_cc60_4b98_b57c_74cd5d3ccd40",
    # domain-battery 0.20.2 minted an underscore-named twin and deprecated the
    # hyphen-named original (dcterms:isReplacedBy, upstream issue #73). Records
    # minted from here carry the twin; the validator still accepts the hyphen
    # form so previously published records keep validating.
    "PrismaticBattery": "battery:battery_86c9ca80_de6f_417f_afdc_a7e52fa6322d",
    "PouchCell": "battery:battery_392b3f47_d62a_4bd4_a819_b58b09b8843a",
    "CoinCell": "battery:battery_b7fdab58_6e91_4c84_b097_b06eff86a124",
    "LithiumIonBattery": "battery:battery_96addc62_ea04_449a_8237_4cd541dd8e5f",
    "LithiumMetalBattery": "battery:battery_ada13509_4eed_4e40_a7b1_4cc488144154",
    "SodiumIonBattery": "battery:battery_42329a95_03fe_4ec1_83cb_b7e8ed52f68a",
    "AlkalineZincManganeseDioxideBattery": "battery:battery_b572826a_b4e4_4986_b57d_f7b945061f8b",
    "AlkalineCell": "battery:battery_50b911f7_c903_4700_9764_c308d8a95470",
    "PrimaryBattery": "battery:battery_3b0b0d6e_8b0e_4491_885e_8421d3eb3b69",
    "SecondaryBattery": "battery:battery_efc38420_ecbb_42e4_bb3f_208e7c417098",
    # IEC standard size codes — subclasses already defined in domain-battery
    "LR03": "battery:battery_a5299801_2a8d_4d03_a476_ca2c5e9ca702",  # AAA alkaline
    "LR6": "battery:battery_6b2540b9_5af6_478a_81ae_583db9636db8",  # AA alkaline
    "LR14": "battery:battery_d00e842e_ee0b_4e25_bd17_d64d76d69730",  # C alkaline
    "LR20": "battery:battery_0c9979c2_c981_48ea_a8e1_72bdcb58fd58",  # D alkaline
    "LR1": "battery:battery_1c0306f5_5698_4874_b6ce_e5cc45a46b91",  # N alkaline
    "CR2032": "battery:battery_b61b96ac_f2f4_4b74_82d5_565fe3a2d88b",  # coin
    "CR2025": "battery:battery_9984642f_c9dc_4b98_94f6_6ffe20cfc014",  # coin
    "LR44": "battery:battery_d10ff656_f9fd_4b0e_9de9_4812a44ea359",  # button
    "HR6": "battery:battery_a71a4bf2_dee6_4aa4_8ad4_9f38c261fb84",  # AA NiMH
    "KR6": "battery:battery_ad7c1d81_9a9f_4174_88ea_3ba3e8f4dbe2",  # AA NiCd
}

# Structure / co-type terms emitted by the shared quantity-node builder that are
# not part of the records context; resolved from the bundled domain-battery context.
_EXTRA_CONTEXT_TERMS: tuple[str, ...] = (
    "RealData",
    "ConventionalProperty",
    "MeasuredProperty",
    "NominalProperty",
    "hasMeasurementParameter",
    # Generic information-artifact class: interim @type for specification
    # records whose own class (ElectrodeSpecification, ...) is unpublished.
    "Description",
    # Interim class of the housing assembly (CellHousing is an upstream ask).
    "ElectrochemicalComponent",
    # Measurement-provenance subtree: conditions ride an isOutputOf node.
    "isOutputOf",
    "BatteryMeasurement",
    "hasStringValue",
    # The basis a percent unit states (wt%, vol%) rides as an extra class of the
    # quantity; the unit itself is PercentUnit.
    "WeightPercent",
    "VolumePercent",
    # IEC designation datatype slot on the described cell.
    "hasIECCode",
    # Metrological datum on voltage-dimensioned quantities (voltage_reference).
    "hasMetrologicalReference",
    "MetrologicalReference",
    "ReferenceElectrode",
    "LithiumElectrode",
    "SodiumBasedElectrode",
    "StandardHydrogenElectrode",
    "NormalHydrogenElectrode",
    "ReversibleHydrogenElectrode",
    "SaturatedCalomelElectrode",
    "SilverChlorideElectrode",
    "ZincElectrode",
)

# Composition-tree terms emitted by the shared specification appliers
# (_apply_specification_composition / _apply_specification_structure_and_refs)
# and the equipment provenance nodes. Relations + fixed classes; the per-map
# class values (materials, cases, electrolyte families, …) are appended in
# label_to_compact(). Terms absent from the bundled domain-battery context
# are skipped there — the same resolution gap the descriptor path has against
# the remote context.
_COMPOSITION_CONTEXT_TERMS: tuple[str, ...] = (
    # relations
    "hasPositiveElectrode",
    "hasNegativeElectrode",
    # Role relations, for cells that have no polarity to assign (half cell,
    # three-electrode cell).
    "hasWorkingElectrode",
    "hasCounterElectrode",
    "hasReferenceElectrode",
    "hasElectrolyte",
    "hasSeparator",
    "hasCoating",
    "hasCurrentCollector",
    "hasCurrentCollectorTab",
    "hasActiveMaterial",
    "hasBinder",
    "hasConductiveAdditive",
    "hasSolute",
    "hasSolvent",
    "hasAdditive",
    "hasCase",
    "hasConstituent",
    # component / constituent classes
    "Electrode",
    "WorkingElectrode",
    "CounterElectrode",
    "ReferenceElectrode",
    "ElectrodeCoating",
    "CurrentCollector",
    "CurrentCollectorTab",
    "Separator",
    "ElectrolyteSolution",
    "ActiveMaterial",
    "Binder",
    "ConductiveAdditive",
    "Solute",
    "Solvent",
    "ElectrolyteAdditive",
    "Case",
    "Terminal",
    "ElectrodeStack",
    # Housing hardware + electrode assembly (domain-electrochemistry 0.36.0)
    "Seal",
    "Gasket",
    "SafetyVent",
    "CurrentInterruptDevice",
    "InsulatorRing",
    "WaveSpring",
    "Spring",
    "CellCan",
    "CellLid",
    "CeramicCoating",
    "WoundStack",
    # equipment provenance classes (test nodes)
    "BatteryCycler",
    "Potentiostat",
    "Galvanostat",
    "MeasuringInstrument",
)


@lru_cache(maxsize=1)
def label_to_compact() -> dict[str, Any]:
    """prefLabel/term -> compact-IRI table for inline JSON-LD contexts.

    Combines (in order): the static core-class table, curated property-class
    prefLabels, curated unit prefLabels, every ``entity_type_map.json``
    ``battery_types`` class resolvable in the bundled domain-battery context,
    the quantity-node structure terms (``RealData`` etc.), the classes of the
    composition emitters' lookup tables and of the test-condition table
    (``_MEASUREMENT_PARAMETER_TERMS``), and the ``emmo`` class of every
    material kind in ``material_kinds.json``.

    Used both to extend the inline publication context and as the "is this class
    context-mappable?" filter for :func:`physical_type_stack`.
    """
    table: dict[str, Any] = dict(_STATIC_LABEL_TO_COMPACT)
    for m in _load_mapping_file("property_map.curated.json").get("mappings", []):
        if m.get("class_iri") and m.get("class_pref_label"):
            table[m["class_pref_label"]] = compact_iri(m["class_iri"])
    for m in _load_mapping_file("unit_map.curated.json").get("mappings", []):
        if m.get("symbol") and m.get("unit_iri") and m.get("unit_pref_label"):
            table[m["unit_pref_label"]] = compact_iri(m["unit_iri"])
    db_context = _domain_battery_context()

    def _resolve(term: str) -> None:
        if term in table:
            return
        value = db_context.get(term)
        if isinstance(value, str):
            table[term] = compact_iri(value)
        elif isinstance(value, Mapping) and isinstance(value.get("@id"), str):
            resolved = dict(value)
            resolved["@id"] = compact_iri(resolved["@id"])
            table[term] = resolved

    for section in _load_mapping_file("entity_type_map.json").get("mappings", {}).values():
        if not isinstance(section, Mapping):
            continue
        for entry in section.values():
            if not isinstance(entry, Mapping):
                continue
            for battery_type in entry.get("battery_types", []):
                if isinstance(battery_type, str):
                    _resolve(battery_type)
            # Electrode node refinements used by the shared composition applier
            # (e.g. LithiumIronPhosphateElectrode) and any mapped relation term.
            for key in ("node_type", "relation"):
                if isinstance(entry.get(key), str):
                    _resolve(entry[key])
    for term in _EXTRA_CONTEXT_TERMS:
        _resolve(term)
    # Composition-tree vocabulary: fixed relations/classes plus every class the
    # shared composition emitters can produce from their lookup maps (material
    # classes, case/hardware types, electrolyte families, collector forms and
    # substrates, fraction/holder property classes) and the classes test
    # conditions are typed with.
    for term in _COMPOSITION_CONTEXT_TERMS:
        _resolve(term)
    for mapping in (
        _material_name_map(),
        _ELECTROLYTE_FAMILY_TYPES,
        _CC_FORM_FACTOR_MAP,
        _CC_MATERIAL_MAP,
        _FORMAT_CASE_TYPE,
        _HARDWARE_PART_TYPE,
        _FRACTION_PROPERTY_TERMS,
        _DESCRIPTOR_PROPERTY_TERMS,
        _DESCRIPTOR_COATING_PROPERTY_TERMS,
        _ASSEMBLY_QUANTITY_TERMS,
        _MEASUREMENT_PARAMETER_TERMS,
    ):
        for value in mapping.values():
            if isinstance(value, str):
                _resolve(value)
    # The class of every material kind: a material node and a parameter set's
    # material_kind target are typed with it, in either context.
    from battinfo.materials import material_kinds

    for entry in material_kinds().get("kinds", {}).values():
        if isinstance(entry, Mapping) and isinstance(entry.get("emmo"), str):
            _resolve(entry["emmo"])
    return table


def physical_type_stack(cell_spec: Mapping[str, Any]) -> list[str]:
    """domain-battery class prefLabels describing the physical cell for a spec.

    entity_type_map-driven: format, cell configuration, chemistry and IEC code each
    contribute their ``battery_types``, and the positive and negative electrode bases
    theirs only where they belong to the declared chemistry
    (:func:`~battinfo.transform.json_to_jsonld.electrode_basis_battery_types`), so
    a zinc cell with an MnO2 positive is never a lithium battery. ``rechargeable``
    maps to SecondaryBattery / PrimaryBattery. Only classes that are
    context-mappable (present in :func:`label_to_compact`) are kept, so every emitted
    ``@type`` resolves in both the remote and the inline publication contexts.

    ``reference_electrode`` is the schema's half-cell marker ("counter/reference
    electrode for half-cell configurations"), so a spec carrying one stacks the device
    classes BatteryHalfCell + HalfCellDevice. An explicit ``cell_configuration`` value
    wins when present.
    """
    table = label_to_compact()
    types: list[str] = []
    configuration = _cell_configuration_key(cell_spec)
    for section, key in (
        ("format", cell_spec.get("cell_format")),
        ("cell_configuration", configuration),
        ("chemistry", cell_spec.get("chemistry")),
    ):
        entry = _entity_mapping(section, key) or {}
        for battery_type in entry.get("battery_types", []):
            if battery_type not in types and battery_type in table:
                types.append(battery_type)
    for battery_type in electrode_basis_battery_types(cell_spec):
        if battery_type not in types and battery_type in table:
            types.append(battery_type)
    iec_entry = _entity_mapping("iec_code", cell_spec.get("iec_code")) or {}
    for battery_type in iec_entry.get("battery_types", []):
        if battery_type not in types and battery_type in table:
            types.append(battery_type)
    types = _drop_disjoint_format_types(types, cell_spec)
    if not types:
        types.append("BatteryCell")
    rechargeable = cell_spec.get("rechargeable")
    if rechargeable is True and "SecondaryBattery" not in types:
        types.append("SecondaryBattery")
    elif rechargeable is False and "PrimaryBattery" not in types:
        types.append("PrimaryBattery")
    return types


# The published format classes are pairwise owl:disjointWith in domain-battery
# (a cell has one shape). An IEC code implies its own format family - CR2032 is
# a CoinCell, LR6 a CylindricalBattery - so a conflicting `cell_format` would
# stack disjoint classes on one individual and make any merged graph
# OWL-inconsistent. The IEC code is the more specific claim: it wins, and the
# conflicting format class is dropped with a warning. Each iec_code entry in
# entity_type_map.json declares its family in a `format` field; coin and
# button are one family (flat round cells), never in conflict with each other.
_FORMAT_FAMILY_CLASSES: dict[str, frozenset[str]] = {
    "coin": frozenset({"CoinCell", "ButtonCell"}),
    "button": frozenset({"CoinCell", "ButtonCell"}),
    "cylindrical": frozenset({"CylindricalBattery"}),
    "prismatic": frozenset({"PrismaticBattery"}),
    "pouch": frozenset({"PouchCell"}),
}
_ALL_FORMAT_CLASSES: frozenset[str] = frozenset().union(*_FORMAT_FAMILY_CLASSES.values())


def _drop_disjoint_format_types(types: list[str], cell_spec: Mapping[str, Any]) -> list[str]:
    iec_entry = _entity_mapping("iec_code", cell_spec.get("iec_code")) or {}
    allowed = _FORMAT_FAMILY_CLASSES.get(str(iec_entry.get("format", "")))
    if allowed is None:
        return types
    conflicting = [t for t in types if t in _ALL_FORMAT_CLASSES and t not in allowed]
    if not conflicting:
        return types
    warnings.warn(
        "semantic.format_iec_conflict: cell_format implies "
        f"{conflicting} but iec_code {cell_spec.get('iec_code')!r} implies "
        f"{sorted(allowed)}; these classes are disjoint in domain-battery, so "
        "the format class is dropped and the IEC code's family kept.",
        stacklevel=2,
    )
    return [t for t in types if t not in conflicting]


def provenance_node(provenance: Any) -> dict[str, Any] | None:
    """A record ``provenance`` block -> a standard-vocabulary provenance node.

    Standard terms only (no minted ``battinfo:`` predicates): source_type ->
    ``dcterms:type``, source_url -> ``prov:hadPrimarySource``, retrieved_at ->
    ``prov:generatedAtTime`` (a typed date), citation -> ``dcterms:bibliographicCitation``.
    Returns ``None`` when there is nothing to emit.
    """
    if not isinstance(provenance, Mapping):
        return None
    node: dict[str, Any] = {"@type": "prov:Entity"}
    if provenance.get("source_type"):
        node["dcterms:type"] = provenance["source_type"]
    if provenance.get("source_url"):
        node["prov:hadPrimarySource"] = {"@id": provenance["source_url"]}
    retrieved_at = time_literal(provenance.get("retrieved_at") or None, what="retrieved_at of a record's provenance")
    if retrieved_at:
        node["prov:generatedAtTime"] = retrieved_at
    if provenance.get("citation"):
        node["dcterms:bibliographicCitation"] = provenance["citation"]
    return node if len(node) > 1 else None


def cell_spec_property_nodes(properties: Any, *, context_label: str = "") -> list[dict[str, Any]]:
    """EMMO ``hasProperty`` nodes for a cell-spec ``properties`` mapping.

    Emits the shared quantity-node shape and warns (never silently) at the two
    lossy edges: a key without a curated EMMO mapping gets no quantity class,
    only its value-basis class with the key as label
    (``semantic.property_unmapped``), and a quantity carrying only
    ``value_text`` emits no number and no bound (``semantic.value_text_only``).
    """
    nodes: list[dict[str, Any]] = []
    if not isinstance(properties, Mapping):
        return nodes
    where = f" on {context_label}" if context_label else ""
    for key, quantity in properties.items():
        if not isinstance(quantity, Mapping):
            continue
        if key not in _property_type_map():
            warnings.warn(
                f"semantic.property_unmapped: '{key}'{where} has no curated EMMO "
                "mapping - the exported JSON-LD gives it no quantity class, only its "
                "value-basis class (for example ConventionalProperty) with the key as "
                "its label. File a mapping in "
                "assets/mappings/domain-battery/property_map.curated.json.",
                stacklevel=2,
            )
        has_number = any(
            isinstance(quantity.get(field), (int, float)) and not isinstance(quantity.get(field), bool)
            for field in ("value", "typical_value", "min_value", "max_value")
        )
        if not has_number and isinstance(quantity.get("value_text"), str):
            warnings.warn(
                f"semantic.value_text_only: '{key}'{where} carries only value_text - "
                "the JSON-LD export emits no numeric quantity value for it.",
                stacklevel=2,
            )
        node = _descriptor_quantity_node(str(key), quantity if isinstance(quantity, dict) else dict(quantity))
        if node is not None:
            nodes.append(node)
    return nodes


def _iri_tail(iri: str) -> str:
    return iri.rstrip("/").split("/")[-1] if iri else ""


# Composition fields of a canonical cell-spec record. Inline holders and
# construction are top-level siblings of ``cell_spec`` (the schema's shape);
# the five ``*_spec_id`` references likewise. Older/alternate payloads may
# carry them inside the ``cell_spec`` body, so both locations are read.
_COMPOSITION_FIELDS: tuple[str, ...] = (
    "construction",
    "positive_electrode",
    "negative_electrode",
    "working_electrode",
    "counter_electrode",
    "electrolyte",
    "separator",
    "housing",
    "positive_electrode_spec_id",
    "negative_electrode_spec_id",
    "working_electrode_spec_id",
    "counter_electrode_spec_id",
    "electrolyte_spec_id",
    "separator_spec_id",
    "housing_spec_id",
)


def _composition_view(record: Mapping[str, Any], cell: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise a canonical cell-spec record to the specification-shaped dict
    the shared composition appliers consume (``format`` + electrode bases +
    inline holders + ``*_spec_id`` references)."""
    view: dict[str, Any] = {
        "format": cell.get("cell_format") or cell.get("format"),
        "positive_electrode_basis": cell.get("positive_electrode_basis"),
        "negative_electrode_basis": cell.get("negative_electrode_basis"),
        # The role holders type against the configuration (a half cell's counter
        # electrode is also its reference), so the view has to carry it.
        "cell_configuration": cell.get("cell_configuration"),
        "reference_electrode": cell.get("reference_electrode"),
    }
    for field in _COMPOSITION_FIELDS:
        value = record.get(field)
        if value is None:
            value = cell.get(field)
        if value is not None:
            view[field] = value
    return view


def build_cell_spec_node(record: Mapping[str, Any]) -> dict[str, Any]:
    """Build the canonical BatteryCellSpecification JSON-LD node for a record.

    ``record`` is a canonical on-disk cell-spec record dict (``cell_spec`` +
    ``properties`` + ``provenance``). Returns the node WITHOUT an ``@context``;
    callers wrap it (resolver) or place it into a ``@graph`` (publication package).
    """
    cell = record.get("cell_spec")
    if not isinstance(cell, Mapping):
        cell = {}
    iri = cell.get("id") or ""
    tail = _iri_tail(str(iri))
    manufacturer = cell.get("manufacturer")
    manufacturer_name = manufacturer.get("name") if isinstance(manufacturer, Mapping) else manufacturer

    # Three personas on one node (see docs/records/cells.md "What the spec
    # node says"): the EMMO information artifact (BatteryCellSpecification),
    # the schema.org catalogue entity (ProductModel: name, manufacturer,
    # codes), and the record (CreativeWork: provenance, citation). Every
    # EMMO-axiomatized physical relation and quantity rides the described
    # battery under isDescriptionFor instead - those relations' subjects must
    # be electrochemical cells, never documents.
    node: dict[str, Any] = {
        "@type": ["BatteryCellSpecification", "schema:ProductModel", "schema:CreativeWork"],
    }
    if iri:
        node["@id"] = iri
    if tail:
        node["schema:identifier"] = tail
    name = cell.get("name") or cell.get("model") or cell.get("model_name")
    if name:
        node["schema:name"] = name
    if cell.get("model"):
        node["schema:model"] = cell["model"]
    if manufacturer_name:
        node["schema:manufacturer"] = _agent_text_node(manufacturer)
    if tail:
        node["schema:url"] = f"{REGISTRY_SPEC_URL_BASE}{tail}"
    # isDescriptionFor links the spec (an information artifact) to the described
    # battery. Chemistry, format, electrode bases and rechargeability are
    # expressed through this @type stack. The individual is skolemized as
    # <spec-IRI>#described so repeated ingest merges instead of duplicating,
    # other records can reference the design, and *_spec_id reference edges
    # can land on a physical individual rather than a Description document.
    physical_types = physical_type_stack(cell)
    node["isDescriptionFor"] = {
        "@type": physical_types if len(physical_types) > 1 else physical_types[0],
    }
    witness_iri = described_iri(iri)
    if witness_iri:
        node["isDescriptionFor"]["@id"] = witness_iri
    if name:
        # Human layer: label the anonymous physical individual with the name
        # already in hand, so the typed node reads without EMMO lookups.
        node["isDescriptionFor"]["skos:prefLabel"] = name
    if cell.get("size_code"):
        node["schema:size"] = cell["size_code"]
    if cell.get("iec_code"):
        # Dual encoding, both legitimate: the catalogue string on the spec
        # (ProductModel persona) and the ontology's own hasIECCode datatype
        # slot on the described cell.
        node["schema:productID"] = cell["iec_code"]
        node["isDescriptionFor"]["hasIECCode"] = cell["iec_code"]
    if cell.get("product_type"):
        node["schema:additionalType"] = str(cell["product_type"])
    brand = cell.get("brand")
    brand_name = brand.get("name") if isinstance(brand, Mapping) else brand
    if isinstance(brand_name, str) and brand_name:
        node["schema:brand"] = {"@type": "schema:Brand", "schema:name": brand_name}
    category = cell.get("battery_category") or cell.get("category")
    if isinstance(category, str) and category:
        node["schema:category"] = category
    if cell.get("country_of_origin"):
        node["schema:countryOfOrigin"] = {
            "@type": "schema:Country",
            "schema:name": cell["country_of_origin"],
        }
    if cell.get("year"):
        node["schema:releaseDate"] = f"{cell['year']}-01-01"
    schema_version = record.get("schema_version") or cell.get("schema_version")
    if schema_version:
        node["schema:schemaVersion"] = schema_version

    chemistry_text = _chemistry_text_node(cell.get("chemistry"), known=label_to_compact())
    if chemistry_text is not None:
        node["schema:additionalProperty"] = chemistry_text

    described = node["isDescriptionFor"]
    property_nodes = cell_spec_property_nodes(record.get("properties"), context_label=str(iri or name or "cell-spec"))
    if property_nodes:
        described["hasProperty"] = property_nodes
    # schema.org convenience mirror (weight/dimensions on the ProductModel
    # persona); the EMMO quantities on the described cell stay authoritative.
    node.update(schema_dimension_nodes(record.get("properties")))

    # Composition + component references (emitter convergence): the SAME
    # appliers the descriptor path uses emit the inline electrode/electrolyte/
    # separator/housing tree, the construction details, the stack/jelly-roll
    # geometry and the *_spec_id reference links. They apply to the DESCRIBED
    # battery: an information artifact has no electrodes.
    spec_view = _composition_view(record, cell)
    _apply_specification_composition(described, spec_view)
    _apply_specification_structure_and_refs(described, spec_view)

    prov = provenance_node(record.get("provenance"))
    if prov is not None:
        node["dcterms:source"] = prov
    return node
