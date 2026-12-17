"""Called once by the timer of a claim, about a minute after its 20 minutes are over."""

from blanket import runs


def handler(event, context=None):
    return {"runId": event["runId"], "expired": runs.expire(event["runId"])}
