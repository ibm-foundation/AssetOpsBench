FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
COPY runtime/base/requirements.lock /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && pip check
COPY src/servers/ /srv/src/servers/
COPY src/couchdb/*.py src/couchdb/collections.json src/couchdb/_design_workorders.json /srv/src/couchdb/
# COPY preserves checkout modes. Non-root services must be able to import the code even under umask 077.
RUN chmod -R u=rwX,go=rX /srv/src
ENV PYTHONPATH=/srv/src PYTHONUNBUFFERED=1
WORKDIR /srv
