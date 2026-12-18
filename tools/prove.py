"""The proof: 100 volunteers claim one bundle at the same moment, and one code is sent 10 times.

    python tools/prove.py --api http://localhost:8000
    python tools/prove.py --stack blanket-run --out docs/results/prove-aws.json

With --stack it makes 100 volunteers, a coordinator and an organiser in the stack's user pool, signs
them in, and deletes them at the end, also if something fails half way. No email is sent. It also
checks that nobody gets in without signing in. For all this it needs your AWS credentials.

The rule for a pass is in docs/decisions.md. It was fixed before the first run. The exit code is
0 only if every line says PASS.
"""

import argparse
import asyncio
import base64
import contextlib
import json
import random
import re
import secrets
import signal
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import accounts
import cfn
import httpx

CLAIMS = 100
CONFIRMS = 10
ITEMS = {"blanket": 20}
PLACE = {"lat": 28.6139, "lng": 77.2090}

# example.com belongs to nobody, so a real person can never have one of these addresses.
NOWHERE = "proof.example.com"
# Cognito takes 25 new group members per second. Five at a time stays below that.
AT_A_TIME = 5


# ------------------------------------------------------------------- the people ---


@contextlib.contextmanager
def temporary_people(stack, people):
    """Makes an account for everyone in {name: role} and signs them in. Gives {name: ID token}.
    Afterwards the accounts are gone, whatever happened in between."""

    def enter(name):
        # Random, and only kept here. Holds every kind of character a password policy may ask for.
        email, password = _email(name), f"Aa1!{secrets.token_urlsafe(24)}"
        stack.create_silently(email, name)
        stack.add_role(email, people[name])
        stack.set_password(email, password)
        return name, stack.sign_in(email, password)

    try:
        pool = ThreadPoolExecutor(AT_A_TIME)
        try:
            tokens = dict(pool.map(enter, people))
        finally:  # nobody may still be on the way in while we delete
            with ctrl_c_has_to_wait():
                pool.shutdown(cancel_futures=True)
        yield tokens
    finally:
        # Everyone we may have made, not only those we know we made: an answer can get lost.
        delete_people(stack, [_email(name) for name in people])


def delete_people(stack, emails):
    """Tries all of them, even if some fail, and does not let itself be stopped half way."""

    def is_gone(email):
        try:
            stack.delete(email)
            return True
        except Exception:
            return False

    with ctrl_c_has_to_wait():
        print(f"Deleting {len(emails)} temporary accounts…", flush=True)
        with ThreadPoolExecutor(AT_A_TIME) as pool:
            gone = list(pool.map(is_gone, emails))
        left = [email for email, is_away in zip(emails, gone, strict=True) if not is_away]
        if left:
            print(f"NOTE: {len(left)} temporary accounts are still there. Nobody knows their passwords.")
            print("Delete them with the same --stack and --clean-up.")
    return left


@contextlib.contextmanager
def ctrl_c_has_to_wait():
    """Stopping in the middle of this would leave accounts behind, and nobody would be told."""

    def later(*_):
        print("One moment: the temporary accounts are tidied up first.", flush=True)

    before = signal.signal(signal.SIGINT, later)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def _email(name):
    return f"{name}@{NOWHERE}"


# ----------------------------------------------------------------- the requests ---


class Api:
    """Sends requests, and sends a request again only if it never reached our code.

    Every answer from our code has the header X-Blanket-Run. Without it, the answer came from API
    Gateway itself: 429 means its own limit was hit, and 500 is what it says when Lambda has too
    many copies running (a new AWS account allows only a few). Anything else is never sent again.
    """

    def __init__(self, http, headers_of):
        self.http = http
        self.headers_of = headers_of
        self.resent = Counter()

    async def request(self, method, path, headers, body=None, phase="set-up"):
        """The answer, or None if it got lost on the way back."""
        for attempt in range(40):
            try:
                answer = await self.http.request(method, path, json=body, headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                reason = "no connection"
            except httpx.HTTPError:  # sent, but no answer came: our code may have run, so never again
                return None
            else:
                if is_ours(answer) or answer.status_code not in (429, 500, 503):
                    return answer
                reason = str(answer.status_code)
            self.resent[phase, reason] += 1
            await asyncio.sleep(random.uniform(0.05, min(2.0, 0.1 * 2**attempt)))
        raise SystemExit(f"{method} {path} never reached our code ({reason}). Is this the right address?")

    async def send(self, method, path, who, role, body=None, phase="set-up"):
        answer = await self.request(method, path, self.headers_of(who, role), body, phase)
        if answer is None:
            return 0, {"error": {"code": "NO_ANSWER"}}
        return answer.status_code, _json(answer)

    async def need_ok(self, *request, **more):
        status, body = await self.send(*request, **more)
        if status == 401:
            raise SystemExit(
                "This API wants real sign-in. Use --stack with the name of the stack, not --api."
            )
        if status != 200:
            raise SystemExit(f"{request[0]} {request[1]} said {status}: {body}")
        return body


def is_ours(answer):
    return "x-blanket-run" in answer.headers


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


# -------------------------------------------------------------------- the proof ---


def new_people():
    """(coordinator, organiser, 100 volunteers) with names nobody else has."""
    tag = uuid.uuid4().hex[:6]
    volunteers = [f"proof-{tag}-{number}" for number in range(CLAIMS)]
    return f"proof-{tag}-coordinator", f"proof-{tag}-organiser", volunteers


async def prove(address, people=None, headers_of=accounts.demo_headers, closed=False):
    """`closed` says that nobody should get in without a token, so check that too."""
    asha, omar, volunteers = people or new_people()
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    async with httpx.AsyncClient(base_url=address.rstrip("/"), timeout=60, limits=limits) as http:
        api = Api(http, headers_of)
        try:
            await http.get("/needs")
        except httpx.HTTPError:
            raise SystemExit(f"Nobody answers at {address}. Is the API running there?") from None
        door = await prove_closed(api) if closed else None
        shelter = {"shelterName": f"Proof {asha}", **PLACE, "items": ITEMS}
        need = (await api.need_ok("POST", "/needs", asha, "coordinator", shelter))["need"]
        stock = {"dropPointName": f"Proof {omar}", **PLACE, "items": ITEMS}
        bundle = (await api.need_ok("POST", "/bundles", omar, "organiser", stock))["bundle"]
        need_id, bundle_id = need["needId"], bundle["bundleId"]
        try:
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
    sent_again = {" ".join(key): count for key, count in api.resent.items()}
    return {"door": door, "claims": claims, "codes": codes, "sentAgain": sent_again}


async def prove_closed(api):
    """Every route of the template, asked by someone who is not signed in."""
    routes = [(method, re.sub(r"\{\w+\}", "x", path)) for method, path, _ in cfn.routes(cfn.load())]
    ways_to_try = {
        "no token": {},
        "demo headers": accounts.demo_headers("asha", "coordinator"),
        "home-made token": {"Authorization": home_made_token()},
    }
    refusals, readable = {}, 0
    for way, headers in ways_to_try.items():
        answers = [await api.request(*route, headers, phase="door") for route in routes]
        refusals[way] = dict(Counter(_refusal(answer) for answer in answers))
        if way == "no token":
            readable = sum(map(_can_be_read_by_the_web_app, answers))
    paths = sorted({path for _, path in routes})
    questions = [await api.request("OPTIONS", path, {}, phase="door") for path in paths]
    return {
        "routes": len(routes),
        "refusals": refusals,
        "readable": readable,
        "paths": len(paths),
        "openQuestions": sum(map(_lets_the_browser_call, questions)),
    }


def _refusal(answer):
    if answer is None:
        return "no answer"
    if answer.status_code in (401, 403) and not is_ours(answer):
        return "stopped by API Gateway"
    return f"{answer.status_code} from {'our code' if is_ours(answer) else 'API Gateway'}"


def _can_be_read_by_the_web_app(answer):
    """A browser hides an answer without the CORS header from the page."""
    if answer is None or "access-control-allow-origin" not in answer.headers:
        return False
    return label(answer.status_code, _json(answer)) == "401 SIGN_IN"


def _lets_the_browser_call(answer):
    if answer is None or "access-control-allow-origin" not in answer.headers:
        return False
    allowed = answer.headers.get("access-control-allow-headers", "").lower()
    return answer.status_code == 200 and "authorization" in allowed


def home_made_token():
    """Looks like an ID token of a coordinator, but Cognito has not signed it."""

    def part(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    claims = {
        "sub": "nobody",
        "name": "Nobody",
        "cognito:groups": ["coordinators", "organisers", "volunteers"],
        "token_use": "id",
        "exp": int(time.time()) + 3600,
    }
    head = {"alg": "RS256", "kid": "home-made"}
    parts = (json.dumps(head).encode(), json.dumps(claims).encode(), secrets.token_bytes(256))
    return ".".join(part(piece) for piece in parts)


async def prove_one_winner(api, omar, volunteers, need_id, bundle_id):
    def claim(number, bundle, phase):
        body = {"bundleId": bundle, "needId": need_id}
        return api.send("POST", "/claims", volunteers[number], "volunteer", body, phase)

    # First a round for a bundle that does not exist. It changes nothing, but it opens 100
    # connections and wakes up the Lambdas, so that the real round really arrives together.
    answers, _ = await at_once(*(claim(n, "bundle-that-does-not-exist", "warm-up") for n in range(CLAIMS)))
    warm = Counter(label(*answer) for answer in answers)
    if set(warm) != {"404 BUNDLE_NOT_FOUND"}:  # for example, someone's token has no role
        raise SystemExit(f"Not all volunteers are ready, so nothing was proven: {dict(warm)}")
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
        *(_judge_door(result["door"]) if result["door"] else []),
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


def _judge_door(door):
    routes, paths = door["routes"], door["paths"]
    return [
        *(
            (
                f"{way}: all {routes} routes refuse it, before our code",
                what == {"stopped by API Gateway": routes},
            )
            for way, what in door["refusals"].items()
        ),
        (f"a browser can read the refusal: {routes} x 401 SIGN_IN", door["readable"] == routes),
        (f"a browser may ask first without a token: {paths} paths", door["openQuestions"] == paths),
    ]


# ------------------------------------------------------------- the command line ---


def on_stack(name, region):
    with accounts.plain_errors():
        address, stack = accounts.open_stack(name, region)
        asha, omar, volunteers = people = new_people()
        roles = {asha: "coordinator", omar: "organiser"} | dict.fromkeys(volunteers, "volunteer")
        print(f"Making {len(roles)} temporary accounts and signing them in…", flush=True)
        with temporary_people(stack, roles) as tokens:
            print("Everybody is signed in. Now the proof…", flush=True)
            return asyncio.run(
                prove(address, people, lambda who, role: {"Authorization": tokens[who]}, closed=True)
            )


def clean_up(name, region):
    """For a run that was killed before it could delete its accounts."""
    with accounts.plain_errors():
        _, stack = accounts.open_stack(name, region)
        found = [email for email in stack.emails("proof-") if email.endswith(f"@{NOWHERE}")]
        left = delete_people(stack, found) if found else []
    print(f"Deleted {len(found) - len(left)} temporary accounts.")


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Prove that one bundle has one winner and counts once.")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--api", help="the local API, like http://localhost:8000")
    where.add_argument("--stack", help="a deployed stack, like blanket-run; needs your AWS credentials")
    parser.add_argument("--region", help="if the stack is not in the Region of your AWS settings")
    parser.add_argument("--out", help="also write the result to this JSON file")
    parser.add_argument(
        "--clean-up",
        action="store_true",
        help="with --stack: only delete accounts that an old run left behind",
    )
    options = parser.parse_args(arguments)
    if options.clean_up:
        if not options.stack:
            parser.error("--clean-up needs --stack")
        return clean_up(options.stack, options.region)

    result = on_stack(options.stack, options.region) if options.stack else asyncio.run(prove(options.api))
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
        deployed = f"deployed on AWS, {CLAIMS} signed-in volunteers"
        local = "local (simulated DynamoDB, one request at a time), demo sign-in"
        report = {
            "passed": passed,
            "target": deployed if options.stack else local,
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "rule": {text: ok for text, ok in lines},
            "door": result["door"],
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
