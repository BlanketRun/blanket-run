"""A need left OPEN (full or closed). Give every run on its list a new place to go.

Nothing can join the list any more: a run gets on it only while the need is OPEN, and a need
never opens again. So the list we read here is complete. Running this twice does no harm,
because every move is conditional on the run still being where we read it.
"""

import logging

from blanket import audit, clock, db, ids, runs, suggestions

log = logging.getLogger("blanket")

BY = "reroute"


def reroute_need(need_id):
    """Returns what happened to each run: {run id: outcome}."""
    need = db.get("Needs", needId=need_id)
    if need is None or need["status"] == "OPEN":
        return {}
    waiting = [run for run in map(_read, need["incoming"]) if run]
    # Volunteers already carrying a bundle choose first. A claim not yet picked up costs less to cancel.
    waiting.sort(key=lambda run: (run["status"] != "IN_TRANSIT", run["createdAt"]))
    outcomes, failed = {}, []
    for run in waiting:
        try:
            outcomes[run["runId"]] = _move(run["runId"], need)
        except Exception:
            log.exception("Could not reroute %s", run["runId"])
            failed.append(run["runId"])
    if failed:
        raise RuntimeError(f"Not rerouted yet: {failed}")  # Lambda tries the event again
    return outcomes


def _read(run_id):
    # The run and the list may have changed in one transaction, so wait until it has settled.
    return db.get_settled("Runs", runId=run_id)


def _move(run_id, need):
    for _ in db.attempts():
        run = _read(run_id)
        if run["needId"] != need["needId"] or run["status"] not in ("CLAIMED", "IN_TRANSIT"):
            return "ALREADY_GONE"
        if runs.expired(run):
            runs.expire(run_id, by=BY)
            return "EXPIRED"
        target = suggestions.best_need_for(run)
        try:
            if target:
                _send_to(run, need, target)
                return "MOVED"
            reason = f"NEED_{need['status']}"
            if run["status"] == "CLAIMED":
                runs.leave(run, "CANCELLED", "RUN_CANCELLED", BY, reason=reason)
                return "CANCELLED"
            # Already carrying: the bundle stays with the volunteer until they hand it back.
            runs.leave(run, "RETURNING", "RETURN_ASKED", BY, reason=reason, free_bundle=False)
            return "RETURNING"
        except db.Refused:
            continue


def _send_to(run, old, new):
    """Off one list and onto the other in one transaction, with a new code for the new shelter."""
    at = clock.iso()
    run_id = run["runId"]
    facts = {"runId": run_id, "items": run["items"], "reason": f"NEED_{old['status']}"}
    db.transact(
        runs.update_run(
            run,
            "SET #needId = :new, #shelter = :shelter, #reroutedFrom = :from, #otp = :otp, "
            "#otpAttempts = :zero, #rerouteCount = #rerouteCount + :one, #updatedAt = :at",
            {
                ":new": new["needId"],
                ":shelter": runs.shelter_of(new),
                ":from": {"needId": old["needId"], "name": old["shelterName"], "because": old["status"]},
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
