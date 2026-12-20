"""Every order of two requests that happen at the same time (see interleave.py).

After every single order the stock must add up, nobody may get a server error, and what the
people were told must be what happened.
"""

import pytest
from books import check, table
from interleave import explore
from world import FAR, MIDDLE

pytestmark = pytest.mark.moto_only  # it copies moto's memory to start every order from the same state


@pytest.fixture
def every_order(world):
    """every_order(job, job, tell=...) plays all orders, and checks the books after each one."""

    def play(*jobs, tell=lambda answers: None, at_least=10):
        def after(answers, order):
            try:
                for answer in answers:
                    assert not isinstance(answer, BaseException), repr(answer)
                    assert getattr(answer, "status", 200) < 500, answer
                check()
                tell(answers)
                # A look at the app sends lost events again. Here nothing was lost, so nothing changes.
                for name in {run["volunteerId"] for run in table("Runs")}:
                    world.mine(name)
                check()
                tell(answers)
            except AssertionError as error:
                raise AssertionError(f"in the order {order}: {error}") from error

        played = explore(jobs, after)
        assert played >= at_least, f"only {played} orders, so the requests hardly met"
        return played

    return play


def run_of(volunteer):
    (run,) = [run for run in table("Runs") if run["volunteerId"] == volunteer]
    return run


def test_two_claims_on_one_bundle(world, every_order):
    need, bundle = world.need({"blanket": 100}), world.bundle()

    def tell(answers):
        assert sorted(answer.status for answer in answers) == [200, 409]
        assert world.trail(bundle).count("CLAIMED") == world.trail(bundle).count("CLAIM_REJECTED") == 1

    every_order(
        lambda: world.claim("ravi", bundle, need), lambda: world.claim("meena", bundle, need), tell=tell
    )


def test_two_claims_on_a_claim_that_ran_out(world, every_order, travel):
    need, bundle = world.need({"blanket": 100}), world.bundle()
    world.claim("late", bundle, need)
    travel(minutes=21)

    def tell(answers):
        assert sorted(answer.status for answer in answers) == [200, 409]
        assert run_of("late")["status"] == "EXPIRED"

    every_order(
        lambda: world.claim("ravi", bundle, need), lambda: world.claim("meena", bundle, need), tell=tell
    )


def test_a_takeover_and_the_old_timer(world, every_order, travel):
    need, bundle = world.need(), world.bundle()
    old = world.claim("late", bundle, need).body["run"]
    travel(minutes=21)

    def tell(answers):
        assert answers[0].status == 200 and run_of("late")["status"] == "EXPIRED"
        assert world.stored("Bundles", bundle)["claimedBy"] == "meena"
        assert world.trail(bundle).count("CLAIM_EXPIRED") == 1

    every_order(lambda: world.claim("meena", bundle, need), lambda: world.timer(old), tell=tell)


def test_a_takeover_and_the_late_volunteer_giving_back(world, every_order, travel):
    need, bundle = world.need(), world.bundle()
    old = world.claim("late", bundle, need).body["run"]
    travel(minutes=21)

    def tell(answers):
        assert answers[0].status == 200
        assert world.stored("Bundles", bundle)["claimedBy"] == "meena"

    every_order(lambda: world.claim("meena", bundle, need), lambda: world.release("late", old), tell=tell)


@pytest.mark.parametrize("other_shelter", [True, False])
def test_a_claim_and_a_need_being_closed(world, every_order, other_shelter):
    need, bundle = world.need(), world.bundle()
    if other_shelter:
        world.need(at=MIDDLE)

    def tell(answers):
        claim, close = answers
        assert close.status == 200
        if claim.status == 409:
            assert claim.code == "NEED_NOT_OPEN"
            assert world.stored("Bundles", bundle)["status"] == "AVAILABLE"
        elif other_shelter:  # it got on the list in time, so it was moved
            assert run_of("ravi")["needId"] != need["needId"]
        else:
            assert run_of("ravi")["status"] == "CANCELLED"

    every_order(lambda: world.claim("ravi", bundle, need), lambda: world.close(need), tell=tell)


@pytest.mark.parametrize("other_shelter", [True, False])
def test_a_pickup_and_a_need_being_closed(world, every_order, other_shelter):
    need = world.need()
    run = world.claimed("ravi", need)
    if other_shelter:
        world.need(at=MIDDLE)

    def tell(answers):
        status = run_of("ravi")["status"]
        if other_shelter:
            assert answers[0].status == 200 and status == "IN_TRANSIT"
        else:
            assert status == ("RETURNING" if answers[0].status == 200 else "CANCELLED")

    every_order(lambda: world.pickup("ravi", run), lambda: world.close(need), tell=tell)


def test_a_pickup_and_the_need_being_lowered(world, every_order):
    """The volunteer of the latest claim taps "I have picked it up" while the reroute is choosing.
    Whatever the order, no bundle is sent to another shelter once it is in someone's hands: the
    reroute reads the run again before it writes, and a lower may only move a claim."""
    need = world.need({"blanket": 40})
    world.need({"blanket": 40}, at=MIDDLE, by="bela")
    world.claimed("ravi", need)
    latest = world.claimed("meena", need)

    def tell(answers):
        pickup, lower = answers
        assert (pickup.status, lower.status) == (200, 200)
        for run in table("Runs"):
            assert run["status"] in ("CLAIMED", "IN_TRANSIT")  # nobody cancelled, nobody sent back
            trail = world.trail_of_bundle(run)
            if "PICKED_UP" in trail:
                assert "REROUTED" not in trail[trail.index("PICKED_UP") :]
        assert run_of("meena")["status"] == "IN_TRANSIT"
        assert run_of("ravi")["status"] == "CLAIMED"
        # One bundle of 20 is left for the 20 that are wanted, whichever of the two it is.
        assert len(world.stored("Needs", need)["incoming"]) == 1

    every_order(
        lambda: world.pickup("meena", latest),
        lambda: world.change(need, items={"blanket": 20}),
        tell=tell,
    )


def test_one_code_sent_twice(world, every_order):
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    code = world.code(run)

    def tell(answers):
        assert [answer.status for answer in answers] == [200, 200]
        assert sorted(answer.body["alreadyConfirmed"] for answer in answers) == [False, True]
        assert world.stored("Needs", need)["delivered"] == {"blanket": 20}

    every_order(lambda: world.deliver("ravi", run, code), lambda: world.deliver("ravi", run, code), tell=tell)


def test_two_deliveries_that_fill_the_shelter_together(world, every_order):
    need = world.need({"blanket": 40})
    runs = {who: world.carrying(who, need) for who in ("ravi", "meena")}
    third = world.claimed("waiting", need)
    other = world.need(at=MIDDLE)

    def tell(answers):
        assert [answer.status for answer in answers] == [200, 200]
        stored = world.stored("Needs", need)
        assert (stored["delivered"], stored["status"]) == ({"blanket": 40}, "FILLED")
        assert world.trail(need).count("FILLED") == 1
        assert world.stored("Runs", third)["needId"] == other["needId"]

    jobs = [lambda who=who, run=run: world.deliver(who, run, run["otp"]) for who, run in runs.items()]
    every_order(*jobs, tell=tell)


@pytest.mark.parametrize("other_shelter", [True, False])
def test_a_delivery_and_the_need_being_closed(world, every_order, other_shelter):
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    if other_shelter:
        world.need(at=MIDDLE)

    def tell(answers):
        deliver, status = answers[0], run_of("ravi")["status"]
        if deliver.status == 200:  # the code was right and in time: it counts where it was handed over
            assert status == "DELIVERED" and world.stored("Needs", need)["delivered"] == {"blanket": 20}
        else:
            assert status == ("IN_TRANSIT" if other_shelter else "RETURNING")
            assert world.stored("Needs", need)["delivered"] == {}

    every_order(lambda: world.deliver("ravi", run, run["otp"]), lambda: world.close(need), tell=tell)


def test_a_delivery_and_the_need_being_lowered(world, every_order):
    need, _ = world.need({"blanket": 100}), world.need(at=MIDDLE)
    first, second = world.carrying("ravi", need), world.carrying("meena", need)

    def tell(answers):
        assert [answer.status for answer in answers] == [200, 200]
        assert world.stored("Needs", need)["status"] == "FILLED"
        assert world.stored("Runs", second)["needId"] != need["needId"]

    every_order(
        lambda: world.deliver("ravi", first, first["otp"]),
        lambda: world.change(need, items={"blanket": 20}),
        tell=tell,
    )


def test_a_delivery_and_a_lower_with_a_claim_waiting(world, every_order):
    """The delivery fills the shelter, the lower makes the waiting claim surplus. Whichever comes
    first, the volunteer who has not left yet is the one who is moved."""
    need, other = world.need({"blanket": 60}), world.need({"blanket": 60}, at=MIDDLE, by="bela")
    carrying = world.carrying("ravi", need)
    waiting = world.claimed("meena", need)

    def tell(answers):
        assert [answer.status for answer in answers] == [200, 200]
        assert world.stored("Needs", need)["status"] == "FILLED"
        moved = world.stored("Runs", waiting)
        assert (moved["needId"], moved["status"]) == (other["needId"], "CLAIMED")
        assert run_of("ravi")["status"] == "DELIVERED"

    every_order(
        lambda: world.deliver("ravi", carrying, carrying["otp"]),
        lambda: world.change(need, items={"blanket": 20}),
        tell=tell,
    )


def test_a_claim_and_the_need_being_lowered(world, every_order):
    """A claim may join a need that was just lowered: the claim rule looks at what has arrived.
    Whether it joins before or after the reroute, one bundle is left for the 20 that are wanted."""
    need, bundle = world.need({"blanket": 40}), world.bundle()
    world.need({"blanket": 40}, at=MIDDLE, by="bela")
    world.claimed("meena", need)

    def tell(answers):
        claim, lower = answers
        assert (claim.status, lower.status) == (200, 200)
        stored = world.stored("Needs", need)
        assert stored["status"] == "OPEN"
        assert all(items == {"blanket": 20} for items in stored["incoming"].values())
        # One bundle is left for the 20 that are wanted. Two, if the claim was put on the list
        # after the reroute had read it: that one is moved on when the shelter fills up.
        assert 1 <= len(stored["incoming"]) <= 2
        assert sorted(run["status"] for run in table("Runs")) == ["CLAIMED", "CLAIMED"]

    every_order(
        lambda: world.claim("ravi", bundle, need),
        lambda: world.change(need, items={"blanket": 20}),
        tell=tell,
    )


def test_the_same_need_lowered_twice_at_once(world, every_order):
    """The coordinator tapped twice, or the app sent its change again after a timeout."""
    need, other = world.need({"blanket": 60}), world.need({"blanket": 60}, at=MIDDLE, by="bela")
    first = world.claimed("ravi", need)
    second, third = world.claimed("meena", need), world.claimed("john", need)

    def tell(answers):
        assert [answer.status for answer in answers] == [200, 200]
        stored = world.stored("Needs", need)
        assert (stored["items"], stored["status"]) == ({"blanket": 20}, "OPEN")
        assert stored["incoming"] == {first["runId"]: {"blanket": 20}}
        for run in (second, third):
            assert world.stored("Runs", run)["needId"] == other["needId"]

    jobs = [lambda: world.change(need, items={"blanket": 20})] * 2
    every_order(*jobs, tell=tell)


def test_one_lowered_event_delivered_twice_at_once(world, every_order, monkeypatch):
    """Two reroutes of the same lowered need at once. They read the need again before each move,
    so they pick the same run and collide on it, and the run's own condition decides."""
    need, other = world.need({"blanket": 60}), world.need({"blanket": 60}, at=MIDDLE, by="bela")
    first = world.claimed("ravi", need)
    world.claimed("meena", need)
    world.claimed("john", need)
    with monkeypatch.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        world.change(need, items={"blanket": 20})

    def tell(_):
        left = world.stored("Needs", need)["incoming"]
        # One bundle is left for the 20 that are wanted. None, if the second reroute picked its
        # first run from the need as it was before the other's move: the worst case in
        # docs/decisions.md, a shortfall the board shows and the suggestions offer again.
        assert len(left) <= 1 and set(left) <= {first["runId"]}
        for run in table("Runs"):
            assert run["status"] == "CLAIMED"  # nobody is cancelled, nobody is sent back
            assert run["rerouteCount"] <= 1  # and nobody is moved twice
            assert run["needId"] in (need["needId"], other["needId"])

    every_order(
        lambda: world.event(need, status="OPEN"), lambda: world.event(need, status="OPEN"), tell=tell
    )


def test_two_shelters_closing_while_a_run_moves_between_them(world, every_order):
    """The run leaves the first shelter for the second at the moment the second one closes."""
    first, second, third = world.need(), world.need(at=MIDDLE), world.need(at=FAR)
    run = world.carrying("ravi", first)

    def tell(_):
        stored = world.stored("Runs", run)
        assert (stored["needId"], stored["status"]) == (third["needId"], "IN_TRANSIT")

    every_order(lambda: world.close(first), lambda: world.close(second), tell=tell)


def test_one_event_delivered_twice_at_once(world, every_order, monkeypatch):
    need, _ = world.need({"blanket": 60}), world.need(at=MIDDLE)
    world.carrying("ravi", need), world.carrying("meena", need), world.claimed("john", need)
    with monkeypatch.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        world.close(need)

    def tell(_):
        assert run_of("ravi")["rerouteCount"] + run_of("meena")["rerouteCount"] == 1  # room for one only
        assert sorted((run_of("ravi")["status"], run_of("meena")["status"])) == ["IN_TRANSIT", "RETURNING"]
        assert run_of("john")["status"] == "CANCELLED"

    every_order(lambda: world.event(need), lambda: world.event(need), tell=tell)


def test_a_new_code_and_a_delivery_with_the_old_one(world, every_order):
    need = world.need()
    run = world.carrying("ravi", need)

    def tell(answers):
        new_code, deliver = answers
        if deliver.status == 200:
            assert new_code.code == "RUN_ENDED"
        else:
            assert deliver.code == "WRONG_CODE" and new_code.status == 200

    every_order(
        lambda: world.new_code("asha", run), lambda: world.deliver("ravi", run, run["otp"]), tell=tell
    )


def test_a_last_wrong_code_and_the_right_one(world, every_order):
    need = world.need()
    run = world.carrying("ravi", need)
    wrong = f"{(int(run['otp']) + 1) % 10_000:04d}"
    for _ in range(4):
        world.deliver("ravi", run, wrong)

    def tell(answers):
        bad, good = answers
        if good.status == 200:
            assert bad.code in ("WRONG_CODE", "ALREADY_DELIVERED")
        else:
            assert (bad.code, good.code) == ("WRONG_CODE", "CODE_LOCKED")

    every_order(
        lambda: world.deliver("ravi", run, wrong), lambda: world.deliver("ravi", run, run["otp"]), tell=tell
    )


def test_two_wrong_codes_when_only_one_try_is_left(world, every_order):
    run = world.carrying("ravi", world.need())
    wrong = f"{(int(run['otp']) + 1) % 10_000:04d}"
    for _ in range(4):
        world.deliver("ravi", run, wrong)

    def tell(answers):
        assert sorted(answer.code for answer in answers) == ["CODE_LOCKED", "WRONG_CODE"]
        assert run_of("ravi")["otpAttempts"] == 5

    # Each request makes only two or three calls here, so there are just six different orders.
    jobs = [lambda: world.deliver("ravi", run, wrong)] * 2
    every_order(*jobs, tell=tell, at_least=6)


def test_bringing_a_bundle_back_and_the_need_being_closed(world, every_order):
    need, _ = world.need(), world.need(at=MIDDLE)
    run = world.carrying("ravi", need)

    def tell(answers):
        assert [answer.status for answer in answers] == [200, 200]
        assert run_of("ravi")["status"] == "RETURNED"
        assert world.stored("Bundles", run)["status"] == "AVAILABLE"

    every_order(lambda: world.hand_back("ravi", run), lambda: world.close(need), tell=tell)
