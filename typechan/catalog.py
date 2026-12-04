"""Skin store client. A catalog, and everything it points to, is untrusted."""

import argparse
import contextlib
import hashlib
import http.client
import json
import re
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

from typechan import TypeChanError, __version__, files, paths

CATALOG_VERSION = 1
MAX_CATALOG_BYTES = 5 * 1024 * 1024
MAX_SKIN_BYTES = 20 * 1024 * 1024
MAX_PREVIEW_BYTES = 1024 * 1024
MAX_PREVIEW_SIDE = 1024
SOCKET_TIMEOUT = 20
TOTAL_TIMEOUT = 300

THIRD_PARTY_WARNING = (
    "TypeChan does not review this catalog. Its owner chooses the skins in it and can see "
    "your IP address when you browse it. Only add catalogs you trust."
)

ENTRY_KEYS = {
    "id", "name", "author", "tags", "preview", "download",
    "sha256", "size", "license", "source", "animated",
}  # fmt: skip
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
# Narrow on purpose: no user:password@, backslashes, spaces or non-ASCII hosts.
_URL = re.compile(r"https://([A-Za-z0-9.-]+)(?::([0-9]{1,5}))?(?:/[!-\[\]-~]*)?")


class _NetworkError(TypeChanError):
    """The server could not be reached or did not answer with the file."""


# Catalog format


def parse(data: bytes, catalog_url: str) -> list[dict]:
    """Check a whole catalog.json and return its skins, with absolute URLs."""
    _origin(catalog_url)
    try:
        catalog = json.loads(data)
    except (ValueError, RecursionError) as e:
        raise TypeChanError(f"{catalog_url} is not a catalog: it is not valid JSON") from e
    if not isinstance(catalog, dict) or "catalog_version" not in catalog:
        raise TypeChanError(f"{catalog_url} is not a catalog")
    version = catalog["catalog_version"]
    if type(version) is not int or version != CATALOG_VERSION:
        raise TypeChanError(
            f"{catalog_url} has catalog version {version!r:.20}, but this TypeChan reads "
            f"version {CATALOG_VERSION}"
        )
    if catalog.keys() != {"catalog_version", "skins"} or not isinstance(catalog["skins"], list):
        raise TypeChanError(f"{catalog_url} is not a catalog: expected only a list of skins")
    skins, seen = [], set()
    for i, entry in enumerate(catalog["skins"]):
        try:
            skins.append(_check_entry(entry, catalog_url))
            if entry["id"] in seen:
                raise TypeChanError("the id is used twice")
        except TypeChanError as e:
            name = entry.get("id") if isinstance(entry, dict) else None
            raise TypeChanError(
                f"{catalog_url}: skin {i + 1} ({name!r:.70}) is invalid: {e}"
            ) from e
        seen.add(entry["id"])
    return skins


def _check_entry(entry: object, catalog_url: str) -> dict:
    if not isinstance(entry, dict):
        raise TypeChanError("it is not an object")
    if entry.keys() != ENTRY_KEYS:
        raise TypeChanError(f"missing or unknown fields: {sorted(entry.keys() ^ ENTRY_KEYS)!r:.200}")
    if not isinstance(entry["id"], str) or not _ID.fullmatch(entry["id"]):
        raise TypeChanError("id must be 1 to 64 of a-z, 0-9 and -, and not start with -")
    _check_text("name", entry["name"], 80)
    _check_text("author", entry["author"], 80)
    _check_text("license", entry["license"], 40)
    tags = entry["tags"]
    if not isinstance(tags, list) or len(tags) > 10:
        raise TypeChanError("tags must be a list of at most 10")
    for tag in tags:
        _check_text("each tag", tag, 30)
    if not isinstance(entry["sha256"], str) or not _SHA256.fullmatch(entry["sha256"]):
        raise TypeChanError("sha256 must be 64 lowercase hex digits")
    if type(entry["size"]) is not int or not 0 < entry["size"] <= MAX_SKIN_BYTES:
        raise TypeChanError(f"size must be 1 to {MAX_SKIN_BYTES} bytes")
    if type(entry["animated"]) is not bool:
        raise TypeChanError("animated must be true or false")
    _origin(entry["source"])
    return entry | {key: _same_origin(entry[key], catalog_url) for key in ("preview", "download")}


def _check_text(field: str, value: object, limit: int) -> None:
    # Control characters could rewrite the terminal, and bidi marks could fake a
    # name. U+3000 is the normal Japanese space, which isprintable() rejects.
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or not value.replace("　", " ").isprintable()
    ):
        raise TypeChanError(f"{field} must be 1 to {limit} printable characters")


def _origin(url: object) -> tuple[str, int]:
    match = _URL.fullmatch(url) if isinstance(url, str) and len(url) <= 500 else None
    if not match:
        raise TypeChanError(f"not a plain https:// address: {url!r:.200}")
    return match[1].lower(), int(match[2] or 443)


def _same_origin(url: object, catalog_url: str) -> str:
    if not isinstance(url, str):
        raise TypeChanError("preview and download must be addresses")
    try:
        url = urljoin(catalog_url, url)
    except ValueError as e:
        raise TypeChanError(f"not an address: {url!r:.200}") from e
    if _origin(url) != _origin(catalog_url):
        raise TypeChanError(f"{url} is not on the catalog's own server")
    return url


# Network


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _origin(newurl) != _origin(req.full_url):
            raise TypeChanError(f"{req.full_url} redirects to another server: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url: str, limit: int) -> bytes:
    _origin(url)
    result: list[bytes | Exception] = []

    def work() -> None:
        try:
            result.append(_download(url, limit))
        except Exception as e:
            result.append(e)

    # On its own thread, because a server can also drag out the handshake and
    # the headers, where urllib has no limit for the whole.
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(TOTAL_TIMEOUT)
    if not result:
        raise _NetworkError(f"cannot download {url}: it took too long")
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]


def _download(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": f"TypeChan/{__version__}"})
    deadline = time.monotonic() + TOTAL_TIMEOUT
    data = bytearray()
    try:
        opener = urllib.request.build_opener(_Redirects)
        with opener.open(request, timeout=SOCKET_TIMEOUT) as response:
            # read1, because read would wait for a full block from a slow server
            while chunk := response.read1(65536):
                data += chunk
                if len(data) > limit:
                    raise TypeChanError(f"{url} is larger than {limit} bytes")
                if time.monotonic() > deadline:
                    raise TimeoutError("the download took too long")
    # ValueError: a host name that cannot be encoded
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise _NetworkError(f"cannot download {url}: {e}") from e
    return bytes(data)


def fetch(url: str) -> dict:
    """Return {"skins": [...], "offline": None}.

    If the server cannot be reached but an earlier fetch worked, the skins are
    from that one and "offline" is the reason as text.
    """
    _origin(url)
    cache = paths.typechan_cache_dir() / "catalogs" / f"{hashlib.sha256(url.encode()).hexdigest()}.json"
    try:
        data = _get(url, MAX_CATALOG_BYTES)
    except _NetworkError as e:
        try:
            return {"skins": parse(cache.read_bytes(), url), "offline": str(e)}
        except (OSError, TypeChanError):
            raise e from None
    skins = parse(data, url)
    with contextlib.suppress(TypeChanError):  # a full disk must not block browsing
        files.atomic_write(cache, data)
    return {"skins": skins, "offline": None}


def fetch_preview(entry: dict, catalog_url: str) -> bytes:
    """Return the preview as PNG data, small enough to decode safely."""
    data = _get(_check_entry(entry, catalog_url)["preview"], MAX_PREVIEW_BYTES)
    width, height = (int.from_bytes(data[i : i + 4]) for i in (16, 20))
    if (
        data[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
        or not 0 < width <= MAX_PREVIEW_SIDE
        or not 0 < height <= MAX_PREVIEW_SIDE
    ):
        raise TypeChanError(f"the preview of {entry['id']} is not a usable PNG image")
    return data


def download(entry: dict, catalog_url: str) -> bytes:
    """Download one skin and check that it is the one in the catalog."""
    entry = _check_entry(entry, catalog_url)
    data = _get(entry["download"], entry["size"])
    if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise TypeChanError(f"{entry['id']} was not installed: the file differs from the catalog")
    return data


def install(entry: dict, data: bytes) -> str:
    """Import a skin from download(). Returns the theme id."""
    from typechan import skins

    with tempfile.TemporaryDirectory(prefix="typechan-") as folder:
        path = Path(folder) / f"{entry['id']}.ssf"
        files.atomic_write(path, data)
        return skins.install(path, layout="vertical")


# Sources


def _sources_file() -> Path:
    return paths.typechan_config_dir() / "sources.json"


def sources() -> list[str]:
    """The catalog URLs the user added. There is no built-in one yet."""
    path = _sources_file()
    try:
        urls = json.loads(path.read_bytes())
        if not isinstance(urls, list):
            raise ValueError("not a list")
        for url in urls:
            _origin(url)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError, TypeChanError) as e:
        raise TypeChanError(f"cannot read {path}: {e}. Fix or delete it.") from e
    return urls


def add_source(url: str) -> None:
    """Show THIRD_PARTY_WARNING to the user when calling this."""
    _origin(url)
    urls = sources()
    if url not in urls:
        files.atomic_write(_sources_file(), json.dumps([*urls, url], indent=2) + "\n")


def remove_source(url: str) -> None:
    urls = sources()
    if url not in urls:
        raise TypeChanError(f"{url} is not in the list of catalogs")
    urls.remove(url)
    files.atomic_write(_sources_file(), json.dumps(urls, indent=2) + "\n")


# Commands


def register(subparsers) -> None:
    store = subparsers.add_parser("store", help="browse and install skins from online catalogs")
    actions = store.add_subparsers(metavar="ACTION", required=True)

    p = actions.add_parser("list", help="show the skins in your catalogs")
    p.set_defaults(func=_cmd_list)

    p = actions.add_parser("install", help="download and import a skin")
    p.add_argument("id", help="skin id, as shown by 'store list'")
    p.add_argument("--source", metavar="URL", help="use only this one of your catalogs")
    p.set_defaults(func=_cmd_install)

    source = actions.add_parser("source", help="manage your catalogs")
    source_actions = source.add_subparsers(metavar="ACTION", required=True)
    p = source_actions.add_parser("list", help="show your catalogs")
    p.set_defaults(func=_cmd_source_list)
    p = source_actions.add_parser("add", help="add a catalog")
    p.add_argument("url", help="https:// address of a catalog.json")
    p.set_defaults(func=_cmd_source_add)
    p = source_actions.add_parser("remove", help="remove a catalog")
    p.add_argument("url")
    p.set_defaults(func=_cmd_source_remove)


def _fetch_all(urls: list[str]) -> tuple[dict[str, list[dict]], bool]:
    """Fetch each catalog. One that fails is reported and does not stop the others."""
    if not urls:
        raise TypeChanError("no catalogs yet. Add one with: typechan store source add URL")
    found, failed = {}, False
    for url in urls:
        try:
            catalog = fetch(url)
        except TypeChanError as e:
            print("typechan:", e, file=sys.stderr)
            failed = True
            continue
        if catalog["offline"]:
            print(f"typechan: showing the saved copy: {catalog['offline']}", file=sys.stderr)
        found[url] = catalog["skins"]
    return found, failed


def _cmd_list(args: argparse.Namespace) -> int:
    found, failed = _fetch_all(sources())
    for url, skins in found.items():
        print(url)
        for s in skins:
            details = [s["license"], *(["animated"] if s["animated"] else []), *s["tags"]]
            print(f"  {s['id']}  {s['name']} by {s['author']}  ({', '.join(details)})")
        if not skins:
            print("  (no skins)")
    return int(failed)


def _cmd_install(args: argparse.Namespace) -> int:
    urls = sources()
    if args.source:
        if args.source not in urls:
            raise TypeChanError(f"{args.source} is not in the list of catalogs")
        urls = [args.source]
    found, _ = _fetch_all(urls)
    matches = [(s, url) for url, skins in found.items() for s in skins if s["id"] == args.id]
    if not matches:
        raise TypeChanError(f"no skin called {args.id!r} in your catalogs")
    if len(matches) > 1:
        where = ", ".join(url for _, url in matches)
        raise TypeChanError(f"{args.id} is in several catalogs, so add --source URL: {where}")
    entry, url = matches[0]
    print(f"Installed theme {install(entry, download(entry, url))}")
    return 0


def _cmd_source_list(args: argparse.Namespace) -> None:
    for url in sources():
        print(url)


def _cmd_source_add(args: argparse.Namespace) -> None:
    add_source(args.url)
    print(f"Added {args.url}")
    print("Warning:", THIRD_PARTY_WARNING, file=sys.stderr)


def _cmd_source_remove(args: argparse.Namespace) -> None:
    remove_source(args.url)
    print(f"Removed {args.url}")
