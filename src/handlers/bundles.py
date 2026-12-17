"""/bundles: the stock at the drop points."""

from blanket import bundles, validate, web


def stock(request):
    status = request.query.get("status", "ALL").upper()
    if status not in (*bundles.STATUSES, "ALL"):
        raise validate.bad(f"status must be ALL or one of: {', '.join(bundles.STATUSES)}.")
    return {"bundles": [bundles.view(bundle) for bundle in bundles.listing(status)]}


def log_bundle(request):
    return {"bundle": bundles.view(bundles.create(request.user.id, request.body))}


def one(request):
    return {"bundle": bundles.view(bundles.require(request.path["bundleId"]))}


handler = web.serve(
    {
        "GET /bundles": (stock, None),
        "POST /bundles": (log_bundle, "organiser"),
        "GET /bundles/{bundleId}": (one, None),
    }
)
