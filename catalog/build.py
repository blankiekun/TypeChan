"""Check every skin in catalog/skins and write the static site.

    python catalog/build.py OUT

Submitted files are untrusted: run this without secrets or write access.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from typechan import TypeChanError, catalog  # noqa: E402

# Licences that allow sharing and adapting, because importing a skin changes it.
LICENSES = {
    "CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "CC-BY-SA-3.0", "CC-BY-SA-4.0",
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause",
    "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later",
}  # fmt: skip
META_KEYS = {"name", "author", "tags", "license", "source", "animated"}
LIMITS = {
    "meta.json": 16 * 1024,
    "theme.ssf": catalog.MAX_SKIN_BYTES,
}


def check_skin(folder: Path, preview: Path) -> dict:
    """Draw the preview and return the catalog entry, or raise TypeChanError."""
    # A link could publish a file from the build machine.
    if folder.is_symlink() or not folder.is_dir():
        raise TypeChanError("only skin folders belong here")
    names = {p.name for p in folder.iterdir()}
    if names != LIMITS.keys():
        raise TypeChanError(f"expected exactly {sorted(LIMITS)}, found {sorted(names)}")
    for name, limit in LIMITS.items():
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise TypeChanError(f"{name} is not a regular file")
        if path.stat().st_size > limit:
            raise TypeChanError(f"{name} is larger than {limit} bytes")

    try:
        meta = json.loads((folder / "meta.json").read_bytes())
    except (ValueError, RecursionError) as e:
        raise TypeChanError(f"meta.json is not valid JSON: {e}") from e
    if not isinstance(meta, dict) or meta.keys() != META_KEYS:
        raise TypeChanError(f"meta.json must have exactly these fields: {sorted(META_KEYS)}")
    if not isinstance(meta["license"], str) or meta["license"] not in LICENSES:
        raise TypeChanError(f"the licence must be one of {sorted(LICENSES)}")

    skin = (folder / "theme.ssf").read_bytes()
    entry = meta | {
        "id": folder.name,
        "preview": f"skins/{folder.name}/preview.png",
        "download": f"skins/{folder.name}/theme.ssf",
        "sha256": hashlib.sha256(skin).hexdigest(),
        "size": len(skin),
    }
    # The app's own check, so nothing is published that the app would refuse.
    catalog.parse(to_json([entry]), "https://catalog.invalid/catalog.json")
    render(folder / "theme.ssf", preview)
    return entry


def render(skin: Path, preview: Path) -> None:
    """Import the skin as a user would, in a throwaway home and with a time limit, and draw it."""
    with tempfile.TemporaryDirectory(prefix="typechan-build-") as home:
        env = {
            "HOME": home, "PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(ROOT),
            "QT_QPA_PLATFORM": "offscreen",
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={home}/no-bus",
        }  # fmt: skip
        try:
            result = subprocess.run(
                [sys.executable, str(ROOT / "catalog/render.py"), skin.resolve(), preview.resolve()],
                cwd=home, env=env, timeout=120, capture_output=True, text=True, errors="replace",
            )  # fmt: skip
        except subprocess.TimeoutExpired as e:
            raise TypeChanError("theme.ssf took too long to import") from e
        if result.returncode:
            raise TypeChanError(f"theme.ssf cannot be imported: {result.stderr.strip()[-500:]}")


def to_json(entries: list[dict]) -> bytes:
    data = {"catalog_version": catalog.CATALOG_VERSION, "skins": entries}
    return (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode()


def build(skins: Path, out: Path) -> int:
    """Write the site to out. Returns the number of bad skins; with any, nothing is written."""
    if out.exists():
        raise TypeChanError(f"{out} already exists")
    with tempfile.TemporaryDirectory(prefix="typechan-site-") as tmp:
        site = Path(tmp, "site")
        site.mkdir()
        entries, bad = [], 0
        for folder in sorted(skins.iterdir()) if skins.exists() else []:
            try:
                target = site / "skins" / folder.name
                target.mkdir(parents=True)
                entries.append(check_skin(folder, target / "preview.png"))
                shutil.copyfile(folder / "theme.ssf", target / "theme.ssf")
            except TypeChanError as e:
                # One line, because GitHub runs commands it finds at the start of a log line.
                print(f"{folder.name!r}:", " ".join(str(e).split()), file=sys.stderr)
                bad += 1
        if bad:
            return bad
        data = to_json(entries)
        if len(data) > catalog.MAX_CATALOG_BYTES:
            raise TypeChanError("catalog.json is larger than the app accepts")
        (site / "catalog.json").write_bytes(data)
        shutil.copytree(site, out)
    print(f"{len(entries)} skins written to {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check the skins and write the catalog site.")
    parser.add_argument("out", type=Path, help="folder to create")
    try:
        sys.exit(1 if build(ROOT / "catalog/skins", parser.parse_args().out) else 0)
    except TypeChanError as e:
        sys.exit(f"build.py: {e}")
