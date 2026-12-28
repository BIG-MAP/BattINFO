from __future__ import annotations

import json
import math
import re
import warnings
from collections.abc import Container, Mapping
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, NamedTuple

from battinfo._util import (
    _citation_doi_from_url,
    is_real_number,
    registered_media_type,
    time_literal,
    unix_to_iso,
)
from battinfo.entities import COMPONENT_FAMILIES, EntityKind, kind_for_doc
from battinfo.validate.jsonld import validate_jsonld

# Battery aggregation level -> EMMO domain-battery class (resolved by the
# domain-battery context). No battinfo: duplicates of EMMO classes are minted.
BATTERY_TYPE_MAP = {
    "cell": "BatteryCell",
    "module": "BatteryModule",
    "pack": "BatteryPack",
    "system": "BatterySystem",
}
# Fallback when the aggregation level is unknown: the generic EMMO Battery class.
BATTERY_TYPE_FALLBACK = "Battery"


# EMMO domain-battery context.  The w3id.org redirect resolves to the latest
# published context; EMMO does not publish versioned context IRIs separately from
# the ontology.  Context terms use UUID-based IRIs so additions are backward-
# compatible.  The version of domain-battery this codebase was validated against
# is recorded in battinfo.ttl (owl:imports) and in this comment: 0.18.7.
BATTERY_CONTEXT_URL = "https://w3id.org/emmo/domain/battery/context"

# Hand-kept property classes. They fill a key the curated property map lacks and
# never override it (see _property_type_map); today the curated map holds every one.
MANUAL_PROPERTY_TYPES = {
    "minimum_capacity": {"term": "MinimumCapacity"},
    "maximum_charging_temperature": {"term": "MaximumChargingTemperature"},
    "minimum_charging_temperature": {"term": "MinimumChargingTemperature"},
    "maximum_discharging_temperature": {"term": "MaximumDischargingTemperature"},
    "minimum_discharging_temperature": {"term": "MinimumDischargingTemperature"},
    "maximum_storage_temperature": {"term": "MaximumStorageTemperature"},
    "minimum_storage_temperature": {"term": "MinimumStorageTemperature"},
    "charging_temperature_max": {"term": "MaximumChargingTemperature"},
    "charging_temperature_min": {"term": "MinimumChargingTemperature"},
    "discharging_temperature_max": {"term": "MaximumDischargingTemperature"},
    "discharging_temperature_min": {"term": "MinimumDischargingTemperature"},
    "storage_temperature_max": {"term": "MaximumStorageTemperature"},
    "storage_temperature_min": {"term": "MinimumStorageTemperature"},
}

MANUAL_UNIT_TYPES = {
    "degC": "https://w3id.org/emmo#DegreeCelsius",
    "°C": "https://w3id.org/emmo#DegreeCelsius",
    "milliohm": "https://w3id.org/emmo#MilliOhm",
    "mΩ": "https://w3id.org/emmo#MilliOhm",
    "L": "https://w3id.org/emmo#Litre",
    "kg": "https://w3id.org/emmo#Kilogram",
    "mol/L": "https://w3id.org/emmo#MolePerLitre",
}

# Unit IRIs BattINFO wrote by mistake before 0.8.0, read back as the symbol they
# stood for so that records published with them still import. Never emitted.
LEGACY_UNIT_IRIS: dict[str, str] = {
    # EMMO's class for the programming language C, written for degree Celsius.
    "https://w3id.org/emmo#EMMO_36a9bf69_483b_42fd_8a0c_7ac9206320bc": "°C",
    # WeightPercent and VolumePercent, two PercentQuantity classes, written as
    # the units of % (and wt%, percent, pct) and vol%.
    "https://w3id.org/emmo/domain/electrochemistry#electrochemistry_2c0e66c8_d58d_44b2_b0ce_ba55194bd505": "%",
    "https://w3id.org/emmo/domain/electrochemistry#electrochemistry_db37b358_b2f0_4e06_b6ae_8c56c8fbb6ba": "vol%",
}
CONVERTER_LABEL_TO_TYPE = {
    label: type_name
    for type_name, label in {
        "Aluminium": "Aluminium",
        "CarbonBlack": "Carbon black",
        "Copper": "Copper",
        "EthylMethylCarbonate": "EMC",
        "EthyleneCarbonate": "EC",
        "FluoroethyleneCarbonate": "FEC",
        "Graphite": "Graphite",
        "LithiumBisfluorosulfonylimide": "LiFSI",
        "LithiumElectrode": "Li-metal",
        "LithiumHexafluorophosphate": "LiPF6",
        "LithiumIronPhosphate": "LFP",
        "LithiumNickelManganeseCobaltOxide": "NMC",
        "Polypropylene": "PP",
        "PolyvinylideneFluoride": "PVDF",
        "StainlessSteel": "Stainless steel",
        "TrisTrimethylsilyPhosphite": "TMSPi",
        "VinyleneCarbonate": "VC",
    }.items()
}
CONVERTER_UNIT_TEXT_TO_TOKEN = {
    "1": "emmo:UnitOne",
    "C": "emmo:CelsiusTemperature",
    "°C": "emmo:CelsiusTemperature",
    "%": "unit:PERCENT",
    "g/cm3": "emmo:GramPerCubicCentiMetre",
    "mAh/cm2": "emmo:MilliAmpereHourPerSquareCentiMetre",
    "mAh/g": "unit:MilliA-HR-PER-GM",
    "mg/cm2": "unit:MilliGM-PER-CentiM2",
    "mPa.s": "unit:MilliPA-SEC",
    "mS/cm": "unit:MilliS-PER-CentiM",
    "mm": "unit:MilliM",
    "mol/L": "unit:MOL-PER-L",
    "uL": "unit:MicroL",
    "um": "emmo:MicroMetre",
}
CONVERTER_PROPERTY_TYPES = {
    "concentration": "AmountConcentration",
    "conductivity": "ElectrolyticConductivity",
    "d50_particle_size": "D50ParticleSize",
    "density": "Density",
    "diameter": "Diameter",
    "fill_volume": "Volume",
    "loading": "MassLoading",
    "mass_fraction": "MassFraction",
    "porosity": "Porosity",
    "rated_areal_discharge_capacity": "RatedCapacity",
    "rated_specific_discharge_capacity": "RatedCapacity",
    "temperature": "CelsiusTemperature",
    "thickness": "Thickness",
    "tortuosity": "Tortuosity",
    "viscosity": "DynamicViscosity",
    "volume_fraction": "VolumeFraction",
}
CONVERTER_COATING_PROPERTY_TYPES = {
    **CONVERTER_PROPERTY_TYPES,
    "thickness": "CalenderedCoatingThickness",
}
CONVERTER_FAMILY_TYPES = {
    "aqueous": "AqueousElectrolyte",
    "gel": "GelElectrolyte",
    "hybrid": "HybridElectrolyte",
    "ionic_liquid": "IonicLiquidElectrolyte",
    "organic": "OrganicElectrolyte",
    "solid": "SolidElectrolyte",
}
CONVERTER_FORMAT_TYPES = {
    "coin": "CoinCell",
    "cylindrical": "CylindricalBattery",
    "pouch": "PouchCell",
    "prismatic": "PrismaticBattery",
}
DOI_URL_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/(10\.\S+)$", re.IGNORECASE)
DOI_LITERAL_RE = re.compile(r"^(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)$")


def _citation_url_value(provenance: dict[str, Any] | None) -> str | None:
    if not isinstance(provenance, dict):
        return None
    citation = provenance.get("citation")
    if isinstance(citation, str):
        normalized = citation.strip()
        if normalized:
            extracted = _citation_doi_from_url(normalized)
            if extracted is not None:
                return f"https://doi.org/{extracted}"
            if DOI_LITERAL_RE.fullmatch(normalized):
                return f"https://doi.org/{normalized}"
            return normalized
    citation_doi = provenance.get("citation_doi")
    if isinstance(citation_doi, str):
        normalized = citation_doi.strip()
        if normalized:
            extracted = _citation_doi_from_url(normalized)
            if extracted is not None:
                return f"https://doi.org/{extracted}"
            return f"https://doi.org/{normalized}"
    return None


def _citation_doi_value(provenance: dict[str, Any] | None) -> str | None:
    return _citation_doi_from_url(_citation_url_value(provenance))


def _citation_to_jsonld(provenance: dict[str, Any] | None) -> dict[str, Any] | None:
    citation_url = _citation_url_value(provenance)
    if citation_url is None:
        return None
    node: dict[str, Any] = {"@id": citation_url, "@type": "schema:CreativeWork"}
    citation_doi = _citation_doi_value(provenance)
    if citation_doi is not None:
        node["bibo:doi"] = citation_doi
    return node


def _normalize_term(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized or None


def _entity_key(field: str, value: Any) -> str | None:
    """The ``entity_type_map.json`` key *value* names in *field*, or None."""
    key = _normalize_term(value)
    if key is None:
        return None
    field_map = _entity_type_map().get(field, {})
    if key in field_map:
        return key
    # The map keys use hyphens ("hard-carbon", "silicon-graphite", "li-metal");
    # accept the same term written with spaces, underscores, commas or slashes
    # ("hard carbon", "silicon, graphite", "silicon/graphite").
    variant = re.sub(r"[\s_,/]+", "-", key)
    return variant if variant in field_map else None


def _entity_mapping(field: str, value: Any) -> dict[str, Any] | None:
    key = _entity_key(field, value)
    return None if key is None else _entity_type_map()[field][key]


def _chemistry_text_node(value: Any, *, known: Container[str] | None = None) -> dict[str, Any] | None:
    """A cell's chemistry as text, when no battery class states it, or ``None``.

    The vocabulary types a recognised label (``Li-ion`` gives
    LithiumIonBattery). The cell-spec schema takes any other label as a
    literal, and this carries it: ``NMC622 | Graphite`` would otherwise reach
    the graph nowhere. *known* names the classes the emitter can write, when it
    leaves the others out.
    """
    if not isinstance(value, str) or not value.strip() or value.strip().lower() == "unknown":
        return None
    classes = (_entity_mapping("chemistry", value) or {}).get("battery_types", [])
    if any(known is None or name in known for name in classes):
        return None
    return {"@type": "schema:PropertyValue", "schema:propertyID": "chemistry", "schema:value": value.strip()}


def chemistry_lineage(value: Any) -> tuple[str, ...]:
    """The chemistry label *value* names, then every label broader than it.

    An older spelling (``alias_of``) or a synonym (``synonym_of``) stands for
    the label it points at, so ``"Li-MnO2"`` gives ``("li-mno2", "li-metal")``,
    ``"li-primary"`` gives ``("li-metal",)`` and ``"lithium-ion"`` gives
    ``("li-ion",)``. A value outside the vocabulary gives ``()``: it declares no
    chemistry class.
    """
    chemistry = _entity_type_map().get("chemistry", {})
    key = _entity_key("chemistry", value)
    if key is None:
        return ()
    label = chemistry[key].get("alias_of", chemistry[key].get("synonym_of"))
    if isinstance(label, str) and label in chemistry:
        key = label
    lineage: list[str] = []
    while key is not None and key not in lineage:
        lineage.append(key)
        broader = chemistry[key].get("broader")
        key = broader if isinstance(broader, str) and broader in chemistry else None
    return tuple(lineage)


def electrode_basis_battery_types(cell: Mapping[str, Any]) -> list[str]:
    """The battery classes the electrode bases of a cell add, positive first.

    The declared chemistry decides. An electrode basis adds its ``battery_types``
    only when its ``battery_types_chemistry`` label is the cell's chemistry, a
    label broader than it or a label narrower than it. So graphite, LTO and the
    lithium-ion positives add their classes to a li-ion cell only, a lithium
    negative adds LithiumMetalBattery to li-metal and the couples under it, and
    MnO2 adds LithiumManganeseDioxideBattery to li-mno2 and li-metal (li-primary
    included), never to a zinc cell.

    A chemistry outside the vocabulary declares no class. Then only the stated
    electrodes can say what the cell is: a positive basis adds its classes when
    its couple fixes the negative electrode and the cell is a full cell with
    that negative. So an MnO2 positive with a lithium negative adds
    LithiumManganeseDioxideBattery, since li-mno2 sits under li-metal, whose
    negative is lithium. Nothing else is added, and a half cell or a
    three-electrode cell, where lithium is the counter or reference electrode,
    gets none.

    *cell* is a cell-spec body or a specification dict: both name the fields
    ``chemistry``, ``positive_electrode_basis`` and ``negative_electrode_basis``.
    """
    lineage = chemistry_lineage(cell.get("chemistry"))
    types: list[str] = []
    if not lineage:
        for battery_type in _basis_types_from_the_negative(cell):
            if battery_type not in types:
                types.append(battery_type)
        return types
    for field in ("positive_electrode_basis", "negative_electrode_basis"):
        entry = _entity_mapping(field, cell.get(field)) or {}
        belongs_to = entry.get("battery_types_chemistry")
        if not isinstance(belongs_to, str):
            continue
        if belongs_to not in lineage and lineage[0] not in chemistry_lineage(belongs_to):
            continue
        for battery_type in entry.get("battery_types", []):
            if isinstance(battery_type, str) and battery_type not in types:
                types.append(battery_type)
    return types


def _negative_electrode_node(key: str | None) -> str | None:
    """The electrode a negative basis names: lithium, lithium-metal and li-metal are one."""
    if key is None:
        return None
    node_type = _entity_type_map().get("negative_electrode_basis", {}).get(key, {}).get("node_type")
    return node_type if isinstance(node_type, str) else key


def _basis_types_from_the_negative(cell: Mapping[str, Any]) -> list[str]:
    """The positive basis's battery classes for a cell whose chemistry declares none.

    Added only when the positive's couple (``battery_types_chemistry``, or a
    label broader than it) names a negative electrode on its chemistry entry,
    the record states that negative, and the cell is a full cell.
    """
    if _cell_configuration_key(cell) in _COUNTER_ELECTRODE_CONFIGURATIONS:
        return []
    stated = _negative_electrode_node(_entity_key("negative_electrode_basis", cell.get("negative_electrode_basis")))
    entry = _entity_mapping("positive_electrode_basis", cell.get("positive_electrode_basis")) or {}
    belongs_to = entry.get("battery_types_chemistry")
    if stated is None or not isinstance(belongs_to, str):
        return []
    chemistries = _entity_type_map().get("chemistry", {})
    required = next(
        (
            chemistries[label]["negative_electrode_basis"]
            for label in chemistry_lineage(belongs_to)
            if isinstance(chemistries[label].get("negative_electrode_basis"), str)
        ),
        None,
    )
    if required is None or _negative_electrode_node(required) != stated:
        return []
    return [battery_type for battery_type in entry.get("battery_types", []) if isinstance(battery_type, str)]


# A half cell or a three-electrode cell may use a metal as its counter or
# reference electrode, whatever couple the cell is about.
_COUNTER_ELECTRODE_CONFIGURATIONS = frozenset({"half-cell", "three-electrode", "three-electrode-cell"})


def _join_labels(labels: list[str]) -> str:
    return labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} and {labels[-1]}"


def chemistry_electrode_conflicts(cell: Mapping[str, Any]) -> list[str]:
    """Where a cell's negative electrode basis contradicts its chemistry, as messages.

    Judges what the record states, not the classes it emits. A couple defined by
    its negative electrode names it on its chemistry entry
    (``negative_electrode_basis``: lithium for li-metal, zinc for the zinc
    couples), and narrower labels inherit it. Two statements disagree when

    - the chemistry names a negative electrode and the record states another, or
    - the record states a negative electrode that only those couples have, the
      chemistry is not one of them, and the cell is not a half cell or a
      three-electrode cell (where lithium can be the counter electrode).

    A chemistry or a basis outside the vocabulary is not judged; the
    controlled-value check reports those.
    """
    lineage = chemistry_lineage(cell.get("chemistry"))
    stated = _entity_key("negative_electrode_basis", cell.get("negative_electrode_basis"))
    if not lineage or stated is None:
        return []
    chemistries = _entity_type_map().get("chemistry", {})
    electrode = _negative_electrode_node
    chemistry_text = str(cell.get("chemistry")).strip()
    stated_text = str(cell.get("negative_electrode_basis")).strip()
    required = next(
        (
            chemistries[label]["negative_electrode_basis"]
            for label in lineage
            if isinstance(chemistries[label].get("negative_electrode_basis"), str)
        ),
        None,
    )
    if required is not None:
        if electrode(required) == electrode(stated):
            return []
        return [
            f"chemistry '{chemistry_text}' is a couple whose negative electrode is {required}, "
            f"but negative_electrode_basis is '{stated_text}'. Correct whichever of the two is wrong."
        ]
    owners = [
        label
        for label, entry in chemistries.items()
        if "alias_of" not in entry
        and "synonym_of" not in entry
        and isinstance(entry.get("negative_electrode_basis"), str)
        and electrode(entry["negative_electrode_basis"]) == electrode(stated)
    ]
    if not owners or _cell_configuration_key(cell) in _COUNTER_ELECTRODE_CONFIGURATIONS:
        return []
    those = "that label" if len(owners) == 1 else "those labels"
    return [
        f"negative_electrode_basis '{stated_text}' is the negative electrode of {_join_labels(owners)} "
        f"cells and the couples under {those}, but chemistry is '{chemistry_text}'. State the couple "
        "the cell is, or set cell_configuration to half_cell or three_electrode_cell if the "
        f"{stated_text} is a counter or reference electrode."
    ]


# Role-based electrode holders. A cell that is not a full cell has no polarity to
# assign — the upstream ruling is to name the electrodes by role instead — so
# these holders carry the electrodes of a half cell or a three-electrode cell.
_ROLE_ELECTRODE_HOLDERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("working_electrode", "hasWorkingElectrode", ("WorkingElectrode",)),
    ("counter_electrode", "hasCounterElectrode", ("CounterElectrode",)),
    # The dedicated third electrode of a three-electrode cell. The field also
    # accepts the legacy string shorthand ('lithium', 'NHE'), handled where
    # the holders are applied.
    ("reference_electrode", "hasReferenceElectrode", ("ReferenceElectrode",)),
)


def _cell_configuration_key(cell: Mapping[str, Any]) -> str | None:
    """The cell configuration of a cell-spec / specification dict, entity-map keyed.

    An explicit ``cell_configuration`` wins. ``reference_electrode`` is the
    schema's half-cell marker ("counter/reference electrode for half-cell
    configurations") and remains the fallback for records that never state a
    configuration. Returns the hyphenated form ``entity_type_map.json`` is keyed
    on (``"half-cell"``), or None when neither is present.

    One reading, shared by the descriptor emitter, the canonical node builder and
    the role-holder typing above, so the three can never drift apart.
    """
    configuration = _normalize_term(cell.get("cell_configuration"))
    if configuration is None and cell.get("reference_electrode"):
        configuration = "half-cell"
    if configuration is None:
        return None
    return re.sub(r"[\s_,/]+", "-", configuration)


def _load_mapping_file(*parts: str) -> dict[str, Any]:
    packaged_path = resources.files("battinfo").joinpath("data", "mappings", "domain-battery", *parts)
    if packaged_path.is_file():
        with packaged_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    repo_root = Path(__file__).resolve().parents[3]
    asset_path = repo_root.joinpath("assets", "mappings", "domain-battery", *parts)
    if asset_path.is_file():
        with asset_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    return {"mappings": []}


def _load_profile_file(*parts: str) -> dict[str, Any]:
    packaged_path = resources.files("battinfo").joinpath("data", "profiles", "cell-spec", *parts)
    if packaged_path.is_file():
        with packaged_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    return {}


@lru_cache(maxsize=1)
def _property_type_map() -> dict[str, dict[str, str]]:
    """Property key -> its class term and IRI. The curated map wins, then the
    hand-kept entries fill keys it lacks. ``property_map.candidates.json`` is
    generated review input and types nothing: read first, it once typed
    ``charging_time`` as the Charging process and ``min_capacity`` as Capacity."""
    merged: dict[str, dict[str, str]] = {}

    for item in _load_mapping_file("property_map.curated.json").get("mappings", []):
        key = item.get("key")
        if not isinstance(key, str):
            continue

        term = item.get("class_pref_label") or item.get("class_label")
        iri = item.get("class_iri")
        if isinstance(term, str) and term and isinstance(iri, str) and iri:
            entry: dict[str, str] = {"term": term, "iri": iri}
            co_type = item.get("co_type")
            if isinstance(co_type, str) and co_type:
                entry["co_type"] = co_type
            co_type_pending = item.get("co_type_pending")
            if isinstance(co_type_pending, str) and co_type_pending:
                entry["co_type_pending"] = co_type_pending
            merged.setdefault(key, entry)

    for key, entry in MANUAL_PROPERTY_TYPES.items():
        merged.setdefault(key, entry)
    return merged


@lru_cache(maxsize=1)
def _bound_classes() -> dict[str, str]:
    """Class term -> the bound it names, ``"max"`` or ``"min"``.

    Read from the ``bound`` flag of ``property_map.curated.json``: a Maximum or
    Upper class names a maximum, a Minimum or Lower class a minimum. A quantity
    typed with such a class and given only that bound has the bound as its
    number (a ``max_value`` of 10 A on MaximumPulseChargingCurrent is that
    maximum, 10 A).
    """
    flags: dict[str, str] = {}
    for item in _load_mapping_file("property_map.curated.json").get("mappings", []):
        term = item.get("class_pref_label") or item.get("class_label")
        bound = item.get("bound")
        if isinstance(term, str) and bound in ("max", "min"):
            flags[term] = bound
    return flags


@lru_cache(maxsize=1)
def _descriptor_profile() -> dict[str, Any]:
    return _load_profile_file("profile.json")


@lru_cache(maxsize=1)
def _entity_type_map() -> dict[str, dict[str, dict[str, Any]]]:
    data = _load_mapping_file("entity_type_map.json")
    mappings = data.get("mappings")
    if not isinstance(mappings, dict):
        return {}

    normalized: dict[str, dict[str, dict[str, Any]]] = {}
    for field, field_map in mappings.items():
        if not isinstance(field, str) or not isinstance(field_map, dict):
            continue
        normalized[field] = {}
        for key, value in field_map.items():
            if isinstance(key, str) and isinstance(value, dict):
                normalized[field][key] = value
    return normalized


@lru_cache(maxsize=1)
def _material_name_map() -> dict[str, str]:
    """Return a dict mapping lowercase aliases to EMMO class terms."""
    data = _load_mapping_file("material_map.json")
    result: dict[str, str] = {}
    for item in data.get("mappings", []):
        emmo_class = item.get("emmo_class")
        if not isinstance(emmo_class, str) or not emmo_class:
            continue
        symbol = item.get("symbol", "")
        if symbol:
            result[symbol.lower()] = emmo_class
        for alias in item.get("aliases", []):
            if isinstance(alias, str) and alias:
                result[alias.lower()] = emmo_class
    return result


def _material_emmo_class(name: str) -> str | None:
    """Resolve a material name to its EMMO class term, or None if unknown."""
    if not isinstance(name, str) or not name:
        return None
    return _material_name_map().get(name.strip().lower())


@lru_cache(maxsize=1)
def _allowed_extension_terms() -> set[str]:
    data = _load_mapping_file("extension_policy.json")
    allowed = set()
    for item in data.get("allowed_extensions", []):
        term = item.get("term")
        if isinstance(term, str) and term:
            allowed.add(term)
    return allowed


@lru_cache(maxsize=1)
def _unit_type_map() -> dict[str, str]:
    """Unit symbol -> unit IRI. The curated map wins, then the hand-kept aliases, then
    the candidate map, so a reviewed entry can never be overridden by an unreviewed one
    (the candidate and hand-kept entries for degree Celsius once replaced the curated
    DegreeCelsius with EMMO's class for the programming language C)."""
    merged: dict[str, str] = {}

    def _add(table: dict[str, str]) -> None:
        for symbol, iri in table.items():
            merged.setdefault(symbol, iri)

    def _from_file(filename: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for item in _load_mapping_file(filename).get("mappings", []):
            symbol = item.get("symbol")
            iri = item.get("unit_iri")
            if isinstance(symbol, str) and symbol and isinstance(iri, str) and iri:
                out.setdefault(symbol, iri)
        return out

    _add(_from_file("unit_map.curated.json"))
    _add(MANUAL_UNIT_TYPES)
    _add(_from_file("unit_map.candidates.json"))
    return merged


def _property_type_term(name: str) -> str | None:
    """The EMMO class term mapped to a property key, or ``None`` when there is none.

    BattINFO never invents a class for an unmapped key (IDENTIFIER_POLICY.md
    section 14). The quantity node then carries only its value-basis class, see
    :func:`_descriptor_quantity_node`.
    """
    mapping = _property_type_map().get(name)
    if mapping and mapping.get("term"):
        return mapping["term"]
    return None


# Property-nature co-types that are declared in the curated map but not yet
# published in domain-battery + its context. The descriptor emits the entry's
# fallback ``co_type`` until the term lands, then flip the value here to True and
# the ``co_type_pending`` class is emitted instead. Keeps JSON-LD validation green.
# See docs/coincell-canonical.md §4.1 (RatedProperty).
# Still False at domain-battery 0.20.1 / domain-electrochemistry 0.36.0: RatedProperty
# was deliberately not added upstream (docs/internal/ontology-additions-needed.md §1).
PENDING_CO_TYPE_AVAILABLE: dict[str, bool] = {"RatedProperty": False}


def _property_co_type(name: str) -> str:
    """Resolve the measured/conventional co-type for a property key.

    Defaults to ``ConventionalProperty``. A curated entry may declare an explicit
    ``co_type`` and/or a ``co_type_pending`` upgrade that activates once the term is
    marked available in :data:`PENDING_CO_TYPE_AVAILABLE`.
    """
    entry = _property_type_map().get(name) or {}
    pending = entry.get("co_type_pending")
    if isinstance(pending, str) and PENDING_CO_TYPE_AVAILABLE.get(pending, False):
        return pending
    co_type = entry.get("co_type")
    if isinstance(co_type, str) and co_type:
        return co_type
    return "ConventionalProperty"


# Accepted alternative spellings -> canonical symbol as listed in unit_map.curated.json.
# Whole-string aliases are checked first (after whitespace trimming); the generic
# rewrites in :func:`normalize_unit_symbol` then handle ASCII exponents, micro
# prefixes, Ohm spellings and separator characters. The map symbols themselves are
# never rewritten, so lookups for canonical input are unchanged.
_UNIT_ALIASES: dict[str, str] = {
    "um": "µm",
    "micron": "µm",
    "microns": "µm",
    "micrometre": "µm",
    "micrometer": "µm",
    "degC": "°C",
    "deg C": "°C",
    "degrees C": "°C",
    "degree C": "°C",
    "℃": "°C",
    "celsius": "°C",
    "Celsius": "°C",
    "percent": "%",
    "pct": "%",
    "wt%": "%",
    "wt.%": "%",
    "vol.%": "vol%",
    "v/v%": "vol%",
    "l": "L",
    "litre": "L",
    "liter": "L",
    "ml": "mL",
    "cc": "cm3",
    "g/cc": "g/cm3",
    "sec": "s",
    "second": "s",
    "seconds": "s",
    "minute": "min",
    "minutes": "min",
    "hr": "h",
    "hour": "h",
    "hours": "h",
    "milliohm": "mΩ",
    "milliohms": "mΩ",
    "mohm": "mΩ",
    "ohm": "Ω",
    "ohms": "Ω",
    "mAh/gram": "mAh/g",
    # Current densities in product form ("mA cm-2", "A.m-2"); the separator
    # rewrites below turn the space into a dot before this lookup.
    "mA.cm-2": "mA/cm2",
    "mA.cm^-2": "mA/cm2",
    "A.cm-2": "A/cm2",
    "A.cm^-2": "A/cm2",
    "A.m-2": "A/m2",
    "A.m^-2": "A/m2",
    "amp": "A",
    "amps": "A",
    "volt": "V",
    "volts": "V",
    "gram": "g",
    "grams": "g",
    "kilogram": "kg",
    "kilograms": "kg",
}

_MICRO_PREFIX_RE = re.compile(r"^u(?=[A-Za-z])")
_OHM_SUFFIX_RE = re.compile(r"[Oo]hms?(?=$|/)")
_SEPARATOR_SPACE_RE = re.compile(r"\s*([/*·.^])\s*")


def normalize_unit_symbol(unit: str | None) -> str | None:
    """Map an input unit spelling to the canonical symbol used by the unit map.

    Canonical symbols pass through unchanged. Accepted alternative spellings are
    rewritten: ASCII exponents (``mg/cm^2`` -> ``mg/cm2``, ``g/cm³`` -> ``g/cm3``),
    ASCII micro prefixes (``um`` -> ``µm``), Ohm spellings (``mOhm`` / ``milliohm`` ->
    ``mΩ``, and the ohm sign U+2126 -> ``Ω``), the kelvin sign U+212A -> ``K``,
    product separators (``mPa*s`` / ``mPa·s`` -> ``mPa.s``), Celsius spellings
    (``degC`` / ``deg C`` -> ``°C``), and a short list of spelled-out names
    (``percent`` -> ``%``, ``hour`` -> ``h``). Case is kept, because it can change
    magnitude (``mV`` is a millivolt, ``MV`` a megavolt). Unknown strings are
    returned trimmed, so the caller can still fall back to ``schema:unitText``.
    """
    if not isinstance(unit, str):
        return None
    text = " ".join(unit.split())
    if not text:
        return None
    if text in _UNIT_ALIASES:
        return _UNIT_ALIASES[text]
    text = _SEPARATOR_SPACE_RE.sub(r"\1", text)
    text = text.replace("**", "^")
    text = text.replace("²", "2").replace("³", "3").replace("^2", "2").replace("^3", "3")
    text = text.replace("*", ".").replace("·", ".").replace("⋅", ".")
    # A remaining interior space is a product separator ("mPa s").
    text = text.replace(" ", ".")
    text = text.replace("μ", "µ")  # Greek mu (U+03BC) -> micro sign (U+00B5)
    text = text.replace("\u2126", "Ω").replace("\u212a", "K")  # ohm and kelvin signs -> the letters
    text = _MICRO_PREFIX_RE.sub("µ", text)
    text = _OHM_SUFFIX_RE.sub("Ω", text)
    return _UNIT_ALIASES.get(text, text)


# Percent spellings. normalize_unit_symbol folds %, percent, pct and " %" into
# "%", wt% and wt.% into "%" as well, and vol%, vol.% and v/v% into "vol%"; all
# of them are the unit PercentUnit. The basis is read from the spelling itself,
# before the fold drops it.
_PERCENT_SYMBOLS = frozenset({"%", "vol%"})
_MASS_PERCENT_SPELLINGS = frozenset({"wt%", "wt.%"})
# The class that carries a stated basis on a quantity that is not a fraction.
_PERCENT_BASIS_CLASS = {"mass": "WeightPercent", "volume": "VolumePercent"}
# The basis each fraction key has by definition: porosity is a volume fraction.
_FRACTION_BASIS = {"mass_fraction": "mass", "volume_fraction": "volume", "porosity": "volume"}


def _is_percent(unit: Any) -> bool:
    """True for every percent spelling the unit map accepts."""
    return isinstance(unit, str) and normalize_unit_symbol(unit) in _PERCENT_SYMBOLS


def _percent_basis(unit: Any) -> str | None:
    """The basis a percent spelling states: ``"mass"`` for wt% and wt.%,
    ``"volume"`` for vol%, vol.% and v/v%, and ``None`` for a plain percent
    (%, percent, pct) or a unit that is not a percent."""
    if not _is_percent(unit):
        return None
    if normalize_unit_symbol(unit) == "vol%":
        return "volume"
    if "".join(unit.split()).lower() in _MASS_PERCENT_SPELLINGS:
        return "mass"
    return None


def _quantity_percent_basis(quantity: Mapping[str, Any]) -> str | None:
    """The basis a quantity's percent unit states, from ``unit`` or ``unit_text``."""
    for field in ("unit", "unit_text"):
        basis = _percent_basis(quantity.get(field))
        if basis:
            return basis
    return None


def percent_basis_conflict(key: str, quantity: Any) -> str | None:
    """Why a fraction's percent unit contradicts the fraction, or ``None``.

    ``mass_fraction`` is by mass, ``volume_fraction`` and ``porosity`` by
    volume. A unit that states the other basis (``vol%`` on a mass fraction,
    ``wt%`` on a volume fraction or a porosity) contradicts the key. The
    JSON-LD export then publishes the value on [0, 1] without the stated
    basis; the emitter warns and validation reports
    ``semantic.percent_basis_mismatch``, a warning under every policy.
    """
    expected = _FRACTION_BASIS.get(key)
    if expected is None or not isinstance(quantity, Mapping):
        return None
    stated = _quantity_percent_basis(quantity)
    if stated is None or stated == expected:
        return None
    unit = quantity.get("unit") or quantity.get("unit_text")
    return (
        f"'{key}' is given in {unit}, a {stated} basis, but a {key.replace('_', ' ')} is by {expected}; "
        "the JSON-LD export publishes it as a fraction of 1 and drops the stated basis."
    )


def _percent_to_fraction(value: Any) -> float | None:
    """A percentage as a fraction of 1 (``41`` -> ``0.41``), or ``None`` if it is not a number.

    Divides in decimal, so 4.3 gives 0.043 and not 0.043000000000000003. Only
    a finite real number counts: text, even "95", is never scaled.
    """
    if not is_real_number(value):
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    fraction = float(number / 100)
    return fraction if math.isfinite(fraction) else None


def _fraction_quantity(name: str, quantity: dict[str, Any]) -> dict[str, Any]:
    """A fraction key's quantity on [0, 1]: a percent in any spelling is rescaled.

    ``porosity``, ``mass_fraction`` and ``volume_fraction`` are published with
    UnitOne. When the unit is a percent (``%``, ``percent``, ``pct``, ``wt%``,
    ``vol%`` and the rest), ``value``, ``typical_value``, the bounds and
    ``standard_deviation`` are divided by 100 and the unit becomes ``1``. If
    any of them is not a number, nothing is rescaled and the percent unit
    stays. A basis that contradicts the key warns.
    """
    problem = percent_basis_conflict(name, quantity)
    if problem:
        warnings.warn(f"semantic.percent_basis_mismatch: {problem}", stacklevel=3)
    unit = quantity.get("unit") or quantity.get("unit_text")
    if not _is_percent(unit):
        return quantity
    keys = [
        k
        for k in ("value", "typical_value", "min_value", "max_value", "standard_deviation")
        if quantity.get(k) is not None
    ]
    scaled = {k: _percent_to_fraction(quantity[k]) for k in keys}
    if not keys or any(v is None for v in scaled.values()):
        return quantity
    rescaled = {**quantity, **scaled, "unit": "1"}
    rescaled.pop("unit_text", None)
    return rescaled


def _unit_lookup_candidates(unit: str) -> list[str]:
    """Spellings to try, in order, against a unit table keyed by symbol."""
    candidates = [unit]
    normalized = normalize_unit_symbol(unit)
    if normalized and normalized not in candidates:
        candidates.append(normalized)
    if normalized:
        ascii_form = normalized.replace("µ", "u")
        if ascii_form not in candidates:
            candidates.append(ascii_form)
    return candidates


def _unit_iri(unit: str | None) -> str | None:
    if not isinstance(unit, str) or not unit:
        return None
    table = _unit_type_map()
    for candidate in _unit_lookup_candidates(unit):
        iri = table.get(candidate)
        if iri:
            return iri
    return None


def _converter_unit_token(unit: str | None) -> str | None:
    """Look up the converter-compatible unit token, accepting the same aliases as the IRI path."""
    if not isinstance(unit, str) or not unit:
        return None
    for candidate in _unit_lookup_candidates(unit):
        token = CONVERTER_UNIT_TEXT_TO_TOKEN.get(candidate)
        if token:
            return token
    return None


def _profile_binding_target(path: str, default: str) -> str:
    bindings = _descriptor_profile().get("field_bindings", {})
    binding = bindings.get(path, {})
    target = binding.get("jsonld_target")
    return target if isinstance(target, str) and target else default


# co_type token (on a quantity) -> EMMO property-nature class. RatedProperty is not
# yet published, so it falls back to ConventionalProperty (see ontology-additions-needed).
# "Nominal" also maps to ConventionalProperty: EMMO's NominalProperty is VIM's
# nominal property - one with NO magnitude (colour, blood type) - so typing a
# numeric datasheet value with it would be a false claim. A manufacturer's
# nominal rating is a value attributed by agreement: exactly ConventionalProperty.
_CO_TYPE_CLASS: dict[str, str] = {
    "Measured": "MeasuredProperty",
    "Conventional": "ConventionalProperty",
    "Nominal": "ConventionalProperty",
    "Rated": "ConventionalProperty",
}


def described_iri(spec_iri: Any) -> str | None:
    """Skolem IRI for the described individual of a spec record.

    ``<spec-IRI>#described`` names the individual under ``isDescriptionFor``
    (the hash form dereferences to the spec document itself, needs no redirect
    rules, and cannot be confused with the document). Naming the witness makes
    repeated ingest idempotent and lets other records reference the design;
    it asserts no identity with any instance.
    """
    if isinstance(spec_iri, str) and spec_iri and "#" not in spec_iri:
        return f"{spec_iri}#described"
    return None


# schema.org dimension slot -> the property keys that fill it, first hit wins.
# A cylinder's bounding box: diameter fills width AND depth.
_SCHEMA_DIMENSION_SOURCES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("schema:weight", ("mass",)),
    ("schema:height", ("height",)),
    ("schema:width", ("width", "diameter")),
    ("schema:depth", ("thickness", "depth", "diameter")),
)


def schema_dimension_nodes(properties: Any) -> dict[str, Any]:
    """schema.org dimension mirror for the ProductModel persona of a spec node.

    A schema.org-only consumer (product search, rich results) reads weight and
    dimensions off the product node; the EMMO quantities live on the described
    individual, so without this mirror the catalogue entry has no size at all.
    The EMMO encoding stays authoritative - these are convenience copies, the
    same way Wikidata ships wdt: truthy links beside the full statement model.
    """
    out: dict[str, Any] = {}
    if not isinstance(properties, Mapping):
        return out
    for target, keys in _SCHEMA_DIMENSION_SOURCES:
        for key in keys:
            quantity = properties.get(key)
            if not isinstance(quantity, Mapping):
                continue
            value = quantity.get("value")
            if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            node: dict[str, Any] = {"@type": "schema:QuantitativeValue", "schema:value": value}
            unit = quantity.get("unit") or quantity.get("unit_text")
            if unit:
                node["schema:unitText"] = unit
            out[target] = node
            break
    return out


# Measurement-parameter (condition) key -> EMMO class, for hasMeasurementParameter.
# Keys without a resolvable class fall through to a generic node; every
# parameter node carries the condition key as its skos:prefLabel.
_MEASUREMENT_PARAMETER_TERMS: dict[str, str] = {
    "c_rate": "CRate",
    # -ing names processes (discharging vs the noun charge); the -e spellings
    # stay tolerated for existing records. The directional keys take the
    # subclasses of CRate.
    "discharging_c_rate": "DischargingCRate",
    "charging_c_rate": "ChargingCRate",
    "discharge_c_rate": "DischargingCRate",
    "charge_c_rate": "ChargingCRate",
    # A P-rate is an indicator of the electric power at which the device is charged
    # or discharged (EMMO ChargingPRate, DischargingPRate), in W/Wh (WattPerWattHour).
    "charging_p_rate": "ChargingPRate",
    "discharging_p_rate": "DischargingPRate",
    # Depth of discharge is the charge ratio EMMO defines, discharged capacity over
    # rated capacity, in 1 (UnitOne) or % (PercentUnit). An energy ratio is another quantity.
    "depth_of_discharge": "DepthOfDischarge",
    "current": "ElectricCurrent",
    "current_density": "ElectricCurrentDensity",
    "temperature": "CelsiusTemperature",
    # The class the records context already gives the ambient_temperature key.
    "ambient_temperature": "AmbientCelsiusTemperature",
    "lower_voltage_limit": "LowerVoltageLimit",
    "upper_voltage_limit": "UpperVoltageLimit",
    "voltage": "Voltage",
    "state_of_charge": "StateOfCharge",
    "initial_state_of_charge": "StateOfCharge",
    "applied_pressure": "Pressure",
}

# Recognized reference-electrode couples: notation -> electrochemistry classes.
# A potential "vs Li/Li+" is a datum about the quantity, not a measurement
# parameter — it emits as a schema:valueReference qualifier on the quantity
# node. NOT as hasMetrologicalReference: EMMO's Quantity carries an exact
# cardinality of one MetrologicalReference, already filled by the unit, so a
# second filler would entail owl:sameAs between the volt and the reference
# electrode. Nodes are fully class-typed; the notation survives only as
# skos:prefLabel. Na/Na+ maps to SodiumBasedElectrode — the domain has no
# plain sodium-metal electrode class yet (see ontology-additions-needed).
_VOLTAGE_REFERENCE_COUPLES: dict[str, tuple[str, ...]] = {
    "li/li+": ("ReferenceElectrode", "LithiumElectrode"),
    "na/na+": ("ReferenceElectrode", "SodiumBasedElectrode"),
    "she": ("ReferenceElectrode", "StandardHydrogenElectrode"),
    "nhe": ("ReferenceElectrode", "NormalHydrogenElectrode"),
    "rhe": ("ReferenceElectrode", "ReversibleHydrogenElectrode"),
    "sce": ("ReferenceElectrode", "SaturatedCalomelElectrode"),
    "ag/agcl": ("ReferenceElectrode", "SilverChlorideElectrode"),
    "zn/zn2+": ("ReferenceElectrode", "ZincElectrode"),
}


def _voltage_reference_node(raw_value: Any) -> dict[str, Any] | None:
    """A ``voltage_reference`` condition value -> a class-typed reference node.

    Accepts the quantity form (``{"value_text": "Li/Li+"}``) or a bare string;
    a leading "vs"/"versus" is tolerated. A recognized couple resolves to
    electrochemistry classes; an unrecognized notation still emits an honest
    named ``schema:PropertyValue`` carrying the text, so nothing is dropped.
    """
    if isinstance(raw_value, Mapping):
        raw = raw_value.get("value_text") or raw_value.get("value")
    else:
        raw = raw_value
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    key = text.lower()
    for prefix in ("vs. ", "vs ", "versus "):
        if key.startswith(prefix):
            key = key[len(prefix) :].strip()
            break
    classes = _VOLTAGE_REFERENCE_COUPLES.get(key)
    if classes:
        return {"@type": list(classes), "skos:prefLabel": text}
    return {
        "@type": "schema:PropertyValue",
        "schema:propertyID": "voltage_reference",
        "schema:value": text,
    }


#: Sample-statistic key -> the ``schema:propertyID`` naming it on the qualifier
#: node, and whether it carries the quantity's unit. A standard deviation is in
#: the same unit as the value it qualifies; a count is dimensionless.
_SAMPLE_STATISTIC_TERMS: tuple[tuple[str, bool], ...] = (
    ("standard_deviation", True),
    ("sample_count", False),
)


def _apply_sample_statistics(node: dict[str, Any], quantity: Mapping[str, Any], unit: Any = None) -> None:
    """Attach ``standard_deviation`` / ``sample_count`` to a quantity node.

    Emitted as ``schema:valueReference`` qualifiers on the SAME property node —
    the ``qualifier_relation`` the cell-spec profile has declared since it was
    written — so a spread stays attached to the number it describes instead of
    becoming a second, competing property of the thing.

    Why ``schema:PropertyValue`` and not an EMMO class: there is none. The EMMO
    closure this release pins has no ``StandardDeviation``, ``Variance`` or
    ``SampleCount`` (see docs/internal/ontology-additions-needed.md). It does
    have ``MetrologicalUncertainty``, and that is deliberately NOT used: a sample
    standard deviation over eight electrode discs describes the spread of a
    population of distinct objects, not the uncertainty attributed to one
    measurand, and typing it as uncertainty would be a category claim the number
    does not support. A named ``schema:PropertyValue`` says exactly what is
    there and nothing more, and flips to the EMMO class the day one is published.
    """
    for key, carries_unit in _SAMPLE_STATISTIC_TERMS:
        value = quantity.get(key)
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        qualifier: dict[str, Any] = {
            "@type": "schema:PropertyValue",
            "schema:propertyID": key,
            "schema:value": value,
        }
        if carries_unit and unit:
            qualifier["schema:unitText"] = unit
        _append_value_reference(node, qualifier)


def _append_value_reference(node: dict[str, Any], qualifier: dict[str, Any]) -> None:
    """Attach a qualifier under ``schema:valueReference``, growing a list as needed."""
    existing = node.get("schema:valueReference")
    if existing is None:
        node["schema:valueReference"] = qualifier
    elif isinstance(existing, list):
        existing.append(qualifier)
    else:
        node["schema:valueReference"] = [existing, qualifier]


def _condition_qualifier(ckey: str, cqty: Mapping[str, Any]) -> dict[str, Any] | None:
    """A reference condition on a DECLARED value as a named qualifier.

    Datasheet conditions ("at 0.2C, 25 degC") define the rating; they are not
    evidence that a measurement occurred, so they must not ride ``isOutputOf``
    (a mereological relation asserting a real process). A named
    ``schema:PropertyValue`` under ``schema:valueReference`` states exactly
    what is there: this number is qualified by that condition. A non-blank
    ``value_text`` is also the qualifier's ``schema:description``, beside the
    number or, for a text-only condition, beside the same text in ``schema:value``.
    """
    value = cqty.get("value")
    if value is None:
        value = cqty.get("typical_value")
    text = cqty.get("value_text")
    if value is None and not text:
        return None
    qualifier: dict[str, Any] = {
        "@type": "schema:PropertyValue",
        "schema:propertyID": ckey,
        "schema:value": value if value is not None else text,
    }
    if isinstance(text, str) and text.strip():
        qualifier["schema:description"] = text
    unit = cqty.get("unit") or cqty.get("unit_text")
    if value is not None and unit:
        qualifier["schema:unitText"] = unit
    return qualifier


def _bound_value(value: Any) -> int | float | None:
    """A ``min_value`` or ``max_value`` that can be published: a finite real number."""
    return value if is_real_number(value) else None


def _bound_as_number(term: str | None, lower: Any, upper: Any) -> int | float | None:
    """The single bound that is the quantity's number, or ``None``.

    Only where the curated property map flags the class as that bound
    (:func:`_bound_classes`) and only that bound is given: ``max_value`` on a
    Maximum class, ``min_value`` on a Minimum class. Never for any other class,
    where a bound is not the value.
    """
    flag = _bound_classes().get(term.split(":", 1)[-1]) if term else None
    if flag == "max" and upper is not None and lower is None:
        return upper
    if flag == "min" and lower is not None and upper is None:
        return lower
    return None


# Keys that carry something a reader can use. A quantity node with none of
# them is left out, with a warning.
_QUANTITY_DATA_KEYS = ("hasNumericalPart", "hasStringValue", "schema:minValue", "schema:maxValue")


def _add_string_value(node: dict[str, Any], text: Any) -> None:
    """Add non-blank *text* to the node's ``hasStringValue``, growing a list for a second one."""
    if not isinstance(text, str) or not text.strip():
        return
    existing = node.get("hasStringValue")
    if existing is None:
        node["hasStringValue"] = text
    elif isinstance(existing, list):
        if text not in existing:
            existing.append(text)
    elif existing != text:
        node["hasStringValue"] = [existing, text]


def _descriptor_quantity_node(name: str, quantity: dict[str, Any], *, term: str | None = None) -> dict[str, Any] | None:
    """One EMMO quantity node: ``[class, value-basis class]`` with its number,
    unit, bounds, text, sample statistics and conditions.

    The number is ``value``, else ``typical_value``, else, when neither is
    given, the one bound the class names (:func:`_bound_as_number`).
    ``hasNumberValue`` is ``xsd:double`` and carries a finite real number only
    (:func:`battinfo._util.is_real_number`). A string in ``value`` or
    ``typical_value``, which the schema refuses, is never coerced, not even
    "3.6": it is published as ``hasStringValue`` beside ``value_text``, with a
    ``semantic.value_text_only`` warning. ``min_value`` and ``max_value`` are
    kept when they are numbers, as ``schema:minValue`` and
    ``schema:maxValue``. A percent unit
    in any spelling is PercentUnit; on a key that is not a fraction, a spelling
    that states a basis (``wt%``, ``vol%``) adds WeightPercent or VolumePercent
    to the node's classes. The fraction keys (``porosity``, ``mass_fraction``,
    ``volume_fraction``) are rescaled from a percent to [0, 1] first, see
    :func:`_fraction_quantity`. A quantity with no number, bound or
    ``value_text`` warns ``semantic.quantity_not_emitted`` and gives ``None``.
    """
    if not isinstance(quantity, dict):
        return None

    fraction = name in _FRACTION_PROPERTY_TERMS
    if fraction:
        quantity = _fraction_quantity(name, quantity)
    resolved_term = term or _property_type_term(name) or _FRACTION_PROPERTY_TERMS.get(name)
    co_token = quantity.get("value_basis", quantity.get("co_type"))
    co_class = _CO_TYPE_CLASS.get(co_token) if isinstance(co_token, str) else None
    basis_class = co_class or _property_co_type(name)
    node: dict[str, Any]
    if resolved_term:
        node = {"@type": [resolved_term, basis_class]}
        # Human layer: carry the class prefLabel on the instance node so readers
        # need not dereference EMMO to see what the quantity is.
        node["skos:prefLabel"] = resolved_term.split(":", 1)[-1]
    else:
        # No mapped class: the value-basis class is the only type and the record
        # key names the quantity. Callers warn semantic.property_unmapped.
        node = {"@type": [basis_class], "skos:prefLabel": name}
    percent_class = None if fraction else _PERCENT_BASIS_CLASS.get(_quantity_percent_basis(quantity) or "")
    if percent_class:
        node["@type"].append(percent_class)

    lower = _bound_value(quantity.get("min_value"))
    upper = _bound_value(quantity.get("max_value"))
    # hasNumberValue carries a finite real number only. A dict that skipped
    # validation may hold text in value: it goes out as hasStringValue, beside
    # value_text, and is never coerced here.
    value, typical = quantity.get("value"), quantity.get("typical_value")
    primary = value if is_real_number(value) else typical if is_real_number(typical) else None
    if value is None and typical is None:
        primary = _bound_as_number(resolved_term, lower, upper)
    if primary is not None:
        node["hasNumericalPart"] = {"@type": "RealData", "hasNumberValue": primary}
    if lower is not None:
        node["schema:minValue"] = lower
    if upper is not None:
        node["schema:maxValue"] = upper

    text = next((item.strip() for item in (value, typical) if isinstance(item, str) and item.strip()), None)
    if text is not None:
        warnings.warn(
            f"semantic.value_text_only: '{name}' value '{text}' is text, not a number - the JSON-LD "
            "export carries it as text (hasStringValue), not as a number. Put the number in "
            "value and the wording in value_text.",
            stacklevel=2,
        )
    for item in (quantity.get("value_text"), value, typical):
        _add_string_value(node, item)

    unit = quantity.get("unit") or quantity.get("unit_text")
    iri = _unit_iri(unit)
    if iri:
        node["hasMeasurementUnit"] = iri
    elif unit:
        node["schema:unitText"] = unit

    _apply_sample_statistics(node, quantity, unit)

    conditions = quantity.get("conditions")
    if isinstance(conditions, dict):
        # Conditions on a MEASURED value describe the measurement that produced
        # it: parameters ride an anonymous isOutputOf measurement node (CHAMEO's
        # hasMeasurementParameter domain is the process — hanging it on the
        # quantity would classify the property AS a process). Conditions on a
        # DECLARED value (Conventional/Nominal/Rated) define the rating — no
        # measurement is asserted to have occurred, so they emit as named
        # schema:valueReference qualifiers instead. voltage_reference is a
        # datum of the quantity either way and always rides valueReference
        # (never hasMetrologicalReference — the unit already fills EMMO's
        # exactly-one MetrologicalReference slot).
        measured = "MeasuredProperty" in node["@type"]
        params: list[dict[str, Any]] = []
        for ckey in sorted(conditions):
            cqty = conditions[ckey]
            if ckey == "voltage_reference":
                ref = _voltage_reference_node(cqty)
                if ref is not None:
                    _append_value_reference(node, ref)
                continue
            if not isinstance(cqty, dict):
                continue
            if measured:
                from battinfo.jsonld import temperature_class  # noqa: PLC0415

                cterm = _MEASUREMENT_PARAMETER_TERMS.get(ckey)
                cnode = _descriptor_quantity_node(ckey, cqty, term=cterm and temperature_class(cterm, cqty.get("unit")))
                if cnode is not None:
                    cnode["skos:prefLabel"] = ckey
                    params.append(cnode)
            else:
                qualifier = _condition_qualifier(ckey, cqty)
                if qualifier is not None:
                    _append_value_reference(node, qualifier)
        if params:
            node["isOutputOf"] = {
                "@type": "BatteryMeasurement",
                "hasMeasurementParameter": params[0] if len(params) == 1 else params,
            }

    if not any(key in node for key in _QUANTITY_DATA_KEYS):
        warnings.warn(
            f"semantic.quantity_not_emitted: '{name}' has no value, typical_value, min_value, "
            "max_value or value_text that the JSON-LD export can carry, so it is left out.",
            stacklevel=2,
        )
        return None
    return node


# Dimensionless fraction keys -> EMMO class. They are published on [0, 1] with
# UnitOne: a value in any percent spelling is rescaled (_fraction_quantity).
_FRACTION_PROPERTY_TERMS = {
    "mass_fraction": "MassFraction",
    "volume_fraction": "VolumeFraction",
    "porosity": "Porosity",
}

# Canonical descriptor EMMO terms for property keys not carried by the curated map,
# plus holder-specific specializations. Resolution falls through to the curated map
# (``_property_type_term``) for any key not listed here, so curated capacity terms
# (AreicCapacity / DischargingSpecificCapacity / TheoreticalCapacity / Mass / Diameter /
# Tortuosity / D50ParticleSize …) win. NOTE: distinct from the converter-compatible
# CONVERTER_PROPERTY_TYPES, which (legacy) types normalized capacities as RatedCapacity.
_DESCRIPTOR_PROPERTY_TERMS: dict[str, str] = {
    "concentration": "AmountConcentration",
    "conductivity": "ElectrolyticConductivity",
    "viscosity": "DynamicViscosity",
    "density": "Density",
    "temperature": "CelsiusTemperature",
    "fill_volume": "Volume",
    "loading": "MassLoading",
    "calendered_density": "CalenderedDensity",
}
# Coating loading is the active-mass loading; coating thickness is the calendered value.
# dry_thickness is the as-dried (pre-calendering) value — DryCoatingThickness landed in
# domain-electrochemistry 0.36.0.
_DESCRIPTOR_COATING_PROPERTY_TERMS: dict[str, str] = {
    **_DESCRIPTOR_PROPERTY_TERMS,
    "loading": "ActiveMassLoading",
    "areal_loading": "ActiveMassLoading",
    "thickness": "CalenderedCoatingThickness",
    "calendered_thickness": "CalenderedCoatingThickness",
    "calendered_coating_thickness": "CalenderedCoatingThickness",
    "dry_thickness": "DryCoatingThickness",
    "dry_coating_thickness": "DryCoatingThickness",
}

# Electrode-spec / electrode design values. Same specializations as the coating
# (an electrode's loading IS its coating's active-mass loading — authors put it
# at whichever level reads naturally, and both map to the same EMMO class), plus
# the areal capacity terms an electrode design states.
_ELECTRODE_PROPERTY_TERMS: dict[str, str] = {
    **_DESCRIPTOR_COATING_PROPERTY_TERMS,
    "areal_capacity": "AreicCapacity",
    "nominal_areal_capacity": "AreicCapacity",
    "reversible_areal_capacity": "AreicCapacity",
}

# NOTE: a new ``_<holder>_PROPERTY_TERMS`` table must be registered in
# :data:`COMPONENT_PROPERTY_TERM_TABLES` (defined below, once every table exists).
# The semantic validator derives its "resolves without the curated map" key set from
# that tuple, so an unregistered table makes the validator warn about keys the
# emitter maps — the drift that shipped ``areal_capacity`` warnings.


def _descriptor_property_nodes(prop: Any, *, term_overrides: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Emit ``hasProperty`` nodes for an arbitrary holder property dict.

    Every quantity becomes a ``[EMMOClass, co-type]`` node via the curated
    property map (with optional holder-specific ``term_overrides``) through the
    shared :func:`_descriptor_quantity_node`; the fraction keys are rescaled to
    [0, 1] with UnitOne there. This is the generic, holder-agnostic emitter that
    lets any curated property attach to any component, rather than a per-holder
    whitelist.
    """
    out: list[dict[str, Any]] = []
    if not isinstance(prop, dict):
        return out
    overrides = term_overrides or {}
    for name in sorted(prop):
        quantity = prop[name]
        if not isinstance(quantity, dict):
            continue
        term = overrides.get(name) or _FRACTION_PROPERTY_TERMS.get(name) or _property_type_term(name)
        node = _descriptor_quantity_node(name, quantity, term=term)
        if node:
            out.append(node)
    return out


def schema_quantity_fields(quantity: Mapping[str, Any]) -> dict[str, Any]:
    """The schema.org value fields of a quantity, for ``schema:PropertyValue``
    and ``schema:QuantitativeValue`` nodes.

    ``schema:value`` is ``value``, else ``typical_value``, else ``value_text``;
    a non-blank ``value_text`` is also ``schema:description``, so the text is
    there whether or not a number is (the records contexts map ``value_text``
    to ``schema:description``);
    ``schema:minValue`` and ``schema:maxValue`` are the bounds; and
    ``schema:unitText`` is ``unit``, else ``unit_text``. A field the quantity
    lacks is left out, so a range-only quantity gives its bounds and unit.
    """
    out: dict[str, Any] = {}
    for key in ("value", "typical_value", "value_text"):
        value = quantity.get(key)
        if value is not None and value != "":
            out["schema:value"] = value
            break
    text = quantity.get("value_text")
    if isinstance(text, str) and text.strip():
        out["schema:description"] = text
    for key, term in (("min_value", "schema:minValue"), ("max_value", "schema:maxValue")):
        if quantity.get(key) is not None:
            out[term] = quantity[key]
    unit = quantity.get("unit") or quantity.get("unit_text")
    if unit:
        out["schema:unitText"] = unit
    return out


def _quantity_to_jsonld(quantity: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(quantity, dict):
        return None

    fields = schema_quantity_fields(quantity)
    if not fields:
        return None
    out: dict[str, Any] = {"@type": "schema:QuantitativeValue", **fields}
    if quantity.get("value") is None and quantity.get("typical_value") is not None:
        # A typical value is a value attributed by convention: emit it as the
        # schema:value and co-type the node so the nature stays explicit
        # (no battinfo:typicalValue duplicate of the schema/EMMO forms).
        # ConventionalProperty, never NominalProperty: EMMO's NominalProperty
        # means a property with no magnitude.
        out["@type"] = ["schema:QuantitativeValue", "ConventionalProperty"]

    unit_uri = quantity.get("unit_uri")
    if unit_uri:
        out["schema:unitCode"] = unit_uri

    return out


def _agent_to_jsonld(agent: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(agent, dict):
        return None
    out: dict[str, Any] = {"@type": "schema:Organization"}
    if agent.get("name"):
        out["schema:name"] = agent["name"]
    if agent.get("organization"):
        out["schema:legalName"] = agent["organization"]
    if agent.get("email"):
        out["schema:email"] = agent["email"]
    if agent.get("orcid"):
        out["schema:identifier"] = agent["orcid"]
    if len(out) == 1:
        return None
    return out


def _manufacturer_to_jsonld(manufacturer: Any) -> dict[str, Any] | None:
    if isinstance(manufacturer, str) and manufacturer.strip():
        return {"@type": "schema:Organization", "schema:name": manufacturer}
    if isinstance(manufacturer, dict):
        return _agent_to_jsonld(manufacturer)
    return None


def _agent_text_node(name: Any) -> dict[str, Any] | None:
    """A manufacturer or supplier (a name, or an Organization object) as a schema:Organization node."""
    if isinstance(name, Mapping):
        return organization_ref_node(name)
    if isinstance(name, str) and name.strip():
        return {"@type": "schema:Organization", "schema:name": name}
    return None


def organization_ref_node(org: Mapping[str, Any]) -> dict[str, Any] | None:
    """An Organization object as a schema:Organization node. Its BattINFO organization IRI
    (``id``) is the node's ``@id``; an external one (``same_as``: ROR, Wikidata) is
    ``schema:sameAs``, or the ``@id`` when there is no BattINFO one."""
    if not org.get("name"):
        return None
    node: dict[str, Any] = {"@type": "schema:Organization", "schema:name": org["name"]}
    if org.get("id"):
        node = {"@id": org["id"], **node}
    if org.get("same_as"):
        if "@id" in node:
            node["schema:sameAs"] = {"@id": org["same_as"]}
        else:
            node = {"@id": org["same_as"], **node}
    if org.get("url"):
        node["schema:url"] = org["url"]
    return node


def _comment_value(comment: Any) -> list[str] | str | None:
    if isinstance(comment, str) and comment:
        return comment
    if isinstance(comment, list):
        values = [item for item in comment if isinstance(item, str) and item]
        if values:
            return values
    return None


def _merge_text_values(*values: Any) -> list[str] | str | None:
    merged: list[str] = []
    for value in values:
        normalized = _comment_value(value)
        if isinstance(normalized, str):
            merged.append(normalized)
        elif isinstance(normalized, list):
            merged.extend(normalized)
    if not merged:
        return None
    deduped = list(dict.fromkeys(merged))
    return deduped[0] if len(deduped) == 1 else deduped


def _property_value_node(property_id: str, name: str, value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    return {
        "@type": "schema:PropertyValue",
        "schema:propertyID": property_id,
        "schema:name": name,
        "schema:value": value,
    }


def _descriptor_construction_to_jsonld(construction: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(construction, dict):
        return []

    nodes: list[dict[str, Any]] = []
    for property_id, name in (
        ("construction.assembly_type", "Assembly Type"),
        ("construction.assembly_sequence", "Assembly Sequence"),
        ("construction.layering", "Layering"),
        ("construction.layer_count", "Layer Count"),
        ("construction.comment", "Construction Comment"),
    ):
        value = construction.get(property_id.rsplit(".", 1)[-1])
        node = _property_value_node(property_id, name, value)
        if node is not None:
            nodes.append(node)
    return nodes


_ASSEMBLY_QUANTITY_TERMS = {"electrode_length": "Length", "jellyroll_volume": "Volume"}
_ASSEMBLY_COUNT_FIELDS = (
    ("cathode_sheet_count", "Cathode Sheet Count"),
    ("anode_sheet_count", "Anode Sheet Count"),
    ("separator_sheet_count", "Separator Sheet Count"),
    ("winding_turns", "Winding Turns"),
)


def _descriptor_electrode_assembly_to_jsonld(construction: dict[str, Any] | None) -> dict[str, Any] | None:
    """Emit an ElectrodeStack / WoundStack node from construction geometry fields.

    Returns ``None`` unless at least one assembly-geometry field is present. Sheet counts
    and winding turns (dimensionless) emit as ``schema:additionalProperty``; the
    ``electrode_length`` / ``jellyroll_volume`` quantities ride the generic property emitter.
    """
    if not isinstance(construction, dict):
        return None
    has_geometry = any(construction.get(key) is not None for key, _ in _ASSEMBLY_COUNT_FIELDS) or any(
        construction.get(key) for key in _ASSEMBLY_QUANTITY_TERMS
    )
    if not has_geometry:
        return None

    assembly_type = str(construction.get("assembly_type") or "").lower()
    layering = str(construction.get("layering") or "").lower()
    is_wound = assembly_type == "wound" or "jelly" in layering or construction.get("winding_turns") is not None
    # WoundStack is the EMMO prefLabel (domain-electrochemistry 0.36.0); JellyRoll and
    # SwissRoll are its altLabels, so only WoundStack resolves through a context.
    node: dict[str, Any] = {"@type": "WoundStack" if is_wound else "ElectrodeStack"}

    quantities = {key: construction[key] for key in _ASSEMBLY_QUANTITY_TERMS if construction.get(key)}
    prop_nodes = _descriptor_property_nodes(quantities, term_overrides=_ASSEMBLY_QUANTITY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes

    count_nodes: list[dict[str, Any]] = []
    for key, label in _ASSEMBLY_COUNT_FIELDS:
        count_node = _property_value_node(f"construction.{key}", label, construction.get(key))
        if count_node is not None:
            count_nodes.append(count_node)
    if count_nodes:
        node["schema:additionalProperty"] = count_nodes[0] if len(count_nodes) == 1 else count_nodes

    return node if len(node) > 1 else None


_FORMAT_CASE_TYPE = {
    "coin": "CoinCase",
    "cylindrical": "CylindricalCase",
    "pouch": "PouchCase",
    "prismatic": "PrismaticCase",
}
# Authored housing part type -> EMMO class. The seal/vent/CID/insulator-ring/gasket
# entries landed in domain-electrochemistry 0.36.0; before that they fell through to
# the schema:Thing fallback with a semantic.hardware_part_unmapped warning.
_HARDWARE_PART_TYPE = {
    "lid": "CellLid",
    "can": "CellCan",
    "cap": "CellLid",
    "spring": "Spring",
    "wave spring": "WaveSpring",
    "wave-spring": "WaveSpring",
    "spacer": "Spacer",
    "seal": "Seal",
    "gasket": "Gasket",
    "vent": "SafetyVent",
    "safety vent": "SafetyVent",
    "cid": "CurrentInterruptDevice",
    "current interrupt device": "CurrentInterruptDevice",
    "insulator": "InsulatorRing",
    "insulator ring": "InsulatorRing",
}


def _descriptor_housing_to_jsonld(housing: Any, fmt: Any) -> dict[str, Any]:
    """Emit the Housing model as JSON-LD relations (hasCase / hasConstituent).

    Returns a {relation: node-or-list} dict to merge into the battery node. Each part is a
    holder; its ``property`` dict rides the generic property emitter.
    """
    if not isinstance(housing, dict):
        return {}
    relations: dict[str, Any] = {}

    def _part_node(part: dict[str, Any]) -> dict[str, Any]:
        raw_type = str(part.get("type") or "").strip()
        mapped = _HARDWARE_PART_TYPE.get(raw_type.lower())
        node: dict[str, Any] = {"@type": mapped or "schema:Thing"}
        if mapped is None and raw_type:
            # An out-of-vocabulary part has no EMMO class yet. Preserve the authored
            # label instead of erasing it, and warn - matching the
            # ConventionalProperty fallback pattern.
            node["skos:prefLabel"] = raw_type
            node["schema:additionalType"] = raw_type
            warnings.warn(
                f"semantic.hardware_part_unmapped: housing part type {raw_type!r} has "
                "no curated EMMO class - it is emitted as schema:Thing carrying the "
                "authored label (skos:prefLabel / schema:additionalType) and will not "
                "survive a round-trip as a typed part. File a mapping in "
                "assets/mappings/domain-battery.",
                stacklevel=2,
            )
        if part.get("material"):
            node["schema:material"] = part["material"]
        if part.get("coating"):
            node["hasCoating"] = {"schema:material": part["coating"]}
        _converter_component_metadata(node, part)
        part_props = _descriptor_property_nodes(part.get("property"))
        if part_props:
            node["hasProperty"] = part_props[0] if len(part_props) == 1 else part_props
        return node

    # lid/can are constituents of the case; spring/spacer/cap sit at cell level.
    parts = [p for p in (housing.get("parts") or []) if isinstance(p, dict)]
    cap = housing.get("cap")
    if isinstance(cap, dict):
        parts.append({**cap, "type": cap.get("type") or "cap"})
    case_parts = [p for p in parts if p.get("type") in ("lid", "can")]
    cell_parts = [p for p in parts if p.get("type") not in ("lid", "can")]

    case = housing.get("case")
    if isinstance(case, dict):
        case_type = _FORMAT_CASE_TYPE.get(str(fmt), "Case")
        mat_class = _material_emmo_class(case["material"]) if case.get("material") else None
        node = {"@type": [case_type, mat_class] if mat_class else case_type}
        if case.get("size_code"):
            node["schema:size"] = case["size_code"]
        if not mat_class and case.get("material"):
            node["schema:material"] = case["material"]
        if case.get("coating"):
            node["hasCoating"] = {"schema:material": case["coating"]}
        _converter_component_metadata(node, case)
        props = _descriptor_property_nodes(case.get("property"))
        if props:
            node["hasProperty"] = props[0] if len(props) == 1 else props
        case_constituents = [_part_node(p) for p in case_parts]
        if case_constituents:
            node["hasConstituent"] = case_constituents[0] if len(case_constituents) == 1 else case_constituents
        relations["hasCase"] = node
    else:
        # No case node: lid/can fall back to cell-level constituents.
        cell_parts = case_parts + cell_parts

    terminal_nodes: list[dict[str, Any]] = []
    for terminal in housing.get("terminals") or []:
        if not isinstance(terminal, dict):
            continue
        node = {"@type": "Terminal"}
        if terminal.get("polarity"):
            node["schema:additionalType"] = terminal["polarity"]
        if terminal.get("material"):
            node["schema:material"] = terminal["material"]
        _converter_component_metadata(node, terminal)
        props = _descriptor_property_nodes(terminal.get("property"))
        if props:
            node["hasProperty"] = props[0] if len(props) == 1 else props
        terminal_nodes.append(node)

    # Terminals list under hasConstituent with the other assembly parts:
    # hasTerminal has no term in the context or ontology (upstream ask), so
    # emitting it would silently drop the terminals at expansion.
    constituents: list[dict[str, Any]] = list(terminal_nodes)
    for seal in housing.get("seals") or []:
        if not isinstance(seal, dict):
            continue
        node = {"@type": "Seal"}
        if seal.get("material"):
            node["schema:material"] = seal["material"]
        _converter_component_metadata(node, seal)
        props = _descriptor_property_nodes(seal.get("property"))
        if props:
            node["hasProperty"] = props[0] if len(props) == 1 else props
        constituents.append(node)
    constituents.extend(_part_node(p) for p in cell_parts)
    if constituents:
        relations["hasConstituent"] = constituents[0] if len(constituents) == 1 else constituents

    return relations


def _coin_dict_from_housing(housing: Any) -> dict[str, Any]:
    """Project a Housing dict back to the legacy coin_hardware shape for the coin emitters.

    Lets the existing, round-trip-tested coin emitters keep working byte-for-byte after the
    ``coin_hardware`` field was retired in favour of ``housing``.
    """
    if not isinstance(housing, dict):
        return {}
    out: dict[str, Any] = {}
    case = housing.get("case")
    if isinstance(case, dict):
        node = {
            key: case[key]
            for key in ("size_code", "material", "coating", "manufacturer", "supplier", "product_id")
            if case.get(key) is not None
        }
        if case.get("property"):
            node["property"] = case["property"]
        if case.get("comment"):
            node["comment"] = case["comment"]
        out["case"] = node
    for part in housing.get("parts") or []:
        if not isinstance(part, dict) or part.get("type") not in ("lid", "can", "spring", "spacer"):
            continue
        node = {
            key: part[key]
            for key in ("material", "coating", "manufacturer", "supplier", "product_id")
            if part.get(key) is not None
        }
        if part.get("property"):
            node["property"] = part["property"]
        if part.get("comment"):
            node["comment"] = part["comment"]
        out[part["type"]] = node
    return out


def _converter_quantity_node(
    name: str,
    quantity: dict[str, Any] | None,
    *,
    property_types: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(quantity, dict):
        return None
    value = quantity.get("value")
    type_name = (property_types or CONVERTER_PROPERTY_TYPES).get(name)
    if type_name is None:
        return None
    node: dict[str, Any] = {"@type": type_name}
    if is_real_number(value):
        node["hasNumericalPart"] = {"@type": "emmo:RealData", "hasNumberValue": value}
    elif isinstance(value, str) and value.strip():
        node["hasStringValue"] = value
    else:
        return None
    unit_token = _converter_unit_token(str(quantity.get("unit") or quantity.get("unit_text") or ""))
    if unit_token is not None:
        node["hasMeasurementUnit"] = unit_token
    return node


def _converter_measured_properties(
    properties: dict[str, Any] | None,
    *,
    property_types: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(properties, dict):
        return []
    out: list[dict[str, Any]] = []
    for name, quantity in sorted(properties.items()):
        node = _converter_quantity_node(
            name, quantity if isinstance(quantity, dict) else None, property_types=property_types
        )
        if node is not None:
            out.append(node)
    return out


def _converter_component_metadata(node: dict[str, Any], component: dict[str, Any]) -> None:
    manufacturer_node = _agent_text_node(component.get("manufacturer"))
    if manufacturer_node is not None:
        node["schema:manufacturer"] = manufacturer_node
    supplier_node = _agent_text_node(component.get("supplier"))
    if supplier_node is not None:
        node["schema:supplier"] = supplier_node
    if component.get("product_id"):
        node["schema:productID"] = component["product_id"]
    if component.get("comment"):
        node["rdfs:comment"] = component["comment"]


def _converter_named_node(
    component: dict[str, Any],
    *,
    wrapper_type: str | None = None,
    property_types: dict[str, str] | None = None,
) -> dict[str, Any]:
    type_name = CONVERTER_LABEL_TO_TYPE.get(str(component.get("name") or ""), None)
    if wrapper_type and type_name:
        node: dict[str, Any] = {"@type": [wrapper_type, type_name]}
    elif wrapper_type:
        node = {"@type": wrapper_type}
    elif type_name:
        node = {"@type": type_name}
    else:
        node = {"@type": "schema:Thing"}
        if component.get("name"):
            node["schema:name"] = component["name"]
    _converter_component_metadata(node, component)
    measured = _converter_measured_properties(component.get("property"), property_types=property_types)
    formula = component.get("molecular_formula")
    if isinstance(formula, str) and formula:
        # The converter models the chemical formula as a molecularFormula string node,
        # conventionally the first measured-property entry on a material.
        measured = [{"@type": "molecularFormula", "hasStringValue": formula}, *measured]
    if measured:
        node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
    return node


def _converter_electrode_node(electrode: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(electrode, dict):
        return None
    node: dict[str, Any] = {"@type": "Electrode"}
    _converter_component_metadata(node, electrode)
    collector = electrode.get("current_collector")
    if isinstance(collector, dict):
        node["hasCurrentCollector"] = _converter_named_node(collector, wrapper_type="CurrentCollector")
    coating = electrode.get("coating")
    if isinstance(coating, dict):
        coating_node: dict[str, Any] = {"@type": "ElectrodeCoating"}
        _converter_component_metadata(coating_node, coating)
        component_groups = coating.get("component")
        if isinstance(component_groups, dict):
            if isinstance(component_groups.get("active_material"), list):
                items = [
                    _converter_named_node(item, property_types=CONVERTER_PROPERTY_TYPES)
                    for item in component_groups["active_material"]
                    if isinstance(item, dict)
                ]
                items = [item for item in items if item]
                if items:
                    coating_node["hasActiveMaterial"] = items[0] if len(items) == 1 else items
            if isinstance(component_groups.get("binder"), list):
                items = [
                    _converter_named_node(item, wrapper_type="Binder", property_types=CONVERTER_PROPERTY_TYPES)
                    for item in component_groups["binder"]
                    if isinstance(item, dict)
                ]
                items = [item for item in items if item]
                if items:
                    coating_node["hasBinder"] = items[0] if len(items) == 1 else items
            # ``additive`` is the legacy conductive-additive slot; ``conductive_additive`` is
            # the explicit role. Both feed hasConductiveAdditive; ``other_additive`` is a
            # plain Additive.
            conductive_items: list[dict[str, Any]] = []
            for role_key in ("additive", "conductive_additive"):
                if isinstance(component_groups.get(role_key), list):
                    conductive_items.extend(
                        _converter_named_node(
                            item, wrapper_type="ConductiveAdditive", property_types=CONVERTER_PROPERTY_TYPES
                        )
                        for item in component_groups[role_key]
                        if isinstance(item, dict)
                    )
            conductive_items = [item for item in conductive_items if item]
            if conductive_items:
                coating_node["hasConductiveAdditive"] = (
                    conductive_items[0] if len(conductive_items) == 1 else conductive_items
                )
            if isinstance(component_groups.get("other_additive"), list):
                items = [
                    _converter_named_node(item, wrapper_type="Additive", property_types=CONVERTER_PROPERTY_TYPES)
                    for item in component_groups["other_additive"]
                    if isinstance(item, dict)
                ]
                items = [item for item in items if item]
                if items:
                    coating_node["hasAdditive"] = items[0] if len(items) == 1 else items
        measured = _converter_measured_properties(
            coating.get("property"), property_types=CONVERTER_COATING_PROPERTY_TYPES
        )
        if measured:
            coating_node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
        node["hasCoating"] = coating_node
    measured = _converter_measured_properties(electrode.get("property"), property_types=CONVERTER_PROPERTY_TYPES)
    if measured:
        node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
    return node


def _converter_electrolyte_node(electrolyte: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(electrolyte, dict):
        return None
    node: dict[str, Any] = {"@type": CONVERTER_FAMILY_TYPES.get(str(electrolyte.get("family")), "OrganicElectrolyte")}
    _converter_component_metadata(node, electrolyte)
    solvent_mixture = electrolyte.get("solvent_mixture")
    if isinstance(solvent_mixture, dict) and isinstance(solvent_mixture.get("component"), list):
        constituents = [
            _converter_named_node(item, property_types=CONVERTER_PROPERTY_TYPES)
            for item in solvent_mixture["component"]
            if isinstance(item, dict)
        ]
        constituents = [item for item in constituents if item]
        if constituents:
            solvent_node: dict[str, Any] = {
                "@type": "Solvent",
                "hasConstituent": constituents[0] if len(constituents) == 1 else constituents,
            }
            _converter_component_metadata(solvent_node, solvent_mixture)
            node["hasSolvent"] = solvent_node
    solute_node: dict[str, Any] | None = None
    salts = electrolyte.get("salt")
    if isinstance(salts, dict):
        salts = [salts]
    solute_components = [
        c
        for salt in (salts if isinstance(salts, list) else [])
        if isinstance(salt, dict)
        if (c := _converter_named_node(salt, property_types=CONVERTER_PROPERTY_TYPES))
    ]
    if solute_components:
        solute_node = {
            "@type": "Solute",
            "hasConstituent": solute_components[0] if len(solute_components) == 1 else solute_components,
        }
    additives = electrolyte.get("additive")
    if isinstance(additives, list):
        additive_items = [
            _converter_named_node(item, property_types=CONVERTER_PROPERTY_TYPES)
            for item in additives
            if isinstance(item, dict)
        ]
        additive_items = [item for item in additive_items if item]
        if additive_items:
            if solute_node is None:
                solute_node = {"@type": "Solute"}
            solute_node["hasAdditive"] = {
                "@type": "Additive",
                "hasConstituent": additive_items[0] if len(additive_items) == 1 else additive_items,
            }
    if solute_node is not None:
        node["hasSolute"] = solute_node
    measured = _converter_measured_properties(electrolyte.get("property"), property_types=CONVERTER_PROPERTY_TYPES)
    if measured:
        node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
    return node


def _converter_separator_node(separator: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(separator, dict):
        return None
    material_type = CONVERTER_LABEL_TO_TYPE.get(str(separator.get("material") or ""), None)
    node: dict[str, Any] = {"@type": ["Separator", material_type] if material_type else "Separator"}
    if not material_type and separator.get("material"):
        node["schema:material"] = separator["material"]
    _converter_component_metadata(node, separator)
    measured = _converter_measured_properties(separator.get("property"), property_types=CONVERTER_PROPERTY_TYPES)
    if measured:
        node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
    return node


def _converter_coin_hardware_nodes(
    coin_hardware: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if not isinstance(coin_hardware, dict):
        return None, []
    case_node = None
    case = coin_hardware.get("case")
    if isinstance(case, dict):
        type_values: list[str] = []
        if isinstance(case.get("size_code"), str) and case["size_code"]:
            type_values.append(case["size_code"])
        material_type = CONVERTER_LABEL_TO_TYPE.get(str(case.get("material") or ""), None)
        if material_type is not None:
            type_values.append(material_type)
        case_node = {
            "@type": type_values if len(type_values) > 1 else (type_values[0] if type_values else "schema:Thing")
        }
        if not material_type and case.get("material"):
            case_node["schema:material"] = case["material"]
        _converter_component_metadata(case_node, case)
        measured = _converter_measured_properties(case.get("property"), property_types=CONVERTER_PROPERTY_TYPES)
        if measured:
            case_node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
        case_constituents: list[dict[str, Any]] = []
        for key, type_name, legacy_coating_key in (
            ("lid", "CellLid", "lid_coating"),
            ("can", "CellCan", "can_coating"),
        ):
            component = coin_hardware.get(key)
            if not isinstance(component, dict) and not case.get(legacy_coating_key):
                continue
            node: dict[str, Any] = {"@type": type_name}
            if isinstance(component, dict):
                material_type = CONVERTER_LABEL_TO_TYPE.get(str(component.get("material") or ""), None)
                if material_type is not None:
                    node["@type"] = [type_name, material_type]
                elif component.get("material"):
                    node["schema:material"] = component["material"]
                _converter_component_metadata(node, component)
                measured = _converter_measured_properties(
                    component.get("property"), property_types=CONVERTER_PROPERTY_TYPES
                )
                if measured:
                    node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
                coating = component.get("coating")
                if coating:
                    node["hasCoating"] = {"schema:material": coating}
            elif case.get(legacy_coating_key):
                node["hasCoating"] = {"schema:material": case[legacy_coating_key]}
            case_constituents.append(node)
        if case_constituents:
            case_node["hasConstituent"] = case_constituents[0] if len(case_constituents) == 1 else case_constituents
    extra_nodes: list[dict[str, Any]] = []
    for key, type_name in (("spring", "Spring"), ("spacer", "Spacer")):
        component = coin_hardware.get(key)
        if not isinstance(component, dict):
            continue
        node: dict[str, Any] = {"@type": type_name}
        material_type = CONVERTER_LABEL_TO_TYPE.get(str(component.get("material") or ""), None)
        if material_type is not None:
            node["@type"] = [type_name, material_type]
        elif component.get("material"):
            node["schema:material"] = component["material"]
        _converter_component_metadata(node, component)
        measured = _converter_measured_properties(component.get("property"), property_types=CONVERTER_PROPERTY_TYPES)
        if measured:
            node["hasMeasuredProperty"] = measured[0] if len(measured) == 1 else measured
        extra_nodes.append(node)
    return case_node, extra_nodes


def _battery_to_jsonld(battery: dict[str, Any]) -> dict[str, Any]:
    """Legacy metadata-record battery node, standard vocabularies only.

    The aggregation level and (where mappable) the chemistry are expressed
    through the EMMO @type stack; an unmappable chemistry keyword is kept as a
    ``schema:additionalProperty`` PropertyValue rather than a minted
    ``battinfo:chemistry`` predicate. The headline quantities use the shared
    EMMO ``hasProperty`` quantity-node shape (NominalCapacity / NominalVoltage
    / Mass via the curated property map).
    """
    types: list[str] = [BATTERY_TYPE_MAP.get(str(battery.get("type")), BATTERY_TYPE_FALLBACK)]
    chemistry = battery.get("chemistry")
    chem_entry = _entity_mapping("chemistry", chemistry) if chemistry else None
    for battery_type in (chem_entry or {}).get("battery_types", []):
        if isinstance(battery_type, str) and battery_type not in types:
            types.append(battery_type)
    out: dict[str, Any] = {"@type": types if len(types) > 1 else types[0]}
    battery_id = battery.get("id")
    if battery_id is not None:
        out["@id"] = battery_id
    chemistry_text = _chemistry_text_node(chemistry)
    if chemistry_text is not None:
        out["schema:additionalProperty"] = chemistry_text

    manufacturer = _agent_to_jsonld(battery.get("manufacturer"))
    if manufacturer:
        out["schema:manufacturer"] = manufacturer

    prop_nodes: list[dict[str, Any]] = []
    for key in ("nominal_capacity", "nominal_voltage", "mass"):
        quantity = battery.get(key)
        if isinstance(quantity, dict):
            node = _descriptor_quantity_node(key, quantity)
            if node is not None:
                prop_nodes.append(node)
    if prop_nodes:
        out["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes
    return out


def _measurements_to_jsonld(measurements: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(measurements, list):
        return out
    for measurement in measurements:
        if not isinstance(measurement, dict):
            continue
        quantity = _quantity_to_jsonld(measurement.get("quantity"))
        node: dict[str, Any] = {"@type": "schema:Observation"}
        if measurement.get("name"):
            node["schema:name"] = measurement["name"]
        if measurement.get("property"):
            node["schema:additionalType"] = measurement["property"]
        if measurement.get("method"):
            node["schema:measurementMethod"] = measurement["method"]
        if measurement.get("timestamp"):
            node["schema:startDate"] = measurement["timestamp"]
        if quantity:
            if quantity.get("schema:value") is not None:
                node["schema:value"] = quantity["schema:value"]
            if quantity.get("schema:unitText") is not None:
                node["schema:unitText"] = quantity["schema:unitText"]
            if quantity.get("schema:unitCode"):
                node["schema:unitCode"] = quantity["schema:unitCode"]
        out.append(node)
    return out


_ELECTROLYTE_FAMILY_TYPES: dict[str, str] = {
    "organic": "OrganicElectrolyte",
    "aqueous": "AqueousElectrolyte",
    "ionic_liquid": "IonicLiquidElectrolyte",
    "polymer": "PolymerElectrolyte",
    "solid": "SolidElectrolyte",
}

# Electrode BOM role → EMMO relation predicate and role class.
# ``additive`` is the legacy conductive-additive slot (kept for compatibility) and
# ``conductive_additive`` the explicit role; both emit hasConductiveAdditive.
# ``other_additive`` holds non-conductive functional additives (thickener, dispersant, ...).
_ELECTRODE_ROLE_MAP: dict[str, dict[str, str]] = {
    "active_material": {"relation": "hasActiveMaterial", "role_class": "ActiveMaterial"},
    "binder": {"relation": "hasBinder", "role_class": "Binder"},
    "additive": {"relation": "hasConductiveAdditive", "role_class": "ConductiveAdditive"},
    "conductive_additive": {"relation": "hasConductiveAdditive", "role_class": "ConductiveAdditive"},
    "other_additive": {"relation": "hasAdditive", "role_class": "Additive"},
}

# Current-collector forms and substrates -> EMMO class terms, keyed by whole
# lower-case words. One normaliser (_current_collector_terms) reads a
# collector's form and material fields and then its name with these tables. A
# generic "mesh" is a Mesh; only a name that also says "woven" is a WovenMesh.
# The form field's values (foil, mesh, foam, perforated) are keys too. Plain
# steel has no class: neither the v1 records context nor the pinned EMMO context
# defines Steel, so only "stainless steel" and its spellings type.
# tests/test_mapping_governance.py checks that every class here resolves in both.
_CC_FORM_FACTOR_MAP: dict[str, str] = {
    "foil": "Foil",
    "perforated foil": "PerforatedFoil",
    "perforated": "PerforatedFoil",
    "expanded mesh": "ExpandedMesh",
    "woven mesh": "WovenMesh",
    "electrospun mesh": "ElectrospunMesh",
    "mesh": "Mesh",
    "foam": "Foam",
}

_CC_MATERIAL_MAP: dict[str, str] = {
    "aluminium": "Aluminium",
    "aluminum": "Aluminium",
    "al": "Aluminium",
    "copper": "Copper",
    "cu": "Copper",
    "nickel": "Nickel",
    "ni": "Nickel",
    "titanium": "Titanium",
    "ti": "Titanium",
    "stainless steel": "StainlessSteel",
    "stainless": "StainlessSteel",
    "ss": "StainlessSteel",
    "carbon": "Carbon",
}

# A stainless steel grade written as one word: SUS304, SS316L, 316L.
_CC_STAINLESS_GRADE = re.compile(r"^(?:(?:sus|ss)3\d\d[a-z]?|3\d\dl)$")
# "carbon-coated Al", "nickel-plated copper": the word before marks the coating,
# and so does the word after "coated with".
_CC_COATING_WORDS = frozenset({"coated", "plated"})
# Words that say how or where a foil is coated, not what with: "double side
# coated", "pre-coated", "non-coated", and the form words ("Al foil coated").
_CC_NOT_A_COATING = frozenset(
    {"double", "single", "side", "sided", "both", "one", "two", "pre", "non", "un"}
    | {word for key in _CC_FORM_FACTOR_MAP for word in key.split()}
)
# The kinds of mesh, by the word that names them. A name that says "mesh"
# anywhere is that kind of mesh when the word is in it too: "Expanded copper
# mesh" is an ExpandedMesh, "Woven stainless steel mesh" a WovenMesh.
_CC_MESH_KINDS: dict[str, str] = {
    key.split()[0]: cls for key, cls in _CC_FORM_FACTOR_MAP.items() if key.endswith(" mesh")
}


def _phrases(table: dict[str, str]) -> list[tuple[tuple[str, ...], str]]:
    """``(words, class)`` for each key of ``table``, longest phrase first."""
    return sorted(((tuple(key.split()), cls) for key, cls in table.items()), key=lambda item: -len(" ".join(item[0])))


_CC_FORM_PHRASES = _phrases(_CC_FORM_FACTOR_MAP)
_CC_MATERIAL_PHRASES = _phrases(_CC_MATERIAL_MAP)


class _CollectorTerms(NamedTuple):
    substrate: str | None
    form: str | None
    coating: str | None


def _current_collector_terms(text: Any) -> _CollectorTerms:
    """The substrate class, form class and coating text a collector string names.

    One normaliser for the ``material`` field, the ``form`` field and the
    product name. Words match whole and in any case. The substrate is the first
    material named, a two-word name ("stainless steel") before a word of it. A
    word before "coated" or "plated", or after "coated with", is the coating
    and never the substrate, so "carbon-coated Al" is aluminium with a carbon
    coating; the coating is returned as written. A word that says how the foil
    is coated ("double side coated", "pre-coated") or a form word ("Al foil
    coated") names no coating. The form is the most specific one named, so
    "perforated foil" wins over "foil", and a name with "mesh" in it is a
    woven, expanded or electrospun mesh when it says so anywhere ("Woven
    stainless steel mesh").
    """
    if not isinstance(text, str) or not text.strip():
        return _CollectorTerms(None, None, None)
    words = re.findall(r"[A-Za-z0-9]+", text)
    tokens = [word.lower() for word in words]
    coating_at: set[int] = set()
    for idx, token in enumerate(tokens):
        if token not in _CC_COATING_WORDS:
            continue
        if idx + 2 < len(tokens) and tokens[idx + 1] == "with":
            if tokens[idx + 2] not in _CC_NOT_A_COATING:
                coating_at.add(idx + 2)
        elif idx > 0 and tokens[idx - 1] not in _CC_NOT_A_COATING:
            coating_at.add(idx - 1)
    substrate: str | None = None
    for start, token in enumerate(tokens):
        if start in coating_at:
            continue
        for phrase, cls in _CC_MATERIAL_PHRASES:
            end = start + len(phrase)
            if tuple(tokens[start:end]) == phrase and not coating_at.intersection(range(start, end)):
                substrate = cls
                break
        if substrate is None and _CC_STAINLESS_GRADE.match(token):
            substrate = _CC_MATERIAL_MAP["stainless steel"]
        if substrate is not None:
            break
    form: str | None = None
    for phrase, cls in _CC_FORM_PHRASES:
        if any(tuple(tokens[start : start + len(phrase)]) == phrase for start in range(len(tokens))):
            form = cls
            break
    if form == _CC_FORM_FACTOR_MAP["mesh"]:
        form = next((cls for word, cls in _CC_MESH_KINDS.items() if word in tokens), form)
    coating = words[min(coating_at)] if coating_at else None
    return _CollectorTerms(substrate, form, coating)


def _typed_constituent_node(
    mat: dict[str, Any],
    role_class: str,
    _unused_fraction_type: str = "",
) -> dict[str, Any] | None:
    """Build a typed constituent node combining a material EMMO class with a functional role class.

    @type becomes [MaterialClass, RoleClass] when the material name resolves in material_map,
    or just [RoleClass] when it does not.
    """
    if not isinstance(mat, dict):
        return None
    name = mat.get("name")
    if not name:
        return None

    mat_class = _material_emmo_class(name)
    node_type: str | list[str] = [mat_class, role_class] if mat_class else role_class
    node: dict[str, Any] = {"@type": node_type, "schema:name": name}

    # Material provenance edge: a constituent that references a standalone
    # material-spec record carries the same MaterialSpec link every whole-record
    # material instance emits (schema:isVariantOf → the spec IRI), so the
    # cell → component → material chain stays connected at the bottom.
    spec_ref = mat.get("material_spec_id")
    if isinstance(spec_ref, str) and spec_ref:
        node["schema:isVariantOf"] = {"@id": spec_ref}

    prop_nodes = _descriptor_property_nodes(mat.get("property"), term_overrides=_DESCRIPTOR_PROPERTY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes

    # The molecular formula is an identifier/annotation, not a measured property:
    # emit it as a schema:molecularFormula literal (the converter-compatible view
    # re-expresses it as the legacy molecularFormula node).
    formula = mat.get("molecular_formula")
    if isinstance(formula, str) and formula:
        node["schema:molecularFormula"] = formula

    # Pinned chemical identity, stamped from the substances vocabulary: the
    # InChIKey is the canonical key; SMILES rides along for depiction and
    # featurization; the PubChem page is the resolvable sameAs target.
    inchikey = mat.get("inchikey")
    if isinstance(inchikey, str) and inchikey:
        node["schema:inChIKey"] = inchikey
    smiles = mat.get("smiles")
    if isinstance(smiles, str) and smiles:
        node["schema:smiles"] = smiles
    cid = mat.get("pubchem_cid")
    if isinstance(cid, int) and cid > 0:
        node["schema:sameAs"] = {"@id": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"}

    if comment := mat.get("comment"):
        node["schema:description"] = comment
    return node


def _descriptor_electrode_coating_to_jsonld(coating: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert an electrode coating dict to an ElectrodeCoating node.

    Uses role-specific EMMO predicates (hasActiveMaterial, hasBinder, hasConductiveAdditive)
    and stacks material + role classes on each constituent node.
    """
    if not isinstance(coating, dict):
        return None
    node: dict[str, Any] = {"@type": "ElectrodeCoating"}
    components = coating.get("component", {})
    if isinstance(components, dict):
        nodes_by_relation: dict[str, list[dict[str, Any]]] = {}
        for role, role_cfg in _ELECTRODE_ROLE_MAP.items():
            mats = components.get(role, [])
            if not isinstance(mats, list):
                mats = [mats] if mats else []
            role_nodes = [
                c
                for mat in mats
                if (c := _typed_constituent_node(mat, role_cfg["role_class"], "MassFraction")) is not None
            ]
            if role_nodes:
                # Roles sharing a relation (additive + conductive_additive) accumulate.
                nodes_by_relation.setdefault(role_cfg["relation"], []).extend(role_nodes)
        for relation, role_nodes in nodes_by_relation.items():
            node[relation] = role_nodes[0] if len(role_nodes) == 1 else role_nodes

    prop_nodes = _descriptor_property_nodes(coating.get("property"), term_overrides=_DESCRIPTOR_COATING_PROPERTY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes

    # Sidedness has no EMMO class (OneSidedHeating/TwoSidedHeating are heating
    # processes, not coating layouts), so it rides a named PropertyValue until
    # one is published.
    if isinstance(coating.get("double_sided"), bool):
        node["schema:additionalProperty"] = {
            "@type": "schema:PropertyValue",
            "schema:name": "double_sided",
            "schema:value": coating["double_sided"],
        }

    comment = coating.get("comment")
    if comment:
        node["schema:description"] = comment
    return node if len(node) > 1 else None


def _descriptor_current_collector_to_jsonld(cc: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert a current collector dict to a typed CurrentCollector node.

    The substrate and form classes stack onto CurrentCollector. They come from
    the ``material`` and ``form`` fields first and from the name after them,
    through one normaliser (:func:`_current_collector_terms`)::

        'Aluminium foil'                → ['CurrentCollector', 'Aluminium', 'Foil']
        {material: 'Al', form: 'foil'}  → ['CurrentCollector', 'Aluminium', 'Foil']
        'Stainless steel mesh'          → ['CurrentCollector', 'StainlessSteel', 'Mesh']
        'Carbon coated aluminium foil'  → ['CurrentCollector', 'Aluminium', 'Foil']

    A field that names no class leaves its facet to the name, except form
    ``other``, which says the form is none of the listed ones. Form ``mesh``
    takes the kind of mesh the name gives ("Woven SS mesh" is a WovenMesh).
    The name and the material are kept as ``schema:name`` and
    ``schema:material``. A coating is not a class of the collector: it is kept
    as the text of a ``hasCoating`` node (``{"schema:material": "Carbon"}``),
    as housing parts keep theirs.

    ``material_spec_id`` cites the standalone material-spec for the foil material,
    emitted as ``schema:isVariantOf`` — the same reference seam a material
    component and an inline electrode carry.
    """
    if not isinstance(cc, dict):
        return None
    name = cc.get("name", "")
    material = cc.get("material")
    form = cc.get("form")
    from_name = _current_collector_terms(name)
    from_material = _current_collector_terms(material)
    substrate = from_material.substrate or from_name.substrate
    if isinstance(form, str) and form.strip().lower() == "other":
        form_class = None
    else:
        form_class = _current_collector_terms(form).form or from_name.form
        # Form "mesh" leaves the kind of mesh to the name.
        if form_class == _CC_FORM_FACTOR_MAP["mesh"] and from_name.form in _CC_MESH_KINDS.values():
            form_class = from_name.form
    coating = from_material.coating or from_name.coating
    cc_types = ["CurrentCollector", *(cls for cls in (substrate, form_class) if cls)]
    node: dict[str, Any] = {"@type": cc_types if len(cc_types) > 1 else cc_types[0]}
    if name:
        node["schema:name"] = name
    if isinstance(material, str) and material.strip():
        node["schema:material"] = material
    if coating:
        node["hasCoating"] = {"schema:material": coating}
    spec_ref = cc.get("material_spec_id")
    if isinstance(spec_ref, str) and spec_ref.strip():
        node["schema:isVariantOf"] = {"@id": spec_ref}
    prop_nodes = _descriptor_property_nodes(cc.get("property"))
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes
    return node if len(node) > 1 or len(cc_types) > 1 else None


def _descriptor_electrolyte_to_jsonld(electrolyte: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert an electrolyte dict to a typed electrolyte node.

    Uses hasSolute for the dissolved salt, hasSolvent for solvent components, and
    hasAdditive for electrolyte additives.  Each component receives material + role @type stacking.
    """
    if not isinstance(electrolyte, dict):
        return None
    family = (electrolyte.get("family") or "").lower().replace("-", "_")
    elyte_type = _ELECTROLYTE_FAMILY_TYPES.get(family, "ElectrolyteSolution")
    node: dict[str, Any] = {"@type": elyte_type}

    # `salt` is one salt or a list of them.
    salts = electrolyte.get("salt")
    if isinstance(salts, dict):
        salts = [salts]
    salt_nodes = [
        c
        for s in (salts if isinstance(salts, list) else [])
        if isinstance(s, dict) and s.get("name")
        if (c := _typed_constituent_node(s, "Solute", "Concentration")) is not None
    ]
    if salt_nodes:
        node["hasSolute"] = salt_nodes[0] if len(salt_nodes) == 1 else salt_nodes

    # `solvent` is one component or a list of them; the deprecated
    # solvent_mixture {component: [...]} wrapper stays readable.
    solvents = electrolyte.get("solvent")
    if isinstance(solvents, dict):
        solvents = [solvents]
    if not isinstance(solvents, list):
        solvent_mixture = electrolyte.get("solvent_mixture", {})
        solvents = solvent_mixture.get("component", []) if isinstance(solvent_mixture, dict) else []
    solvent_nodes = [c for s in solvents if (c := _typed_constituent_node(s, "Solvent", "VolumeFraction")) is not None]
    if solvent_nodes:
        node["hasSolvent"] = solvent_nodes[0] if len(solvent_nodes) == 1 else solvent_nodes

    additive_nodes = [
        c
        for a in (electrolyte.get("additive") or [])
        if (c := _typed_constituent_node(a, "ElectrolyteAdditive", "MassFraction")) is not None
    ]
    if additive_nodes:
        node["hasAdditive"] = additive_nodes[0] if len(additive_nodes) == 1 else additive_nodes

    prop_nodes = _descriptor_property_nodes(electrolyte.get("property"), term_overrides=_DESCRIPTOR_PROPERTY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes

    _converter_component_metadata(node, {k: v for k, v in electrolyte.items() if k != "comment"})
    comment = electrolyte.get("comment")
    if comment:
        node["schema:description"] = comment
    return node if len(node) > 1 else None


def _descriptor_separator_to_jsonld(separator: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert a separator dict to a typed Separator node with thickness and porosity properties."""
    if not isinstance(separator, dict):
        return None
    mat_name = separator.get("material")
    mat_class = _material_emmo_class(mat_name) if mat_name else None
    sep_type: str | list[str] = [mat_class, "Separator"] if mat_class else "Separator"
    node: dict[str, Any] = {"@type": sep_type}
    if mat_name:
        node["schema:name"] = mat_name
    # Supplier traceability: emit manufacturer / supplier / product_id, which were
    # otherwise dropped from the separator node.
    _converter_component_metadata(node, separator)
    prop_nodes = _descriptor_property_nodes(separator.get("property"))
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes
    comment = separator.get("comment")
    if comment:
        node["schema:description"] = comment
    return node if len(node) > 1 else None


def _electrode_holder_body(electrode_data: Any) -> dict[str, Any]:
    """The role-independent body of an inline electrode holder.

    Coating, current collector, tab, design properties and the
    ``electrode_spec_id`` seam. What an electrode is MADE OF does not depend on
    the place it is given in the cell, so the polarity holders
    (``positive_electrode`` / ``negative_electrode``) and the role holders
    (``working_electrode`` / ``counter_electrode``) share this builder exactly;
    only the outer ``@type`` and the relation differ.
    """
    node: dict[str, Any] = {}
    if not isinstance(electrode_data, dict):
        return node
    # A monolithic uncoated electrode (lithium metal counter foil): the
    # material IS the electrode's active material — no coating node.
    material = electrode_data.get("material")
    if isinstance(material, dict) and material.get("name"):
        mat_node = _typed_constituent_node(material, "ActiveMaterial")
        if mat_node is not None:
            node["hasActiveMaterial"] = mat_node
    coating = _descriptor_electrode_coating_to_jsonld(electrode_data.get("coating"))
    if coating:
        node["hasCoating"] = coating
    cc = _descriptor_current_collector_to_jsonld(electrode_data.get("current_collector"))
    if cc:
        node["hasCurrentCollector"] = cc
    tab = electrode_data.get("tab")
    if isinstance(tab, dict):
        tab_node: dict[str, Any] = {"@type": "CurrentCollectorTab"}
        if tab.get("material"):
            tab_node["schema:material"] = tab["material"]
        _converter_component_metadata(tab_node, tab)
        tab_props = _descriptor_property_nodes(tab.get("property"))
        if tab_props:
            tab_node["hasProperty"] = tab_props[0] if len(tab_props) == 1 else tab_props
        if len(tab_node) > 1:
            node["hasCurrentCollectorTab"] = tab_node
    prop_nodes = _descriptor_property_nodes(electrode_data.get("property"), term_overrides=_ELECTRODE_PROPERTY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes
    # An inline holder may cite the standalone electrode-spec it realizes, the
    # same seam material_spec_id gives an inline material. Emitted as
    # schema:isVariantOf (the holder IS NOT the spec); the top-level
    # *_electrode_spec_id fields keep their @id-merge behaviour, so both
    # reference styles stay valid.
    holder_spec_ref = electrode_data.get("electrode_spec_id")
    if isinstance(holder_spec_ref, str) and holder_spec_ref:
        node["schema:isVariantOf"] = {"@id": holder_spec_ref}
    _converter_component_metadata(node, electrode_data)
    return node


def _apply_specification_composition(battery: dict[str, Any], specification: dict[str, Any]) -> None:
    """Apply the electrochemical composition tree of a specification-shaped dict.

    Adds the electrode relations (coating, current collector, tab), hasElectrolyte
    and hasSeparator to *battery* in place. Shared by the descriptor emitter
    (``to_jsonld(target="domain-battery")``) and the canonical cell-spec node
    builder (``transform.cell_spec_node.build_cell_spec_node``) so every
    user-facing semantic output emits the same composition (emitter convergence —
    never a third emitter).

    Two holder families, by cell configuration. A full cell has a polarity, so its
    electrodes emit as hasPositiveElectrode / hasNegativeElectrode. A half cell or
    a three-electrode cell has none — upstream ruling: do not use polarity in a
    half cell — so its electrodes emit by ROLE as hasWorkingElectrode /
    hasCounterElectrode. In a half cell the counter electrode is also the
    reference (the HalfCellDevice axiom), so it carries both role classes; in a
    three-electrode cell the record's separate ``reference_electrode`` field
    carries the reference.
    """
    configuration = _cell_configuration_key(specification)
    roleless = configuration in {"half-cell", "three-electrode", "three-electrode-cell"}
    roles_authored = any(isinstance(specification.get(key), dict) for key, _, _ in _ROLE_ELECTRODE_HOLDERS)

    for basis_field, data_key, default_relation in (
        ("positive_electrode_basis", "positive_electrode", "hasPositiveElectrode"),
        ("negative_electrode_basis", "negative_electrode", "hasNegativeElectrode"),
    ):
        electrode_data = specification.get(data_key)
        if roleless and roles_authored and not isinstance(electrode_data, dict):
            # A cell with no polarity does not get a polarity electrode invented
            # for it from its chemistry basis: the role holders ARE its electrodes.
            # The basis still types the cell itself, so nothing is lost. An
            # authored polarity HOLDER is never dropped this way — that would be
            # silent data loss; the save gate warns about it instead.
            continue
        mapping = _entity_mapping(basis_field, specification.get(basis_field)) or {}
        # Relation is fixed by which side this is; the entity mapping only refines
        # the @type. Never gate electrode emission on a mapped chemistry basis —
        # an electrode that has composition data must never be dropped.
        relation = mapping.get("relation") or default_relation
        node_type = mapping.get("node_type")
        electrode_node = _electrode_holder_body(electrode_data)
        basis = specification.get(basis_field)
        basis_label = basis.strip() if isinstance(basis, str) else ""
        if isinstance(node_type, str) and node_type:
            electrode_node["@type"] = node_type
        elif electrode_node:
            # Composition present but the basis has no specific EMMO electrode class.
            electrode_node["@type"] = "Electrode"
        elif basis_label and basis_label.lower() != "unknown" and not mapping:
            # An unrecognised basis string (no entity mapping at all): emit a
            # generic labeled electrode so it is never dropped from the linked
            # data (it survives in the record's *_electrode_basis field). Bases
            # that map only to a battery class (e.g. NCA) already carry that
            # information in the cell @type, so they need no electrode node.
            electrode_node["@type"] = "Electrode"
            electrode_node["skos:prefLabel"] = basis_label
        if electrode_node:
            battery[relation] = electrode_node

    for data_key, relation, role_types in _ROLE_ELECTRODE_HOLDERS:
        electrode_data = specification.get(data_key)
        if data_key == "reference_electrode" and isinstance(electrode_data, str) and electrode_data.strip():
            # Legacy string shorthand ('lithium', 'NHE'): a labeled typed node,
            # so the fact reaches the graph instead of staying record-only.
            battery[relation] = {"@type": "ReferenceElectrode", "skos:prefLabel": electrode_data.strip()}
            continue
        if not isinstance(electrode_data, dict):
            continue
        electrode_node = _electrode_holder_body(electrode_data)
        types = list(role_types)
        if data_key == "counter_electrode" and configuration == "half-cell":
            # A half cell's counter electrode IS its reference electrode. Stated
            # on the node, not as a second relation, so the graph carries one
            # electrode playing two roles rather than two electrodes.
            types.append("ReferenceElectrode")
        electrode_node["@type"] = types[0] if len(types) == 1 else types
        battery[relation] = electrode_node

    electrolyte_node = _descriptor_electrolyte_to_jsonld(specification.get("electrolyte"))
    if electrolyte_node:
        battery["hasElectrolyte"] = electrolyte_node

    separator_node = _descriptor_separator_to_jsonld(specification.get("separator"))
    if separator_node:
        battery["hasSeparator"] = separator_node


def _apply_specification_structure_and_refs(battery: dict[str, Any], specification: dict[str, Any]) -> None:
    """Apply construction, housing, component-spec references and electrode assembly.

    The second half of the shared composition emitter (see
    :func:`_apply_specification_composition`): construction details as
    ``schema:additionalProperty`` PropertyValues, the format-neutral housing
    relations, the ``*_spec_id`` reference merging (an inline holder gains the
    ``@id``; a ref without an inline holder emits a bare ``{"@id"}`` node — never
    a duplicate of the same component), and the stack / jelly-roll geometry.
    Mutates *battery* in place.
    """
    construction_nodes = _descriptor_construction_to_jsonld(specification.get("construction"))
    if construction_nodes:
        battery["schema:additionalProperty"] = (
            construction_nodes[0] if len(construction_nodes) == 1 else construction_nodes
        )

    # Format-neutral housing for ALL formats: case (format-typed: CoinCase/PrismaticCase/…),
    # terminals, seals, cap, and lid/can/spring/spacer parts (coin lid/can nest under the case).
    cell_format = specification.get("format")
    housing_relations = _descriptor_housing_to_jsonld(specification.get("housing"), cell_format)
    for relation, value in housing_relations.items():
        battery[relation] = value

    # Component-spec references: physical relations must land on a physical
    # individual, so each reference resolves to the target spec's DESCRIBED
    # component (<spec-IRI>#described) - the spec document itself is a
    # Description, and `battery hasElectrolyte <a document>` would entail a
    # false typing under the relations' range axioms. If an inline holder /
    # basis already produced a typed node, the described @id is merged onto it;
    # otherwise a bare {@id} reference node is emitted.
    for ref_field, relation in (
        ("positive_electrode_spec_id", "hasPositiveElectrode"),
        ("negative_electrode_spec_id", "hasNegativeElectrode"),
        ("working_electrode_spec_id", "hasWorkingElectrode"),
        ("counter_electrode_spec_id", "hasCounterElectrode"),
        ("reference_electrode_spec_id", "hasReferenceElectrode"),
        ("electrolyte_spec_id", "hasElectrolyte"),
        ("separator_spec_id", "hasSeparator"),
    ):
        ref_id = specification.get(ref_field)
        if not isinstance(ref_id, str):
            continue
        ref_target = described_iri(ref_id) or ref_id
        existing = battery.get(relation)
        if isinstance(existing, dict) and "@id" not in existing:
            existing["@id"] = ref_target
        elif existing is None:
            battery[relation] = {"@id": ref_target}
    housing_ref = specification.get("housing_spec_id")
    if isinstance(housing_ref, str):
        existing = battery.get("hasConstituent")
        ref_node = {"@id": described_iri(housing_ref) or housing_ref}
        if existing is None:
            battery["hasConstituent"] = ref_node
        elif isinstance(existing, list):
            battery["hasConstituent"] = [*existing, ref_node]
        else:
            battery["hasConstituent"] = [existing, ref_node]

    # Electrode assembly (stack / jelly-roll geometry) → hasConstituent.
    assembly_node = _descriptor_electrode_assembly_to_jsonld(specification.get("construction"))
    if assembly_node is not None:
        existing = battery.get("hasConstituent")
        if existing is None:
            battery["hasConstituent"] = assembly_node
        else:
            existing_list = existing if isinstance(existing, list) else [existing]
            battery["hasConstituent"] = [*existing_list, assembly_node]


def _descriptor_specification_to_jsonld(specification: dict[str, Any]) -> dict[str, Any]:
    manufacturer = specification.get("manufacturer")
    model = specification.get("model")
    manufacturer_target = _profile_binding_target("specification.manufacturer", "schema:manufacturer")
    model_target = _profile_binding_target("specification.model", "schema:model")
    size_code_target = _profile_binding_target("specification.size_code", "schema:size")
    specification_comment_target = _profile_binding_target("specification.comment", "schema:description")
    format_mapping = _entity_mapping("format", specification.get("format")) or {"battery_types": ["BatteryCell"]}
    battery_type_list = list(format_mapping.get("battery_types", ["BatteryCell"]))

    # A reference electrode is the schema's half-cell marker; an explicit
    # cell_configuration wins. See the cell_configuration section of entity_type_map.
    configuration = _cell_configuration_key(specification)
    configuration_mapping = _entity_mapping("cell_configuration", configuration)
    if configuration_mapping:
        battery_type_list.extend(configuration_mapping.get("battery_types", []))

    chemistry_mapping = _entity_mapping("chemistry", specification.get("chemistry"))
    if chemistry_mapping:
        battery_type_list.extend(chemistry_mapping.get("battery_types", []))

    # The electrode bases add only the classes of the declared chemistry.
    battery_type_list.extend(electrode_basis_battery_types(specification))

    battery_types_deduped = list(dict.fromkeys(battery_type_list))
    physical_type: str | list[str] = (
        battery_types_deduped[0] if len(battery_types_deduped) == 1 else battery_types_deduped
    )

    # Three personas on one node (docs/records/cells.md): information
    # artifact + schema.org ProductModel + record. Physical relations and
    # quantities ride the DESCRIBED battery under isDescriptionFor.
    battery: dict[str, Any] = {
        "@type": ["BatteryCellSpecification", "schema:ProductModel", "schema:CreativeWork"],
        "isDescriptionFor": {"@type": physical_type},
    }
    product_type = specification.get("product_type")
    if isinstance(product_type, str) and product_type:
        battery["schema:additionalType"] = product_type
    spec_id = specification.get("id")
    if spec_id is not None:
        battery["@id"] = spec_id
        witness_iri = described_iri(spec_id)
        if witness_iri:
            battery["isDescriptionFor"]["@id"] = witness_iri

    if isinstance(manufacturer, str) and manufacturer and isinstance(model, str) and model:
        battery["schema:name"] = f"{manufacturer} {model}"
    elif isinstance(model, str) and model:
        battery["schema:name"] = model

    if isinstance(model, str) and model:
        battery[model_target] = model

    manufacturer_node = _manufacturer_to_jsonld(manufacturer)
    if manufacturer_node:
        battery[manufacturer_target] = manufacturer_node

    if specification.get("size_code"):
        battery[size_code_target] = specification["size_code"]

    chemistry_text = _chemistry_text_node(specification.get("chemistry"))
    if chemistry_text is not None:
        battery["schema:additionalProperty"] = chemistry_text

    described = battery["isDescriptionFor"]
    _apply_specification_composition(described, specification)

    properties = specification.get("property")
    if isinstance(properties, dict):
        property_nodes: list[dict[str, Any]] = []
        for name, quantity in sorted(properties.items()):
            quant = _descriptor_quantity_node(name, quantity if isinstance(quantity, dict) else {})
            if quant:
                property_nodes.append(quant)
        if property_nodes:
            described["hasProperty"] = property_nodes
    # schema.org convenience mirror on the ProductModel persona.
    battery.update(schema_dimension_nodes(properties))

    iec_code = specification.get("iec_code")
    if isinstance(iec_code, str) and iec_code:
        battery["schema:productID"] = iec_code
        described["hasIECCode"] = iec_code

    _apply_specification_structure_and_refs(described, specification)

    comment = _comment_value(specification.get("comment"))
    if comment is not None:
        battery[specification_comment_target] = comment

    return battery


def _descriptor_instances_to_jsonld(instances: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(instances, list):
        return out

    instance_types: list[str] = ["BatteryCell", "schema:IndividualProduct"]
    instance_name_target = _profile_binding_target("instances.name", "schema:name")
    instance_serial_target = _profile_binding_target("instances.serial_number", "schema:serialNumber")
    instance_comment_target = _profile_binding_target("instances.comment", "schema:description")

    for instance in instances:
        if not isinstance(instance, dict):
            continue
        node: dict[str, Any] = {"@type": instance_types}
        if instance.get("id"):
            node["@id"] = instance["id"]
        if instance.get("name"):
            node[instance_name_target] = instance["name"]
        if instance.get("serial_number"):
            node[instance_serial_target] = instance["serial_number"]
        comment = _comment_value(instance.get("comment"))
        if comment is not None:
            node[instance_comment_target] = comment
        out.append(node)
    return out


def _descriptor_provenance_to_jsonld(provenance: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(provenance, dict):
        return None

    node: dict[str, Any] = {"@type": "schema:CreativeWork"}
    if provenance.get("source_url"):
        node["@id"] = provenance["source_url"]
    if provenance.get("source_type"):
        node["schema:additionalType"] = provenance["source_type"]
    if provenance.get("source_name"):
        node["schema:name"] = provenance["source_name"]
    if provenance.get("source_file"):
        node["schema:identifier"] = provenance["source_file"]
    if provenance.get("source_url"):
        node["schema:url"] = provenance["source_url"]
    retrieved_at = unix_to_iso(provenance.get("retrieved_at"), what="retrieved_at of a record's provenance")
    if retrieved_at is not None:
        node["schema:dateModified"] = retrieved_at
    if provenance.get("workflow_version"):
        node["schema:version"] = provenance["workflow_version"]
    comment = _comment_value(provenance.get("comment"))
    if comment is not None:
        node["schema:description"] = comment
    return node if len(node) > 1 else None


def _base_context(
    *,
    include_battinfo: bool = True,
    include_has_battery: bool = True,
    include_has_measurement: bool = True,
    include_has_property: bool = False,
    include_bibo: bool = False,
    include_files: bool = False,
) -> list[Any]:
    context_entry: dict[str, Any] = {
        "schema": "https://schema.org/",
        "dcterms": "http://purl.org/dc/terms/",
    }
    if include_bibo:
        context_entry["bibo"] = "http://purl.org/ontology/bibo/"
    if include_files:
        # Parameter files: byte size (dcat) and the source a conversion was
        # derived from (prov). Both prefixes are in the hosted records context.
        context_entry["dcat"] = "http://www.w3.org/ns/dcat#"
        context_entry["prov"] = "http://www.w3.org/ns/prov#"
    if include_battinfo:
        # SLASH namespace (record layer): only the unmapped-property fallback
        # terms resolve here. The hash namespace belongs to the application
        # ontology (battinfo.ttl) and is never used for record predicates.
        context_entry["battinfo"] = "https://w3id.org/battinfo/"
    if include_has_measurement:
        # Human-layer alias for the EMMO hasProperty relation — the label stays
        # readable, the identifier is the EMMO term (no battinfo: mint).
        context_entry["hasMeasurement"] = {"@id": "https://w3id.org/emmo#EMMO_e1097637_70d2_4895_973f_2396f04fa204"}
    if include_has_battery:
        # Human-layer alias for EMMO isDescriptionFor: the metadata record is a
        # description of the battery it points at (no battinfo: mint).
        context_entry["hasBattery"] = {
            "@id": "https://w3id.org/emmo#EMMO_f702bad4_fc77_41f0_a26d_79f6444fd4f3",
            "@type": "@id",
        }
    return [BATTERY_CONTEXT_URL, context_entry]


def _to_domain_battery_jsonld_legacy(data: dict[str, Any]) -> dict[str, Any]:
    record = data.get("record", {})
    battery = data.get("battery", {})
    measurements = data.get("measurements")

    doc: dict[str, Any] = {
        "@context": _base_context(),
        # A metadata record is a data artifact, not a battery: schema:Dataset
        # (no battinfo:BatteryMetadataRecord mint).
        "@type": "schema:Dataset",
        "hasBattery": _battery_to_jsonld(battery),
    }
    record_id = record.get("id")
    if record_id is not None:
        doc["@id"] = record_id
    if record.get("title"):
        doc["schema:name"] = record["title"]
    if record.get("description"):
        doc["schema:description"] = record["description"]
    if record.get("created_at"):
        doc["schema:dateCreated"] = record["created_at"]
    if record.get("source"):
        doc["schema:isBasedOn"] = record["source"]
    if data.get("profile"):
        # The profile is a conformance statement, not a domain fact.
        doc["dcterms:conformsTo"] = data["profile"]

    author = _agent_to_jsonld(record.get("created_by"))
    if author:
        doc["schema:creator"] = author

    measurement_nodes = _measurements_to_jsonld(measurements)
    if measurement_nodes:
        doc["hasMeasurement"] = measurement_nodes
    return doc


def _to_domain_battery_jsonld_descriptor(data: dict[str, Any]) -> dict[str, Any]:
    specification = data.get("specification", {})
    battery = _descriptor_specification_to_jsonld(specification if isinstance(specification, dict) else {})
    schema_version_target = _profile_binding_target("schema_version", "schema:schemaVersion")
    comment_target = _profile_binding_target("comment", "schema:description")
    provenance_target = _profile_binding_target("provenance", "schema:isBasedOn")
    instance_relation_target = _profile_binding_target("instances.relation_to_specification", "hasDescription")
    _SCHEMA_IS_VARIANT_OF = "schema:isVariantOf"

    if data.get("schema_version") is not None:
        battery[schema_version_target] = data.get("schema_version")

    battery[comment_target] = _merge_text_values(battery.get(comment_target), data.get("comment"))
    if battery[comment_target] is None:
        battery.pop(comment_target, None)

    provenance = _descriptor_provenance_to_jsonld(data.get("provenance"))
    if provenance:
        battery[provenance_target] = provenance

    graph_nodes: list[dict[str, Any]] = [battery]

    instances = _descriptor_instances_to_jsonld(data.get("instances"))
    if instances:
        for instance in instances:
            instance[instance_relation_target] = {"@id": battery.get("@id")}
            instance[_SCHEMA_IS_VARIANT_OF] = {"@id": battery.get("@id")}
        graph_nodes.extend(instances)

    doc: dict[str, Any] = {
        "@context": _base_context(
            include_battinfo=False,
            include_has_battery=False,
            include_has_measurement=False,
            include_has_property=True,
            include_bibo=_citation_doi_value(data.get("provenance")) is not None,
        ),
        "@graph": graph_nodes,
    }
    citation = _citation_to_jsonld(data.get("provenance"))
    if citation is not None:
        battery["schema:citation"] = citation

    return doc


# Material-spec/material `property` key -> EMMO class (these resolve in the bundled
# domain-battery context). Keys not listed fall through to the curated map / battinfo:.
_MATERIAL_PROPERTY_TERMS: dict[str, str] = {
    "specific_capacity": "SpecificCapacity",
    "specific_discharge_capacity": "DischargingSpecificCapacity",
    "true_density": "Density",
    "tap_density": "Density",
    "density": "Density",
    "bet_surface_area": "SpecificSurfaceArea",
    "molar_mass": "MolarMass",
    "particle_size_d50": "D50ParticleSize",
    "average_voltage": "Voltage",
    "mass": "Mass",
}


# Every holder ``property`` term table the component emitters pass to
# :func:`_descriptor_property_nodes` as ``term_overrides``. This is the single
# source the semantic validator reads to decide which property keys resolve
# WITHOUT the curated map (``validate.semantic._component_property_terms``), so
# the validator accepts exactly what the emitters map.
#
# Registration is enforced by a guard test: every module-level
# ``_<holder>_PROPERTY_TERMS`` must appear here, and the validator's key set must
# equal this union. Tables that drive blocks the validator does not check as a
# holder ``property`` dict (``_ASSEMBLY_QUANTITY_TERMS`` for construction
# quantities, ``_MEASUREMENT_PARAMETER_TERMS`` for test conditions) are
# deliberately named differently and stay out.
COMPONENT_PROPERTY_TERM_TABLES: tuple[Mapping[str, str], ...] = (
    _FRACTION_PROPERTY_TERMS,
    _DESCRIPTOR_PROPERTY_TERMS,
    _DESCRIPTOR_COATING_PROPERTY_TERMS,
    _ELECTRODE_PROPERTY_TERMS,
    _MATERIAL_PROPERTY_TERMS,
)


# Processing-route token -> human label. The tokens are the `route` enum of
# material.schema.json; the label rides the emitted DefinedTerm so a reader need
# not fetch the schema to know what "nmp" means.
_PROCESSING_ROUTE_LABELS: dict[str, str] = {
    "aqueous": "Water-based (aqueous) processing",
    "nmp": "NMP solvent-based processing",
    "dry": "Solvent-free (dry) processing",
    "other": "Other processing route",
}


def _solvent_node(solvent: str) -> dict[str, Any] | None:
    """A solvent name -> a typed chemical-substance node, or a labeled one.

    Resolves through the curated material-kind vocabulary, so a solvent that is
    also a known kind (NMP) carries its chemical-substance class IRI and EMMO
    type. An unknown solvent (water has no chemical-substance anchor in the
    bundled ontology) still emits, carrying its name — a labeled node beats a
    dropped one.
    """
    if not isinstance(solvent, str) or not solvent.strip():
        return None
    from battinfo.materials import material_kind

    entry = material_kind(solvent)
    node: dict[str, Any] = {}
    if entry is not None:
        chemsub = entry.get("chemsub")
        emmo = entry.get("emmo")
        if isinstance(chemsub, str) and chemsub:
            node["@id"] = chemsub
        if isinstance(emmo, str) and emmo:
            node["@type"] = emmo
    node.setdefault("@type", "schema:ChemicalSubstance")
    node["schema:name"] = solvent.strip()
    return node


def _processing_node(processing: Any) -> dict[str, Any] | None:
    """A material instance's ``processing`` block -> a typed EMMO process node.

    Processing is the reason material instances exist as a level (aqueous vs NMP
    is a build property, not a distinct product), so it has to survive into the
    semantic view. The block becomes the EMMO ``Manufacturing`` process that
    produced this lot, hung off the material with ``prov:wasGeneratedBy``:

    * ``route``   -> a ``schema:DefinedTerm`` carrying the controlled token and
      its label, hung on ``dcterms:type`` (the same standard predicate the
      artifact-role token already uses; no ``battinfo:`` term is minted, and no
      term-set IRI either, since that vocabulary is not hosted yet).
    * ``solvent`` -> ``hasSolvent`` pointing at the substance, typed by its
      chemical-substance class where the vocabulary knows it. When the record
      states no solvent but the route names one (``nmp``), the route resolves it,
      since the enum defines that route AS the solvent.
    * ``detail``  -> ``schema:description``.
    """
    if not isinstance(processing, dict) or not processing:
        return None
    route = processing.get("route")
    solvent = processing.get("solvent")
    detail = processing.get("detail")

    node: dict[str, Any] = {"@type": "Manufacturing", "skos:prefLabel": "Manufacturing"}
    if isinstance(route, str) and route.strip():
        token = route.strip()
        term: dict[str, Any] = {"@type": "schema:DefinedTerm", "schema:termCode": token}
        label = _PROCESSING_ROUTE_LABELS.get(token.lower())
        if label:
            term["schema:name"] = label
        node["dcterms:type"] = term
    if not (isinstance(solvent, str) and solvent.strip()) and isinstance(route, str):
        # The route names its own solvent for the solvent-based routes; an
        # unknown route simply resolves to nothing and is left alone.
        from battinfo.materials import material_kind

        if material_kind(route) is not None:
            solvent = route
    solvent_node = _solvent_node(solvent) if isinstance(solvent, str) else None
    if solvent_node:
        node["hasSolvent"] = solvent_node
    if isinstance(detail, str) and detail.strip():
        node["schema:description"] = detail.strip()
    # Nothing beyond the bare process type is not worth a node.
    return node if len(node) > 2 else None


def _material_node(body: dict[str, Any]) -> dict[str, Any]:
    """Build a domain-battery JSON-LD node for a material spec/instance body.

    A material-spec's ``kind`` is the authoritative semantic anchor: it types the
    node from the curated vocabulary (kind -> EMMO class) and links the kind's
    chemical-substance class IRI via ``schema:sameAs``. Where the kind carries no
    EMMO class (an ontology-additions gap), fall back to a labeled
    ``schema:ChemicalSubstance`` node still carrying the chemsub link. When no
    kind is present (e.g. an embedded/imported material), fall back to resolving
    the name through the alias table, preserving prior behaviour.

    The kind's verified external identity anchors (Wikidata, PubChem, Materials
    Project) ride ``skos:exactMatch``, so a consumer can join the node to the
    identifier systems the rest of materials science already uses.
    """
    node: dict[str, Any] = {}
    if isinstance(body.get("id"), str):
        node["@id"] = body["id"]
    name = body.get("name")
    kind_entry = None
    kind = body.get("kind")
    if isinstance(kind, str) and kind:
        from battinfo.materials import material_kind

        kind_entry = material_kind(kind)
    emmo_class = None
    same_as = None
    exact_matches: list[str] = []
    if kind_entry is not None:
        from battinfo.materials import material_kind_exact_match_iris

        emmo_class = kind_entry.get("emmo")
        same_as = kind_entry.get("chemsub")
        exact_matches = material_kind_exact_match_iris(kind_entry)
    if emmo_class is None and isinstance(name, str) and name:
        emmo_class = _material_emmo_class(name)
    node["@type"] = emmo_class or "schema:ChemicalSubstance"
    if same_as:
        node["schema:sameAs"] = {"@id": same_as}
    if exact_matches:
        node["skos:exactMatch"] = [{"@id": iri} for iri in exact_matches]
    if isinstance(name, str) and name:
        node["schema:name"] = name
    if isinstance(body.get("formula"), str) and body["formula"]:
        node["schema:molecularFormula"] = body["formula"]
    if isinstance(body.get("material_spec_id"), str):
        node["schema:isVariantOf"] = {"@id": body["material_spec_id"]}
    # Lot / batch identity: the strings that tie this record to the physical
    # container on the shelf. schema:identifier carries them as named
    # PropertyValues so each keeps the name of the system that issued it.
    identifiers = [
        {"@type": "schema:PropertyValue", "schema:name": key, "schema:value": body[key]}
        for key in ("lot_id", "batch_id")
        if isinstance(body.get(key), str) and body[key].strip()
    ]
    if identifiers:
        node["schema:identifier"] = identifiers[0] if len(identifiers) == 1 else identifiers
    prop_nodes = _descriptor_property_nodes(body.get("property"), term_overrides=_MATERIAL_PROPERTY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes
    processing = _processing_node(body.get("processing"))
    if processing:
        node["prov:wasGeneratedBy"] = processing
    return node


def _parameter_target_node(body: dict[str, Any]) -> dict[str, Any] | None:
    """The node a parameter set's claims are about (schema:about).

    A material_kind target types itself from the curated vocabulary exactly the
    way a material node does (kind -> EMMO class, chemsub IRI as the node
    identity); spec targets are plain IRI references — the described node lives
    in the target's own record, so the reference must not restate it.
    """
    for field in ("material_spec_id", "cell_spec_id"):
        if isinstance(body.get(field), str) and body[field]:
            return {"@id": body[field]}
    kind = body.get("material_kind")
    if not isinstance(kind, str) or not kind:
        return None
    from battinfo.materials import material_kind

    entry = material_kind(kind) or {}
    node: dict[str, Any] = {"@type": entry.get("emmo") or "schema:ChemicalSubstance"}
    if entry.get("chemsub"):
        node["@id"] = entry["chemsub"]
    node["schema:name"] = entry.get("label") or kind
    return node


def _parameter_claim_annotations(claim: dict[str, Any]) -> dict[str, Any]:
    """Per-claim decorations shared by both claim emissions."""
    from battinfo.jsonld import dataset_is_based_on  # noqa: PLC0415

    out: dict[str, Any] = {}
    if isinstance(claim.get("method"), str) and claim["method"]:
        out["schema:measurementTechnique"] = claim["method"]
    if isinstance(claim.get("provenance_class"), str) and claim["provenance_class"]:
        out["schema:additionalProperty"] = {
            "@type": "schema:PropertyValue",
            "schema:name": "provenance_class",
            "schema:value": claim["provenance_class"],
        }
    citation_url = _citation_url_value(claim)
    if citation_url is not None:
        citation: dict[str, Any] = {"@id": citation_url, "@type": "schema:CreativeWork"}
        doi = _citation_doi_value(claim)
        if doi is not None:
            citation["bibo:doi"] = doi
        out["schema:citation"] = citation
    # What this one value was computed from (the datasets of the measurements
    # behind it, say), in the shape a dataset's is_based_on takes.
    based_on = dataset_is_based_on(claim.get("is_based_on"))
    if based_on:
        out["schema:isBasedOn"] = based_on
    return out


def _parameter_claim_variable_node(claim: dict[str, Any]) -> dict[str, Any] | None:
    """A curve or expression claim as a schema:PropertyValue.

    The graph carries the claim's identity, shape, and provenance; the full
    x/y table (or expression string, which IS carried — it is one line) lives
    in the record file that ships beside the graph in every deposit. Restating
    a 100-point OCP table inside the publication graph would bloat every
    deposit for consumers that need the record file anyway.
    """
    parameter = claim.get("parameter")
    if not isinstance(parameter, str) or not parameter:
        return None
    node: dict[str, Any] = {
        "@type": "schema:PropertyValue",
        "schema:name": parameter,
        "schema:propertyID": parameter,
    }
    curve = claim.get("curve")
    expression = claim.get("expression")
    if isinstance(curve, dict):
        xs = curve.get("x") if isinstance(curve.get("x"), list) else []
        parts = [f"tabulated curve vs {curve.get('x_quantity', 'x')}", f"{len(xs)} points"]
        if isinstance(curve.get("branch"), str):
            parts.append(f"{curve['branch']} branch")
        node["schema:description"] = ", ".join(parts)
        if isinstance(curve.get("y_unit"), str):
            node["schema:unitText"] = curve["y_unit"]
            unit_iri = _unit_iri(curve["y_unit"])
            if unit_iri:
                # schema:unitCode takes a URL: the EMMO unit, as a quantity's
                # hasMeasurementUnit gives it.
                node["schema:unitCode"] = {"@id": unit_iri}
    elif isinstance(expression, dict):
        if isinstance(expression.get("text"), str):
            node["schema:value"] = expression["text"]
        language = expression.get("language")
        node["schema:description"] = f"expression ({language})" if isinstance(language, str) else "expression"
    else:
        return None
    node.update(_parameter_claim_annotations(claim))
    return node


# Parameter-file part -> the label its schema:hasPart node is named with.
_PARAMETER_PART_LABELS: dict[str, str] = {
    "cell": "cell",
    "negative_material": "negative electrode material",
    "negative_electrode": "negative electrode",
    "positive_material": "positive electrode material",
    "positive_electrode": "positive electrode",
    "separator": "separator",
    "electrolyte": "electrolyte",
    "state": "initial and thermal state",
}

#: ``schema:propertyID`` naming a parameter file's fingerprint identifier.
PARAMETERS_SHA256_PROPERTY_ID = "parameters-sha256-rfc8785"


def _parameter_claim_nodes(claims: Any) -> dict[str, Any]:
    """A claim list as ``hasProperty`` / ``schema:variableMeasured`` entries.

    Scalar claims become EMMO-typed quantities through the same emitter every
    component uses; curves and expressions become schema:PropertyValue nodes.
    Every claim node names its parameter key in ``schema:propertyID``: two
    keys can share an EMMO class (``electrode_area`` and
    ``external_surface_area`` are both an Area), and the key is what tells
    them apart in the graph.
    """
    property_nodes: list[dict[str, Any]] = []
    variable_nodes: list[dict[str, Any]] = []
    for claim in claims or []:
        if not isinstance(claim, dict):
            continue
        quantity = claim.get("quantity")
        if isinstance(quantity, dict) and isinstance(claim.get("parameter"), str):
            for emitted in _descriptor_property_nodes({claim["parameter"]: quantity}):
                emitted["schema:propertyID"] = claim["parameter"]
                emitted.update(_parameter_claim_annotations(claim))
                property_nodes.append(emitted)
            continue
        variable = _parameter_claim_variable_node(claim)
        if variable is not None:
            variable_nodes.append(variable)
    out: dict[str, Any] = {}
    if property_nodes:
        out["hasProperty"] = property_nodes[0] if len(property_nodes) == 1 else property_nodes
    if variable_nodes:
        out["schema:variableMeasured"] = variable_nodes[0] if len(variable_nodes) == 1 else variable_nodes
    return out


def _parameter_part_node(part: dict[str, Any], record_name: Any) -> dict[str, Any] | None:
    """One part of a parameter file as a blank schema:Dataset node under schema:hasPart."""
    name = part.get("part")
    if not isinstance(name, str) or not name:
        return None
    label = _PARAMETER_PART_LABELS.get(name, name.replace("_", " "))
    node: dict[str, Any] = {"@type": "schema:Dataset"}
    node["schema:name"] = f"{record_name} - {label}" if isinstance(record_name, str) and record_name else label
    about = _parameter_target_node({key: part[key] for key in ("material_kind", "material_spec_id") if part.get(key)})
    if about is not None:
        node["schema:about"] = about
    facets = [{"@type": "schema:PropertyValue", "schema:name": "part", "schema:value": name}]
    if isinstance(part.get("phase"), str) and part["phase"]:
        facets.append({"@type": "schema:PropertyValue", "schema:name": "phase", "schema:value": part["phase"]})
    node["schema:additionalProperty"] = facets[0] if len(facets) == 1 else facets
    node.update(_parameter_claim_nodes(part.get("claims")))
    return node


def _to_domain_battery_jsonld_parameter_set(data: dict[str, Any]) -> dict[str, Any]:
    """Emit a parameter-set record as one schema:Dataset node.

    The node is the source's claims, not their target: claims are what one
    source says, so they hang off the parameter-set node (scalar claims as
    EMMO-typed ``hasProperty`` quantities; curves/expressions as
    schema:PropertyValue under schema:variableMeasured), and the target rides
    ``schema:about``. Asserting the values directly onto the target node
    would collapse "Chen 2020 claims D=3.3e-14" into "D=3.3e-14", which is
    exactly the epistemic distinction the claim model exists to keep.

    A parameter file (one BPX file) is about the cell it describes, or about
    none when it is a virtual cell (stated as ``virtual_cell``). Its parts are
    blank schema:Dataset nodes under ``schema:hasPart``, each with its claims
    and, for a material part, the material on ``schema:about``; its
    fingerprint is a ``schema:identifier`` and the file itself rides
    ``schema:distribution``. On either flavour, the record it replaces (an
    earlier file's, or a parameter set minted under spec/ before 2026-10-11)
    is ``dcterms:replaces``, and what the set was built from (``is_based_on``)
    is ``schema:isBasedOn``, on this node for the whole set and on each claim
    node for that one value.
    """
    from battinfo.jsonld import dataset_is_based_on  # noqa: PLC0415

    body = data.get("parameter_set") if isinstance(data.get("parameter_set"), dict) else {}
    node: dict[str, Any] = {}
    if isinstance(body.get("id"), str):
        node["@id"] = body["id"]
    node["@type"] = "schema:Dataset"
    if isinstance(body.get("name"), str) and body["name"]:
        node["schema:name"] = body["name"]
    if isinstance(body.get("description"), str) and body["description"]:
        node["schema:description"] = body["description"]
    if isinstance(body.get("cell_instance_id"), str) and body["cell_instance_id"]:
        node["schema:about"] = {"@id": body["cell_instance_id"]}
    else:
        about = _parameter_target_node(body)
        if about is not None:
            node["schema:about"] = about
    if isinstance(body.get("parameters_sha256"), str) and body["parameters_sha256"]:
        node["schema:identifier"] = {
            "@type": "schema:PropertyValue",
            "schema:propertyID": PARAMETERS_SHA256_PROPERTY_ID,
            "schema:value": body["parameters_sha256"],
        }
    if isinstance(body.get("supersedes"), str) and body["supersedes"]:
        # A corrected file, or a dataset/ republication of a spec/ record, is a
        # new record that names the one it replaces.
        node["dcterms:replaces"] = {"@id": body["supersedes"]}
    # What the whole set was built from; each claim node carries its own.
    based_on = dataset_is_based_on(body.get("is_based_on"))
    if based_on:
        node["schema:isBasedOn"] = based_on

    scope_values = [
        {"@type": "schema:PropertyValue", "schema:name": key, "schema:value": body[key]}
        for key in ("scope", "electrode_polarity")
        if isinstance(body.get(key), str) and body[key]
    ]
    if body.get("virtual_cell") is True:
        scope_values.append({"@type": "schema:PropertyValue", "schema:name": "virtual_cell", "schema:value": True})
    model_context = body.get("model_context")
    if isinstance(model_context, dict):
        scope_values.extend(
            {"@type": "schema:PropertyValue", "schema:name": f"source_{key}", "schema:value": value}
            for key, value in sorted(model_context.items())
            if isinstance(value, str) and value
        )
    # What the graph does not carry, so a linked-data reader can tell the
    # record is not the whole file: the source file's values the record does
    # not hold (by BPX path), and the extension entries (BPX User-defined)
    # that ride the record file verbatim rather than as claims.
    not_imported = [path for path in body.get("not_imported") or [] if isinstance(path, str) and path]
    if not_imported:
        description = "Values of the source file that this record does not hold, by their path in the file"
        if any(
            isinstance(entry, Mapping) and entry.get("role") == "source" for entry in body.get("distributions") or []
        ):
            description += "; the source file under schema:distribution is the complete copy"
        scope_values.append(
            {
                "@type": "schema:PropertyValue",
                "schema:name": "not_imported",
                "schema:value": not_imported[0] if len(not_imported) == 1 else not_imported,
                "schema:description": description + ".",
            }
        )
    annex = body.get("annex")
    if isinstance(annex, dict) and annex:
        annex_keys = [str(key) for key in annex]
        scope_values.append(
            {
                "@type": "schema:PropertyValue",
                "schema:name": "annex",
                "schema:value": annex_keys[0] if len(annex_keys) == 1 else annex_keys,
                "schema:description": (
                    "Entries of the source file's extension block (BPX User-defined), held verbatim "
                    "in the record file and not as claims."
                ),
            }
        )
    if scope_values:
        node["schema:additionalProperty"] = scope_values[0] if len(scope_values) == 1 else scope_values

    node.update(_parameter_claim_nodes(body.get("claims")))
    part_nodes = [
        part_node
        for part in (body["parts"] if isinstance(body.get("parts"), list) else [])
        if isinstance(part, dict) and (part_node := _parameter_part_node(part, body.get("name"))) is not None
    ]
    if part_nodes:
        node["schema:hasPart"] = part_nodes[0] if len(part_nodes) == 1 else part_nodes

    # The parameter file itself: what a solver reads. Claims above are the
    # index; these are the bytes, addressed by checksum.
    file_nodes = [
        file_node for item in body.get("distributions") or [] if (file_node := _parameter_file_node(item)) is not None
    ]
    if file_nodes:
        if isinstance(body.get("id"), str) and body["id"]:
            # The parent link every deposit file carries, as a dataset's files do.
            for file_node in file_nodes:
                file_node["schema:isPartOf"] = {"@id": body["id"]}
        node["schema:distribution"] = file_nodes[0] if len(file_nodes) == 1 else file_nodes

    citation = _citation_to_jsonld(data.get("provenance"))
    if citation is not None:
        node["schema:citation"] = citation
    notes = [n for n in (data.get("notes") or []) if isinstance(n, str) and n.strip()]
    if notes:
        node["schema:comment"] = notes[0] if len(notes) == 1 else notes
    return {
        "@context": _base_context(
            include_battinfo=True,
            include_has_battery=False,
            include_has_measurement=False,
            include_has_property=True,
            include_bibo=_citation_doi_value(data.get("provenance")) is not None
            or any(
                _citation_doi_value(c) is not None
                for c in [
                    *(body.get("claims") or []),
                    *(
                        claim
                        for part in (body["parts"] if isinstance(body.get("parts"), list) else [])
                        if isinstance(part, dict)
                        for claim in part.get("claims") or []
                    ),
                ]
                if isinstance(c, dict)
            ),
            include_files=bool(file_nodes),
        ),
        "@graph": [node],
    }


def _parameter_file_node(item: Any) -> dict[str, Any] | None:
    """One parameter-set ``distributions`` entry as a schema:DataDownload node.

    Role rides dcterms:type and the format version dcterms:conformsTo, as for
    test-protocol artifacts. A runnable conversion points at its source by
    checksum (prov:wasDerivedFrom) and states what changed as the generating
    activity's description. Ingest checks ride schema:additionalProperty.
    """
    from battinfo.jsonld import schema_checksum_terms  # noqa: PLC0415

    if not isinstance(item, Mapping) or not isinstance(item.get("content_url"), str):
        return None
    out: dict[str, Any] = {
        "@type": "schema:DataDownload",
        "schema:contentUrl": item["content_url"],
    }
    for key, term in (
        ("name", "schema:name"),
        ("description", "schema:description"),
        ("encoding_format", "schema:encodingFormat"),
        ("role", "dcterms:type"),
    ):
        if isinstance(item.get(key), str) and item[key]:
            out[term] = registered_media_type(item[key]) if key == "encoding_format" else item[key]
    conforms_to = item.get("conforms_to")
    if isinstance(conforms_to, str) and conforms_to:
        out["dcterms:conformsTo"] = (
            {"@id": conforms_to} if conforms_to.startswith(("http://", "https://")) else conforms_to
        )
    if isinstance(item.get("byte_size"), int):
        out["dcat:byteSize"] = item["byte_size"]
    out.update(schema_checksum_terms(item.get("checksum")))
    derived_from = item.get("derived_from")
    if isinstance(derived_from, str) and derived_from.startswith("sha256:"):
        out["prov:wasDerivedFrom"] = {
            "@type": "schema:DataDownload",
            "schema:sha256": derived_from.removeprefix("sha256:"),
        }
    if isinstance(item.get("conversion"), str) and item["conversion"]:
        out["prov:wasGeneratedBy"] = {
            "@type": "prov:Activity",
            "dcterms:description": item["conversion"],
        }
    requirements = [r for r in item.get("software_requirements") or [] if isinstance(r, str) and r]
    if requirements:
        out["schema:softwareRequirements"] = requirements[0] if len(requirements) == 1 else requirements
    checks: list[dict[str, Any]] = []
    for check in item.get("checks") or []:
        if not isinstance(check, Mapping) or not isinstance(check.get("check"), str):
            continue
        check_node: dict[str, Any] = {
            "@type": "schema:PropertyValue",
            "schema:name": check["check"],
            "schema:value": bool(check.get("passed")),
        }
        detail = " ".join(str(part) for part in (check.get("tool"), check.get("detail")) if part)
        if detail:
            check_node["schema:description"] = detail
        checked_at = time_literal(check.get("checked_at"), what="checked_at of a file check")
        if checked_at:
            check_node["dcterms:date"] = checked_at
        checks.append(check_node)
    if checks:
        out["schema:additionalProperty"] = checks[0] if len(checks) == 1 else checks
    return out


def _to_domain_battery_jsonld_material(data: dict[str, Any]) -> dict[str, Any]:
    is_spec = isinstance(data.get("material_spec"), dict)
    body = data.get("material_spec") if is_spec else data.get("material")
    body = body if isinstance(body, dict) else {}
    node = _material_node(body)
    if is_spec:
        # A material spec is an information artifact + catalogue entity, not
        # the substance: it types [Description, schema:ProductModel,
        # schema:CreativeWork] (no MaterialSpecification class upstream yet -
        # see ontology-additions-needed) and the ENTIRE substance node -
        # chemsub class stack, sameAs/exactMatch identity, formula,
        # properties, processing - moves under isDescriptionFor. Material
        # LOTS are physical and keep their typing.
        described = node
        node = {"@type": ["Description", "schema:ProductModel", "schema:CreativeWork"]}
        if "@id" in described:
            node["@id"] = described.pop("@id")
            witness_iri = described_iri(node["@id"])
            if witness_iri:
                described["@id"] = witness_iri
        name = body.get("name")
        if isinstance(name, str) and name:
            node["schema:name"] = name
            described["skos:prefLabel"] = name
            described.pop("schema:name", None)
        # Identity anchors are catalogue-level facts: skos:exactMatch is
        # SKOS-concept alignment (symmetric + transitive - on the described
        # substance it would conflate every supplier's witness through the
        # shared Wikidata IRI) and schema:sameAs names a reference page. Both
        # ride the spec node; the substance's identity on the described side
        # is its @type (the chemsub class).
        for anchor in ("schema:sameAs", "skos:exactMatch"):
            if anchor in described:
                node[anchor] = described.pop(anchor)
        manufacturer = body.get("manufacturer")
        manufacturer_name = manufacturer.get("name") if isinstance(manufacturer, Mapping) else manufacturer
        if isinstance(manufacturer_name, str) and manufacturer_name:
            node["schema:manufacturer"] = {
                "@type": "schema:Organization",
                "schema:name": manufacturer_name,
            }
        if isinstance(body.get("product_id"), str) and body["product_id"]:
            node["schema:productID"] = body["product_id"]
        node["isDescriptionFor"] = described
    citation = _citation_to_jsonld(data.get("provenance"))
    if citation is not None:
        node["schema:citation"] = citation
    # Envelope notes are authored free text about this lot; the publication graph
    # already carries them as schema:comment, so the record emitter matches it
    # rather than dropping them.
    notes = [n for n in (data.get("notes") or []) if isinstance(n, str) and n.strip()]
    if notes:
        node["schema:comment"] = notes[0] if len(notes) == 1 else notes
    return {
        "@context": _base_context(
            include_battinfo=True,
            include_has_battery=False,
            include_has_measurement=False,
            include_has_property=True,
            include_bibo=_citation_doi_value(data.get("provenance")) is not None,
        ),
        "@graph": [node],
    }


def _electrode_kind_node_type(kind: Any, polarity: Any) -> str | None:
    """The chemistry-specific EMMO electrode class for a kind, or ``None``.

    Reuses the curated ``*_electrode_basis`` entity mappings the cell-spec
    emitter already uses — a kind is looked up on the side its polarity implies,
    then on the other side, so ``silicon_graphite`` reaches
    ``SiliconGraphiteElectrode`` whether or not the record states a polarity.
    (``_entity_mapping`` normalises the underscore form to the map's hyphenated
    keys, so no second spelling table is needed.)
    """
    if not isinstance(kind, str) or not kind.strip():
        return None
    fields = ("positive_electrode_basis", "negative_electrode_basis")
    if polarity == "negative":
        fields = fields[::-1]
    from battinfo.materials import resolve_material_kind  # noqa: PLC0415

    # The kind as written first, then the material kind it resolves to, so a
    # stored alias or synonym the electrode-basis map does not list ("NCM 523")
    # gets the class of its kind.
    spellings = [kind]
    resolved = resolve_material_kind(kind)
    if resolved is not None and resolved != kind:
        spellings.append(resolved)
    for spelling in spellings:
        for field in fields:
            mapping = _entity_mapping(field, spelling)
            node_type = (mapping or {}).get("node_type")
            if isinstance(node_type, str) and node_type:
                return node_type
    return None


def _electrode_types(kind: Any, polarity: Any) -> str | list[str]:
    """``@type`` for an electrode node: chemistry class + polarity class.

    The chemistry defined-classes (GraphiteElectrode, LithiumIronPhosphateElectrode,
    …) say what the electrode is made of; they do not encode which side it is on,
    so the polarity class is stacked on top.
    """
    from battinfo.electrodes import ELECTRODE_POLARITY_TYPES

    types: list[str] = []
    node_type = _electrode_kind_node_type(kind, polarity)
    if node_type:
        types.append(node_type)
    polarity_type = ELECTRODE_POLARITY_TYPES.get(str(polarity or ""))
    if polarity_type:
        types.append(polarity_type)
    if not types:
        return "Electrode"
    return types[0] if len(types) == 1 else types


def _electrode_holder_node(body: dict[str, Any], *, kind: Any = None, polarity: Any = None) -> dict[str, Any]:
    """The shared electrode node: type, coating, current collector, tab, properties.

    Used for a standalone electrode-spec/electrode record and for an inline
    cell-spec electrode holder, so there is one electrode emitter, never two.
    """
    node: dict[str, Any] = {"@type": _electrode_types(kind, polarity)}
    # A monolithic uncoated electrode (lithium metal foil): the material IS
    # the electrode's active material, at unit fraction — no coating node.
    material = body.get("material")
    if isinstance(material, dict) and material.get("name"):
        mat_node = _typed_constituent_node(material, "ActiveMaterial")
        if mat_node is not None:
            node["hasActiveMaterial"] = mat_node
    coating = _descriptor_electrode_coating_to_jsonld(body.get("coating"))
    if coating:
        node["hasCoating"] = coating
    cc = _descriptor_current_collector_to_jsonld(body.get("current_collector"))
    if cc:
        node["hasCurrentCollector"] = cc
    tab = body.get("tab")
    if isinstance(tab, dict) and tab:
        tab_node: dict[str, Any] = {"@type": "CurrentCollectorTab"}
        if tab.get("material"):
            tab_node["schema:material"] = tab["material"]
        tab_props = _descriptor_property_nodes(tab.get("property"))
        if tab_props:
            tab_node["hasProperty"] = tab_props[0] if len(tab_props) == 1 else tab_props
        if len(tab_node) > 1:
            node["hasCurrentCollectorTab"] = tab_node
    prop_nodes = _descriptor_property_nodes(body.get("property"), term_overrides=_ELECTRODE_PROPERTY_TERMS)
    if prop_nodes:
        node["hasProperty"] = prop_nodes[0] if len(prop_nodes) == 1 else prop_nodes
    return node


def _to_domain_battery_jsonld_electrode(data: dict[str, Any]) -> dict[str, Any]:
    """Emit a standalone electrode-spec / electrode record as domain-battery JSON-LD.

    The spec's ``active_material_kind`` is the semantic anchor: it derives the
    chemistry-specific EMMO electrode class (stacked with the polarity class),
    which types the anonymous physical individual under ``isDescriptionFor`` —
    the spec node itself is a ``schema:CreativeWork``, an information artifact,
    per the cell-spec pattern. ``active_material_spec_id`` rides ``hasActiveMaterial``
    as a linked node — the seam back to the powder record. ``processing`` becomes
    the ``prov:wasGeneratedBy`` Manufacturing process (the same emitter a material
    lot uses), which is why an aqueous and an NMP electrode are legible as
    different designs and not just different strings.
    """
    is_spec = isinstance(data.get("electrode_spec"), dict)
    body = data.get("electrode_spec") if is_spec else data.get("electrode")
    body = body if isinstance(body, dict) else {}

    spec_body = body
    if not is_spec:
        # An instance carries no chemistry of its own; its type comes from the
        # spec it realizes, which is not resolvable here, so it stays generic.
        spec_body = {}
    node = _electrode_holder_node(
        body,
        kind=spec_body.get("active_material_kind", spec_body.get("kind")),
        polarity=spec_body.get("polarity"),
    )
    # The active-material seam and the manufacturing route are facts about the
    # physical electrode, so they stay with the physical node either way. The
    # reference lands on the material spec's DESCRIBED substance (#described):
    # the spec document is a Description, not an ActiveMaterial.
    active_ref = body.get("active_material_spec_id")
    if isinstance(active_ref, str) and active_ref:
        active_target = described_iri(active_ref) or active_ref
        if isinstance(node.get("hasActiveMaterial"), dict):
            # A monolithic `material` already made the node; the described IRI
            # joins it rather than replacing it.
            node["hasActiveMaterial"].setdefault("@id", active_target)
        else:
            node["hasActiveMaterial"] = {"@id": active_target, "@type": "ActiveMaterial"}
    processing = _processing_node(body.get("processing"))
    if processing:
        node["prov:wasGeneratedBy"] = processing
    if is_spec:
        # The spec is an information artifact, not a physical electrode: it
        # types as EMMO's Description — the parent class BatterySpecification
        # itself subclasses, and the domain side of isDescriptionFor — stacked
        # with schema:CreativeWork for schema.org legibility (the cell-spec
        # pattern). Swap Description for ElectrodeSpecification when that
        # class is published (see ontology-additions-needed). The ENTIRE
        # physical node — class stack, coating, collector, tab, properties,
        # active-material seam, route — moves to the anonymous individual
        # under isDescriptionFor: those are facts about the electrode
        # described, not about the description. The spec node keeps only
        # artifact facts (id, name, description, citation).
        described = node
        if isinstance(body.get("name"), str) and body["name"]:
            described["skos:prefLabel"] = body["name"]
        witness_iri = described_iri(body.get("id"))
        if witness_iri:
            described["@id"] = witness_iri
        node = {"@type": ["Description", "schema:ProductModel", "schema:CreativeWork"], "isDescriptionFor": described}
    if isinstance(body.get("id"), str):
        node["@id"] = body["id"]
    if isinstance(body.get("name"), str) and body["name"]:
        node["schema:name"] = body["name"]
    if isinstance(body.get("electrode_spec_id"), str):
        node["schema:isVariantOf"] = {"@id": body["electrode_spec_id"]}
    # Genealogy: a piece cut from a coated roll/web/strip derives from that
    # parent electrode record — one hop per cut, so chains compose.
    if isinstance(body.get("parent_id"), str) and body["parent_id"].strip():
        node["prov:wasDerivedFrom"] = {"@id": body["parent_id"]}
    # Batch identity: the strings tying this record to the physical stack of
    # electrodes on the bench, as named schema:PropertyValues (as materials do).
    identifiers = [
        {"@type": "schema:PropertyValue", "schema:name": key, "schema:value": body[key]}
        for key in ("batch_id", "lot_id", "piece_id")
        if isinstance(body.get(key), str) and body[key].strip()
    ]
    if identifiers:
        node["schema:identifier"] = identifiers[0] if len(identifiers) == 1 else identifiers
    if isinstance(body.get("description"), str) and body["description"]:
        node["schema:description"] = body["description"]
    citation = _citation_to_jsonld(data.get("provenance"))
    if citation is not None:
        node["schema:citation"] = citation
    notes = [n for n in (data.get("notes") or []) if isinstance(n, str) and n.strip()]
    if notes:
        node["schema:comment"] = notes[0] if len(notes) == 1 else notes
    return {
        "@context": _base_context(
            include_battinfo=True,
            include_has_battery=False,
            include_has_measurement=False,
            include_has_property=True,
            include_bibo=_citation_doi_value(data.get("provenance")) is not None,
        ),
        "@graph": [node],
    }


def _component_holder_node(family: str, body: dict[str, Any]) -> dict[str, Any]:
    """Build the domain-battery node for a component holder body, reusing the cell emitters."""
    if family == "electrolyte":
        return _descriptor_electrolyte_to_jsonld(body) or {"@type": "ElectrolyteSolution"}
    if family == "separator":
        return _descriptor_separator_to_jsonld(body) or {"@type": "Separator"}
    if family == "current_collector":
        return _descriptor_current_collector_to_jsonld(body) or {"@type": "CurrentCollector"}
    if family == "housing":
        # A housing record describes the enclosure ASSEMBLY, not a Case: the
        # case is one of its parts (EMMO's own definitions - the CellLid
        # "closes the case", terminals and seals are siblings). No CellHousing
        # class is published yet (upstream ask), so the assembly types as
        # ElectrochemicalComponent - the honest published parent Case itself
        # hangs from - plus schema:Product for the commercial layer, and
        # EVERY part lists uniformly under hasConstituent: the case (typed
        # CoinCase/...), the cap (CellLid), terminals, seals, hardware. The
        # CELL emission path deliberately keeps hasCase for the case - the
        # published axioms read CoinCell => hasCase some CoinCase.
        relations = _descriptor_housing_to_jsonld(body, body.get("cell_format"))
        constituents: list[Any] = []
        for relation in ("hasCase", "hasConstituent"):
            value = relations.pop(relation, None)
            if value is None:
                continue
            constituents.extend(value if isinstance(value, list) else [value])
        node: dict[str, Any] = {"@type": ["ElectrochemicalComponent", "schema:Product"]}
        if constituents:
            node["hasConstituent"] = constituents[0] if len(constituents) == 1 else constituents
        node.update(relations)
        return node
    return {"@type": "schema:Thing"}


def _component_family_of(data: dict[str, Any]) -> tuple[str, dict[str, Any], bool] | None:
    for family in COMPONENT_FAMILIES:
        spec = data.get(f"{family}_spec")
        if isinstance(spec, dict):
            return family, spec, True
        inst = data.get(family)
        if isinstance(inst, dict):
            return family, inst, False
    return None


def _to_domain_battery_jsonld_component(data: dict[str, Any]) -> dict[str, Any]:
    matched = _component_family_of(data)
    assert matched is not None
    family, body, is_spec = matched
    node = _component_holder_node(family, body)
    if is_spec:
        # A spec is an information artifact, not the physical component: it
        # types as EMMO's Description (the class the published
        # Battery*Specification family subclasses) + schema:CreativeWork. The
        # ENTIRE physical node — typing (OrganicElectrolyte, Separator,
        # CoinCase, ...), composition relations (hasCase, hasSolvent,
        # hasConstituent, ...) and quantity properties — moves to the
        # anonymous individual under isDescriptionFor: those are facts about
        # the thing described, not about the description. The spec node keeps
        # only artifact facts (id, name, manufacturer, citation). Swap
        # Description for the per-family specification class when one is
        # published upstream.
        described = node
        if isinstance(body.get("name"), str) and body["name"]:
            described["skos:prefLabel"] = body["name"]
        witness_iri = described_iri(body.get("id"))
        if witness_iri:
            described["@id"] = witness_iri
        node = {"@type": ["Description", "schema:ProductModel", "schema:CreativeWork"], "isDescriptionFor": described}
    if isinstance(body.get("id"), str):
        node["@id"] = body["id"]
    if isinstance(body.get("name"), str) and body["name"] and "schema:name" not in node:
        node["schema:name"] = body["name"]
    if not is_spec and isinstance(body.get(f"{family}_spec_id"), str):
        node["schema:isVariantOf"] = {"@id": body[f"{family}_spec_id"]}
    citation = _citation_to_jsonld(data.get("provenance"))
    if citation is not None:
        node["schema:citation"] = citation
    return {
        "@context": _base_context(
            include_battinfo=True,
            include_has_battery=False,
            include_has_measurement=False,
            include_has_property=True,
            include_bibo=_citation_doi_value(data.get("provenance")) is not None,
        ),
        "@graph": [node],
    }


# Record kinds `_to_domain_battery_jsonld` routes. The other kinds (cell
# instances, test specs, tests, datasets, equipment specs, equipment, channels
# and organizations) are emitted by battinfo.record_to_jsonld only.
_DOMAIN_BATTERY_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "cell_spec",
        "parameter_set",
        "material_spec",
        "material",
        "electrode_spec",
        "electrode",
        *COMPONENT_FAMILIES,
        *(f"{family}_spec" for family in COMPONENT_FAMILIES),
    }
)

# Top-level keys of the base-profile envelope (battinfo.base.schema.json),
# which the legacy emitter maps.
_BASE_ENVELOPE_KEYS = ("record", "battery", "measurements")


def _record_to_jsonld_type(kind: EntityKind) -> str:
    """The ``record_type`` that :func:`battinfo.record_to_jsonld` takes for *kind*."""
    return "cell-instance" if kind.entity_type == "cell" else kind.entity_type


def _unrouted_document_error(data: dict[str, Any]) -> ValueError:
    """The error for a document the domain-battery target cannot map.

    Such documents used to fall through to the legacy emitter, which wrote a
    ``schema:Dataset`` with no ``@id`` and none of the record's content.
    """
    kind = kind_for_doc(data)
    if kind is None:
        if isinstance(data.get("specification"), dict):
            return ValueError("to_jsonld maps a cell descriptor only when it has a schema_version; add one.")
        return ValueError(
            "to_jsonld cannot map this document: it is not a BattINFO record and has none of the "
            f"base-profile keys {', '.join(_BASE_ENVELOPE_KEYS)}."
        )
    hint = f"battinfo.record_to_jsonld(record, {_record_to_jsonld_type(kind)!r})"
    if kind.record_key in _DOMAIN_BATTERY_RECORD_KEYS:
        # A kind this target emits, without the schema_version that routes it.
        # record_to_jsonld has its own emitter for a cell spec, but hands the
        # other kinds back to to_jsonld, so only a cell spec gets the hint.
        message = f"to_jsonld maps {kind.entity_type} records only when they have a schema_version; add one"
        if kind.record_key == "cell_spec":
            return ValueError(f"{message}, or use {hint}.")
        return ValueError(f"{message}.")
    return ValueError(f"to_jsonld does not emit {kind.entity_type} records; use {hint}.")


def _to_domain_battery_jsonld(data: dict[str, Any]) -> dict[str, Any]:
    if isinstance(data.get("parameter_set"), dict):
        return _to_domain_battery_jsonld_parameter_set(data)
    if isinstance(data.get("material_spec"), dict) or isinstance(data.get("material"), dict):
        return _to_domain_battery_jsonld_material(data)
    # A first-class electrode record. Checked before the cell-spec branch would
    # ever see it, and gated on schema_version so a cell descriptor carrying an
    # inline `electrode` holder is never mistaken for an electrode record.
    if isinstance(data.get("electrode_spec"), dict) or (
        isinstance(data.get("electrode"), dict)
        and data.get("schema_version") is not None
        and not isinstance(data.get("cell_spec"), dict)
        and not isinstance(data.get("specification"), dict)
    ):
        return _to_domain_battery_jsonld_electrode(data)
    # Record-level classification wins over component-family sniffing: a cell_spec
    # (or descriptor) record carries inline component blocks (housing, electrodes,
    # separator, ...) as fields, and those keys collide with the standalone
    # component families. Route by the record's own primary key first, and fall to
    # component classification only for a genuinely standalone component record.
    is_record_level = (
        isinstance(data.get("specification"), dict) or isinstance(data.get("cell_spec"), dict)
    ) and data.get("schema_version") is not None
    if not is_record_level and _component_family_of(data) is not None:
        return _to_domain_battery_jsonld_component(data)
    if isinstance(data.get("specification"), dict) and data.get("schema_version") is not None:
        return _to_domain_battery_jsonld_descriptor(data)
    if isinstance(data.get("cell_spec"), dict) and data.get("schema_version") is not None:
        # Cell-type record: normalise to descriptor shape and reuse the descriptor path.
        product = data["cell_spec"]
        specification: dict[str, Any] = {
            "id": product.get("id"),
            "manufacturer": (product.get("manufacturer") or {}).get("name") or product.get("manufacturer", ""),
            "model": product.get("model", ""),
            "format": product.get("cell_format", "unknown"),
            "chemistry": product.get("chemistry", "unknown"),
            "positive_electrode_basis": product.get("positive_electrode_basis", ""),
            "negative_electrode_basis": product.get("negative_electrode_basis", ""),
        }
        if "size_code" in product:
            specification["size_code"] = product["size_code"]
        # The configuration statement and its half-cell marker live in the record
        # body; carry them across or this path reads every cell as a full cell and
        # types the role holders against the wrong configuration.
        for body_field in ("cell_configuration", "reference_electrode"):
            if body_field in product:
                specification[body_field] = product[body_field]
        for field in (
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
        ):
            if field in data:
                specification[field] = data[field]
        if "properties" in data:
            specification["property"] = data["properties"]
        if "notes" in data:
            specification["comment"] = data["notes"]
        descriptor = {
            "schema_version": data.get("schema_version"),
            "specification": specification,
            "provenance": data.get("provenance"),
            "comment": data.get("notes"),
        }
        return _to_domain_battery_jsonld_descriptor(descriptor)
    if kind_for_doc(data) is None and any(key in data for key in _BASE_ENVELOPE_KEYS):
        return _to_domain_battery_jsonld_legacy(data)
    raise _unrouted_document_error(data)


def _to_converter_compatible_jsonld(data: dict[str, Any]) -> dict[str, Any]:
    specification = data.get("specification")
    if not isinstance(specification, dict):
        raise ValueError(
            "converter-compatible export currently supports BattINFO detailed cell descriptor records only."
        )

    root_type = CONVERTER_FORMAT_TYPES.get(str(specification.get("format")), "CoinCell")
    doc: dict[str, Any] = {
        "@context": [
            BATTERY_CONTEXT_URL,
            {
                "schema": "https://schema.org",
                "emmo": "https://w3id.org/emmo#",
                "unit": "https://qudt.org/vocab/unit/",
                "rdfs": "https://www.w3.org/TR/rdf-schema/#ch_comment",
            },
        ],
        "@type": root_type,
    }
    if data.get("schema_version"):
        doc["schema:version"] = data["schema_version"]
    instances = data.get("instances")
    if isinstance(instances, list) and instances:
        first = instances[0] if isinstance(instances[0], dict) else {}
        product_id = first.get("serial_number") or first.get("name")
        if product_id:
            doc["schema:productID"] = product_id
    elif specification.get("model"):
        doc["schema:productID"] = specification["model"]
    manufacturer_node = _agent_text_node(specification.get("manufacturer"))
    if manufacturer_node is not None:
        doc["schema:manufacturer"] = manufacturer_node

    root_comments: list[str] = []
    if isinstance(data.get("comment"), list):
        root_comments.extend([item for item in data["comment"] if isinstance(item, str) and item])
    if isinstance(specification.get("comment"), list):
        root_comments.extend([item for item in specification["comment"] if isinstance(item, str) and item])
    construction = specification.get("construction")
    if isinstance(construction, dict):
        sequence = construction.get("assembly_sequence")
        if isinstance(sequence, list):
            ordered = [str(item).strip() for item in sequence if str(item).strip()]
            if ordered:
                root_comments.append(f"Cell assembly sequence: {', '.join(ordered)}")
        elif construction.get("comment"):
            root_comments.append(f"Cell assembly sequence: {construction['comment']}")
    if root_comments:
        deduped = list(dict.fromkeys(root_comments))
        doc["rdfs:comment"] = deduped[0] if len(deduped) == 1 else deduped

    positive = _converter_electrode_node(specification.get("positive_electrode"))
    if positive is not None:
        doc["hasPositiveElectrode"] = positive
    negative = _converter_electrode_node(specification.get("negative_electrode"))
    if negative is not None:
        doc["hasNegativeElectrode"] = negative
    electrolyte = _converter_electrolyte_node(specification.get("electrolyte"))
    if electrolyte is not None:
        doc["hasElectrolyte"] = electrolyte
    separator = _converter_separator_node(specification.get("separator"))
    if separator is not None:
        doc["hasSeparator"] = separator
    case_node, extra_nodes = _converter_coin_hardware_nodes(_coin_dict_from_housing(specification.get("housing")))
    if case_node is not None:
        doc["hasCase"] = case_node
    if extra_nodes:
        doc["hasConstituent"] = extra_nodes[0] if len(extra_nodes) == 1 else extra_nodes
    return doc


def to_jsonld(data: dict[str, Any], target: str = "domain-battery") -> dict[str, Any]:
    """Transform a record to JSON-LD for a mapping target.

    ``target="domain-battery"`` maps cell-spec, material, electrode, component
    and parameter-set records, and the base-profile envelope of
    ``battinfo.base.schema.json``. For the other record kinds (cell
    instances, test specs, tests, datasets, equipment specs, equipment,
    channels and organizations) it raises ``ValueError`` naming
    :func:`battinfo.record_to_jsonld`, which emits every kind, and it raises
    ``ValueError`` for a document it cannot route. ``target="converter-compatible"``
    maps a cell descriptor to BattInfoConverter JSON-LD.
    """
    if target == "domain-battery":
        doc = _to_domain_battery_jsonld(data)
    elif target == "converter-compatible":
        return _to_converter_compatible_jsonld(data)
    elif target == "batterypass":
        raise ValueError(
            "The 'batterypass' mapping target was removed in 0.8.0: it added a placeholder type, "
            "not Battery Pass data. Use 'domain-battery'."
        )
    else:
        raise ValueError(f"Unknown mapping target '{target}'. Expected 'domain-battery' or 'converter-compatible'.")
    validation = validate_jsonld(doc)
    if not validation.ok:
        raise ValueError(f"json-ld validation failed: {'; '.join(validation.errors)}")
    return doc
