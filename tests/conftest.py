import contextlib
import logging
import os

import cfn
import dynamo_lint
import pytest
from books import DYNAMODB_LOCAL
from cloud import Cloud
from iam import Guard
from local_app import LocalApp
from moto import mock_aws
from world import World

from blanket import clock, db, events, reroute, timers

TEMPLATE = cfn.load()
APP = LocalApp(TEMPLATE)

# Nothing in these tests leaves this computer: moto plays AWS. boto3 still wants a Region and a
# key to exist. The key is fake on purpose, so a mistake here can never reach a real account.
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
os.environ["AWS_ACCESS_KEY_ID"] = os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"


def pytest_collection_modifyitems(items):
    for item in items:
        if DYNAMODB_LOCAL and item.get_closest_marker("moto_only"):
            item.add_marker(pytest.mark.skip(reason="looks inside moto"))


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    """A fresh, empty set of tables for every test, and the settings from the template. People are
    signed in as on AWS, so what we test is what gets deployed."""
    for name, value in (APP.settings() | {"AUTH_MODE": cfn.environment(TEMPLATE)["AUTH_MODE"]}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(db.time, "sleep", lambda _: None)  # one request at a time: nobody to wait for
    with contextlib.nullcontext() if DYNAMODB_LOCAL else mock_aws():
        db.client.cache_clear()
        if DYNAMODB_LOCAL:
            cfn.delete_tables(db.client(), TEMPLATE)
        cfn.create_tables(db.client(), TEMPLATE)
        dynamo_lint.install(db.client())
        yield
    db.client.cache_clear()


@pytest.fixture(autouse=True)
def iam(aws, monkeypatch):
    """Every call is checked against the policy of the Lambda that makes it."""
    guard = Guard(TEMPLATE)
    guard.watch_dynamodb(db.client())

    real_call, real_event = LocalApp.call, events.need_changed
    real_reroute, real_timer = reroute.reroute_need, timers.start

    def call(app, function, event):
        with guard.acting_as(function):
            return real_call(app, function, event)

    def need_changed(need_id, status):
        guard.need("events:PutEvents", "Bus")
        return real_event(need_id, status)

    def reroute_need(need_id):  # on AWS this is another Lambda, with its own policy
        with guard.acting_as("RerouteFunction"):
            return real_reroute(need_id)

    def start(run):
        guard.need("scheduler:CreateSchedule", "ClaimTimers")
        guard.need("iam:PassRole", "SchedulerRole")
        return real_timer(run)

    monkeypatch.setattr(LocalApp, "call", call)
    monkeypatch.setattr(events, "need_changed", need_changed)
    monkeypatch.setattr(reroute, "reroute_need", reroute_need)
    monkeypatch.setattr(timers, "start", start)
    return guard


@pytest.fixture
def demo(aws, monkeypatch):
    """People sign in as they do at tools/local_api.py, with its own settings."""
    for name, value in APP.settings().items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def world():
    return World(APP)


@pytest.fixture
def cloud(aws):
    """The user pool of a deployed stack, with nobody in it yet."""
    return Cloud(TEMPLATE)


@pytest.fixture(autouse=True)
def no_hidden_errors(caplog, request):
    """Some errors are only logged, so that a volunteer still gets an answer. Not in tests."""
    yield
    if request.node.get_closest_marker("logs_errors"):
        return
    errors = [
        f"{record.getMessage()}: {record.exc_info[1] if record.exc_info else ''}"
        for record in caplog.get_records("call")
        if record.levelno >= logging.ERROR
    ]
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
