"""Needs: what a shelter asked for, what has arrived and what is on the way.

ledgerVersion goes up by one with every change to the status, the asked or the delivered
numbers. A writer says which version it read; if someone was faster, the write is refused and
it reads again.
"""

from blanket import audit, clock, db, events, ids, scoring, validate
from blanket.errors import ApiError, not_found

DEFAULT_NEED_BY = 12 * 60 * 60


def create(coordinator, body):
    at = clock.iso()
    need = {
        "needId": ids.new("need"),
        "shelterName": validate.text(body, "shelterName", "the shelter's name"),
        **validate.place(body),
        "items": validate.items(body),
        "delivered": {},
        "incoming": {},
        "urgency": validate.urgency(body) if "urgency" in body else "medium",
        "needBy": validate.need_by(body) if body.get("needBy") else clock.iso(clock.now() + DEFAULT_NEED_BY),
        "status": "OPEN",
        "coordinatorId": coordinator.id,
        "coordinatorName": coordinator.name,
        "ledgerVersion": 0,
        "createdAt": at,
        "updatedAt": at,
        "confirmedAt": at,
    }
    db.transact(
        db.put_new("Needs", need, "needId"),
        audit.need_row(need["needId"], "POSTED", coordinator, items=need["items"], urgency=need["urgency"]),
    )
    return need


def require(need_id):
    need = db.get("Needs", needId=need_id)
    if need is None:
        raise not_found("need")
    return need


def require_mine(need_id, coordinator):
    need = require(need_id)
    if need["coordinatorId"] != coordinator.id:
        raise ApiError(403, "NOT_YOUR_NEED", "Only the coordinator who posted this need can do that.")
    return need


def listing(status="OPEN", coordinator=None, ended_limit=100):
    """Open needs, the one that is due first on top. Full and closed ones pile up over a winter, so
    only the latest of those are listed."""
    found = []
    if status in ("OPEN", "ALL"):
        found += db.query("Needs", "status", "OPEN", index="byStatus")
    for ended in ("FILLED", "CLOSED"):
        if status in (ended, "ALL"):
            found += db.query(
                "Needs", "status", ended, index="byStatus", newest_first=True, limit=ended_limit
            )
    return [need for need in found if coordinator is None or need["coordinatorId"] == coordinator.id]


def change(coordinator, need_id, body):
    """Change or close a need. Sending nothing new means: "yes, we still need this"."""
    changes = {}
    if "items" in body:
        changes["items"] = validate.items(body)
    if "urgency" in body:
        changes["urgency"] = validate.urgency(body)
    if body.get("needBy"):
        changes["needBy"] = validate.need_by(body)
    if "status" in body:
        if body["status"] != "CLOSED":
            raise validate.bad("A need can only be set to CLOSED. To ask for more, post a new need.")
        changes["status"] = "CLOSED"

    for _ in db.attempts():
        need = require_mine(need_id, coordinator)
        if need["status"] != "OPEN":
            if need["status"] == changes.get("status"):
                return need  # closing twice is fine
            raise not_open(need)
        after = {**need, **changes}
        if after["status"] == "OPEN" and scoring.is_full(after):
            # Lowered to what has already arrived, or below it: the shelter is full. This is the
            # FILLED path, so every run on the way is rerouted, not only the surplus ones.
            after["status"] = "FILLED"
        action = {"OPEN": "CHANGED", "FILLED": "FILLED", "CLOSED": "CLOSED"}[after["status"]]
        at = clock.iso()
        try:
            db.transact(
                db.update(
                    "Needs",
                    {"needId": need_id},
                    "SET #items = :items, #urgency = :urgency, #needBy = :needBy, #status = :status, "
                    "#ledgerVersion = :next, #confirmedAt = :at, #updatedAt = :at",
                    "#ledgerVersion = :read",
                    {
                        ":items": after["items"],
                        ":urgency": after["urgency"],
                        ":needBy": after["needBy"],
                        ":status": after["status"],
                        ":next": need["ledgerVersion"] + 1,
                        ":read": need["ledgerVersion"],
                        ":at": at,
                    },
                ),
                audit.need_row(need_id, action if changes else "CONFIRMED", coordinator, **changes),
            )
        except db.Refused:
            continue
        if after["status"] != "OPEN":
            events.need_changed(need_id, after["status"])
        elif went_down(need["items"], after["items"]):
            # Still open, but asking for less: the runs that are now surplus get another shelter.
            events.need_changed(need_id, "OPEN")
        return require(need_id)


def went_down(before, after):
    """Does the shelter ask for less than it did? An amount lowered, or a type gone.

    Only this announces a need that stays open. Confirming it, or changing the urgency or the
    time, moves nobody, and an event per edit would use up the Lambdas we are allowed to run.
    """
    return any(after.get(kind, 0) < count for kind, count in before.items())


def not_open(need, **extra):
    what = "is full" if need["status"] == "FILLED" else "is closed"
    return ApiError(409, "NEED_NOT_OPEN", f"{need['shelterName']} {what}. It needs nothing more.", **extra)


def view(need):
    """With the name of who posted it, for coordinators and organisers. Needs from before we had names
    have none."""
    return {**view_for_board(need), "coordinatorName": need.get("coordinatorName")}


def view_for_board(need):
    """What everyone may see. `progress` is the three numbers a coordinator cares about."""
    coming = scoring.on_the_way(need)
    missing = scoring.missing(need)
    public = (
        "needId", "shelterName", "lat", "lng", "items", "delivered", "urgency", "needBy",
        "status", "createdAt", "updatedAt", "confirmedAt",
    )  # fmt: skip
    return {
        **{field: need[field] for field in public},
        "progress": {
            kind: {
                "asked": asked,
                "arrived": need["delivered"].get(kind, 0),
                "onTheWay": coming.get(kind, 0),
                "missing": missing[kind],
            }
            for kind, asked in need["items"].items()
        },
        "runsOnTheWay": len(need["incoming"]),
    }
