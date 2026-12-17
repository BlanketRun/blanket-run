"""The API as a whole: routes, sign-in, the shape of answers, and what must never be in one."""

import json

import cfn
import pytest
from conftest import APP, TEMPLATE
from world import MIDDLE

# The API as it was agreed. Written out by hand, so a route cannot disappear by accident.
AGREED = {
    "GET /needs", "POST /needs", "GET /needs/{needId}", "PATCH /needs/{needId}",
    "GET /needs/{needId}/incoming",
    "GET /bundles", "POST /bundles", "GET /bundles/{bundleId}",
    "GET /runs/suggested", "GET /runs/mine", "GET /runs/active", "GET /runs/{runId}",
    "POST /claims",
    "POST /runs/{runId}/pickup", "POST /runs/{runId}/deliver", "POST /runs/{runId}/release",
    "POST /runs/{runId}/return", "POST /runs/{runId}/otp",
    "GET /audit/{kind}/{id}",
}  # fmt: skip


def test_the_template_has_exactly_the_agreed_routes():
    assert {f"{method} {path}" for method, path, _ in cfn.routes(TEMPLATE)} == AGREED


@pytest.mark.parametrize("function", sorted({function for _, _, function in cfn.routes(TEMPLATE)}))
def test_every_route_in_the_template_has_a_handler_and_the_other_way_round(function):
    in_template = {f"{method} {path}" for method, path, name in cfn.routes(TEMPLATE) if name == function}
    assert set(APP.handlers[function].routes) == in_template


def test_a_fixed_path_wins_over_a_parameter(world):
    assert world.send("GET", "/runs/mine", "ravi", "volunteer").body == {"runs": []}
    assert world.send("GET", "/runs/active", "ravi", "volunteer").body == {"runs": []}


# -------------------------------------------------------------------- sign-in ---


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Demo-User": "ravi"},
        {"X-Demo-Role": "volunteer"},
        {"X-Demo-User": " ", "X-Demo-Role": "volunteer"},
        {"X-Demo-User": "ravi", "X-Demo-Role": "admin"},
        {"X-Demo-User": "x" * 61, "X-Demo-Role": "volunteer"},
        {"X-Demo-User": "a%0Ab", "X-Demo-Role": "volunteer"},
    ],
)
def test_without_a_name_and_a_role_nobody_gets_in(headers):
    status, _, body = APP.http("GET", "/needs", headers)
    assert (status, json.loads(body)["error"]["code"]) == (401, "SIGN_IN")


def test_header_names_may_be_in_any_case_and_names_in_any_language(world):
    """A browser on HTTP/2 sends header names in small letters."""
    need, bundle = world.need(), world.bundle()
    headers = {"x-demo-user": "%E0%A4%B0%E0%A4%B5%E0%A4%BF", "x-demo-role": "volunteer"}
    body = json.dumps({"needId": need["needId"], "bundleId": bundle["bundleId"]})
    status, _, answer = APP.http("POST", "/claims", headers, body)
    assert status == 200 and json.loads(answer)["run"]["volunteerId"] == "रवि"


@pytest.mark.parametrize(
    ("method", "path", "role"),
    [
        ("POST", "/needs", "volunteer"),
        ("PATCH", "/needs/x", "organiser"),
        ("GET", "/needs/x/incoming", "volunteer"),
        ("POST", "/bundles", "coordinator"),
        ("POST", "/claims", "coordinator"),
        ("GET", "/runs/suggested", "donor"),
        ("POST", "/runs/x/deliver", "coordinator"),
        ("POST", "/runs/x/otp", "volunteer"),
    ],
)
def test_the_wrong_role_is_refused(world, method, path, role):
    answer = world.send(method, path, "someone", role, {})
    assert (answer.status, answer.code) == (403, "WRONG_ROLE")


class TestWithCognito:
    """AuthMode=cognito: only what API Gateway has checked counts."""

    @pytest.fixture(autouse=True)
    def cognito(self, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "cognito")

    def ask(self, claims=None, headers=None):
        event = {
            "httpMethod": "GET",
            "resource": "/runs/mine",
            "headers": headers or {},
            "requestContext": {},
        }
        if claims is not None:
            event["requestContext"]["authorizer"] = {"claims": claims}
        return APP.call("RunsFunction", event)["statusCode"]

    def test_the_demo_headers_mean_nothing(self):
        assert self.ask(headers={"X-Demo-User": "ravi", "X-Demo-Role": "volunteer"}) == 401

    def test_the_checked_claims_decide(self):
        assert self.ask({"sub": "123", "cognito:groups": "volunteers"}) == 200
        assert self.ask({"sub": "123", "cognito:groups": "donors,volunteers"}) == 200
        assert self.ask({"sub": "123", "cognito:groups": "[donors volunteers]"}) == 200
        assert self.ask({"sub": "123", "cognito:groups": "coordinators"}) == 403
        assert self.ask({"sub": "123"}) == 403
        assert self.ask({}) == 401

    def test_a_missing_setting_is_closed_not_open(self, monkeypatch):
        monkeypatch.delenv("AUTH_MODE")
        assert self.ask(headers={"X-Demo-User": "ravi", "X-Demo-Role": "volunteer"}) == 401


# ------------------------------------------------------------- shape of answers ---


@pytest.mark.parametrize("body", ["{", "[1]", '"text"', "NaN", '{"shelterName": NaN}'])
def test_a_body_that_is_not_an_object_is_refused_politely(body):
    headers = {"X-Demo-User": "asha", "X-Demo-Role": "coordinator"}
    status, _, answer = APP.http("POST", "/needs", headers, body)
    error = json.loads(answer)["error"]
    assert status == 400 and set(error) == {"code", "message"} and error["code"] == "BAD_INPUT"


def test_every_answer_can_be_read_by_a_browser_and_is_marked_as_ours(world):
    good, refused = world.send("GET", "/needs", "a", "donor"), world.send("GET", "/needs/x", "a", "donor")
    assert (good.status, refused.status, refused.code) == (200, 404, "NEED_NOT_FOUND")
    for answer in (good, refused):
        assert answer.headers["Access-Control-Allow-Origin"] == "*"
        assert answer.headers["X-Blanket-Run"] == "1"
        assert answer.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("path", "query"),
    [
        ("/needs", {"status": "x"}),
        ("/bundles", {"status": "x"}),
        ("/runs/suggested", {"lat": "1"}),
        ("/runs/suggested", {"lat": "x", "lng": "1"}),
        ("/runs/suggested", {"lat": "nan", "lng": "1"}),
    ],
)
def test_bad_questions_are_refused(world, path, query):
    assert world.send("GET", path, "ravi", "volunteer", query=query).code == "BAD_INPUT"


def test_the_trail_can_be_read_through_the_api(world):
    need = world.need()
    run = world.carrying("ravi", need)
    trail = world.send("GET", f"/audit/bundle/{run['bundleId']}", "x", "donor").body["entries"]
    assert [row["action"] for row in trail] == ["LOGGED", "CLAIMED", "PICKED_UP"]
    assert trail[1]["by"] == "ravi" and trail[1]["at"] <= trail[2]["at"]
    assert (
        world.send("GET", f"/audit/need/{need['needId']}", "x", "donor").body["entries"][0]["action"]
        == "POSTED"
    )
    assert world.send("GET", "/audit/run/1", "x", "donor").code == "BAD_INPUT"


def test_lists_can_be_filtered(world):
    mine, other = world.need(by="asha"), world.need(by="bela")
    world.close(mine)
    assert [n["needId"] for n in world.board()] == [other["needId"]]
    assert [n["needId"] for n in world.board("asha", status="all", mine="true")] == [mine["needId"]]
    bundle = world.bundle()
    for status, expected in (("AVAILABLE", [bundle["bundleId"]]), ("DELIVERED", [])):
        found = world.send("GET", "/bundles", "omar", "organiser", query={"status": status}).body["bundles"]
        assert [b["bundleId"] for b in found] == expected


# ----------------------------------------------------------- the code stays secret ---


def values(body):
    """Every key and every text value anywhere in an answer."""
    if isinstance(body, dict):
        for key, value in body.items():
            yield key
            yield from values(value)
    elif isinstance(body, list):
        for value in body:
            yield from values(value)
    elif isinstance(body, str):
        yield body


def test_no_answer_to_a_volunteer_ever_holds_the_code(world):
    """A whole evening, with every request a volunteer can make. The code is in none of the answers."""
    first, second = world.need({"blanket": 40}, name="First"), world.need(at=MIDDLE, name="Second")
    bundle = world.bundle()
    answers = [world.claim("ravi", bundle, first)]
    run = answers[0].body["run"]
    codes = {world.code(run)}
    path = f"/runs/{run['runId']}"

    def look():
        for get in ("/runs/mine", "/runs/active", "/runs/suggested", path, "/needs", "/bundles",
                    f"/needs/{first['needId']}", f"/needs/{second['needId']}",
                    f"/bundles/{bundle['bundleId']}",
                    f"/audit/bundle/{bundle['bundleId']}", f"/audit/need/{second['needId']}",
                    f"/needs/{first['needId']}/incoming"):  # fmt: skip
            answers.append(world.send("GET", get, "ravi", "volunteer"))

    answers.append(world.claim("meena", bundle, first))
    look()
    answers.append(world.pickup("ravi", run))
    answers.append(world.deliver("ravi", run, f"{(int(world.code(run)) + 1) % 10_000:04d}"))
    look()
    world.new_code("asha", run)
    codes.add(world.code(run))
    world.close(first)  # the run moves to the second shelter, with a new code
    codes.add(world.code(run))
    look()
    final = world.code(run)
    answers.append(world.deliver("ravi", run, final))
    answers.append(world.deliver("ravi", run, final))
    look()

    assert len(codes) == 3 and len(answers) == 54
    for answer in answers:
        seen = set(values(answer.body))
        assert not seen & codes and not {"otp", "otpAttempts"} & seen, answer


def test_the_live_board_shows_runs_but_not_who_does_them(world):
    world.carrying("ravi", world.need())
    (run,) = world.send("GET", "/runs/active", "x", "donor").body["runs"]
    assert run["status"] == "IN_TRANSIT" and run["shelter"]["name"] == "Shelter"
    assert "ravi" not in set(values(run))


def test_the_countdown_comes_from_the_server(world, travel):
    run = world.claimed("ravi", world.need())
    assert 1195 <= run["secondsLeft"] <= 1200
    travel(minutes=5)
    assert 895 <= world.mine("ravi")[0]["secondsLeft"] <= 900
    travel(minutes=16)
    late = world.mine("ravi")[0]
    assert (late["secondsLeft"], late["expired"]) == (0, True)
    assert world.send("GET", "/runs/active", "x", "donor").body["runs"] == []
