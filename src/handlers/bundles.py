"""/bundles: the stock at the drop points."""

from blanket import bundles, validate, web


def stock(request):
    status = request.query.get("status", "ALL").upper()
    if status not in (*bundles.STATUSES, "ALL"):
        raise validate.bad(f"status must be ALL or one of: {', '.join(bundles.STATUSES)}.")
    names = request.user.sees_names
    return {"bundles": [bundles.view(bundle, names) for bundle in bundles.listing(status)]}


def log_bundle(request):
    return {"bundle": bundles.view(bundles.create(request.user, request.body))}


def one(request):
    bundle = bundles.require(request.path["bundleId"])
    return {"bundle": bundles.view(bundle, request.user.sees_names)}


handler = web.serve(
    {
        "GET /bundles": (stock,),
        "POST /bundles": (log_bundle, "organiser"),
        "GET /bundles/{bundleId}": (one,),
    }
)
