"""Confirming a delivery with the 4-digit code. It counts once, however often it is sent."""

from blanket import audit, clock, db, events, ids, needs, runs, scoring
from blanket.errors import ApiError
from blanket.runs import MAX_WRONG_CODES


def confirm(volunteer, run_id, code):
    """Returns (run, already). `already` means an earlier request with this code did the work."""
    for _ in db.attempts():
        run = runs.require_mine(run_id, volunteer)
        if run["status"] == "DELIVERED":
            if run["otp"] == code:
                return run, True
            raise ApiError(409, "ALREADY_DELIVERED", "This run was already delivered.")
        _must_be_on_the_road(run)
        if run["otpAttempts"] >= MAX_WRONG_CODES:
            raise ApiError(423, "CODE_LOCKED", "Too many wrong codes. Ask the shelter for a new one.")
        if run["otp"] != code:
            left = _count_wrong_code(run)
            if left is None:
                continue  # the run changed meanwhile: maybe this code is right now
            hint = f"{left} tries left." if left else "That was the last try. Ask the shelter for a new code."
            raise ApiError(400, "WRONG_CODE", f"That code is not right. {hint}", triesLeft=left)

        need = needs.require(run["needId"])
        filled = need["status"] == "OPEN" and scoring.is_full(_with_delivery(need, run))
        try:
            db.transact(*_delivery(run, need, filled))
        except db.Refused:
            continue
        if filled:
            events.need_changed(need["needId"], "FILLED")
        return runs.require(run_id), False


def _delivery(run, need, filled):
    """Everything a delivery changes. It happens together or not at all."""
    at = clock.iso()
    run_id, bundle_id, need_id, volunteer = run["runId"], run["bundleId"], run["needId"], run["volunteerId"]
    delivered = _with_delivery(need, run)["delivered"]
    kinds = sorted(run["items"])
    counts = "".join(f", #delivered.#{kind} = :{kind}" for kind in kinds)
    facts = {"runId": run_id, "items": run["items"]}
    writes = [
        runs.update_run(
            run,
            "SET #status = :delivered, #deliveredAt = :at, #updatedAt = :at",
            {":delivered": "DELIVERED", ":at": at, ":code": run["otp"], ":max": MAX_WRONG_CODES},
            " AND #otp = :code AND #otpAttempts < :max",
        ),
        db.update(
            "Bundles",
            {"bundleId": bundle_id},
            "SET #status = :delivered, #updatedAt = :at",
            "#runId = :run AND #status = :in_transit",
            {":delivered": "DELIVERED", ":at": at, ":run": run_id, ":in_transit": "IN_TRANSIT"},
        ),
        db.update(
            "Needs",
            {"needId": need_id},
            f"SET #status = :status, #ledgerVersion = :next, #updatedAt = :at{counts} REMOVE #incoming.#run",
            "#ledgerVersion = :read",
            {
                ":status": "FILLED" if filled else need["status"],
                ":read": need["ledgerVersion"],
                ":next": need["ledgerVersion"] + 1,
                ":at": at,
                **{f":{kind}": delivered[kind] for kind in kinds},
            },
            run=run_id,
        ),
        db.put_new(
            "Deliveries",
            {
                "deliveryId": run_id,
                "bundleId": bundle_id,
                "needId": need_id,
                "volunteerId": volunteer,
                "shelterName": need["shelterName"],
                "items": run["items"],
                "deliveredAt": at,
            },
            "deliveryId",
        ),
        audit.bundle_row(bundle_id, "DELIVERED", volunteer, needId=need_id, **facts),
        audit.need_row(need_id, "DELIVERED", volunteer, bundleId=bundle_id, **facts),
    ]
    if filled:
        writes.append(audit.need_row(need_id, "FILLED", volunteer, runId=run_id))
    return writes


def _with_delivery(need, run):
    delivered = dict(need["delivered"])
    for kind, count in run["items"].items():
        delivered[kind] = delivered.get(kind, 0) + count
    return {**need, "delivered": delivered}


def _must_be_on_the_road(run):
    if run["status"] == "IN_TRANSIT":
        return
    if run["status"] == "CLAIMED":
        raise ApiError(409, "NOT_PICKED_UP", "First mark the bundle as picked up.")
    if run["status"] == "RETURNING":
        raise ApiError(409, "RETURN_ASKED", "No shelter needs this now. Please bring the bundle back.")
    raise ApiError(409, "RUN_ENDED", "This run has ended.")


def _count_wrong_code(run):
    """Add one wrong try, at most up to the limit. Returns the tries left, or None if the run
    is no longer as we read it."""
    try:
        before = db.write(
            runs.update_run(
                run,
                "SET #otpAttempts = #otpAttempts + :one",
                {":one": 1, ":code": run["otp"], ":max": MAX_WRONG_CODES},
                " AND #otp = :code AND #otpAttempts < :max",
            )
        )
    except db.Refused:
        return None
    left = MAX_WRONG_CODES - before["otpAttempts"] - 1
    audit.write(
        audit.bundle_row(
            run["bundleId"], "WRONG_CODE", run["volunteerId"], runId=run["runId"], triesLeft=left
        )
    )
    return left


def new_code(coordinator, run_id):
    """The coordinator hands out a new code. The old one stops working and the tries start again."""
    for _ in db.attempts():
        run = runs.require(run_id)
        needs.require_mine(run["needId"], coordinator)
        if run["status"] not in ("CLAIMED", "IN_TRANSIT"):
            raise ApiError(409, "RUN_ENDED", "This run is no longer on its way to you.")
        try:
            db.transact(
                runs.update_run(
                    run,
                    "SET #otp = :new, #otpAttempts = :zero, #updatedAt = :at",
                    {":new": ids.otp(run["otp"]), ":zero": 0, ":at": clock.iso(), ":code": run["otp"]},
                    " AND #otp = :code",
                ),
                audit.bundle_row(
                    run["bundleId"], "NEW_CODE", coordinator, runId=run_id, needId=run["needId"]
                ),
            )
        except db.Refused:
            continue
        return runs.require(run_id)
