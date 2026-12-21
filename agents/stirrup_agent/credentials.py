"""Credential checks shared by the Harbor adapter and its container runner."""

import os
import sys
from urllib.parse import urlsplit

_CREDENTIAL_SUFFIXES = (
    "_API_KEY",
    "_ACCESS_KEY",
    "_TOKEN",
    "_PASSWORD",
    "_SECRET",
    "_CREDENTIALS",
)


def reject_shell_credentials(env):
    # The shell shares the runner's UID and process namespace. Scrubbing only
    # the child's environment would leave the parent's credentials accessible.
    if any(
        value and (name.startswith("MCP_AUTH_") or name.endswith(_CREDENTIAL_SUFFIXES))
        for name, value in env.items()
    ):
        raise ValueError(
            "code_enabled requires a credential-free environment. Use code_enabled=false for authenticated runs."
        )


def validate_code_access(env, servers):
    reject_shell_credentials(env)
    urls = [env.get("LITELLM_BASE_URL", "")]
    urls.extend(server["url"] for server in servers if server.get("url"))
    for url in urls:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "code_enabled requires an explicit model base URL and credential-free model and MCP URLs."
            )


def secret_values(env):
    values = set()
    for name, value in env.items():
        if not value:
            continue
        if name == "LITELLM_API_KEY" or name.startswith("MCP_AUTH_"):
            values.add(value)
            # An error may echo the token without the HTTP auth scheme.
            if name.startswith("MCP_AUTH_") and " " in value:
                values.add(value.split(" ", 1)[1].strip())
    return sorted(filter(None, values), key=len, reverse=True)


def redact(value, secrets):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[REDACTED]")
    elif isinstance(value, list):
        return [redact(item, secrets) for item in value]
    elif isinstance(value, dict):
        return {key: redact(item, secrets) for key, item in value.items()}
    return value


if __name__ == "__main__":
    secrets = secret_values(os.environ)
    for line in sys.stdin:
        print(redact(line, secrets), end="", flush=True)
