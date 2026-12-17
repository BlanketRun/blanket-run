"""Everything about the 4-digit code: the volunteer confirms with it, the coordinator renews it."""

from blanket import deliveries, runs, validate, web


def deliver(request):
    code = validate.code(request.body)
    run, already = deliveries.confirm(request.user.id, request.path["runId"], code)
    return {"run": runs.view(run), "alreadyConfirmed": already}


def new_code(request):
    run = deliveries.new_code(request.user.id, request.path["runId"])
    return {"run": runs.view_for_coordinator(run)}


handler = web.serve(
    {
        "POST /runs/{runId}/deliver": (deliver, "volunteer"),
        "POST /runs/{runId}/otp": (new_code, "coordinator"),
    }
)
