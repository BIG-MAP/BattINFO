"""The identifier test vectors stay in step with the golden identifiers.

``docs/_static/identifier-test-vectors.json``, which the documentation site
serves, pairs identity seeds with the uids :func:`battinfo.entities.stable_uid`
mints from them (IDENTIFIER_POLICY 5.1). Each vector gives the fields of a
cell-spec case in ``tests/test_golden_iris.py``, the seed 5.2 builds from them
and the uid the golden table holds for the case on every path.

Running this module as a script writes the file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from test_golden_iris import CELL_SPEC_CASES, GOLDEN_PATH, MOVED, _cell_spec_fields  # noqa: E402

from battinfo.entities import cell_spec_identity_seed, stable_uid  # noqa: E402
from battinfo.namespace import parse_record_iri  # noqa: E402

VECTORS_PATH = ROOT / "docs" / "_static" / "identifier-test-vectors.json"
CELL_SPEC_PATHS = ("engine", "ws", "save", "save_record", "publication")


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
            "Identity seeds and the uids BattINFO mints from them (IDENTIFIER_POLICY.md 5.1). Each vector gives "
            "the fields of a cell-spec case in tests/test_golden_iris.py, the seed section 5.2 builds from them and "
            "the uid of the IRI every minting path gives the case."
        ),
        "vectors": vectors,
    }


def test_vector_file_matches_the_golden_table() -> None:
    published = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    assert published == build_vectors(), (
        f"{VECTORS_PATH.relative_to(ROOT).as_posix()} differs from tests/test_golden_iris.py; "
        "write it again with `uv run python tests/test_identifier_test_vectors.py`"
    )


def test_each_seed_mints_its_uid() -> None:
    published = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    assert published["vectors"]
    for vector in published["vectors"]:
        assert stable_uid(vector["seed"]) == vector["uid"], vector["case"]


if __name__ == "__main__":
    text = json.dumps(build_vectors(), indent=2, ensure_ascii=False) + "\n"
    VECTORS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {VECTORS_PATH.relative_to(ROOT).as_posix()}")
