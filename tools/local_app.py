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

import boto3
import cfn
from moto import mock_aws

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
        """What the Lambdas find in their environment, with two differences: there is no event bus,
        so the reroute runs in this process, and people sign in with the demo headers."""
        deployed = cfn.environment(self.template)
        del deployed["EVENT_BUS_NAME"]
        return deployed | {"AUTH_MODE": "demo"}

    def start(self, **more_settings):
        """Start moto and create the tables. From here on no call can leave this computer."""
        os.environ.update(self.settings() | {name: str(value) for name, value in more_settings.items()})
        # moto wants some Region to exist; any will do. The key is fake on purpose.
        os.environ["AWS_DEFAULT_REGION"] = boto3.Session().get_available_regions("dynamodb")[0]
        os.environ["AWS_ACCESS_KEY_ID"] = os.environ["AWS_SECRET_ACCESS_KEY"] = "local"
        mock_aws().start()
        from blanket import db

        cfn.create_tables(db.client(), self.template)

    def call(self, function, event):
        return self.handlers[function](event, None)

    def http(self, method, path, headers=None, body=None, query=None, claims=None):
        """One request. Returns (status, headers, body text), like API Gateway would. `claims` is what
        API Gateway found in a valid ID token. It is never set on a laptop, only by the tests."""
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
                    "requestContext": {
                        "stage": "local",
                        "httpMethod": method,
                        "resourcePath": resource,
                        **({"authorizer": {"claims": claims}} if claims else {}),
                    },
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
