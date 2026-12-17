"""Turns an API Gateway request into a call to a rule, and the result into an answer."""

import base64
import functools
import json
import logging

from blanket import auth, config, validate
from blanket.errors import ApiError

log = logging.getLogger("blanket")


class Request:
    def __init__(self, event, user):
        self.user = user
        self.path = event.get("pathParameters") or {}
        self.query = event.get("queryStringParameters") or {}
        self._event = event

    @functools.cached_property
    def body(self):
        """The JSON object that was sent. No body at all counts as an empty one."""
        text = self._event.get("body") or "{}"
        try:
            if self._event.get("isBase64Encoded"):
                text = base64.b64decode(text).decode("utf-8")
            value = json.loads(text)
        except ValueError:
            raise validate.bad("The request is not valid JSON.") from None
        if not isinstance(value, dict):
            raise validate.bad("The request must be a JSON object.")
        return value


def serve(routes):
    """A Lambda handler for {"POST /claims": (function, roles)}. With no roles, any signed-in person
    may call it."""

    def handler(event, context=None):
        route = f"{event['httpMethod']} {event['resource']}"
        try:
            do, *roles = routes[route]
            user = auth.identify(event)
            if roles and user.roles.isdisjoint(roles):
                who = " or ".join(f"{'an' if role == 'organiser' else 'a'} {role}" for role in roles)
                raise ApiError(403, "WRONG_ROLE", f"Only {who} can do that.")
            status, body = 200, do(Request(event, user))
        except ApiError as error:
            status, body = error.status, error.body()
        except Exception:
            log.exception("%s failed", route)
            status, body = 500, ApiError(500, "INTERNAL", "Something broke on our side. Try again.").body()
        log.info("%s %s", route, status)
        return _answer(status, body)

    handler.routes = routes
    return handler


def _answer(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": config.allowed_origin(),
            # Says: this answer comes from our code. API Gateway's own answers (throttled, for
            # example) do not have it, and tools/prove.py tells the two apart by this.
            "X-Blanket-Run": "1",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }
