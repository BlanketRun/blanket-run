"""Posting, changing and closing a need."""

import pytest
from world import MIDDLE

from blanket import clock


def test_a_need_shows_what_arrived_what_is_coming_and_what_is_missing(world):
    need = world.need({"blanket": 50, "jacket": 10})
    first = world.carrying("ravi", need, {"blanket": 20})
    world.deliver("ravi", first, world.code(first))
    world.claimed("meena", need, {"blanket": 15, "jacket": 10})
    (seen,) = [n for n in world.board() if n["needId"] == need["needId"]]
    assert seen["progress"] == {
        "blanket": {"asked": 50, "arrived": 20, "onTheWay": 15, "missing": 15},
        "jacket": {"asked": 10, "arrived": 0, "onTheWay": 10, "missing": 0},
    }
    assert seen["runsOnTheWay"] == 1


def test_a_need_without_a_time_gets_one_or_it_would_never_show_on_the_board(world):
    need = world.need()
    assert need["needId"] in [n["needId"] for n in world.board()]
    assert clock.parse(need["needBy"]) - clock.now() == pytest.approx(12 * 3600, abs=5)


def test_times_are_stored_in_utc_so_the_board_sorts_them_right(world):
    late = world.need(needBy="2026-12-18T22:00:00+05:30")
    early = world.need(needBy="2026-12-18T15:00:00Z")
    assert late["needBy"] == "2026-12-18T16:30:00.000Z"
    assert [n["needId"] for n in world.board()] == [early["needId"], late["needId"]]


@pytest.mark.parametrize(
    "wrong",
    [
        {"items": {}},
        {"items": {"blanket": 0}},
        {"items": {"blanket": -1}},
        {"items": {"blanket": 2.5}},
        {"items": {"blanket": True}},
        {"items": {"blanket": "20"}},
        {"items": {"sofa": 1}},
        {"items": ["blanket"]},
        {"urgency": "very"},
        {"needBy": "tonight"},
        {"needBy": 5},
        {"lat": 91},
        {"lng": "77"},
        {"lat": float("nan")},
        {"shelterName": "  "},
        {"shelterName": "x" * 81},
    ],
)
def test_bad_input_is_refused_and_nothing_is_stored(world, wrong):
    body = {"shelterName": "Shelter", "lat": 28.6, "lng": 77.2, "items": {"blanket": 1}, **wrong}
    answer = world.send("POST", "/needs", "asha", "coordinator", body)
    assert (answer.status, answer.code) == (400, "BAD_INPUT")
    assert world.everything()["Needs"] == []


def test_the_coordinator_can_change_a_need(world):
    need = world.need({"blanket": 20})
    after = world.change(need, items={"blanket": 5, "jacket": 5}, urgency="critical").body["need"]
    assert after["items"] == {"blanket": 5, "jacket": 5} and after["urgency"] == "critical"
    assert after["status"] == "OPEN"
    assert world.trail(need) == ["POSTED", "CHANGED"]


def test_only_the_coordinator_who_posted_it_can_change_it(world):
    need = world.need(by="asha")
    assert world.change(need, by="bela", items={"blanket": 1}).code == "NOT_YOUR_NEED"
    assert world.close(need, by="bela").code == "NOT_YOUR_NEED"


def test_a_closed_or_full_need_stays_that_way(world):
    need = world.need()
    assert world.close(need).body["need"]["status"] == "CLOSED"
    before = world.everything()
    assert world.close(need).status == 200  # closing twice is fine
    assert world.change(need, items={"blanket": 99}).code == "NEED_NOT_OPEN"
    assert world.change(need, status="OPEN").code == "BAD_INPUT"
    assert world.everything() == before


def test_still_needed_counts_as_confirming(world, travel):
    need = world.need()
    travel(minutes=60 * 4)
    assert world.change(need).status == 200
    stored = world.stored("Needs", need)
    assert clock.now() - clock.parse(stored["confirmedAt"]) < 5
    assert world.trail(need)[-1] == "CONFIRMED"


def test_a_change_that_read_too_early_does_not_undo_a_delivery(world, stale):
    need = world.need({"blanket": 100})
    run = world.carrying("ravi", need)
    copy = world.stored("Needs", need)
    world.deliver("ravi", run, world.code(run))
    seen = stale("Needs", copy)
    after = world.change(need, items={"blanket": 20}).body["need"]
    assert seen["times"] == 0
    assert (after["delivered"], after["status"]) == ({"blanket": 20}, "FILLED")


@pytest.mark.parametrize(
    "change, told",
    [
        ({}, []),  # "yes, we still need this"
        ({"urgency": "critical"}, []),
        ({"needBy": "2026-12-25T07:00:00Z"}, []),
        ({"items": {"blanket": 20}}, []),  # the same numbers again
        ({"items": {"blanket": 60}}, []),  # more
        ({"items": {"blanket": 20, "jacket": 5}}, []),  # a type added, none taken away
        ({"items": {"blanket": 19}, "urgency": "low"}, ["OPEN"]),  # one blanket less
        ({"items": {"jacket": 20}}, ["OPEN"]),  # blankets taken away
        ({"items": {"blanket": 10, "jacket": 90}}, ["OPEN"]),  # fewer blankets, many more jackets
        ({"status": "CLOSED"}, ["CLOSED"]),
    ],
)
def test_a_need_that_stays_open_is_announced_only_when_it_asks_for_less(world, monkeypatch, change, told):
    """Every announcement wakes the reroute Lambda, and a new account runs only about ten at once.
    So confirming a need, or changing its urgency or its time, announces nothing."""
    need = world.need({"blanket": 20})
    said = []
    monkeypatch.setattr("blanket.events.need_changed", lambda need_id, status: said.append(status))

    assert world.change(need, **change).status == 200

    assert said == told


@pytest.mark.parametrize("asked", [20, 10])
def test_lowering_to_what_has_arrived_or_below_it_fills_the_need(world, monkeypatch, asked):
    """Not an open need that asks for less: the shelter is full. So the announcement is FILLED,
    and every run on the way is rerouted, not only the surplus ones."""
    need = world.need({"blanket": 60})
    run = world.carrying("ravi", need)
    world.deliver("ravi", run, world.code(run))
    said = []
    monkeypatch.setattr("blanket.events.need_changed", lambda need_id, status: said.append(status))

    assert world.change(need, items={"blanket": asked}).body["need"]["status"] == "FILLED"

    assert said == ["FILLED"]
    assert world.trail(need)[-1] == "FILLED"


def test_closing_at_the_moment_the_last_delivery_arrives_keeps_one_ending(world, just_before):
    """Two requests want the need to leave OPEN. Only one of them does it."""
    need, _ = world.need(), world.need(at=MIDDLE)
    run = world.carrying("ravi", need)
    code = world.code(run)
    just_before("transact", "Needs", lambda: world.deliver("ravi", run, code))
    assert world.close(need).code == "NEED_NOT_OPEN"
    stored = world.stored("Needs", need)
    assert (stored["status"], stored["delivered"]) == ("FILLED", {"blanket": 20})
    assert "CLOSED" not in world.trail(need)
