"""Guarantee 2: the 20 minutes are enforced by the claim's condition, not by a timer."""

import pytest
from world import MIDDLE

from blanket import clock


def test_after_20_minutes_someone_else_can_take_over_without_any_timer(world, travel):
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    assert old["claimExpiresAt"] - clock.now() == pytest.approx(20 * 60, abs=2)

    travel(minutes=19)
    assert world.claim("meena", bundle, need).code == "BUNDLE_TAKEN"
    travel(minutes=2)
    new = world.claim("meena", bundle, need).body["run"]

    assert world.stored("Bundles", bundle)["claimedBy"] == "meena"
    assert world.stored("Runs", old)["status"] == "EXPIRED"
    # Ravi's run no longer counts as "on the way" at the shelter.
    assert list(world.stored("Needs", need)["incoming"]) == [new["runId"]]
    assert world.trail(bundle) == ["LOGGED", "CLAIMED", "CLAIM_REJECTED", "CLAIMED", "CLAIM_EXPIRED"]


def test_the_last_second_still_belongs_to_the_volunteer(world, travel, monkeypatch):
    need, bundle = world.need(), world.bundle()
    run = world.claim("ravi", bundle, need).body["run"]
    monkeypatch.setattr(clock, "seconds", lambda: run["claimExpiresAt"] + 0.9)
    assert world.claim("meena", bundle, need).code == "BUNDLE_TAKEN"
    monkeypatch.setattr(clock, "seconds", lambda: run["claimExpiresAt"] + 1)
    assert world.pickup("ravi", run).code == "CLAIM_EXPIRED"
    assert world.claim("meena", bundle, need).status == 200


def test_the_timer_frees_the_bundle_and_closes_the_run(world, travel):
    need, bundle = world.need(), world.bundle()
    run = world.claim("ravi", bundle, need).body["run"]
    travel(minutes=21)
    assert world.timer(run) is True
    stored = world.stored("Bundles", bundle)
    assert stored["status"] == "AVAILABLE" and "claimExpiresAt" not in stored
    assert world.stored("Runs", run)["status"] == "EXPIRED"
    assert world.stored("Needs", need)["incoming"] == {}


def test_a_late_timer_cannot_free_someone_elses_claim(world, travel):
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    travel(minutes=21)
    new = world.claim("meena", bundle, need).body["run"]
    before = world.everything()

    world.timer(old)

    assert world.everything() == before
    stored = world.stored("Bundles", bundle)
    assert (stored["status"], stored["runId"]) == ("RESERVED", new["runId"])


def test_a_late_timer_that_read_too_early_is_refused(world, travel, stale):
    """The timer reads the bundle while Ravi still holds it, then Meena claims it."""
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    old_run, old_bundle = world.stored("Runs", old), world.stored("Bundles", bundle)
    travel(minutes=21)
    new = world.claim("meena", bundle, need).body["run"]

    seen_run, seen_bundle = stale("Runs", old_run), stale("Bundles", old_bundle)
    world.timer(old)

    assert seen_run["times"] == seen_bundle["times"] == 0
    stored = world.stored("Bundles", bundle)
    assert (stored["status"], stored["runId"]) == ("RESERVED", new["runId"])


def test_the_timer_still_closes_the_old_run_if_the_takeover_could_not(world, travel, monkeypatch):
    """Meena's Lambda dies right after it won the bundle, before it closes Ravi's run."""
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    travel(minutes=21)
    monkeypatch.setattr("blanket.claims._close_old_run", lambda run_id: None)
    new = world.claim("meena", bundle, need).body["run"]
    assert len(world.stored("Needs", need)["incoming"]) == 2

    world.timer(old)

    assert world.stored("Runs", old)["status"] == "EXPIRED"
    assert world.stored("Bundles", bundle)["runId"] == new["runId"]
    assert list(world.stored("Needs", need)["incoming"]) == [new["runId"]]


def test_the_timer_meets_a_takeover_that_is_only_half_done(world, travel, stale, monkeypatch):
    """The timer read "Ravi holds the bundle". Now Meena has it, but her Lambda has not closed
    Ravi's run yet. Only the run id on the bundle can tell the timer to keep off."""
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    old_bundle = world.stored("Bundles", bundle)
    travel(minutes=21)
    monkeypatch.setattr("blanket.claims._close_old_run", lambda run_id: None)
    new = world.claim("meena", bundle, need).body["run"]

    seen = stale("Bundles", old_bundle)
    world.timer(old)

    assert seen["times"] == 0
    stored = world.stored("Bundles", bundle)
    assert (stored["status"], stored["runId"]) == ("RESERVED", new["runId"])
    assert world.stored("Runs", old)["status"] == "EXPIRED"


def test_pickup_meets_a_takeover_that_is_only_half_done(world, travel, just_before, monkeypatch):
    """Ravi taps "picked up" in the last second. Meena wins the bundle before his write arrives,
    and his run still says CLAIMED. Both must not end up with the bundle."""
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    monkeypatch.setattr("blanket.claims._close_old_run", lambda run_id: None)
    won = []

    def meena_takes_over():
        travel(minutes=21)
        won.append(world.claim("meena", bundle, need).body["run"])

    race = just_before("transact", "Bundles", meena_takes_over)
    answer = world.pickup("ravi", old)

    assert race["done"]
    assert answer.code == "CLAIM_EXPIRED"
    stored = world.stored("Bundles", bundle)
    assert (stored["status"], stored["runId"]) == ("RESERVED", won[0]["runId"])


@pytest.mark.parametrize("minutes", [0, 21])
def test_a_timer_after_pickup_does_nothing(world, travel, minutes):
    need = world.need()
    run = world.carrying("ravi", need)
    travel(minutes=minutes)
    before = world.everything()
    assert world.timer(run) is False
    assert world.everything() == before


def test_a_timer_that_fires_twice_or_too_early_changes_nothing_more(world, travel):
    need, bundle = world.need(), world.bundle()
    run = world.claim("ravi", bundle, need).body["run"]
    assert world.timer(run) is False  # too early
    travel(minutes=21)
    assert world.timer(run) is True
    before = world.everything()
    assert world.timer(run) is False
    assert world.everything() == before


def test_pickup_removes_the_expiry_so_the_bundle_can_never_be_claimed_again(world, travel):
    need, bundle = world.need(), world.bundle()
    run = world.claim("ravi", bundle, need).body["run"]
    assert world.pickup("ravi", run).status == 200
    assert "claimExpiresAt" not in world.stored("Bundles", bundle)
    travel(minutes=60)
    assert world.claim("meena", bundle, need).code == "BUNDLE_TAKEN"


def test_pickup_after_the_20_minutes_is_refused_even_if_nobody_else_came(world, travel):
    run = world.claimed("ravi", world.need())
    travel(minutes=21)
    assert world.pickup("ravi", run).code == "CLAIM_EXPIRED"


def test_pickup_after_a_takeover_is_refused_even_with_an_old_copy(world, travel, stale):
    """Ravi taps "picked up" at the moment Meena takes over. His request read both too early."""
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    copy = world.stored("Runs", old) | {"claimExpiresAt": clock.now() + 10**6}
    travel(minutes=21)
    new = world.claim("meena", bundle, need).body["run"]

    seen = stale("Runs", copy)
    answer = world.pickup("ravi", old)

    assert seen["times"] == 0
    assert answer.code == "CLAIM_EXPIRED"
    assert world.stored("Bundles", bundle)["runId"] == new["runId"]
    assert world.pickup("meena", new).status == 200


def test_tapping_pickup_twice_is_fine(world):
    run = world.claimed("ravi", world.need())
    first, second = world.pickup("ravi", run), world.pickup("ravi", run)
    assert first.status == second.status == 200
    assert world.trail_of_bundle(run) == ["LOGGED", "CLAIMED", "PICKED_UP"]


def test_a_claim_that_ran_out_is_suggested_again_and_does_not_count_as_on_the_way(world, travel):
    """Even if its timer was lost, the old claim must not hide the bundle or the need."""
    need, bundle = world.need(), world.bundle()
    world.claim("ravi", bundle, need)
    assert world.suggested() == []
    travel(minutes=21)
    (best,) = world.suggested()
    assert (best["bundleId"], best["needId"]) == (bundle["bundleId"], need["needId"])
    assert best["score"]["itemsCovered"] == 20


def test_giving_a_claim_back_frees_the_bundle_at_once(world):
    need, bundle = world.need(), world.bundle()
    run = world.claim("ravi", bundle, need).body["run"]
    assert world.release("ravi", run).body["run"]["status"] == "CANCELLED"
    assert world.release("ravi", run).status == 200  # a second tap
    assert world.stored("Needs", need)["incoming"] == {}
    assert world.claim("meena", bundle, need).status == 200


def test_giving_back_after_a_takeover_does_not_touch_the_new_claim(world, travel, stale):
    need, bundle = world.need(), world.bundle()
    old = world.claim("ravi", bundle, need).body["run"]
    copy = world.stored("Runs", old)
    travel(minutes=21)
    new = world.claim("meena", bundle, need).body["run"]
    stale("Runs", copy)
    world.release("ravi", old)
    assert world.stored("Bundles", bundle)["runId"] == new["runId"]
    assert list(world.stored("Needs", need)["incoming"]) == [new["runId"]]


def test_a_bundle_that_is_picked_up_cannot_be_given_back_only_returned(world):
    run = world.carrying("ravi", world.need(at=MIDDLE))
    assert world.release("ravi", run).code == "CANNOT_RELEASE"


def test_only_the_volunteer_who_claimed_can_act_on_a_run(world):
    run = world.claimed("ravi", world.need())
    for act in (world.pickup, world.release, world.hand_back):
        assert act("meena", run).code == "NOT_YOUR_RUN"
