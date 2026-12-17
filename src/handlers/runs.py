"""/runs: what to take next, my runs, the live board, and the steps before and after the road."""

from blanket import runs, suggestions, validate, web


def suggested(request):
    start = None
    if "lat" in request.query or "lng" in request.query:
        try:
            start = {"lat": float(request.query["lat"]), "lng": float(request.query["lng"])}
        except (KeyError, ValueError):
            raise validate.bad("Give both lat and lng as numbers, or neither.") from None
        start = validate.place(start)
    return {"suggestions": suggestions.for_volunteer(start)}


def mine(request):
    return {"runs": [runs.view(run) for run in runs.mine(request.user.id)]}


def active(request):
    return {"runs": [runs.view_for_board(run) for run in runs.on_the_road()]}


def one(request):
    return {"run": runs.view(runs.require(request.path["runId"]))}


def pickup(request):
    return {"run": runs.view(runs.pickup(request.user.id, request.path["runId"]))}


def release(request):
    return {"run": runs.view(runs.release(request.user.id, request.path["runId"]))}


def hand_back(request):
    return {"run": runs.view(runs.hand_back(request.user.id, request.path["runId"]))}


handler = web.serve(
    {
        "GET /runs/suggested": (suggested, "volunteer"),
        "GET /runs/mine": (mine, "volunteer"),
        "GET /runs/active": (active, None),
        "GET /runs/{runId}": (one, None),
        "POST /runs/{runId}/pickup": (pickup, "volunteer"),
        "POST /runs/{runId}/release": (release, "volunteer"),
        "POST /runs/{runId}/return": (hand_back, "volunteer"),
    }
)
