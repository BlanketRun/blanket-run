"""Settings. template.yaml sets them as environment variables."""

import os


def table(name):
    """table("Needs") is the real name of the needs table."""
    return os.environ[f"{name.upper()}_TABLE"]


def claim_ttl():
    """How long a claim lasts before pickup, in seconds. 20 minutes unless told otherwise."""
    return int(os.environ.get("CLAIM_TTL_SECONDS", "1200"))


def event_bus():
    """Empty on a laptop and in tests: then the reroute runs in the same process."""
    return os.environ.get("EVENT_BUS_NAME", "")


def expiry_timer():
    """Where a claim's timer calls. None on a laptop and in tests."""
    function = os.environ.get("EXPIRE_FUNCTION_ARN", "")
    if not function:
        return None
    return {
        "function": function,
        "role": os.environ["SCHEDULER_ROLE_ARN"],
        "group": os.environ["SCHEDULE_GROUP"],
    }


def demo_sign_in():
    """Demo sign-in must be asked for, and it only works on a laptop. On AWS the Lambda service sets
    AWS_LAMBDA_FUNCTION_NAME, which nobody can change, and then no setting can switch demo on."""
    return os.environ.get("AUTH_MODE") == "demo" and "AWS_LAMBDA_FUNCTION_NAME" not in os.environ


def allowed_origin():
    return os.environ.get("ALLOWED_ORIGIN", "*")
