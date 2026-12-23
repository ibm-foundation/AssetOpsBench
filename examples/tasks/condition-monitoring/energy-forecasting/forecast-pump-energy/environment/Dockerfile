# The agent's machine: a terminal and mcp-tool. It holds no server code, data, database credential or answer.
# Build assetopsbench/agent:mcp-tool first; see examples/tasks/README.md
FROM assetopsbench/agent:mcp-tool
# The server list for mcp-tool. It must match [[environment.mcp_servers]] in task.toml.
COPY --chmod=444 <<'EOF' /etc/mcp/servers.json
{
  "mcpServers": {
    "iot": {
      "type": "streamable-http",
      "url": "http://iot-mcp:8000/mcp"
    },
    "tsfm": {
      "type": "streamable-http",
      "url": "http://tsfm-mcp:8000/mcp"
    }
  }
}
EOF
WORKDIR /app
