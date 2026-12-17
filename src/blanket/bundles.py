"""Bundles: the stock at the drop points. One bundle is always moved as a whole."""

from blanket import audit, clock, db, ids, validate
from blanket.errors import not_found

STATUSES = ("AVAILABLE", "RESERVED", "IN_TRANSIT", "DELIVERED")


def create(organiser, body):
    at = clock.iso()
    bundle = {
        "bundleId": ids.new("bundle"),
        "dropPointName": validate.text(body, "dropPointName", "the drop point's name"),
        **validate.place(body),
        "items": validate.items(body),
        "status": "AVAILABLE",
        "organiserId": organiser.id,
        "createdAt": at,
        "updatedAt": at,
    }
    db.transact(
        db.put_new("Bundles", bundle, "bundleId"),
        audit.bundle_row(bundle["bundleId"], "LOGGED", organiser, items=bundle["items"]),
    )
    return bundle


def require(bundle_id):
    bundle = db.get("Bundles", bundleId=bundle_id)
    if bundle is None:
        raise not_found("bundle")
    return bundle


def listing(status="ALL", limit=100):
    wanted = STATUSES if status == "ALL" else (status,)
    return [
        bundle
        for s in wanted
        for bundle in db.query("Bundles", "status", s, index="byStatus", newest_first=True, limit=limit)
    ]


def claimable(bundle, now):
    """The same rule as the condition in claims.reserve(). Only a hint: the database decides."""
    if bundle["status"] == "RESERVED":
        return bundle["claimExpiresAt"] < now
    return bundle["status"] == "AVAILABLE"


def view(bundle, names=False):
    """With names=True also who has claimed it, for coordinators and organisers."""
    now = clock.now()
    public = (
        "bundleId", "dropPointName", "lat", "lng", "items", "status", "runId", "claimExpiresAt",
        "createdAt", "updatedAt",
    )  # fmt: skip
    shown = {field: bundle[field] for field in public if field in bundle}
    if names and "claimedBy" in bundle:
        shown["claimedByName"] = bundle.get("claimedByName")
    shown["claimable"] = claimable(bundle, now)
    if bundle["status"] == "RESERVED":
        shown["secondsLeft"] = max(0, bundle["claimExpiresAt"] - now)
    return shown
