"""The proof: 100 volunteers claim one bundle at the same moment, and one code is sent 10 times.

    python tools/prove.py --api http://localhost:8000
    python tools/prove.py --api https://abc123.execute-api.<region>.amazonaws.com/v1

The rule for a pass is in docs/decisions.md. It was fixed before the first run. The exit code is
0 only if every line says PASS.
"""

import argparse
import asyncio
import json
import random
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

CLAIMS = 100
CONFIRMS = 10
ITEMS = {"blanket": 20}
PLACE = {"lat": 28.6139, "lng": 77.2090}


class Api:
    """Sends requests, and sends a request again only if it never reached our code.

    Every answer from our code has the header X-Blanket-Run. Without it, the answer came from API
    Gateway itself: 429 means its own limit was hit, and 500 is what it says when Lambda has too
    many copies running (a new AWS account allows only a few). Anything else is never sent again.
    """

    def __init__(self, http):
        self.http = http
        self.resent = Counter()

    async def send(self, method, path, who, role, body=None, phase="set-up"):
        headers = {"X-Demo-User": who, "X-Demo-Role": role}
        for attempt in range(40):
            try:
                answer = await self.http.request(method, path, json=body, headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                reason = "no connection"
            except httpx.HTTPError:  # sent, but no answer came: our code may have run, so never again
                return 0, {"error": {"code": "NO_ANSWER"}}
            else:
                ours = "x-blanket-run" in answer.headers
                if ours or answer.status_code not in (429, 500, 503):
                    return answer.status_code, _json(answer)
                reason = str(answer.status_code)
            self.resent[phase, reason] += 1
            await asyncio.sleep(random.uniform(0.05, min(2.0, 0.1 * 2**attempt)))
        raise SystemExit(f"{method} {path} never reached our code ({reason}). Is this the right address?")

    async def need_ok(self, *request, **more):
        status, body = await self.send(*request, **more)
        if status == 401:
            raise SystemExit("The API wants real sign-in. The proof needs a stack with AuthMode=demo.")
        if status != 200:
            raise SystemExit(f"{request[0]} {request[1]} said {status}: {body}")
        return body


def _json(answer):
    try:
        return answer.json()
    except ValueError:
        return {"error": {"code": f"NOT_JSON_{answer.status_code}"}}


def label(status, body):
    return "200" if status == 200 else f"{status} {body.get('error', {}).get('code', '?')}"


async def at_once(*requests):
    """Start all of them together; return their answers and how long that took."""
    started = time.perf_counter()
    answers = await asyncio.gather(*requests)
    return answers, round((time.perf_counter() - started) * 1000)


async def prove(address):
    tag = uuid.uuid4().hex[:6]
    asha, omar = f"proof-coordinator-{tag}", f"proof-organiser-{tag}"
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    async with httpx.AsyncClient(base_url=address.rstrip("/"), timeout=60, limits=limits) as http:
        api = Api(http)
        try:
            await http.get("/needs")
        except httpx.HTTPError:
            raise SystemExit(f"Nobody answers at {address}. Is the API running there?") from None
        need = (
            await api.need_ok(
                "POST",
                "/needs",
                asha,
                "coordinator",
                {"shelterName": f"Proof {tag}", **PLACE, "items": ITEMS},
            )
        )["need"]
        bundle = (
            await api.need_ok(
                "POST",
                "/bundles",
                omar,
                "organiser",
                {"dropPointName": f"Proof {tag}", **PLACE, "items": ITEMS},
            )
        )["bundle"]
        need_id, bundle_id = need["needId"], bundle["bundleId"]
        try:
            volunteers = [f"proof-{tag}-{number}" for number in range(CLAIMS)]
            claims = await prove_one_winner(api, omar, volunteers, need_id, bundle_id)
            codes = None
            if claims["answers"].get("200") == 1:  # with two winners there is nothing left to prove
                codes = await prove_counted_once(api, asha, claims["winner"], need_id, bundle_id)
        finally:  # do not leave a made-up shelter on the board; "already full" is fine too
            status, body = await api.send(
                "PATCH", f"/needs/{need_id}", asha, "coordinator", {"status": "CLOSED"}
            )
            if label(status, body) not in ("200", "409 NEED_NOT_OPEN"):
                print(f"Note: could not close the made-up shelter {need_id}: {label(status, body)}")
    return {"claims": claims, "codes": codes, "sentAgain": {" ".join(k): n for k, n in api.resent.items()}}


async def prove_one_winner(api, omar, volunteers, need_id, bundle_id):
    def claim(number, bundle, phase):
        body = {"bundleId": bundle, "needId": need_id}
        return api.send("POST", "/claims", volunteers[number], "volunteer", body, phase)

    # First a round for a bundle that does not exist. It changes nothing, but it opens 100
    # connections and wakes up the Lambdas, so that the real round really arrives together.
    await at_once(*(claim(n, "bundle-that-does-not-exist", "warm-up") for n in range(CLAIMS)))
    await asyncio.sleep(1)
    answers, took = await at_once(*(claim(n, bundle_id, "claims") for n in range(CLAIMS)))

    # No answer shows the id of a person, so we remember who sent the request that won.
    winners = [
        {"who": who, "run": body["run"]}
        for who, (status, body) in zip(volunteers, answers, strict=True)
        if status == 200
    ]
    trail = await api.need_ok("GET", f"/audit/bundle/{bundle_id}", omar, "organiser")
    stored = await api.need_ok("GET", f"/bundles/{bundle_id}", omar, "organiser")
    return {
        "answers": dict(Counter(label(*answer) for answer in answers)),
        "audit": dict(Counter(row["action"] for row in trail["entries"])),
        "winner": winners[0] if winners else None,
        "bundle": stored["bundle"],
        "milliseconds": took,
    }


async def prove_counted_once(api, asha, winner, need_id, bundle_id):
    ravi, run = winner["who"], winner["run"]
    path = f"/runs/{run['runId']}"
    incoming = await api.need_ok("GET", f"/needs/{need_id}/incoming", asha, "coordinator")
    code = {"otp": next(r["otp"] for r in incoming["runs"] if r["runId"] == run["runId"])}

    def confirm(phase):
        return api.send("POST", f"{path}/deliver", ravi, "volunteer", code, phase)

    # Before pickup every code is refused without being counted: a harmless way to wake up the Lambdas.
    await at_once(*(confirm("warm-up") for _ in range(CONFIRMS)))
    await api.need_ok("POST", f"{path}/pickup", ravi, "volunteer")
    answers, took = await at_once(*(confirm("codes") for _ in range(CONFIRMS)))

    need = (await api.need_ok("GET", f"/needs/{need_id}", asha, "coordinator"))["need"]
    trails = {
        kind: await api.need_ok("GET", f"/audit/{kind}/{item}", asha, "coordinator")
        for kind, item in (("bundle", bundle_id), ("need", need_id))
    }
    return {
        "answers": dict(Counter(label(*answer) for answer in answers)),
        "firstTime": sum(body.get("alreadyConfirmed") is False for _, body in answers),
        "delivered": need["delivered"],
        "deliveryRows": {
            kind: sum(row["action"] == "DELIVERED" for row in trail["entries"])
            for kind, trail in trails.items()
        },
        "milliseconds": took,
    }


def judge(result):
    """The rule from docs/decisions.md, line by line: [(what must be true, is it)]."""
    claims, codes = result["claims"], result["codes"] or {}
    winner, bundle, rows = claims["winner"], claims["bundle"], claims["audit"]
    return [
        (f"{CLAIMS} claims at once: exactly 1 x 200", claims["answers"].get("200") == 1),
        (
            f"{CLAIMS} claims at once: exactly {CLAIMS - 1} x 409 BUNDLE_TAKEN, and nothing else",
            claims["answers"] == {"200": 1, "409 BUNDLE_TAKEN": CLAIMS - 1},
        ),
        ("audit trail: exactly 1 CLAIMED", rows.get("CLAIMED") == 1),
        (f"audit trail: exactly {CLAIMS - 1} CLAIM_REJECTED", rows.get("CLAIM_REJECTED") == CLAIMS - 1),
        (
            "the bundle is held by the volunteer who got the 200",
            bool(winner)
            and bundle.get("runId") == winner["run"]["runId"]
            and bundle.get("claimedByName") == winner["who"],
        ),
        (f"one code {CONFIRMS} times at once: {CONFIRMS} x 200", codes.get("answers") == {"200": CONFIRMS}),
        ("exactly 1 of them did the delivery, the rest were told it was done", codes.get("firstTime") == 1),
        (f"the shelter's count went up once, by {ITEMS}", codes.get("delivered") == ITEMS),
        ("audit trails: exactly 1 delivery each", codes.get("deliveryRows") == {"bundle": 1, "need": 1}),
    ]


def main():
    parser = argparse.ArgumentParser(description="Prove that one bundle has one winner and counts once.")
    parser.add_argument("--api", required=True, help="address of the API, with the stage: .../v1")
    parser.add_argument("--out", help="also write the result to this JSON file")
    options = parser.parse_args()

    result = asyncio.run(prove(options.api))
    lines = judge(result)
    passed = all(ok for _, ok in lines)

    for text, ok in lines:
        print("PASS" if ok else "FAIL", " ", text)
    print()
    print("answers to the claims:", result["claims"]["answers"], f"in {result['claims']['milliseconds']} ms")
    if result["codes"]:
        print(
            "answers to the codes: ", result["codes"]["answers"], f"in {result['codes']['milliseconds']} ms"
        )
    print("throttled before they reached our code, and sent again:", result["sentAgain"] or 0)
    print()
    print("PROOF PASSED" if passed else "PROOF FAILED")

    if options.out:
        local = urlsplit(options.api).hostname in ("localhost", "127.0.0.1")
        report = {
            "passed": passed,
            "target": "local (simulated DynamoDB, one request at a time)" if local else "deployed on AWS",
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "rule": {text: ok for text, ok in lines},
            "claims": {key: result["claims"][key] for key in ("answers", "audit", "milliseconds")},
            "codes": result["codes"],
            "sentAgain": result["sentAgain"],
        }
        path = Path(options.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
