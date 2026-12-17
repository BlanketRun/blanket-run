"""Fails a test when the code sends something real DynamoDB would reject.

moto is a simulation and lets some mistakes pass, reserved words above all. This looks at
every request before it leaves boto3.
"""

import re

EXPRESSIONS = (
    "UpdateExpression", "ConditionExpression", "KeyConditionExpression",
    "FilterExpression", "ProjectionExpression",
)  # fmt: skip
ALLOWED_WORDS = {
    "SET", "REMOVE", "ADD", "AND", "OR", "NOT", "BETWEEN", "IN", "attribute_exists",
    "attribute_not_exists", "if_not_exists", "list_append", "begins_with", "contains", "size",
}  # fmt: skip


def install(client):
    client.meta.events.register_first("provide-client-params.dynamodb.*", _check)


def _check(params, model, **_):
    problems = problems_in(model.name, params)
    assert not problems, f"{model.name}: {'; '.join(problems)}\n{params}"


def problems_in(operation, params):
    if operation == "TransactWriteItems":
        writes = [next(iter(entry.values())) for entry in params["TransactItems"]]
        found = [problem for write in writes for problem in _in_one(write)]
        targets = [_target(write) for write in writes]
        if len(set(targets)) != len(targets):
            found.append("two operations on the same item in one transaction")
        if len(writes) > 100:
            found.append("more than 100 operations")
        return found
    if operation == "Query" and "IndexName" in params and params.get("ConsistentRead"):
        return ["an index cannot be read consistently"]
    return _in_one(params)


def _in_one(request):
    text = " ".join(request[key] for key in EXPRESSIONS if key in request)
    if not text:
        return []
    found = []
    bare = set(re.findall(r"(?<![#:\w])[A-Za-z_]\w*", text)) - ALLOWED_WORDS
    if bare:
        found.append(f"attribute names without #: {sorted(bare)}")
    for sign, key in (("#", "ExpressionAttributeNames"), (":", "ExpressionAttributeValues")):
        used, given = set(re.findall(rf"{sign}\w+", text)), set(request.get(key, {}))
        if used != given:
            found.append(
                f"{key}: used but not given {sorted(used - given)}, given but not used {sorted(given - used)}"
            )
        if key in request and not request[key]:
            found.append(f"{key} is empty")
    if "UpdateExpression" in request:
        found += _overlaps(request)
    return found


def _overlaps(request):
    """DynamoDB refuses to change #a and #a.#b in the same update."""
    names = request.get("ExpressionAttributeNames", {})
    paths = []
    for clause in re.split(r"\b(?:SET|REMOVE)\b", request["UpdateExpression"])[1:]:
        for part in clause.split(","):
            path = part.split("=")[0].strip()
            paths.append(tuple(names.get(step, step) for step in path.split(".")))
    return [
        f"overlapping paths {a} and {b}"
        for i, a in enumerate(paths)
        for j, b in enumerate(paths)
        if i != j and b[: len(a)] == a
    ]


def _target(write):
    key = write.get("Key") or {
        k: write["Item"][k] for k in ("pk", "sk", "deliveryId", "runId") if k in write["Item"]
    }
    return (write["TableName"], tuple(sorted(key.items())))
