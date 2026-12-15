"""Serialize BattINFO records as JSON-LD.

Each record type (cell-spec, cell-instance, test, test-protocol, dataset) is
transformed into valid JSON-LD using the curated property/unit mappings and the
BattINFO records context at ``data/context/records.context.json``.

The output is immediately usable by any JSON-LD processor (e.g. ``pyld``,
``rdflib`` + ``rdflib-jsonld``) to expand into RDF triples.

Usage::

    from battinfo.jsonld import record_to_jsonld
    import json

    raw = json.loads(Path("cell-spec-xyz.json").read_text())
    ld  = record_to_jsonld(raw, "cell-spec")
"""

from __future__ import annotations

import json
import re
import warnings
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from battinfo._util import is_dataset_series, is_real_number, jsonld_literal, registered_media_type, time_literal
from battinfo.entities import kind_for_doc
from battinfo.testmethod import _is_current_density_unit, _other_quantity_of_unit

_DATA = Path(__file__).parent / "data"
# Inline emission must expand identically to the hosted context the URL names,
# so both load the same versioned file — never the flat assembled context,
# whose stale copies have emitted retired or non-existent IRIs.
_CONTEXT_PATH = _DATA / "context" / "records.context.v1.json"
_CONTEXT_URL = "https://w3id.org/battinfo/context/records/v1.json"

# Inline context dict — loaded once so files are self-contained and parseable
# without network access.
_CONTEXT_INLINE: dict = json.loads(_CONTEXT_PATH.read_text(encoding="utf-8"))["@context"]

# ── Mapping tables (loaded once at module import) ─────────────────────────────


def _load_property_map() -> dict[str, str]:
    path = _DATA / "mappings" / "domain-battery" / "property_map.curated.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {m["key"]: m["class_iri"] for m in raw["mappings"]}


def _load_unit_map() -> dict[str, str]:
    path = _DATA / "mappings" / "domain-battery" / "unit_map.curated.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {m["symbol"]: m["unit_iri"] for m in raw["mappings"]}


def _load_entity_type_map() -> dict:
    path = _DATA / "mappings" / "domain-battery" / "entity_type_map.json"
    return json.loads(path.read_text(encoding="utf-8"))["mappings"]


def _load_test_method_vocab() -> dict:
    base = _DATA / "vocab" / "test-method"
    termination = json.loads((base / "termination.json").read_text(encoding="utf-8"))
    return {
        "step_modes": json.loads((base / "step-modes.json").read_text(encoding="utf-8"))["modes"],
        "quantities": json.loads((base / "quantities.json").read_text(encoding="utf-8")),
        "termination": termination["terminations"],
        "termination_generic": termination["generic"],
    }


_PROP_MAP = _load_property_map()
_UNIT_MAP = _load_unit_map()
_ENTITY_MAP = _load_entity_type_map()
_METHOD_VOCAB = _load_test_method_vocab()


def _test_method_vocab_classes() -> list[str]:
    """Every class the test-method vocabulary names (step processes, setpoint
    and condition quantities, cutoff classes), in file order."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, Mapping):
            cls = value.get("emmo_class")
            if isinstance(cls, str) and cls not in found:
                found.append(cls)
            for item in value.values():
                walk(item)

    for section in ("step_modes", "quantities", "termination", "termination_generic"):
        walk(_METHOD_VOCAB[section])
    return found


def _load_test_method_context_terms() -> dict:
    """Pull the EMMO terms a method graph emits (process classes, relations,
    quantity classes) from the curated domain-battery context, so the assembled
    JSON-LD resolves offline without hand-maintaining their IRIs here."""
    db = json.loads((_DATA / "context" / "domain-battery.context.json").read_text(encoding="utf-8"))["@context"]
    wanted = (
        "hasTask",
        "NumberOfIterations",
        "hasControlParameter",
        "hasTerminationParameter",
        "hasProperty",
        # Every class data/vocab/test-method/ names, read from the vocabulary so
        # a class added there reaches the contexts and the validator with no
        # second list to keep in step. A name the bundled context lacks would be
        # dropped here; tests/test_mapping_governance.py fails on one instead.
        *_test_method_vocab_classes(),
        # Measurement-provenance subtree (as-run conditions emit typed
        # hasMeasurementParameter nodes on the test node itself) and the
        # metrological references the voltage_reference datum resolves to.
        "hasMeasurementParameter",
        "isOutputOf",
        "BatteryMeasurement",
        "hasStringValue",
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
        "RealData",
        "CelsiusTemperature",
        "MeasuredProperty",
        "NominalProperty",
        # Material-spec property classes the descriptor path can emit
        # (specific_capacity mapped but its class was missing from the
        # records context, so it silently dropped at expansion).
        "SpecificCapacity",
        # IEC designation on the described cell (electrochemistry datatype
        # property), beside the schema:productID catalogue string on the spec.
        "hasIECCode",
        # Characterisation-method classes a test protocol types itself with
        # (see TEST_METHOD_CLASS). Pulled from the same bundled context, so the
        # emitter, the hosted context and the validator allowlist cannot drift.
        *TEST_METHOD_CLASS.values(),
    )
    return {t: db[t] for t in wanted if t in db}


# Test-protocol ``kind`` -> characterisation-method class prefLabel. Only kinds whose
# method has a published class are mapped; anything else keeps the untyped plan node.
# Every prefLabel below is verified against domain-electrochemistry 0.39.0 (which
# imports chameo) and resolves in the bundled domain-battery context.
TEST_METHOD_CLASS: dict[str, str] = {
    "gitt": "GalvanostaticIntermittentTitrationTechnique",
    "quasi_ocv": "PseudoOpenCircuitVoltageMethod",
    "cyclic_voltammetry": "CyclicVoltammetry",
    "eis": "ElectrochemicalImpedanceSpectroscopy",
    "impedance": "ElectrochemicalImpedanceSpectroscopy",
    "hppc": "HPPC",
    "cycling": "CyclingTest",
    "rate_capability": "CRateTest",
    "capacity_check": "CapacityTest",
    "formation": "FormationCycling",
}


TEST_METHOD_CONTEXT_TERMS = _load_test_method_context_terms()


def test_method_class(kind: Any) -> str | None:
    """A protocol/test ``kind`` -> its EMMO characterisation-method class, or ``None``.

    Tolerant of the spellings importers produce ("GITT", "rate-capability",
    "quasi OCV"); an unmapped kind returns ``None`` and the caller emits an
    untyped plan node rather than inventing a class.
    """
    if not isinstance(kind, str) or not kind.strip():
        return None
    key = re.sub(r"[\s\-]+", "_", kind.strip().lower())
    cls = TEST_METHOD_CLASS.get(key)
    # Only offer a class the bundled context can actually resolve.
    return cls if cls in TEST_METHOD_CONTEXT_TERMS else None


def step_emmo_class(mode: str, direction: str | None) -> str | None:
    """(mode, direction) → EMMO process class prefLabel for a method step @type.

    A step takes the vocabulary entry for its direction. A step with no
    direction, or with one its mode does not list, takes the mode's ``none``
    entry, so a cc step with no charge or discharge direction is a
    ``CurrentControlledProcess``. Where EMMO has no class for a step, the entry
    names a published parent (a constant-resistance discharge is a
    ``Discharging``) or none: ``None`` is returned for a constant-resistance
    charge, a cr or cccv step with no direction, and an unknown mode, and the
    step is then emitted without a class (see :func:`unmapped_step_reason`).
    """
    entry = _METHOD_VOCAB["step_modes"].get(mode)
    if not entry:
        return None
    dirs = entry.get("directions", {})
    chosen = dirs.get(direction) if isinstance(direction, str) and direction in dirs else dirs.get("none")
    return chosen.get("emmo_class") if isinstance(chosen, Mapping) else None


def method_step_label(step: Mapping[str, Any]) -> str:
    """How a step with no class is labelled: its mode, then its direction when
    it states one (``"cr charge"``, ``"cccv"``)."""
    parts = [str(step.get(key) or "") for key in ("mode", "direction")]
    return " ".join(part for part in parts if part and part != "none") or "step"


def unmapped_step_reason(step: Mapping[str, Any]) -> str | None:
    """Why a leaf method step is emitted without a class, or ``None`` when the
    vocabulary gives it one.

    Shared by the emitter's warning and validation's
    ``semantic.method_step_unmapped``, so both say the same thing.
    """
    mode = str(step.get("mode") or "")
    direction = step.get("direction")
    if mode == "group" or step_emmo_class(mode, direction):
        return None
    label = method_step_label(step)
    reason = (
        f"Step '{label}' has no EMMO process class, so the JSON-LD export emits it without a @type, "
        "with its mode as skos:prefLabel."
    )
    entry = _METHOD_VOCAB["step_modes"].get(mode)
    if not mode:
        return f"{reason} The step names no mode."
    if entry is None:
        return f"{reason} The test-method vocabulary has no step mode '{mode}'."
    dirs = entry.get("directions", {})
    if direction in ("charge", "discharge"):
        return f"{reason} EMMO publishes no class for a {entry.get('label', mode)} {direction} yet."
    typed = [
        f"a {mode} {key} types as {dirs[key]['emmo_class']}"
        for key in ("charge", "discharge")
        if isinstance(dirs.get(key), Mapping) and dirs[key].get("emmo_class")
    ]
    if typed:
        return f"{reason} Give the step its direction: {', '.join(typed)}."
    return reason


def setpoint_emmo_class(quantity: str) -> str | None:
    """Setpoint quantity key → EMMO quantity class prefLabel."""
    entry = _METHOD_VOCAB["quantities"]["setpoints"].get(quantity)
    return entry["emmo_class"] if entry else None


def termination_emmo_class(quantity: str, direction: str | None) -> str | None:
    """(termination quantity, direction) → EMMO termination class prefLabel."""
    terms = _METHOD_VOCAB["termination"].get(quantity)
    if not terms:
        return None
    if quantity == "duration":
        return terms.get("elapsed", {}).get("emmo_class")
    if direction and direction in terms:
        return terms[direction]["emmo_class"]
    if "below" in terms:
        return terms["below"]["emmo_class"]
    return None


# ── Test-protocol condition vocabulary (EMMO domain-battery) ──────────────────
# A test protocol's structured conditions are modelled the way the EMMO
# electrochemistry ontology models a test process: controlled inputs via
# `hasControlParameter`, stop conditions via `hasTerminationParameter`, and
# ambient conditions via `hasProperty` — each a typed quantity with the standard
# `hasNumericalPart`/`hasMeasurementUnit` sub-pattern (see the ontology's
# formation_cycling.jsonld example). These maps let the publication builder turn
# a `{value, unit}` authoring entry into that graph, with a `schema:PropertyValue`
# fallback (and a warning) for any name not in the controlled vocabulary.
#
# Authoring group → EMMO relation predicate.
TEST_CONDITION_GROUP_RELATION: dict[str, str] = {
    "setpoints": "hasControlParameter",
    "termination_criteria": "hasTerminationParameter",
    "conditions": "hasProperty",
}
TEST_CONDITION_GROUPS = tuple(TEST_CONDITION_GROUP_RELATION)
# Authoring condition key → EMMO quantity-class prefLabel (resolved by the context).
# A temperature takes the class an as-run condition of the same key takes
# (transform.json_to_jsonld._MEASUREMENT_PARAMETER_TERMS), or ThermodynamicTemperature
# when it is given in kelvin (:func:`temperature_class`).
TEST_CONDITION_CLASS: dict[str, str] = {
    "c_rate": "CRate",
    "crate": "CRate",
    # The directional C-rates take the subclasses of CRate, as an as-run condition
    # does; the -e spellings are the ones the as-run table tolerates.
    "charging_c_rate": "ChargingCRate",
    "discharging_c_rate": "DischargingCRate",
    "charge_c_rate": "ChargingCRate",
    "discharge_c_rate": "DischargingCRate",
    # P-rates in W/Wh (WattPerWattHour).
    "charging_p_rate": "ChargingPRate",
    "discharging_p_rate": "DischargingPRate",
    # Discharged capacity over rated capacity, in 1 or %, not an energy ratio.
    "depth_of_discharge": "DepthOfDischarge",
    "current": "ElectricCurrent",
    "discharging_current": "ElectricCurrent",
    "charging_current": "ElectricCurrent",
    "voltage": "Voltage",
    "discharging_cutoff_voltage": "LowerVoltageLimit",
    "lower_voltage_limit": "LowerVoltageLimit",
    "charging_cutoff_voltage": "UpperVoltageLimit",
    "upper_voltage_limit": "UpperVoltageLimit",
    "duration": "Duration",
    "number_of_iterations": "NumberOfIterations",
    "cycles": "NumberOfIterations",
    "temperature": "CelsiusTemperature",
    "ambient_temperature": "AmbientCelsiusTemperature",
    "room_temperature": "AmbientCelsiusTemperature",
    "state_of_charge": "StateOfCharge",
    "initial_state_of_charge": "StateOfCharge",
    "applied_pressure": "Pressure",
}
# The temperature classes whose unit is the degree Celsius.
_CELSIUS_TEMPERATURE_CLASSES = frozenset({"CelsiusTemperature", "AmbientCelsiusTemperature"})
# The C-rate classes, CRate and its directional subclasses: the one quantity the
# unit "C" belongs to.
_C_RATE_CLASSES = frozenset({"CRate", "ChargingCRate", "DischargingCRate"})
# Unit symbol -> EMMO unit IRI: the unit terms the records context defines (V, Ah,
# MWh, ...). scripts/assemble_context.py writes them into the context, and the
# JSON-LD validator reads them so a unit is never accepted as a node's @type.
# IMPORTANT: term keys here MUST NOT contain "/" (or ":"). JSON-LD 1.1 treats any
# term whose key has the form of an IRI (i.e. contains "/") as one that MUST expand
# to its own definition; a compound-unit symbol like "Wh/kg" does not, so a strict
# 1.1 processor rejects the ENTIRE context with:
#   "Invalid JSON-LD syntax; term in form of IRI must expand to definition."
# Compound units (Wh/kg, Wh/L, W/kg, W/L, 1/h, …) are therefore intentionally NOT
# defined as symbol terms. They remain fully representable because:
#   1. quantity nodes always emit the unit as an explicit IRI reference
#      (hasMeasurementUnit / qudt:unit -> {"@id": "emmo:WattHourPerKilogram"}),
#      never as a bare @vocab symbol string; and
#   2. ws.py adds slash-free EMMO prefLabel aliases (WattHourPerKilogram, …) to the
#      embedded context from unit_map.curated.json.
CONTEXT_UNIT_SYMBOLS: dict[str, str] = {
    "V": "emmo:Volt",
    "mV": "emmo:MilliVolt",
    "kV": "emmo:KiloVolt",
    "Ah": "emmo:AmpereHour",
    "mAh": "emmo:MilliAmpereHour",
    "A": "emmo:Ampere",
    "mA": "emmo:MilliAmpere",
    "W": "emmo:Watt",
    "kW": "emmo:KiloWatt",
    "Wh": "emmo:Watthour",
    "kWh": "emmo:KiloWatthour",
    "MWh": "emmo:MegaWattHour",
    "Ohm": "emmo:Ohm",
    "mOhm": "emmo:MilliOhm",
    "mohm": "emmo:MilliOhm",
    "degC": "emmo:DegreeCelsius",
    "K": "emmo:Kelvin",
    "g": "emmo:Gram",
    "kg": "emmo:Kilogram",
    "mg": "emmo:MilliGram",
    "mm": "emmo:MilliMetre",
    "cm": "emmo:CentiMetre",
    "m": "emmo:Metre",
    "L": "emmo:Litre",
    "mL": "emmo:MilliLitre",
    "cm3": "emmo:CubicCentiMetre",
    "h": "emmo:Hour",
    "min": "emmo:Minute",
    "s": "emmo:Second",
    # No "C" entry. In real records the bare symbol "C" is only ever a C-rate,
    # and resolve_unit_iri() consults this context before the test-condition
    # table, so a "C" -> Coulomb term here silently shadows the correct
    # electrochemistry:AmperePerAmpereHour mapping (commit 41b7db3).
    "1": "emmo:EMMO_5ebd5e01_0ed3_49a2_a30d_cd05cbe72978",
    # PercentUnit, the only percent unit in the pinned closure. EMMO declares
    # emmo:Percent in a units module the closure does not import.
    "%": "electrochemistry:electrochemistry_8430be19_6cae_4a15_a570_3c15d0d190eb",
}
# Extra unit symbols not in the records context (CRate is current-per-capacity).
TEST_CONDITION_UNIT_IRI: dict[str, str] = {
    "A/Ah": "electrochemistry:AmperePerAmpereHour",
    "Ah/Ah": "electrochemistry:AmperePerAmpereHour",
    "C": "electrochemistry:AmperePerAmpereHour",
}
# The symbols of that table that are a unit on a C-rate only. "C" is how a
# C-rate is written (0.5 C). On any other quantity it is no unit the tables
# map, so it is kept as text, and never read as the coulomb or the degree
# Celsius.
_C_RATE_ONLY_UNIT_SYMBOLS = frozenset({"C"})
# Context terms the test-protocol model needs that the records context lacks.
# Relations are @id-typed; classes/units map a prefLabel to a compact IRI.
TEST_PROTOCOL_CONTEXT_TERMS: dict[str, Any] = {
    "hasControlParameter": {
        "@id": "electrochemistry:electrochemistry_e55f2798_55c8_4fc5_9abb_2f8ac101f3b8",
        "@type": "@id",
    },
    "hasTerminationParameter": {
        "@id": "electrochemistry:electrochemistry_e6a7d617_a581_4782_8374_37d3305e0258",
        "@type": "@id",
    },
    "ControlProperty": "electrochemistry:electrochemistry_33e6986c_b35a_4cae_9a94_acb23248065c",
    "ConventionalProperty": "emmo:EMMO_d8aa8e1f_b650_416d_88a0_5118de945456",
    "CRate": "electrochemistry:electrochemistry_e1fd84eb_acdb_4b2c_b90c_e899d552a3ee",
    "Voltage": "emmo:EMMO_17b031fb_4695_49b6_bb69_189ec63df3ee",
    "ElectricCurrent": "emmo:EMMO_c995ae70_3b84_4ebb_bcfc_69e6a281bb88",
    "Duration": "emmo:EMMO_0adabf6f_7404_44cb_9f65_32d83d8101a3",
    "NumberOfIterations": "electrochemistry:electrochemistry_88dd2bce_fb17_4705_905d_892681812290",
    "StateOfCharge": "electrochemistry:electrochemistry_8b2aaa50_bbe1_45da_8778_8898326246a2",
    "Pressure": "emmo:EMMO_50a44256_9dc5_434b_bad4_74a4d9a29989",
    "AmperePerAmpereHour": "electrochemistry:AmperePerAmpereHour",
}


# ── Test-protocol node builder ────────────────────────────────────────────────
# One implementation, two consumers: ``test_protocol_to_jsonld`` (a standalone
# record document) and the publication graph builder in ``ws.py`` (the same node
# as a graph member). Keeping it here is what keeps the two in parity — the
# publication path had the only implementation, which is why record_to_jsonld
# had no test-protocol emitter at all (readiness finding M5).


def _unit_pref_labels() -> dict[str, tuple[str, str]]:
    """{unit symbol -> (unit IRI, prefLabel)} from the curated unit map."""
    path = _DATA / "mappings" / "domain-battery" / "unit_map.curated.json"
    out: dict[str, tuple[str, str]] = {}
    if not path.exists():
        return out
    for m in json.loads(path.read_text(encoding="utf-8")).get("mappings", []):
        if m.get("symbol") and m.get("unit_iri") and m.get("unit_pref_label"):
            out[m["symbol"]] = (m["unit_iri"], m["unit_pref_label"])
    return out


_UNIT_PREF_LABELS = _unit_pref_labels()


def _resolve_unit_symbol(unit_symbol: str, c_rate: bool) -> str | None:
    labelled = _UNIT_PREF_LABELS.get(unit_symbol)
    if labelled:
        return _compact_iri(labelled[0])
    if unit_symbol in _UNIT_MAP:
        return _compact_iri(_UNIT_MAP[unit_symbol])
    ctx_val = _CONTEXT_INLINE.get(unit_symbol)
    if isinstance(ctx_val, str) and (":" in ctx_val or ctx_val.startswith("http")):
        return ctx_val
    if unit_symbol in _C_RATE_ONLY_UNIT_SYMBOLS and not c_rate:
        return None
    return TEST_CONDITION_UNIT_IRI.get(unit_symbol)


def resolve_unit_iri(unit_symbol: str, *, c_rate: bool = False) -> str | None:
    """Unit symbol -> compact unit IRI, across the curated maps, the records
    context (V, mA, degC, ...) and the test-condition extras (A/Ah for C-rate).
    The symbol as written is tried first, then its normalised spelling, so
    ``mA/cm^2`` and ``mA cm-2`` resolve like ``mA/cm2``. ``C`` is a unit on a
    C-rate only, so it resolves, to the C-rate unit, when *c_rate* says the
    quantity is a C-rate, and to nothing on any other quantity."""
    if not unit_symbol:
        return None
    from battinfo.transform.json_to_jsonld import normalize_unit_symbol  # noqa: PLC0415

    iri = _resolve_unit_symbol(unit_symbol, c_rate)
    if iri:
        return iri
    normalized = normalize_unit_symbol(unit_symbol)
    if normalized and normalized != unit_symbol:
        return _resolve_unit_symbol(normalized, c_rate)
    return None


def c_rate_unit_reason(unit_symbol: Any, *, c_rate: bool) -> str | None:
    """Why *unit_symbol* gets no unit IRI on a quantity that is not a C-rate, or ``None`` when it does or has none to get.

    The reason is given for a unit that resolves on a C-rate only (``C``)
    when *c_rate* is false. The export then keeps the unit as text, as it
    does any unit the tables do not map, and the emitter and the validator
    both warn ``semantic.unit_unmapped`` with this reason.
    """
    if c_rate or not isinstance(unit_symbol, str):
        return None
    if resolve_unit_iri(unit_symbol) is not None or resolve_unit_iri(unit_symbol, c_rate=True) is None:
        return None
    return (
        f"'{unit_symbol.strip()}' is a unit on a C-rate only. On this quantity it gets no EMMO unit IRI, "
        "so the JSON-LD export keeps it as text (schema:unitText) only."
    )


# Where the unit tables give an IRI more than one symbol, the one it reads back
# as. UnitOne is written both for counts ('count') and for fractions ('1'); a
# reader cannot tell which was meant, and '1' is the unit's own symbol.
_READ_BACK_SYMBOLS: dict[str, str] = {
    "https://w3id.org/emmo#EMMO_5ebd5e01_0ed3_49a2_a30d_cd05cbe72978": "1",
}


def _expand_unit_iri(term: str) -> str:
    """*term* as a full IRI: a records-context term or a ``prefix:local`` IRI is expanded."""
    mapped = _CONTEXT_INLINE.get(term)
    if isinstance(mapped, Mapping):
        mapped = mapped.get("@id")
    if isinstance(mapped, str):
        term = mapped
    prefix, sep, local = term.partition(":")
    base = _CONTEXT_INLINE.get(prefix) if sep else None
    if isinstance(base, str) and base.endswith(("#", "/")):
        return base + local
    return term


@lru_cache(maxsize=1)
def _unit_symbols_by_iri() -> dict[str, str]:
    """{full unit IRI -> symbol}: every table the emitters resolve a unit through, reversed.

    The first symbol listed for an IRI wins, in the emitters' own order: the
    curated map, the hand-kept aliases, the candidate map, then the
    records-context unit terms and the test-condition extras. The unit IRIs
    BattINFO wrote by mistake before 0.8.0 read back as the symbol they stood for.
    """
    from battinfo.transform.json_to_jsonld import LEGACY_UNIT_IRIS, MANUAL_UNIT_TYPES  # noqa: PLC0415

    table: dict[str, str] = dict(_READ_BACK_SYMBOLS)

    def _add(symbol: Any, iri: Any) -> None:
        if isinstance(symbol, str) and symbol and isinstance(iri, str) and iri:
            table.setdefault(_expand_unit_iri(iri), symbol)

    for symbol, iri in _UNIT_MAP.items():
        _add(symbol, iri)
    for symbol, iri in MANUAL_UNIT_TYPES.items():
        _add(symbol, iri)
    candidates = _DATA / "mappings" / "domain-battery" / "unit_map.candidates.json"
    if candidates.exists():
        for entry in json.loads(candidates.read_text(encoding="utf-8")).get("mappings", []):
            _add(entry.get("symbol"), entry.get("unit_iri"))
    for symbol, iri in CONTEXT_UNIT_SYMBOLS.items():
        _add(symbol, iri)
    for symbol, iri in TEST_CONDITION_UNIT_IRI.items():
        _add(symbol, iri)
    for iri, symbol in LEGACY_UNIT_IRIS.items():
        _add(symbol, iri)
    return table


def unit_symbol_for_iri(unit: Any) -> str | None:
    """The unit symbol a unit IRI stands for, or ``None`` when no unit table names it.

    The reverse of :func:`resolve_unit_iri` and of the unit lookup the JSON-LD
    emitters use, for code that reads a graph back into records. *unit* may be
    a full IRI, a compact one (``emmo:MilliVolt``), a records-context term or a
    node reference (``{"@id": ...}``). Where several symbols share an IRI, the
    canonical one comes back: ``°C`` for DegreeCelsius, ``1`` for UnitOne. An IRI
    no table names gives ``None``; the caller decides what to keep, and a prefix
    is never dropped to guess at the base unit.
    """
    if isinstance(unit, Mapping):
        unit = unit.get("@id")
    if not isinstance(unit, str) or not unit.strip():
        return None
    return _unit_symbols_by_iri().get(_expand_unit_iri(unit.strip()))


def _attach_unit(node: dict, unit_symbol: Any, *, c_rate: bool = False) -> None:
    """Put the unit on a quantity node: its IRI when one is mapped, otherwise
    the symbol as ``schema:unitText``. A value never loses its unit.
    (``hasMeasurementUnit`` is @id-typed, so a bare symbol there would become a
    relative IRI.) *c_rate* says the quantity is a C-rate, the one quantity
    ``C`` is a unit on (:func:`resolve_unit_iri`). On any other it is kept
    as text, with a ``semantic.unit_unmapped`` warning."""
    if not unit_symbol:
        return
    unit_iri = resolve_unit_iri(str(unit_symbol), c_rate=c_rate)
    if unit_iri:
        node["hasMeasurementUnit"] = {"@id": unit_iri}
        return
    node["schema:unitText"] = str(unit_symbol)
    reason = c_rate_unit_reason(unit_symbol, c_rate=c_rate)
    if reason:
        warnings.warn(f"semantic.unit_unmapped: {reason}", UserWarning, stacklevel=2)


def _value_part(value: Any) -> dict:
    """The value of a quantity node: ``hasNumericalPart`` for a finite real
    number, ``hasStringValue`` for text, and nothing for anything else. Text
    only gets here in a dict that skipped validation; it stays text and is
    never coerced to a number."""
    if is_real_number(value):
        return {"hasNumericalPart": {"hasNumberValue": value}}
    if isinstance(value, str) and value.strip():
        return {"hasStringValue": value}
    return {}


def temperature_class(cls: str, unit_symbol: Any) -> str:
    """*cls*, or ``ThermodynamicTemperature`` when *cls* is a Celsius
    temperature class and the value is given in kelvin."""
    if cls not in _CELSIUS_TEMPERATURE_CLASSES or not unit_symbol:
        return cls
    unit = str(unit_symbol).strip()
    if unit.lower() == "kelvin" or resolve_unit_iri(unit) == CONTEXT_UNIT_SYMBOLS["K"]:
        return "ThermodynamicTemperature"
    return cls


def condition_quantity_node(key: str, value: Any, unit_symbol: str) -> dict | None:
    """A test condition -> EMMO quantity node (the ``@type`` comes from the
    controlled vocabulary), or ``None`` if the key is unmapped or the value is
    neither a number nor text — the caller then falls back to
    ``schema:PropertyValue``. The key rides ``skos:prefLabel``, as on an
    as-run condition, since keys share a class: charging and discharging
    current, state of charge and initial state of charge."""
    cls = TEST_CONDITION_CLASS.get(str(key).lower())
    part = _value_part(value)
    if not cls or not part:
        return None
    node: dict = {"@type": temperature_class(cls, unit_symbol), "skos:prefLabel": str(key), **part}
    if unit_symbol:
        _attach_unit(node, unit_symbol, c_rate=cls in _C_RATE_CLASSES)
    elif cls in _C_RATE_CLASSES:
        # C-rate is dimensionless-by-symbol; default to AmperePerAmpereHour.
        node["hasMeasurementUnit"] = {"@id": TEST_CONDITION_UNIT_IRI["A/Ah"]}
    return node


def typed_quantity_node(emmo_class: str, value: Any, unit_symbol: str, *, c_rate: bool = False) -> dict:
    """An EMMO quantity node with an explicit ``@type`` (used for method steps).

    The quantity is a C-rate, which the unit ``C`` belongs to, when
    *emmo_class* is ``CRate`` or one of its directional subclasses, or *c_rate* says so, as it does for a C-rate
    cutoff, whose class is the generic termination quantity."""
    node: dict = {"@type": emmo_class, **_value_part(value)}
    _attach_unit(node, unit_symbol, c_rate=c_rate or emmo_class in _C_RATE_CLASSES)
    return node


def _setpoint_class(key: str, unit: Any) -> str | None:
    """The quantity class of a step setpoint. A current given per area is a
    current density, whichever key it was written under."""
    qcls = setpoint_emmo_class(key) or TEST_CONDITION_CLASS.get(key.lower())
    if qcls == "ElectricCurrent" and _is_current_density_unit(unit):
        return setpoint_emmo_class("current_density")
    return temperature_class(qcls, unit) if qcls else None


def _termination_class(term: Mapping[str, Any]) -> str | None:
    """The termination class of a step cutoff. A current cutoff is a
    ``LowerCurrentLimit`` or ``UpperCurrentLimit``; stated per area (0.05
    mA/cm2) it is a current-density limit instead. A current limit is an
    electric current, so a current cutoff in a unit of another quantity (V, C,
    Ah) keeps the generic termination class."""
    quantity = str(term.get("quantity") or "")
    unit = term.get("unit")
    if quantity == "current":
        if _is_current_density_unit(unit):
            quantity = "current_density"
        elif isinstance(unit, str) and _other_quantity_of_unit(unit) is not None:
            return _METHOD_VOCAB["termination_generic"]["emmo_class"]
    return termination_emmo_class(quantity, term.get("direction"))


def _is_c_rate_cutoff(term: Mapping[str, Any]) -> bool:
    """True when a step cutoff is on a C-rate. One named ``c_rate`` is, and so
    is a ``current`` cutoff written in a C-rate unit, which the step model reads
    as a C-rate and :func:`_termination_class` gives the generic class."""
    quantity = term.get("quantity")
    if quantity == "c_rate":
        return True
    unit = term.get("unit")
    other = _other_quantity_of_unit(unit) if quantity == "current" and isinstance(unit, str) else None
    return other is not None and other[1] == "c_rate"


def misplaced_c_rate_units(record: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Where a test protocol states a C-rate unit on a quantity that is not a C-rate.

    Returns ``(path, reason)`` for each (:func:`c_rate_unit_reason`). It
    reads the quantities :func:`test_protocol_node` gives a unit, which are
    the conditions the vocabulary types and each step's setpoints, cutoffs,
    duration and temperature, the steps of a group included. The validator
    warns ``semantic.unit_unmapped`` at each path.
    """
    found: list[tuple[str, str]] = []

    def check(path: str, quantity: Any, c_rate: bool, *, condition: bool = False) -> None:
        # A condition is a node only with a value the export can carry.
        value = quantity.get("value") if isinstance(quantity, Mapping) else None
        if value is None or (condition and not _value_part(value)):
            return
        reason = c_rate_unit_reason(quantity.get("unit"), c_rate=c_rate)
        if reason:
            found.append((path, reason))

    def walk(steps: Any, prefix: str) -> None:
        if not isinstance(steps, list):
            return
        for idx, step in enumerate(steps):
            if not isinstance(step, Mapping):
                continue
            path = f"{prefix}[{idx}]"
            if step.get("mode") == "group":
                walk(step.get("steps"), f"{path}.steps")
                continue
            setpoints = step.get("setpoints")
            for key, qty in setpoints.items() if isinstance(setpoints, Mapping) else ():
                qcls = _setpoint_class(str(key), qty.get("unit")) if isinstance(qty, Mapping) else None
                if qcls:
                    check(f"{path}.setpoints.{key}", qty, qcls in _C_RATE_CLASSES)
            termination = step.get("termination")
            for tidx, term in enumerate(termination if isinstance(termination, list) else ()):
                if isinstance(term, Mapping) and _termination_class(term):
                    check(f"{path}.termination[{tidx}]", term, _is_c_rate_cutoff(term))
            check(f"{path}.duration", step.get("duration"), False)
            check(f"{path}.temperature", step.get("temperature"), False, condition=True)

    conditions = record.get("conditions")
    for key, qty in conditions.items() if isinstance(conditions, Mapping) else ():
        cls = TEST_CONDITION_CLASS.get(str(key).lower())
        if cls:
            check(f"conditions.{key}", qty, cls in _C_RATE_CLASSES, condition=True)
    walk(record.get("method"), "method")
    return found


def method_step_node(step: Mapping[str, Any]) -> dict:
    """A descriptive method step -> EMMO process node.

    Groups become an ``IterativeWorkflow`` with ``NumberOfIterations`` + nested
    ``hasTask``; leaf steps carry ``hasControlParameter`` /
    ``hasTerminationParameter`` / ``hasProperty``. A step no published class
    fits keeps its parameters and carries its mode as ``skos:prefLabel``
    instead of a class, with a ``semantic.method_step_unmapped`` warning, as a
    property key with no mapped class does.
    """
    mode = step.get("mode")
    if mode == "group":
        gnode: dict = {"@type": step_emmo_class("group", None) or "IterativeWorkflow"}
        count = step.get("count")
        if isinstance(count, int) and is_real_number(count):
            gnode["NumberOfIterations"] = {"hasNumericalPart": {"hasNumberValue": count}}
        gnode["hasTask"] = [method_step_node(s) for s in (step.get("steps") or []) if isinstance(s, Mapping)]
        return gnode

    step_class = step_emmo_class(str(mode or ""), step.get("direction"))
    if step_class:
        node: dict = {"@type": step_class}
    else:
        node = {"skos:prefLabel": method_step_label(step)}
        warnings.warn(f"semantic.method_step_unmapped: {unmapped_step_reason(step)}", UserWarning, stacklevel=2)
    if step.get("description"):
        node["rdfs:label"] = step["description"]
    controls: list = []
    for key, qty in (step.get("setpoints") or {}).items():
        if not isinstance(qty, Mapping) or qty.get("value") is None:
            continue
        qcls = _setpoint_class(str(key), qty.get("unit"))
        if qcls:
            controls.append(typed_quantity_node(qcls, qty["value"], qty.get("unit", "")))
    if controls:
        node["hasControlParameter"] = controls
    terminations: list = []
    for term in step.get("termination") or []:
        if not isinstance(term, Mapping):
            continue
        tcls = _termination_class(term)
        if tcls and term.get("value") is not None:
            terminations.append(
                typed_quantity_node(tcls, term["value"], term.get("unit", ""), c_rate=_is_c_rate_cutoff(term))
            )
    duration = step.get("duration")
    if isinstance(duration, Mapping) and duration.get("value") is not None:
        dcls = termination_emmo_class("duration", "elapsed") or "Duration"
        terminations.append(typed_quantity_node(dcls, duration["value"], duration.get("unit", "")))
    if terminations:
        node["hasTerminationParameter"] = terminations
    temperature = step.get("temperature")
    if isinstance(temperature, Mapping) and temperature.get("value") is not None:
        tnode = condition_quantity_node("temperature", temperature["value"], temperature.get("unit", ""))
        if tnode is not None:
            node["hasProperty"] = [tnode]
    return node


def protocol_property_value(name: str, value: Any, group: str = "") -> dict:
    """Labelled ``schema:PropertyValue`` fallback for anything outside the
    controlled condition vocabulary. ``group`` rides ``schema:propertyID`` so a
    consumer can still tell a safety limit from an ambient condition."""
    from battinfo.transform.json_to_jsonld import schema_quantity_fields  # noqa: PLC0415

    node: dict = {"@type": "schema:PropertyValue", "schema:name": name}
    if group:
        node["schema:propertyID"] = group
    if isinstance(value, Mapping):
        fields = schema_quantity_fields(value)
        if {"schema:value", "schema:minValue", "schema:maxValue"} & set(fields):
            # A quantity, a range included: the value, bounds and unit as schema.org fields.
            node.update(fields)
        else:
            node["schema:value"] = json.dumps(dict(value), ensure_ascii=False, sort_keys=True)
    else:
        node["schema:value"] = value
    return node


# ── File checksums ────────────────────────────────────────────────────────────
#
# A published digest is an assertion about a file, and a deposit is permanent, so
# the algorithm is always taken from the record and never assumed. SPDX 2.x names
# its hash-algorithm individuals ``spdx:checksumAlgorithm_<name>``; only the
# algorithms SPDX actually defines get an IRI. Anything else (the dataset
# schema's "other" escape hatch) keeps its name as a plain literal rather than
# inventing an SPDX term that does not exist.
_SPDX_CHECKSUM_ALGORITHMS: frozenset[str] = frozenset(
    {
        "adler32",
        "blake2b256",
        "blake2b384",
        "blake2b512",
        "blake3",
        "md2",
        "md4",
        "md5",
        "md6",
        "sha1",
        "sha224",
        "sha256",
        "sha384",
        "sha512",
        "sha3_256",
        "sha3_384",
        "sha3_512",
    }
)


def _checksum_parts(checksum: Any) -> tuple[str, str] | None:
    """``(algorithm, value)`` from a record checksum block, or None if unusable."""
    if not isinstance(checksum, Mapping):
        return None
    algorithm = checksum.get("algorithm")
    value = checksum.get("value")
    if not isinstance(value, str) or not value.strip():
        return None
    if not isinstance(algorithm, str) or not algorithm.strip():
        return None
    return algorithm.strip().lower(), value.strip()


# License slug -> the SPDX license page IRI. Records store licenses either as
# full URLs (datasets: the creativecommons.org deed) or as SPDX-style slugs
# (parameter sets: "cc-by-sa-4.0", set at ingest as a condition of the source).
# spdx.org paths are case-sensitive (/licenses/cc-by-4.0.html is a 404), so each
# IRI spells the id the way SPDX does. The keys cover every id ws.license()
# accepts (ws._KNOWN_LICENSES); a test keeps the two in step.
_LICENSE_SLUG_IRIS: dict[str, str] = {
    "cc-by-4.0": "https://spdx.org/licenses/CC-BY-4.0.html",
    "cc-by-sa-4.0": "https://spdx.org/licenses/CC-BY-SA-4.0.html",
    "cc-by-nc-4.0": "https://spdx.org/licenses/CC-BY-NC-4.0.html",
    "cc-by-nc-sa-4.0": "https://spdx.org/licenses/CC-BY-NC-SA-4.0.html",
    "cc-by-nd-4.0": "https://spdx.org/licenses/CC-BY-ND-4.0.html",
    "cc-by-nc-nd-4.0": "https://spdx.org/licenses/CC-BY-NC-ND-4.0.html",
    "cc-by-3.0": "https://spdx.org/licenses/CC-BY-3.0.html",
    "cc-by-sa-3.0": "https://spdx.org/licenses/CC-BY-SA-3.0.html",
    "cc0-1.0": "https://spdx.org/licenses/CC0-1.0.html",
    "cc-pddc": "https://spdx.org/licenses/CC-PDDC.html",
    "pddl-1.0": "https://spdx.org/licenses/PDDL-1.0.html",
    "odbl-1.0": "https://spdx.org/licenses/ODbL-1.0.html",
    "odc-by-1.0": "https://spdx.org/licenses/ODC-By-1.0.html",
    "mit": "https://spdx.org/licenses/MIT.html",
    "apache-2.0": "https://spdx.org/licenses/Apache-2.0.html",
    "bsd-2-clause": "https://spdx.org/licenses/BSD-2-Clause.html",
    "bsd-3-clause": "https://spdx.org/licenses/BSD-3-Clause.html",
    "gpl-2.0": "https://spdx.org/licenses/GPL-2.0-only.html",
    "gpl-2.0-only": "https://spdx.org/licenses/GPL-2.0-only.html",
    "gpl-3.0": "https://spdx.org/licenses/GPL-3.0-only.html",
    "gpl-3.0-only": "https://spdx.org/licenses/GPL-3.0-only.html",
    "gpl-3.0-or-later": "https://spdx.org/licenses/GPL-3.0-or-later.html",
    "lgpl-2.1": "https://spdx.org/licenses/LGPL-2.1-only.html",
    "lgpl-3.0": "https://spdx.org/licenses/LGPL-3.0-only.html",
    "agpl-3.0": "https://spdx.org/licenses/AGPL-3.0-only.html",
    "mpl-2.0": "https://spdx.org/licenses/MPL-2.0.html",
}
_LICENSE_IRIS_BY_LOWER: dict[str, str] = {iri.lower(): iri for iri in _LICENSE_SLUG_IRIS.values()}
_SPDX_LICENSE_PAGE = re.compile(r"https://spdx\.org/licenses/([^/?#]+)\.html", re.IGNORECASE)


def canonical_license_iri(url: str) -> str:
    """An spdx.org licence page in SPDX's own spelling, when the table knows it.

    Earlier versions built the page from the lower-case id, so records and
    deposits can hold ``https://spdx.org/licenses/cc-by-4.0.html``, which is a
    404. A page that matches a table entry case-insensitively becomes that
    entry, and so does a page named by one of the table's lower-case ids
    (``gpl-3.0.html`` becomes ``GPL-3.0-only.html``). Every other URL, an
    spdx.org page the table does not know among them, is returned as given.
    """
    text = url.strip()
    known = _LICENSE_IRIS_BY_LOWER.get(text.lower())
    if known:
        return known
    page = _SPDX_LICENSE_PAGE.fullmatch(text)
    if page and page.group(1).islower():
        return _LICENSE_SLUG_IRIS.get(page.group(1), url)
    return url


def license_node(value: Any) -> dict | str | None:
    """A record ``license`` value -> a ``dcterms:license`` object or literal.

    A bare slug emitted as ``{"@id": "cc-by-sa-4.0"}`` is a RELATIVE IRI that
    resolves against the document base into garbage. URLs pass through as IRI
    references (an spdx.org page in SPDX's own spelling, see
    :func:`canonical_license_iri`), known slugs map to their SPDX page, and
    anything else emits as a plain literal — honest text beats a broken link.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.startswith(("http://", "https://")):
        return {"@id": canonical_license_iri(text)}
    iri = _LICENSE_SLUG_IRIS.get(text.lower())
    if iri:
        return {"@id": iri}
    return text


def checksum_node(checksum: Any) -> dict | None:
    """A record ``checksum`` block -> an ``spdx:Checksum`` node, or None.

    The node carries the algorithm the record ACTUALLY states. Emitting an md5
    digest under the sha256 term would publish a false claim about the file, so
    the algorithm is never defaulted; where SPDX defines the algorithm the term
    is an IRI reference, so it links to the SPDX individual rather than being a
    look-alike string.
    """
    parts = _checksum_parts(checksum)
    if parts is None:
        return None
    algorithm, value = parts
    node: dict = {"@type": "spdx:Checksum"}
    if algorithm in _SPDX_CHECKSUM_ALGORITHMS:
        node["spdx:checksumAlgorithm"] = {"@id": f"spdx:checksumAlgorithm_{algorithm}"}
    else:
        node["spdx:checksumAlgorithm"] = algorithm
    node["spdx:checksumValue"] = value
    return node


def schema_checksum_terms(checksum: Any) -> dict:
    """A record ``checksum`` block -> its schema.org terms (``{}`` when unusable).

    schema.org names exactly one algorithm (``schema:sha256``), so that term is
    reserved for a genuine sha256; every other algorithm rides a named
    ``schema:PropertyValue`` instead of being relabeled as one.
    """
    parts = _checksum_parts(checksum)
    if parts is None:
        return {}
    algorithm, value = parts
    if algorithm == "sha256":
        return {"schema:sha256": value}
    return {
        "schema:checksum": {
            "@type": "schema:PropertyValue",
            "schema:propertyID": algorithm,
            "schema:name": algorithm,
            "schema:value": value,
        }
    }


def artifact_distribution_node(art: Mapping[str, Any], *, locator_url: Callable[[str], Any] | None = None) -> dict:
    """An actionable artifact link -> a ``dcat:Distribution`` node, so the runnable
    protocol file is machine-discoverable alongside the descriptive method.

    *locator_url* resolves a workspace-relative locator to its hosted URL; the
    publication path injects one (files being uploaded resolve to the deposit),
    and the standalone record path leaves the locator as authored.
    """
    node: dict = {"@type": "dcat:Distribution"}
    role = art.get("role")
    fmt = art.get("format")
    title = (role or "").replace("_", " ")
    if fmt:
        title = f"{title} ({fmt})".strip()
    if title:
        node["dcterms:title"] = title
    loc = art.get("locator")
    if loc:
        if locator_url is not None:
            node["dcat:downloadURL"] = locator_url(str(loc))
        else:
            node["dcat:downloadURL"] = {"@id": str(loc)} if str(loc).startswith(("http://", "https://")) else str(loc)
    if art.get("media_type"):
        node["dcat:mediaType"] = registered_media_type(str(art["media_type"]))
    ct = art.get("conforms_to")
    if ct:
        node["dcterms:conformsTo"] = {"@id": ct} if str(ct).startswith(("http://", "https://")) else ct
    if isinstance(art.get("byte_size"), int):
        node["dcat:byteSize"] = art["byte_size"]
    # Standard vocabulary (no custom battinfo: terms): the artifact role is a
    # dcterms:type, the format token a dcterms:format, the checksum an spdx:Checksum.
    if role:
        node["dcterms:type"] = role
    if fmt:
        node["dcterms:format"] = fmt
    if art.get("sha256"):
        # The artifact model names this field sha256, so the algorithm is known;
        # it still goes through the shared builder so every checksum in every
        # document has one shape and one predicate.
        node["spdx:checksum"] = checksum_node({"algorithm": "sha256", "value": art["sha256"]})
    return node


def test_protocol_node(
    record: Mapping[str, Any],
    *,
    locator_url: Callable[[str], Any] | None = None,
) -> dict | None:
    """A test-protocol record -> its publication-graph node (no ``@context``).

    PROV-O: the thing a ``prov:used`` plan-link targets is a ``prov:Plan``;
    ``schema:HowTo`` is the schema.org analog for a procedure. Where the
    protocol's kind names a published characterisation method (GITT, pseudo-OCV,
    EIS, ...), that class joins the ``@type`` so the plan is queryable as the
    method it is. Returns ``None`` when the record carries no protocol IRI.
    """
    raw_spec = record.get("test_spec")
    spec: Mapping[str, Any] = raw_spec if isinstance(raw_spec, Mapping) else {}
    iri = spec.get("id")
    if not isinstance(iri, str) or not iri:
        return None

    types: list = ["prov:Plan", "schema:HowTo"]
    method_class = test_method_class(spec.get("kind"))
    if method_class:
        types.append(method_class)
    node: dict = {"@type": types, "@id": iri}
    if spec.get("name"):
        node["schema:name"] = spec["name"]
    if spec.get("kind"):
        node["schema:additionalType"] = spec["kind"]
    if spec.get("description"):
        node["schema:description"] = spec["description"]

    # ── Descriptive method -> EMMO process graph (queryable) ──────────────────
    # The ordered method becomes a hasTask chain of typed step nodes, each
    # carrying hasControlParameter / hasTerminationParameter / hasProperty.
    method = record.get("method") or []
    if isinstance(method, list) and method:
        node["hasTask"] = [method_step_node(s) for s in method if isinstance(s, Mapping)]

    props: list = []
    fallback: list = []
    conditions = record.get("conditions")
    if isinstance(conditions, Mapping):
        for name, raw_value in conditions.items():
            value = raw_value.get("value") if isinstance(raw_value, Mapping) else raw_value
            unit = raw_value.get("unit", "") if isinstance(raw_value, Mapping) else ""
            qnode = condition_quantity_node(name, value, unit) if value is not None else None
            if qnode is not None:
                props.append(qnode)
            else:
                fallback.append(protocol_property_value(name, raw_value, "conditions"))
    if props:
        node["hasProperty"] = props
    # Global safety limits (max_voltage_V, max_temperature_degC, ...) are part of
    # the protocol; emit each as a labelled PropertyValue so none is dropped.
    safety = record.get("safety")
    if isinstance(safety, Mapping):
        for key, value in safety.items():
            if value is not None:
                fallback.append(protocol_property_value(str(key), value, "safety"))
    if fallback:
        node["schema:additionalProperty"] = fallback

    # Actionable layer: link runnable protocol files as distributions.
    artifacts = record.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        node["dcat:distribution"] = [
            artifact_distribution_node(a, locator_url=locator_url) for a in artifacts if isinstance(a, Mapping)
        ]
    return node


def test_protocol_context() -> dict:
    """The ``@context`` a standalone test-protocol document needs.

    The records context plus the prefLabel -> compact-IRI class table and the
    method/protocol vocabulary — the same layering the publication graph uses, so
    a protocol resolves identically standalone and inside a deposit.
    """
    from battinfo.transform.cell_spec_node import label_to_compact  # noqa: PLC0415

    context: dict = dict(_CONTEXT_INLINE)
    context.update(label_to_compact())
    for term, value in TEST_PROTOCOL_CONTEXT_TERMS.items():
        context.setdefault(term, value)
    for term, value in TEST_METHOD_CONTEXT_TERMS.items():
        context.setdefault(term, value)
    return context


def test_protocol_to_jsonld(record: dict) -> dict:
    """Transform a test-protocol (test-spec) record dict to JSON-LD."""
    node = test_protocol_node(record) or {"@type": ["prov:Plan", "schema:HowTo"], "@id": ""}
    prov = record.get("provenance") or {}
    if prov:
        node["dcterms:source"] = _provenance(prov)
    return {"@context": test_protocol_context(), **node}


# EMMO battery-type IRIs (from domain-battery.context.json)
_BATTERY_TYPE_IRIS: dict[str, str] = {
    "BatteryCell": "https://w3id.org/emmo/domain/battery#battery_68ed592a_7924_45d0_a108_94d6275d57f0",
    "CylindricalBattery": "https://w3id.org/emmo/domain/battery#battery_ac604ecd_cc60_4b98_b57c_74cd5d3ccd40",
    # Underscore-named twin minted in domain-battery 0.20.2; the hyphen-named
    # original is deprecated upstream (dcterms:isReplacedBy, issue #73).
    "PrismaticBattery": "https://w3id.org/emmo/domain/battery#battery_86c9ca80_de6f_417f_afdc_a7e52fa6322d",
    "PouchCell": "https://w3id.org/emmo/domain/battery#battery_392b3f47_d62a_4bd4_a819_b58b09b8843a",
    "CoinCell": "https://w3id.org/emmo/domain/battery#battery_b7fdab58_6e91_4c84_b097_b06eff86a124",
    "LithiumIonBattery": "https://w3id.org/emmo/domain/battery#battery_96addc62_ea04_449a_8237_4cd541dd8e5f",
    "LithiumMetalBattery": "https://w3id.org/emmo/domain/battery#battery_ada13509_4eed_4e40_a7b1_4cc488144154",
    "SodiumIonBattery": "https://w3id.org/emmo/domain/battery#battery_42329a95_03fe_4ec1_83cb_b7e8ed52f68a",
}

# ── Helpers ───────────────────────────────────────────────────────────────────


def _compact_iri(iri: str) -> str:
    """Return a compact IRI string (prefix:local) where known, else the full IRI."""
    prefixes = {
        "https://w3id.org/emmo/domain/battery#": "battery:",
        "https://w3id.org/emmo/domain/electrochemistry#": "electrochemistry:",
        "https://w3id.org/emmo#": "emmo:",
    }
    for base, prefix in prefixes.items():
        if iri.startswith(base):
            return prefix + iri[len(base) :]
    return iri


def _quantity(value: Any, unit: str) -> dict:
    """Convert {value, unit} to an EMMO quantity node.

    Uses the same EMMO ``hasNumericalPart``/``hasNumberValue``/``hasMeasurementUnit``
    encoding as the published builder (ws.py) — a single, shared quantity serialization
    across publication and validation (no parallel QUDT form). Text goes to
    ``hasStringValue``, as in every emitter.
    """
    node: dict = dict(_value_part(value))
    unit_iri = _UNIT_MAP.get(unit)
    if unit_iri:
        node["hasMeasurementUnit"] = {"@id": unit_iri}
    elif unit:
        # Unmapped unit: emit a plain-text literal. hasMeasurementUnit is @id-typed in the
        # records context, so a bare symbol there is coerced to a cwd-relative file:// IRI on
        # RDF export — a portability leak. schema:unitText keeps the symbol as a literal (D-2).
        node["schema:unitText"] = unit
    return node


def _rdf_types_for(cell_format: str, chemistry: str) -> list[str]:
    """Return a list of EMMO IRI strings for the given format and chemistry."""
    types: list[str] = []
    fmt_entry = _ENTITY_MAP.get("format", {}).get((cell_format or "").lower())
    if fmt_entry:
        for t in fmt_entry.get("battery_types", []):
            iri = _BATTERY_TYPE_IRIS.get(t)
            if iri:
                types.append(iri)
    chem_entry = _ENTITY_MAP.get("chemistry", {}).get((chemistry or "").lower())
    if chem_entry:
        for t in chem_entry.get("battery_types", []):
            iri = _BATTERY_TYPE_IRIS.get(t)
            if iri and iri not in types:
                types.append(iri)
    if not types:
        types.append(_BATTERY_TYPE_IRIS["BatteryCell"])
    return types


# ── Per-type transformers ─────────────────────────────────────────────────────


def cell_spec_to_jsonld(record: dict) -> dict:
    """Transform a cell-spec record dict to JSON-LD (canonical spec-node shape).

    Delegates to the shared canonical builder
    (:func:`battinfo.transform.cell_spec_node.build_cell_spec_node`) so
    ``record_to_jsonld`` emits the exact node the resolver artifact and the
    Zenodo/local publication graph emit: ``@type ["BatteryCellSpecification",
    "schema:ProductModel", "schema:CreativeWork"]``, with the described battery
    under ``isDescriptionFor`` carrying the physical EMMO class stack
    (chemistry/format/electrode bases via @type stacking, not literal
    predicates) plus the EMMO ``hasProperty`` quantities and composition, and a
    standard-vocabulary (dcterms/PROV) provenance node on the spec.

    The inline ``@context`` is the records context extended with the
    prefLabel -> compact-IRI table, so every emitted ``@type`` resolves offline.
    """
    # Deferred import: transform.cell_spec_node pulls in the transform stack.
    from battinfo.transform.cell_spec_node import (  # noqa: PLC0415
        build_cell_spec_node,
        label_to_compact,
    )

    if "cell_spec" not in record and "specification" in record:
        record = {**record, "cell_spec": record["specification"]}
    context: dict = dict(_CONTEXT_INLINE)
    context.update(label_to_compact())
    return {"@context": context, **build_cell_spec_node(record)}


def electrode_role_links(cell_instance: Mapping, cell_spec: Mapping | None = None) -> dict:
    """``{relation: node}`` for the electrodes a cell instance was built from.

    The cell cites the ``electrode`` records physically in it, one per role, as
    linked nodes: the ``@id`` is the electrode record's own IRI, so its chemistry,
    design link and as-built values merge onto the node from the electrode record
    rather than being copied here. The ``@type`` is the role the cell assigned,
    which is the one thing the electrode record cannot know — the same disc is a
    working electrode in one build and a counter electrode in another.

    *cell_spec* is the instance's spec body, when the caller has it. The half-cell
    rule needs it: an instance states no configuration of its own, so whether its
    counter electrode is also its reference is read off the spec, the same way an
    instance inherits its physical type and its manufacturer from the spec. Given
    no spec, the counter electrode types as ``CounterElectrode`` alone — the
    honest reading of a record that does not say it is a half cell.
    """
    from battinfo.electrodes import ELECTRODE_ROLE_RELATIONS, electrode_role_link  # noqa: PLC0415

    configuration = None
    if isinstance(cell_spec, Mapping):
        configuration = cell_spec.get("cell_configuration")
        if configuration is None and cell_spec.get("reference_electrode"):
            configuration = "half_cell"
    links: dict = {}
    for role, relation in ELECTRODE_ROLE_RELATIONS.items():
        electrode_id = cell_instance.get(f"{role}_electrode_id")
        if isinstance(electrode_id, str) and electrode_id:
            links[relation] = electrode_role_link(role, electrode_id, configuration)
    return links


def _role_context_terms() -> dict:
    """The electrode-role terms, taken from the shared prefLabel -> IRI table.

    ``records.context.json`` is generated from the schema's ``slot_uri``
    declarations and carries no EMMO class terms, so a document that names an
    electrode role has to bring those terms with it or they will not resolve
    offline. Read from ``label_to_compact()`` — the same table that fed the
    hosted v1 context — so the inline and URL forms cannot disagree.
    """
    from battinfo.transform.cell_spec_node import label_to_compact  # noqa: PLC0415

    table = label_to_compact()
    wanted = (
        "hasWorkingElectrode",
        "hasCounterElectrode",
        "WorkingElectrode",
        "CounterElectrode",
        "ReferenceElectrode",
    )
    return {term: table[term] for term in wanted if term in table}


def cell_instance_to_jsonld(record: dict, *, cell_spec: Mapping | None = None) -> dict:
    """Transform a cell-instance record dict to JSON-LD.

    Standard vocabularies only (IDENTIFIER_POLICY.md section 14): the physical
    cell is an EMMO ``BatteryCell`` (+ ``schema:IndividualProduct``), the link
    to its spec uses EMMO ``hasDescription`` mirrored by ``schema:isVariantOf``
    (the same pair the resolver emits), the batch id rides in a
    ``schema:identifier`` PropertyValue, and datasets hang off
    ``schema:workExample`` — no ``battinfo:`` predicates.

    Electrode roles are the exception to "standard vocabularies only", as they
    are on the cell spec: ``hasWorkingElectrode`` / ``hasCounterElectrode`` are
    EMMO relations, because nothing in schema.org says what an electrode is.
    Pass *cell_spec* (the spec's body) to let a half cell's counter electrode
    also type as its reference; see :func:`electrode_role_links`.
    """
    ci = record.get("cell_instance") or {}
    prov = record.get("provenance") or {}
    datasets = record.get("datasets") or []

    role_links = electrode_role_links(ci, cell_spec)
    context: dict = {**_CONTEXT_INLINE, **_role_context_terms()} if role_links else _CONTEXT_INLINE

    node: dict = {
        "@context": context,
        "@type": ["BatteryCell", "schema:IndividualProduct"],
        "@id": ci.get("id", ""),
        "schema:name": ci.get("name"),
        "schema:serialNumber": ci.get("serial_number"),
    }
    if ci.get("cell_spec_id"):
        node["hasDescription"] = {"@id": ci["cell_spec_id"]}
        node["schema:isVariantOf"] = {"@id": ci["cell_spec_id"]}
    node.update(role_links)
    if ci.get("batch_id"):
        node["schema:identifier"] = {
            "@type": "schema:PropertyValue",
            "schema:propertyID": "batch_id",
            "schema:value": ci["batch_id"],
        }
    if ci.get("manufactured_at"):
        node["schema:productionDate"] = ci["manufactured_at"]
    if ci.get("expires_at"):
        node["schema:expires"] = ci["expires_at"]
    measured = cell_measured_property_nodes(record.get("measured"), context_label=str(ci.get("id") or "cell"))
    if measured:
        node["hasProperty"] = measured
    if datasets:
        node["schema:workExample"] = [{"@id": d["id"]} for d in datasets if d.get("id")]
    if prov:
        node["dcterms:source"] = _provenance(prov)

    return {k: v for k, v in node.items() if v is not None and v != [] and v != {}}


def cell_measured_property_nodes(measured: Any, *, context_label: str = "") -> list[dict]:
    """``hasProperty`` quantity nodes for a cell's ``measured`` block.

    The block uses the keys of a cell spec's ``properties``, each read as the
    value measured on this cell, so its nodes take the shape the cell-spec
    node gives its properties. A quantity that states no ``value_basis`` is
    a MeasuredProperty rather than the key's declared basis, so its
    conditions emit as the parameters of the measurement it is the output of.
    Shared by :func:`cell_instance_to_jsonld` and the deposit graph that
    ``ws.zenodo()`` builds.
    """
    if not isinstance(measured, Mapping) or not measured:
        return []
    from battinfo.transform.cell_spec_node import cell_spec_property_nodes  # noqa: PLC0415

    quantities = {
        key: {**quantity, "value_basis": quantity.get("value_basis") or quantity.get("co_type") or "Measured"}
        for key, quantity in measured.items()
        if isinstance(quantity, Mapping)
    }
    return cell_spec_property_nodes(quantities, context_label=context_label)


def dataset_is_based_on(values: Any) -> list[dict]:
    """A dataset's ``is_based_on`` IRIs as ``schema:isBasedOn`` references.

    The shape the resolver writes, shared by :func:`dataset_to_jsonld`, the
    deposit graph that ``ws.zenodo()`` builds and the parameter-set emitter
    (a parameter set is a dataset, and each of its claims may name what its
    value was computed from). Entries that are not strings are skipped.
    """
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    return [{"@id": item} for item in values if isinstance(item, str) and item]


def test_to_jsonld(record: dict) -> dict:
    """Transform a test record dict to JSON-LD.

    Standard vocabularies only (IDENTIFIER_POLICY.md section 14): the test is a
    ``BatteryTest`` / ``schema:Action`` / ``prov:Activity``; its kind is a
    ``schema:additionalType``, the instrument a ``schema:instrument``, the
    protocol name a ``schema:measurementTechnique`` (the term the round-trip
    importer already reads — ``schema:name`` carries the test's own name), the
    status a ``schema:actionStatus``, the tested cell the EMMO
    ``hasTestObject``, the protocol reference a ``dcterms:conformsTo``, and
    produced datasets ``schema:result`` — no ``battinfo:`` predicates.
    """
    test = record.get("test") or {}
    prov = record.get("provenance") or {}

    node: dict = {
        "@context": _CONTEXT_INLINE,
        "@type": ["BatteryTest", "schema:Action", "prov:Activity"],
        "@id": test.get("id", ""),
        "schema:name": test.get("name"),
        "schema:additionalType": test.get("kind"),
        "schema:instrument": test.get("instrument_name"),
        "schema:measurementTechnique": test.get("protocol_name"),
        "schema:actionStatus": test.get("status"),
    }
    if test.get("cell_id"):
        node["hasTestObject"] = {"@id": test["cell_id"]}
    # Equipment/channel provenance: a registered equipment unit becomes a real
    # hasTestEquipment node (its IRI + the instrument display name), and the
    # channel the test ran on rides prov:used (the node is a prov:Activity).
    if test.get("equipment_id"):
        equip: dict = {"@id": test["equipment_id"]}
        if test.get("instrument_name"):
            equip["schema:name"] = test["instrument_name"]
        node["hasTestEquipment"] = equip
    if test.get("channel_id"):
        node["prov:used"] = {"@id": test["channel_id"]}
    if test.get("protocol_id"):
        node["dcterms:conformsTo"] = {"@id": test["protocol_id"]}
    if test.get("dataset_ids"):
        # Skip None / non-string entries so a partial record never emits {"@id": null}
        # (invalid JSON-LD — @id must be a string IRI).
        node["schema:result"] = [{"@id": d} for d in test["dataset_ids"] if isinstance(d, str) and d]
    node.update(test_period_terms(test))
    node.update(as_run_condition_terms(test.get("conditions")))
    if prov:
        node["dcterms:source"] = _provenance(prov)

    return {k: v for k, v in node.items() if v is not None and v != [] and v != {}}


def test_period_terms(test: Mapping) -> dict:
    """The terms a test's ``started_at`` and ``ended_at`` add to its node, or ``{}``.

    Shared by :func:`test_to_jsonld` and the deposit graph that ``ws.zenodo()``
    builds. Each time is a typed PROV literal, with its ISO text beside it under
    the schema.org term. A number that is no date, such as a time in
    milliseconds, is left out with a warning.
    """
    terms: dict = {}
    for field, prov_term, schema_term in (
        ("started_at", "prov:startedAtTime", "schema:startTime"),
        ("ended_at", "prov:endedAtTime", "schema:endTime"),
    ):
        what = f"{field} of test {test.get('id') or test.get('name') or 'without an id'}"
        literal = time_literal(test.get(field) or None, what=what)
        if literal:
            terms[prov_term] = literal
            terms[schema_term] = jsonld_literal(literal)
    return terms


def as_run_condition_terms(conditions: Any) -> dict:
    """The terms a test's as-run ``conditions`` add to its node, or ``{}``.

    Shared by :func:`test_to_jsonld` and the deposit graph that ``ws.zenodo()``
    builds, so a test reads the same as a record and in a deposit.

    Per-execution conditions are an open snake_case map (temperature, voltage
    window, C-rate, ...); values may be scalars, strings, or {value, unit}
    quantities. The test IS the measurement activity, so each condition also
    emits as a typed hasMeasurementParameter node on the test node — the same
    shape quantity-level conditions take on their isOutputOf measurement node,
    so one query reads both rungs. The schema:PropertyValue copy stays as the
    standards-legible layer. voltage_reference is a datum, not a parameter: it
    emits as a PropertyValue whose valueReference carries the class-typed
    couple (never hasMetrologicalReference; that slot belongs to units on
    Quantity nodes, and a test activity is not a Quantity).
    """
    if not isinstance(conditions, Mapping) or not conditions:
        return {}
    from battinfo.transform.json_to_jsonld import (  # noqa: PLC0415
        _MEASUREMENT_PARAMETER_TERMS,
        _descriptor_quantity_node,
        _voltage_reference_node,
        schema_quantity_fields,
    )

    props: list[dict] = []
    params: list[dict] = []
    for name in sorted(conditions):
        value = conditions[name]
        if name == "voltage_reference":
            ref = _voltage_reference_node(value)
            if ref is not None:
                if ref.get("@type") == "schema:PropertyValue":
                    ref_pv: dict = {**ref, "schema:name": name}
                else:
                    ref_pv = {
                        "@type": "schema:PropertyValue",
                        "schema:name": name,
                        "schema:value": ref.get("skos:prefLabel"),
                        "schema:valueReference": ref,
                    }
                props.append(ref_pv)
                continue
        pv: dict = {"@type": "schema:PropertyValue", "schema:name": name}
        if isinstance(value, Mapping):
            pv.update(schema_quantity_fields(value))
        else:
            pv["schema:value"] = value
        props.append(pv)
        if isinstance(value, Mapping):
            quantity = dict(value)
        elif isinstance(value, str):
            quantity = {"value_text": value}
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            quantity = {"value": value}
        else:
            continue
        term = _MEASUREMENT_PARAMETER_TERMS.get(name)
        pnode = _descriptor_quantity_node(name, quantity, term=term and temperature_class(term, quantity.get("unit")))
        if pnode is not None:
            pnode["skos:prefLabel"] = name
            params.append(pnode)
    terms: dict = {}
    if props:
        terms["schema:additionalProperty"] = props
    if params:
        terms["hasMeasurementParameter"] = params[0] if len(params) == 1 else params
    return terms


def _schema_variable_measured(values: Any) -> list[dict]:
    """``variable_measured`` entries -> ``schema:PropertyValue`` nodes.

    Same shape the publication path emits, so a dataset described once reads the
    same whether it is fetched as a record or out of a deposit.
    """
    out: list[dict] = []
    if not isinstance(values, list):
        return out
    for value in values:
        if not isinstance(value, Mapping):
            continue
        name = value.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        node: dict = {"@type": "schema:PropertyValue", "schema:name": name}
        if isinstance(value.get("description"), str):
            node["schema:description"] = value["description"]
        if isinstance(value.get("unit_text"), str):
            node["schema:unitText"] = value["unit_text"]
        same_as = value.get("same_as") or value.get("sameAs")
        if isinstance(same_as, str):
            node["schema:sameAs"] = same_as
            node["schema:propertyID"] = same_as
        out.append(node)
    return out


def _schema_citations(values: Any) -> list:
    """``citations`` entries -> ``schema:CreativeWork`` nodes (or plain strings)."""
    out: list = []
    if not isinstance(values, list):
        return out
    for value in values:
        if isinstance(value, str) and value.strip():
            out.append(value)
            continue
        if not isinstance(value, Mapping):
            continue
        node: dict = {"@type": "schema:CreativeWork"}
        url = value.get("url")
        if isinstance(url, str):
            node["@id"] = url
            node["schema:url"] = url
        if isinstance(value.get("name"), str):
            node["schema:name"] = value["name"]
        if isinstance(value.get("kind"), str):
            node["schema:additionalType"] = value["kind"]
        if isinstance(value.get("doi"), str):
            node["bibo:doi"] = value["doi"]
        if isinstance(value.get("citation_key"), str):
            node["schema:identifier"] = value["citation_key"]
        if len(node) > 1:
            out.append(node)
    return out


def dataset_series_edges(series_id: object) -> dict:
    """The membership edges of a dataset that belongs to a series (collection).

    Twinned like the rest of the emitters: dcat:inSeries is the DCAT 3
    membership edge, schema:isPartOf is what dataset search engines read.
    Empty when the dataset names no series. Shared by every dataset emitter
    (record, resolver, publication package and deposit graph) so the edge
    cannot drift between them.
    """
    if not isinstance(series_id, str) or not series_id:
        return {}
    return {"dcat:inSeries": {"@id": series_id}, "schema:isPartOf": {"@id": series_id}}


def dataset_to_jsonld(record: dict) -> dict:
    """Transform a dataset record dict to JSON-LD.

    DCAT carries the catalog skeleton (title, access, subject, distributions);
    schema.org carries the discovery layer (description, keywords, measured
    variables, techniques, citations), because DCAT has no term for most of it
    and schema.org is what dataset search engines read. Where both vocabularies
    name a field, both are emitted — the same twinning the publication graph
    already does — so neither kind of consumer has to guess.
    """
    ds = record.get("dataset") or {}
    prov = record.get("provenance") or {}

    node: dict = {
        "@context": _CONTEXT_INLINE,
        "@type": "http://www.w3.org/ns/dcat#Dataset",
        "@id": ds.get("id", ""),
        "dcterms:title": ds.get("name"),
    }
    if is_dataset_series(ds.get("additional_type")):
        node["@type"] = [
            "http://www.w3.org/ns/dcat#Dataset",
            "http://www.w3.org/ns/dcat#DatasetSeries",
        ]
    node.update(dataset_series_edges(ds.get("series_id")))
    catalog = ds.get("included_in_data_catalog")
    if isinstance(catalog, str) and catalog:
        node["schema:includedInDataCatalog"] = {"@id": catalog} if "://" in catalog else catalog
    elif isinstance(catalog, Mapping) and isinstance(catalog.get("name"), str):
        catalog_node: dict = {"@type": "schema:DataCatalog", "schema:name": catalog["name"]}
        if isinstance(catalog.get("id"), str):
            catalog_node["@id"] = catalog["id"]
        if isinstance(catalog.get("url"), str):
            catalog_node["schema:url"] = catalog["url"]
        node["schema:includedInDataCatalog"] = catalog_node
    if ds.get("description"):
        node["dcterms:description"] = ds["description"]
        node["schema:description"] = ds["description"]
    if ds.get("license"):
        license_value = license_node(ds["license"])
        if license_value is not None:
            node["dcterms:license"] = license_value
    if ds.get("access_url"):
        node["dcat:accessURL"] = {"@id": ds["access_url"]}
    keywords = [k for k in (ds.get("keywords") or []) if isinstance(k, str) and k.strip()]
    if keywords:
        node["dcat:keyword"] = keywords
        node["schema:keywords"] = keywords
    for field, term in (
        ("created_at", "dcterms:created"),
        ("modified_at", "dcterms:modified"),
        ("published_at", "dcterms:issued"),
    ):
        literal = time_literal(ds.get(field) or None, what=f"{field} of dataset {ds.get('id')}")
        if literal:
            node[term] = literal
            if field == "published_at":
                node["schema:datePublished"] = jsonld_literal(literal)
    techniques = [t for t in (ds.get("measurement_techniques") or []) if isinstance(t, str) and t.strip()]
    if techniques:
        node["schema:measurementTechnique"] = techniques
    methods = [m for m in (ds.get("measurement_methods") or []) if isinstance(m, str) and m.strip()]
    if methods:
        node["schema:measurementMethod"] = methods
    variables = _schema_variable_measured(ds.get("variable_measured"))
    if variables:
        node["schema:variableMeasured"] = variables
    based_on = dataset_is_based_on(ds.get("is_based_on"))
    if based_on:
        node["schema:isBasedOn"] = based_on
    citations = _schema_citations(ds.get("citations"))
    if citations:
        node["schema:citation"] = citations
    creators = [agent for c in (ds.get("creators") or []) if (agent := _agent_to_jsonld(c))]
    if creators:
        node["dcterms:creator"] = creators
    publisher = _agent_to_jsonld(ds.get("publisher"))
    if publisher:
        node["dcterms:publisher"] = publisher
    funders = [agent for f in (ds.get("funders") or []) if (agent := _agent_to_jsonld(f))]
    if funders:
        node["schema:funder"] = funders
    same_as = [{"@id": iri} for iri in (ds.get("same_as") or []) if isinstance(iri, str) and iri]
    if same_as:
        node["schema:sameAs"] = same_as
    about = ds.get("about")
    if about:
        # Tolerate a single IRI string (wrap it) instead of iterating it
        # character-by-character into one bogus @id node per character.
        if isinstance(about, str):
            about = [about]
        subjects = [{"@id": iri} for iri in about if isinstance(iri, str) and iri]
        if subjects:
            node["dcterms:subject"] = subjects

    dists = ds.get("distributions") or []
    if dists:
        ld_dists = []
        for d in dists:
            dist: dict = {"@type": "dcat:Distribution"}
            if d.get("name"):
                dist["schema:name"] = d["name"]
            if d.get("description"):
                dist["schema:description"] = d["description"]
            if d.get("content_url"):
                dist["dcat:downloadURL"] = {"@id": d["content_url"]}
            # The archived copy of the same bytes, for a file kept inside a zip.
            if isinstance(d.get("archived_at"), str) and d["archived_at"]:
                dist["schema:archivedAt"] = {"@id": d["archived_at"]}
            if d.get("encoding_format"):
                dist["dcat:mediaType"] = registered_media_type(str(d["encoding_format"]))
            # File size: dcat:byteSize is an integer, schema:contentSize is text;
            # the record stores the string form, so only a digit string casts.
            size = str(d.get("content_size") or "")
            if size.isdigit():
                dist["dcat:byteSize"] = int(size)
                dist["schema:contentSize"] = size
            checksum = checksum_node(d.get("checksum"))
            if checksum is not None:
                dist["spdx:checksum"] = checksum
            ld_dists.append(dist)
        node["dcat:distribution"] = ld_dists

    # The dataset's own table schema (CSVW): main_entity carries the columns
    # of the tabular file — names, datatypes, units — so a consumer knows the
    # shape of the data without downloading it. Reuses the publication-graph
    # builders so both emitters produce one CSVW shape.
    main_entities = ds.get("main_entity") or []
    if isinstance(main_entities, Mapping):
        main_entities = [main_entities]
    if main_entities:
        from battinfo.publication import _schema_main_entity_node  # noqa: PLC0415

        me_nodes = [
            me
            for item in main_entities
            if isinstance(item, Mapping) and (me := _schema_main_entity_node(item)) is not None
        ]
        if me_nodes:
            node["schema:mainEntity"] = me_nodes[0] if len(me_nodes) == 1 else me_nodes

    if prov:
        node["dcterms:source"] = _provenance(prov)

    return {k: v for k, v in node.items() if v is not None and v != [] and v != {}}


def _provenance(prov: dict) -> dict:
    """Record ``provenance`` block -> the SAME standard-vocabulary (dcterms/PROV)
    node the shared canonical builder emits, so every emitter produces one
    provenance shape. ``source_file`` stays in the canonical JSON record only
    (no standard term; the publication path already omits it)."""
    from battinfo.transform.cell_spec_node import provenance_node  # noqa: PLC0415

    return provenance_node(prov) or {}


#: ``schema:propertyID`` naming the identifier that carries a record's handle.
HANDLE_PROPERTY_ID = "battinfo-handle"


def handle_identifier_node(handle: Any) -> dict | None:
    """A record ``handle`` as a ``schema:identifier`` PropertyValue, or ``None``.

    The handle rides the same term as the record's other identifiers, named by
    ``schema:propertyID`` the way a cell's batch id is, so no new vocabulary
    term is needed and a consumer that reads identifiers finds it with them.
    It is the bare handle: the registry workspace it is unique in is not part
    of the record.
    """
    if not isinstance(handle, str) or not handle.strip():
        return None
    return {
        "@type": "schema:PropertyValue",
        "schema:propertyID": HANDLE_PROPERTY_ID,
        "schema:value": handle,
    }


def add_handle_identifier(node: dict, handle: Any) -> dict:
    """Append the handle PropertyValue to ``node["schema:identifier"]`` in place.

    Keeps whatever identifiers the emitter already wrote (a uid string, a batch
    id PropertyValue, or a list of them) and adds the handle once.
    """
    entry = handle_identifier_node(handle)
    if entry is None:
        return node
    existing = node.get("schema:identifier")
    if existing is None:
        values: list = []
    elif isinstance(existing, list):
        values = list(existing)
    else:
        values = [existing]
    if any(isinstance(value, Mapping) and value.get("schema:propertyID") == HANDLE_PROPERTY_ID for value in values):
        return node
    values.append(entry)
    node["schema:identifier"] = values[0] if len(values) == 1 else values
    return node


def funding_to_jsonld(funding: Any) -> dict | None:
    """Convert a record ``funding`` block to a schema.org ``Grant`` node.

    Mirrors the ``funders`` → ``schema:funder`` pattern.  Returns ``None`` when
    there is nothing identifying to emit.  The ``program`` field is intentionally
    not exported — schema.org has no standard term for a funding programme, so it
    is kept only in the native record block (avoids inventing IRIs).
    """
    if not isinstance(funding, dict):
        return None
    out: dict = {"@type": "schema:Grant"}
    if funding.get("id"):
        out["@id"] = funding["id"]
    if funding.get("identifier"):
        out["schema:identifier"] = funding["identifier"]
    if funding.get("name"):
        out["schema:name"] = funding["name"]
    if funding.get("acronym"):
        out["schema:alternateName"] = funding["acronym"]
    funder = funding.get("funder")
    if isinstance(funder, dict) and funder.get("name"):
        out["schema:funder"] = {"@type": "schema:Organization", "schema:name": funder["name"]}
    # Nothing beyond the bare @type → not worth emitting.
    return out if len(out) > 1 else None


def contributor_to_jsonld(contributor: Any) -> list[dict] | None:
    """Convert a record ``contributor`` list to schema.org ``Person`` nodes.

    Each entry is a person who contributed the record to the platform
    (attribution). When an ORCID is present in ``same_as`` it becomes the node's
    ``@id`` (the canonical person identifier). Returns ``None`` when there is
    nothing to emit.
    """
    if not isinstance(contributor, list):
        return None
    out: list[dict] = []
    for person in contributor:
        if not isinstance(person, dict):
            continue
        node: dict = {"@type": "schema:Person"}
        if person.get("same_as"):
            node["@id"] = person["same_as"]
        name = person.get("name")
        if isinstance(name, str) and name.strip():
            node["schema:name"] = name
        # One affiliation, or a list of them.
        affs = person.get("affiliation")
        affs = [affs] if isinstance(affs, dict) else affs if isinstance(affs, list) else []
        orgs = [o for a in affs if isinstance(a, dict) if (o := _agent_to_jsonld({**a, "type": "Organization"}))]
        if orgs:
            node["schema:affiliation"] = orgs[0] if len(orgs) == 1 else orgs
        if len(node) > 1:  # more than the bare @type
            out.append(node)
    return out or None


def _agent_to_jsonld(agent: Any) -> dict | None:
    """A ``Person`` or ``Organization`` object as a schema.org node; its ``same_as``
    (ORCID, ROR, Wikidata) becomes the node's ``@id``."""
    if not isinstance(agent, dict) or not agent.get("name"):
        return None
    if agent.get("type") != "Organization":
        people = contributor_to_jsonld([agent])
        return people[0] if people else None
    from battinfo.transform.json_to_jsonld import organization_ref_node  # noqa: PLC0415

    return organization_ref_node(agent)


def _material_to_jsonld(record: dict) -> dict:
    """Transform a material-spec or material (instance) record to JSON-LD.

    Delegates to the domain-battery emitter (EMMO-typed node with
    properties-with-conditions) and returns the single node with its context.
    """
    from battinfo.transform.json_to_jsonld import to_jsonld

    doc = to_jsonld(record, target="domain-battery")
    graph = doc.get("@graph") or []
    node = dict(graph[0]) if graph else {}
    return {"@context": doc.get("@context"), **node}


def _parameter_set_to_jsonld(record: dict) -> dict:
    """Transform a parameter-set record (claim batch) to JSON-LD.

    Same delegation as materials: the domain-battery emitter builds the
    schema:Dataset claim node (scalar claims as EMMO-typed hasProperty
    quantities, curves/expressions under schema:variableMeasured, the target
    on schema:about). Unlike materials, the node carries the RECORDS context
    (inline dict, swapped for the hosted v1 URL in ``context="url"`` mode):
    parameter-set records are the payload the BPX "Metadata" seam embeds, so
    they must expand against the same versioned vocabulary every other
    published record uses — not the live EMMO context, which can drift.
    """
    from battinfo.transform.cell_spec_node import label_to_compact
    from battinfo.transform.json_to_jsonld import to_jsonld

    doc = to_jsonld(record, target="domain-battery")
    graph = doc.get("@graph") or []
    node = dict(graph[0]) if graph else {}
    context: dict = dict(_CONTEXT_INLINE)
    context.update(label_to_compact())
    return {"@context": context, **node}


# Same delegation for component spec/instance records (electrode, separator, …).
_component_to_jsonld = _material_to_jsonld


# Organization type enum values that ARE schema.org classes get stacked as a
# second @type; the rest (Manufacturer is a schema.org PROPERTY, not a class)
# stay data under schema:additionalType.
_ORGANIZATION_SCHEMA_TYPES = {
    "Corporation": "schema:Corporation",
    "ResearchOrganization": "schema:ResearchOrganization",
    "EducationalOrganization": "schema:EducationalOrganization",
    "GovernmentOrganization": "schema:GovernmentOrganization",
    "NGO": "schema:NGO",
}


def _organization_to_jsonld(record: dict) -> dict:
    """Transform an organization record to a schema:Organization node.

    Pure schema.org: organizations are the one record family whose whole
    vocabulary already exists there — no EMMO terms, no minted battinfo terms.
    Deprecated camelCase keys normalize before emission, so old records emit
    identically to canonical ones.
    """
    from battinfo.canonical_aliases import record_to_snake_aliases

    normalized = record_to_snake_aliases(record)
    org = normalized.get("organization") or {}
    prov = normalized.get("provenance") or {}

    org_type = org.get("type")
    schema_class = _ORGANIZATION_SCHEMA_TYPES.get(org_type or "")
    node: dict = {
        "@context": dict(_CONTEXT_INLINE),
        "@type": ["schema:Organization", schema_class] if schema_class else "schema:Organization",
    }
    if org.get("id"):
        node["@id"] = org["id"]
    if org.get("name"):
        node["schema:name"] = org["name"]
    if org.get("legal_name"):
        node["schema:legalName"] = org["legal_name"]
    alternate = org.get("alternate_name")
    if alternate:
        node["schema:alternateName"] = alternate if isinstance(alternate, list) else [alternate]
    if org_type and not schema_class and org_type != "Organization":
        node["schema:additionalType"] = org_type
    if org.get("url"):
        node["schema:url"] = org["url"]
    same_as = org.get("same_as")
    if same_as:
        iris = same_as if isinstance(same_as, list) else [same_as]
        refs = [{"@id": iri} for iri in iris if isinstance(iri, str) and iri]
        if refs:
            node["schema:sameAs"] = refs[0] if len(refs) == 1 else refs
    location = org.get("location")
    if isinstance(location, Mapping):
        address: dict = {"@type": "schema:PostalAddress"}
        for src, term in (
            ("address_country", "schema:addressCountry"),
            ("address_region", "schema:addressRegion"),
            ("address_locality", "schema:addressLocality"),
        ):
            if location.get(src):
                address[term] = location[src]
        if len(address) > 1:
            node["schema:address"] = address
    if org.get("founding_date"):
        node["schema:foundingDate"] = org["founding_date"]
    if org.get("dissolution_date"):
        node["schema:dissolutionDate"] = org["dissolution_date"]
    parent = org.get("parent_organization")
    if isinstance(parent, str) and parent:
        node["schema:parentOrganization"] = {"@id": parent}
    elif isinstance(parent, Mapping):
        parent_node: dict = {"@type": "schema:Organization"}
        if parent.get("id"):
            parent_node["@id"] = parent["id"]
        if parent.get("name"):
            parent_node["schema:name"] = parent["name"]
        if len(parent_node) > 1:
            node["schema:parentOrganization"] = parent_node
    if org.get("description"):
        node["schema:description"] = org["description"]
    if prov:
        node["dcterms:source"] = _provenance(prov)
    return node


def _property_value_nodes(property_map: Any) -> list[dict]:
    """A record ``property`` dict -> named schema:PropertyValue nodes.

    Equipment quantities (voltage range, max current, ...) are lab-hardware
    facts outside the battery domain vocabulary, so they emit as honest named
    PropertyValues rather than through the EMMO property map (which would
    warn on every key and mint battinfo: fallbacks). Every field a quantity
    holds is kept (:func:`~battinfo.transform.json_to_jsonld.schema_quantity_fields`):
    the value, else the typical value, else the text; the bounds as
    ``schema:minValue`` and ``schema:maxValue``; the unit, else the unit text.
    A quantity with none of value, typical value, bounds or text is left out
    with the warning ``semantic.quantity_not_emitted``.
    """
    from battinfo.transform.json_to_jsonld import schema_quantity_fields  # noqa: PLC0415

    out: list[dict] = []
    if not isinstance(property_map, Mapping):
        return out
    for name in sorted(property_map):
        quantity = property_map[name]
        if not isinstance(quantity, Mapping):
            continue
        fields = schema_quantity_fields(quantity)
        if not {"schema:value", "schema:minValue", "schema:maxValue"} & set(fields):
            warnings.warn(
                f"semantic.quantity_not_emitted: '{name}' has no value, typical_value, min_value, "
                "max_value or value_text that the JSON-LD export can carry, so it is left out.",
                stacklevel=3,
            )
            continue
        out.append({"@type": "schema:PropertyValue", "schema:name": name, **fields})
    return out


def _equipment_spec_to_jsonld(record: dict) -> dict:
    """Transform an equipment-spec record: the description pattern, for hardware.

    The spec node is the product description ([Description, schema:ProductModel,
    schema:CreativeWork], catalogue facts only); the described unit rides
    isDescriptionFor as <spec-IRI>#described, typed with the instrument class
    the deposit graph already derives (BatteryCycler / Potentiostat /
    MeasuringInstrument) plus schema:Product. Equipment quantities emit as
    named PropertyValues — lab hardware is outside the battery vocabulary, and
    battinfo never mints domain classes for it.
    """
    from battinfo._emmo_instruments import _instrument_emmo_type
    from battinfo.transform.json_to_jsonld import described_iri

    spec = record.get("equipment_spec") or {}
    prov = record.get("provenance") or {}

    node: dict = {
        "@context": dict(_CONTEXT_INLINE),
        "@type": ["Description", "schema:ProductModel", "schema:CreativeWork"],
    }
    if spec.get("id"):
        node["@id"] = spec["id"]
    if spec.get("name"):
        node["schema:name"] = spec["name"]
    if spec.get("model"):
        node["schema:model"] = spec["model"]
    for org_field, term in (("manufacturer", "schema:manufacturer"), ("supplier", "schema:provider")):
        org = spec.get(org_field)
        org_name = org.get("name") if isinstance(org, Mapping) else org
        if isinstance(org_name, str) and org_name:
            node[term] = {"@type": "schema:Organization", "schema:name": org_name}
    if spec.get("product_id"):
        node["schema:productID"] = spec["product_id"]

    class_seed = " ".join(str(v) for v in (spec.get("equipment_class"), spec.get("name"), spec.get("model")) if v)
    described: dict = {"@type": [_instrument_emmo_type(class_seed), "schema:Product"]}
    witness = described_iri(spec.get("id"))
    if witness:
        described["@id"] = witness
    if spec.get("name"):
        described["skos:prefLabel"] = spec["name"]
    extra_properties = _property_value_nodes(spec.get("property"))
    if spec.get("equipment_class"):
        extra_properties.insert(
            0,
            {
                "@type": "schema:PropertyValue",
                "schema:name": "equipment_class",
                "schema:value": spec["equipment_class"],
            },
        )
    if spec.get("channel_count") is not None:
        extra_properties.append(
            {
                "@type": "schema:PropertyValue",
                "schema:name": "channel_count",
                "schema:value": spec["channel_count"],
            }
        )
    chems = spec.get("supported_chemistries")
    if isinstance(chems, list) and chems:
        extra_properties.append(
            {
                "@type": "schema:PropertyValue",
                "schema:name": "supported_chemistries",
                "schema:value": list(chems),
            }
        )
    if extra_properties:
        described["schema:additionalProperty"] = extra_properties[0] if len(extra_properties) == 1 else extra_properties
    node["isDescriptionFor"] = described
    if spec.get("comment"):
        node["schema:description"] = spec["comment"]
    if prov:
        node["dcterms:source"] = _provenance(prov)
    return node


def _equipment_to_jsonld(record: dict) -> dict:
    """Transform an equipment (unit) record — the SAME node shape the deposit
    graph builds for hasTestEquipment targets, so both emitters agree."""
    from battinfo._emmo_instruments import _instrument_emmo_type

    body = record.get("equipment") or {}
    prov = record.get("provenance") or {}
    node: dict = {
        "@context": dict(_CONTEXT_INLINE),
        "@type": [_instrument_emmo_type(str(body.get("name") or "")), "prov:Entity"],
    }
    if body.get("id"):
        node["@id"] = body["id"]
    if body.get("name"):
        node["schema:name"] = body["name"]
    if body.get("serial_number"):
        node["schema:serialNumber"] = body["serial_number"]
    if body.get("location"):
        node["schema:location"] = body["location"]
    if body.get("equipment_spec_id"):
        node["hasDescription"] = {"@id": body["equipment_spec_id"]}
        node["dcterms:conformsTo"] = {"@id": body["equipment_spec_id"]}
        node["schema:isVariantOf"] = {"@id": body["equipment_spec_id"]}
    extra_properties = _property_value_nodes(body.get("property"))
    if body.get("status"):
        extra_properties.insert(
            0,
            {
                "@type": "schema:PropertyValue",
                "schema:name": "status",
                "schema:value": body["status"],
            },
        )
    if extra_properties:
        node["schema:additionalProperty"] = extra_properties[0] if len(extra_properties) == 1 else extra_properties
    if body.get("comment"):
        node["schema:description"] = body["comment"]
    if prov:
        node["dcterms:source"] = _provenance(prov)
    return node


def _channel_to_jsonld(record: dict) -> dict:
    """Transform a channel record — the deposit graph's channel node shape."""
    body = record.get("channel") or {}
    prov = record.get("provenance") or {}
    node: dict = {
        "@context": dict(_CONTEXT_INLINE),
        "@type": ["schema:Thing", "prov:Entity"],
    }
    if body.get("id"):
        node["@id"] = body["id"]
    label = body.get("label") or (f"CH{body['index']}" if isinstance(body.get("index"), int) else None)
    if label:
        node["schema:name"] = label
    if isinstance(body.get("index"), int):
        node["schema:position"] = body["index"]
    if body.get("equipment_id"):
        node["schema:isPartOf"] = {"@id": body["equipment_id"]}
    properties = _property_value_nodes(body.get("property"))
    if body.get("status"):
        properties.insert(
            0,
            {
                "@type": "schema:PropertyValue",
                "schema:name": "status",
                "schema:value": body["status"],
            },
        )
    if properties:
        node["schema:additionalProperty"] = properties[0] if len(properties) == 1 else properties
    if body.get("comment"):
        node["schema:description"] = body["comment"]
    if prov:
        node["dcterms:source"] = _provenance(prov)
    return node


# ── Public dispatcher ─────────────────────────────────────────────────────────

_TRANSFORMERS = {
    "cell-spec": cell_spec_to_jsonld,
    "cell_spec": cell_spec_to_jsonld,
    "cell-instance": cell_instance_to_jsonld,
    "cell_instance": cell_instance_to_jsonld,
    "test": test_to_jsonld,
    "test-protocol": test_protocol_to_jsonld,
    "test_protocol": test_protocol_to_jsonld,
    "test-spec": test_protocol_to_jsonld,
    "test_spec": test_protocol_to_jsonld,
    "dataset": dataset_to_jsonld,
    "material-spec": _material_to_jsonld,
    "material_spec": _material_to_jsonld,
    "material": _material_to_jsonld,
    "electrode-spec": _component_to_jsonld,
    "electrode_spec": _component_to_jsonld,
    "electrode": _component_to_jsonld,
    "separator-spec": _component_to_jsonld,
    "separator_spec": _component_to_jsonld,
    "separator": _component_to_jsonld,
    "current-collector-spec": _component_to_jsonld,
    "current_collector_spec": _component_to_jsonld,
    "current-collector": _component_to_jsonld,
    "current_collector": _component_to_jsonld,
    "electrolyte-spec": _component_to_jsonld,
    "electrolyte_spec": _component_to_jsonld,
    "electrolyte": _component_to_jsonld,
    "housing-spec": _component_to_jsonld,
    "housing_spec": _component_to_jsonld,
    "housing": _component_to_jsonld,
    "parameter-set": _parameter_set_to_jsonld,
    "parameter_set": _parameter_set_to_jsonld,
    "organization": _organization_to_jsonld,
    "equipment-spec": _equipment_spec_to_jsonld,
    "equipment_spec": _equipment_spec_to_jsonld,
    "equipment": _equipment_to_jsonld,
    "channel": _channel_to_jsonld,
}


def record_to_jsonld(record: dict, record_type: str, *, context: str = "url") -> dict:
    """Transform a BattINFO plain-JSON record to a JSON-LD document.

    Parameters
    ----------
    record:
        The plain-JSON record dict (as loaded from ``.battinfo/records/``).
    record_type:
        One of ``"cell-spec"``, ``"cell-instance"``, ``"test"``,
        ``"test-protocol"``, ``"dataset"``, ``"material-spec"``/``"material"``,
        or a component spec/instance type.
    context:
        ``"url"`` (default) references the hosted context (``_CONTEXT_URL``)
        with a one-line ``@context`` — the hosted document carries the full
        vocabulary, so the record a reader sees stays simple. Resolved offline
        by the bundled copy. ``"inline"`` embeds the full records ``@context``
        so the document is self-contained — use it for archival exports that
        must validate with no network (Zenodo packages inline). Both expand to
        the same graph. Records that emit a domain-battery (EMMO) context —
        materials and components — are unaffected by ``"url"``.

    Returns
    -------
    dict
        A JSON-LD document with ``@context``, ``@id``, ``@type``, and
        semantically typed properties using EMMO/schema.org IRIs.

    Raises
    ------
    ValueError
        For an unknown ``record_type``, or when the document would carry a
        bare ``@type`` that its own ``@context`` does not define as a class
        (``jsonld.type_term_unknown``), for every record type.

    Example::

        import json
        from battinfo.jsonld import record_to_jsonld

        raw = json.loads(Path("cell-spec-xyz.json").read_text())
        ld  = record_to_jsonld(raw, "cell-spec")
        print(json.dumps(ld, indent=2))
    """
    key = record_type.lower().replace(" ", "-")
    fn = _TRANSFORMERS.get(key)
    if fn is None:
        raise ValueError(
            f"Unknown record_type {record_type!r}. Supported: {sorted({k.replace('_', '-') for k in _TRANSFORMERS})}."
        )
    node = fn(record)
    # Handle (display slug, unique within a registry workspace) → one more
    # schema:identifier PropertyValue, for EVERY record kind. Like funding and
    # license below it is record-level metadata, so it is added here rather
    # than in each per-type builder.
    entity_kind = kind_for_doc(record)
    body = record.get(entity_kind.record_key) if entity_kind is not None else None
    if isinstance(body, Mapping):
        add_handle_identifier(node, body.get("handle"))
    # Funding (workspace grant) → schema:funding/Grant, for EVERY record kind.
    # Material and component nodes carry a domain-battery context rather than the
    # records context, but that context declares the same `schema:` and
    # `dcterms:` prefixes, so the attribution ws.save stamps onto them survives
    # into their linked data too — a record whose attribution is stamped but
    # never emitted is attribution nobody can read.
    grant = funding_to_jsonld(record.get("funding"))
    if grant is not None:
        node["schema:funding"] = grant
    people = contributor_to_jsonld(record.get("contributor"))
    if people is not None:
        node["schema:contributor"] = people
    # Record-level license (FAIR R1.1) → dcterms:license, the same convention
    # the dataset emitter uses. Cell specs/instances/tests carry it at the
    # record top level (stamped from the workspace default); datasets carry it
    # on the dataset body and emit it from dataset_to_jsonld, so this only
    # reaches the non-dataset record kinds.
    if record.get("license") and "dcterms:license" not in node:
        license_value = license_node(record["license"])
        if license_value is not None:
            node["dcterms:license"] = license_value
    if context == "url" and isinstance(node.get("@context"), dict):
        # Swap the inline records context for the hosted reference. Only the
        # records-context nodes (a dict @context) are affected; material/component
        # nodes carry a domain-battery context and are left as-is.
        ctx_value = _url_context_with_overrides(node["@context"], node)
        node = {"@context": ctx_value, **{k: v for k, v in node.items() if k != "@context"}}
    # Every record kind: a bare @type must be a class the document's own
    # context defines (the bundled v1 plus any local patch in "url" mode, the
    # inline context in "inline" mode, the EMMO context of a material or
    # component). Any other token would expand relative to wherever the file
    # is read, so the document is refused here rather than published.
    from battinfo.validate.jsonld import type_term_issues  # noqa: PLC0415

    issues = type_term_issues(node)
    if issues:
        raise ValueError(f"json-ld validation failed: {'; '.join(issue.render() for issue in issues)}")
    return node


def _url_context_with_overrides(doc_context: dict, node: Mapping) -> str | list:
    """The hosted context URL, plus a local patch for any term this DOCUMENT
    uses whose per-document mapping disagrees with the published v1 context.

    v1 is append-only, so when upstream renames a class during a deprecation
    window the published term cannot be repointed until a v2 context (before
    0.8.0, PrismaticBattery's deprecated hyphen-named IRI was the case in
    point; v1 was corrected in place for it). The document then carries
    the correction the way JSON-LD intends — a local ``@context`` entry that
    wins over the referenced one — so BOTH emission modes expand to the same
    graph and emit the current (non-deprecated) class. Only terms the
    document actually uses ride the patch; with no disagreements (the common
    case) the plain URL string is returned unchanged.
    """
    used = _bare_terms_used(node)
    overrides = {
        term: value
        for term, value in doc_context.items()
        if term in used and not _same_term_semantics(value, _CONTEXT_INLINE.get(term))
    }
    if not overrides:
        return _CONTEXT_URL
    return [_CONTEXT_URL, overrides]


def _bare_terms_used(node: Any) -> set[str]:
    """Every bare (unprefixed) key and @type token a document uses."""
    out: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, Mapping):
            for key, val in value.items():
                if key == "@context":
                    continue
                if not key.startswith("@") and ":" not in key:
                    out.add(key)
                if key == "@type":
                    for token in val if isinstance(val, list) else [val]:
                        if isinstance(token, str) and ":" not in token:
                            out.add(token)
                else:
                    walk(val)

    walk(node)
    return out


@lru_cache(maxsize=1)
def _context_prefixes() -> dict:
    return {
        term: value for term, value in _CONTEXT_INLINE.items() if isinstance(value, str) and value.endswith(("#", "/"))
    }


def _term_semantics(value: Any) -> tuple:
    """(expanded IRI, @type, @container) — what a term contributes to the
    graph, independent of compact-vs-absolute spelling."""
    if isinstance(value, Mapping):
        iri, kind, container = value.get("@id"), value.get("@type"), value.get("@container")
    else:
        iri, kind, container = value, None, None
    if isinstance(iri, str) and "://" not in iri and ":" in iri:
        prefix, _, local = iri.partition(":")
        base = _context_prefixes().get(prefix)
        if isinstance(base, str):
            iri = base + local
    return (iri, kind, container)


def _same_term_semantics(a: Any, b: Any) -> bool:
    if b is None:
        return False
    return _term_semantics(a) == _term_semantics(b)
