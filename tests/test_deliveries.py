"""Guarantee 3: a delivery counts once. Guarantee 5: the code."""

import json

import pytest
from faults import refuse
from world import MIDDLE

from blanket import audit, db


def wrong(code):
    return f"{(int(code) + 1) % 10_000:04d}"


def test_the_right_code_moves_everything_at_once(world):
    need = world.need({"blanket": 50, "jacket": 5})
    run = world.carrying("ravi", need, {"blanket": 20, "jacket": 5})

    answer = world.deliver("ravi", run, world.code(run))

    assert answer.status == 200 and answer.body["alreadyConfirmed"] is False
    assert world.stored("Runs", run)["status"] == "DELIVERED"
    assert world.stored("Bundles", run)["status"] == "DELIVERED"
    stored = world.stored("Needs", need)
    assert stored["delivered"] == {"blanket": 20, "jacket": 5}
    assert stored["incoming"] == {}
    assert (stored["status"], stored["ledgerVersion"]) == ("OPEN", 1)
    assert world.stored("Deliveries", run)["items"] == {"blanket": 20, "jacket": 5}
    assert world.trail_of_bundle(run) == ["LOGGED", "CLAIMED", "PICKED_UP", "DELIVERED"]
    assert world.trail(need) == ["POSTED", "RUN_ADDED", "DELIVERED"]


def test_a_need_is_full_when_everything_it_asked_for_has_arrived(world):
    need = world.need({"blanket": 20, "jacket": 5})
    first = world.carrying("ravi", need, {"blanket": 25})
    second = world.carrying("meena", need, {"jacket": 5})
    world.deliver("ravi", first, world.code(first))
    assert world.stored("Needs", need)["status"] == "OPEN"
    world.deliver("meena", second, world.code(second))
    stored = world.stored("Needs", need)
    assert stored["status"] == "FILLED"
    assert stored["delivered"] == {"blanket": 25, "jacket": 5}  # the bundle arrived whole
    assert world.trail(need)[-2:] == ["DELIVERED", "FILLED"]


def test_the_same_code_again_changes_nothing(world):
    run = world.carrying("ravi", world.need())
    code = world.code(run)
    world.deliver("ravi", run, code)
    before = world.everything()
    again = world.deliver("ravi", run, code)
    assert again.status == 200 and again.body["alreadyConfirmed"] is True
    assert world.everything() == before


def test_a_parallel_request_with_an_old_copy_is_refused(world, stale):
    """Two taps at once. Both read IN_TRANSIT. The second must not count again."""
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    copy, code = world.stored("Runs", run), world.code(run)
    world.deliver("ravi", run, code)
    before = world.everything()

    seen = stale("Runs", copy)
    answer = world.deliver("ravi", run, code)

    assert seen["times"] == 0
    assert answer.status == 200 and answer.body["alreadyConfirmed"] is True
    assert world.everything() == before
    assert world.stored("Needs", need)["delivered"] == {"blanket": 20}


def test_two_deliveries_to_one_shelter_at_once_are_both_counted(world, stale):
    """The second request read the totals before the first one was written. Without the version
    check it would write 20 over 20, and 20 blankets would vanish from the count."""
    need = world.need({"blanket": 100})
    first, second = world.carrying("ravi", need), world.carrying("meena", need)
    copy = world.stored("Needs", need)
    world.deliver("ravi", first, world.code(first))

    seen = stale("Needs", copy)
    answer = world.deliver("meena", second, world.code(second))

    assert seen["times"] == 0
    assert answer.status == 200
    stored = world.stored("Needs", need)
    assert (stored["delivered"], stored["ledgerVersion"]) == ({"blanket": 40}, 2)


def test_a_delivery_and_a_change_of_the_need_at_once(world, just_before):
    """The coordinator lowers the need from 100 to 20 while the delivery of 20 is being written.
    The delivery must notice that the need is now full."""
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    race = just_before("transact", "Deliveries", lambda: world.change(need, items={"blanket": 20}))
    assert world.deliver("ravi", run, world.code(run)).status == 200
    assert race["done"]
    assert world.stored("Needs", need)["status"] == "FILLED"


def test_a_delivery_at_the_moment_the_need_is_closed_still_counts(world, just_before, monkeypatch):
    """The coordinator gave the code, so the blankets are in the shelter. The count says so."""
    monkeypatch.setattr("blanket.events.need_changed", lambda *_: None)  # on AWS it comes a moment later
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    just_before("transact", "Deliveries", lambda: world.close(need))
    assert world.deliver("ravi", run, world.code(run)).status == 200
    stored = world.stored("Needs", need)
    assert (stored["status"], stored["delivered"]) == ("CLOSED", {"blanket": 20})


def test_a_delivery_never_touches_a_bundle_that_another_run_holds(world):
    """This cannot happen as long as every other rule holds. If it ever does, refuse and change nothing."""
    run = world.carrying("ravi", world.need())
    db.write(
        db.update("Bundles", {"bundleId": run["bundleId"]}, "SET #runId = :x", None, {":x": "run-other"})
    )
    before = world.everything()
    assert world.deliver("ravi", run, world.code(run)).code == "BUSY"
    assert world.everything() == before


@pytest.mark.logs_errors
def test_a_fault_in_the_database_is_an_error_not_a_refusal(world):
    run = world.carrying("ravi", world.need())
    reasons = [{"Code": "ThrottlingError"}]
    seen = refuse("TransactWriteItems", "TransactionCanceledException", times=99, CancellationReasons=reasons)
    answer = world.deliver("ravi", run, world.code(run))
    assert (answer.status, answer.code) == (500, "INTERNAL")
    assert seen["calls"] == 1


# ---------------------------------------------------------------------- codes ---


def test_a_wrong_code_is_counted_and_after_five_even_the_right_one_is_refused(world):
    need = world.need()
    run = world.carrying("ravi", need)
    code = world.code(run)
    left = []
    for _ in range(5):
        answer = world.deliver("ravi", run, wrong(code))
        assert (answer.status, answer.code) == (400, "WRONG_CODE")
        left.append(answer.body["triesLeft"])
    assert left == [4, 3, 2, 1, 0]
    assert (locked := world.deliver("ravi", run, code)).code == "CODE_LOCKED" and locked.status == 423
    assert world.deliver("ravi", run, wrong(code)).code == "CODE_LOCKED"
    assert world.stored("Needs", need)["delivered"] == {}
    assert world.stored("Runs", run)["otpAttempts"] == 5


def test_a_new_code_unlocks_the_run_and_the_old_code_is_dead(world):
    run = world.carrying("ravi", world.need())
    old = world.code(run)
    for _ in range(5):
        world.deliver("ravi", run, wrong(old))
    new = world.new_code("asha", run).body["run"]["otp"]
    assert new != old
    assert world.deliver("ravi", run, old).code == "WRONG_CODE"
    assert world.deliver("ravi", run, new).status == 200


def test_wrong_codes_sent_in_parallel_cannot_get_extra_tries(world, stale):
    """Ten requests that all read "0 tries so far". Only five may count, the rest are locked."""
    run = world.carrying("ravi", world.need())
    copy = world.stored("Runs", run)
    answers = []
    for _ in range(10):
        stale("Runs", copy)
        answers.append(world.deliver("ravi", run, wrong(copy["otp"])).code)
    assert answers == ["WRONG_CODE"] * 5 + ["CODE_LOCKED"] * 5
    assert world.stored("Runs", run)["otpAttempts"] == 5


def test_the_right_code_with_an_old_copy_cannot_open_a_locked_run(world, stale):
    need = world.need()
    run = world.carrying("ravi", need)
    copy = world.stored("Runs", run)
    for _ in range(5):
        world.deliver("ravi", run, wrong(copy["otp"]))
    seen = stale("Runs", copy)
    assert world.deliver("ravi", run, copy["otp"]).code == "CODE_LOCKED"
    assert seen["times"] == 0
    assert world.stored("Needs", need)["delivered"] == {}


def test_a_code_that_was_replaced_meanwhile_is_refused(world, stale):
    run = world.carrying("ravi", world.need())
    copy = world.stored("Runs", run)
    world.new_code("asha", run)
    stale("Runs", copy)
    assert world.deliver("ravi", run, copy["otp"]).code == "WRONG_CODE"


def test_only_the_coordinator_of_the_need_gets_the_code(world):
    need = world.need(by="asha")
    run = world.carrying("ravi", need)
    assert [r["otp"] for r in world.incoming(need, by="asha").body["runs"]] == [world.code(run)]
    assert world.incoming(need, by="someone-else").code == "NOT_YOUR_NEED"
    assert world.new_code("someone-else", run).code == "NOT_YOUR_NEED"
    assert "otp" not in json.dumps([world.mine("ravi"), world.pickup("ravi", run).body])


def test_no_code_is_ever_written_to_the_trail(world):
    need = world.need()
    run = world.carrying("ravi", need)
    first = world.code(run)
    world.deliver("ravi", run, wrong(first))
    second = world.new_code("asha", run).body["run"]["otp"]
    world.deliver("ravi", run, second)
    rows = audit.history("bundle", run["bundleId"]) + audit.history("need", need["needId"])
    values = {str(value) for row in rows for value in row.values()}
    assert not values & {first, second, wrong(first)}


# ------------------------------------------------------------- wrong moments ---


def test_codes_only_work_on_the_road(world):
    need = world.need(at=MIDDLE)
    run = world.claimed("ravi", need)
    code = world.code(run)
    assert world.deliver("ravi", run, code).code == "NOT_PICKED_UP"
    assert world.deliver("meena", run, code).code == "NOT_YOUR_RUN"
    world.release("ravi", run)
    assert world.deliver("ravi", run, code).code == "RUN_ENDED"


def test_another_code_after_the_delivery_is_not_a_second_confirmation(world):
    run = world.carrying("ravi", world.need())
    code = world.code(run)
    world.deliver("ravi", run, code)
    assert world.deliver("ravi", run, wrong(code)).code == "ALREADY_DELIVERED"
    assert db.get("Runs", runId=run["runId"])["otpAttempts"] == 0
