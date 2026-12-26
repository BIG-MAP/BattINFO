"""Parameter sets: one source's parameter claims, in two flavours.

A ``parameter-set`` record carries simulation-parameter *claims* (scalar
quantities, tabulated curves, or expression strings). A **claim batch** makes
its claims about exactly one target:

- ``material_kind`` — a generic chemistry from the curated material_kinds
  vocabulary ("graphite", "nmc811"): where literature claims collate;
- ``material_spec_id`` — a specific vendor product/grade;
- ``cell_spec_id`` — a cell spec, for cell-level fitted sets and for the
  electrode/separator/electrolyte build parameters of that design.

Its uid is minted deterministically from (target, scope, name), so
re-importing the same source is idempotent, never a duplicate.

A **parameter file** is one published parameter file (a BPX file): every value
it holds, grouped into ``parts`` (cell, materials, electrodes, separator,
electrolyte, state), on one record linked to the cell it describes
(``cell_spec_id``, ``cell_instance_id``) or marked ``virtual_cell``. Its uid
derives from ``parameters_sha256``, the digest of the file's RFC 8785
canonical form (IDENTIFIER_POLICY 6.3), and it carries the file itself under
``distributions``.

Either way the record-level provenance block carries the source citation and
each claim carries its own provenance class. Both flavours are datasets and
mint under ``https://w3id.org/battinfo/dataset/`` (IDENTIFIER_POLICY 6.3);
either may name the record it replaces in ``supersedes``.

Import the public surface from ``battinfo.api``, not from this module.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlparse

from battinfo._jsonio import read_record_json as _load_json
from battinfo._util import _as_path, _citation_url_value
from battinfo.api._records import _assert_id_matches_uid, save_record
from battinfo.api._shared import (
    CELL_IRI_RE,
    CELL_SPEC_REF_IRI_RE,
    DATASET_IRI_RE,
    DEFAULT_REGISTRATION_SOURCE_ROOT,
    DUPLICATE_POLICY_ERROR,
    MATERIAL_SPEC_REF_IRI_RE,
    REGISTER_MODE_CREATE_ONLY,
    SPEC_IRI_RE,
    PathLike,
    _iri_tail,
    _normalized_dashed_uid,
    _paginate,
    _query_record_files,
    _resolved_retrieved_at,
    _str_eq,
    _validate_canonical_record,
    _with_held_iri,
    _without_minted_identity,
)
from battinfo.bundle import SCHEMA_VERSION, stamp_provenance
from battinfo.canonical_aliases import record_to_snake_aliases
from battinfo.entities import legacy_stable_uid, seed_iri, seed_text, stable_uid
from battinfo.namespace import DEFAULT_RECORD_BASE, base_prefix, parse_record_iri, record_iri, record_iri_forms
from battinfo.validate.core import DEFAULT_POLICY, ValidationPolicy

_PARAMETER_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PROVENANCE_CLASSES = ("measured", "fitted", "literature", "assumed", "derived")
_SCOPES = ("material", "electrode", "separator", "electrolyte", "cell")
_TARGET_FIELDS = ("material_kind", "material_spec_id", "cell_spec_id")
# Every parameter set, of either flavour, is a dataset (IDENTIFIER_POLICY 6.3).
# Records minted before 2026-10-11 live under spec/; a replacement names one in
# supersedes, so that field takes either namespace.
_PARAMETER_SET_SEGMENT = "dataset"


def _based_on_list(value: Any, where: str) -> list[str] | None:
    """``is_based_on`` as the list of URIs the schema takes, or ``None`` when it names none.

    A bare string is one URI, never a sequence of characters, as the record
    models treat a string given to a list field (``bundle._StrList``). Each
    entry must be an absolute URI, a record IRI or an outside one such as a
    DOI URL. A URI given twice is kept once, in its first place.
    """
    if value is None:
        return None
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, (list, tuple)):
        raise TypeError(f"{where} is a URI or a list of URIs, not {type(value).__name__}.")
    uris: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{where} takes URIs (non-empty strings); got {item!r}.")
        uri = item.strip()
        parsed = urlparse(uri)
        if not parsed.scheme or not (parsed.netloc or parsed.path):
            raise ValueError(f"{where} takes absolute URIs, such as a record IRI or https://doi.org/...; got {item!r}.")
        if uri not in uris:
            uris.append(uri)
    return uris or None


def _checked_claim(
    claim: Any, index: int, default_provenance_class: str | None, where: str = "claims"
) -> dict[str, Any]:
    """Validate one claim dict beyond what JSON Schema can express."""
    if not isinstance(claim, Mapping):
        raise ValueError(f"{where}[{index}] must be a mapping, got {type(claim).__name__}.")
    out = dict(claim)
    if "is_based_on" in out:
        based_on = _based_on_list(out["is_based_on"], f"{where}[{index}].is_based_on")
        if based_on is None:
            del out["is_based_on"]
        else:
            out["is_based_on"] = based_on
    parameter = out.get("parameter")
    if not isinstance(parameter, str) or not _PARAMETER_KEY_RE.fullmatch(parameter):
        raise ValueError(
            f"{where}[{index}].parameter must be a snake_case key (got {parameter!r}). "
            "Known keys: battinfo.parameters.parameter_keys(); unknown keys are "
            "allowed but never count toward model-tier completeness."
        )
    value_fields = [f for f in ("quantity", "curve", "expression") if out.get(f) is not None]
    if len(value_fields) != 1:
        raise ValueError(
            f"{where}[{index}] ({parameter}) must carry exactly one of quantity, "
            f"curve, expression (got {value_fields or 'none'})."
        )
    curve = out.get("curve")
    if curve is not None:
        if not isinstance(curve, Mapping):
            raise ValueError(f"{where}[{index}].curve must be a mapping.")
        xs, ys = curve.get("x"), curve.get("y")
        if not isinstance(xs, list) or not isinstance(ys, list) or len(xs) != len(ys):
            raise ValueError(f"{where}[{index}].curve ({parameter}): x and y must be lists of equal length.")
        if len(xs) < 2:
            raise ValueError(f"{where}[{index}].curve ({parameter}): need at least 2 points.")
        for name, values in (("x", xs), ("y", ys)):
            for v in values:
                if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
                    raise ValueError(
                        f"{where}[{index}].curve ({parameter}): {name} contains a "
                        f"non-finite or non-numeric value ({v!r})."
                    )
    provenance_class = out.get("provenance_class")
    if provenance_class is None and default_provenance_class is not None:
        provenance_class = default_provenance_class
        out["provenance_class"] = provenance_class
    if provenance_class is not None and provenance_class not in _PROVENANCE_CLASSES:
        raise ValueError(
            f"{where}[{index}].provenance_class must be one of "
            f"{', '.join(_PROVENANCE_CLASSES)}; got {provenance_class!r}."
        )
    return out


def _resolved_target(
    material_kind: str | None,
    material_spec_id: str | None,
    cell_spec_id: str | None,
) -> tuple[str, str]:
    """Validate the exactly-one-target rule; return (field, value)."""
    given = [
        (field, value)
        for field, value in (
            ("material_kind", material_kind),
            ("material_spec_id", material_spec_id),
            ("cell_spec_id", cell_spec_id),
        )
        if value is not None
    ]
    if len(given) != 1:
        raise ValueError(
            "a parameter set targets exactly one of material_kind, "
            f"material_spec_id, cell_spec_id (got {[f for f, _ in given] or 'none'})."
        )
    field, value = given[0]
    if field == "material_kind":
        from battinfo.materials import (  # noqa: PLC0415
            material_kind_keys,
            resolve_material_kind,
            warn_material_kind_older_spelling,
        )

        resolved = resolve_material_kind(value)
        if resolved is None:
            raise ValueError(f"unknown material kind {value!r}. Valid kinds: {', '.join(material_kind_keys())}.")
        warn_material_kind_older_spelling(value)
        return field, resolved
    if field == "material_spec_id":
        if not MATERIAL_SPEC_REF_IRI_RE.fullmatch(str(value)):
            raise ValueError(
                f"material_spec_id must be a canonical material-spec IRI ({record_iri_forms('spec', things=True)})."
            )
        return field, str(value)
    if not CELL_SPEC_REF_IRI_RE.fullmatch(str(value)):
        raise ValueError(f"cell_spec_id must match {record_iri_forms('spec', things=True)}.")
    return field, str(value)


_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_FILE_LINK_FIELDS = ("cell_spec_id", "cell_instance_id", "virtual_cell")
_PART_FIELDS = frozenset({"part", "phase", "material_kind", "material_spec_id", "claims"})


# The first part of each flavour's uid seed (IDENTIFIER_POLICY 6.3). Parameter
# sets minted under spec/ before 2026-10-11 used the legacy seeds. Nothing mints
# from those any more, but they give back the uid such a record had, which a
# dataset/ record must never take (section 10).
_CLAIM_BATCH_SEED = "parameter-claims"
_PARAMETER_FILE_SEED = "parameter-file"
_LEGACY_CLAIM_BATCH_SEED = "parameter-set"
_LEGACY_PARAMETER_FILE_SEED = "parameter-set-file"


def parameter_file_uid(parameters_sha256: str) -> str:
    """The uid of a parameter file's record (IDENTIFIER_POLICY 6.3).

    ``stable_uid("parameter-file:<parameters_sha256>")``, under
    ``dataset/``: the IRI names the file's parameters, so anyone holding the
    file can check it against the IRI.
    """
    return stable_uid(f"{_PARAMETER_FILE_SEED}:{parameters_sha256}")


def _legacy_parameter_file_uid(parameters_sha256: str) -> str:
    """The uid a parameter file minted under spec/ before 2026-10-11 has."""
    return legacy_stable_uid(f"{_LEGACY_PARAMETER_FILE_SEED}:{parameters_sha256}")


def claim_batch_uid(target: str, scope: str, name: str, electrode_polarity: str | None = None) -> str:
    """The uid of a claim batch's record (IDENTIFIER_POLICY 6.3).

    ``stable_uid("parameter-claims:<target>:<scope>[:<electrode_polarity>]:<name>")``,
    under ``dataset/``, the name normalised (``entities.seed_text``) and
    lowercased, so the same source's claims about the same target re-import
    onto the same IRI. The builder and a save of a record that has no id both
    mint through here.
    """
    return _seeded_claim_batch_uid(_CLAIM_BATCH_SEED, target, scope, name, electrode_polarity)


def _seeded_claim_batch_uid(seed: str, target: str, scope: str, name: str, electrode_polarity: str | None) -> str:
    # The target's IRI enters in the old form (entities.seed_iri), so the uid
    # does not depend on the base the target was minted under.
    parts = [seed, seed_iri(target), scope]
    if electrode_polarity:
        parts.append(electrode_polarity)
    if seed == _LEGACY_CLAIM_BATCH_SEED:
        # The uid a claim batch had under spec/, exactly as it was minted then.
        parts.append(name.strip().lower())
        return legacy_stable_uid(":".join(parts))
    parts.append(seed_text(name).lower())
    return stable_uid(":".join(parts))


def _default_scope(target_field: str) -> str:
    """The scope a claim batch gets when it states none: its target's side."""
    return "material" if target_field in ("material_kind", "material_spec_id") else "cell"


def parameter_set_uid(body: Mapping[str, Any]) -> str | None:
    """The uid the current seeds give a parameter-set body, of either flavour.

    A parameter file's comes from its ``parameters_sha256``, a claim batch's
    from its target, scope, electrode polarity and name, read from the
    canonical fields exactly as the builder reads its arguments, so a
    record saved without an id lands on the IRI the builder gives it.
    ``None`` when the body lacks what its flavour's seed needs.
    """
    return _seeded_parameter_set_uid(body, legacy=False)


def legacy_parameter_set_uid(body: Mapping[str, Any]) -> str | None:
    """The uid the seeds of before 2026-10-11 give a parameter-set body.

    The same fields as :func:`parameter_set_uid` under the seeds of the
    time (``parameter-set`` for a claim batch, ``parameter-set-file`` for a
    parameter file): the uid the record had, or would have had, under
    ``spec/``. Nothing mints from them; a ``dataset/`` record must never
    carry this uid (IDENTIFIER_POLICY 6.3 and 10).
    """
    return _seeded_parameter_set_uid(body, legacy=True)


def _seeded_parameter_set_uid(body: Mapping[str, Any], *, legacy: bool) -> str | None:
    if "parts" in body or "parameters_sha256" in body:
        fingerprint = body.get("parameters_sha256")
        if isinstance(fingerprint, str) and _SHA256_HEX_RE.fullmatch(fingerprint):
            return _legacy_parameter_file_uid(fingerprint) if legacy else parameter_file_uid(fingerprint)
        return None
    target = next(
        ((field, body[field]) for field in _TARGET_FIELDS if isinstance(body.get(field), str) and body[field]),
        None,
    )
    name = body.get("name")
    if target is None or not isinstance(name, str) or not name.strip():
        return None
    target_field, target_value = target
    if target_field == "material_kind":
        # The seed reads a stored value through the aliases only, as releases
        # before the synonyms did, so a synonym never moves a saved IRI.
        from battinfo.materials import resolve_material_kind_from_name  # noqa: PLC0415

        target_value = resolve_material_kind_from_name(target_value) or target_value
    scope = body.get("scope")
    polarity = body.get("electrode_polarity")
    return _seeded_claim_batch_uid(
        _LEGACY_CLAIM_BATCH_SEED if legacy else _CLAIM_BATCH_SEED,
        target_value,
        scope if isinstance(scope, str) and scope else _default_scope(target_field),
        name,
        polarity if isinstance(polarity, str) and polarity else None,
    )


def _legacy_uid_reused_message(entity_id: str, legacy_uid: str) -> str:
    legacy_iri = record_iri("spec", legacy_uid)
    return (
        f"{entity_id} reuses the uid of {legacy_iri}, the IRI this parameter set had under spec/ "
        "before parameter sets moved to dataset/ on 2026-10-11. A uid is never reused, not even "
        "under another namespace (IDENTIFIER_POLICY 6.3 and 10): leave id and uid out so the record "
        f"mints its own, and name {legacy_iri} in supersedes."
    )


def _part_label(part: Mapping[str, Any]) -> str:
    phase = part.get("phase")
    return f"{part.get('part')!r}" + (f" (phase {phase!r})" if phase is not None else "")


def _checked_parts(parts: Any, default_provenance_class: str | None) -> list[dict[str, Any]]:
    """Validate a parameter file's parts; return them in canonical part order."""
    from battinfo.materials import (  # noqa: PLC0415
        material_kind_keys,
        resolve_material_kind,
        warn_material_kind_older_spelling,
    )
    from battinfo.parameters import MATERIAL_PARTS, PARAMETER_FILE_PARTS  # noqa: PLC0415

    if not isinstance(parts, list) or not parts:
        raise ValueError("parts must be a non-empty list of {part, claims} dicts.")
    checked: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None]] = set()
    for index, part in enumerate(parts):
        if not isinstance(part, Mapping):
            raise ValueError(f"parts[{index}] must be a mapping, got {type(part).__name__}.")
        name = part.get("part")
        if name not in PARAMETER_FILE_PARTS:
            raise ValueError(f"parts[{index}].part must be one of {', '.join(PARAMETER_FILE_PARTS)}; got {name!r}.")
        unknown = sorted(set(part) - _PART_FIELDS)
        if unknown:
            raise ValueError(f"parts[{index}] ({name}) has unknown fields: {', '.join(unknown)}.")
        phase = part.get("phase")
        if phase is not None and (not isinstance(phase, str) or not phase.strip()):
            raise ValueError(f"parts[{index}].phase must be a non-empty string.")
        if phase is not None and name not in MATERIAL_PARTS:
            raise ValueError(
                f"parts[{index}] ({name}): only a material part ({', '.join(MATERIAL_PARTS)}) has a "
                "phase, the particle phase of a blended electrode."
            )
        if (name, phase) in seen:
            raise ValueError(
                f"parts[{index}]: part {_part_label(part)} appears twice; each (part, phase) "
                "pair names one part of the file."
            )
        seen.add((name, phase))
        out: dict[str, Any] = {"part": name}
        if phase is not None:
            out["phase"] = phase
        kind, spec = part.get("material_kind"), part.get("material_spec_id")
        if kind is not None or spec is not None:
            if name not in MATERIAL_PARTS:
                raise ValueError(
                    f"parts[{index}] ({name}): only a material part ({', '.join(MATERIAL_PARTS)}) names a material."
                )
            if kind is not None and spec is not None:
                raise ValueError(
                    f"parts[{index}] ({name}) names its material twice: give material_kind "
                    "or material_spec_id, not both."
                )
            if kind is not None:
                resolved = resolve_material_kind(kind)
                if resolved is None:
                    raise ValueError(
                        f"parts[{index}] ({name}): unknown material kind {kind!r}. Valid kinds: "
                        f"{', '.join(material_kind_keys())}."
                    )
                warn_material_kind_older_spelling(kind)
                out["material_kind"] = resolved
            else:
                if not MATERIAL_SPEC_REF_IRI_RE.fullmatch(str(spec)):
                    raise ValueError(
                        f"parts[{index}] ({name}): material_spec_id must be a canonical "
                        f"material-spec IRI ({record_iri_forms('spec', things=True)})."
                    )
                out["material_spec_id"] = str(spec)
        claims = part.get("claims")
        if not isinstance(claims, list) or not claims:
            raise ValueError(f"parts[{index}] ({name}) needs a non-empty claims list.")
        out["claims"] = [
            _checked_claim(claim, i, default_provenance_class, where=f"parts[{index}].claims")
            for i, claim in enumerate(claims)
        ]
        checked.append(out)
    order = {part: rank for rank, part in enumerate(PARAMETER_FILE_PARTS)}
    checked.sort(key=lambda item: order[item["part"]])  # stable: phases keep their order
    return checked


def _checksum_hex(entry: Mapping[str, Any]) -> str | None:
    checksum = entry.get("checksum")
    if isinstance(checksum, Mapping) and isinstance(checksum.get("value"), str):
        return checksum["value"]
    return None


def parameter_file_issues(body: Mapping[str, Any]) -> list[tuple[str, str, str, str]]:
    """The rules of a parameter-file record that JSON Schema cannot state.

    Returns ``(code, severity, path, message)`` tuples: an IRI the
    fingerprint does not give, a (part, phase) pair used twice, a runnable
    file that does not name the source's checksum, a mirror whose checksum
    differs from the source's (all errors: integrity, under every
    validation policy), and two warnings: a runnable file next to a source
    the official parser accepts (a runnable copy is made only when the
    parser rejects the source), and a GitHub or GitLab raw-file URL that
    names a branch or tag instead of a commit (its content can change
    under the checksum). The source and runnable counts are reported too
    (``*_count`` codes), for callers that run without the schema. The
    builder raises on the errors; the record validator reports them.
    """
    issues: list[tuple[str, str, str, str]] = []
    fingerprint = body.get("parameters_sha256")
    if isinstance(fingerprint, str) and _SHA256_HEX_RE.fullmatch(fingerprint):
        if SPEC_IRI_RE.fullmatch(str(body.get("id"))):
            # Minted under spec/ before 2026-10-11, from the seed of the time: it
            # stays bound to its fingerprint (the legacy-namespace warning is
            # the validator's, not this rule's).
            segment, uid = "spec", _legacy_parameter_file_uid(fingerprint)
            recipe = (
                "stable_uid('parameter-set-file:' + parameters_sha256) for a parameter file "
                "minted under spec/ before 2026-10-11"
            )
        else:
            segment, uid = _PARAMETER_SET_SEGMENT, parameter_file_uid(fingerprint)
            recipe = "stable_uid('parameter-file:' + parameters_sha256)"
        # The fingerprint gives the segment and uid; the base is the minter's,
        # the old form or a publisher prefix (IRI ruling, decision 5).
        own = parse_record_iri(body.get("id"))
        if own is None or (own.segment, own.uid) != (segment, uid):
            expected = record_iri(segment, uid)
            issues.append(
                (
                    "id_mismatch",
                    "error",
                    "parameter_set.id",
                    f"a parameter file's IRI derives from its parameters_sha256 "
                    f"({recipe}, IDENTIFIER_POLICY 6.3): it must be {expected}, or that record under a "
                    f"publisher prefix (.../id/{{prefix}}/{segment}/{uid}), not {body.get('id')}.",
                )
            )
    seen: set[tuple[Any, Any]] = set()
    for index, part in enumerate(body["parts"] if isinstance(body.get("parts"), list) else []):
        if not isinstance(part, Mapping):
            continue
        key = (part.get("part"), part.get("phase"))
        if key in seen:
            issues.append(
                (
                    "part_repeated",
                    "error",
                    f"parameter_set.parts[{index}]",
                    f"part {_part_label(part)} appears twice; each (part, phase) pair names one part of the file.",
                )
            )
        seen.add(key)

    distributions = body.get("distributions")
    if not isinstance(distributions, list):
        return issues
    entries = [(i, d) for i, d in enumerate(distributions) if isinstance(d, Mapping)]
    sources = [(i, d) for i, d in entries if d.get("role") == "source"]
    runnables = [(i, d) for i, d in entries if d.get("role") == "runnable"]
    if len(sources) != 1:
        issues.append(
            (
                "source_count",
                "error",
                "parameter_set.distributions",
                f"a parameter file carries exactly one source file; found {len(sources)}.",
            )
        )
    if len(runnables) > 1:
        issues.append(
            (
                "runnable_count",
                "error",
                "parameter_set.distributions",
                f"a parameter file carries at most one runnable file; found {len(runnables)}.",
            )
        )
    if len(sources) != 1:
        return issues
    source = sources[0][1]
    source_hex = _checksum_hex(source)
    for index, entry in entries:
        role = entry.get("role")
        if role == "runnable" and source_hex is not None:
            derived = entry.get("derived_from")
            if derived != f"sha256:{source_hex}":
                issues.append(
                    (
                        "runnable_not_from_source",
                        "error",
                        f"parameter_set.distributions[{index}].derived_from",
                        f"a runnable file must name the source it was converted from: derived_from is "
                        f"{derived!r}, the source checksum is 'sha256:{source_hex}'.",
                    )
                )
        elif role == "mirror" and _checksum_hex(entry) != source_hex:
            issues.append(
                (
                    "mirror_checksum_differs",
                    "error",
                    f"parameter_set.distributions[{index}].checksum",
                    "a mirror serves the source's exact bytes, so its checksum must equal the "
                    f"source's ({source_hex}).",
                )
            )
    source_parses = any(
        isinstance(check, Mapping) and check.get("check") == "bpx_parse" and check.get("passed") is True
        for check in source.get("checks") or []
    )
    if runnables and source_parses:
        issues.append(
            (
                "runnable_not_needed",
                "warning",
                f"parameter_set.distributions[{runnables[0][0]}]",
                "the source carries a passing bpx_parse check, so the official parser reads it as "
                "published (its top-level Metadata and @context left out): a runnable copy "
                "is made only when the parser rejects the source.",
            )
        )
    for index, entry in entries:
        ref = _unpinned_git_ref(entry.get("content_url"))
        if ref is not None:
            issues.append(
                (
                    "content_url_unpinned",
                    "warning",
                    f"parameter_set.distributions[{index}].content_url",
                    f"{entry['content_url']} serves the file at the git ref {ref!r}, a branch or tag "
                    "whose content can change, so the record could come to point at other bytes than "
                    "its checksum: pin the URL to a commit (its SHA).",
                )
            )
    return issues


# Git hosts' raw-file URLs: the ref is a path segment, and only a commit SHA pins
# it. An explicit refs/heads/<x> or refs/tags/<x> is a branch or a tag whatever
# <x> looks like; a bare segment counts as a commit only when it is all hex.
_GIT_RAW_URL_RES = (
    re.compile(r"^https://raw\.githubusercontent\.com/[^/]+/[^/]+/((?:refs/(?:heads|tags)/)?)([^/]+)/"),
    re.compile(r"^https://github\.com/[^/]+/[^/]+/(?:raw|blob)/((?:refs/(?:heads|tags)/)?)([^/]+)/"),
    re.compile(r"^https://gitlab\.com/.+?/-/(?:raw|blob)/((?:refs/(?:heads|tags)/)?)([^/]+)/"),
)
_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")


def _unpinned_git_ref(url: Any) -> str | None:
    """The branch or tag a raw-file URL on GitHub or GitLab names, or ``None`` (pinned to a commit, or another host)."""
    if not isinstance(url, str):
        return None
    for pattern in _GIT_RAW_URL_RES:
        match = pattern.match(url)
        if match is not None:
            prefix, ref = match.group(1), match.group(2)
            if not prefix and _COMMIT_SHA_RE.fullmatch(ref):
                return None
            return prefix + ref
    return None


def _record_from_parameter_set(
    *,
    name: str,
    handle: str | None = None,
    claims: list[Any] | None = None,
    parts: list[Any] | None = None,
    material_kind: str | None = None,
    material_spec_id: str | None = None,
    cell_spec_id: str | None = None,
    cell_instance_id: str | None = None,
    virtual_cell: bool = False,
    parameters_sha256: str | None = None,
    scope: str | None = None,
    electrode_polarity: str | None = None,
    model_context: Mapping[str, Any] | None = None,
    annex: Mapping[str, Any] | None = None,
    not_imported: list[str] | None = None,
    distributions: list[Mapping[str, Any]] | None = None,
    supersedes: str | None = None,
    is_based_on: str | list[str] | None = None,
    default_provenance_class: str | None = None,
    description: str | None = None,
    comment: str | None = None,
    uid: str | None = None,
    id: str | None = None,
    source_type: str = "literature",
    source_url: str | None = None,
    citation: str | None = None,
    citation_doi: str | None = None,
    retrieved_at: int | str | None = None,
    notes: list[str] | None = None,
    license: str | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("parameter set needs a non-empty name (convention: '<source> - <target>').")
    if id is not None and SPEC_IRI_RE.fullmatch(str(id)):
        # Records minted under spec/ before 2026-10-11 still load and validate,
        # but nothing mints there any more (IDENTIFIER_POLICY 6.3).
        raise ValueError(
            f"{id} is a spec/ IRI: parameter sets have minted under dataset/ "
            "since 2026-10-11 (IDENTIFIER_POLICY 6.3), and a spec/ one names a record minted before "
            "then. Publish a new version of such a record as a dataset/ record that supersedes it: "
            f"supersede_parameter_set(record), or leave id out and pass supersedes={id!r}."
        )

    if parts is not None:
        body = _parameter_file_body(
            name=name,
            handle=handle,
            parts=parts,
            stray={
                "claims": claims,
                "material_kind": material_kind,
                "material_spec_id": material_spec_id,
                "scope": scope,
                "electrode_polarity": electrode_polarity,
            },
            cell_spec_id=cell_spec_id,
            cell_instance_id=cell_instance_id,
            virtual_cell=virtual_cell,
            parameters_sha256=parameters_sha256,
            uid=uid,
            id=id,
            default_provenance_class=default_provenance_class,
            base=base,
        )
    else:
        file_only = [
            field
            for field, value in (
                ("cell_instance_id", cell_instance_id),
                ("virtual_cell", virtual_cell or None),
                ("parameters_sha256", parameters_sha256),
                ("distributions", distributions or None),
                ("not_imported", not_imported or None),
            )
            if value is not None
        ]
        if file_only:
            raise ValueError(
                f"{', '.join(file_only)} belong to a parameter file (pass parts=...); a claim "
                "batch states claims about one target and carries no file."
            )
        body = _claim_batch_body(
            name=name,
            handle=handle,
            claims=claims,
            material_kind=material_kind,
            material_spec_id=material_spec_id,
            cell_spec_id=cell_spec_id,
            scope=scope,
            electrode_polarity=electrode_polarity,
            uid=uid,
            id=id,
            default_provenance_class=default_provenance_class,
            base=base,
        )

    if model_context:
        body["model_context"] = dict(model_context)
    if parts is not None:
        body["parts"] = body.pop("parts")  # after model_context, before the file
    if annex:
        # Source-file extension entries (e.g. a BPX User-defined block),
        # verbatim: no semantics claimed, carried so re-export loses nothing.
        body["annex"] = dict(annex)
    if not_imported:
        # The source file's values the record does not hold, by BPX path.
        if not isinstance(not_imported, list) or not all(isinstance(item, str) and item for item in not_imported):
            raise ValueError("not_imported must be a list of BPX paths (non-empty strings).")
        body["not_imported"] = list(dict.fromkeys(not_imported))
    if supersedes is not None:
        # Either flavour may replace an earlier record; one minted before
        # 2026-10-11 has a spec/ IRI (IDENTIFIER_POLICY 6.3).
        if not (DATASET_IRI_RE.fullmatch(str(supersedes)) or SPEC_IRI_RE.fullmatch(str(supersedes))):
            raise ValueError(
                f"supersedes must be a parameter-set IRI ({record_iri_forms('dataset')}), "
                "or the same with spec/ in place of dataset/ for one minted before 2026-10-11."
            )
        if supersedes == body["id"]:
            raise ValueError("a parameter set cannot supersede itself: supersedes names an earlier record.")
        if _iri_tail(str(supersedes))[1] == _iri_tail(body["id"])[1]:
            raise ValueError(
                f"{body['id']} reuses the uid of the record it supersedes ({supersedes}). A uid is "
                "never reused, not even under another namespace (IDENTIFIER_POLICY 6.3 and 10): "
                "leave id and uid out so the record mints its own."
            )
        body["supersedes"] = str(supersedes)
    based_on = _based_on_list(is_based_on, "is_based_on")
    if based_on is not None:
        # What the whole set was built from; a claim names its own sources.
        body["is_based_on"] = based_on
    if distributions is not None and not isinstance(distributions, list):
        raise TypeError(
            "distributions is a list of parameter-file dicts (entries from "
            f"bpx_file_distribution()), not {type(distributions).__name__}."
        )
    if distributions:
        # The parameter file itself: the source bytes, optionally a declared
        # runnable conversion and mirrors. The schema checks each entry's
        # shape; the cross-entry rules are checked here.
        if not all(isinstance(item, Mapping) for item in distributions):
            raise TypeError("each distributions entry is a parameter-file dict (from bpx_file_distribution()).")
        body["distributions"] = [dict(item) for item in distributions]
        errors = [message for _code, severity, _path, message in parameter_file_issues(body) if severity == "error"]
        if errors:
            raise ValueError("distributions: " + " ".join(errors))
    if description is not None:
        body["description"] = description
    if comment is not None:
        body["comment"] = comment

    provenance: dict[str, Any] = {
        "source_type": source_type,
        "retrieved_at": _resolved_retrieved_at(retrieved_at),
    }
    if citation_doi is not None:
        provenance["citation_doi"] = citation_doi
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "parameter_set": body,
        "provenance": stamp_provenance(provenance),
    }
    if source_url is not None:
        record["provenance"]["source_url"] = source_url
    citation_value = _citation_url_value(citation)
    if citation_value is not None:
        record["provenance"]["citation"] = citation_value
    if notes:
        record["notes"] = list(notes)
    if license is not None:
        record["license"] = license
    return record_to_snake_aliases(record)


def _claim_batch_body(
    *,
    name: str,
    handle: str | None,
    claims: list[Any] | None,
    material_kind: str | None,
    material_spec_id: str | None,
    cell_spec_id: str | None,
    scope: str | None,
    electrode_polarity: str | None,
    uid: str | None,
    id: str | None,
    default_provenance_class: str | None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """A claim batch's body: one source's claims about exactly one target, its IRI minted under *base*."""
    target_field, target_value = _resolved_target(material_kind, material_spec_id, cell_spec_id)

    if scope is None:
        scope = _default_scope(target_field)
    if scope not in _SCOPES:
        raise ValueError(f"scope must be one of {', '.join(_SCOPES)}; got {scope!r}.")
    if electrode_polarity is not None:
        if electrode_polarity not in ("positive", "negative"):
            raise ValueError("electrode_polarity must be 'positive' or 'negative'.")
        if scope != "electrode":
            raise ValueError("electrode_polarity only applies to scope='electrode' claims.")

    if not isinstance(claims, list) or not claims:
        raise ValueError("claims must be a non-empty list of claim dicts (or pass parts=... for a parameter file).")
    checked_claims = [_checked_claim(claim, i, default_provenance_class) for i, claim in enumerate(claims)]

    if id is not None:
        if not DATASET_IRI_RE.fullmatch(id):
            raise ValueError(
                f"parameter-set id must match {record_iri_forms('dataset')} "
                "(parameter sets are datasets, IDENTIFIER_POLICY 6.3)."
            )
        if uid is not None:
            _assert_id_matches_uid(id, _normalized_dashed_uid(uid))
        entity_id = id
        _, dashed_uid = _iri_tail(entity_id)
    elif uid is not None:
        dashed_uid = _normalized_dashed_uid(uid)
        entity_id = record_iri(_PARAMETER_SET_SEGMENT, dashed_uid, base_prefix(base))
    else:
        # Deterministic identity: the same (target, scope side, name) always
        # mints the same IRI, so re-importing a source is idempotent.
        dashed_uid = claim_batch_uid(target_value, scope, name, electrode_polarity)
        entity_id = record_iri(_PARAMETER_SET_SEGMENT, dashed_uid, base_prefix(base))
    if id is not None or uid is not None:
        # A pinned uid may not be the one this batch had under spec/.
        legacy_uid = _seeded_claim_batch_uid(_LEGACY_CLAIM_BATCH_SEED, target_value, scope, name, electrode_polarity)
        if dashed_uid == legacy_uid:
            raise ValueError(_legacy_uid_reused_message(entity_id, legacy_uid))

    body: dict[str, Any] = {
        "id": entity_id,
        "short_id": dashed_uid.replace("-", "")[:6],
        "name": name.strip(),
        **({"handle": handle} if handle is not None else {}),
        target_field: target_value,
        "scope": scope,
        "claims": checked_claims,
    }
    if electrode_polarity is not None:
        body["electrode_polarity"] = electrode_polarity
    return body


def _parameter_file_body(
    *,
    name: str,
    handle: str | None,
    parts: Any,
    stray: Mapping[str, Any],
    cell_spec_id: str | None,
    cell_instance_id: str | None,
    virtual_cell: bool,
    parameters_sha256: str | None,
    uid: str | None,
    id: str | None,
    default_provenance_class: str | None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """A parameter file's body: its parts, its fingerprint and its one cell link.

    Its IRI is minted under *base*. A given ``id`` or ``uid`` must name the
    record the fingerprint gives, in either form; a given ``id`` keeps its form.
    """
    misplaced = [field for field, value in stray.items() if value is not None]
    if misplaced:
        raise ValueError(
            f"{', '.join(misplaced)} belong to a claim batch; a parameter file groups its "
            "claims by part and links one cell."
        )
    if virtual_cell not in (True, False, None):
        raise ValueError(f"virtual_cell must be True or False; got {virtual_cell!r}.")
    links = [
        field
        for field, value in (
            ("cell_spec_id", cell_spec_id),
            ("cell_instance_id", cell_instance_id),
            ("virtual_cell", True if virtual_cell else None),
        )
        if value is not None
    ]
    if len(links) != 1:
        raise ValueError(
            "a parameter file links exactly one of cell_spec_id (the cell design), "
            "cell_instance_id (the one physical cell it was fitted on) or virtual_cell=True "
            f"(no real cell); got {links or 'none'}. BattINFO does not guess which cell a file "
            "describes."
        )
    link_field = links[0]
    if link_field == "cell_spec_id" and not CELL_SPEC_REF_IRI_RE.fullmatch(str(cell_spec_id)):
        raise ValueError(f"cell_spec_id must match {record_iri_forms('spec', things=True)}.")
    if link_field == "cell_instance_id" and not CELL_IRI_RE.fullmatch(str(cell_instance_id)):
        raise ValueError(f"cell_instance_id must match {record_iri_forms('cell')}.")
    link_value: Any = {"cell_spec_id": cell_spec_id, "cell_instance_id": cell_instance_id}.get(link_field, True)

    if not isinstance(parameters_sha256, str) or not _SHA256_HEX_RE.fullmatch(parameters_sha256):
        raise ValueError(
            "a parameter file needs parameters_sha256: the lowercase-hex SHA-256 of the "
            "file's RFC 8785 canonical form (battinfo.interop.bpx_content_digest)."
        )
    dashed_uid = parameter_file_uid(parameters_sha256)
    entity_id = record_iri(_PARAMETER_SET_SEGMENT, dashed_uid, base_prefix(base))
    given = (
        id
        if id is not None
        else (
            record_iri(_PARAMETER_SET_SEGMENT, _normalized_dashed_uid(uid), base_prefix(base))
            if uid is not None
            else None
        )
    )
    legacy_uid = _legacy_parameter_file_uid(parameters_sha256)
    if given is not None and str(given).rsplit("/", 1)[-1] == legacy_uid:
        raise ValueError(_legacy_uid_reused_message(given, legacy_uid))
    if given is not None:
        own = parse_record_iri(given)
        if own is None or (own.segment, own.uid) != (_PARAMETER_SET_SEGMENT, dashed_uid):
            raise ValueError(
                f"a parameter file's IRI derives from its parameters_sha256 ({entity_id}); got {given}. "
                "Leave id/uid out."
            )
        entity_id = given

    return {
        "id": entity_id,
        "short_id": dashed_uid.replace("-", "")[:6],
        "name": name.strip(),
        **({"handle": handle} if handle is not None else {}),
        link_field: link_value,
        "parameters_sha256": parameters_sha256,
        "parts": _checked_parts(parts, default_provenance_class),
    }


def create_parameter_set(*, validate: bool = True, **fields: Any) -> dict[str, Any]:
    """Create a canonical parameter-set document: a claim batch or a parameter file.

    A claim batch (``claims=``) targets exactly one of ``material_kind``
    (curated kind key or alias), ``material_spec_id``, ``cell_spec_id``; its
    uid derives deterministically from (target, scope, name), so the same
    source re-imports onto the same IRI. An explicit ``uid=`` or ``id=`` (a
    ``dataset/`` IRI) overrides that.

    A parameter file (``parts=``, one BPX file; build it with
    :meth:`battinfo.interop.BpxParameterImportResult.to_parameter_set`) groups
    its claims by part, names exactly one of ``cell_spec_id``,
    ``cell_instance_id``, ``virtual_cell=True``, and states
    ``parameters_sha256``, from which its uid derives. Its ``distributions``
    hold exactly one source file, at most one runnable conversion that names
    the source's checksum, and mirrors of the source's bytes;
    ``not_imported`` lists the BPX paths of the file's values the record does
    not hold.

    Both flavours mint under ``https://w3id.org/battinfo/dataset/``
    (IDENTIFIER_POLICY 6.3), after the ``base=`` the IRI takes
    (``https://w3id.org/battinfo/id/1001/`` unless another is given, so
    ``.../id/1001/dataset/{uid}``). Either may name the record it replaces in
    ``supersedes``: a ``dataset/`` IRI, or a ``spec/`` one for a parameter set
    minted before 2026-10-11.

    Each claim carries exactly one of ``quantity`` / ``curve`` /
    ``expression`` plus its ``provenance_class`` (``default_provenance_class=``
    fills claims that omit it).

    ``is_based_on=`` lists the URIs the whole set was built from (other
    parameter sets, datasets, tests, or an outside resource such as a DOI
    URL), and a claim's own ``is_based_on`` lists what that one value was
    computed from. A bare string counts as one URI. Neither enters the IRI.
    """
    record = _record_from_parameter_set(**fields)
    if validate:
        _validate_canonical_record(record, policy=DEFAULT_POLICY)
    return record


def supersede_parameter_set(
    record: Mapping[str, Any], *, validate: bool = True, base: str | None = None
) -> dict[str, Any]:
    """The ``dataset/`` record that supersedes a parameter set minted under ``spec/``.

    Parameter sets minted before 2026-10-11 have ``spec/`` IRIs
    (IDENTIFIER_POLICY 6.3). They keep them and stay readable; a new version
    is a new record under ``dataset/``, minted from the current seeds (a
    claim batch from its target, scope, electrode polarity and name, a
    parameter file from its ``parameters_sha256``), that names the old IRI
    in ``supersedes``. Everything else is copied as it is, the file entries
    of a parameter file included (a file's URL is not its identity). The
    result is validated unless ``validate=False``.

    A record already under ``dataset/`` is refused: a new version of one (a
    corrected file or claim batch) is built afresh with ``supersedes=``. The
    new record is minted under ``base``; left out, it takes the form of the
    record it supersedes, so a parameter set of the old form gets the
    replacement the validator names.
    """
    import copy  # noqa: PLC0415

    if not isinstance(record, Mapping) or not isinstance(record.get("parameter_set"), Mapping):
        raise TypeError("supersede_parameter_set expects a parameter-set record, a dict with a 'parameter_set' body.")
    doc = record_to_snake_aliases(copy.deepcopy(dict(record)))
    body = doc["parameter_set"]
    old_id = body.get("id")
    if isinstance(old_id, str) and DATASET_IRI_RE.fullmatch(old_id):
        raise ValueError(
            f"{old_id} is already under dataset/, so there is nothing to republish. A new version "
            f"of it (a corrected file or claim batch) is built afresh with supersedes={old_id!r}."
        )
    if not isinstance(old_id, str) or not SPEC_IRI_RE.fullmatch(old_id):
        raise ValueError(
            "supersede_parameter_set republishes a parameter set minted under spec/ "
            f"({record_iri_forms('spec')}); this record's id is {old_id!r}."
        )
    uid = parameter_set_uid(body)
    if uid is None:
        raise ValueError(
            f"cannot mint a dataset/ IRI for {old_id}: a claim batch needs its name and one of "
            "material_kind, material_spec_id or cell_spec_id, a parameter file its parameters_sha256."
        )
    # Every spec/ parameter set predates the switch to /id/1001/: its
    # replacement takes its form unless a base is given.
    superseded = parse_record_iri(old_id)
    prefix = base_prefix(base) if base is not None else (superseded.prefix if superseded is not None else None)
    new_body: dict[str, Any] = {
        "id": record_iri(_PARAMETER_SET_SEGMENT, uid, prefix),
        "short_id": uid.replace("-", "")[:6],
    }
    for key, value in body.items():
        if key in ("id", "short_id", "supersedes"):
            continue
        if key in ("is_based_on", "distributions", "description", "comment"):
            new_body.setdefault("supersedes", old_id)  # where the builder puts it
        new_body[key] = value
    new_body.setdefault("supersedes", old_id)
    doc["parameter_set"] = new_body
    if validate:
        _validate_canonical_record(doc, policy=DEFAULT_POLICY)
    return doc


def template_parameter_set(*, name: str = "Example source - graphite", uid: str | None = None) -> dict[str, Any]:
    """Build a starter canonical parameter-set document for save workflows.

    The document has no ``id`` unless *uid* is given; saving it mints the IRI
    from the filled-in target, scope and name.
    """
    record = _record_from_parameter_set(
        name=name,
        uid=uid,
        material_kind="graphite",
        claims=[
            {
                "parameter": "specific_capacity",
                "quantity": {"value": 372.0, "unit": "mAh/g"},
                "provenance_class": "literature",
            }
        ],
        notes=["Template-generated record. Set target/claims/citation before saving."],
    )
    return record if uid is not None else _without_minted_identity(record)


def save_parameter_set(
    draft: dict[str, Any] | PathLike,
    *,
    source_root: PathLike = DEFAULT_REGISTRATION_SOURCE_ROOT,
    mode: str = REGISTER_MODE_CREATE_ONLY,
    duplicate_policy: str = DUPLICATE_POLICY_ERROR,
    resolve_references: bool = True,
    validate: bool = True,
    validation_policy: ValidationPolicy | str = DEFAULT_POLICY,
    dry_run: bool = False,
    stamp: Callable[[dict[str, Any]], None] | None = None,
    base: str = DEFAULT_RECORD_BASE,
) -> dict[str, Any]:
    """Save a parameter set from either a kwargs draft or a canonical record."""
    if isinstance(draft, (str, Path)):
        return save_parameter_set(
            _load_json(_as_path(draft)),
            source_root=source_root,
            mode=mode,
            duplicate_policy=duplicate_policy,
            resolve_references=resolve_references,
            validate=validate,
            validation_policy=validation_policy,
            dry_run=dry_run,
            stamp=stamp,
            base=base,
        )
    if isinstance(draft, Mapping) and isinstance(draft.get("parameter_set"), Mapping):
        record = dict(draft)
    elif isinstance(draft, Mapping):
        fields = dict(draft)
        record = _record_from_parameter_set(**{"base": base, **fields})
        if fields.get("id") is None:
            record = _with_held_iri(record, source_root)
    else:
        raise TypeError(
            "save_parameter_set expects a canonical record dict, a kwargs draft "
            f"dict, or a path; got {type(draft).__name__}."
        )
    return save_record(
        record,
        source_root=source_root,
        mode=mode,
        duplicate_policy=duplicate_policy,
        resolve_references=resolve_references,
        build_jsonld=False,
        build_html=False,
        validate=validate,
        validation_policy=validation_policy,
        dry_run=dry_run,
        stamp=stamp,
        base=base,
    )


def _source_checksum(body: Mapping[str, Any]) -> str | None:
    """The sha256 of a parameter file's one source copy, or ``None``."""
    sources = [
        entry
        for entry in body.get("distributions") or []
        if isinstance(entry, Mapping) and entry.get("role") == "source"
    ]
    if len(sources) != 1 or not isinstance(sources[0].get("checksum"), Mapping):
        return None
    checksum = sources[0]["checksum"]
    value = checksum.get("value")
    if checksum.get("algorithm") != "sha256" or not isinstance(value, str) or not _SHA256_HEX_RE.fullmatch(value):
        return None
    return value


#: The first battinfo release whose parameter-file fingerprint leaves out the
#: file's top-level Metadata and @context (IDENTIFIER_POLICY 6.3).
_FINGERPRINT_WITHOUT_FILE_METADATA_SINCE = (0, 8, 1)


def _written_before_fingerprint_change(doc: Mapping[str, Any]) -> bool:
    """Whether the battinfo build that wrote *doc* took a parameter file's fingerprint over the whole document.

    Read from the version stamped in the record's provenance. A record
    without a stamp counts as written before.
    """
    provenance = doc.get("provenance")
    version = provenance.get("battinfo_version") if isinstance(provenance, Mapping) else None
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", str(version or ""))
    if found is None:
        return True
    return tuple(int(part) for part in found.groups()) < _FINGERPRINT_WITHOUT_FILE_METADATA_SINCE


def _named(value: Any) -> set[str]:
    """The IRIs a reference field names, whether it holds one or a list."""
    items = value if isinstance(value, list) else [value]
    return {item for item in items if isinstance(item, str)}


def _with_saved_parameter_file(record: dict[str, Any], source_root: PathLike | None) -> dict[str, Any]:
    """*record* with the IRI and fingerprint of the parameter file *source_root* holds for the same source bytes.

    battinfo 0.8.0 took a parameter file's fingerprint over the whole
    document. A file that carries a top-level ``Metadata`` or ``@context``
    therefore had another ``parameters_sha256``, and another IRI,
    than it gets now that the fingerprint leaves them out (IDENTIFIER_POLICY
    6.3). A folder that holds such a record keeps it. Saving a record of the
    same source bytes takes the saved record's IRI and fingerprint instead of
    minting a second record (5.5), and so does every later save of it.

    The source bytes decide, not the fingerprint, because the fingerprint is
    what changed. Two records of the same bytes whose IRIs derive from
    different fingerprints are the record of each rule, and only *record* has
    to be known to carry the new one, by the battinfo version stamped in its
    provenance (0.8.1 or later): an old record saved into a folder never takes
    a new IRI. A folder that holds *record* under its own fingerprint keeps
    that one, and a record that supersedes the saved one is left alone.

    Not matched, so saved as a second record: a 0.8.0 record without a source
    entry, and a copy of the file in other bytes (a CRLF checkout, say).
    :func:`battinfo.interop.legacy_bpx_content_digest` gives the fingerprint
    0.8.0 gave a file, from which its IRI derives.
    """
    body = record.get("parameter_set")
    if source_root is None or not isinstance(body, Mapping) or _written_before_fingerprint_change(record):
        return record
    fingerprint = body.get("parameters_sha256")
    checksum = _source_checksum(body)
    own = parse_record_iri(body.get("id"))
    if (
        checksum is None
        or not isinstance(fingerprint, str)
        or own is None
        or (own.segment, own.uid) != (_PARAMETER_SET_SEGMENT, parameter_file_uid(fingerprint))
    ):
        return record
    match: Mapping[str, Any] | None = None
    for path, _origin in _query_record_files(
        "parameter-set", source_root=source_root, directory=None, include_packaged_examples=False
    ):
        try:
            saved_doc = _load_json(path)
        except (OSError, ValueError):
            continue
        saved = saved_doc.get("parameter_set") if isinstance(saved_doc, Mapping) else None
        if not isinstance(saved, Mapping) or _source_checksum(saved) != checksum:
            continue
        saved_fingerprint = saved.get("parameters_sha256")
        if saved_fingerprint == fingerprint:
            return record  # the folder already holds this record under today's fingerprint
        held = parse_record_iri(saved.get("id"))
        if (
            match is None
            and isinstance(saved_fingerprint, str)
            and _SHA256_HEX_RE.fullmatch(saved_fingerprint)
            and held is not None
            and (held.segment, held.uid) == (_PARAMETER_SET_SEGMENT, parameter_file_uid(saved_fingerprint))
        ):
            match = saved
    if match is None:
        return record
    held = parse_record_iri(match["id"])
    if any(
        (named := parse_record_iri(iri)) is not None and named.uid == held.uid  # type: ignore[union-attr]
        for iri in _named(body.get("supersedes"))
    ):
        return record  # a correction of the saved record is a record of its own
    return {
        **record,
        "parameter_set": {
            **body,
            "id": match["id"],
            "short_id": match.get("short_id") or held.uid.replace("-", "")[:6],  # type: ignore[union-attr]
            "parameters_sha256": match["parameters_sha256"],
        },
    }


def query_parameter_sets(
    *,
    id: str | None = None,
    short_id_prefix: str | None = None,
    name: str | None = None,
    material_kind: str | None = None,
    material_spec_id: str | None = None,
    cell_spec_id: str | None = None,
    cell_instance_id: str | None = None,
    scope: str | None = None,
    parameter: str | None = None,
    source_root: PathLike | None = None,
    include_packaged_examples: bool = False,
    include_superseded: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query saved parameter sets; the collation entry point.

    A row is a whole record, so a BPX file found by its graphite part also
    holds its cell, electrode and other-electrode claims: pass the same
    material filter to ``collate_claims`` to keep only that material's::

        rows = query_parameter_sets(material_kind="graphite", parameter="particle_radius")
        claims = collate_claims([row["record"] for row in rows], material_kind="graphite")

    ``material_kind`` accepts a kind key or alias. ``material_kind`` and
    ``material_spec_id`` match a claim batch's target or any material part of
    a parameter file, so a search by material finds both. ``parameter``
    filters to sets carrying at least one claim for that (canonical)
    parameter key, in any part. The returned rows carry the full ``record`` so
    results feed straight into :func:`battinfo.parameters.collate_claims`.
    A row whose record was minted under ``spec/`` before 2026-10-11 says so
    in ``minted_under_spec``; :func:`supersede_parameter_set` builds its
    ``dataset/`` replacement.

    A record that another record in the result names in ``supersedes`` is
    left out, as :func:`battinfo.parameters.collate_claims` leaves it out: its
    replacement carries the same source's claims, so after a migration (or a
    corrected file) a search does not count that source twice.
    ``include_superseded=True`` brings such records back.
    """
    from battinfo.materials import resolve_material_kind  # noqa: PLC0415
    from battinfo.parameters import (  # noqa: PLC0415
        parameter_set_claim_groups,
        resolve_parameter,
        superseded_parameter_set_ids,
    )

    kind_filter = resolve_material_kind(material_kind) if material_kind is not None else None
    if material_kind is not None and kind_filter is None:
        kind_filter = material_kind  # unknown kind: filter verbatim, matches nothing curated
    parameter_filter = (resolve_parameter(parameter) or parameter) if parameter is not None else None

    records: list[dict[str, Any]] = []
    for path, origin in _query_record_files(
        "parameter-set",
        source_root=source_root,
        directory=None,
        include_packaged_examples=include_packaged_examples,
    ):
        doc = _load_json(path)
        body = doc.get("parameter_set")
        if not isinstance(body, Mapping):
            continue
        groups = parameter_set_claim_groups(body)
        records.append(
            {
                "id": body.get("id"),
                "short_id": body.get("short_id"),
                "name": body.get("name"),
                "material_kind": body.get("material_kind"),
                "material_spec_id": body.get("material_spec_id"),
                "cell_spec_id": body.get("cell_spec_id"),
                "cell_instance_id": body.get("cell_instance_id"),
                "virtual_cell": bool(body.get("virtual_cell")),
                "supersedes": body.get("supersedes"),
                "minted_under_spec": bool(SPEC_IRI_RE.fullmatch(str(body.get("id")))),
                "scope": body.get("scope"),
                "material_kinds": sorted({ctx["material_kind"] for ctx, _ in groups if ctx.get("material_kind")}),
                "material_spec_ids": sorted(
                    {ctx["material_spec_id"] for ctx, _ in groups if ctx.get("material_spec_id")}
                ),
                "parameters": sorted(
                    {
                        c.get("parameter")
                        for _, claims in groups
                        for c in claims
                        if isinstance(c, Mapping) and c.get("parameter")
                    }
                ),
                "origin": origin,
                "path": str(path),
                "record": doc,
            }
        )

    filtered: list[dict[str, Any]] = []
    for rec in records:
        if id is not None and rec.get("id") != id:
            continue
        if short_id_prefix and not str(rec.get("short_id", "")).lower().startswith(short_id_prefix.lower()):
            continue
        if not _str_eq(rec.get("name"), name):
            continue
        if kind_filter is not None and kind_filter not in {
            resolve_material_kind(kind) or kind for kind in rec["material_kinds"]
        }:
            # A stored kind is read through the synonyms too, so a record saved
            # with "ncm523" answers both spellings, as it answered "ncm523" before.
            continue
        if material_spec_id is not None and material_spec_id not in rec["material_spec_ids"]:
            continue
        if cell_spec_id is not None and rec.get("cell_spec_id") != cell_spec_id:
            continue
        if cell_instance_id is not None and rec.get("cell_instance_id") != cell_instance_id:
            continue
        if scope is not None and rec.get("scope") != scope:
            continue
        if parameter_filter is not None and parameter_filter not in rec.get("parameters", []):
            continue
        filtered.append(rec)
    if not include_superseded:
        superseded = superseded_parameter_set_ids(rec["record"] for rec in filtered)
        filtered = [rec for rec in filtered if not (isinstance(rec.get("id"), str) and rec["id"] in superseded)]
    return _paginate(filtered, limit=limit, offset=offset)
