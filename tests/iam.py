"""Plays IAM. Each Lambda may only do what its own policy in template.yaml allows.

moto does not check permissions, so a missing one would only show up after a deploy.
"""

import contextlib
import threading
from collections import defaultdict

import cfn


class Guard:
    def __init__(self, template):
        self.allowed = {name: set(_allowed(p)) for name, p in cfn.functions(template).items()}
        self.used = defaultdict(set)
        self._running = threading.local()

    @property
    def acting(self):
        """The Lambda that runs in this thread; empty when a test looks at the tables itself."""
        if not hasattr(self._running, "stack"):
            self._running.stack = []
        return self._running.stack

    @contextlib.contextmanager
    def acting_as(self, function):
        self.acting.append(function)
        try:
            yield
        finally:
            self.acting.pop()

    def need(self, action, resource):
        """Call this for a permission the running Lambda needs."""
        function = self.acting[-1]
        self.used[function].add((action, resource))
        if (action, resource) not in self.allowed[function]:
            raise PermissionError(f"AccessDenied on AWS: {function} may not {action} on {resource}")

    def watch_dynamodb(self, client):
        client.meta.events.register_first("provide-client-params.dynamodb.*", self._check)

    def _check(self, params, model, **_):
        if not self.acting:
            return
        for action, resource in _permissions_for(model.name, params):
            self.need(action, resource)


def _permissions_for(operation, params):
    """Which permissions a call needs. A transaction needs those of the operations inside it."""
    if operation in ("TransactWriteItems", "TransactGetItems"):
        names = {
            "Put": "PutItem",
            "Update": "UpdateItem",
            "ConditionCheck": "ConditionCheckItem",
            "Get": "GetItem",
        }
        for entry in params["TransactItems"]:
            ((kind, request),) = entry.items()
            yield f"dynamodb:{names[kind]}", request["TableName"]
    elif operation == "BatchGetItem":
        for table in params["RequestItems"]:
            yield "dynamodb:BatchGetItem", table
    else:
        index = f"/index/{params['IndexName']}" if "IndexName" in params else ""
        yield f"dynamodb:{operation}", params["TableName"] + index


def _allowed(properties):
    for policy in properties["Policies"]:
        for statement in policy["Statement"]:
            assert statement["Effect"] == "Allow"
            for action in _as_list(statement["Action"]):
                for resource in _as_list(statement["Resource"]):
                    yield action, _name(resource)


def _name(resource):
    """!GetAtt NeedsTable.Arn -> NeedsTable; !Sub "${NeedsTable.Arn}/index/x" -> NeedsTable/index/x"""
    if "Fn::GetAtt" in resource:
        return resource["Fn::GetAtt"][0]
    text = resource["Fn::Sub"]
    return (
        "ClaimTimers" if ":schedule/${ClaimTimers}/" in text else text.replace("${", "").replace(".Arn}", "")
    )


def _as_list(value):
    return value if isinstance(value, list) else [value]
