"""Called by EventBridge when a need is full or closed."""

import logging

from blanket import reroute

log = logging.getLogger("blanket")


def handler(event, context=None):
    need_id = event["detail"]["needId"]
    outcomes = reroute.reroute_need(need_id)
    log.info("%s rerouted: %s", need_id, outcomes)
    return outcomes
