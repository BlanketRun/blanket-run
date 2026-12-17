"""/needs: the needs board, and the coordinator's own needs."""

from blanket import needs, runs, validate, web


def board(request):
    status = request.query.get("status", "OPEN").upper()
    if status not in ("OPEN", "FILLED", "CLOSED", "ALL"):
        raise validate.bad("status must be OPEN, FILLED, CLOSED or ALL.")
    only = request.user.id if request.query.get("mine") == "true" else None
    return {"needs": [needs.view(need) for need in needs.listing(status, only)]}


def post(request):
    return {"need": needs.view(needs.create(request.user.id, request.body))}


def one(request):
    return {"need": needs.view(needs.require(request.path["needId"]))}


def change(request):
    return {"need": needs.view(needs.change(request.user.id, request.path["needId"], request.body))}


def incoming(request):
    found = runs.incoming(request.user.id, request.path["needId"])
    return {"runs": [runs.view_for_coordinator(run) for run in found]}


handler = web.serve(
    {
        "GET /needs": (board, None),
        "POST /needs": (post, "coordinator"),
        "GET /needs/{needId}": (one, None),
        "PATCH /needs/{needId}": (change, "coordinator"),
        "GET /needs/{needId}/incoming": (incoming, "coordinator"),
    }
)
