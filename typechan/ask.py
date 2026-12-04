"""Sends standard input to an AI service that speaks OpenAI's protocol and prints the answer.

rewrite.py copies this file to the user's data folder, where the Fcitx 5 addon runs it
with the system's Python. So it uses nothing but the standard library.
"""

import json
import sys
import urllib.error
import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take the key along to another server."""

    def redirect_request(self, *args):
        return None


def ask(config: dict, text: str) -> str:
    effort = config.get("thinking", "none")
    body = {
        "model": config["model"],
        "messages": [{"role": "user", "content": text}],
        # Thinking counts too.
        "max_tokens": 4000 if effort == "none" else 24000,
        "reasoning_effort": effort,
        "reasoning": {"exclude": True},
    }
    try:
        answer = _post(config, body)
    except urllib.error.HTTPError as e:
        # Some models cannot turn it off, others cannot think.
        if e.code != 400:
            raise
        del body["reasoning_effort"]
        answer = _post(config, body)
    return answer["choices"][0]["message"]["content"] or ""


def _post(config: dict, body: dict) -> dict:
    request = urllib.request.Request(
        config["url"].rstrip("/") + "/chat/completions",
        json.dumps(body).encode(),
        {
            "Authorization": f"Bearer {config['key']}",
            "Content-Type": "application/json",
            "User-Agent": "TypeChan",
        },
    )
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=120) as response:
        return json.load(response)


def _reason(error: urllib.error.HTTPError) -> str:
    known = {
        401: "The API key is wrong",
        402: "The account has no balance left",
        429: "Too many requests, wait a moment",
    }
    if error.code in known:
        return known[error.code]
    try:
        return str(json.load(error)["error"]["message"])[:200]
    except (ValueError, KeyError, TypeError, OSError):
        return f"The service answered with error {error.code}"


def main() -> int:
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            config = json.load(f)
        print(ask(config, sys.stdin.buffer.read().decode()))
        return 0
    except urllib.error.HTTPError as e:
        problem = _reason(e)
    except urllib.error.URLError as e:
        problem = f"Cannot reach the service: {e.reason}"
    except OSError as e:
        problem = f"Cannot reach the service: {e}"
    except (ValueError, KeyError, IndexError, TypeError):
        problem = "The service's answer makes no sense"
    print("ERROR:", problem)
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
