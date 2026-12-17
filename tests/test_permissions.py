"""The policies in template.yaml fit the code exactly.

conftest.py already refuses every call that a Lambda's policy does not allow, in all tests. Here
is the other direction: a policy must not allow anything the code never does.
"""

import cfn
from conftest import TEMPLATE
from faults import refuse
from world import FAR, MIDDLE


def test_no_policy_allows_more_than_the_code_uses(world, iam, travel, monkeypatch):
    """One long evening that makes every Lambda do everything it can do."""
    need = world.need({"blanket": 60})
    world.board(), world.send("GET", "/bundles", "o", "organiser")
    world.send("GET", f"/needs/{need['needId']}", "a", "coordinator")

    expired = world.claimed("late", need)
    world.claim("loser", {"bundleId": expired["bundleId"]}, need)
    travel(minutes=21)
    world.timer(expired)

    again = world.claimed("late again", need)
    travel(minutes=21)
    world.claim("takeover", {"bundleId": again["bundleId"]}, need)
    world.pickup("late again", again)

    reasons = [{"Code": "TransactionConflict"}]
    released = world.claimed("gives up", need)
    refuse("TransactWriteItems", "TransactionCanceledException", CancellationReasons=reasons)
    world.pickup("gives up", released)
    world.send("GET", f"/bundles/{released['bundleId']}", "o", "organiser")
    world.hand_back("gives up", released)
    world.release("gives up", world.claimed("gives up", need))

    carrying, waiting = world.carrying("ravi", need), world.claimed("meena", need)
    late = world.claimed("too late", need)
    world.incoming(need), world.new_code("asha", carrying)
    world.deliver("ravi", carrying, "0000" if world.code(carrying) != "0000" else "0001")
    world.need(at=MIDDLE)
    assert {carrying["runId"], waiting["runId"], late["runId"]} <= set(
        world.stored("Needs", need)["incoming"]
    )
    travel(minutes=21)
    world.close(need)

    last = world.need(at=FAR)
    world.deliver("x", done := world.carrying("x", last), world.code(done))
    world.mine("ravi"), world.suggested(), world.send("GET", "/runs/active", "x", "donor")
    world.send("GET", f"/runs/{done['runId']}", "x", "donor")
    world.send("GET", f"/audit/bundle/{done['bundleId']}", "o", "organiser")

    # An event that gets lost is sent again by GET /runs/mine.
    lost = world.need()
    world.carrying("john", lost)
    with monkeypatch.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        world.close(lost)
    world.mine("john")

    unused = {name: allowed - iam.used[name] for name, allowed in iam.allowed.items()}
    assert {name: extra for name, extra in unused.items() if extra} == {}


def test_writers_can_only_add_to_the_trail_and_the_reader_can_only_read_it(iam):
    on_audit = {
        name: {action for action, resource in allowed if resource.startswith("AuditTable")}
        for name, allowed in iam.allowed.items()
    }
    assert on_audit.pop("AuditFunction") == {"dynamodb:Query"}
    assert set(map(frozenset, on_audit.values())) == {frozenset({"dynamodb:PutItem"})}


def test_no_policy_uses_a_star():
    for name, properties in cfn.functions(TEMPLATE).items():
        for policy in properties["Policies"]:
            for statement in policy["Statement"]:
                actions = statement["Action"]
                for action in actions if isinstance(actions, list) else [actions]:
                    assert "*" not in action, name
                assert statement["Resource"] != "*", name
