"""Random ids and codes."""

import secrets


def new(kind):
    return f"{kind}-{secrets.token_hex(6)}"


def otp(old=None):
    """A 4-digit code. Never the same as the one it replaces."""
    while True:
        code = f"{secrets.randbelow(10_000):04d}"
        if code != old:
            return code
