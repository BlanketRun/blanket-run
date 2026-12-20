"""Which run is suggested, and why."""

import pytest
from world import DROP, FAR, MIDDLE, NEAR

from blanket import scoring, suggestions


def names(world, **options):
    return [best["shelter"]["name"] for best in world.suggested(**options)]


def test_the_score_is_urgency_times_items_over_distance(world):
    world.need({"blanket": 30}, at=MIDDLE, urgency="critical")
    world.bundle({"blanket": 20, "jacket": 5})
    (best,) = world.suggested()
    score = best["score"]
    assert score["urgencyPoints"] == 8
    assert score["itemsCovered"] == 20 and score["covers"] == {"blanket": 20}  # nobody asked for jackets
    assert score["km"] == pytest.approx(scoring.km_between(DROP, MIDDLE), abs=0.01)
    assert score["total"] == pytest.approx(8 * 20 / (score["km"] + 1), abs=0.02)
    assert score["stale"] is False


def test_distance_is_measured_right():
    delhi, agra = {"lat": 28.6139, "lng": 77.2090}, {"lat": 27.1767, "lng": 78.0081}
    assert scoring.km_between(delhi, agra) == pytest.approx(178, abs=2)
    assert scoring.km_between(delhi, delhi) == 0


def test_nearer_and_more_urgent_come_first(world):
    for _ in range(3):
        world.bundle()
    world.need(at=FAR, name="far")
    world.need(at=NEAR, name="near")
    world.need(at=NEAR, name="near and critical", urgency="critical")
    assert names(world) == ["near and critical", "near", "far"]


def test_a_need_not_confirmed_for_3_hours_counts_half(world, travel):
    world.need(name="old news")
    travel(minutes=181)
    world.need(name="fresh")
    world.bundle(), world.bundle()
    first, second = world.suggested()
    assert (first["shelter"]["name"], second["shelter"]["name"]) == ("fresh", "old news")
    assert second["score"]["stale"] is True
    assert second["score"]["total"] == pytest.approx(first["score"]["total"] / 2, abs=0.01)


def test_two_bundles_are_not_both_sent_to_a_shelter_that_needs_one(world):
    world.need({"blanket": 20}, at=NEAR, name="near")
    world.need({"blanket": 20}, at=FAR, name="far")
    world.bundle({"blanket": 20}), world.bundle({"blanket": 20}), world.bundle({"blanket": 20})
    assert names(world) == ["near", "far"]


def test_a_big_need_gets_several_bundles(world):
    world.need({"blanket": 50})
    for _ in range(4):
        world.bundle({"blanket": 20})
    assert [best["score"]["itemsCovered"] for best in world.suggested()] == [20, 20, 10]


def test_what_is_on_the_way_is_not_suggested_again(world):
    need = world.need({"blanket": 20})
    world.claimed("ravi", need)
    world.bundle()
    assert world.suggested() == []


def test_the_way_to_the_drop_point_counts_if_we_know_where_the_volunteer_is(world):
    world.need({"blanket": 100}, at=MIDDLE)
    here, there = world.bundle(at=DROP, name="here"), world.bundle(at=FAR, name="there")
    assert world.suggested()[0]["bundleId"] == here["bundleId"]
    best = world.suggested(start=FAR)[0]
    assert best["bundleId"] == there["bundleId"] and best["score"]["kmToPickup"] == 0


def test_a_rerouted_run_does_not_go_where_enough_is_coming(world):
    closing = world.need()
    covered, free = world.need(at=NEAR, name="covered"), world.need(at=FAR, name="free")
    world.claimed("meena", covered)
    run = world.carrying("ravi", closing)
    world.close(closing)
    assert world.stored("Runs", run)["needId"] == free["needId"]


def test_a_rerouted_run_ignores_a_claim_that_ran_out(world, travel):
    """A shelter that only looks covered, because of a claim nobody picked up, is free."""
    closing = world.need()
    run = world.carrying("ravi", closing)
    other = world.need(at=MIDDLE)
    world.claimed("meena", other)
    travel(minutes=21)
    world.close(closing)
    assert world.stored("Runs", run)["needId"] == other["needId"]


def test_the_need_a_run_is_moved_off_is_never_offered_as_the_next_best(world):
    """A full or closed need is left out because it is not open. One that was lowered is still
    open and still wants blankets, so the reroute has to name it."""
    lowered = world.need({"blanket": 60}, at=NEAR, name="Lowered")
    far = world.need({"blanket": 60}, at=FAR, name="Far away", by="bela")
    elsewhere = world.need({"blanket": 60}, at=MIDDLE, name="Elsewhere", by="bela")
    run = world.stored("Runs", world.claimed("ravi", elsewhere))

    assert suggestions.best_need_for(run)["needId"] == lowered["needId"]  # the nearest one
    assert suggestions.best_need_for(run, skip_need=lowered["needId"])["needId"] == far["needId"]
    assert suggestions.best_need_for(run, skip_need=far["needId"])["needId"] == lowered["needId"]
