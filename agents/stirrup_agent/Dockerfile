FROM assetopsbench/runtime:tsfm
COPY requirements.txt /tmp/stirrup-requirements.txt
RUN python -m venv --system-site-packages /installed-agent/stirrup/venv && /installed-agent/stirrup/venv/bin/pip install --no-cache-dir -r /tmp/stirrup-requirements.txt && /installed-agent/stirrup/venv/bin/pip check
RUN mkdir -p /work && chown 1001:1001 /work
ENV LITELLM_LOCAL_MODEL_COST_MAP=True
