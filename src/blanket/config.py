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


def auth_mode():
    """ "demo" must be asked for. Anything else means: trust only the signed-in user."""
    return os.environ.get("AUTH_MODE", "cognito")


def allowed_origin():
    return os.environ.get("ALLOWED_ORIGIN", "*")
