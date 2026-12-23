"""Thin HTTP entrypoint for the existing industrial FastMCP instances.

Transport only: domain implementations remain in each server's main module.
"""
import argparse
import importlib

from mcp.server.transport_security import TransportSecuritySettings

from servers import request_log

SERVERS = ("iot", "utilities", "fmsr", "wo", "tsfm", "vibration")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", choices=SERVERS, required=True)
    # Host-header checks prevent DNS rebinding. They cannot authenticate callers.
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind address (default 127.0.0.1). Use 0.0.0.0 only on an isolated network.",
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--allowed-host", action="append", default=[])
    parser.add_argument("--request-log", metavar="FILE", help="Write a diagnostic request log (off by default). Keep it out of the agent's reach.")
    args = parser.parse_args()
    mcp = importlib.import_module(f"servers.{args.server}.main").mcp
    mcp.settings.host = args.host
    mcp.settings.port = args.port
    mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[f"localhost:{args.port}", f"127.0.0.1:{args.port}", *args.allowed_host],
    )
    if args.request_log:
        request_log.install(mcp, args.server, args.request_log)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
