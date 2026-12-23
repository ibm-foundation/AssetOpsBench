#!/usr/bin/env python3
"""Check the model proxy in Docker with an invented provider and key. No real model is called.

  python3 scripts/check_model_proxy.py --image IMAGE
  python3 scripts/check_model_proxy.py --image assetopsbench/agent:stirrup --stirrup

IMAGE becomes the agent container and needs only Python. --stirrup also runs the Stirrup adapter's
runner in it with code execution on, through the proxy.
"""

import argparse
import json
import os
import secrets
import subprocess
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "example/model"

# Runs in place of a provider, on the outside network. First a code_exec call, then finish.
PROVIDER = r"""
import json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        known = self.headers.get('Authorization') == 'Bearer ' + os.environ['EXPECTED_KEY']
        second = any(m['role'] == 'tool' for m in body['messages'])
        name, args = ('finish', {'answer': 'done'}) if second else ('code_exec', {'cmd': 'echo $((6 * 7)) > /workspace-share/from-code'})
        call = {'id': 'call-' + name, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}
        answer = {'id': 'x', 'object': 'chat.completion', 'created': 0, 'model': body['model'],
                  'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': None, 'tool_calls': [call]}}],
                  'usage': {'prompt_tokens': 10, 'completion_tokens': 2, 'total_tokens': 12}}
        data = json.dumps(answer if known else {'error': {'message': 'wrong key'}}).encode()
        self.send_response(200 if known else 401)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)
ThreadingHTTPServer(('0.0.0.0', 9000), Provider).serve_forever()
"""

# Runs in the agent container.
PROBE = r"""
import json, os, socket, urllib.error, urllib.request
def post(path, body):
    request = urllib.request.Request('http://model-proxy:8080' + path, json.dumps(body).encode(), {'Content-Type': 'application/json', 'Authorization': 'Bearer unused'})
    try:
        return urllib.request.urlopen(request, timeout=20).status
    except urllib.error.HTTPError as error:
        return error.code
def refused(host, port):
    try:
        socket.create_connection((host, port), 3).close()
    except OSError:
        return True
    return False
good = {'model': MODEL, 'messages': []}
assert post('/v1/chat/completions', good) == 200
assert post('/v1/chat/completions', {**good, 'model': 'other/model'}) == 403
assert post('/v1/chat/completions', {**good, 'models': ['other/model']}) == 400
assert post('/v1/embeddings', good) == 404
for host in ['provider', PROVIDER_IP]:
    assert refused(host, 9000), host
assert refused('1.1.1.1', 443)
assert not [name for name in os.environ if name.startswith('MODEL_PROXY')]
print('PASS: the agent container reaches one model through the proxy and has no other way out')
"""


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--image", required=True)
    parser.add_argument("--stirrup", action="store_true")
    args = parser.parse_args()
    tag = "check-" + uuid.uuid4().hex[:10]
    key = "synthetic-" + secrets.token_hex(16)
    image = f"assetopsbench/model-proxy:{tag}"
    env = {
        **os.environ,
        "AOB_RUNTIME_IMAGE": args.image,
        "AOB_MODEL_PROXY_IMAGE": image,
        "AOB_DB_PASSWORD": "unused",  # pragma: allowlist secret -- the database is not started
        "AOB_DB_ADMIN_PASSWORD": "unused",  # pragma: allowlist secret -- as above
        "MODEL_PROXY_UPSTREAM": "http://provider:9000/v1",
        "MODEL_PROXY_MODEL": MODEL,
        "MODEL_PROXY_KEY": key,
    }

    def run(command, source=None):
        return subprocess.run(
            command,
            input=source,
            text=True,
            env=env,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout

    with tempfile.TemporaryDirectory() as folder:
        # The invented provider sits on the outside network only, like a real one.
        extra = {
            "services": {
                "provider": {
                    "image": image,
                    "command": ["python", "-c", PROVIDER.replace("$", "$$")],
                    "environment": {"EXPECTED_KEY": key},
                    "networks": ["model-out"],
                }
            }
        }
        if args.stirrup:
            names = ("runner", "workspace_bridge", "finish_tool", "credentials")
            extra["services"]["main"] = {
                "volumes": [
                    f"{ROOT}/agents/stirrup_agent/{n}.py:/installed-agent/stirrup/{n}.py:ro"
                    for n in names
                ]
            }
        overlay = Path(folder) / "provider.json"
        overlay.write_text(json.dumps(extra))
        compose = ["docker", "compose", "-p", "aob-" + tag]
        for file in (
            ROOT / "runtime/isolation/compose.yaml",
            ROOT / "runtime/model_proxy/compose.yaml",
            overlay,
        ):
            compose += ["-f", str(file)]
        inside = [*compose, "exec", "-T", "main"]
        try:
            run(
                [
                    "docker",
                    "build",
                    "-q",
                    "-t",
                    image,
                    str(ROOT / "runtime/model_proxy"),
                ]
            )
            services = json.loads(run([*compose, "config", "--format", "json"]))[
                "services"
            ]
            assert set(services["main"]["networks"]) == {"agent"}
            assert [n for n, s in services.items() if key in json.dumps(s)] == [
                "model-proxy",
                "provider",
            ]
            run(
                [
                    *compose,
                    "up",
                    "-d",
                    "--wait",
                    "--wait-timeout",
                    "120",
                    "main",
                    "provider",
                ]
            )
            container = run([*compose, "ps", "-q", "provider"]).strip()
            networks = json.loads(run(["docker", "inspect", container]))[0][
                "NetworkSettings"
            ]["Networks"]
            address = next(iter(networks.values()))["IPAddress"]
            assert address
            print(
                run(
                    [*inside, "python", "-"],
                    f"MODEL, PROVIDER_IP = {MODEL!r}, {address!r}\n{PROBE}",
                ),
                end="",
            )
            forwarded = 1
            if args.stirrup:
                config = {
                    "model": f"openai/{MODEL}",
                    "instruction": "synthetic",
                    "log_dir": "/tmp/agent-logs",
                    "code_enabled": True,
                    "context_window_tokens": 100_000,
                    "max_tokens": 1_000,
                    "max_turns": 4,
                    "reasoning_effort": None,
                    "shell_timeout_sec": 30,
                    "time_budget_sec": 60,
                }
                run(
                    [
                        *inside,
                        "sh",
                        "-c",
                        "mkdir -p /tmp/agent-logs && LITELLM_BASE_URL=http://model-proxy:8080/v1 "
                        'exec /installed-agent/stirrup/venv/bin/python /installed-agent/stirrup/runner.py "$0"',
                        json.dumps(config),
                    ]
                )
                assert (
                    run([*inside, "cat", "/workspace-share/from-code"]).strip() == "42"
                )
                usage = json.loads(
                    run([*inside, "cat", "/tmp/agent-logs/stirrup-usage.json"])
                )
                assert (usage["n_input_tokens"], usage["n_output_tokens"]) == (20, 4)
                forwarded += 2
                print(
                    "PASS: Stirrup ran code and finished with every model call through the proxy"
                )
            log = run(
                [
                    *compose,
                    "exec",
                    "-T",
                    "model-proxy",
                    "cat",
                    "/var/log/model-proxy/requests.jsonl",
                ]
            )
            assert [json.loads(line)["status"] for line in log.splitlines()].count(
                200
            ) == forwarded
            assert key not in log
            print(
                "PASS: the proxy log counts every forwarded request and does not contain the key"
            )
        finally:
            subprocess.run(
                [*compose, "down", "-v", "--remove-orphans"], env=env, check=True
            )
            subprocess.run(
                ["docker", "image", "rm", image],
                check=False,
                env=env,
                stdout=subprocess.DEVNULL,
            )


if __name__ == "__main__":
    main()
