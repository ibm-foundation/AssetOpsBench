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

The complete result goes to stdout as JSON and messages go to stderr. One command makes at most one tool call. A tool name is never corrected and a call is never repeated.

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | The tool returned an error |
| 2 | Bad command, name or JSON; nothing was called |
| 3 | Server unavailable; nothing was called. For `list`, the servers that did answer are still printed |
| 4 | The server refused the request |
| 5 | Outcome unknown: the call was sent but no answer came back. It may have taken effect |
| 6 | The server answered, but the answer could not be written |

| Limit | Default | Setting |
| --- | --- | --- |
| Waiting for a tool's answer | 180 s | `--timeout`, else `MCP_TOOL_CALL_TIMEOUT` |
| A whole `list` or `describe`, all servers together | 60 s | `--timeout`, else `MCP_TOOL_DISCOVERY_TIMEOUT` |
| Connecting before a call | 30 s | Fixed |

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

   Other transports and custom headers are rejected with a message. Adding a server needs no change to the client.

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

Each request has an id, server, tool, client, start and finish time, duration and outcome. Listing tools (`discovery`) is separate from calling one (`call`). Passwords, keys and tokens are removed from the arguments and headers are not recorded, but treat the file as private because other argument values are kept. Put it on a volume that the agent does not mount.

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

No check uses a model. The last command also needs Docker. It builds two images and runs the example task three times: the reference solution, an agent that does nothing, and fixed commands typed into the terminal Terminus-2 uses.

The list of checks is fixed in the script. Evidence carries the run id and hashes of the source, and missing, repeated, foreign or outdated evidence fails the run. A run without Harbor ends as `PARTIAL`, never `PASSED`. Each run writes `coverage.md`, which says for every tool what was live, restricted, skipped or untested.

[Run with Harbor](harbor-runtime.md) · [MCP tools](mcp-servers.md) · [Documentation index](README.md)
