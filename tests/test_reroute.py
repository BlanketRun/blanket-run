"""Guarantee 4: no run is left heading to a shelter that is full or closed."""

import pytest
from world import FAR, MIDDLE, NEAR

from blanket import db, reroute
from blanket.errors import Busy


def fill(world, need, volunteer="first"):
    """Bring everything the shelter still asks for."""
    run = world.carrying(volunteer, need, need["items"])
    assert world.deliver(volunteer, run, world.code(run)).status == 200


def test_when_a_shelter_fills_up_the_next_run_gets_a_new_shelter_and_a_new_code(world):
    full, other = world.need(name="Full"), world.need(at=MIDDLE, name="Other", by="bela")
    run = world.carrying("ravi", full)
    old_code = world.code(run)

    fill(world, full)

    (seen,) = [r for r in world.mine("ravi") if r["runId"] == run["runId"]]
    assert seen["status"] == "IN_TRANSIT"
    assert seen["shelter"]["name"] == "Other" and seen["rerouteCount"] == 1
    assert seen["reroutedFrom"] == {"needId": full["needId"], "name": "Full", "because": "FILLED"}
    assert world.stored("Needs", full)["incoming"] == {}
    assert world.stored("Needs", other)["incoming"] == {run["runId"]: {"blanket": 20}}

    new_code = world.incoming(other, by="bela").body["runs"][0]["otp"]
    assert new_code != old_code
    assert world.deliver("ravi", run, old_code).code == "WRONG_CODE"
    assert world.deliver("ravi", run, new_code).status == 200
    assert world.stored("Needs", full)["delivered"] == {"blanket": 20}  # only the first run
    assert world.stored("Needs", other)["status"] == "FILLED"
    assert world.trail_of_bundle(run) == [
        "LOGGED", "CLAIMED", "PICKED_UP", "REROUTED", "WRONG_CODE", "DELIVERED",
    ]  # fmt: skip


def test_it_picks_the_best_other_shelter(world):
    closing = world.need()
    world.need(at=FAR, name="Far")
    world.need(at=MIDDLE, name="Nearer")
    world.need({"jacket": 20}, name="Needs jackets only")
    run = world.carrying("ravi", closing)
    world.close(closing)
    assert world.stored("Runs", run)["shelter"]["name"] == "Nearer"


def test_a_run_that_is_not_picked_up_yet_is_moved_too(world):
    closing, other = world.need(), world.need(at=MIDDLE)
    run = world.claimed("ravi", closing)
    world.close(closing)
    stored = world.stored("Runs", run)
    assert (stored["status"], stored["needId"]) == ("CLAIMED", other["needId"])
    assert stored["claimExpiresAt"] == run["claimExpiresAt"]  # no extra time
    assert world.pickup("ravi", run).status == 200


def test_no_other_shelter_and_not_picked_up_cancels_the_run_and_frees_the_bundle(world):
    need = world.need()
    run = world.claimed("ravi", need)
    world.close(need)
    stored = world.stored("Runs", run)
    assert (stored["status"], stored["endReason"]) == ("CANCELLED", "NEED_CLOSED")
    assert world.stored("Bundles", run)["status"] == "AVAILABLE"
    assert world.stored("Needs", need)["incoming"] == {}


def test_no_other_shelter_and_already_carrying_asks_for_the_bundle_back(world):
    need = world.need()
    run = world.carrying("ravi", need)
    code = world.code(run)
    world.close(need)

    assert world.stored("Runs", run)["status"] == "RETURNING"
    assert world.stored("Bundles", run)["status"] == "IN_TRANSIT"  # still with Ravi, not in stock
    assert world.stored("Needs", need)["incoming"] == {}
    assert world.deliver("ravi", run, code).code == "RETURN_ASKED"

    assert world.hand_back("ravi", run).body["run"]["status"] == "RETURNED"
    bundle = world.stored("Bundles", run)
    assert bundle["status"] == "AVAILABLE" and "runId" not in bundle
    before = world.everything()
    assert world.hand_back("ravi", run).status == 200  # a second tap
    assert world.everything() == before
    assert world.trail_of_bundle(run)[-2:] == ["RETURN_ASKED", "RETURNED"]


def test_a_volunteer_who_cannot_finish_may_bring_the_bundle_back(world):
    need = world.need()
    run = world.carrying("ravi", need)
    assert world.hand_back("ravi", run).status == 200
    assert world.stored("Bundles", run)["status"] == "AVAILABLE"
    assert world.stored("Needs", need)["incoming"] == {}


def test_lowering_a_need_to_what_has_arrived_also_reroutes(world):
    """The shelter's needs change mid-route."""
    need, other = world.need({"blanket": 60}), world.need(at=MIDDLE)
    first, second = world.carrying("ravi", need), world.carrying("meena", need)
    world.deliver("ravi", first, world.code(first))
    assert world.change(need, items={"blanket": 20}).body["need"]["status"] == "FILLED"
    assert world.stored("Runs", second)["needId"] == other["needId"]


def test_volunteers_already_carrying_choose_first(world):
    closing = world.need({"blanket": 60})
    waiting = world.claimed("waiting", closing)
    carrying = world.carrying("carrying", closing)
    other = world.need(at=MIDDLE)  # room for one bundle only
    world.close(closing)
    assert world.stored("Runs", carrying)["needId"] == other["needId"]
    assert world.stored("Runs", waiting)["status"] == "CANCELLED"


def test_a_claim_that_ran_out_is_not_moved_but_closed(world, travel):
    closing, other = world.need(), world.need(at=MIDDLE)
    run = world.claimed("ravi", closing)
    travel(minutes=21)
    world.close(closing)
    assert world.stored("Runs", run)["status"] == "EXPIRED"
    assert world.stored("Bundles", run)["status"] == "AVAILABLE"
    assert world.stored("Needs", other)["incoming"] == {}


def test_a_run_can_be_rerouted_more_than_once(world):
    first, second, third = world.need(name="1"), world.need(at=MIDDLE, name="2"), world.need(at=FAR, name="3")
    run = world.carrying("ravi", first)
    for need in (first, second):
        world.close(need)
    stored = world.stored("Runs", run)
    assert (stored["needId"], stored["rerouteCount"]) == (third["needId"], 2)
    world.close(third)
    assert world.stored("Runs", run)["status"] == "RETURNING"


# ---------------------------------------------------------------------- races ---


def test_the_new_shelter_closes_while_the_run_is_being_moved_to_it(world, just_before):
    closing, best = world.need(), world.need(at=MIDDLE, name="Best")
    second_best = world.need(at=FAR, name="Second best")
    run = world.carrying("ravi", closing)
    real_close = world.close

    def close_best():
        assert real_close(best).status == 200

    # The first write that touches Needs during the reroute is the move itself.
    db_need = world.stored("Needs", closing)
    db.write(db.update("Needs", {"needId": closing["needId"]}, "SET #status = :c", None, {":c": "CLOSED"}))
    race = just_before("transact", "Needs", close_best)
    outcome = reroute.reroute_need(closing["needId"])

    assert race["done"] and db_need["incoming"]
    assert outcome == {run["runId"]: "MOVED"}
    assert world.stored("Runs", run)["needId"] == second_best["needId"]
    assert world.stored("Needs", best)["incoming"] == {}


@pytest.fixture
def reroute_with_old_copies(monkeypatch):
    """Run the reroute of a need as if it had read the need and the run before the last change."""

    def start(need, run):
        runs_seen, needs_seen = [run, run], [need]  # it reads the run twice: for the order, for the move
        with monkeypatch.context() as patch:
            settled, get = db.get_settled, db.get
            patch.setattr(db, "get_settled", lambda t, **k: runs_seen.pop() if runs_seen else settled(t, **k))
            patch.setattr(
                db, "get", lambda t, **k: needs_seen.pop() if needs_seen and t == "Needs" else get(t, **k)
            )
            outcome = reroute.reroute_need(need["needId"])
        assert not runs_seen and not needs_seen, "the old copies were not used"
        return outcome

    return start


@pytest.mark.parametrize("other_shelter", [True, False])
def test_a_delivery_wins_against_a_reroute_that_read_too_early(
    world, monkeypatch, reroute_with_old_copies, other_shelter
):
    """The volunteer hands over the blankets at the moment the reroute looks at the run. A
    delivered run must not be sent on, and must not be asked to come back."""
    need = world.need({"blanket": 100})
    if other_shelter:
        world.need(at=MIDDLE)
    run = world.carrying("ravi", need)
    with monkeypatch.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        world.close(need)
    old_need = world.stored("Needs", need)
    world.deliver("ravi", run, run["otp"])
    before = world.everything()

    assert reroute_with_old_copies(old_need, run) == {run["runId"]: "ALREADY_GONE"}
    assert world.everything() == before


@pytest.mark.parametrize("picked_up", [True, False])
def test_two_reroutes_of_the_same_run_at_once_move_it_once(
    world, monkeypatch, reroute_with_old_copies, picked_up
):
    """EventBridge may deliver an event twice. The second one read the run before the first moved it.
    Without the check on the run's shelter, the run would end up on two lists, or be cancelled."""
    need = world.need()
    run = world.carrying("ravi", need) if picked_up else world.stored("Runs", world.claimed("ravi", need))
    with monkeypatch.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        world.close(need)
    old_need = world.stored("Needs", need)
    other = world.need(at=MIDDLE)
    reroute.reroute_need(need["needId"])
    assert world.stored("Runs", run)["needId"] == other["needId"]
    before = world.everything()

    assert reroute_with_old_copies(old_need, run) == {run["runId"]: "ALREADY_GONE"}
    assert world.everything() == before


def test_an_index_that_lags_does_not_send_a_run_to_a_closed_shelter(world, lagging_index):
    closing, closed = world.need(), world.need(at=NEAR, name="Closed a moment ago")
    still_open = world.need(at=FAR)
    run = world.carrying("ravi", closing)
    lagging_index()  # from here on the index still lists all three as open
    world.close(closed)
    world.close(closing)
    assert world.stored("Runs", run)["needId"] == still_open["needId"]


def test_an_index_that_lags_does_not_hide_a_reroute_from_the_volunteer(world, lagging_index):
    closing = world.need()
    world.need(at=MIDDLE, name="New place")
    world.carrying("ravi", closing)
    lagging_index()
    world.close(closing)
    assert [run["shelter"]["name"] for run in world.mine("ravi")] == ["New place"]


def test_a_reroute_wins_against_a_delivery_that_read_too_early(world, stale):
    """The run moves while the volunteer's request with the old code is on its way."""
    need, other = world.need(), world.need(at=MIDDLE)
    run = world.carrying("ravi", need)
    copy = world.stored("Runs", run)
    world.close(need)

    seen = stale("Runs", copy)
    answer = world.deliver("ravi", run, copy["otp"])

    assert seen["times"] == 0
    assert answer.code == "WRONG_CODE"
    assert world.stored("Needs", need)["delivered"] == {}
    assert world.stored("Needs", other)["delivered"] == {}


def test_pickup_while_the_run_is_being_moved_keeps_the_new_shelter(world, stale):
    need, other = world.need(), world.need(at=MIDDLE)
    run = world.claimed("ravi", need)
    copy = world.stored("Runs", run)
    world.close(need)
    seen = stale("Runs", copy)
    assert world.pickup("ravi", run).body["run"]["needId"] == other["needId"]
    assert seen["times"] == 0


def test_the_same_event_twice_moves_a_run_once(world):
    need = world.need()
    world.need(at=MIDDLE), world.need(at=FAR)
    run = world.carrying("ravi", need)
    world.close(need)
    before = world.everything()
    assert reroute.reroute_need(need["needId"]) == {}
    assert world.everything() == before
    assert world.stored("Runs", run)["rerouteCount"] == 1


def test_a_lost_event_is_sent_again_when_the_volunteer_looks(world, monkeypatch):
    """The Lambda died after the need was closed and before anyone was told."""
    need, other = world.need(), world.need(at=MIDDLE)
    run = world.carrying("ravi", need)
    with monkeypatch.context() as broken:
        broken.setattr("blanket.events.need_changed", lambda *_: None)
        world.close(need)
        world.mine("ravi")
    assert world.stored("Runs", run)["needId"] == need["needId"]  # stuck

    world.mine("ravi")  # the app asks every few seconds

    assert world.stored("Runs", run)["needId"] == other["needId"]


def test_an_open_need_is_never_rerouted(world):
    need = world.need()
    world.need(at=MIDDLE)
    world.carrying("ravi", need)
    before = world.everything()
    assert reroute.reroute_need(need["needId"]) == {}
    assert reroute.reroute_need("need-unknown") == {}
    assert world.everything() == before


@pytest.mark.logs_errors
def test_one_run_that_cannot_be_moved_does_not_stop_the_others(world, monkeypatch):
    need = world.need({"blanket": 60})
    stuck, fine = world.carrying("ravi", need), world.carrying("meena", need)
    real = reroute._move

    def move(run_id, from_need):
        if run_id == stuck["runId"]:
            raise Busy()
        return real(run_id, from_need)

    monkeypatch.setattr(reroute, "_move", move)
    world.close(need)
    assert world.stored("Runs", fine)["status"] == "RETURNING"
    monkeypatch.setattr(reroute, "_move", real)
    world.mine("ravi")
    assert world.stored("Runs", stuck)["status"] == "RETURNING"
