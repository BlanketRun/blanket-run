"""Guarantee 4: no run is left heading to a shelter that is full or closed, or that has lowered
what it asks for so far that a bundle is not needed there any more."""

import re
from pathlib import Path

import pytest
from world import FAR, MIDDLE, NEAR

from blanket import db, reroute, scoring
from blanket.errors import Busy

WEB_WORDS = Path(__file__).parent.parent / "web" / "src" / "words.js"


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
    outcome = world.event(closing)

    assert race["done"] and db_need["incoming"]
    assert outcome == {run["runId"]: "MOVED"}
    assert world.stored("Runs", run)["needId"] == second_best["needId"]
    assert world.stored("Needs", best)["incoming"] == {}


@pytest.fixture
def reroute_with_old_copies(world, monkeypatch):
    """Run the reroute of a need as if it had read the need and the run before the last change."""

    def start(need, run):
        runs_seen, needs_seen = [run, run], [need]  # it reads the run twice: for the order, for the move
        with monkeypatch.context() as patch:
            settled, get = db.get_settled, db.get
            patch.setattr(db, "get_settled", lambda t, **k: runs_seen.pop() if runs_seen else settled(t, **k))
            patch.setattr(
                db, "get", lambda t, **k: needs_seen.pop() if needs_seen and t == "Needs" else get(t, **k)
            )
            outcome = world.event(need)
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
    world.event(need)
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
    assert world.event(need) == {}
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
    assert world.event(need) == {}
    assert world.event({"needId": "need-unknown"}) == {}
    assert world.everything() == before


@pytest.mark.logs_errors
def test_one_run_that_cannot_be_moved_does_not_stop_the_others(world, monkeypatch):
    need = world.need({"blanket": 60})
    stuck, fine = world.carrying("ravi", need), world.carrying("meena", need)
    real = reroute._move

    def move(run_id, from_need, because):
        if run_id == stuck["runId"]:
            raise Busy()
        return real(run_id, from_need, because)

    monkeypatch.setattr(reroute, "_move", move)
    world.close(need)
    assert world.stored("Runs", fine)["status"] == "RETURNING"
    monkeypatch.setattr(reroute, "_move", real)
    world.mine("ravi")
    assert world.stored("Runs", stuck)["status"] == "RETURNING"


# ------------------------------------------------- a need that asks for less ---
# The shelter still needs something, so it stays open. Only the bundles it does not need at all
# any more get another shelter, and only while nobody has travelled for them.


def lower(world, need, items, lost=None):
    """Lower a need. With lost=monkeypatch the NeedChanged event never arrives."""
    if lost is None:
        answer = world.change(need, items=items)
        assert answer.status == 200, answer
        return answer.body["need"]
    with lost.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        return lower(world, need, items)


def test_lowering_sixty_to_twenty_moves_the_bundles_that_are_not_needed_any_more(world):
    """The gap: 30, 20 and 10 are on the way for 60, and the shelter now asks for 20."""
    need = world.need({"blanket": 60}, name="Kashmere Gate")
    other = world.need({"blanket": 60}, at=MIDDLE, name="Nizamuddin", by="bela")
    big = world.claimed("ravi", need, {"blanket": 30})
    middle = world.claimed("meena", need, {"blanket": 20})
    small = world.claimed("john", need, {"blanket": 10})
    old_code = world.code(small)

    assert lower(world, need, {"blanket": 20})["status"] == "OPEN"

    # The latest two claims cover the 40 too many. The 30 is only partly surplus, so it goes on:
    # a bundle is never split.
    assert world.stored("Needs", need)["incoming"] == {big["runId"]: {"blanket": 30}}
    assert world.stored("Needs", other)["incoming"] == {
        middle["runId"]: {"blanket": 20},
        small["runId"]: {"blanket": 10},
    }
    assert world.stored("Runs", big)["needId"] == need["needId"]
    assert world.code(small) != old_code  # a new shelter has a new code
    assert world.trail_of_bundle(small) == ["LOGGED", "CLAIMED", "REROUTED"]


def test_the_volunteer_is_told_the_shelter_needs_fewer_not_that_it_is_full(world):
    need = world.need({"blanket": 40}, name="Kashmere Gate")
    world.need({"blanket": 40}, at=MIDDLE, name="Nizamuddin", by="bela")
    staying = world.claimed("ravi", need)
    moved = world.claimed("meena", need)

    lower(world, need, {"blanket": 20})

    (seen,) = [run for run in world.mine("meena") if run["runId"] == moved["runId"]]
    assert seen["status"] == "CLAIMED" and seen["shelter"]["name"] == "Nizamuddin"
    assert seen["reroutedFrom"] == {
        "needId": need["needId"],
        "name": "Kashmere Gate",
        "because": "LOWERED",
    }
    assert seen["rerouteCount"] == 1
    assert world.stored("Runs", moved)["claimExpiresAt"] == moved["claimExpiresAt"]  # no extra time
    assert world.stored("Runs", staying)["needId"] == need["needId"]


def test_every_reason_a_run_is_moved_for_has_its_own_words_in_the_web_app():
    """A reason without words shows up as "undefined" on a volunteer's phone, and borrowed words
    would tell them a shelter is full when it only needs fewer."""
    found = re.search(r"WHY_LEFT = \{(.*?)\};", WEB_WORDS.read_text(encoding="utf-8"), re.S)
    words = dict(re.findall(r"(\w+): \"([^\"]+)\"", found.group(1)))
    assert set(words) == {"FILLED", "CLOSED", reroute.LOWERED}
    assert len(set(words.values())) == len(words), words
    assert "full" not in words[reroute.LOWERED] and "nothing more" not in words[reroute.LOWERED]


def test_what_counts_as_surplus_and_as_fully_surplus():
    """Only arithmetic. Per item type, never items added up: 20 blankets do not fit in room for
    20 jackets."""
    need = {
        "items": {"blanket": 20, "jacket": 20},
        "delivered": {"blanket": 5},
        "incoming": {"run-1": {"blanket": 30}, "run-2": {"jacket": 10, "sleeping_bag": 4}},
    }
    # 15 blankets and 20 jackets are still wanted, so 15 blankets and 4 sleeping bags are too many.
    assert scoring.surplus(need) == {"blanket": 15, "jacket": 0, "sleeping_bag": 4}
    assert scoring.surplus(need, {"run-1"}) == {"jacket": 0, "sleeping_bag": 4}
    assert scoring.surplus({**need, "items": {"jacket": 20}}) == {
        "blanket": 30,  # a type the shelter no longer asks for is surplus in full
        "jacket": 0,
        "sleeping_bag": 4,
    }

    room = scoring.surplus(need)
    assert scoring.all_surplus({"blanket": 15}, room) is True
    assert scoring.all_surplus({"blanket": 16}, room) is False
    assert scoring.all_surplus({"sleeping_bag": 4}, room) is True
    # Fifteen items in all, and room for nineteen, but not one jacket is surplus.
    assert scoring.all_surplus({"blanket": 14, "jacket": 1}, room) is False


def test_a_run_moves_only_if_every_type_it_carries_is_surplus(world):
    """The latest claim carries jackets the shelter still wants, so the claim before it goes."""
    need = world.need({"blanket": 20, "jacket": 20})
    other = world.need({"blanket": 20, "jacket": 20}, at=MIDDLE, by="bela")
    blankets = world.claimed("meena", need, {"blanket": 10})
    mixed = world.claimed("ravi", need, {"blanket": 10, "jacket": 10})

    lower(world, need, {"jacket": 20})  # no blankets at all any more

    assert world.stored("Runs", mixed)["needId"] == need["needId"]
    assert world.stored("Runs", blankets)["needId"] == other["needId"]


def test_a_type_the_shelter_no_longer_asks_for_is_surplus_in_full(world):
    need = world.need({"blanket": 20, "jacket": 20})
    other = world.need({"jacket": 20}, at=MIDDLE, by="bela")
    both = world.claimed("ravi", need, {"blanket": 20, "jacket": 20})
    jackets = world.claimed("meena", need, {"jacket": 20})

    lower(world, need, {"blanket": 20})

    assert world.stored("Runs", jackets)["needId"] == other["needId"]
    assert world.stored("Runs", both)["needId"] == need["needId"]  # its blankets are still wanted


def test_lowering_to_what_has_arrived_moves_everyone_not_only_the_surplus(world):
    """At or below what has arrived the shelter is full, and that is the older path: a volunteer
    already on the road is moved too."""
    need = world.need({"blanket": 60})
    other = world.need({"blanket": 60}, at=MIDDLE, by="bela")
    arrived = world.carrying("ravi", need)
    world.deliver("ravi", arrived, world.code(arrived))
    on_the_road = world.carrying("meena", need)

    assert world.change(need, items={"blanket": 20}).body["need"]["status"] == "FILLED"

    moved = world.stored("Runs", on_the_road)
    assert (moved["status"], moved["needId"]) == ("IN_TRANSIT", other["needId"])
    assert moved["reroutedFrom"]["because"] == "FILLED"


def test_a_lower_leaves_a_volunteer_who_is_already_on_the_road_alone(world):
    need = world.need({"blanket": 60})
    other = world.need({"blanket": 60}, at=MIDDLE, by="bela")
    carrying = world.carrying("ravi", need)
    waiting = world.claimed("meena", need)

    lower(world, need, {"blanket": 20})

    assert world.stored("Runs", waiting)["needId"] == other["needId"]
    still_going = world.stored("Runs", carrying)
    assert (still_going["status"], still_going["needId"]) == ("IN_TRANSIT", need["needId"])
    assert "reroutedFrom" not in still_going


def test_a_lower_never_asks_for_a_bundle_back(world):
    """Two volunteers are carrying 20 each for a shelter that now wants 20, and there is nowhere
    else to go. A full shelter would ask one of them to turn back. A lower never does."""
    need = world.need({"blanket": 40})
    first, second = world.carrying("ravi", need), world.carrying("meena", need)

    assert lower(world, need, {"blanket": 20})["status"] == "OPEN"

    for run in (first, second):
        stored = world.stored("Runs", run)
        assert (stored["status"], stored["needId"]) == ("IN_TRANSIT", need["needId"])
    assert [row["action"] for row in world.trail(need) if row == "RUN_REMOVED"] == []


def test_a_surplus_claim_with_nowhere_else_to_go_is_cancelled_with_its_own_reason(world):
    need = world.need({"blanket": 40}, name="Kashmere Gate")
    staying = world.claimed("ravi", need)
    extra = world.claimed("meena", need)

    lower(world, need, {"blanket": 20})

    stored = world.stored("Runs", extra)
    assert (stored["status"], stored["endReason"]) == ("CANCELLED", "NEED_LOWERED")
    assert world.stored("Bundles", extra)["status"] == "AVAILABLE"
    assert world.stored("Needs", need)["incoming"] == {staying["runId"]: {"blanket": 20}}
    assert world.stored("Runs", staying)["status"] == "CLAIMED"
    (seen,) = [run for run in world.mine("meena") if run["runId"] == extra["runId"]]
    assert seen["endReason"] == "NEED_LOWERED"  # the screen says "needs fewer of these now"


def test_a_claim_that_ran_out_does_not_count_as_being_on_the_way(world, travel):
    """A bundle nobody picked up brings nothing. Counting it would make the surplus look bigger
    and move a bundle the shelter still needs."""
    need = world.need({"blanket": 40})
    world.need({"blanket": 40}, at=MIDDLE, by="bela")
    gone = world.claimed("late", need)
    travel(minutes=21)
    live = world.claimed("ravi", need)

    lower(world, need, {"blanket": 20})

    assert world.stored("Runs", live)["needId"] == need["needId"]  # its 20 are the only 20 coming
    assert world.stored("Runs", gone)["status"] == "CLAIMED"  # its own timer tidies it up
    assert world.timer(gone) is True


def test_raising_a_need_moves_nobody(world, monkeypatch):
    need = world.need({"blanket": 20})
    world.need({"blanket": 60}, at=MIDDLE, by="bela")
    run = world.claimed("ravi", need)
    said = []
    monkeypatch.setattr("blanket.events.need_changed", lambda need_id, status: said.append(status))

    assert world.change(need, items={"blanket": 60}, urgency="critical").status == 200

    assert said == []
    assert world.stored("Needs", need)["incoming"] == {run["runId"]: {"blanket": 20}}


def test_running_the_lowered_reroute_again_changes_nothing(world):
    need = world.need({"blanket": 60})
    world.need({"blanket": 60}, at=MIDDLE, by="bela")
    for who in ("ravi", "meena", "john"):
        world.claimed(who, need)
    lower(world, need, {"blanket": 20})
    before = world.everything()

    assert world.event(need, status="OPEN") == {}

    assert world.everything() == before


def test_a_claim_may_still_join_right_after_a_lower(world):
    """The claim check asks what has arrived, not who is on the way, and we did not change it.
    A claim can join a need that was just lowered; the reroute of the full need catches it."""
    need = world.need({"blanket": 60})
    other = world.need({"blanket": 60}, at=MIDDLE, by="bela")
    staying = world.claimed("meena", need)
    moved = world.claimed("john", need)
    lower(world, need, {"blanket": 20})
    assert world.stored("Runs", moved)["needId"] == other["needId"]

    joined = world.claim("ravi", world.bundle(), need)

    assert joined.status == 200, joined
    assert joined.body["run"]["needId"] == need["needId"]
    # And the shelter filling up is still what moves it on.
    assert world.pickup("meena", staying).status == 200
    world.deliver("meena", staying, world.code(staying))
    assert world.stored("Needs", need)["status"] == "FILLED"
    assert world.stored("Runs", joined.body["run"])["needId"] == other["needId"]


def test_the_app_does_not_send_a_lost_lower_event_again(world, monkeypatch):
    """Every volunteer's app asks every few seconds. If a need that is only lowered counted as a
    lost event, each of those answers would start a reroute."""
    need = world.need({"blanket": 60})
    world.need({"blanket": 60}, at=MIDDLE, by="bela")
    run = world.claimed("ravi", need)
    world.claimed("meena", need)
    lower(world, need, {"blanket": 20}, lost=monkeypatch)

    said = []
    monkeypatch.setattr("blanket.events.need_changed", lambda need_id, status: said.append(status))
    world.mine("ravi")
    world.mine("meena")

    assert said == []
    assert world.stored("Runs", run)["needId"] == need["needId"]  # as before the fix: it goes on

    # A need that has left OPEN is still repaired from here.
    world.close(need)
    said.clear()
    world.mine("ravi")
    assert said == ["CLOSED"]


# ---------------------------------------------- races around a lowered need ---


def test_a_late_event_for_a_need_that_has_filled_since_moves_everyone(world, monkeypatch):
    """The event says OPEN, the table says FILLED. The table decides, so the run on the road is
    moved as well."""
    need = world.need({"blanket": 60})
    other = world.need({"blanket": 60}, at=MIDDLE, by="bela")
    arrived, stuck = world.carrying("ravi", need), world.carrying("meena", need)
    with monkeypatch.context() as patch:
        patch.setattr("blanket.events.need_changed", lambda *_: None)
        world.change(need, items={"blanket": 20})
        world.deliver("ravi", arrived, world.code(arrived))
    assert world.stored("Needs", need)["status"] == "FILLED"
    assert world.stored("Runs", stuck)["needId"] == need["needId"]

    assert world.event(need, status="OPEN") == {stuck["runId"]: "MOVED"}

    moved = world.stored("Runs", stuck)
    assert (moved["needId"], moved["reroutedFrom"]["because"]) == (other["needId"], "FILLED")


def test_an_event_that_arrives_after_the_number_went_up_again_does_nothing(world, monkeypatch):
    need = world.need({"blanket": 60})
    world.need({"blanket": 60}, at=MIDDLE, by="bela")
    world.claimed("ravi", need, {"blanket": 30})
    world.claimed("meena", need, {"blanket": 30})
    lower(world, need, {"blanket": 20}, lost=monkeypatch)
    assert world.change(need, items={"blanket": 60}).body["need"]["status"] == "OPEN"
    before = world.everything()

    assert world.event(need, status="OPEN") == {}

    assert world.everything() == before


def test_a_second_reroute_that_starts_in_the_middle_moves_each_run_once(world, monkeypatch, just_before):
    """EventBridge may deliver the same event twice. The second reroute does the whole job while
    the first is about to write its first move; the first then finds its run gone."""
    need = world.need({"blanket": 60})
    other = world.need({"blanket": 60}, at=MIDDLE, by="bela")
    big = world.claimed("ravi", need, {"blanket": 30})
    small = world.claimed("meena", need, {"blanket": 10})
    extra = world.claimed("john", need, {"blanket": 20})
    lower(world, need, {"blanket": 20}, lost=monkeypatch)

    inner = []
    race = just_before("transact", "Needs", lambda: inner.append(world.event(need, status="OPEN")))
    outcome = world.event(need, status="OPEN")

    assert race["done"]
    assert inner == [{extra["runId"]: "MOVED", small["runId"]: "MOVED"}]
    assert outcome == {extra["runId"]: "ALREADY_GONE"}
    assert world.stored("Needs", need)["incoming"] == {big["runId"]: {"blanket": 30}}
    assert world.stored("Runs", extra)["rerouteCount"] == 1
    assert world.stored("Runs", small)["rerouteCount"] == 1


def test_the_worst_two_reroutes_at_once_can_do_is_move_one_run_too_many(world, monkeypatch, stale):
    """A reroute that read the need before another one's move can move a run the shelter still
    needs. Then the shelter shows a shortfall and is offered a bundle again, and no count is
    wrong. See docs/decisions.md."""
    need = world.need({"blanket": 60})
    world.need({"blanket": 100}, at=MIDDLE, by="bela")
    first = world.claimed("ravi", need)
    world.claimed("meena", need)
    world.claimed("john", need)
    lower(world, need, {"blanket": 20}, lost=monkeypatch)
    old_need = world.stored("Needs", need)  # all three still on the list

    assert len(world.event(need, status="OPEN")) == 2  # the right two move
    seen = stale("Needs", old_need)
    assert world.event(need, status="OPEN") == {first["runId"]: "MOVED"}  # one too many

    assert seen["times"] == 0
    assert world.stored("Needs", need)["incoming"] == {}
    world.bundle()
    (board,) = [seen for seen in world.board() if seen["needId"] == need["needId"]]
    assert board["progress"]["blanket"] == {"asked": 20, "arrived": 0, "onTheWay": 0, "missing": 20}
    assert need["needId"] in [best["needId"] for best in world.suggested()]
