"""Announces that a need has left OPEN, so its incoming runs get a new shelter."""

import functools
import json
import logging

import boto3

from blanket import config

log = logging.getLogger("blanket")

SOURCE = "blanket-run"
NEED_CHANGED = "NeedChanged"


@functools.lru_cache(maxsize=1)
def _bus_client():
    return boto3.client("events")


def need_changed(need_id, status):
    """Call this after the need was written, never before.

    The write is already done when we get here, so a failure must not turn the answer into an
    error. If the event is lost, GET /runs/mine sends it again.
    """
    try:
        if not config.event_bus():
            from blanket import reroute  # here, because reroute needs modules that need this one

            reroute.reroute_need(need_id)
            return
        answer = _bus_client().put_events(
            Entries=[
                {
                    "EventBusName": config.event_bus(),
                    "Source": SOURCE,
                    "DetailType": NEED_CHANGED,
                    "Detail": json.dumps({"needId": need_id, "status": status}),
                }
            ]
        )
        if answer["FailedEntryCount"]:
            raise RuntimeError(answer["Entries"])
    except Exception:
        log.exception("NeedChanged for %s was not handled", need_id)
