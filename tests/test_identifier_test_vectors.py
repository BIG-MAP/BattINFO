"""The identifier test vectors stay in step with the golden identifiers.

``docs/_static/identifier-test-vectors.json``, which the documentation site
serves, pairs identity seeds with the uids :func:`battinfo.entities.stable_uid`
mints from them (IDENTIFIER_POLICY 5.1). Each of its ``vectors`` gives the
fields of a cell-spec case in ``tests/test_golden_iris.py``, the seed 5.2 builds
from them and the uid the golden table holds for the case on every path. Its
``seed_vectors`` give one seed outside ASCII in its composed and decomposed
spelling, with the uid pinned here, and ``chemistry_seed_keys`` is the chemistry
table frozen with 0.8.0 (5.5).

Running this module as a script writes the file.
"""

from __future__ import annotations

import hashlib
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from test_golden_iris import CELL_SPEC_CASES, GOLDEN_PATH, MOVED, _cell_spec_fields  # noqa: E402

from battinfo.entities import CHEMISTRY_SEED_KEYS, cell_spec_identity_seed, stable_uid  # noqa: E402
from battinfo.namespace import parse_record_iri  # noqa: E402

VECTORS_PATH = ROOT / "docs" / "_static" / "identifier-test-vectors.json"
CELL_SPEC_PATHS = ("engine", "ws", "save", "save_record", "publication")

# One seed outside ASCII, composed and decomposed (an accent as its own code
# point), with the uid both spellings mint. Pinned here, not in the golden table.
SEED_VECTORS = [
    {
        "case": "seed outside ASCII, composed",
        "seed": "Soci\u00e9t\u00e9 Bleue::R2032::coin::li-ion::",
        "uid": "nzkg-wk3g-q91n-m7q0",
    },
    {
        "case": "the same seed, decomposed",
        "seed": "Socie\u0301te\u0301 Bleue::R2032::coin::li-ion::",
        "uid": "nzkg-wk3g-q91n-m7q0",
    },
]


def _golden_uid(case: str) -> str:
    """The uid every cell-spec path mints for *case*, from the golden table with its moves applied."""
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["iris"]
    uids = set()
    for path in CELL_SPEC_PATHS:
        case_id = f"cell-spec | {path} | {case}"
        iri = MOVED[case_id][0] if case_id in MOVED else golden[case_id]
        parsed = parse_record_iri(iri)
        assert parsed is not None, iri
        uids.add(parsed.uid)
    assert len(uids) == 1, f"the cell-spec paths mint {sorted(uids)} for {case!r}"
    return uids.pop()


def build_vectors() -> dict[str, Any]:
    """The content of the test-vector file, from the cell-spec cases of the golden table."""
    vectors = []
    for case in CELL_SPEC_CASES:
        fields = _cell_spec_fields(case)
        vectors.append(
            {
                "case": case,
                "fields": fields,
                "seed": cell_spec_identity_seed(**fields),
                "uid": _golden_uid(case),
            }
        )
    return {
        "description": (
            "Identity seeds and the uids BattINFO mints from them (IDENTIFIER_POLICY.md 5.1). Each of the vectors "
            "gives the fields of a cell-spec case in tests/test_golden_iris.py, the seed section 5.2 builds from "
            "them and the uid of the IRI every minting path gives the case. The seed_vectors give one seed outside "
            "ASCII, composed and decomposed, with the uid both spellings mint. chemistry_seed_keys is the table "
            "that turns a cell spec's case-folded chemistry into the key it is seeded as, frozen with 0.8.0 (5.5); "
            "it is not the current chemistry vocabulary."
        ),
        "vectors": vectors,
        "seed_vectors": SEED_VECTORS,
        "chemistry_seed_keys": dict(sorted(CHEMISTRY_SEED_KEYS.items())),
    }


def _uid_from_digest(seed: str) -> str:
    """The uid of *seed* as IDENTIFIER_POLICY 5.1 words it, without :func:`stable_uid`.

    SHA-256 of the seed in NFC, encoded as UTF-8; bytes 7 to 16 of the digest
    (the low 80 bits of the first 16 read big-endian) as 16 characters of
    Crockford Base32 in lower case, most significant first, dashed 4-4-4-4.
    """
    digest = hashlib.sha256(unicodedata.normalize("NFC", seed).encode("utf-8")).digest()
    bits = int.from_bytes(digest[6:16], "big")
    chars = "".join("0123456789abcdefghjkmnpqrstvwxyz"[(bits >> (5 * (15 - i))) & 31] for i in range(16))
    return "-".join(chars[i : i + 4] for i in range(0, 16, 4))


def _published() -> dict[str, Any]:
    return json.loads(VECTORS_PATH.read_text(encoding="utf-8"))


def test_vector_file_matches_the_golden_table() -> None:
    assert _published() == build_vectors(), (
        f"{VECTORS_PATH.relative_to(ROOT).as_posix()} differs from tests/test_golden_iris.py; "
        "write it again with `uv run python tests/test_identifier_test_vectors.py`"
    )


def test_each_seed_mints_its_uid() -> None:
    published = _published()
    vectors = published["vectors"] + published["seed_vectors"]
    assert len(vectors) == len(CELL_SPEC_CASES) + len(SEED_VECTORS)
    for vector in vectors:
        assert stable_uid(vector["seed"]) == vector["uid"], vector["case"]


def test_the_seed_vectors_spell_one_seed_two_ways() -> None:
    composed, decomposed = (vector["seed"] for vector in _published()["seed_vectors"])
    assert composed != decomposed
    assert unicodedata.normalize("NFC", decomposed) == composed


def test_the_policy_wording_mints_each_uid() -> None:
    published = _published()
    for vector in published["vectors"] + published["seed_vectors"]:
        assert _uid_from_digest(vector["seed"]) == vector["uid"], vector["case"]


if __name__ == "__main__":
    text = json.dumps(build_vectors(), indent=2, ensure_ascii=True) + "\n"
    VECTORS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {VECTORS_PATH.relative_to(ROOT).as_posix()}")
