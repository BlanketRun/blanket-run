"""Puts a few shelters and bundles on the board, through the API like everyone else.

    python tools/seed.py --api http://localhost:8000

The places are real areas of Delhi with rough positions. The shelters and numbers are made up.
"""

import argparse

import httpx

NEEDS = [
    ("Asha", "Night shelter, Kashmere Gate", 28.6675, 77.2282, {"blanket": 60, "jacket": 20}, "critical"),
    ("Asha", "Night shelter, Jama Masjid", 28.6507, 77.2334, {"blanket": 30, "jacket": 30}, "high"),
    ("Farida", "Night shelter, Nizamuddin", 28.5890, 77.2510, {"blanket": 40, "sleeping_bag": 10}, "high"),
    (
        "Farida",
        "Family shelter, Sarai Kale Khan",
        28.5893,
        77.2570,
        {"family_kit": 15, "blanket": 25},
        "medium",
    ),
]
BUNDLES = [
    ("Connaught Place collection desk", 28.6315, 77.2167, {"blanket": 25}),
    ("Connaught Place collection desk", 28.6315, 77.2167, {"sleeping_bag": 10}),
    ("Lajpat Nagar community hall", 28.5677, 77.2433, {"blanket": 20}),
    ("Lajpat Nagar community hall", 28.5677, 77.2433, {"blanket": 10, "jacket": 15}),
    ("Karol Bagh school gate", 28.6519, 77.1909, {"jacket": 20}),
    ("Karol Bagh school gate", 28.6519, 77.1909, {"family_kit": 8}),
    ("Dwarka Sector 10 library", 28.5810, 77.0590, {"blanket": 30}),
]


def run(api):
    with httpx.Client(base_url=api.rstrip("/"), timeout=30) as http:
        for who, name, lat, lng, items, urgency in NEEDS:
            body = {"shelterName": name, "lat": lat, "lng": lng, "items": items, "urgency": urgency}
            _post(http, "/needs", who, "coordinator", body)
        for name, lat, lng, items in BUNDLES:
            _post(
                http,
                "/bundles",
                "Omar",
                "organiser",
                {"dropPointName": name, "lat": lat, "lng": lng, "items": items},
            )
    print(f"Added {len(NEEDS)} needs and {len(BUNDLES)} bundles.")


def _post(http, path, who, role, body):
    answer = http.post(path, json=body, headers={"X-Demo-User": who, "X-Demo-Role": role})
    if answer.status_code != 200:
        raise SystemExit(f"POST {path} said {answer.status_code}: {answer.text}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Add a few shelters and bundles. Twice adds them twice.")
    parser.add_argument("--api", default="http://localhost:8000", help="the API to fill")
    run(parser.parse_args().api)
