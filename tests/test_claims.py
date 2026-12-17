"""Guarantee 1: one winner per bundle."""

import pytest
from faults import lose_answer
from world import FAR, MIDDLE

from blanket import audit, clock, db


def test_the_first_claim_wins_and_the_second_is_told_the_next_best_run(world):
    need, other_need = world.need(name="Near"), world.need(at=MIDDLE, name="Other")
    bundle, other_bundle = world.bundle(), world.bundle({"blanket": 10})

    first, second = world.claim("ravi", bundle, need), world.claim("meena", bundle, need)

    assert first.status == 200
    assert (second.status, second.code) == (409, "BUNDLE_TAKEN")
    assert second.body["next"]["bundleId"] == other_bundle["bundleId"]
    assert second.body["next"]["needId"] == other_need["needId"]  # Near is covered by ravi's run
    assert world.trail(bundle) == ["LOGGED", "CLAIMED", "CLAIM_REJECTED"]
    stored = world.stored("Bundles", bundle)
    assert (stored["status"], stored["claimedBy"]) == ("RESERVED", "ravi")


def test_100_claims_on_one_bundle_have_one_winner_and_99_rejected_rows(world):
    need, bundle = world.need(), world.bundle()
    answers = [world.claim(f"volunteer-{n}", bundle, need) for n in range(100)]
    assert [a.status for a in answers].count(200) == 1
    assert [a.code for a in answers if a.status == 409] == ["BUNDLE_TAKEN"] * 99
    trail = world.trail(bundle)
    assert (trail.count("CLAIMED"), trail.count("CLAIM_REJECTED")) == (1, 99)


@pytest.mark.parametrize(
    ("status", "expires_in", "can_claim"),
    [
        ("AVAILABLE", None, True),
        ("RESERVED", +600, False),
        ("RESERVED", -1, True),
        # The design doc's condition (status = AVAILABLE OR claimExpiresAt < now) lets these two through.
        ("IN_TRANSIT", -1, False),
        ("DELIVERED", -1, False),
    ],
)
def test_which_bundles_can_be_claimed(world, status, expires_in, can_claim):
    need, bundle = world.need(), world.bundle()
    stored = world.stored("Bundles", bundle) | {"status": status}
    if expires_in is not None:
        stored |= {"claimExpiresAt": clock.now() + expires_in, "runId": "run-old", "claimedBy": "someone"}
    db.client().put_item(TableName="BundlesTable", Item=db._for_dynamo(stored))

    answer = world.claim("ravi", bundle, need)

    assert answer.status == (200 if can_claim else 409)
    assert world.stored("Bundles", bundle)["claimedBy"] == ("ravi" if can_claim else "someone")


def test_a_claim_that_read_the_bundle_too_early_is_still_refused(world, stale):
    """Both volunteers read AVAILABLE. Only the write decides."""
    need, bundle = world.need(), world.bundle()
    copy_both_saw = world.stored("Bundles", bundle)
    assert world.claim("ravi", bundle, need).status == 200

    seen = stale("Bundles", copy_both_saw)
    answer = world.claim("meena", bundle, need)

    assert seen["times"] == 0, "the old copy was not used, so this test proved nothing"
    assert (answer.status, answer.code) == (409, "BUNDLE_TAKEN")
    assert world.stored("Bundles", bundle)["claimedBy"] == "ravi"
    assert len(world.stored("Needs", need)["incoming"]) == 1


@pytest.mark.moto_only
def test_a_lost_answer_does_not_turn_the_winner_into_a_loser(world):
    """The write worked but the answer got lost. boto3 repeats it, and the repeat is refused,
    because the bundle is already taken: by this very claim."""
    need, bundle = world.need(), world.bundle()
    seen = lose_answer("UpdateItem")
    answer = world.claim("ravi", bundle, need)
    assert seen["calls"] == 2
    assert answer.status == 200
    assert world.trail(bundle) == ["LOGGED", "CLAIMED"]


def test_claiming_your_own_bundle_again_says_so(world):
    need, bundle = world.need(), world.bundle()
    world.claim("ravi", bundle, need)
    again = world.claim("ravi", bundle, need)
    assert again.code == "BUNDLE_TAKEN"
    assert "already have" in again.body["error"]["message"]


def test_claiming_something_that_does_not_exist_creates_nothing(world):
    need, bundle = world.need(), world.bundle()
    before = world.everything()
    assert world.claim("ravi", {"bundleId": "bundle-x"}, need).code == "BUNDLE_NOT_FOUND"
    assert world.claim("ravi", bundle, {"needId": "need-x"}).code == "NEED_NOT_FOUND"
    assert world.everything() == before


def test_a_bundle_the_shelter_has_no_use_for_is_not_reserved(world):
    need, bundle = world.need({"blanket": 20}), world.bundle({"jacket": 5})
    answer = world.claim("ravi", bundle, need)
    assert answer.code == "NOT_NEEDED"
    assert world.stored("Bundles", bundle)["status"] == "AVAILABLE"


def test_two_bundles_may_be_on_the_way_to_one_shelter(world):
    """The first may never arrive. If both do, the reroute deals with the second."""
    need = world.need({"blanket": 20})
    assert world.claim("ravi", world.bundle(), need).status == 200
    assert world.claim("meena", world.bundle(), need).status == 200


# ------------------------------------------- a claim racing a need being closed ---


def test_a_claim_loses_to_a_need_that_closes_at_the_same_moment(world, just_before):
    """The claim read OPEN and won the bundle. The coordinator closes the need before the run is
    on its list. The run must not be left heading to a closed shelter."""
    need, bundle = world.need(), world.bundle()
    race = just_before("transact", "Needs", lambda: world.close(need))

    answer = world.claim("ravi", bundle, need)

    assert race["done"]
    assert (answer.status, answer.code) == (409, "NEED_NOT_OPEN")
    stored = world.stored("Bundles", bundle)
    assert stored["status"] == "AVAILABLE"
    assert not {"claimedBy", "claimExpiresAt", "runId"} & set(stored)
    assert world.stored("Needs", need)["incoming"] == {}
    assert [run["status"] for run in world.mine("ravi")] == ["CANCELLED"]
    assert world.trail(bundle) == ["LOGGED", "CLAIM_UNDONE", "CLAIM_REJECTED"]


def test_a_need_that_closes_just_after_the_claim_finds_the_run_on_its_list(world):
    need, bundle = world.need(), world.bundle()
    run = world.claim("ravi", bundle, need).body["run"]
    world.close(need)
    assert world.stored("Runs", run)["status"] == "CANCELLED"
    assert world.stored("Bundles", bundle)["status"] == "AVAILABLE"


def test_a_closed_need_is_refused_before_the_bundle_is_touched(world):
    need, bundle = world.need(), world.bundle()
    world.close(need)
    before = world.stored("Bundles", bundle)
    assert world.claim("ravi", bundle, need).code == "NEED_NOT_OPEN"
    assert world.stored("Bundles", bundle) == before


def test_the_run_is_saved_before_it_is_put_on_the_list(world, just_before):
    """A reroute that finds a run on the list must be able to read it."""
    need, bundle = world.need(), world.bundle()
    found = []
    just_before("transact", "Needs", lambda: found.extend(world.mine("ravi")))
    world.claim("ravi", bundle, need)
    assert [run["status"] for run in found] == ["CLAIMED"]


# --------------------------------------------------- a Lambda that dies halfway ---


class Died(BaseException):
    """Not an Exception, so nothing catches it: like a Lambda that is killed."""


def die():
    raise Died


def test_dying_after_the_bundle_was_reserved_frees_it_after_20_minutes(world, just_before, travel):
    need, bundle = world.need(), world.bundle()
    just_before("write", "Runs", die)
    with pytest.raises(Died):
        world.claim("ravi", bundle, need)
    assert world.claim("meena", bundle, need).code == "BUNDLE_TAKEN"
    travel(minutes=21)
    assert world.claim("meena", bundle, need).status == 200


def test_dying_before_the_run_is_on_the_list_keeps_it_off_the_road(world, just_before):
    """If this run could be picked up, closing the need would never find it."""
    need, bundle = world.need(), world.bundle()
    just_before("transact", "Needs", die)
    with pytest.raises(Died):
        world.claim("ravi", bundle, need)
    (run,) = world.mine("ravi")
    assert world.pickup("ravi", run).code == "CLAIM_NOT_COMPLETE"
    assert world.release("ravi", run).status == 200
    assert world.claim("ravi", bundle, need).status == 200


@pytest.mark.logs_errors
def test_a_fault_while_claiming_gives_the_bundle_back_at_once(world, just_before):
    need, bundle = world.need(), world.bundle()

    def fault():
        raise RuntimeError("database trouble")

    just_before("write", "Runs", fault)
    assert world.claim("ravi", bundle, need).code == "INTERNAL"
    assert world.stored("Bundles", bundle)["status"] == "AVAILABLE"
    assert world.claim("meena", bundle, need).status == 200


def test_every_row_of_a_trail_has_its_own_key_in_time_order(world):
    need, bundle = world.need(at=FAR), world.bundle()
    for n in range(10):
        world.claim(f"volunteer-{n}", bundle, need)
    keys = [row["sk"] for row in audit.history("bundle", bundle["bundleId"])]
    assert keys == sorted(set(keys)) and len(keys) == 11


def test_two_rows_written_in_the_same_microsecond_are_both_kept(world, monkeypatch):
    """Two Lambdas can have the same time. The random end of the key keeps their rows apart."""
    monkeypatch.setattr(clock, "stamp", lambda: "2026-12-17T16:00:00.000000Z")
    for who in ("ravi", "meena"):
        audit.write(audit.bundle_row("bundle-1", "CLAIM_REJECTED", who))
    assert sorted(row["by"] for row in audit.history("bundle", "bundle-1")) == ["meena", "ravi"]
