# mcp-tool: call MCP servers from a terminal

Terminus-2 works in a terminal and has no MCP client of its own. `mcp-tool` gives it a command for the MCP servers a Harbor task declares. It connects straight to each server with the official MCP SDK: no gateway, background process or change to Harbor. Agents with native MCP support keep connecting to the same servers themselves.

```sh
mcp-tool list                          # every tool, one line each
mcp-tool list SERVER --json            # complete definitions
mcp-tool describe SERVER               # the server's own instructions, labelled as such
mcp-tool describe SERVER TOOL [--json]
mcp-tool call SERVER TOOL '{"key": "value"}'
mcp-tool call SERVER TOOL @args.json --timeout 120 > result.json    # or - for standard input
```

The complete result goes to stdout as JSON and diagnostics go to stderr. Each `call` command dispatches at most one tool request. The client never corrects a tool name, follows a redirect or retries a write. The agent can issue the same command again. After an uncertain write, check the server state before deciding whether to repeat it.

For `list --json`, `server` always identifies the configured source. If a tool also defines a `server` field, its value appears under `toolServer` with leading underscores added as needed to avoid collisions.

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | The tool returned an error |
| 2 | Invalid command, configuration or JSON, including duplicate keys and non-finite numbers. No tool was called |
| 3 | Connection or initialization failed before dispatch. For `list`, the servers that did answer are still printed |
| 4 | The server returned a JSON-RPC error. The error object is on stdout |
| 5 | Dispatch began without a confirmed reply. The tool may have taken effect |
| 6 | The server answered, but the answer could not be written |

| Limit | Default | Setting |
| --- | --- | --- |
| Waiting for a tool's answer | 180 s | `--timeout`, else `MCP_TOOL_CALL_TIMEOUT` |
| A whole `list` or `describe`, all servers together | 60 s | `--timeout`, else `MCP_TOOL_DISCOVERY_TIMEOUT` |
| Connecting and completing MCP initialization before a call | 30 s | Fixed |

The 180 seconds are provisional until tool run times are measured ([issue 875](https://github.com/ibm-foundation/AssetOpsBench/issues/875)). Keep the limit well below the task's agent time limit.

## Use it in a task

1. Build the agent image. It needs a network at build time and none afterwards. It holds the client and its pinned dependencies, but no MCP server code, data or credential.

   ```sh
   docker build -f runtime/mcp_tool/Dockerfile -t assetopsbench/agent:mcp-tool .
   ```

2. Declare the servers in `task.toml` as usual, with `transport = "streamable-http"`. This is the only place servers are listed. Then generate the client's list, and check it before each release of the task:

   ```sh
   python runtime/mcp_tool/servers_config.py write path/to/task
   python runtime/mcp_tool/servers_config.py check path/to/task
   ```

   Use the final HTTP(S) endpoint. The agent can read the generated file. Keep credentials out of the URL, including its path. The generator and client reject URL userinfo, fragments and recognized credential query parameters. The generator also rejects custom headers and other transports.

3. Start the task's `environment/Dockerfile` from that image and copy the list in, read-only:

   ```dockerfile
   FROM assetopsbench/agent:mcp-tool
   COPY --chmod=444 mcp/servers.json /etc/mcp/servers.json
   ```

4. Give terminal agents the [environment note](../runtime/mcp_tool/environment-note.md) with Harbor's own option. It names no server, tool or answer. Submission rules stay in the task's instruction.

   ```sh
   harbor run -p path/to/task -a terminus-2 -m PROVIDER/MODEL \
     --extra-instruction-path runtime/mcp_tool/environment-note.md
   ```

`python scripts/make_mcp_tool_task.py DESTINATION` writes a complete small example with two synthetic servers.

## Request log

An operator can record what clients ask a server for. It is off by default and never affects a result or a score.

```sh
python -m servers.http --server wo --request-log /audit/wo/requests.jsonl
```

Each request has an ID, server, tool, client, start and finish time, duration and outcome. Listing tools (`discovery`) is separate from calling one (`call`). Timing starts before argument cleaning. The logger skips HTTP headers, limits argument size and removes common credential patterns and escaped strings. Other argument values may still be sensitive. Keep both owner-only files (`requests_started.jsonl` and `requests.jsonl`) on a volume the agent cannot mount.

A line is written when a request **ends**, so the file's order is not the order in which an agent chose its tools. Use `servers.request_log.in_start_order(path)`, which returns each request once by start time and marks unfinished ones `interrupted`.

Do not compare discovery counts between agents. Native clients list all tools automatically when they connect. A terminal agent lists them only when it decides to, and each `mcp-tool` command is its own session.

## Credentials and access

- Generate database passwords for every trial, and give them only to the database, the MCP servers and a separate verifier. The agent container gets none. See [agent isolation](harbor-runtime.md#isolate-the-agent-from-couchdb).
- Terminus-2 calls its model from the host, so the provider key stays out of the container.
- Claude Code, Codex and Gemini CLI run inside the container. They need their program in the image, a network route to the model provider only, and a key that no MCP server can see. This repository does not provide that setup.
- Every client reaches the same server addresses, so a server's permissions apply to all of them. `mcp-tool` adds and removes none.

| Client | Configuration generated by Harbor | Live run |
| --- | --- | --- |
| Terminus-2 through `mcp-tool` | Tested | Pending: needs a model |
| Claude Code, Codex, Gemini CLI | Tested: same servers and addresses | Pending: needs the setup above and a model |

## Checks

```sh
uv run pytest tests/test_mcp_tool_client.py tests/test_mcp_tool_check.py tests/test_request_log.py    # mocked
.venv-harbor/bin/python -m pytest tests/test_mcp_tool_harbor.py                                       # configuration only
uv run python scripts/check_mcp_tool.py --dry-run                                                     # print the plan
uv run python scripts/check_mcp_tool.py                                                               # real servers on this machine
uv run python scripts/check_mcp_tool.py --harbor .venv-harbor/bin/harbor                              # also images and Harbor trials
```

No check uses a model. The last command needs Docker. It builds two images and runs the reference solution, a no-op and a scripted terminal agent. Their required rewards are 1, 0 and 1. CI requires a single `PASSED` verdict. Local checks alone can only earn `PARTIAL`.

To recheck a run offline, use `uv run python scripts/check_mcp_tool.py --judge logs/mcp-tool/RUN_ID`. Keep the complete run directory and its original name. The checker verifies the source hashes, generated task and configuration, SDK and client versions, and image identities. It checks the answer and write against the reward, pairs request starts with completions, and requires successful collection of empty output, state and audit directories for the no-op. The logs never award points. See `coverage.md` in the run directory for the scope of each tool check.

[Run with Harbor](harbor-runtime.md) · [MCP tools](mcp-servers.md) · [Documentation index](README.md)
