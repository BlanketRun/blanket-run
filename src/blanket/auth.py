"""Who is asking? This is the only place that decides it.

On AWS      only the claims count that API Gateway has checked: it lets no request through without
            a valid ID token. Without claims the answer is 401, in case a route is ever left open.
On a laptop with AUTH_MODE=demo (tools/local_api.py) the headers X-Demo-User and X-Demo-Role are
            believed. Anyone can claim to be anyone, so this does not exist on AWS.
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


# They work with the volunteers, so they may see who has a bundle and who is on the way.
SEE_NAMES = ("coordinator", "organiser")


@dataclass(frozen=True)
class User:
    id: str  # what the rules compare. Never in an answer
    name: str  # what other people see
    roles: frozenset

    @property
    def sees_names(self):
        return not self.roles.isdisjoint(SEE_NAMES)


def identify(event):
    return _from_headers(event) if config.demo_sign_in() else _from_token(event)


def _from_headers(event):
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    # Percent-encoded, because a header cannot hold a name in Hindi.
    name = unquote(headers.get("x-demo-user") or "").strip()
    role = (headers.get("x-demo-role") or "").strip().lower()
    if not re.fullmatch(r"[^\x00-\x1f\x7f]{1,60}", name) or role not in GROUPS.values():
        raise _nobody()
    return User(name, name, frozenset([role]))


def _from_token(event):
    authorizer = (event.get("requestContext") or {}).get("authorizer") or {}
    claims = authorizer.get("claims") or {}
    if not claims.get("sub"):
        raise _nobody()
    groups = re.split(r"[\s,\[\]]+", claims.get("cognito:groups") or "")
    roles = frozenset(GROUPS[group] for group in groups if group in GROUPS)
    return User(claims["sub"], _name(claims), roles)


def _name(claims):
    """The name, or else the part of the email before the @. Never a whole email address, not even
    if someone was invited with their email as their name."""
    for claim in ("name", "email"):
        name = " ".join((claims.get(claim) or "").split("@")[0].split())
        if name:
            return name[:60]
    return "Someone"


def _nobody():
    return ApiError(401, "SIGN_IN", "Please sign in first.")
