import io
import json
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from typechan import TypeChanError, ask, paths, rewrite, translate
from typechan.cli import main


@pytest.fixture
def service():
    """A stand-in for NanoGPT. Put (status, body) into answers; requests has what it got."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.requests.append((self.path, self.headers["Authorization"], body))
            status, answer = server.answers.pop(0)
            self.send_response(status)
            if status == 302:
                self.send_header("Location", f"http://127.0.0.1:{server.server_port}/elsewhere")
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.requests, server.answers = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def answer(text):
    return 200, {"choices": [{"message": {"content": text}}]}


def run(service, text="直して"):
    """What the addon does."""
    rewrite.use_nanogpt("sk-nano-1", "some/model")
    file = paths.typechan_config_dir() / "ai.json"
    url = f"http://127.0.0.1:{service.server_port}/v1"
    file.write_text(json.dumps(json.loads(file.read_text()) | {"url": url}))
    command = translate.load().rewrite_command
    result = subprocess.run(command, input=text.encode(), capture_output=True, timeout=20)
    return result.returncode, result.stdout.decode()


def test_asks_the_service(service):
    service.answers = [answer("TEXT: はい")]
    assert run(service) == (0, "TEXT: はい\n")
    ((path, key, body),) = service.requests
    assert (path, key) == ("/v1/chat/completions", "Bearer sk-nano-1")
    assert body["model"] == "some/model"
    assert body["messages"] == [{"role": "user", "content": "直して"}]


def test_thinking(service):
    assert rewrite.load()["thinking"] == "none"
    rewrite.use_nanogpt("k", "", "high")
    assert translate.load().timeout >= 90
    service.answers = [answer("はい")]
    file = paths.typechan_config_dir() / "ai.json"
    config = json.loads(file.read_text()) | {"url": f"http://127.0.0.1:{service.server_port}"}
    assert ask.ask(config, "x") == "はい"
    body = service.requests[0][2]
    assert body["reasoning_effort"] == "high" and body["reasoning"] == {"exclude": True}
    with pytest.raises(TypeChanError):
        rewrite.use_nanogpt("k", "", "very")


def test_models_that_must_think(service):
    service.answers = [(400, {}), answer("はい")]
    assert run(service) == (0, "はい\n")
    assert "reasoning_effort" not in service.requests[1][2]


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (401, {}, "key is wrong"),
        (402, {}, "no balance"),
        (404, {"error": {"message": "No such model"}}, "No such model"),
        (500, [], "error 500"),
        (200, {"choices": []}, "makes no sense"),
        (302, {}, "error 302"),
    ],
)
def test_problems_are_explained(service, status, body, message):
    service.answers = [(status, body)]
    code, output = run(service)
    assert code == 1 and output.startswith("ERROR: ") and message in output
    assert len(service.requests) == 1  # the key never follows a redirect


def test_the_key_is_private(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("sk-nano-secret\n"))
    assert main(["rewrite", "set", "--nanogpt"]) == 0
    assert "secret" not in capsys.readouterr().out
    file = paths.typechan_config_dir() / "ai.json"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert "secret" not in translate.config_file().read_text()
    assert rewrite.uses_nanogpt(translate.load())
    assert rewrite.load()["model"] == rewrite.MODEL
    for bad in ("", "two words", "キー", "a\nb"):
        with pytest.raises(TypeChanError):
            rewrite.use_nanogpt(bad, "")


def test_own_command_off_and_hotkey():
    assert main(["translate", "set", "cat"]) == 0
    assert main(["rewrite", "set", "--hotkey", "Super+r", "--", "tr", "--delete", "a"]) == 0
    settings = translate.load()
    assert settings.rewrite_command[1:] == ["--delete", "a"]
    assert settings.rewrite_hotkeys == ["Super+r"] and settings.command
    assert main(["rewrite", "set", "--hotkey", "Control+Alt+J"]) == 1  # translating has it
    assert main(["rewrite", "set", "--off"]) == 0
    assert not translate.load().rewrite_command and translate.load().command
