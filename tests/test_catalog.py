import contextlib
import hashlib
import http.server
import importlib.machinery
import importlib.util
import io
import json
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from PIL import Image
from test_ssf import V1, make_zip, skin_files

from typechan import TypeChanError, catalog, paths
from typechan.cli import main

ROOT = Path(__file__).resolve().parent.parent
URL = "https://skins.example/store/catalog.json"
SKIN = b"Skin not really"


def entry(**changes):
    return {
        "id": "night-garden", "name": "夜の庭　改", "author": "A", "tags": ["dark"],
        "preview": "skins/night-garden/preview.png", "download": "skins/night-garden/theme.ssf",
        "sha256": hashlib.sha256(SKIN).hexdigest(), "size": len(SKIN), "license": "MIT",
        "source": "https://example.org/x", "animated": False,
    } | changes  # fmt: skip


def dump(*entries, version=1):
    return json.dumps({"catalog_version": version, "skins": entries}).encode()


# Format


def test_parse_makes_urls_absolute():
    (skin,) = catalog.parse(dump(entry()), URL)
    assert skin["download"] == "https://skins.example/store/skins/night-garden/theme.ssf"
    assert skin["name"] == "夜の庭　改"
    # The app passes parsed entries back to download.
    assert catalog._check_entry(skin, URL) == skin


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "../x"}, {"id": "x\n"}, {"id": "X"}, {"id": ""}, {"id": 1}, {"id": "-x"},
        {"name": "\x1b[2J"}, {"name": "a‮b"}, {"name": " "}, {"name": "x" * 81}, {"name": None},
        {"name": "\ud800"}, {"tags": "dark"}, {"tags": [1]}, {"tags": ["x"] * 11}, {"license": ""},
        {"sha256": "A" * 64}, {"sha256": "0" * 63}, {"size": 0}, {"size": True}, {"size": 1.5},
        {"size": catalog.MAX_SKIN_BYTES + 1}, {"animated": 0}, {"source": "javascript:alert(1)"},
        {"source": "http://example.org/"}, {"extra": 1}, {"download": 5},
        {"download": "http://skins.example/x.ssf"}, {"download": "https://evil.example/x.ssf"},
        {"download": "//evil.example/x.ssf"}, {"download": "https://skins.example:444/x.ssf"},
        {"download": "https://skins.example@evil.example/"}, {"download": "file:///etc/passwd"},
        {"download": "https://skins.example\\@evil.example/"}, {"download": "https://["},
        {"preview": "https://evil.example/p.png"}, {"preview": "a b.png"},
    ],
)  # fmt: skip
def test_parse_rejects_bad_entry(changes):
    with pytest.raises(TypeChanError):
        catalog.parse(dump(entry(**changes)), URL)


@pytest.mark.parametrize(
    "data",
    [
        b"", b"\xff", b"[]", b"{}", b'{"catalog_version": 1}', b"[" * 200_000, dump(1), dump([]),
        dump(version=2), dump(version=True), dump(version="1"), dump(entry(), entry()),
        dump({k: v for k, v in entry().items() if k != "sha256"}),
    ],
    ids=range(13),
)  # fmt: skip
def test_parse_rejects_bad_catalog(data):
    with pytest.raises(TypeChanError):
        catalog.parse(data, URL)


# Network, over real TLS on localhost


@pytest.fixture(scope="session")
def certificate(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("needs openssl to make a test certificate")
    folder = tmp_path_factory.mktemp("tls")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
         "-keyout", folder / "key.pem", "-out", folder / "cert.pem"],
        check=True, capture_output=True,
    )  # fmt: skip
    return folder


@pytest.fixture
def server(certificate, monkeypatch):
    """server.files maps a path to its content, or to a URL to redirect to."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            found = httpd.files.get(self.path)
            self.send_response(302 if isinstance(found, str) else 200 if found is not None else 404)
            if isinstance(found, str):
                self.send_header("Location", found)
            self.end_headers()
            if isinstance(found, bytes):
                self.wfile.write(found)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate / "cert.pem", certificate / "key.pem")
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    httpd.files = {}
    httpd.base = f"https://localhost:{httpd.server_port}"
    httpd.catalog = f"{httpd.base}/catalog.json"
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate / "cert.pem"))
    monkeypatch.setenv("no_proxy", "*")
    thread = threading.Thread(target=httpd.serve_forever, args=(0.01,))
    thread.start()
    httpd.stop = lambda: (httpd.shutdown(), thread.join(), httpd.server_close())
    yield httpd
    httpd.stop()


@pytest.fixture
def installed(monkeypatch):
    """Stand-in for typechan.skins. Records what it was given."""
    calls = []

    def install(path, layout):
        calls.append((path, path.read_bytes(), layout))
        return "theme-id"

    module = types.ModuleType("typechan.skins")
    module.__spec__ = importlib.machinery.ModuleSpec("typechan.skins", None)  # for find_spec
    module.install, module.register = install, lambda subparsers: None
    monkeypatch.setitem(sys.modules, "typechan.skins", module)
    monkeypatch.setattr("typechan.skins", module, raising=False)
    return calls


def test_fetch_then_offline(server):
    server.files["/catalog.json"] = dump(entry())
    online = catalog.fetch(server.catalog)
    assert online["offline"] is None
    server.stop()
    offline = catalog.fetch(server.catalog)
    assert offline["skins"] == online["skins"]
    assert "cannot download" in offline["offline"]
    with pytest.raises(TypeChanError, match="cannot download"):
        catalog.fetch(f"{server.base}/other.json")


def test_bad_catalog_is_an_error_and_keeps_the_saved_copy(server):
    server.files["/catalog.json"] = dump(entry())
    catalog.fetch(server.catalog)
    server.files["/catalog.json"] = b"{}"
    with pytest.raises(TypeChanError, match="not a catalog"):
        catalog.fetch(server.catalog)
    del server.files["/catalog.json"]
    result = catalog.fetch(server.catalog)
    assert result["skins"] and "404" in result["offline"]


def test_unknown_certificate_is_refused(server, monkeypatch):
    server.files["/catalog.json"] = dump()
    monkeypatch.delenv("SSL_CERT_FILE")
    with pytest.raises(TypeChanError, match="CERTIFICATE_VERIFY_FAILED"):
        catalog.fetch(server.catalog)


def test_redirects_stay_on_the_server(server):
    server.files |= {"/catalog.json": "/moved.json", "/moved.json": dump()}
    assert catalog.fetch(server.catalog)["skins"] == []
    for target in ("http://localhost/x", "https://evil.example/x", "file:///etc/passwd"):
        server.files["/moved.json"] = target
        with pytest.raises(TypeChanError):
            catalog._get(server.catalog, 100)


@pytest.mark.parametrize("url", ["http://localhost/c.json", "file:///etc/passwd", "ftp://x/y", ""])
def test_only_https(url):
    with pytest.raises(TypeChanError, match="https"):
        catalog.fetch(url)
    with pytest.raises(TypeChanError, match="https"):
        catalog.add_source(url)


def test_size_cap_and_total_time(server, monkeypatch):
    server.files["/x"] = b"x" * 1001
    with pytest.raises(TypeChanError, match="larger"):
        catalog._get(f"{server.base}/x", 1000)
    assert len(catalog._get(f"{server.base}/x", 1001)) == 1001
    monkeypatch.setattr(catalog, "TOTAL_TIMEOUT", -1)
    with pytest.raises(TypeChanError, match="too long"):
        catalog._get(f"{server.base}/x", 1001)


def test_slow_headers_end_at_the_time_limit(monkeypatch):
    """Each byte arrives in time, but the headers never end."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        stop = threading.Event()

        def drip():
            connection, _ = listener.accept()
            with connection, contextlib.suppress(OSError):
                connection.sendall(b"HTTP/1.1 200 OK\r\nX: ")
                while not stop.wait(0.01):
                    connection.sendall(b"x")

        thread = threading.Thread(target=drip)
        thread.start()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/"
        monkeypatch.setattr(catalog, "_origin", lambda url: None)  # TLS would hide the headers
        monkeypatch.setattr(catalog, "TOTAL_TIMEOUT", 0.3)
        start = time.monotonic()
        with pytest.raises(TypeChanError, match="too long"):
            catalog._get(url, 1000)
        assert time.monotonic() - start < 2
        stop.set()
        thread.join()


def test_download_and_install(server, installed):
    server.files["/skins/night-garden/theme.ssf"] = SKIN
    assert catalog.install(entry(), catalog.download(entry(), server.catalog)) == "theme-id"
    ((path, data, layout),) = installed
    assert (path.name, data, layout) == ("night-garden.ssf", SKIN, "vertical")
    assert not path.parent.exists()


@pytest.mark.parametrize("served", [SKIN[:-1], SKIN[:-1] + b"!", SKIN + b"!", b""])
def test_download_refuses_a_different_file(server, served):
    server.files["/skins/night-garden/theme.ssf"] = served
    with pytest.raises(TypeChanError):
        catalog.download(entry(), server.catalog)


def test_preview(server, tmp_path):
    path = tmp_path / "p.png"
    for size, ok in (((20, 10), True), ((catalog.MAX_PREVIEW_SIDE + 1, 1), False)):
        Image.new("RGB", size).save(path)
        server.files["/skins/night-garden/preview.png"] = path.read_bytes()
        if ok:
            assert catalog.fetch_preview(entry(), server.catalog) == path.read_bytes()
        else:
            with pytest.raises(TypeChanError, match="usable"):
                catalog.fetch_preview(entry(), server.catalog)
    server.files["/skins/night-garden/preview.png"] = b""
    with pytest.raises(TypeChanError, match="usable"):
        catalog.fetch_preview(entry(), server.catalog)


# Sources and commands


def test_sources():
    assert catalog.sources() == []
    catalog.add_source(URL)
    catalog.add_source(URL)
    assert catalog.sources() == [URL]
    catalog.remove_source(URL)
    assert catalog.sources() == []
    with pytest.raises(TypeChanError):
        catalog.remove_source(URL)


def test_damaged_sources_file_is_not_overwritten():
    path = paths.typechan_config_dir() / "sources.json"
    path.parent.mkdir()
    for text in ("{", "{}", '["http://x/"]', "[1]"):
        path.write_text(text)
        with pytest.raises(TypeChanError, match="sources.json"):
            catalog.add_source(URL)
        assert path.read_text() == text


def test_cli(server, installed, capsys):
    server.files |= {"/catalog.json": dump(entry()), "/skins/night-garden/theme.ssf": SKIN}
    server.files["/b.json"] = server.files["/catalog.json"]
    assert main(["store", "list"]) == 1
    assert "no catalogs yet" in capsys.readouterr().err

    assert main(["store", "source", "add", server.catalog]) == 0
    assert "does not review" in capsys.readouterr().err
    assert main(["store", "source", "list"]) == 0
    assert capsys.readouterr().out == server.catalog + "\n"
    assert main(["store", "list"]) == 0
    assert "night-garden  夜の庭" in capsys.readouterr().out
    assert main(["store", "install", "nope"]) == 1
    assert main(["store", "install", "night-garden"]) == 0
    assert "theme-id" in capsys.readouterr().out

    main(["store", "source", "add", f"{server.base}/b.json"])
    assert main(["store", "install", "night-garden"]) == 1
    assert "--source" in capsys.readouterr().err
    assert main(["store", "install", "night-garden", "--source", server.catalog]) == 0
    assert len(installed) == 2

    # One broken catalog does not hide the others.
    server.files["/b.json"] = b"{}"
    assert main(["store", "list"]) == 1
    assert "night-garden" in capsys.readouterr().out
    assert main(["store", "source", "remove", f"{server.base}/b.json"]) == 0
    assert catalog.sources() == [server.catalog]


# catalog/build.py


@pytest.fixture
def build(monkeypatch):
    spec = importlib.util.spec_from_file_location("catalog_build", ROOT / "catalog/build.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", sys.path[:])
    spec.loader.exec_module(module)
    module.real_render = module.render
    monkeypatch.setattr(module, "render", lambda skin, preview: preview.write_bytes(b"PNG"))
    return module


@pytest.fixture
def skin(tmp_path):
    folder = tmp_path / "skins/night-garden"
    folder.mkdir(parents=True)
    write_meta(folder)
    (folder / "theme.ssf").write_bytes(SKIN)
    return folder


def write_meta(folder, **changes):
    fields = ("name", "author", "tags", "license", "source", "animated")
    meta = {k: v for k, v in entry().items() if k in fields} | changes
    (folder / "meta.json").write_text(json.dumps(meta))


def test_build_output_is_what_the_client_reads(build, skin, tmp_path):
    out = tmp_path / "site"
    assert build.build(skin.parent, out) == 0
    assert catalog.parse((out / "catalog.json").read_bytes(), URL) == catalog.parse(dump(entry()), URL)
    assert (out / entry()["download"]).read_bytes() == SKIN
    assert (out / entry()["preview"]).read_bytes() == b"PNG"
    assert {p.name for p in out.iterdir()} == {"catalog.json", "skins"}
    with pytest.raises(TypeChanError, match="already exists"):
        build.build(skin.parent, out)


def test_build_without_skins(build, tmp_path):
    assert build.build(tmp_path / "none", tmp_path / "site") == 0
    assert catalog.parse((tmp_path / "site/catalog.json").read_bytes(), URL) == []


def link_skin(folder):
    (folder / "theme.ssf").rename(folder.parent.parent / "t.ssf")
    (folder / "theme.ssf").symlink_to(folder.parent.parent / "t.ssf")


@pytest.mark.parametrize(
    "damage, message",
    [
        (lambda f: write_meta(f, license="CC-BY-NC-4.0"), "licence"),
        (lambda f: write_meta(f, license=["MIT"]), "licence"),
        (lambda f: write_meta(f, id="other"), "exactly these fields"),
        (lambda f: write_meta(f, name="\x1b[2J"), "printable"),
        (lambda f: (f / "meta.json").write_text("["), "JSON"),
        (lambda f: (f / "meta.json").write_text(" " * 20_000), "larger"),
        (lambda f: (f / "theme.ssf").write_bytes(b""), "size"),
        (lambda f: (f / "theme.ssf").unlink(), "expected exactly"),
        (lambda f: (f / "run.sh").touch(), "expected exactly"),
        (lambda f: (f / "preview.png").touch(), "expected exactly"),  # it is drawn here
        (link_skin, "regular file"),
        (lambda f: f.rename(f.with_name("Bad_Id")), "id must"),
        (lambda f: (f.parent / "stray.txt").touch(), "only skin folders"),
        (lambda f: (f.parent / "link").symlink_to(f), "only skin folders"),
    ],
)
def test_build_rejects(build, skin, tmp_path, capsys, damage, message):
    damage(skin)
    assert build.build(skin.parent, tmp_path / "site") == 1
    assert not (tmp_path / "site").exists()
    assert re.search(message, capsys.readouterr().err)


def test_build_refuses_a_skin_the_app_cannot_import(build, skin, tmp_path):
    with pytest.raises(TypeChanError, match="cannot be imported: this skin file is damaged"):
        build.real_render(skin / "theme.ssf", tmp_path / "p.png")


@pytest.mark.parametrize("margin", [20, 4096])
def test_build_draws_the_preview_from_the_skin(build, skin, tmp_path, monkeypatch, margin):
    pytest.importorskip("PySide6")
    monkeypatch.setattr(build, "render", build.real_render)
    scheme = V1.replace("12,5,16,16", ",".join([str(margin)] * 4))
    (skin / "theme.ssf").write_bytes(make_zip(skin_files(scheme)))
    assert build.build(skin.parent, tmp_path / "site") == 0
    (found,) = catalog.parse((tmp_path / "site/catalog.json").read_bytes(), URL)
    png = (tmp_path / "site" / entry()["preview"]).read_bytes()
    monkeypatch.setattr(catalog, "_get", lambda url, limit: png)
    assert catalog.fetch_preview(found, URL) == png  # within the app's limits
    with Image.open(io.BytesIO(png)) as image:
        assert max(image.size) == 1024 if margin > 999 else image.width < image.height < 1024
        colors = {color[:3] for _, color in image.convert("RGBA").getcolors(1 << 20)}
    # The background, the first candidate and the reading.
    assert {(10, 20, 30), (255, 0, 0), (17, 34, 51)} <= colors
