import logging
import os

import cfn
import dynamo_lint
import pytest
from moto import mock_aws
from world import World

from blanket import clock, db

TEMPLATE = cfn.load()
TABLES = ("Needs", "Bundles", "Runs", "Deliveries", "Audit")

# Nothing in these tests leaves this computer: moto plays AWS. boto3 still wants a Region and a
# key to exist. The key is fake on purpose, so a mistake here can never reach a real account.
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
os.environ["AWS_ACCESS_KEY_ID"] = os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    """A fresh, empty set of tables for every test."""
    for name in TABLES:
        monkeypatch.setenv(f"{name.upper()}_TABLE", f"{name}Table")
    monkeypatch.setattr(db.time, "sleep", lambda _: None)  # one request at a time: nobody to wait for
    with mock_aws():
        db.client.cache_clear()
        cfn.create_tables(db.client(), TEMPLATE)
        dynamo_lint.install(db.client())
        yield
    db.client.cache_clear()


@pytest.fixture
def world():
    return World()


@pytest.fixture(autouse=True)
def no_hidden_errors(caplog, request):
    """Some errors are only logged, so that a volunteer still gets an answer. Not in tests."""
    yield
    if request.node.get_closest_marker("logs_errors"):
        return
    errors = [r.getMessage() for r in caplog.get_records("call") if r.levelno >= logging.ERROR]
    assert not errors, errors


@pytest.fixture
def travel(monkeypatch):
    """travel(minutes=20) moves the clock forward for everything that happens next."""
    real, ahead = clock.seconds, {"by": 0.0}
    monkeypatch.setattr(clock, "seconds", lambda: real() + ahead["by"])

    def move(minutes=0, seconds=0):
        ahead["by"] += minutes * 60 + seconds

    return move


@pytest.fixture
def stale(monkeypatch):
    """stale("Runs", copy): the next read of that item returns this old copy.

    This is what a request sees when another request changes the item just after it was read.
    It is how we test a race without needing luck.
    """

    def serve(table, old_copy, times=1):
        real, left = db.get, {"times": times}

        def get(name, **key):
            ((key_name, value),) = key.items()
            if name == table and old_copy.get(key_name) == value and left["times"]:
                left["times"] -= 1
                return dict(old_copy)
            return real(name, **key)

        monkeypatch.setattr(db, "get", get)
        return left

    return serve


@pytest.fixture
def just_before(monkeypatch):
    """just_before("transact", "Needs", do): runs do() once, right before the first write of that
    kind that touches that table. Another way to make a race happen on purpose."""

    def install(kind, table, do):
        real, state = getattr(db, kind), {"done": False}

        def wrapped(*operations):
            names = [next(iter(operation.values()))["TableName"] for operation in operations]
            if not state["done"] and f"{table}Table" in names:
                state["done"] = True
                do()
            return real(*operations)

        monkeypatch.setattr(db, kind, wrapped)
        return state

    return install


@pytest.fixture
def lagging_index(monkeypatch):
    """lagging_index() freezes what the indexes show, as if they had not caught up yet.
    On AWS this lasts a moment. moto has no such delay, so without this we would not test it."""

    def freeze():
        real, frozen = db.query, {}
        keys = [("Needs", "status", s) for s in ("OPEN", "FILLED", "CLOSED")]
        keys += [("Bundles", "status", s) for s in ("AVAILABLE", "RESERVED", "IN_TRANSIT", "DELIVERED")]
        for table, key, value in keys:
            frozen[table, value] = real(table, key, value, index="byStatus")
        for run in db.client().scan(TableName="RunsTable")["Items"]:
            who = run["volunteerId"]
            frozen["Runs", who] = real("Runs", "volunteerId", who, index="byVolunteer", newest_first=True)

        def query(table, key_name, value, index=None, **options):
            if index and (table, value) in frozen:
                return frozen[table, value]
            return real(table, key_name, value, index=index, **options)

        monkeypatch.setattr(db, "query", query)

    return freeze
