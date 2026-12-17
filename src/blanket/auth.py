"""Who is asking? This is the only place that decides it.

AUTH_MODE=demo     believes the headers X-Demo-User and X-Demo-Role. Good for a demo and for the
                   load test (100 different volunteers), but anyone can claim to be anyone.
AUTH_MODE=cognito  believes only the claims that API Gateway has checked. The demo headers mean
                   nothing there, and without a checked token the answer is 401.
"""

import re
from dataclasses import dataclass
from urllib.parse import unquote

from blanket import config
from blanket.errors import ApiError

GROUPS = {
    "coordinators": "coordinator",
    "organisers": "organiser",
    "volunteers": "volunteer",
    "donors": "donor",
}


@dataclass(frozen=True)
class User:
    id: str
    roles: frozenset


def identify(event):
    return _from_headers(event) if config.auth_mode() == "demo" else _from_token(event)


def _from_headers(event):
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    # Percent-encoded, because a header cannot hold a name in Hindi.
    name = unquote(headers.get("x-demo-user") or "").strip()
    role = (headers.get("x-demo-role") or "").strip().lower()
    if not re.fullmatch(r"[^\x00-\x1f\x7f]{1,60}", name) or role not in GROUPS.values():
        raise _nobody()
    return User(name, frozenset([role]))


def _from_token(event):
    authorizer = (event.get("requestContext") or {}).get("authorizer") or {}
    claims = authorizer.get("claims") or {}
    if not claims.get("sub"):
        raise _nobody()
    groups = re.split(r"[\s,\[\]]+", claims.get("cognito:groups") or "")
    return User(claims["sub"], frozenset(GROUPS[group] for group in groups if group in GROUPS))


def _nobody():
    return ApiError(401, "SIGN_IN", "Please say who you are first.")
