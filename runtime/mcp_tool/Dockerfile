# Agent image for terminal agents: the pinned MCP SDK, the mcp-tool client and a terminal.
# Build from the repository root. It holds no MCP server code, task, data or credential.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
RUN apt-get update \
 && apt-get install -y --no-install-recommends tmux curl jq ripgrep less procps \
 && rm -rf /var/lib/apt/lists/*
COPY runtime/base/requirements.lock /tmp/requirements.txt
# asciinema records the terminal of Terminus-2; from PyPI, because Debian's package adds a second Python
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip install --no-cache-dir --no-deps asciinema==2.4.0 && pip check && rm /tmp/requirements.txt
# Harbor probes the child directories as root with all capabilities dropped.
# Permit traversal of the parents, while only the agent may list or read outputs.
RUN useradd --create-home --shell /bin/bash --uid 1001 agent \
 && mkdir -p /etc/mcp \
 && install -d -o 1001 -g 1001 -m 0711 /app /logs \
 && install -d -o 1001 -g 1001 -m 0700 /app/output /workspace-share /work /logs/agent /logs/artifacts /logs/verifier
COPY --chmod=644 runtime/mcp_tool/mcp_endpoint.py /usr/local/bin/mcp_endpoint.py
COPY --chmod=755 runtime/mcp_tool/mcp-tool /usr/local/bin/mcp-tool
WORKDIR /work
CMD ["bash"]
