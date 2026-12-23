"""Model proxy rules, against a loopback provider. No Docker, real provider or real key."""

import http.client
import importlib.util
import io
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "runtime/model_proxy/proxy.py"
spec = importlib.util.spec_from_file_location("model_proxy", SOURCE)
proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxy)

KEY = "synthetic-provider-key"  # pragma: allowlist secret -- synthetic test fixture
REQUEST = {
    "model": "example/model",
    "messages": [{"role": "user", "content": "private words"}],
    "max_tokens": 50,
}
ANSWER = {
    "choices": [{"finish_reason": "stop", "message": {"content": "private answer"}}],
    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
}


@contextmanager
def serving(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class Setup:
    """One proxy in front of one provider whose next answer a test can change."""

    def __init__(self):
        self.received = []
        self.answer = (200, {}, json.dumps(ANSWER).encode())
        self.delay = 0
        self.log = io.StringIO()

    def call(self, body, path=proxy.ROUTE, headers=None, method="POST"):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        connection.request(method, path, data, headers or {})
        response = connection.getresponse()
        result = response.status, response.read(), response.headers
        connection.close()
        return result

    def rows(self, count):
        """Log lines are written after the reply, so wait for them briefly."""
        deadline = time.monotonic() + 5
        while self.log.getvalue().count("\n") < count and time.monotonic() < deadline:
            time.sleep(0.01)
        return [json.loads(line) for line in self.log.getvalue().splitlines()]


@pytest.fixture
def setup():
    state = Setup()

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            state.received.append((self.path, dict(self.headers), json.loads(data)))
            time.sleep(state.delay)
            status, headers, content = state.answer
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args):
            pass

    with serving(ThreadingHTTPServer(("127.0.0.1", 0), Provider)) as provider_port:
        state.settings = proxy.read_settings(
            {
                "MODEL_PROXY_UPSTREAM": f"http://127.0.0.1:{provider_port}/base/v1/",
                "MODEL_PROXY_MODEL": "example/model",
                "MODEL_PROXY_KEY": KEY,
                "MODEL_PROXY_TIMEOUT": "0.5",
            }
        )
        server = proxy.make_server(state.settings, ("127.0.0.1", 0), state.log)
        with serving(server) as state.port:
            yield state


def test_adds_the_key_and_drops_the_agents_headers(setup):
    sent = {"Authorization": "Bearer unused", "X-Agent": "1"}
    status, data, _ = setup.call(REQUEST, headers=sent)
    path, headers, body = setup.received[0]
    assert (status, json.loads(data)) == (200, ANSWER)
    assert (path, body) == ("/base/v1/chat/completions", REQUEST)
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert "X-Agent" not in headers


@pytest.mark.parametrize(
    ("body", "path", "status"),
    [
        (REQUEST, "/v1/embeddings", 404),
        (REQUEST, proxy.ROUTE + "?model=other", 404),
        (b"not json", proxy.ROUTE, 400),
        ([], proxy.ROUTE, 400),
        ({**REQUEST, "model": "other/model"}, proxy.ROUTE, 403),
        ({**REQUEST, "models": ["other/model"]}, proxy.ROUTE, 400),
        ({**REQUEST, "stream": True}, proxy.ROUTE, 400),
    ],
)
def test_refused_requests_never_reach_the_provider(setup, body, path, status):
    assert setup.call(body, path)[0] == status
    assert setup.received == []


def test_a_repeated_key_cannot_select_another_model(setup):
    raw = b'{"model": "other/model", "messages": [], "model": "example/model"}'
    assert setup.call(raw)[0] == 200
    assert setup.received[0][2]["model"] == "example/model"


def test_only_health_answers_get(setup):
    assert setup.call(b"", "/health", method="GET")[0] == 200
    assert setup.call(b"", "/v1/models", method="GET")[0] == 404


def test_size_limit(setup, monkeypatch):
    monkeypatch.setattr(proxy, "MAX_BODY_BYTES", 10)
    assert setup.call(REQUEST)[0] == 413
    assert setup.received == []


def test_provider_errors_pass_through_without_the_key(setup):
    setup.answer = (429, {"Retry-After": "7"}, f"bad key {KEY}".encode())
    status, data, headers = setup.call(REQUEST)
    assert (status, data, headers["Retry-After"]) == (429, b"bad key [REDACTED]", "7")


def test_redirects_are_not_followed(setup):
    setup.answer = (307, {"Location": "/elsewhere"}, b"")
    assert setup.call(REQUEST)[0] == 502
    assert len(setup.received) == 1


def test_slow_and_unreachable_providers_have_their_own_status(setup):
    setup.delay = 1
    assert setup.call(REQUEST)[0] == 504
    setup.settings["upstream"] = "http://127.0.0.1:1/v1/chat/completions"
    assert setup.call(REQUEST)[0] == 502


def test_log_counts_requests_without_content_or_key(setup):
    setup.call(REQUEST)
    setup.call({**REQUEST, "model": "other/model"})
    rows = setup.rows(2)
    assert [row["status"] for row in rows] == [200, 403]
    assert rows[0]["usage"] == ANSWER["usage"]
    assert rows[0]["finish_reasons"] == ["stop"]
    for text in ("private words", "private answer", KEY):
        assert text not in setup.log.getvalue()


@pytest.mark.parametrize(
    "change",
    [
        {"MODEL_PROXY_KEY": ""},
        {"MODEL_PROXY_MODEL": " "},
        {"MODEL_PROXY_UPSTREAM": "provider.example/v1"},
        {"MODEL_PROXY_UPSTREAM": "https://user@provider.example/v1"},
        {"MODEL_PROXY_UPSTREAM": "https://provider.example/v1?a=b"},
        {"MODEL_PROXY_TIMEOUT": "0"},
        {"MODEL_PROXY_TIMEOUT": "nan"},
    ],
)
def test_bad_settings_stop_the_start_without_showing_the_key(change):
    good = {
        "MODEL_PROXY_UPSTREAM": "https://provider.example/v1",
        "MODEL_PROXY_MODEL": "m",
        "MODEL_PROXY_KEY": KEY,
    }
    assert proxy.read_settings(good)["timeout"] == 600
    with pytest.raises(ValueError) as problem:
        proxy.read_settings({**good, **change})
    assert KEY not in str(problem.value)
