"""Make DynamoDB misbehave on purpose, in the two ways that matter."""

import json

from botocore.awsrequest import AWSResponse

from blanket import db


class _Raw:
    """Just enough of an HTTP body for botocore to read."""

    def __init__(self, body):
        self.body = body

    def stream(self, **_):
        yield self.body


def refuse(operation, error, times=1, **more):
    """The first `times` requests get this error and never reach the table."""
    seen = {"calls": 0}

    def answer(**_):
        seen["calls"] += 1
        if seen["calls"] <= times:
            parsed = {
                "Error": {"Code": error, "Message": error},
                "ResponseMetadata": {"HTTPStatusCode": 400},
                **more,
            }
            return AWSResponse("https://test", 400, {}, _Raw(b"")), parsed

    db.client().meta.events.register_first(f"before-call.dynamodb.{operation}", answer)
    return seen


def lose_answer(operation, times=1, client=None):
    """The first `times` writes DO happen, but the answer is lost and boto3 sees a server error.
    boto3 then sends the same write again by itself."""
    client = client or db.client()
    seen = {"calls": 0}

    def answer(request, **_):
        seen["calls"] += 1
        if seen["calls"] <= times:
            return AWSResponse(
                request.url, 500, {}, _Raw(json.dumps({"__type": "InternalServerError"}).encode())
            )

    # Every before-send hook runs, also moto's, so the table really changes.
    client.meta.events.register_first(
        f"before-send.{client.meta.service_model.service_name}.{operation}", answer
    )
    return seen
