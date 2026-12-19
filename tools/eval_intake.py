"""How often the message reader gets a draft right: every case in tests/intake_cases.py, judged
field by field.

    python tools/eval_intake.py
    python tools/eval_intake.py --out docs/results/intake-eval.json

A case passes when every field it names is right. Nothing here calls AWS.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).parent.parent / "src"), str(Path(__file__).parent.parent / "tests")]

from intake_cases import CASES, HELD_OUT, NOW  # noqa: E402

from blanket import clock, intake  # noqa: E402

JUDGED = ("items", "area", "shelterName", "urgency", "needBy", "check", "notUnderstood")


def local_time(iso, now):
    """"21:00" for today, "+1 07:00" for tomorrow, as people in India read it."""
    if iso is None:
        return None
    at = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(intake.IST)
    days = (at.date() - now.date()).days
    return f"{'+' + str(days) + ' ' if days else ''}{at:%H:%M}"


def seen(result, field, now):
    draft = result["draft"]
    if field == "area":
        return draft["area"] and draft["area"]["name"]
    if field == "needBy":
        return local_time(draft["needBy"], now)
    if field in ("check", "notUnderstood"):
        return result[field]
    return draft[field]


def judge(cases=CASES, now_text=NOW):
    now = datetime.fromisoformat(now_text)
    rows = []
    with mock.patch.object(clock, "seconds", lambda: now.timestamp()):
        for message, expect in cases:
            result = intake.draft(message)
            wrong = {}
            for field in JUDGED:
                if field not in expect:
                    continue
                got = seen(result, field, now)
                want = expect[field]
                if field in ("check", "notUnderstood"):
                    ok = set(want) <= set(got)  # it may say more, but not less
                else:
                    ok = got == want
                if not ok:
                    wrong[field] = {"expected": want, "got": got}
            limit = bool(expect.get("limit"))
            rows.append({"message": message, "passed": not wrong, "wrong": wrong, "limit": limit})
    return rows


def summary(cases, rows):
    fields = {}
    for (_, expect), row in zip(cases, rows, strict=True):
        for field in JUDGED:
            if field in expect:
                right, total = fields.get(field, (0, 0))
                fields[field] = (right + (field not in row["wrong"]), total + 1)
    return {
        "cases": len(rows),
        "passed": sum(row["passed"] for row in rows),
        "knownLimits": sum(row["limit"] for row in rows),
        "byField": {field: f"{right}/{total}" for field, (right, total) in fields.items()},
    }


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="also write the result to this JSON file")
    options = parser.parse_args(arguments)
    report, surprises = {"engine": "rules", "clock": NOW}, 0
    for name, cases in (("built with", CASES), ("held out", HELD_OUT)):
        rows = judge(cases)
        print(f"--- {name}")
        for row in rows:
            mark = "PASS" if row["passed"] else ("KNOWN" if row["limit"] else "FAIL")
            print(f"{mark:5}  {row['message']}")
            for field, difference in row["wrong"].items():
                print(f"         {field}: expected {difference['expected']!r}, got {difference['got']!r}")
        total = summary(cases, rows)
        print(f"{total['passed']} of {total['cases']} messages fully right "
              f"({total['knownLimits']} known limits). By field: {total['byField']}\n")  # fmt: skip
        report[name.replace(" ", "")] = {**total, "results": rows}
        surprises += sum(not row["passed"] and not row["limit"] for row in rows)
    if options.out:
        text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        Path(options.out).write_text(text, encoding="utf-8")
    return 1 if surprises else 0


if __name__ == "__main__":
    sys.exit(main())
