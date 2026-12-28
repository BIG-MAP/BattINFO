"""Bridge between embedded material holders and standalone material-spec records.

A cell-spec embeds materials inline (``positive_electrode.coating.component``,
``electrolyte.salt`` / ``solvent_mixture`` / ``additive``, ``separator``). The
standalone ``material-spec`` record type is the reusable, IRI-addressable form.
These helpers convert between the two so a material can be authored once and
referenced from many cells (dedup), without rewiring the cell-spec fleet.
"""

from __future__ import annotations

import json
import sys
import warnings
from functools import lru_cache
from importlib import resources
from pathlib import Path
from types import FrameType
from typing import Any, Mapping

from battinfo.entities import stable_uid
from battinfo.namespace import DEFAULT_RECORD_BASE

# ── Level 1: MaterialKind vocabulary ────────────────────────────────────────────
#
# Kinds are a shipped, versioned, curated vocabulary (governed by PR), NOT a
# user-authored record type — the genome's cross-dataset promise requires every
# publisher to converge on ONE identifier for "graphite". A material-spec's
# required ``kind`` resolves through here (aliases included); an unresolvable kind
# is a save-time error listing the valid keys, the same UX as any controlled field.


def _load_material_kinds_file() -> dict[str, Any]:
    packaged_path = resources.files("battinfo").joinpath("data", "vocab", "material_kinds.json")
    if packaged_path.is_file():
        with packaged_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    repo_root = Path(__file__).resolve().parents[2]
    asset_path = repo_root.joinpath("src", "battinfo", "data", "vocab", "material_kinds.json")
    if asset_path.is_file():
        with asset_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    return {"version": "0", "roles": [], "kinds": {}}


@lru_cache(maxsize=1)
def _material_kinds_data() -> dict[str, Any]:
    return _load_material_kinds_file()


@lru_cache(maxsize=1)
def _material_kind_name_index() -> dict[str, str]:
    """Map every lowercased key/label/alias to its canonical kind key.

    This is the index a spec's name or product is read through when it has no
    kind. It holds no synonym, so adding one never gives a spec without a kind
    a kind, and with it a new IRI.
    """
    index: dict[str, str] = {}
    kinds = _material_kinds_data().get("kinds", {})
    for key, entry in kinds.items():
        index[key.lower()] = key
        label = entry.get("label")
        if isinstance(label, str) and label.strip():
            index.setdefault(label.strip().lower(), key)
        for alias in entry.get("aliases", []) or []:
            if isinstance(alias, str) and alias.strip():
                index.setdefault(alias.strip().lower(), key)
    return index


@lru_cache(maxsize=1)
def _material_kind_alias_index() -> dict[str, str]:
    """The name index plus each kind's ``synonyms``: the index an explicit kind is read through."""
    index = dict(_material_kind_name_index())
    for key, entry in _material_kinds_data().get("kinds", {}).items():
        for synonym in entry.get("synonyms", []) or []:
            if isinstance(synonym, str) and synonym.strip():
                index.setdefault(synonym.strip().lower(), key)
    return index


@lru_cache(maxsize=1)
def _material_kind_older_spellings() -> dict[str, tuple[str, str]]:
    """Map each lowercased older spelling to (its kind key, why it is not written any more)."""
    out: dict[str, tuple[str, str]] = {}
    for key, entry in _material_kinds_data().get("kinds", {}).items():
        for spelling, why in (entry.get("older_spellings") or {}).items():
            if isinstance(spelling, str) and spelling.strip():
                out[spelling.strip().lower()] = (key, str(why))
    return out


def material_kind_older_spelling(value: Any) -> tuple[str, str] | None:
    """``(kind key, reason)`` when *value* is an older spelling of a kind, else ``None``.

    An older spelling still resolves to its kind, so the records and IRIs earlier
    releases made with it stay as they are; authoring and validation warn.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    return _material_kind_older_spellings().get(value.strip().lower())


def _caller_stacklevel() -> int:
    """The ``stacklevel`` that points a warning at the first frame outside battinfo."""
    package = Path(__file__).resolve().parent
    frame: FrameType | None = sys._getframe(1)
    level = 1
    while frame is not None:
        try:
            Path(frame.f_code.co_filename).resolve().relative_to(package)
        except (OSError, ValueError):
            break
        frame = frame.f_back
        level += 1
    return level


def warn_material_kind_older_spelling(value: Any, *, source: str = "kind") -> None:
    """Warn when *value*, the spelling that decided a kind, is an older spelling.

    ``source`` names where the spelling came from: ``"kind"`` for an explicit
    kind, else the field of a spec without a kind that it was read from
    (``"name"``, ``"product"``). The warning points at the caller's code.
    """
    hit = material_kind_older_spelling(value)
    if hit is None:
        return
    key, why = hit
    if source == "kind":
        lead = f"Material kind {value!r} is read as '{key}', as earlier releases read it."
    else:
        lead = (
            f"This spec has no kind, and its {source} {value!r} is read as kind '{key}', as earlier "
            f"releases read it. Set its kind to '{key}' if that is the material; the IRI stays the same."
        )
    warnings.warn(f"{lead} {why}", UserWarning, stacklevel=_caller_stacklevel())


def material_kinds() -> dict[str, Any]:
    """Return the curated MaterialKind vocabulary (Level 1), as a deep copy.

    Shape: ``{"version", "roles": [...], "kinds": {"<key>": {"label",
    "roles": [...], "formula"?, "chemsub"?, "emmo"?, "aliases": [...],
    "synonyms"?: [...], "older_spellings"?: {spelling: reason},
    "reference_properties"?}}}``. Synonyms resolve an explicit kind only;
    older spellings are aliases that warn. ``chemsub`` is the material's canonical
    semantic identity — its chemical-substance domain-ontology class IRI.
    """
    import copy

    return copy.deepcopy(_material_kinds_data())


def material_kind_keys() -> list[str]:
    """Sorted list of canonical MaterialKind keys (the valid ``kind`` values)."""
    return sorted(_material_kinds_data().get("kinds", {}))


def resolve_material_kind(value: Any) -> str | None:
    """Resolve a kind key / label / alias / synonym to its canonical key, or ``None``.

    Case-insensitive; tolerant of the aliases in the vocabulary ("NMC 811",
    "LiNi0.8Mn0.1Co0.1O2", "Si/Gr") and of the synonyms ("NCM523"). Returns
    ``None`` for an unknown value so callers can raise a helpful save-time error.
    Use it for a value given as a kind; a spec's name or product goes through
    :func:`resolve_material_kind_from_name`.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    return _material_kind_alias_index().get(value.strip().lower())


def resolve_material_kind_from_name(value: Any) -> str | None:
    """Resolve a material's name or product to a kind key, or ``None``.

    Like :func:`resolve_material_kind` without the synonyms. A spec with no kind
    takes its kind from its name, and the kind enters its IRI, so a synonym added
    to the vocabulary must not change which names resolve.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    return _material_kind_name_index().get(value.strip().lower())


def material_kind(value: Any) -> dict[str, Any] | None:
    """Return the vocabulary entry for a kind key/alias (with its canonical key), or ``None``."""
    key = resolve_material_kind(value)
    if key is None:
        return None
    entry = dict(_material_kinds_data()["kinds"][key])
    entry["key"] = key
    return entry


# ── External identity anchors ──────────────────────────────────────────────────
#
# A kind's ``chemsub`` class is its EMMO identity; these are the identifiers the
# rest of materials science already uses for the same substance. Resolving them to
# dereferenceable IRIs lets a consumer join a BattINFO material to Wikidata,
# PubChem or the Materials Project without a lookup table.
#
# ``inchikey`` and ``cas_rn`` are carried as literals only: neither has a canonical,
# freely-dereferenceable IRI form, so neither is emitted as ``skos:exactMatch``.
# InChIKeys are also NOT guessed — molecular-species curation is a later pass.
EXTERNAL_ID_IRI_TEMPLATES: dict[str, str] = {
    "wikidata_qid": "http://www.wikidata.org/entity/{}",
    "pubchem_cid": "https://pubchem.ncbi.nlm.nih.gov/compound/{}",
    "mp_id": "https://next-gen.materialsproject.org/materials/{}",
}
EXTERNAL_ID_FIELDS: tuple[str, ...] = ("wikidata_qid", "inchikey", "pubchem_cid", "mp_id", "cas_rn")


def material_kind_exact_match_iris(entry: Mapping[str, Any] | None) -> list[str]:
    """Dereferenceable IRIs for a kind entry's external identity anchors.

    Ordered by :data:`EXTERNAL_ID_IRI_TEMPLATES` so emission is deterministic.
    Absent anchors yield nothing — an anchor is only ever present when verified.
    """
    if not isinstance(entry, Mapping):
        return []
    iris: list[str] = []
    for field, template in EXTERNAL_ID_IRI_TEMPLATES.items():
        value = entry.get(field)
        if isinstance(value, str) and value.strip():
            iris.append(template.format(value.strip()))
    return iris


# Cell-cell-specific composition fractions are not intrinsic material properties,
# so they are dropped when lifting an embedded holder to a standalone spec.
_CELL_LOCAL_PROPERTY_KEYS = {"mass_fraction", "volume_fraction", "weight_fraction"}


def _component_dict(component: Any) -> dict[str, Any]:
    if hasattr(component, "model_dump"):
        return {k: v for k, v in component.model_dump().items() if v is not None}
    if isinstance(component, Mapping):
        return dict(component)
    raise TypeError("component must be a MaterialComponent or mapping")


def _as_material_list(value: Any) -> list:
    """Normalise a material group to a list, tolerating a single embedded mapping.

    Authoring a one-material group as a bare dict (``component={"active_material":
    {"name": "LFP"}}``) instead of a list previously iterated the dict's *keys*,
    silently dropping the material. Wrap a lone mapping into a one-element list.
    """
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, list):
        return value
    return []


def _intrinsic_property(prop: Any) -> dict[str, Any]:
    # Tolerate a single-element list wrapping the property mapping rather than
    # silently dropping it.
    if isinstance(prop, list) and len(prop) == 1 and isinstance(prop[0], Mapping):
        prop = prop[0]
    if not isinstance(prop, Mapping):
        return {}
    return {k: v for k, v in prop.items() if k not in _CELL_LOCAL_PROPERTY_KEYS}


def material_spec_from_component(
    component: Any,
    *,
    material_class: str | None = None,
    uid_seed: str | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Lift an embedded material holder to a standalone material-spec record, its IRI minted under *base*.

    The IRI is minted through the material-spec seed (manufacturer, product,
    grade, kind), the same IRI ``create_material_spec`` and
    ``ws.add("material_spec", ...)`` give the same fields, so the same
    material lifts to the same spec across cells, while one material name from
    two suppliers lifts to two specs. The kind is resolved from the name or
    product id, as the builder resolves it. *uid_seed*, when given, mints the
    IRI from that seed instead. Cell-local composition fractions are dropped;
    intrinsic properties are kept.
    """
    from battinfo.api import create_material_spec

    holder = _component_dict(component)
    name = holder.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("component must have a non-empty name")

    fields: dict[str, Any] = {
        "name": name,
        "property": _intrinsic_property(holder.get("property")),
    }
    if uid_seed:
        fields["uid"] = stable_uid(uid_seed)
    if holder.get("molecular_formula"):
        fields["formula"] = holder["molecular_formula"]
    for key in ("manufacturer", "supplier", "product_id"):
        if holder.get(key):
            fields[key] = holder[key]
    if material_class:
        fields["material_class"] = material_class
    return create_material_spec(validate=False, base=base, **fields)


def link_component_to_spec(component: Any, material_spec_id: str) -> dict[str, Any]:
    """Return a copy of an embedded holder that references a standalone spec by IRI."""
    holder = _component_dict(component)
    holder["material_spec_id"] = material_spec_id
    return holder


def _iter_embedded_materials(cell_spec_record: Mapping[str, Any]):
    """Yield (holder_dict, material_class) for every embedded material.

    No polarity is derived or stamped: polarity is an electrode property, never
    a material's. The holder position says which electrode used the material;
    the material record does not repeat it."""
    data = cell_spec_record
    # Electrode coatings: active_material / binder / additive
    group_class = {
        "active_material": "active_material",
        "binder": "binder",
        "additive": "conductive_additive",
    }
    for electrode_key in (
        "positive_electrode",
        "negative_electrode",
        "working_electrode",
        "counter_electrode",
    ):
        electrode = data.get(electrode_key)
        if not isinstance(electrode, Mapping):
            continue
        coating = electrode.get("coating")
        component = coating.get("component") if isinstance(coating, Mapping) else None
        if isinstance(component, Mapping):
            for group, mclass in group_class.items():
                for item in _as_material_list(component.get(group)):
                    if isinstance(item, Mapping) and item.get("name"):
                        yield item, mclass
        collector = electrode.get("current_collector")
        if isinstance(collector, Mapping) and collector.get("name"):
            yield collector, "current_collector"

    electrolyte = data.get("electrolyte")
    if isinstance(electrolyte, Mapping):
        for salt in _as_material_list(electrolyte.get("salt")):
            if isinstance(salt, Mapping) and salt.get("name"):
                yield salt, "electrolyte_salt"
        solvent_mixture = electrolyte.get("solvent_mixture")
        if isinstance(solvent_mixture, Mapping):
            for item in _as_material_list(solvent_mixture.get("component")):
                if isinstance(item, Mapping) and item.get("name"):
                    yield item, "electrolyte_solvent"
        for item in _as_material_list(electrolyte.get("additive")):
            if isinstance(item, Mapping) and item.get("name"):
                yield item, "electrolyte_additive"

    separator = data.get("separator")
    if isinstance(separator, Mapping) and isinstance(separator.get("material"), str):
        yield {"name": separator["material"]}, "separator_material"


def extract_material_specs(
    cell_spec_record: Mapping[str, Any], *, base: str = DEFAULT_RECORD_BASE
) -> list[dict[str, Any]]:
    """Extract de-duplicated standalone material-spec records from a cell-spec record, minted under *base*.

    Walks electrode coatings, the electrolyte, and the separator, lifting each
    embedded material to a material-spec (:func:`material_spec_from_component`).
    Materials are de-duplicated by the IRI they mint: "Graphite" and "graphite"
    from one manufacturer, or a material shared across electrodes, yield one
    spec, while Graphite from two suppliers yields two.
    """
    seen: dict[str, dict[str, Any]] = {}
    seen_identity: dict[str, tuple[Any, dict[str, Any]]] = {}
    for holder, mclass in _iter_embedded_materials(cell_spec_record):
        spec = material_spec_from_component(holder, material_class=mclass, base=base)
        key = spec["material_spec"]["id"]
        identity = (holder.get("molecular_formula"), _intrinsic_property(holder.get("property")))
        if key in seen:
            # One IRI is one spec, but two holders that mint it yet differ in
            # formula / intrinsic properties may be distinct materials: surface
            # that rather than silently dropping one's data.
            if identity != seen_identity[key]:
                warnings.warn(
                    f"extract_material_specs: multiple materials named {holder['name']!r} differ in "
                    f"formula/intrinsic properties; keeping the first and dropping the rest. "
                    f"Give them distinct names, or a manufacturer and product id, to retain both.",
                    stacklevel=2,
                )
            continue
        seen[key] = spec
        seen_identity[key] = identity
    return list(seen.values())
