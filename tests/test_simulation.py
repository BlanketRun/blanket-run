"""Many people doing random things, also wrong things at wrong moments. After every single step
the stock has to add up. This looks for the cases nobody thought of."""

import random
from collections import Counter

import pytest
from moto.core import DEFAULT_ACCOUNT_ID
from moto.dynamodb.models import dynamodb_backends
from world import DROP, FAR, MIDDLE, NEAR

from blanket import db

PLACES = (DROP, NEAR, MIDDLE, FAR)
PEOPLE = ("ravi", "meena", "john", "fatima")
HOW_OFTEN = {
    "need": 6, "bundle": 10, "claim": 24, "pickup": 18, "deliver": 18, "wrong": 3, "release": 3,
    "return": 4, "close": 3, "lower": 3, "wait": 3, "timer": 4, "code": 2,
}  # fmt: skip


def table(name):
    """Everything in a table, straight from moto's memory: a scan after every step is very slow."""
    stored = dynamodb_backends[DEFAULT_ACCOUNT_ID][db.client().meta.region_name].tables[f"{name}Table"]
    return [{name: value.cast_value for name, value in item.attrs.items()} for item in stored.all_items()]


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

    # What the shelters counted is exactly what was delivered, no more and no less.
    for need in needs.values():
        arrived = Counter()
        for delivery in deliveries.values():
            if delivery["needId"] == need["needId"]:
                arrived.update(delivery["items"])
        assert need["delivered"] == dict(arrived)
        full = all(need["delivered"].get(k, 0) >= asked for k, asked in need["items"].items())
        assert (need["status"] == "FILLED") == full or need["status"] == "CLOSED"


class Crowd:
    def __init__(self, world, travel, seed):
        self.world, self.travel, self.dice = world, travel, random.Random(seed)
        self.done = Counter()

    def items(self):
        kinds = self.dice.sample(("blanket", "jacket", "sleeping_bag"), self.dice.choice((1, 1, 2)))
        return {kind: self.dice.choice((5, 10, 20)) for kind in kinds}

    def a_run(self, *statuses):
        found = [r for r in table("Runs") if r["status"] in statuses]
        return self.dice.choice(sorted(found, key=lambda r: r["runId"])) if found else None

    def step(self):
        world, dice = self.world, self.dice
        act = dice.choices(list(HOW_OFTEN), HOW_OFTEN.values())[0]
        who = dice.choice(PEOPLE)
        answer = None
        if act == "need":
            world.need(self.items(), at=dice.choice(PLACES), urgency=dice.choice(("low", "high", "critical")))
        elif act == "bundle":
            world.bundle(self.items(), at=dice.choice(PLACES))
        elif act == "claim":
            bundles, needs = table("Bundles"), table("Needs")
            if dice.random() < 0.85:  # mostly what the app suggests, sometimes any bundle and any need
                best = world.suggested()
                bundles, needs = ([dice.choice(best)],) * 2 if best else ([], [])
            if bundles and needs:
                answer = world.claim(who, dice.choice(bundles), dice.choice(needs))
        elif act in ("close", "lower"):
            if needs := table("Needs"):
                need = dice.choice(needs)
                answer = (
                    world.close(need)
                    if act == "close"
                    else world.change(need, items={"blanket": dice.choice((1, 10))})
                )
        elif act == "wait":
            self.travel(minutes=dice.choice((1, 10, 21)))
        else:
            wanted = {
                "pickup": ("CLAIMED",), "timer": ("CLAIMED",), "release": ("CLAIMED",),
                "return": ("RETURNING", "RETURNING", "IN_TRANSIT"),
            }.get(act, ("IN_TRANSIT",))  # fmt: skip
            # Mostly sensible, sometimes on a run where it makes no sense.
            run = (
                self.a_run(*wanted)
                if dice.random() < 0.85
                else self.a_run("DELIVERED", "EXPIRED", "CANCELLED", "RETURNED")
            )
            if run:
                owner, otp = run["volunteerId"], run["otp"]
                answer = {
                    "pickup": lambda: world.pickup(owner, run),
                    "deliver": lambda: world.deliver(owner, run, otp),
                    "wrong": lambda: world.deliver(owner, run, f"{(int(otp) + 1) % 10_000:04d}"),
                    "release": lambda: world.release(owner, run),
                    "return": lambda: world.hand_back(owner, run),
                    "timer": lambda: world.timer(run),
                    "code": lambda: world.new_code("asha", run),
                }[act]()
        self.done[act, getattr(answer, "status", None)] += 1


@pytest.mark.parametrize("seed", range(12))
def test_the_stock_adds_up_after_every_step(world, travel, seed):
    crowd = Crowd(world, travel, seed)
    for _ in range(5):
        world.bundle(crowd.items()), world.need(crowd.items(), at=crowd.dice.choice(PLACES))
    for _ in range(120):
        crowd.step()
        check()
    # The test is only worth something if the interesting things really happened.
    assert crowd.done["claim", 200] >= 5
    assert crowd.done["deliver", 200] >= 1
