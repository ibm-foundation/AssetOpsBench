"""The work-order HTTP service exposes writes and must stay local by default."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from servers import http


@pytest.mark.parametrize(
    ("args", "expected_host"),
    [([], "127.0.0.1"), (["--host", "0.0.0.0"], "0.0.0.0")],
)
def test_http_binding_requires_explicit_opt_in(monkeypatch, args, expected_host):
    mcp = SimpleNamespace(settings=SimpleNamespace(), run=Mock())
    importer = Mock()
    importer.import_module.return_value.mcp = mcp
    monkeypatch.setattr(http, "importlib", importer)
    monkeypatch.setattr(
        "sys.argv",
        ["aob-mcp-server", "--server", "wo", "--allowed-host", "wo-mcp:8000", *args],
    )
    http.main()
    importer.import_module.assert_called_once_with("servers.wo.main")
    assert mcp.settings.host == expected_host
    security = mcp.settings.transport_security
    assert security.enable_dns_rebinding_protection
    assert set(security.allowed_hosts) == {
        "localhost:8000",
        "127.0.0.1:8000",
        "wo-mcp:8000",
    }
    mcp.run.assert_called_once_with(transport="streamable-http")
