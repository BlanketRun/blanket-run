"""Which bundle should go to which shelter. Only arithmetic here: no database, no clock.

score = urgency x items covered / (km + 1), halved when the need is stale.
"""

from math import asin, cos, radians, sin, sqrt

ITEM_TYPES = ("blanket", "jacket", "sleeping_bag", "family_kit")

# Each step doubles. So one step of urgency is worth about half the distance, and a stale
# need (halved) counts like a need one step less urgent.
URGENCY = {"low": 1, "medium": 2, "high": 4, "critical": 8}

STALE_AFTER = 3 * 60 * 60  # seconds since the coordinator last confirmed the need


def on_the_way(need, ignore=()):
    """Items in runs heading to this need, by type."""
    total = {}
    for run_id, items in need["incoming"].items():
        if run_id not in ignore:
            for kind, count in items.items():
                total[kind] = total.get(kind, 0) + count
    return total


def not_arrived(need):
    """What the shelter asked for and has not received. Runs on the way do not count."""
    return {kind: max(0, asked - need["delivered"].get(kind, 0)) for kind, asked in need["items"].items()}


def missing(need, ignore=()):
    """What has not arrived and nobody is bringing."""
    coming = on_the_way(need, ignore)
    return {kind: max(0, left - coming.get(kind, 0)) for kind, left in not_arrived(need).items()}


def surplus(need, ignore=()):
    """Per item type: what is on the way beyond what the shelter still asks for.

    A type it no longer asks for is not in not_arrived(), so all of it is surplus. `ignore` leaves
    out runs whose claim ran out: they bring nothing, so counting them would inflate the surplus.
    """
    wanted = not_arrived(need)
    coming = on_the_way(need, ignore)
    return {kind: max(0, count - wanted.get(kind, 0)) for kind, count in coming.items()}


def all_surplus(items, room):
    """True if every type in `items` fits inside that type's room: none of it is needed any more.

    Per type, never in total: 20 blankets do not fit in room for 20 jackets.
    """
    return all(count <= room.get(kind, 0) for kind, count in items.items())


def covers(items, wanted):
    """The part of `items` that is wanted, by type."""
    useful = {kind: min(count, wanted.get(kind, 0)) for kind, count in items.items()}
    return {kind: count for kind, count in useful.items() if count > 0}


def is_full(need):
    return not any(not_arrived(need).values())


def km_between(a, b):
    """Straight-line distance between two places with lat and lng."""
    lat1, lng1, lat2, lng2 = (radians(x) for x in (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def rate(items, place, need, wanted, stale, start=None):
    """The score of taking `items` from `place` to one need, with its parts.
    None if the need wants none of them."""
    useful = covers(items, wanted)
    if not useful:
        return None
    to_pickup = km_between(start, place) if start else 0
    km = to_pickup + km_between(place, need)
    points, count = URGENCY[need["urgency"]], sum(useful.values())
    return {
        "total": points * count / (km + 1) * (0.5 if stale else 1),
        "urgency": need["urgency"],
        "urgencyPoints": points,
        "itemsCovered": count,
        "covers": useful,
        "km": km,
        "kmToPickup": to_pickup,
        "stale": stale,
    }


def suggest(bundles, needs, is_stale, start=None, ignore_runs=(), limit=10):
    """Pair bundles with needs, best score first.

    Greedy: take the best pair, count its items as covered, then look again. So two bundles
    are not both sent to a shelter that needs only one.
    """
    wanted = {need["needId"]: missing(need, ignore_runs) for need in needs}
    free = {bundle["bundleId"]: bundle for bundle in bundles}
    chosen = []
    while len(chosen) < limit:
        best = None
        for bundle in free.values():
            for need in needs:
                score = rate(bundle["items"], bundle, need, wanted[need["needId"]], is_stale(need), start)
                if score and (best is None or _rank(score, need, bundle) < _rank(*best)):
                    best = (score, need, bundle)
        if best is None:
            break
        score, need, bundle = best
        chosen.append(best)
        del free[bundle["bundleId"]]
        left = wanted[need["needId"]]
        for kind, count in score["covers"].items():
            left[kind] -= count
    return chosen


def _rank(score, need, bundle):
    """Highest score first; if equal, the need that is due first; then a fixed order."""
    return (-score["total"], need["needBy"], need["needId"], bundle["bundleId"])
