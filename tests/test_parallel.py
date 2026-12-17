"""Requests that really run side by side, each in its own thread.

moto does not promise to be atomic when threads use it at once, so every single database call takes
a lock. That is what DynamoDB promises: one call happens completely or not at all. Between the calls
anything can happen, and every call first waits a random moment, as on a network.

On DynamoDB Local (see README) there is no lock: the calls themselves run in parallel too, and
Amazon's own program decides who wins. tools/prove.py against the deployed API stays the real test.
"""

import random
import threading
from concurrent.futures import ThreadPoolExecutor
from time import sleep as really_sleep  # conftest.py switches time.sleep off

import books
import pytest
from botocore.client import BaseClient
from test_simulation import PEOPLE, PLACES, Crowd

from blanket import db


@pytest.fixture(autouse=True)
def one_call_at_a_time(monkeypatch):
    monkeypatch.setattr(db.time, "sleep", really_sleep)
    if books.DYNAMODB_LOCAL:
        return  # a real database looks after itself: no lock, all calls in parallel
    lock, real = threading.Lock(), BaseClient._make_api_call

    def call(client, operation, params):
        really_sleep(random.uniform(0, 0.003))
        with lock:
            return real(client, operation, params)

    monkeypatch.setattr(BaseClient, "_make_api_call", call)
    monkeypatch.setattr(books, "looking", lock)


@pytest.fixture
def everyone_reads_first(monkeypatch):
    """The hardest case: nobody may write until all of them have read the same old state."""

    def install(table, people):
        together, saw, real = threading.Barrier(people, timeout=60), {}, db.get
        test_thread = threading.get_ident()

        def get(name, **key):
            item = real(name, **key)
            me = threading.get_ident()
            # The test itself also reads, before and after. Only the people wait for each other.
            if name == table and me not in saw and me != test_thread:
                saw[me] = item["status"]
                together.wait()
            return item

        monkeypatch.setattr(db, "get", get)
        return saw

    return install


def side_by_side(jobs):
    with ThreadPoolExecutor(len(jobs)) as pool:
        return [future.result() for future in [pool.submit(job) for job in jobs]]


def test_100_volunteers_who_all_saw_the_bundle_free(world, everyone_reads_first):
    need, bundle = world.need(), world.bundle()
    saw = everyone_reads_first("Bundles", people=100)

    answers = side_by_side([lambda n=n: world.claim(f"volunteer-{n}", bundle, need) for n in range(100)])

    assert list(saw.values()) == ["AVAILABLE"] * 100
    (winner,) = [answer.body["run"] for answer in answers if answer.status == 200]
    assert [answer.code for answer in answers if answer.status != 200] == ["BUNDLE_TAKEN"] * 99
    trail = world.trail(bundle)
    assert (trail.count("CLAIMED"), trail.count("CLAIM_REJECTED")) == (1, 99)
    assert world.stored("Bundles", bundle)["runId"] == winner["runId"]
    books.check()


def test_one_code_10_times_and_all_saw_the_run_on_the_road(world, everyone_reads_first):
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    saw = everyone_reads_first("Runs", people=10)

    answers = side_by_side([lambda: world.deliver("ravi", run, run["otp"])] * 10)

    assert list(saw.values()) == ["IN_TRANSIT"] * 10
    assert [answer.status for answer in answers] == [200] * 10
    assert sorted(answer.body["alreadyConfirmed"] for answer in answers) == [False] + [True] * 9
    assert world.stored("Needs", need)["delivered"] == {"blanket": 20}
    assert world.trail_of_bundle(run).count("DELIVERED") == 1
    books.check()


@pytest.mark.parametrize("seed", range(4))
def test_a_crowd_that_does_everything_at_once(world, travel, seed):
    crowds = [Crowd(world, travel, seed=100 * seed + n) for n in range(12)]
    for _ in range(8):
        world.bundle(crowds[0].items()), world.need(crowds[0].items(), at=crowds[0].dice.choice(PLACES))

    side_by_side([lambda crowd=crowd: [crowd.step() for _ in range(40)] for crowd in crowds])

    for name in PEOPLE:
        world.mine(name)  # everybody looks at the app once more
    books.check()
    done = sum((crowd.done for crowd in crowds), start=type(crowds[0].done)())
    assert not [act for act in done if act[1] == 500]
    assert done["claim", 200] >= 20 and done["deliver", 200] >= 5
