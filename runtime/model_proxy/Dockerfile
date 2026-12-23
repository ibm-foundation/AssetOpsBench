# Standard library only. The provider key is supplied when the container starts, never in the image.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
COPY --chmod=0444 proxy.py /proxy.py
RUN install -d -o 1001 -g 1001 /var/log/model-proxy
USER 1001:1001
CMD ["python", "-u", "/proxy.py"]
