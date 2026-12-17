"""GET /audit/{kind}/{id}: the history of one bundle or one need. This Lambda can only read it."""

from blanket import audit, validate, web


def history(request):
    kind = request.path["kind"]
    if kind not in ("bundle", "need"):
        raise validate.bad("Ask for /audit/bundle/{id} or /audit/need/{id}.")
    rows = audit.history(kind, request.path["id"])
    return {"entries": [{k: v for k, v in row.items() if k not in ("pk", "sk")} for row in rows]}


handler = web.serve({"GET /audit/{kind}/{id}": (history, None)})
