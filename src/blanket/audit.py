"""The audit trail: one row for everything that happens to a bundle or a need.

Rows are only ever added. put_new() refuses to overwrite, and the functions that write
have no permission to update or delete. Codes (OTPs) never go into a row.

`by` is the person who did it (auth.User), or one word for our own machinery, like "timer".
"""

import uuid

from blanket import clock, db


def bundle_row(bundle_id, action, by, **details):
    return _row(f"BUNDLE#{bundle_id}", action, by, details)


def need_row(need_id, action, by, **details):
    return _row(f"NEED#{need_id}", action, by, details)


def write(row):
    """Write one row on its own. Rows that belong to a change go into its transaction instead."""
    try:
        db.write(row)
    except db.Refused:
        pass  # The key is random, so only our own repeated request can be in the way.


def history(kind, item_id):
    """Every row of one bundle or need, oldest first."""
    return db.query("Audit", "pk", f"{kind.upper()}#{item_id}")


def view(row):
    """A row for people to read, with the name of who did it. The id stays in the table: it tells two
    people with the same name apart."""
    shown = {key: value for key, value in row.items() if key not in ("pk", "sk", "byName")}
    return shown | {"by": row.get("byName", row["by"])}


def _row(pk, action, by, details):
    at = clock.stamp()
    who = {"by": by} if isinstance(by, str) else {"by": by.id, "byName": by.name}
    item = {"pk": pk, "sk": f"{at}#{uuid.uuid4().hex[:12]}", "at": at, "action": action, **who}
    item.update({key: value for key, value in details.items() if value is not None})
    return db.put_new("Audit", item, "pk")
