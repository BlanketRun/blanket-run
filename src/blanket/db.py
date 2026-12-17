"""The only file that talks to DynamoDB.

A write has two normal endings: it happened, or the database refused it because a
condition was false. A refusal is an answer, not a fault. The caller reads again and decides.

Every attribute name in every expression is written as #name, because DynamoDB reserves
words such as "status" and "items". _names() turns #status back into the attribute "status".
"""

import functools
import random
import re
import time
from decimal import Decimal

import boto3
from boto3.dynamodb.types import TypeDeserializer
from botocore.config import Config
from botocore.exceptions import ClientError

from blanket import config
from blanket.errors import Busy


class Refused(Exception):
    """The write did not happen: a condition was false, or (in a transaction) someone
    else was writing the same item. `item` is what the table held, when we know it."""

    def __init__(self, item=None):
        super().__init__("the database refused this write")
        self.item = item


@functools.lru_cache(maxsize=1)
def client():
    settings = Config(retries={"mode": "standard", "max_attempts": 4}, connect_timeout=2, read_timeout=5)
    return boto3.resource("dynamodb", config=settings).meta.client


def attempts(limit=12):
    """Loop this many times at most, waiting a little longer, and a random bit, each time."""
    for attempt in range(limit):
        if attempt:
            time.sleep(random.uniform(0, min(0.5, 0.025 * 2**attempt)))
        yield attempt
    raise Busy()


# ------------------------------------------------------------------ reading ---


def get(table, **key):
    """One item as it is right now (a strongly consistent read), or None."""
    answer = client().get_item(TableName=config.table(table), Key=key, ConsistentRead=True)
    return _plain(answer.get("Item"))


def get_settled(table, **key):
    """Like get(), but waits for a transaction that is still being written to this item.

    When one transaction changes two items, a plain read may see the first change a moment
    before the second. Use this to read the second item after seeing the first.
    """
    request = [{"Get": {"TableName": config.table(table), "Key": key}}]
    for _ in attempts():
        try:
            answer = client().transact_get_items(TransactItems=request)
            return _plain(answer["Responses"][0].get("Item"))
        except ClientError as error:
            if _cancel_reasons(error) != {"TransactionConflict"}:
                raise


def get_many(table, key_name, ids):
    """Many items as they are right now. Missing ones are left out."""
    name = config.table(table)
    ids = list(dict.fromkeys(ids))
    found = []
    for start in range(0, len(ids), 100):
        wanted = {name: {"Keys": [{key_name: i} for i in ids[start : start + 100]], "ConsistentRead": True}}
        for _ in attempts():
            answer = client().batch_get_item(RequestItems=wanted)
            found += answer["Responses"].get(name, [])
            wanted = answer.get("UnprocessedKeys")
            if not wanted:
                break
    return _plain(found)


def query(table, key_name, value, index=None, newest_first=False, limit=None):
    """All items with one key value. Through an index the copy can be a moment old."""
    request = {
        "TableName": config.table(table),
        "KeyConditionExpression": "#key = :value",
        "ExpressionAttributeNames": {"#key": key_name},
        "ExpressionAttributeValues": {":value": value},
        "ScanIndexForward": not newest_first,
    }
    if index:
        request["IndexName"] = index
    else:
        request["ConsistentRead"] = True
    found = []
    while True:
        if limit:
            request["Limit"] = limit - len(found)
        page = client().query(**request)
        found += page["Items"]
        if "LastEvaluatedKey" not in page or (limit and len(found) >= limit):
            return _plain(found)
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]


# ------------------------------------------------------------------ writing ---
# put_new(), update() and check() only describe a write. write() sends one of them,
# transact() sends several that happen together or not at all.


def put_new(table, item, key_name):
    """Create an item. Refused if the key is taken, so nothing is ever overwritten."""
    return {
        "Put": {
            "TableName": config.table(table),
            "Item": _for_dynamo(item),
            "ConditionExpression": "attribute_not_exists(#key)",
            "ExpressionAttributeNames": {"#key": key_name},
        }
    }


def update(table, key, change, condition, values, **aliases):
    """Change an item that exists. `aliases` are for names only known at run time:
    with run="run-1", #run in the expression means the attribute run-1."""
    (key_name,) = key
    condition = (
        f"attribute_exists(#{key_name}) AND ({condition})" if condition else f"attribute_exists(#{key_name})"
    )
    return {
        "Update": {
            "TableName": config.table(table),
            "Key": key,
            "UpdateExpression": change,
            "ConditionExpression": condition,
            "ExpressionAttributeNames": _names(aliases, change, condition),
            "ExpressionAttributeValues": _for_dynamo(values),
        }
    }


def check(table, key, condition, values=None, **aliases):
    """Change nothing, but refuse the whole transaction if this is not true."""
    request = {
        "TableName": config.table(table),
        "Key": key,
        "ConditionExpression": condition,
        "ExpressionAttributeNames": _names(aliases, condition),
    }
    if values:
        request["ExpressionAttributeValues"] = _for_dynamo(values)
    return {"ConditionCheck": request}


def write(operation):
    """Send one write. Returns the item as it was before (an empty dict if it was new).

    A single write can bump into someone else's transaction on the same item. boto3 does not
    try again by itself, so we do. A false condition is never tried again: it is the answer.
    """
    ((kind, request),) = operation.items()
    send = {"Put": "put_item", "Update": "update_item"}[kind]
    for _ in attempts(6):
        try:
            answer = getattr(client(), send)(
                **request, ReturnValues="ALL_OLD", ReturnValuesOnConditionCheckFailure="ALL_OLD"
            )
            return _plain(answer.get("Attributes", {}))
        except ClientError as error:
            code = error.response["Error"]["Code"]
            if code == "ConditionalCheckFailedException":
                raise Refused(_plain(_from_wire(error.response.get("Item")))) from None
            if code != "TransactionConflictException":
                raise


def transact(*operations):
    """Send several writes that happen together or not at all.

    Refused means: read again and decide. Any other reason is a real fault and is raised.
    """
    try:
        client().transact_write_items(TransactItems=list(operations))
    except ClientError as error:
        reasons = _cancel_reasons(error)
        if not reasons or reasons - {"ConditionalCheckFailed", "TransactionConflict"}:
            raise
        raise Refused() from None


def _cancel_reasons(error):
    if error.response["Error"]["Code"] != "TransactionCanceledException":
        return set()
    codes = {reason.get("Code", "None") for reason in error.response.get("CancellationReasons", [])}
    return codes - {"None"}


# ------------------------------------------------------------------ helpers ---


def _names(aliases, *expressions):
    used = set(re.findall(r"#(\w+)", " ".join(expressions)))
    return {f"#{name}": aliases.get(name, name) for name in used}


def _for_dynamo(value):
    """DynamoDB takes no floats, only exact decimals."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: _for_dynamo(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_for_dynamo(item) for item in value]
    return value


def _plain(value):
    """Back to normal Python numbers."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _from_wire(item):
    """boto3 does not unpack the item inside an error ({"status": {"S": "OPEN"}}), so we do."""
    return {key: TypeDeserializer().deserialize(value) for key, value in item.items()} if item else None
