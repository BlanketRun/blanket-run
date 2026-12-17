"""GET /audit/{kind}/{id}: the history of one bundle or one need, with names. So it is only for
coordinators and organisers. This Lambda can only read."""

from blanket import audit, auth, validate, web


def history(request):
    kind = request.path["kind"]
    if kind not in ("bundle", "need"):
        raise validate.bad("Ask for /audit/bundle/{id} or /audit/need/{id}.")
    return {"entries": [audit.view(row) for row in audit.history(kind, request.path["id"])]}


handler = web.serve({"GET /audit/{kind}/{id}": (history, *auth.SEE_NAMES)})
