"""The local API, the seed and the proof. They are what we trust, so they are tested too."""

import asyncio
import copy
import json
import random
import threading

import httpx
import local_api
import prove
import pytest
import seed
from conftest import APP

pytestmark = pytest.mark.usefixtures("demo")


@pytest.fixture
def serve():
    """Put the app behind a real port, with demo sign-in, like tools/local_api.py does. Returns its
    address."""
    servers = []

    def start(handler=None):
        server = local_api.Server(("127.0.0.1", 0), handler or local_api.make_handler(APP))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_proof_passes_on_the_local_api(serve):
    result = asyncio.run(prove.prove(serve()))
    assert [text for text, ok in prove.judge(result) if not ok] == []
    assert result["sentAgain"] == {}


def test_requests_that_were_throttled_on_the_way_are_sent_again_and_counted(serve):
    """API Gateway says 429 for its own limit, and a plain 500 when Lambda is at its limit.
    Neither has reached our code."""
    dice, refused = random.Random(1), []

    class Throttling(local_api.make_handler(APP)):
        def answer(self):
            if self.command == "POST" and dice.random() < 0.3:
                status = dice.choice((429, 500))
                refused.append(status)
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                message = "Too Many Requests" if status == 429 else "Internal server error"
                return self.reply(status, {}, json.dumps({"message": message}))
            return super().answer()

        do_GET = do_POST = do_PATCH = answer

    result = asyncio.run(prove.prove(serve(Throttling)))
    assert [text for text, ok in prove.judge(result) if not ok] == []
    assert len(refused) > 30 and sum(result["sentAgain"].values()) == len(refused)


GOOD = {
    "door": None,  # only a deployed stack is closed; see test_tools_signed_in.py
    "claims": {
        "answers": {"200": 1, "409 BUNDLE_TAKEN": 99},
        "audit": {"LOGGED": 1, "CLAIMED": 1, "CLAIM_REJECTED": 99},
        "winner": {"who": "ravi", "run": {"runId": "run-1"}},
        "bundle": {"runId": "run-1", "claimedByName": "ravi"},
    },
    "codes": {
        "answers": {"200": 10},
        "firstTime": 1,
        "delivered": {"blanket": 20},
        "deliveryRows": {"bundle": 1, "need": 1},
    },
}


def test_the_judge_says_yes_to_a_perfect_result():
    assert all(ok for _, ok in prove.judge(GOOD))


@pytest.mark.parametrize(
    ("part", "field", "value"),
    [
        ("claims", "answers", {"200": 2, "409 BUNDLE_TAKEN": 98}),
        ("claims", "answers", {"200": 1, "409 BUNDLE_TAKEN": 98, "0 NO_ANSWER": 1}),
        ("claims", "answers", {"409 BUNDLE_TAKEN": 100}),
        ("claims", "audit", {"CLAIMED": 2, "CLAIM_REJECTED": 98}),
        ("claims", "audit", {"CLAIMED": 1, "CLAIM_REJECTED": 100}),
        ("claims", "bundle", {"runId": "run-1", "claimedByName": "meena"}),
        ("claims", "bundle", {"runId": "run-2", "claimedByName": "ravi"}),
        ("claims", "winner", None),
        ("codes", "answers", {"200": 9, "503 BUSY": 1}),
        ("codes", "firstTime", 2),
        ("codes", "firstTime", 0),
        ("codes", "delivered", {"blanket": 40}),
        ("codes", "deliveryRows", {"bundle": 2, "need": 1}),
    ],
)
def test_the_judge_says_no_to_anything_less(part, field, value):
    result = copy.deepcopy(GOOD)
    result[part][field] = value
    assert not all(ok for _, ok in prove.judge(result))


def test_the_seed_fills_the_board(serve, world):
    seed.run(serve())
    assert len(world.board()) == len(seed.NEEDS)
    assert len(world.suggested()) >= 5


def test_a_browser_may_call_the_api_from_another_address(serve):
    """The browser asks first (OPTIONS). The answer comes from the Cors block of the template."""
    answer = httpx.options(serve() + "/claims")
    assert answer.status_code == 200
    allowed = answer.headers["Access-Control-Allow-Headers"].lower()
    assert "x-demo-user" in allowed and "x-demo-role" in allowed and "content-type" in allowed
    assert "PATCH" in answer.headers["Access-Control-Allow-Methods"]


def test_the_sweep_does_what_the_timers_do_on_aws(world, travel):
    on_time, late = world.claimed("ravi", world.need()), None
    travel(minutes=15)
    late = world.claimed("meena", world.need())
    travel(minutes=6)
    local_api.sweep(APP)
    assert world.stored("Runs", on_time)["status"] == "EXPIRED"
    assert world.stored("Bundles", on_time)["status"] == "AVAILABLE"
    assert world.stored("Runs", late)["status"] == "CLAIMED"
