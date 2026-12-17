"""Puts a few shelters and bundles on the board, through the API like everyone else.

    python tools/seed.py --api http://localhost:8000

The places are real areas of Delhi with rough positions. The shelters and numbers are made up.
"""

import argparse
from datetime import UTC, datetime, timedelta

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

# Who posts it, the shelter, its area, how urgent, needed within how many hours, what.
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


def run(api):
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
            _post(http, "/needs", who, "coordinator", body)
        for name, area, items in BUNDLES:
            body = {"dropPointName": name, **_place(area), "items": items}
            _post(http, "/bundles", "Omar", "organiser", body)
    print(f"Added {len(NEEDS)} needs and {len(BUNDLES)} bundles.")


def _place(area):
    lat, lng = PLACES[area]
    return {"lat": lat, "lng": lng}


def _post(http, path, who, role, body):
    answer = http.post(path, json=body, headers={"X-Demo-User": who, "X-Demo-Role": role})
    if answer.status_code != 200:
        raise SystemExit(f"POST {path} said {answer.status_code}: {answer.text}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Add a few shelters and bundles. Twice adds them twice.")
    parser.add_argument("--api", default="http://localhost:8000", help="the API to fill")
    run(parser.parse_args().api)
