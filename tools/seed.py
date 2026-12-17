"""Puts a few shelters and bundles on the board, through the API like everyone else.

    python tools/seed.py --api http://localhost:8000
    python tools/seed.py --stack blanket-run --coordinator asha@example.com --organiser omar@example.com

On a deployed stack the needs belong to the coordinator you name, so that person sees the codes. It
asks for the two passwords, and it needs your AWS credentials.

The places are real areas of Delhi with rough positions. The shelters and numbers are made up.
"""

import argparse
from datetime import UTC, datetime, timedelta

import accounts
import httpx

PLACES = {
    "Kashmere Gate": (28.6675, 77.2282),
    "Jama Masjid": (28.6507, 77.2334),
    "Nizamuddin": (28.5890, 77.2510),
    "Sarai Kale Khan": (28.5893, 77.2570),
    "Connaught Place": (28.6315, 77.2167),
    "Lajpat Nagar": (28.5677, 77.2433),
    "Karol Bagh": (28.6519, 77.1909),
    "Dwarka": (28.5810, 77.0590),
}

# Who posts it (on a deployed stack: the one coordinator you name), the shelter, its area, how urgent,
# needed within how many hours, what.
NEEDS = [
    ("Asha", "Night shelter, Kashmere Gate", "Kashmere Gate", "critical", 2, {"blanket": 60, "jacket": 20}),
    ("Asha", "Night shelter, Jama Masjid", "Jama Masjid", "high", 4, {"blanket": 30, "jacket": 30}),
    ("Farida", "Night shelter, Nizamuddin", "Nizamuddin", "high", 5, {"blanket": 40, "sleeping_bag": 10}),
    ("Farida", "Family shelter, Sarai Kale Khan", "Sarai Kale Khan", "medium", 8, {"family_kit": 15}),
]
BUNDLES = [
    ("Connaught Place collection desk", "Connaught Place", {"blanket": 25}),
    ("Connaught Place collection desk", "Connaught Place", {"sleeping_bag": 10}),
    ("Lajpat Nagar community hall", "Lajpat Nagar", {"blanket": 20}),
    ("Lajpat Nagar community hall", "Lajpat Nagar", {"blanket": 10, "jacket": 15}),
    ("Karol Bagh school gate", "Karol Bagh", {"jacket": 20}),
    ("Karol Bagh school gate", "Karol Bagh", {"family_kit": 8}),
    ("Dwarka Sector 10 library", "Dwarka", {"blanket": 30}),
]


def run(api, headers_of=accounts.demo_headers):
    with httpx.Client(base_url=api.rstrip("/"), timeout=30) as http:
        for who, name, area, urgency, hours, items in NEEDS:
            need_by = (datetime.now(UTC) + timedelta(hours=hours)).isoformat()
            body = {
                "shelterName": name,
                **_place(area),
                "items": items,
                "urgency": urgency,
                "needBy": need_by,
            }
            _post(http, "/needs", headers_of(who, "coordinator"), body)
        for name, area, items in BUNDLES:
            body = {"dropPointName": name, **_place(area), "items": items}
            _post(http, "/bundles", headers_of("Omar", "organiser"), body)
    print(f"Added {len(NEEDS)} needs and {len(BUNDLES)} bundles.")


def _place(area):
    lat, lng = PLACES[area]
    return {"lat": lat, "lng": lng}


def _post(http, path, headers, body):
    answer = http.post(path, json=body, headers=headers)
    if answer.status_code == 401:
        raise SystemExit("This API wants real sign-in. Use --stack with the name of the stack, not --api.")
    if answer.status_code != 200:
        raise SystemExit(f"POST {path} said {answer.status_code}: {answer.text}")


def on_stack(name, region, coordinator, organiser):
    with accounts.plain_errors():
        api, stack = accounts.open_stack(name, region)
        tokens = {
            role: stack.sign_in(email, accounts.ask_password(email))
            for role, email in (("coordinator", coordinator), ("organiser", organiser))
        }
    run(api, lambda _, role: {"Authorization": tokens[role]})


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Add a few shelters and bundles. Twice adds them twice.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--api", default="http://localhost:8000", help="the local API (this is the default)")
    where.add_argument("--stack", help="a deployed stack, like blanket-run; needs your AWS credentials")
    parser.add_argument("--region", help="if the stack is not in the Region of your AWS settings")
    parser.add_argument("--coordinator", metavar="EMAIL", help="with --stack: who posts the needs")
    parser.add_argument("--organiser", metavar="EMAIL", help="with --stack: who logs the bundles")
    options = parser.parse_args(arguments)
    if not options.stack:
        return run(options.api)
    if not (options.coordinator and options.organiser):
        parser.error("With --stack, say who posts: --coordinator EMAIL and --organiser EMAIL.")
    on_stack(options.stack, options.region, options.coordinator, options.organiser)


if __name__ == "__main__":
    main()
