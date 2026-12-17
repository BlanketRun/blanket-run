"""Claiming a bundle. One winner, decided by one conditional write."""

import logging

from blanket import audit, bundles, clock, db, needs, runs, scoring, suggestions, timers
from blanket.errors import ApiError

log = logging.getLogger("blanket")


def claim(volunteer, bundle_id, need_id):
    need = needs.require(need_id)
    bundle = bundles.require(bundle_id)
    if need["status"] != "OPEN":
        raise _reject(volunteer, bundle_id, needs.not_open(need), skip_need=need_id)
    if bundles.claimable(bundle, clock.now()) and not scoring.covers(
        bundle["items"], scoring.not_arrived(need)
    ):
        error = ApiError(409, "NOT_NEEDED", f"{need['shelterName']} does not need anything in this bundle.")
        raise _reject(volunteer, bundle_id, error)

    run = runs.new(volunteer, bundle, need)
    before = _reserve(run)
    if before is None:
        raise _reject(volunteer, bundle_id, _taken(volunteer, bundle_id))

    # The bundle is ours. Save the run first, then put it on the need's list: a reroute that finds
    # a run on the list must always be able to read it.
    try:
        db.write(db.put_new("Runs", run, "runId"))
        listed = _put_on_the_list(volunteer, run)
    except Exception:
        _give_back(volunteer, run)
        raise
    if not listed:
        _give_back(volunteer, run)
        raise _reject(volunteer, bundle_id, needs.not_open(needs.require(need_id)), skip_need=need_id)

    if before.get("status") == "RESERVED":
        _close_old_run(before["runId"])
    timers.start(run)
    return run


def _reserve(run):
    """The one write that picks the winner.

    The bundle must exist and be free, or be reserved by a claim that ran out. A bundle on the
    road or delivered can never match. Returns the bundle as it was before, or None if we lost.
    """
    try:
        return db.write(
            db.update(
                "Bundles",
                {"bundleId": run["bundleId"]},
                "SET #status = :reserved, #claimedBy = :volunteer, #claimedByName = :name, "
                "#claimExpiresAt = :expires, #runId = :run, #updatedAt = :at",
                "#status = :available OR (#status = :reserved AND #claimExpiresAt < :now)",
                {
                    ":available": "AVAILABLE",
                    ":reserved": "RESERVED",
                    ":now": clock.now(),
                    ":volunteer": run["volunteerId"],
                    ":name": run["volunteerName"],
                    ":expires": run["claimExpiresAt"],
                    ":run": run["runId"],
                    ":at": run["createdAt"],
                },
            )
        )
    except db.Refused as refused:
        # If the answer to our write got lost, boto3 sends the write again, and the second one is
        # refused because the first one worked. Then the bundle carries our own run id: we won.
        if refused.item and refused.item.get("runId") == run["runId"]:
            return {}
        return None


def _put_on_the_list(volunteer, run):
    """Add the run to need.incoming, only while the need is open. False if it is not."""
    for _ in db.attempts():
        try:
            db.transact(
                db.update(
                    "Needs",
                    {"needId": run["needId"]},
                    "SET #incoming.#run = :items, #updatedAt = :at",
                    "#status = :open",
                    {":items": run["items"], ":at": run["createdAt"], ":open": "OPEN"},
                    run=run["runId"],
                ),
                audit.bundle_row(
                    run["bundleId"], "CLAIMED", volunteer, runId=run["runId"], needId=run["needId"]
                ),
                audit.need_row(run["needId"], "RUN_ADDED", volunteer, runId=run["runId"], items=run["items"]),
            )
            return True
        except db.Refused:
            if needs.require(run["needId"])["status"] != "OPEN":
                return False


def _give_back(volunteer, run):
    """The bundle was ours but the claim could not be completed. If this fails too, the bundle
    frees itself when the 20 minutes are over."""
    try:
        for _ in db.attempts():
            saved = db.get("Runs", runId=run["runId"])
            try:
                if saved is None:
                    db.write(runs.put_back_in_stock(run, clock.iso()))
                elif saved["status"] == "CLAIMED":
                    on_list = run["runId"] in needs.require(saved["needId"])["incoming"]
                    runs.leave(saved, "CANCELLED", "CLAIM_UNDONE", volunteer, on_list=on_list)
                return
            except db.Refused:
                continue
    except Exception:
        log.exception("Could not undo the claim %s; it expires by itself", run["runId"])


def _close_old_run(run_id):
    """We took over a claim that ran out. Close its run, so the shelter does not wait for it."""
    try:
        runs.expire(run_id, by="takeover")
    except Exception:
        log.exception("Could not close the expired run %s; its timer will", run_id)


def _taken(volunteer, bundle_id):
    if bundles.require(bundle_id).get("claimedBy") == volunteer.id:
        return ApiError(409, "BUNDLE_TAKEN", "You already have this bundle. Look under your runs.")
    return ApiError(409, "BUNDLE_TAKEN", "Someone else took this bundle first.")


def _reject(volunteer, bundle_id, error, skip_need=None):
    """One audit row for every claim that loses, and the next-best run for the volunteer."""
    audit.write(audit.bundle_row(bundle_id, "CLAIM_REJECTED", volunteer, reason=error.code))
    try:
        best = suggestions.for_volunteer(limit=1, skip_bundle=bundle_id, skip_need=skip_need)
    except Exception:  # losing the hint must not hide the real answer
        log.exception("No next-best run")
        best = []
    error.extra["next"] = best[0] if best else None
    return error
