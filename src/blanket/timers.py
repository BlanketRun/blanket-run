"""One timer per claim. It only tidies up: the claim condition is what enforces the 20 minutes,
so a timer that is late, early or lost breaks nothing."""

import functools
import json
import logging
from datetime import UTC, datetime

import boto3

from blanket import config

log = logging.getLogger("blanket")


@functools.lru_cache(maxsize=1)
def _scheduler():
    return boto3.client("scheduler")


def start(run):
    target = config.expiry_timer()
    if target is None:
        return  # tools/local_api.py sweeps instead
    # Schedules are only exact to about a minute, so aim for the first full minute after expiry.
    fire_at = datetime.fromtimestamp((run["claimExpiresAt"] // 60 + 1) * 60, UTC)
    try:
        _scheduler().create_schedule(
            Name=f"expire-{run['runId']}",
            GroupName=target["group"],
            ScheduleExpression=f"at({fire_at:%Y-%m-%dT%H:%M:%S})",
            ScheduleExpressionTimezone="UTC",
            FlexibleTimeWindow={"Mode": "OFF"},
            ActionAfterCompletion="DELETE",
            Target={
                "Arn": target["function"],
                "RoleArn": target["role"],
                "Input": json.dumps({"runId": run["runId"]}),
            },
        )
    except Exception:
        log.exception("No timer for %s. The claim still expires by its condition", run["runId"])
