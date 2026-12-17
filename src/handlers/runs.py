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
    return {"runs": [runs.view(run) for run in runs.mine(request.user)]}


def active(request):
    return {"runs": [runs.view_for_board(run) for run in runs.on_the_road()]}


def one(request):
    run = runs.require(request.path["runId"])
    named = request.user.sees_names or run["volunteerId"] == request.user.id
    return {"run": runs.view(run) if named else runs.view_for_board(run)}


def pickup(request):
    return {"run": runs.view(runs.pickup(request.user, request.path["runId"]))}


def release(request):
    return {"run": runs.view(runs.release(request.user, request.path["runId"]))}


def hand_back(request):
    return {"run": runs.view(runs.hand_back(request.user, request.path["runId"]))}


handler = web.serve(
    {
        "GET /runs/suggested": (suggested, "volunteer"),
        "GET /runs/mine": (mine, "volunteer"),
        "GET /runs/active": (active,),
        "GET /runs/{runId}": (one,),
        "POST /runs/{runId}/pickup": (pickup, "volunteer"),
        "POST /runs/{runId}/release": (release, "volunteer"),
        "POST /runs/{runId}/return": (hand_back, "volunteer"),
    }
)
