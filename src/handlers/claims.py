"""POST /claims: a volunteer takes a bundle for a shelter. One winner per bundle."""

from blanket import claims, runs, validate, web


def claim(request):
    bundle_id = validate.text(request.body, "bundleId", "the bundleId")
    need_id = validate.text(request.body, "needId", "the needId")
    return {"run": runs.view(claims.claim(request.user.id, bundle_id, need_id))}


handler = web.serve({"POST /claims": (claim, "volunteer")})
