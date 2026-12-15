"""Shared cross-module utility helpers.

Single home for the tiny helpers that were previously copy-pasted across
modules (``api``, ``bundle``, ``publication``, ``local_workspace``,
``workspace_state``, ``_workspace``, ``ingest``, ``runtime``, ``ws``,
``interop.battdat``, ``transform.json_to_jsonld``): path coercion, file
URIs and URL segments, UTC timestamps, file hashing, media types, and
citation/DOI normalization.
"""

from __future__ import annotations

import hashlib
import math
import mimetypes
import numbers
import os
import re
import warnings
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import quote, unquote, urlparse, urlsplit

PathLike = str | Path


def require_extra(module_name: str, extra: str, feature: str):
    """Import and return *module_name*, or raise a teaching ImportError naming the fix.

    Single home for the optional-dependency error message so the wording cannot
    drift between call sites::

        pd = require_extra("pandas", "tabular", "convert_csv() reads tabular data files")

    On failure raises::

        ImportError: convert_csv() reads tabular data files and needs the
        [tabular] extra: pip install battinfo[tabular]
    """
    import importlib

    try:
        return importlib.import_module(module_name)
    except ImportError as exc:
        raise ImportError(f"{feature} and needs the [{extra}] extra: pip install battinfo[{extra}]") from exc


def unix_to_iso(ts: int | float | str | None, *, what: str = "a timestamp") -> str | None:
    """An ISO 8601 UTC datetime for a Unix time in seconds.

    A string of digits is read as seconds, unless it has the length of an ISO
    date written without hyphens (``2026``, ``202602``, ``2026053``,
    ``20260222``). That and any other string is returned as it is: a time a
    record gives in ISO 8601 (a deviation's ``occurred_at`` may be one) needs
    no conversion. A number no date can be made of, such as a time in milliseconds (past the year 9999 as seconds),
    gives ``None`` with a warning that names *what* it is, so a graph leaves
    the time out rather than the record that holds it. Validation under the
    strict policy reports such a time (``semantic.timestamp_out_of_range``).
    """
    if ts is None or isinstance(ts, bool):
        return None
    if isinstance(ts, str):
        text = ts.strip()
        if not text.isdecimal() or len(text) in (4, 6, 7, 8):
            return text or None
        ts = int(text)
    try:
        moment = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=ts)
    except (OverflowError, ValueError):
        warnings.warn(
            f"{what} = {ts!r} is out of range as a Unix time in seconds (is it in milliseconds?), so it is left out.",
            stacklevel=2,
        )
        return None
    except TypeError:
        warnings.warn(
            f"{what} = {ts!r} is neither a Unix time nor an ISO 8601 string, so it is left out.",
            stacklevel=2,
        )
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# XSD takes an offset up to 14:00.
_XSD_DATE_TIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))?", re.ASCII
)
_XSD_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


def time_literal(value: int | float | str | None, *, what: str = "a timestamp") -> dict[str, str] | str | None:
    """A record's time as a typed JSON-LD literal, for the PROV and Dublin Core terms.

    A Unix time, or an ISO 8601 string with a time of day, gives an
    ``xsd:dateTime``, and a plain ISO date an ``xsd:date``, so a query can
    compare them. Any other string is returned as it is rather than typed as
    something it is not. ``None`` when there is no time to state (see
    :func:`unix_to_iso`).

    The schema.org terms beside these take :func:`unix_to_iso`: schema.org
    readers expect the ISO text itself.
    """
    text = unix_to_iso(value, what=what)
    if text is None:
        return None
    for pattern, datatype in ((_XSD_DATE_TIME_RE, "xsd:dateTime"), (_XSD_DATE_RE, "xsd:date")):
        if pattern.fullmatch(text):
            try:
                datetime.fromisoformat(text)
            except ValueError:
                return text
            return {"@type": datatype, "@value": text}
    return text


# The processing extra brings the BDF converter (PyPI name ``batterydf``, import
# name ``bdf``), the readers behind the file formats ``ws.convert()``
# auto-detects, and the plotting libraries.
CONVERTER_INSTALL_HINT = 'Run: pip install "battinfo[processing]"'

_DOI_URL_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/(10\.\S+)$", re.IGNORECASE)
_DOI_LITERAL_RE = re.compile(r"^(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)$")

# An ORCID iD is four groups of four digits; the last character is a checksum, a digit or X.
_ORCID_ID_RE = re.compile(r"[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]")
_ORCID_HOSTS = frozenset({"orcid.org", "www.orcid.org"})


def _as_path(path: PathLike) -> Path:
    return path if isinstance(path, Path) else Path(path)


_WINDOWS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")


def is_local_location(value: object) -> bool:
    """True when *value* names a place on the local file system, not on the network.

    A ``file:`` URI, a Windows drive or UNC path, and a string with no URL
    scheme at all (an absolute or relative path) are local. ``https://...``
    and every other URL scheme are not.
    """
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    if _WINDOWS_PATH_RE.match(text) or text.startswith("\\\\"):
        return True
    return urlparse(text).scheme.lower() in ("", "file")


def is_file_uri(value: object) -> bool:
    """True for a ``file:`` URI, in any letter case."""
    return isinstance(value, str) and urlparse(value.strip()).scheme.lower() == "file"


# A drive letter where a file: URI has a host (file://C:/x) or starts its path
# (/C:/x, or /C|/x in the oldest form).
_URI_DRIVE_RE = re.compile(r"^[A-Za-z][:|]$")
_URI_DRIVE_PATH_RE = re.compile(r"^/[A-Za-z][:|](?=[/\\]|$)")


def _file_uri_path_text(uri: str) -> str:
    """The path a ``file:`` URI names, as text with ``/`` separators, percent-decoded.

    The one reading of a file URI, so that every caller agrees on it:

    - ``file://server/share/x.csv`` and ``file:////server/share/x.csv`` name
      the network path ``//server/share/x.csv``: the host is kept.
    - ``file://localhost/C:/x.csv``, ``file:///C:/x.csv`` and ``file://C:/x.csv``
      name ``C:/x.csv``: ``localhost`` is this computer, and the ``/`` in
      front of a drive letter is dropped.
    - ``file:///tmp/x.csv`` names ``/tmp/x.csv``.
    """
    parsed = urlparse(uri.strip())
    host, path = unquote(parsed.netloc), unquote(parsed.path)
    if host.lower() == "localhost":
        host = ""
    elif _URI_DRIVE_RE.fullmatch(host):
        host, path = "", f"/{host[0]}:{path}"
    if host:
        return f"//{host}{path}"
    if path.startswith("//"):
        return "//" + path.lstrip("/")
    if _URI_DRIVE_PATH_RE.match(path):
        return f"{path[1]}:{path[3:]}"
    return path


def file_uri_to_path(url: str) -> Path:
    """The path a ``file:`` URI, or a plain path string, names, read from the text alone.

    A file URI is read as :func:`_file_uri_path_text` describes: a network
    host is kept (``file://server/share/x`` is ``\\\\server\\share\\x`` on
    Windows), ``localhost`` is dropped and so is the ``/`` before a drive
    letter, and percent-escapes are decoded. Anything else is taken as a path.
    Nothing here touches the file system.
    """
    return Path(location_text(url))


def location_text(location: str) -> str:
    """The path a ``file:`` URI, or a plain path string, names, as text, before :mod:`pathlib` reads it.

    Pathlib's reading of a run of separators at the start differs between
    Python versions (3.11 on Windows folds three into one), so a check that
    must not depend on it, such as :func:`network_host`, reads this text.
    """
    text = location.strip()
    return _file_uri_path_text(text) if is_file_uri(text) else text


#: Characters a URL path segment may carry as they are, besides letters,
#: digits and ``-._~`` (RFC 3986 ``pchar``). ``/`` is escaped so that a name
#: stays one segment, and so is ``:``, so that a relative reference such as
#: an RO-Crate ``@id`` cannot be read as a URL scheme.
_URL_SEGMENT_SAFE = "!$&'()*+,;=@"


def url_segment(name: str) -> str:
    """*name* percent-encoded as one URL path segment.

    Every file name that goes into a URL goes through here, so a space, ``#``,
    ``?``, ``%``, ``/``, ``:`` and every non-ASCII character (as UTF-8) are
    escaped: ``Cell 01 #3.csv`` becomes ``Cell%2001%20%233.csv``. Zenodo
    decodes the path and stores the name itself, so the raw name is the one to
    match files by and to show.
    """
    return quote(name, safe=_URL_SEGMENT_SAFE)


# File name endings and media types of archives that bundle files together. A
# single compressed file (``cycling.csv.gz``) is still the file itself, so
# ``.gz`` on its own is not among them.
ARCHIVE_SUFFIXES = (
    ".zip",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz",
    ".tbz2",
    ".tar.xz",
    ".txz",
    ".tar.zst",
    ".tzst",
    ".7z",
    ".rar",
)
ARCHIVE_MEDIA_TYPES = frozenset(
    {
        "application/zip",
        "application/x-zip-compressed",
        "application/x-tar",
        "application/x-gtar",
        "application/x-7z-compressed",
        "application/vnd.rar",
        "application/x-rar-compressed",
        # Format labels, which encoding_format also takes.
        "zip",
        "tar",
        "7z",
        "rar",
    }
)


def archive_named_by(location: object) -> str | None:
    """The name of the archive a URL downloads, or ``None`` when it names no archive.

    The query and fragment do not count, so ``.../files/data.zip#C01.csv``
    names ``data.zip``. Zenodo's API serves a file at ``.../files/<name>/content``,
    so a last segment ``content`` gives way to the one before it. The endpoints
    that zip a whole record or repository on request count too, under the
    name of the endpoint: Zenodo's ``.../files-archive``, GitHub's
    ``.../zipball/<ref>`` and ``.../tarball/<ref>``, and Mendeley Data's
    ``public-api/zip/...``.
    """
    if not isinstance(location, str) or not location.strip():
        return None
    try:
        path = urlsplit(location.strip()).path
    except ValueError:
        return None
    segments = path.rstrip("/").split("/")
    if len(segments) > 1 and segments[-1] == "content":
        segments.pop()
    name = unquote(segments[-1])
    if name.lower().endswith(ARCHIVE_SUFFIXES):
        return name
    if name == "files-archive":
        return name
    for endpoint in ("zipball", "tarball"):
        if endpoint in segments[-2:] and "repos" in segments:
            return endpoint
    if "public-api" in segments and "zip" in segments:
        return "zip"
    return None


def is_archive_media_type(media_type: object) -> bool:
    """Whether *media_type* is that of an archive (``application/zip`` and the like), ignoring parameters."""
    return isinstance(media_type, str) and media_type.split(";", 1)[0].strip().lower() in ARCHIVE_MEDIA_TYPES


def local_path(value: object) -> Path | None:
    """The file-system path a local location names, or ``None`` for a remote URL.

    Accepts a :class:`~pathlib.Path`, a ``file:`` URI or a plain path string.
    """
    if isinstance(value, Path):
        return value
    if not is_local_location(value):
        return None
    return file_uri_to_path(str(value))


def network_host(path: PathLike) -> str | None:
    """The computer a network path names (``//server/share/x`` or ``\\\\server\\share\\x``), else ``None``.

    Read from the text alone. A Windows device path (``\\\\?\\C:\\x``) starts
    the same way and gives ``"?"``.
    """
    text = str(path).replace("\\", "/")
    if not text.startswith("//"):
        return None
    return text.lstrip("/").split("/", 1)[0]


def has_parent_reference(path: PathLike) -> bool:
    """True when a part of *path* goes up a folder: ``..``, or a name Windows reads as one (``.. ``).

    Parts are split on ``/`` and ``\\`` alike. A part made only of dots and
    spaces, with two dots or more, counts.
    """
    return any(part.count(".") >= 2 and not part.strip(". ") for part in re.split(r"[\\/]", str(path)))


def lexical_key(path: PathLike) -> str:
    """*path* normalised from its text alone (``normpath``, then the case the OS compares in).

    Two spellings of one absolute path, such as ``C:/Data/x.csv`` and
    ``c:\\data\\x.csv`` on Windows, get one key. Symbolic links are not
    followed, and nothing touches the file system.
    """
    return os.path.normcase(os.path.normpath(str(path)))


def lexically_within(path: PathLike, root: PathLike) -> bool:
    """True when *path* is *root* or lies under it, read from the text of both alone.

    Both should be absolute. A path that goes up a folder (see
    :func:`has_parent_reference`) is compared after ``normpath`` folds the
    ``..`` away; callers that must not trust such a path check for it first.
    """
    inner, outer = lexical_key(path), lexical_key(root)
    if inner == outer:
        return True
    return inner.startswith(outer if outer.endswith(os.sep) else outer + os.sep)


#: Record fields that say where a file or its source can be downloaded. A
#: registry must not receive a local path in any of them (see local_file_references).
LOCATION_FIELDS = frozenset({"access_url", "content_url", "download_url", "source_url", "record_url"})
#: Record fields that may name a file by its name or a relative path (a source
#: file, an artifact's locator inside a deposit), but never by an absolute path
#: on the submitter's computer.
PATH_FIELDS = frozenset({"source_file", "locator"})


def is_absolute_local_path(value: object) -> bool:
    """True for a ``file:`` URI or an absolute file-system path (drive, UNC or ``/`` root).

    A bare file name or a relative path is not absolute, and neither is a URL
    with any other scheme.
    """
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    if _WINDOWS_PATH_RE.match(text) or text.startswith(("\\", "/")):
        return True
    return urlparse(text).scheme.lower() == "file"


def local_file_references(node: object, path: str = "") -> list[tuple[str, str]]:
    """``(field path, value)`` for every field in *node* that names a file on this computer.

    Walks a record (or a whole submission envelope) and reports each
    ``access_url``, ``content_url``, ``download_url``, ``source_url`` and
    ``record_url`` holding a ``file:`` URI or a plain path, wherever it sits
    (``dataset.distributions[0].content_url``, ``provenance.source_url``, ...),
    and each ``source_file`` or artifact ``locator`` holding an absolute path or
    a ``file:`` URI (a file name or a relative path there is fine).
    """
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            if key in LOCATION_FIELDS and isinstance(value, str):
                if is_local_location(value):
                    found.append((child, value))
            elif key in PATH_FIELDS and isinstance(value, str):
                if is_absolute_local_path(value):
                    found.append((child, value))
            else:
                found.extend(local_file_references(value, child))
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            found.extend(local_file_references(item, f"{path}[{index}]"))
    return found


def local_files_message(offenders: list[tuple[str, list[tuple[str, str]]]]) -> str:
    """The refusal message for records that would publish local file paths to a registry."""
    lines = [
        f"Refusing to send {len(offenders)} record(s) to the registry: they point at files "
        "on this computer, which nobody else can download."
    ]
    for label, fields in offenders:
        lines.append(f"  {label}")
        lines.extend(f"    {field}: {value}" for field, value in fields)
    lines.append(
        "Nothing was sent. Deposit the data files first, for example with ws.zenodo(), so the "
        "records carry https URLs, then submit again. Only for a local test registry, pass "
        "allow_local_files=True."
    )
    if any(field.rsplit(".", 1)[-1] in PATH_FIELDS for _, fields in offenders for field, _ in fields):
        lines.append(
            "A source_file or an artifact locator names the file by its name or by its path "
            "inside the workspace, not by its absolute path on this computer."
        )
    return "\n".join(lines)


def path_name(path: PathLike) -> str:
    """The last component of *path*, split on ``/`` and ``\\`` alike so it is the same on every OS."""
    return PureWindowsPath(str(path)).name


def path_tail(path: PathLike) -> str:
    """The folder and name of *path* (``run1/data.csv``), in POSIX form on every OS.

    Just the name when the path has no named parent (``data.csv``, ``C:\\data.csv``).
    """
    pure = PureWindowsPath(str(path))
    parent = pure.parent.name
    return f"{parent}/{pure.name}" if parent not in ("", ".", "..") else pure.name


def workspace_layout_root(records_root: PathLike) -> Path | None:
    """The workspace folder that owns *records_root*, when it is a workspace records folder.

    ``battinfo.workspace(root)`` keeps its records in ``<root>/.battinfo/records``
    (``<root>/.battinfo/records/examples`` in a pre-0.8 workspace); for either
    this returns ``<root>``. Any other folder returns ``None``.
    """
    path = _as_path(records_root)
    for parent in (path.parent, path.parent.parent):
        if parent.name == ".battinfo":
            return parent.parent
    return None


def workspace_references_root(records_root: PathLike) -> Path | None:
    """Where the workspace owning *records_root* keeps copies of published records it references.

    ``<root>/.battinfo/references/<kind>/`` holds read-only copies of records a
    workspace resolved in the registry (a cell referenced by IRI, a cell spec
    from a search hit). Reference validation against the workspace's records
    folder reads them too; they are never saved over or submitted.
    """
    root = workspace_layout_root(records_root)
    return root / ".battinfo" / "references" if root is not None else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _now_unix() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def is_real_number(value: object) -> bool:
    """True for a finite real number that is not a bool.

    Python ints and floats count, and so does any other ``numbers.Real``
    (numpy scalars among them), as JSON Schema's number type counts them.
    These are the only values a quantity's ``value`` holds, and the only ones
    the emitters write as ``hasNumberValue``. Text belongs in ``value_text``.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return False
    if isinstance(value, numbers.Integral):
        return True  # math.isfinite() overflows on an int too large for a float
    return math.isfinite(value)


# Plain decimal notation with ASCII digits, as JSON writes numbers, with an
# optional sign and surrounding spaces. "2,5", "1_000", "0x10", "nan" and "inf" are text.
_NUMBER_TEXT_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)


def number_from_text(text: str) -> int | float | None:
    """The number a numeric string spells, or None when the string is text.

    ``"2.5"`` gives 2.5, ``" 3 "`` gives 3 (an int when there is no decimal
    point or exponent) and ``"1e-3"`` gives 0.001. ``"2.5 V"``, ``"n/a"``,
    ``"2,5"`` and a number too large for a float give None.
    """
    stripped = text.strip()
    if not _NUMBER_TEXT_RE.fullmatch(stripped):
        return None
    try:
        if not any(mark in stripped for mark in ".eE"):
            return int(stripped)
        number = float(stripped)
    except ValueError:  # more digits than int() reads
        return None
    return number if math.isfinite(number) else None


def jsonld_literal(value: Any) -> Any:
    """The value of a typed JSON-LD literal (``{"@value": ..., "@type": ...}``), else *value*."""
    return value.get("@value") if isinstance(value, Mapping) else value


def jsonld_text(value: Any) -> str | None:
    """The text of a JSON-LD string value (plain, typed, or a list of them, joined by '; ')."""
    items = value if isinstance(value, list) else [value]
    texts = [text for item in items if isinstance(text := jsonld_literal(item), str) and text.strip()]
    return "; ".join(texts) or None


def is_dataset_series(additional_type: object) -> bool:
    """True when a dataset's ``additional_type`` marks it as a dcat:DatasetSeries.

    The marker is the exact string ``"DatasetSeries"`` (DCAT 3 declares
    dcat:DatasetSeries a subclass of dcat:Dataset, so a series is an ordinary
    dataset record flavored by this value — not a separate record type).
    """
    if isinstance(additional_type, str):
        return additional_type == "DatasetSeries"
    if isinstance(additional_type, (list, tuple)):
        return any(item == "DatasetSeries" for item in additional_type)
    return False


# The parquet media type, as IANA registered it in 2024. Records written before
# battinfo used it hold ``application/x-parquet``, which IANA lists as its
# deprecated alias.
PARQUET_MEDIA_TYPE = "application/vnd.apache.parquet"
PARQUET_MEDIA_TYPE_ALIAS = "application/x-parquet"
_MEDIA_TYPE_ALIASES = {PARQUET_MEDIA_TYPE_ALIAS: PARQUET_MEDIA_TYPE}

# Media types by file suffix, ahead of the table Python ships. The module-level
# :func:`mimetypes.guess_type` also reads the platform's own table (on Windows the
# registry, which can give ``application/vnd.ms-excel`` for ``.csv``), so its
# answers differ between computers; :data:`_PYTHON_MEDIA_TYPES` holds Python's alone.
EXTENSION_MEDIA_TYPE_MAP = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".jsonld": "application/ld+json",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".h5": "application/x-hdf5",
    ".hdf5": "application/x-hdf5",
    ".parquet": PARQUET_MEDIA_TYPE,
}
_PYTHON_MEDIA_TYPES = mimetypes.MimeTypes()


def file_media_type(name: str | None) -> str | None:
    """The media type of a file by its name: :data:`EXTENSION_MEDIA_TYPE_MAP`, else Python's table, else ``None``."""
    if not name:
        return None
    suffix = Path(name).suffix.lower()
    if suffix in EXTENSION_MEDIA_TYPE_MAP:
        return EXTENSION_MEDIA_TYPE_MAP[suffix]
    guessed, _ = _PYTHON_MEDIA_TYPES.guess_type(name)
    return guessed


def registered_media_type(media_type: str) -> str:
    """*media_type* as a graph states it: a deprecated alias becomes the registered type.

    A saved record keeps the media type it was saved with; every emitter writes
    it through this, so no published graph carries ``application/x-parquet``, nor
    an IANA IRI built from it.
    """
    return _MEDIA_TYPE_ALIASES.get(media_type.strip().lower(), media_type)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def orcid_id(value: object) -> str | None:
    """The ORCID iD that *value* names, such as ``0000-0002-1825-0097``, or ``None`` when it names none.

    *value* is an iD or the URL of one. A URL counts when its scheme is http or https, its host is ``orcid.org`` or ``www.orcid.org`` and its path is one iD; ``orcid.org/0000-0002-1825-0097``, with no scheme, counts as well. The host is read by parsing the URL, never by looking for ``orcid.org`` in the text, so ``https://evil.example/orcid.org/0000-0002-1825-0097`` names no ORCID. Neither does a URL on any other host (``sandbox.orcid.org`` included) or one with a user name, a port, a query or a fragment.

    Letter case, white space around the value and a closing slash do not matter. The iD comes back with a capital X.
    """
    if not isinstance(value, str):
        return None
    text = value.strip().rstrip("/")
    if not text.isprintable() or any(mark in text for mark in " ?#"):
        return None
    candidate = text
    if "/" in text:
        try:
            parts = urlsplit(text if "://" in text else f"https://{text}")
        except ValueError:
            return None
        # The whole authority has to be the host, so a user name or a port never passes.
        if parts.scheme not in ("http", "https") or parts.netloc.lower() not in _ORCID_HOSTS:
            return None
        candidate = parts.path.removeprefix("/")
    match = _ORCID_ID_RE.fullmatch(candidate.upper())
    return match[0] if match is not None else None


def require_orcid_id(value: object) -> str:
    """The ORCID iD that the text of *value* names (:func:`orcid_id`); ``ValueError`` when it names none.

    ``ws.contributor()``, a deposit's ``creators=`` and the ``orcid`` of a dataset's person all refuse a value through this function, so the error reads the same wherever an ORCID is given.
    """
    orcid = orcid_id(str(value))
    if orcid is None:
        raise ValueError(
            f"invalid ORCID iD: {value!r}. Expected 0000-0002-1825-0097 (or the full https://orcid.org/… URL)."
        )
    return orcid


def _citation_doi_from_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    match = _DOI_URL_RE.match(value.strip())
    if match is None:
        return None
    return match.group(1)


def _citation_url_value(citation: object = None, citation_doi: object = None) -> str | None:
    if isinstance(citation, str):
        normalized = citation.strip()
        if not normalized:
            return None
        extracted = _citation_doi_from_url(normalized)
        if extracted is not None:
            return f"https://doi.org/{extracted}"
        if _DOI_LITERAL_RE.fullmatch(normalized):
            return f"https://doi.org/{normalized}"
        return normalized
    if isinstance(citation_doi, str):
        normalized = citation_doi.strip()
        if not normalized:
            return None
        extracted = _citation_doi_from_url(normalized)
        if extracted is not None:
            return f"https://doi.org/{extracted}"
        return f"https://doi.org/{normalized}"
    return None
