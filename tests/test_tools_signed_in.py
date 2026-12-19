"""The seed and the proof against a deployed, signed-in API. moto signs real tokens, and a stand-in for
API Gateway (cloud.py) checks them before it lets a request through to our code."""

import _thread
import contextlib
import copy
import json
import signal
import threading
from collections import Counter
from time import sleep as really_sleep  # conftest.py switches time.sleep off
from types import SimpleNamespace

import accounts
import httpx
import local_api
import prove
import pytest
import seed
from cloud import DeployedApp
from conftest import TEMPLATE
from test_tools import GOOD

pytestmark = pytest.mark.moto_only


@pytest.fixture
def stack(cloud, monkeypatch):
    """A deployed stack behind a real port. The tools find it by its name."""
    app = DeployedApp(TEMPLATE, cloud)
    server = local_api.Server(("127.0.0.1", 0), local_api.make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(accounts, "open_stack", lambda name, region: (address, cloud.accounts))
    yield SimpleNamespace(address=address, app=app)
    server.shutdown()
    server.server_close()


@pytest.fixture
def residents(cloud):
    """People who live here. The proof must leave them alone, whatever their address looks like."""
    for email in ("asha@example.org", "proof-reader@example.org"):
        cloud.accounts.create_silently(email, "A real person")
    yield set(cloud.people())
    assert {"asha@example.org", "proof-reader@example.org"} <= set(cloud.people())


def prove_it(*more):
    with pytest.raises(SystemExit) as stop:
        prove.main(["--stack", "blanket-run", *more])
    return stop.value.code


# ------------------------------------------------------------------------ the proof ---


def test_the_proof_passes_with_100_signed_in_volunteers_and_leaves_nobody_behind(
    stack, cloud, residents, capsys, tmp_path
):
    secrets = []
    cloud.cognito.meta.events.register(
        "provide-client-params.cognito-idp.AdminSetUserPassword",
        lambda params, **_: secrets.append(params["Password"]),
    )
    cloud.cognito.meta.events.register(
        "after-call.cognito-idp.AdminInitiateAuth",
        lambda parsed, **_: secrets.extend(parsed["AuthenticationResult"].values()),
    )
    before = httpx.get(stack.address + "/needs").status_code
    report = tmp_path / "result.json"
    assert (before, prove_it("--out", str(report))) == (401, 0)

    shown = capsys.readouterr().out
    assert "PROOF PASSED" in shown and "FAIL" not in shown
    assert "home-made token: all 20 routes refuse it, before our code" in shown
    assert set(cloud.people()) == residents
    result = json.loads(report.read_text())
    assert result["passed"] and result["target"] == "deployed on AWS, 100 signed-in volunteers"
    assert len(set(map(str, secrets))) > 300  # 102 passwords, and the tokens of 102 people
    assert not [
        secret for secret in secrets if str(secret) in shown + report.read_text() and len(str(secret)) > 8
    ]


def test_the_100_volunteers_are_100_different_people(stack, cloud, world):
    created = []
    cloud.cognito.meta.events.register(
        "provide-client-params.cognito-idp.AdminCreateUser", lambda params, **_: created.append(dict(params))
    )
    assert prove_it() == 0
    # Not one email: Cognito sends only a few per day, and those are for real invitations.
    assert [sent["MessageAction"] for sent in created] == ["SUPPRESS"] * 102
    rows = [row for row in world.everything()["Audit"] if row["action"] in ("CLAIMED", "CLAIM_REJECTED")]
    of_the_bundle = [row for row in rows if row["pk"].startswith("BUNDLE#bundle-")]
    real_round = [row for row in of_the_bundle if "does-not-exist" not in row["pk"]]
    assert len({row["by"] for row in real_round}) == len({row["byName"] for row in real_round}) == 100


class Boom(Exception):
    pass


def fail_at(cloud, operation, number, error):
    """The nth call of this kind goes wrong."""
    calls = Counter()

    def hook(**_):
        calls[operation] += 1
        if calls[operation] == number:
            raise error

    cloud.cognito.meta.events.register(f"before-call.cognito-idp.{operation}", hook)
    return calls


@pytest.mark.parametrize(
    ("operation", "number"),
    [
        ("AdminCreateUser", 57),
        ("AdminAddUserToGroup", 1),
        ("AdminSetUserPassword", 30),
        ("AdminInitiateAuth", 102),
    ],
)
def test_if_making_the_accounts_fails_half_way_they_are_all_deleted(
    stack, cloud, residents, operation, number
):
    calls = fail_at(cloud, operation, number, Boom())
    with pytest.raises(Boom):
        prove.main(["--stack", "blanket-run"])
    assert calls[operation] >= number
    assert set(cloud.people()) == residents


@pytest.mark.parametrize("error", [Boom, KeyboardInterrupt, SystemExit])
def test_if_the_proof_itself_breaks_the_accounts_are_deleted(stack, cloud, residents, monkeypatch, error):
    """Also when someone presses Ctrl+C."""
    seen = []

    async def broken(*_):
        seen.append(len(cloud.people()))
        raise error

    monkeypatch.setattr(prove, "prove_one_winner", broken)
    with pytest.raises(error):
        prove.main(["--stack", "blanket-run"])
    assert seen == [102 + len(residents)] and set(cloud.people()) == residents


@pytest.fixture
def ctrl_c():
    """Pressing Ctrl+C from inside a test: the signal goes to the main thread at once, as from a keyboard.
    A test run that was started in the background has Ctrl+C switched off, so it is switched on here."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    main = threading.main_thread().ident
    # Windows has no pthread_kill. There the press is only noticed when the main thread wakes up.
    yield (
        (lambda: signal.pthread_kill(main, signal.SIGINT))
        if hasattr(signal, "pthread_kill")
        else _thread.interrupt_main
    )
    signal.signal(signal.SIGINT, before)


def test_ctrl_c_while_the_accounts_are_being_deleted_has_to_wait(stack, cloud, residents, ctrl_c, capsys):
    """The clean-up at the end is a few quiet seconds, and that is when people get impatient."""
    deleted = Counter()

    def impatient(**_):
        deleted["accounts"] += 1
        if deleted["accounts"] in (3, 40):
            ctrl_c()

    cloud.cognito.meta.events.register("before-call.cognito-idp.AdminDeleteUser", impatient)
    assert prove_it() == 0
    assert deleted["accounts"] == 102 and set(cloud.people()) == residents
    shown = capsys.readouterr().out
    assert shown.count("One moment") == 2 and "PROOF PASSED" in shown


def test_ctrl_c_twice_while_the_accounts_are_being_made_leaves_none(
    stack, cloud, residents, ctrl_c, monkeypatch
):
    """The first one stops the run. The second one comes while an account is still on its way to
    Cognito. If we began to delete at once, it would arrive after its own deletion, and stay."""
    make, delete = cloud.accounts.create_silently, cloud.accounts.delete
    on_the_way, arrived, deleted_too_early = [], [], threading.Event()

    def slow_network(email, name):
        if email.split("-")[2].startswith("30@"):
            on_the_way.append(email)
            ctrl_c()  # the run stops, and waits for what is on its way
            really_sleep(0.3)
            ctrl_c()  # impatient
            deleted_too_early.wait(timeout=1)
        make(email, name)
        arrived.append(email)

    def watched_delete(email):
        too_early = email in on_the_way and email not in arrived
        delete(email)
        if too_early:
            deleted_too_early.set()

    monkeypatch.setattr(cloud.accounts, "create_silently", slow_network)
    monkeypatch.setattr(cloud.accounts, "delete", watched_delete)
    with pytest.raises(KeyboardInterrupt):
        prove.main(["--stack", "blanket-run"])
    assert on_the_way and not deleted_too_early.is_set()
    assert set(cloud.people()) == residents


def test_ctrl_c_works_again_after_the_tidying_up(ctrl_c, capsys):
    for ending in (None, Boom()):
        with pytest.raises(Boom) if ending else contextlib.nullcontext(), prove.ctrl_c_has_to_wait():
            ctrl_c()
            if ending:
                raise ending
        assert "One moment" in capsys.readouterr().out
        with pytest.raises(KeyboardInterrupt):
            ctrl_c()
            really_sleep(1)


def test_an_account_that_cannot_be_deleted_does_not_save_the_others(stack, cloud, residents, capsys):
    fail_at(cloud, "AdminDeleteUser", 5, Boom())
    assert prove_it() == 0
    left = set(cloud.people()) - residents
    assert len(left) == 1 and "1 temporary accounts are still there" in capsys.readouterr().out
    prove.main(["--stack", "blanket-run", "--clean-up"])
    assert set(cloud.people()) == residents and "Deleted 1 temporary accounts." in capsys.readouterr().out


def test_what_a_killed_run_left_behind_can_be_cleaned_up(stack, cloud, residents, capsys):
    """More than the 60 accounts that Cognito lists at a time."""
    for number in range(75):
        cloud.accounts.create_silently(f"proof-old-{number}@{prove.NOWHERE}", "Proof")
    prove.main(["--stack", "blanket-run", "--clean-up"])
    assert set(cloud.people()) == residents and "Deleted 75 temporary accounts." in capsys.readouterr().out


def test_a_volunteer_without_the_role_stops_the_proof_before_it_says_anything(stack, cloud, monkeypatch):
    real = cloud.accounts.add_role
    monkeypatch.setattr(
        cloud.accounts, "add_role", lambda email, role: None if "-42@" in email else real(email, role)
    )
    with pytest.raises(SystemExit, match="nothing was proven.*403 WRONG_ROLE"):
        prove.main(["--stack", "blanket-run"])
    assert cloud.people() == {}


def test_one_open_route_fails_the_proof_even_if_our_code_refuses(stack, monkeypatch, capsys):
    """The authorizer is missing on one route. Our code still says 401, but that is only the second wall."""
    real = DeployedApp.http

    def one_hole(app, method, path, headers=None, body=None, query=None, claims=None):
        if path == "/runs/active" and app.cloud.claims((headers or {}).get("authorization")) is None:
            return super(DeployedApp, app).http(method, path, headers, body, query)
        return real(app, method, path, headers, body, query, claims)

    monkeypatch.setattr(DeployedApp, "http", one_hole)
    assert prove_it() == 1
    shown = capsys.readouterr().out
    assert "FAIL   no token: all 20 routes" in shown and "PROOF FAILED" in shown


DOOR = {
    "routes": 20,
    "refusals": dict.fromkeys(("no token", "demo headers"), {"stopped by API Gateway": 20}),
    "readable": 20,
    "paths": 17,
    "openQuestions": 17,
}


def test_the_judge_says_yes_to_a_closed_door():
    assert all(ok for _, ok in prove.judge(GOOD | {"door": DOOR}))


@pytest.mark.parametrize(
    "wrong",
    [
        {"refusals": {"no token": {"stopped by API Gateway": 18, "200 from our code": 1}}},
        {"refusals": {"no token": {"stopped by API Gateway": 18, "401 from our code": 1}}},
        {"refusals": {"no token": {"stopped by API Gateway": 18}}},
        {"readable": 18},
        {"openQuestions": 15},
    ],
)
def test_the_judge_says_no_to_a_door_that_is_ajar(wrong):
    assert not all(ok for _, ok in prove.judge(copy.deepcopy(GOOD) | {"door": DOOR | wrong}))


# ------------------------------------------------------------------------- the seed ---


@pytest.fixture
def demo_people(cloud, monkeypatch):
    for email, name, role in (
        ("asha@example.com", "Asha", "coordinator"),
        ("omar@example.com", "Omar", "organiser"),
    ):
        cloud.accounts.create_silently(email, name)
        cloud.accounts.set_password(email, f"{name}-has-a-password-1")
        cloud.accounts.add_role(email, role)
    monkeypatch.setattr(accounts, "ask_password", lambda email: f"{email[:4].title()}-has-a-password-1")


def test_the_seeded_needs_belong_to_the_coordinator_who_was_named(stack, cloud, demo_people):
    seed.main(["--stack", "x", "--coordinator", "Asha@example.com", "--organiser", "omar@example.com"])
    token = cloud.accounts.sign_in("asha@example.com", "Asha-has-a-password-1")
    ask = lambda path: httpx.get(stack.address + path, headers={"Authorization": token}).json()  # noqa: E731
    mine = ask("/needs?mine=true")["needs"]
    assert len(mine) == len(seed.NEEDS)
    assert {ask(f"/needs/{need['needId']}")["need"]["coordinatorName"] for need in mine} == {"Asha"}
    assert len(ask("/bundles")["bundles"]) == len(seed.BUNDLES)


def test_the_seed_needs_the_right_roles_and_names(stack, demo_people, capsys):
    with pytest.raises(SystemExit, match="Only a coordinator can do that"):
        seed.main(["--stack", "x", "--coordinator", "omar@example.com", "--organiser", "asha@example.com"])
    with pytest.raises(SystemExit):
        seed.main(["--stack", "x", "--coordinator", "asha@example.com"])
    assert "say who posts" in capsys.readouterr().err


@pytest.mark.parametrize("tool", [seed.main, prove.main])
def test_the_old_way_says_what_to_do_instead(stack, tool):
    with pytest.raises(SystemExit, match="wants real sign-in. Use --stack"):
        tool(["--api", stack.address])
