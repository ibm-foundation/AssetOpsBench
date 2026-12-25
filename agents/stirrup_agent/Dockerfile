FROM assetopsbench/runtime:tsfm
COPY requirements.txt /tmp/stirrup-requirements.txt
# The lock overrides moviepy's Pillow cap (see overrides.txt), which pip cannot resolve, so install it as-is.
RUN python -m venv --system-site-packages /installed-agent/stirrup/venv && /installed-agent/stirrup/venv/bin/pip install --no-cache-dir --no-deps -r /tmp/stirrup-requirements.txt
# Fail on any dependency problem other than that one.
RUN ! /installed-agent/stirrup/venv/bin/pip check 2>&1 | grep -vE '^(No broken requirements found\.|moviepy 2\.2\.1 has requirement pillow<12\.0,>=9\.2\.0, but you have pillow 13\.0\.0\.)$'
RUN mkdir -p /work && chown 1001:1001 /work
ENV LITELLM_LOCAL_MODEL_COST_MAP=True
