"""Forward one model's chat completions to one provider, and add the provider key on the way.

An agent that runs code must not share a container with a provider key. It calls this proxy, which
runs in its own container and holds the key. Everything else is refused: other paths, other models,
streaming, and request fields outside FIELDS, because some providers accept fields that select a
different model. Each request writes one JSON line to the log, without message content.

Settings: MODEL_PROXY_UPSTREAM (base URL, to which /chat/completions is added), MODEL_PROXY_MODEL,
MODEL_PROXY_KEY, MODEL_PROXY_TIMEOUT (seconds without data from the provider, default 600) and
MODEL_PROXY_LOG (a file to append to, default standard output).
"""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROUTE = "/v1/chat/completions"
FIELDS = {
    "model",
    "messages",
    "tools",
    "tool_choice",
    "max_tokens",
    "max_completion_tokens",
    "temperature",
    "reasoning_effort",
    "stream",
}
MAX_BODY_BYTES = 32 * 1024 * 1024
_log_lock = threading.Lock()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the key to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)


def read_settings(env):
    settings = {
        name: env.get("MODEL_PROXY_" + name.upper(), "").strip()
        for name in ("upstream", "model", "key")
    }
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise ValueError(f"settings are missing: {', '.join(missing)}")
    url = urlsplit(settings["upstream"])
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
    ):
        raise ValueError(
            "the upstream must be a plain http(s) URL without credentials or a query"
        )
    settings["upstream"] = settings["upstream"].rstrip("/") + "/chat/completions"
    settings["timeout"] = float(env.get("MODEL_PROXY_TIMEOUT") or 600)
    if not 0 < settings["timeout"] < float("inf"):
        raise ValueError("the timeout must be a positive number of seconds")
    return settings


def refusal(body, model):
    """Return (status, reason) for a request that must not be forwarded, else None."""
    if not isinstance(body, dict):
        return 400, "the body must be a JSON object"
    if body.get("model") != model:
        return 403, "this model is not allowed"
    extra = sorted(set(body) - FIELDS)
    if extra:
        return 400, f"fields not allowed: {', '.join(extra)[:200]}"
    if body.get("stream"):
        return 400, "streaming is not supported"
    return None


class ModelProxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    settings = {}
    log_file = sys.stdout

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, b"{}")
        else:
            self.fail(404, f"only POST {ROUTE} is available")

    def do_POST(self):
        started = time.monotonic()
        row = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            self.handle_completion(row)
        except (BrokenPipeError, ConnectionResetError):
            row["client_disconnected"] = True
            self.close_connection = True
        finally:
            row["seconds"] = round(time.monotonic() - started, 3)
            with _log_lock:
                print(json.dumps(row), file=self.log_file, flush=True)

    def handle_completion(self, row):
        if self.path != ROUTE:
            return self.fail(404, f"only POST {ROUTE} is available", row)
        try:
            length = int(self.headers["Content-Length"])
        except (TypeError, ValueError):
            return self.fail(411, "Content-Length is required", row)
        if not 0 <= length <= MAX_BODY_BYTES:
            return self.fail(413, "the request is too large", row)
        raw = self.rfile.read(length)
        try:
            # Forward what was checked, not the original bytes: with a repeated key, the
            # provider's parser could pick a different value than this one.
            body = json.loads(raw)
            raw = json.dumps(body).encode()
        except (ValueError, RecursionError):
            body = None
        refused = refusal(body, self.settings["model"])
        if refused:
            return self.fail(*refused, row)
        self.forward(raw, row)

    def forward(self, raw, row):
        key = self.settings["key"]
        # Only these headers leave. Anything the agent sent as Authorization is dropped.
        request = urllib.request.Request(
            self.settings["upstream"],
            raw,
            {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "assetopsbench-model-proxy",
            },
        )
        headers = {}
        try:
            with _opener.open(request, timeout=self.settings["timeout"]) as response:
                status, data = response.status, response.read()
        except urllib.error.HTTPError as error:
            if 300 <= error.code < 400:
                return self.fail(502, "the provider sent a redirect", row)
            status, data = error.code, error.read()
            if error.headers.get("Retry-After"):
                headers["Retry-After"] = error.headers["Retry-After"]
        except TimeoutError:
            return self.fail(504, "the provider did not answer in time", row)
        except OSError as error:
            if isinstance(getattr(error, "reason", None), TimeoutError):
                return self.fail(504, "the provider could not be reached in time", row)
            return self.fail(502, "the provider could not be reached", row)
        # An error message may quote the key.
        data = data.replace(key.encode(), b"[REDACTED]")
        row["status"] = status
        try:
            answer = json.loads(data)
            row["usage"] = answer.get("usage")
            row["finish_reasons"] = [c.get("finish_reason") for c in answer["choices"]]
        except (ValueError, AttributeError, KeyError, TypeError):
            pass
        self.reply(status, data, headers)

    def fail(self, status, reason, row=None):
        if row is not None:
            row.update(status=status, reason=reason)
        # The request body may be unread, so this connection cannot be used again.
        self.close_connection = True
        error = {"message": f"model proxy: {reason}", "type": "model_proxy_error"}
        self.reply(status, json.dumps({"error": error}).encode())

    def reply(self, status, data, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def make_server(settings, address=("0.0.0.0", 8080), log_file=None):
    attributes = {"settings": settings, "log_file": log_file or sys.stdout}
    handler = type("ConfiguredModelProxy", (ModelProxy,), attributes)
    return ThreadingHTTPServer(address, handler)


if __name__ == "__main__":
    log_path = os.environ.get("MODEL_PROXY_LOG")
    try:
        log = open(log_path, "a", encoding="utf-8") if log_path else sys.stdout
        server = make_server(read_settings(os.environ), log_file=log)
    except (OSError, ValueError) as problem:
        raise SystemExit(f"model proxy: {problem}") from None
    server.serve_forever()
