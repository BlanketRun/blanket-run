"""Answers that are not a success. The web app shows the message as it is, so use plain words."""


class ApiError(Exception):
    def __init__(self, status, code, message, **extra):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra

    def body(self):
        return {"error": {"code": self.code, "message": self.message}, **self.extra}


class Busy(ApiError):
    """Too many people changed the same thing at once. Nothing was half-done; try again."""

    def __init__(self):
        super().__init__(503, "BUSY", "Too many people at once. Please try again.")


def not_found(what):
    return ApiError(404, f"{what.upper()}_NOT_FOUND", f"We cannot find this {what}.")
