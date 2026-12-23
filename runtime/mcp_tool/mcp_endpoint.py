"""Endpoint validation shared by the task packager and isolated terminal client."""
import re
from urllib.parse import parse_qsl, urlsplit

# Userinfo and credential parameters would otherwise become part of an image layer.
_CREDENTIAL = re.compile(
    r"password|passwd|passphrase|secret|token|signature|credential|authorization|apikey|accesskey|"
    r"sessionid|privatekey|bearer|^(?:sig|key|pwd|auth|jwt|session|cookie|code|sas)$"
)


def endpoint(url):
    """Return an HTTP(S) URL or a safe error that never quotes its input."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url) or "\\" in url:
        raise ValueError("expected a valid HTTP(S) server URL")
    try:
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise ValueError("invalid server URL or port") from None
    if parsed.scheme not in ("http", "https") or not host or port == 0:
        raise ValueError("expected an absolute HTTP(S) server URL")
    if parsed.username is not None or parsed.fragment:
        raise ValueError("server URLs must omit credentials and fragments")
    for key, _ in parse_qsl(parsed.query.replace(";", "&"), keep_blank_values=True):
        if _CREDENTIAL.search(re.sub("[^a-z0-9]", "", key.casefold())):
            raise ValueError("credential query parameters are unsupported")
    return url


def server_name(name):
    if not isinstance(name, str) or not name.strip() or "://" in name or any(c in name for c in "\r\n"):
        raise ValueError("expected a nonempty server name, distinct from a URL")
    return name
