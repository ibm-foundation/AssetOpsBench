# Build assetopsbench/runtime:base first; see examples/tasks/README.md
FROM assetopsbench/runtime:base
# This is the agent's machine. It holds no data, database credential or answer.
RUN useradd --create-home --shell /bin/bash --uid 1001 agent \
 && install -d -o 1001 -g 1001 -m 0711 /app /logs \
 && install -d -o 1001 -g 1001 /app/output /workspace-share /logs/agent /logs/artifacts /logs/verifier
WORKDIR /app
