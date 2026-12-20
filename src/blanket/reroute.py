"""A need changed. Give the runs that must leave its list a new place to go.

A fresh read of the need decides what to do, never the status in the event: an event can arrive
late, and by then the need may have moved on.

- It left OPEN (full or closed): every run on the list goes. Nothing can join the list any more,
  a run gets on it only while the need is OPEN, and a need never opens again. So the list we read
  is complete.
- It is still open and asks for less than before: only the runs that are now entirely surplus go.
  Here the list can still grow, because a claim is refused only for what has already arrived. A
  claim that joins right after a lower is no trouble: nothing here assumes it cannot, and the
  reroute of the full need catches what is left.

Running either twice does no harm: every move is conditional on the run still being where we read it.
"""

import logging

from blanket import audit, clock, db, ids, runs, scoring, suggestions

log = logging.getLogger("blanket")

BY = "reroute"
LOWERED = "LOWERED"


def reroute_need(need_id):
    """Returns what happened to each run: {run id: outcome}."""
    need = db.get("Needs", needId=need_id)
    if need is None:
        return {}
    if need["status"] == "OPEN":
        return _reroute_surplus(need)
    waiting = [run for run in map(_read, need["incoming"]) if run]
    # Volunteers already carrying a bundle choose first. A claim not yet picked up costs less to cancel.
    waiting.sort(key=lambda run: (run["status"] != "IN_TRANSIT", run["createdAt"]))
    outcomes, failed = {}, []
    for run in waiting:
        try:
            outcomes[run["runId"]] = _move(run["runId"], need, need["status"])
        except Exception:
            log.exception("Could not reroute %s", run["runId"])
            failed.append(run["runId"])
    if failed:
        raise RuntimeError(f"Not rerouted yet: {failed}")  # Lambda tries the event again
    return outcomes


def _reroute_surplus(need):
    """A need that is still open and asks for less. Move the runs it no longer needs at all.

    One run at a time, and the need is read again after every move: the surplus shrinks with each
    one, and another reroute of the same need may be at work at the same time.
    """
    outcomes = {}
    # None means it was deleted; not OPEN means it left OPEN while we worked, and its own event
    # reroutes the rest.
    while need is not None and need["status"] == "OPEN":
        run = _next_surplus_run(need, outcomes)
        if run is None:
            break
        try:
            outcomes[run["runId"]] = _move(run["runId"], need, LOWERED)
        except Exception as problem:
            log.exception("Could not reroute %s", run["runId"])
            # Stop here: what is surplus depends on the moves before this one. The Lambda tries
            # the event again, and reads the table as it then is.
            raise RuntimeError(f"Not rerouted yet: {run['runId']}") from problem
        need = db.get("Needs", needId=need["needId"])
    return outcomes


def _next_surplus_run(need, done):
    """The latest claim on the list that is entirely surplus, or None.

    Only a CLAIMED run: nobody has travelled for it yet. A run already on the road keeps going, and
    a lower never asks for a bundle back. `done` are the runs this reroute has already tried.
    """
    waiting = [run for run in map(_read, need["incoming"]) if run and run["runId"] not in done]
    # A claim that ran out brings nothing, so it must not count as room taken.
    room = scoring.surplus(need, {run["runId"] for run in waiting if runs.expired(run)})
    mine = [run for run in waiting if run["needId"] == need["needId"] and run["status"] == "CLAIMED"]
    # The latest claim first: that volunteer has waited least and is told soonest.
    mine.sort(key=lambda run: (run["createdAt"], run["runId"]), reverse=True)
    # A bundle is never split, so a run that is only partly surplus keeps going.
    return next((run for run in mine if scoring.all_surplus(run["items"], room)), None)


def _read(run_id):
    # The run and the list may have changed in one transaction, so wait until it has settled.
    return db.get_settled("Runs", runId=run_id)


def _move(run_id, need, because):
    """Move one run off this need, or end it. `because` says why it must leave: the need's own
    status (FILLED, CLOSED), or LOWERED for a need that is still open and asks for less."""
    may_move = ("CLAIMED",) if because == LOWERED else ("CLAIMED", "IN_TRANSIT")
    for _ in db.attempts():
        run = _read(run_id)
        if run["needId"] != need["needId"] or run["status"] not in may_move:
            # Ended, delivered, moved already, or picked up while we looked. A lower leaves a
            # volunteer who is on the road alone.
            return "ALREADY_GONE"
        if runs.expired(run):
            runs.expire(run_id, by=BY)
            return "EXPIRED"
        # Never this need itself: it is full or closed, or it is open and wants less than it has.
        target = suggestions.best_need_for(run, skip_need=need["needId"])
        try:
            if target:
                _send_to(run, need, target, because)
                return "MOVED"
            reason = f"NEED_{because}"
            if run["status"] == "CLAIMED":
                runs.leave(run, "CANCELLED", "RUN_CANCELLED", BY, reason=reason)
                return "CANCELLED"
            # Already carrying: the bundle stays with the volunteer until they hand it back.
            runs.leave(run, "RETURNING", "RETURN_ASKED", BY, reason=reason, free_bundle=False)
            return "RETURNING"
        except db.Refused:
            continue


def _send_to(run, old, new, because):
    """Off one list and onto the other in one transaction, with a new code for the new shelter."""
    at = clock.iso()
    run_id = run["runId"]
    facts = {"runId": run_id, "items": run["items"], "reason": f"NEED_{because}"}
    db.transact(
        runs.update_run(
            run,
            "SET #needId = :new, #shelter = :shelter, #reroutedFrom = :from, #otp = :otp, "
            "#otpAttempts = :zero, #rerouteCount = #rerouteCount + :one, #updatedAt = :at",
            {
                ":new": new["needId"],
                ":shelter": runs.shelter_of(new),
                ":from": {"needId": old["needId"], "name": old["shelterName"], "because": because},
                ":otp": ids.otp(run["otp"]),
                ":zero": 0,
                ":one": 1,
                ":at": at,
            },
        ),
        db.update(
            "Needs",
            {"needId": new["needId"]},
            "SET #incoming.#run = :items, #updatedAt = :at",
            "#status = :open",
            {":items": run["items"], ":at": at, ":open": "OPEN"},
            run=run_id,
        ),
        runs.off_the_list(run, at),
        audit.bundle_row(
            run["bundleId"], "REROUTED", BY, fromNeed=old["needId"], toNeed=new["needId"], **facts
        ),
        audit.need_row(old["needId"], "RUN_REMOVED", BY, toNeed=new["needId"], **facts),
        audit.need_row(new["needId"], "RUN_ADDED", BY, fromNeed=old["needId"], **facts),
    )
