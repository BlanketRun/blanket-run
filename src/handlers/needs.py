"""/needs: the needs board, and the coordinator's own needs."""

from blanket import intake, needs, runs, validate, web


def board(request):
    status = request.query.get("status", "OPEN").upper()
    if status not in ("OPEN", "FILLED", "CLOSED", "ALL"):
        raise validate.bad("status must be OPEN, FILLED, CLOSED or ALL.")
    only = request.user if request.query.get("mine") == "true" else None
    return {"needs": [needs.view_for_board(need) for need in needs.listing(status, only)]}


def post(request):
    return {"need": needs.view(needs.create(request.user, request.body))}


def one(request):
    need = needs.require(request.path["needId"])
    return {"need": needs.view(need) if request.user.sees_names else needs.view_for_board(need)}


def change(request):
    return {"need": needs.view(needs.change(request.user, request.path["needId"], request.body))}


def draft(request):
    """A need read from a message, to fill in the form. Nothing is stored: the coordinator posts it."""
    message = validate.text(request.body, "message", "the message", longest=intake.LONGEST)
    named_before = [{"shelterName": need["shelterName"]} for need in needs.listing("ALL", request.user)]
    return intake.draft(message, named_before)


def incoming(request):
    found = runs.incoming(request.user, request.path["needId"])
    return {"runs": [runs.view_for_coordinator(run) for run in found]}


handler = web.serve(
    {
        "GET /needs": (board,),
        "POST /needs": (post, "coordinator"),
        "GET /needs/{needId}": (one,),
        "PATCH /needs/{needId}": (change, "coordinator"),
        "GET /needs/{needId}/incoming": (incoming, "coordinator"),
        "POST /needs/draft": (draft, "coordinator"),
    }
)
