FROM assetopsbench/runtime:base
RUN mkdir /srv/seed
COPY --chmod=444 generate.py provision.py /srv/seed/
ENV PYTHONPATH=/srv/src:/srv/seed
CMD ["python", "/srv/seed/provision.py"]
