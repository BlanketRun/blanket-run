"""Does the stock add up? Looks at every table at once."""

import contextlib
import os
from collections import Counter
from urllib.parse import urlsplit

from moto.core import DEFAULT_ACCOUNT_ID
from moto.dynamodb.models import dynamodb_backends

from blanket import db

# Normally moto plays DynamoDB. If this setting points to DynamoDB Local, Amazon's own offline
# version, the same tests run there. It has Amazon's rules and takes real parallel requests.
DYNAMODB_LOCAL = os.environ.get("AWS_ENDPOINT_URL_DYNAMODB", "")
assert urlsplit(DYNAMODB_LOCAL).hostname in (None, "localhost", "127.0.0.1"), "tests stay on this computer"


def backend():
    """moto's own memory. Much faster than a scan, and nobody can change it while we look."""
    return dynamodb_backends[DEFAULT_ACCOUNT_ID][db.client().meta.region_name]


# test_parallel.py puts a real lock here, so nobody writes while we look.
looking = contextlib.nullcontext()


def table(name):
    """Everything in a table, as normal Python values."""
    if DYNAMODB_LOCAL:
        pages = db.client().get_paginator("scan").paginate(TableName=f"{name}Table", ConsistentRead=True)
        return [db._plain(item) for page in pages for item in page["Items"]]
    with looking:
        stored = list(backend().tables[f"{name}Table"].all_items())
        return [{name: value.cast_value for name, value in item.attrs.items()} for item in stored]


def check():
    needs = {n["needId"]: n for n in table("Needs")}
    bundles = {b["bundleId"]: b for b in table("Bundles")}
    runs = {r["runId"]: r for r in table("Runs")}
    deliveries = {d["deliveryId"]: d for d in table("Deliveries")}

    # Each bundle and the run that holds it tell the same story.
    for bundle in bundles.values():
        run = runs.get(bundle.get("runId"))
        expected = {
            "AVAILABLE": (None,),
            "RESERVED": ("CLAIMED",),
            "IN_TRANSIT": ("IN_TRANSIT", "RETURNING"),
            "DELIVERED": ("DELIVERED",),
        }[bundle["status"]]
        assert (run and run["status"]) in expected, (bundle, run)
        assert ("claimExpiresAt" in bundle) == (bundle["status"] == "RESERVED")

    # A bundle never has two runs at once.
    holding = Counter(
        r["bundleId"] for r in runs.values() if r["status"] in ("CLAIMED", "IN_TRANSIT", "RETURNING")
    )
    assert all(count == 1 for count in holding.values())

    for run in runs.values():
        lists = [n["needId"] for n in needs.values() if run["runId"] in n["incoming"]]
        if run["status"] in ("CLAIMED", "IN_TRANSIT"):
            # It is on the list of exactly the shelter it is heading to, and that shelter is open.
            assert lists == [run["needId"]]
            assert needs[run["needId"]]["status"] == "OPEN"
            assert needs[run["needId"]]["incoming"][run["runId"]] == run["items"]
        else:
            assert lists == []
        assert (run["status"] == "DELIVERED") == (run["runId"] in deliveries)
        if run["status"] == "DELIVERED":
            assert deliveries[run["runId"]]["volunteerId"] == run["volunteerId"]
        # Five wrong codes lock a run, and a locked run cannot have been delivered.
        assert run["otpAttempts"] <= (4 if run["status"] == "DELIVERED" else 5)

    # What the shelters counted is exactly what was delivered, no more and no less.
    for need in needs.values():
        arrived = Counter()
        for delivery in deliveries.values():
            if delivery["needId"] == need["needId"]:
                arrived.update(delivery["items"])
        assert need["delivered"] == dict(arrived)
        full = all(need["delivered"].get(k, 0) >= asked for k, asked in need["items"].items())
        assert (need["status"] == "FILLED") == full or need["status"] == "CLOSED"
