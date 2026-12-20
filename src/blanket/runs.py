"""Runs: one volunteer taking one bundle to one shelter.

CLAIMED -> IN_TRANSIT -> DELIVERED is the good path. The other endings:
EXPIRED (not picked up in time), CANCELLED (given up, or no shelter needs it any more),
RETURNING -> RETURNED (already carrying, and no shelter needs it any more).

While a run is CLAIMED its bundle is RESERVED; while it is IN_TRANSIT or RETURNING its bundle
is IN_TRANSIT. Both always change in the same transaction.
"""

from blanket import audit, bundles, clock, config, db, events, ids, needs
from blanket.errors import ApiError, not_found

ACTIVE = ("CLAIMED", "IN_TRANSIT", "RETURNING")
MAX_WRONG_CODES = 5


def new(volunteer, bundle, need):
    """A run that is not saved yet. The place names are copied in, so a list of runs can be
    shown without reading three tables."""
    at = clock.iso()
    return {
        "runId": ids.new("run"),
        "bundleId": bundle["bundleId"],
        "needId": need["needId"],
        "volunteerId": volunteer.id,
        "volunteerName": volunteer.name,
        "status": "CLAIMED",
        "items": bundle["items"],
        "dropPoint": {"name": bundle["dropPointName"], "lat": bundle["lat"], "lng": bundle["lng"]},
        "shelter": shelter_of(need),
        "otp": ids.otp(),
        "otpAttempts": 0,
        "claimExpiresAt": clock.now() + config.claim_ttl(),
        "rerouteCount": 0,
        "createdAt": at,
        "updatedAt": at,
    }


def shelter_of(need):
    """Where to go, and who has the code there."""
    return {
        "name": need["shelterName"],
        "lat": need["lat"],
        "lng": need["lng"],
        "coordinatorName": need.get("coordinatorName"),
    }


def require(run_id):
    run = db.get("Runs", runId=run_id)
    if run is None:
        raise not_found("run")
    return run


def require_mine(run_id, volunteer):
    run = require(run_id)
    if run["volunteerId"] != volunteer.id:
        raise ApiError(403, "NOT_YOUR_RUN", "This run belongs to another volunteer.")
    return run


# ------------------------------------------------------------------- lists ---


def mine(volunteer):
    """My runs, newest first. The index can be a moment behind, so active runs are read again
    from the table: a reroute must never be hidden."""
    listed = db.query("Runs", "volunteerId", volunteer.id, index="byVolunteer", newest_first=True, limit=50)
    active = [run["runId"] for run in listed if run["status"] in ACTIVE]
    fresh = {run["runId"]: run for run in db.get_many("Runs", "runId", active)}
    found = [fresh.get(run["runId"], run) for run in listed]
    _send_lost_events_again(found)
    return found


def _send_lost_events_again(found):
    """A run still heading to a need that is not open means its NeedChanged event is on its way,
    or was lost. Sending it twice does no harm; losing it would leave a volunteer at a full shelter.

    Only for a need that has left OPEN. A need that was lowered and is still open is never sent
    again from here: every volunteer's app asks every few seconds, and each answer would start a
    reroute. A lost event for a lower costs nothing worse than what we did before it existed:
    the surplus runs keep going and are rerouted when the shelter fills.
    """
    heading_to = [run["needId"] for run in found if run["status"] in ("CLAIMED", "IN_TRANSIT")]
    for need in db.get_many("Needs", "needId", heading_to):
        if need["status"] != "OPEN":
            events.need_changed(need["needId"], need["status"])


def on_the_road():
    """Every active run, for the live board."""
    found = [run for s in ACTIVE for run in db.query("Runs", "status", s, index="byStatus", limit=100)]
    return [run for run in found if not expired(run)]


def incoming(coordinator, need_id):
    """The runs heading to my shelter. The only list that shows the codes."""
    need = needs.require_mine(need_id, coordinator)
    found = db.get_many("Runs", "runId", need["incoming"])
    live = [run for run in found if run["needId"] == need_id and not expired(run)]
    return sorted(live, key=lambda run: run["createdAt"])


# ------------------------------------------------------------------- views ---


def expired(run):
    """The claim ran out, even if no timer has tidied it up yet."""
    return run["status"] == "CLAIMED" and run["claimExpiresAt"] < clock.now()


def view(run):
    """For the volunteer of this run, and for coordinators and organisers. The code and the id of the
    volunteer are left out on purpose: this is a list of what to show, so a new field stays hidden
    until someone adds it here."""
    public = (
        "runId", "bundleId", "needId", "volunteerName", "status", "items", "dropPoint", "shelter",
        "claimExpiresAt", "rerouteCount", "reroutedFrom", "endReason",
        "createdAt", "updatedAt", "pickedUpAt", "deliveredAt",
    )  # fmt: skip
    shown = {field: run[field] for field in public if field in run}
    shown["expired"] = expired(run)
    shown["codeTriesLeft"] = MAX_WRONG_CODES - run["otpAttempts"]
    if run["status"] == "CLAIMED":
        # Counted here, so a phone with a wrong clock still shows the right countdown.
        shown["secondsLeft"] = max(0, run["claimExpiresAt"] - clock.now())
    return shown


def view_for_board(run):
    """For the live board: everyone sees the run, but nobody's name."""
    shown = {key: value for key, value in view(run).items() if key != "volunteerName"}
    place = {key: run["shelter"][key] for key in ("name", "lat", "lng")}
    return shown | {"shelter": place}


def view_for_coordinator(run):
    """Only for the coordinator who posted the need."""
    return {**view(run), "otp": run["otp"]}


# ---------------------------------------------------- what a volunteer does ---


def pickup(volunteer, run_id):
    """The volunteer has the bundle. From here on the 20 minutes no longer matter."""
    for _ in db.attempts():
        run = require_mine(run_id, volunteer)
        if run["status"] == "IN_TRANSIT":
            return run  # a second tap
        if run["status"] != "CLAIMED":
            raise ApiError(409, "CANNOT_PICK_UP", "This run has ended, so there is nothing to pick up.")
        if expired(run):
            raise _claim_expired()
        at = clock.iso()
        try:
            db.transact(
                db.update(
                    "Bundles",
                    {"bundleId": run["bundleId"]},
                    "SET #status = :in_transit, #updatedAt = :at REMOVE #claimExpiresAt",
                    "#runId = :run AND #status = :reserved",
                    {":in_transit": "IN_TRANSIT", ":at": at, ":run": run_id, ":reserved": "RESERVED"},
                ),
                update_run(
                    run,
                    "SET #status = :in_transit, #pickedUpAt = :at, #updatedAt = :at REMOVE #claimExpiresAt",
                    {":in_transit": "IN_TRANSIT", ":at": at},
                ),
                # Only a run on the need's list may go on the road: that list is what a reroute reads.
                db.check("Needs", {"needId": run["needId"]}, "attribute_exists(#incoming.#run)", run=run_id),
                audit.bundle_row(run["bundleId"], "PICKED_UP", volunteer, runId=run_id, needId=run["needId"]),
            )
        except db.Refused:
            _explain_refused_pickup(run)
            continue
        return require(run_id)


def _explain_refused_pickup(run):
    """Raise if trying again cannot help. Return if the run was only moved or someone was writing."""
    if db.get("Bundles", bundleId=run["bundleId"]).get("runId") != run["runId"]:
        raise _claim_expired()
    need = db.get("Needs", needId=run["needId"])
    if run["runId"] not in need["incoming"] and db.get_settled("Runs", runId=run["runId"]) == run:
        raise ApiError(
            409, "CLAIM_NOT_COMPLETE", "This claim did not go through. Give it back and claim again."
        )


def _claim_expired():
    return ApiError(409, "CLAIM_EXPIRED", "The time to pick this up has run out. Please claim again.")


def release(volunteer, run_id):
    """Before pickup: "I cannot go after all". The bundle is free again at once."""
    for _ in db.attempts():
        run = require_mine(run_id, volunteer)
        if run["status"] in ("CANCELLED", "EXPIRED"):
            return run
        if run["status"] != "CLAIMED":
            raise ApiError(409, "CANNOT_RELEASE", "You already have the bundle. Bring it back instead.")
        try:
            leave(run, "CANCELLED", "RELEASED", volunteer, free_bundle=_holds_bundle(run))
        except db.Refused:
            continue
        return require(run_id)


def hand_back(volunteer, run_id):
    """The bundle is back at the drop point. Asked for after a reroute found no shelter, but a
    volunteer who cannot finish may also do it."""
    for _ in db.attempts():
        run = require_mine(run_id, volunteer)
        if run["status"] == "RETURNED":
            return run
        if run["status"] not in ("RETURNING", "IN_TRANSIT"):
            raise ApiError(409, "CANNOT_RETURN", "You are not carrying this bundle.")
        try:
            # A returning run left the need's list when it turned back.
            leave(run, "RETURNED", "RETURNED", volunteer, on_list=run["status"] == "IN_TRANSIT")
        except db.Refused:
            continue
        return require(run_id)


# ------------------------------------------------------------------ expiry ---


def expire(run_id, by="timer"):
    """Tidy up one claim that ran out. Safe to call late, early, twice or for nothing."""
    for _ in db.attempts():
        run = db.get("Runs", runId=run_id)
        if run is None or not expired(run):
            return False
        try:
            # If someone else has claimed the bundle by now, only the old run is closed.
            leave(run, "EXPIRED", "CLAIM_EXPIRED", by, free_bundle=_holds_bundle(run))
        except db.Refused:
            continue
        return True


# ------------------------------------------------------------ shared writes ---


def leave(run, status, action, by, reason=None, free_bundle=True, on_list=True):
    """Take a run off its shelter without a delivery.

    The run, its bundle, the need's list and the audit rows change together, and only if the run
    is still exactly as we read it.
    """
    at = clock.iso()
    changes = [
        update_run(
            run,
            "SET #status = :to, #endReason = :reason, #updatedAt = :at",
            {":to": status, ":reason": reason or action, ":at": at},
        ),
        audit.bundle_row(
            run["bundleId"], action, by, runId=run["runId"], needId=run["needId"], reason=reason
        ),
    ]
    if free_bundle:
        changes.append(put_back_in_stock(run, at))
    if on_list:
        changes.append(off_the_list(run, at))
        changes.append(
            audit.need_row(
                run["needId"],
                "RUN_REMOVED",
                by,
                runId=run["runId"],
                items=run["items"],
                reason=reason or action,
            )
        )
    db.transact(*changes)


def put_back_in_stock(run, at):
    """Free the bundle, but only if this run still holds it. A late timer cannot free a bundle
    that someone else has claimed since."""
    return db.update(
        "Bundles",
        {"bundleId": run["bundleId"]},
        "SET #status = :available, #updatedAt = :at "
        "REMOVE #claimedBy, #claimedByName, #claimExpiresAt, #runId",
        "#runId = :run AND #status = :held",
        {
            ":available": "AVAILABLE",
            ":at": at,
            ":run": run["runId"],
            ":held": "RESERVED" if run["status"] == "CLAIMED" else "IN_TRANSIT",
        },
    )


def off_the_list(run, at):
    return db.update(
        "Needs",
        {"needId": run["needId"]},
        "SET #updatedAt = :at REMOVE #incoming.#run",
        None,
        {":at": at},
        run=run["runId"],
    )


def update_run(run, change, values, extra_condition=""):
    """Change a run only if its status and shelter are still what we read."""
    return db.update(
        "Runs",
        {"runId": run["runId"]},
        change,
        "#status = :was AND #needId = :need" + extra_condition,
        {**values, ":was": run["status"], ":need": run["needId"]},
    )


def _holds_bundle(run):
    bundle = bundles.require(run["bundleId"])
    return bundle.get("runId") == run["runId"] and bundle["status"] == "RESERVED"
