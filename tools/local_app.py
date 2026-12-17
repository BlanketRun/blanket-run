"""The deployed app without AWS: the routes of template.yaml, the real handlers, moto's tables.

tools/local_api.py puts this behind a port. The tests call it directly.
"""

import importlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote

import cfn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


class LocalApp:
    def __init__(self, template=None):
        self.template = template or cfn.load()
        self.handlers = {
            name: _find(properties["Handler"]) for name, properties in cfn.functions(self.template).items()
        }
        # /runs/mine must win over /runs/{runId}, as it does in API Gateway.
        ordered = sorted(cfn.routes(self.template), key=lambda route: route[1].count("{"))
        self.routes = [(method, _pattern(path), path, function) for method, path, function in ordered]

    def settings(self):
        """What the Lambdas find in their environment, minus the parts that only exist on AWS:
        without an event bus the reroute runs in this process."""
        return {
            name: value for name, value in cfn.environment(self.template).items() if name != "EVENT_BUS_NAME"
        }

    def configure(self, **more):
        os.environ.update(self.settings() | {name: str(value) for name, value in more.items()})

    def call(self, function, event):
        return self.handlers[function](event, None)

    def http(self, method, path, headers=None, body=None, query=None):
        """One request. Returns (status, headers, body text), like API Gateway would."""
        for verb, pattern, resource, function in self.routes:
            match = pattern.fullmatch(path)
            if verb == method and match:
                event = {
                    "resource": resource,
                    "path": path,
                    "httpMethod": method,
                    "headers": dict(headers or {}),
                    "pathParameters": {k: unquote(v) for k, v in match.groupdict().items()} or None,
                    "queryStringParameters": dict(query or {}) or None,
                    "requestContext": {"stage": "local", "httpMethod": method, "resourcePath": resource},
                    "body": body,
                    "isBase64Encoded": False,
                }
                answer = self.call(function, event)
                return answer["statusCode"], answer["headers"], answer["body"]
        # API Gateway says this about a path it does not know.
        error = {"code": "MISSING_AUTHENTICATION_TOKEN", "message": "Missing Authentication Token"}
        return 403, {"Content-Type": "application/json"}, json.dumps({"error": error})


def _find(handler):
    module, name = handler.rsplit(".", 1)
    return getattr(importlib.import_module(module), name)


def _pattern(path):
    return re.compile(re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path))
