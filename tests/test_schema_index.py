"""src/battinfo/data/schema-index.json maps each record kind to the schema this release uses.

It is generated from ``ENTITY_KINDS`` (scripts/gen_schema_index.py), and the
other hand-kept tables that name a kind's schema have to agree with it:
``PROFILE_TO_SCHEMA`` in validate/schema.py here, and ``DISCRIMINATORS`` in
web/lib/validate.ts, which tests/test_web_snippets.py holds to ``ENTITY_KINDS``.
"""

from __future__ import annotations

import importlib.util
import json
from importlib import resources
from pathlib import Path

import battinfo
from battinfo.bundle import SCHEMA_VERSION
from battinfo.entities import ENTITY_KINDS
from battinfo.validate.schema import PROFILE_TO_SCHEMA

ROOT = Path(__file__).resolve().parents[1]


def _generator():
    spec = importlib.util.spec_from_file_location("gen_schema_index", ROOT / "scripts" / "gen_schema_index.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _generator()


def _index() -> dict:
    text = resources.files("battinfo").joinpath("data", "schema-index.json").read_text(encoding="utf-8")
    return json.loads(text)


def test_the_index_is_up_to_date() -> None:
    assert GEN.main(["--check"]) == 0, "run scripts/gen_schema_index.py"


def test_every_kind_is_listed_with_the_schema_it_validates_against() -> None:
    index = _index()
    assert index["battinfo_version"] == battinfo.__version__
    assert index["schema_version"] == SCHEMA_VERSION
    assert list(index["kinds"]) == [kind.record_key for kind in ENTITY_KINDS]
    for kind in ENTITY_KINDS:
        entry = index["kinds"][kind.record_key]
        assert entry["entity_type"] == kind.entity_type
        assert entry["schema"] == kind.schema_file
        assert entry["schema_id"] == "https://w3id.org/battinfo/schema/" + kind.schema_file


def test_every_listed_file_ships_in_the_repository_and_the_package() -> None:
    for entry in _index()["kinds"].values():
        for rel in (entry["schema"], *entry["requires"]):
            assert (ROOT / "assets" / "schemas" / rel).is_file(), rel
            assert (ROOT / "src" / "battinfo" / "data" / "schemas" / rel).is_file(), rel
        schema = json.loads((ROOT / "assets" / "schemas" / entry["schema"]).read_text(encoding="utf-8"))
        assert schema["$id"] == entry["schema_id"]


def test_requires_follows_refs_through_other_files() -> None:
    """cell-instance reaches quantity.schema.json only through cell-canonical."""
    entry = _index()["kinds"]["cell_instance"]
    assert entry["requires"] == ["cell-canonical.schema.json", "modules/common/quantity.schema.json"]
    assert "modules/common/quantity.schema.json" in GEN.required_files("cell-canonical.schema.json")


def test_the_validator_profiles_agree_with_the_index() -> None:
    by_name = {kind.entity_type: kind for kind in ENTITY_KINDS} | {kind.subdir: kind for kind in ENTITY_KINDS}
    index = _index()["kinds"]
    checked = 0
    for profile, schema in PROFILE_TO_SCHEMA.items():
        kind = by_name.get(profile)
        if kind is None:
            continue  # "base" names no record kind
        assert index[kind.record_key]["schema"] == schema, profile
        checked += 1
    assert checked == len(PROFILE_TO_SCHEMA) - 1
