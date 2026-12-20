"""Which run should a volunteer take next, and where should a rerouted run go?"""

from blanket import bundles, clock, db, scoring


def for_volunteer(start=None, limit=10, skip_bundle=None, skip_need=None):
    """The best runs right now, best first. The lists come from indexes and can be a moment old;
    the claim itself is checked against the table."""
    now = clock.now()
    ran_out = _claims_that_ran_out(now)
    free = db.query("Bundles", "status", "AVAILABLE", index="byStatus") + ran_out
    open_needs = db.query("Needs", "status", "OPEN", index="byStatus")
    chosen = scoring.suggest(
        [bundle for bundle in free if bundle["bundleId"] != skip_bundle],
        [need for need in open_needs if need["needId"] != skip_need],
        is_stale=lambda need: _is_stale(need, now),
        start=start,
        ignore_runs={bundle["runId"] for bundle in ran_out},
        limit=limit,
    )
    return [_view(*best) for best in chosen]


def best_need_for(run, skip_need=None):
    """The best other shelter for a bundle that is already claimed, or None.

    Reads the needs from the table, not the index: the index may still list a shelter as open
    just after it closed. `skip_need` is the need the run is being moved off: a full or closed one
    is already left out, but one that is open and asks for less has to be named.
    """
    now = clock.now()
    listed = db.query("Needs", "status", "OPEN", index="byStatus")
    ran_out = {bundle["runId"] for bundle in _claims_that_ran_out(now)}
    rated = []
    for need in db.get_many("Needs", "needId", [need["needId"] for need in listed]):
        if need["status"] == "OPEN" and need["needId"] not in (run["needId"], skip_need):
            wanted = scoring.missing(need, ran_out)
            score = scoring.rate(run["items"], run["dropPoint"], need, wanted, _is_stale(need, now))
            if score:
                rated.append((-score["total"], need["needBy"], need["needId"], need))
    return min(rated)[-1] if rated else None


def _claims_that_ran_out(now):
    """Bundles whose claim is over although no timer has tidied up yet. They can be claimed again,
    and their old runs bring nothing to any shelter."""
    reserved = db.query("Bundles", "status", "RESERVED", index="byStatus")
    return [bundle for bundle in reserved if bundles.claimable(bundle, now)]


def _is_stale(need, now):
    return now - clock.parse(need["confirmedAt"]) > scoring.STALE_AFTER


def _view(score, need, bundle):
    return {
        "bundleId": bundle["bundleId"],
        "needId": need["needId"],
        "items": bundle["items"],
        "dropPoint": {"name": bundle["dropPointName"], "lat": bundle["lat"], "lng": bundle["lng"]},
        "shelter": {"name": need["shelterName"], "lat": need["lat"], "lng": need["lng"]},
        "needBy": need["needBy"],
        "score": {
            **score,
            "total": round(score["total"], 3),
            "km": round(score["km"], 2),
            "kmToPickup": round(score["kmToPickup"], 2),
        },
    }
