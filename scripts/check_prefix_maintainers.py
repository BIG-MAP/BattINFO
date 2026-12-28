"""Check that a listed maintainer of each publisher prefix stands behind a pull request that changes it.

The maintainers of a prefix are listed in ``def/{prefix}/README.md``. A pull
request changes a prefix when it changes a file under ``def/{prefix}/`` or the
entry of the prefix in ``src/battinfo/data/namespace/prefixes.json``. For each
prefix it changes, this checks that its author is one of the maintainers, or
that one of them has approved its newest commit. A prefix without a list, such
as one the pull request adds, needs a maintainer of 1000, BattINFO's own.

The lists are read from the checkout the script runs in, which
``.github/workflows/prefix-maintainers.yml`` makes the default branch, never
the pull request. So nobody passes by adding their own name in the same pull
request, and no code of the pull request runs. What the pull request changes
is read from the GitHub API with the ``gh`` command.

Usage::

    python scripts/check_prefix_maintainers.py OWNER/REPOSITORY NUMBER

The exit status is 0 when the check passes and 1 when it fails.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_def_vocabularies import DEF_DIR, PREFIX_RE, README_FILE, listed_maintainers  # noqa: E402

REGISTER = "src/battinfo/data/namespace/prefixes.json"
#: BattINFO's own prefix, whose maintainers answer for a prefix that has no list.
BATTINFO_PREFIX = "1000"
_IN_PREFIX = re.compile(rf"def/({PREFIX_RE.pattern})/")


def changed_entries(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    """The prefixes whose register entry differs between the registers *before* and *after*."""
    old, new = ({entry["prefix"]: entry for entry in register["prefixes"]} for register in (before, after))
    return {prefix for prefix in old.keys() | new.keys() if old.get(prefix) != new.get(prefix)}


def prefixes_of(paths: Iterable[str]) -> set[str]:
    """The prefixes whose folder under def/ holds one of the repository paths *paths*."""
    return {found[1] for path in paths if (found := _IN_PREFIX.match(path))}


def approvers(reviews: Iterable[dict[str, Any]], head: str) -> set[str]:
    """The logins, in lower case, whose last verdict among *reviews*, oldest first, approves the commit *head*."""
    verdicts: dict[str, bool] = {}
    for review in reviews:
        if review["user"] is not None and review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            verdicts[review["user"]["login"].lower()] = review["state"] == "APPROVED" and review["commit_id"] == head
    return {login for login, approves in verdicts.items() if approves}


def maintainers_of(prefix: str, def_dir: Path = DEF_DIR) -> set[str]:
    """The GitHub usernames, in lower case, listed for *prefix* under *def_dir*; empty when it has no list."""
    readme = def_dir / prefix / README_FILE
    if not readme.is_file():
        return set()
    return {login.lower() for login in listed_maintainers(readme.read_text(encoding="utf-8"))[0]}


def unapproved(prefixes: Iterable[str], people: set[str], def_dir: Path = DEF_DIR) -> list[str]:
    """One line for each of *prefixes* that no login in *people*, the author and the approvers, may change."""
    problems = []
    for prefix in sorted(prefixes):
        listed = maintainers_of(prefix, def_dir)
        whose = f"prefix {prefix}"
        if not listed:
            listed = maintainers_of(BATTINFO_PREFIX, def_dir)
            whose = f"prefix {BATTINFO_PREFIX}, since {prefix} has no list on the default branch"
        if not listed & people:
            names = ", ".join(sorted(listed)) or "nobody is listed"
            problems.append(
                f"prefix {prefix} is changed without a maintainer of {whose}: one of them ({names}) opens the "
                "pull request or approves its newest commit"
            )
    return problems


def _api(path: str, *, pages: bool = False) -> Any:
    command = ["gh", "api", *(["--paginate", "--slurp"] if pages else []), path]
    answer = json.loads(subprocess.run(command, stdout=subprocess.PIPE, check=True, encoding="utf-8").stdout)
    return [item for page in answer for item in page] if pages else answer


def _register(repository: str, commit: str) -> dict[str, Any]:
    answer = _api(f"repos/{repository}/contents/{REGISTER}?ref={commit}")
    return json.loads(base64.b64decode(answer["content"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("repository", metavar="OWNER/REPOSITORY")
    parser.add_argument("number", type=int, metavar="NUMBER")
    args = parser.parse_args(argv)
    pull = f"repos/{args.repository}/pulls/{args.number}"
    request = _api(pull)
    files = _api(f"{pull}/files?per_page=100", pages=True)
    if len(files) != request["changed_files"]:
        print(f"GitHub lists {len(files)} of the {request['changed_files']} changed files", file=sys.stderr)
        return 1
    head = request["head"]["sha"]
    paths = {file[key] for file in files for key in ("filename", "previous_filename") if key in file}
    prefixes = prefixes_of(paths)
    if REGISTER in paths:
        base = request["base"]["sha"]
        fork = _api(f"repos/{args.repository}/compare/{base}...{head}?per_page=1")["merge_base_commit"]["sha"]
        prefixes |= changed_entries(_register(args.repository, fork), _register(args.repository, head))
    people = approvers(_api(f"{pull}/reviews?per_page=100", pages=True), head)
    if request["user"] is not None:
        people.add(request["user"]["login"].lower())
    problems = unapproved(prefixes, people)
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    print(f"Maintainers stand behind the change to: {', '.join(sorted(prefixes)) or 'no prefix'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
