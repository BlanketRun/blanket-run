"""People see names, never an account id or an email, and only where they need them.

That no answer ever holds an id or an email is checked for every request of every test, in
World.send(). Here is who does see a name, and who does not.
"""

import pytest
from world import MIDDLE, values

from blanket import audit, auth, db

STAFF, OTHERS = ("coordinator", "organiser"), ("volunteer", "donor")


def names_in(body):
    return {value for value in values(body) if value.startswith("Name of")}


# ------------------------------------------------------------------- whose name ---


@pytest.mark.parametrize(
    ("claims", "name"),
    [
        ({"name": "Ravi Kumar", "email": "r.kumar@mail.test"}, "Ravi Kumar"),
        ({"email": "r.kumar@mail.test"}, "r.kumar"),
        ({"name": "  ", "email": "r.kumar@mail.test"}, "r.kumar"),
        ({"name": "r.kumar@mail.test", "email": "r.kumar@mail.test"}, "r.kumar"),  # invited like this
        ({"name": " Ravi\n Kumar "}, "Ravi Kumar"),
        ({"name": "रवि"}, "रवि"),
        ({"name": "R" * 200}, "R" * 60),
        ({}, "Someone"),
        ({"name": None, "email": "@"}, "Someone"),
    ],
)
def test_the_name_comes_from_the_token_and_is_never_an_email(claims, name):
    event = {"requestContext": {"authorizer": {"claims": {"sub": "123", **claims}}}}
    assert (auth.identify(event).id, auth.identify(event).name) == ("123", name)


def test_the_rules_compare_ids_so_two_people_may_have_the_same_name(world):
    world.tokens["other-ravi"] = {"name": "Name of ravi"}
    world.tokens["other-asha"] = {"name": "Name of asha"}
    need = world.need(by="asha")
    run = world.claimed("ravi", need)
    assert world.pickup("other-ravi", run).code == "NOT_YOUR_RUN"
    assert world.mine("other-ravi") == []
    assert world.claim("other-ravi", run, need).body["error"]["message"].startswith("Someone else")
    assert world.incoming(need, by="other-asha").code == "NOT_YOUR_NEED"
    assert world.close(need, by="other-asha").code == "NOT_YOUR_NEED"
    assert world.board("other-asha", mine="true") == []


# -------------------------------------------------------------------- who sees it ---


def test_the_people_of_a_run_know_each_other(world):
    """The coordinator reads who is coming, the volunteer whom to ask for the code."""
    run = world.carrying("ravi", world.need(by="asha"))
    (coming,) = world.incoming({"needId": run["needId"]}).body["runs"]
    assert coming["volunteerName"] == "Name of ravi"
    (mine,) = world.mine("ravi")
    assert mine["shelter"]["coordinatorName"] == "Name of asha"


def test_after_a_reroute_the_volunteer_reads_the_name_at_the_new_shelter(world):
    first = world.need(by="asha")
    world.need(at=MIDDLE, by="bela")
    world.carrying("ravi", first)
    world.close(first, by="asha")
    (mine,) = world.mine("ravi")
    assert mine["shelter"]["coordinatorName"] == "Name of bela" and mine["reroutedFrom"]


@pytest.mark.parametrize("role", STAFF)
def test_coordinators_and_organisers_see_who_has_what(world, role):
    need = world.need(by="asha")
    run = world.claimed("ravi", need)
    ask = lambda path: world.send("GET", path, "omar", role).body  # noqa: E731
    assert ask(f"/bundles/{run['bundleId']}")["bundle"]["claimedByName"] == "Name of ravi"
    assert ask("/bundles")["bundles"][0]["claimedByName"] == "Name of ravi"
    assert ask(f"/runs/{run['runId']}")["run"]["volunteerName"] == "Name of ravi"
    assert ask(f"/needs/{need['needId']}")["need"]["coordinatorName"] == "Name of asha"
    assert ask(f"/audit/bundle/{run['bundleId']}")["entries"][1]["by"] == "Name of ravi"


@pytest.mark.parametrize("role", OTHERS)
def test_volunteers_and_donors_see_nobody_else(world, role):
    """Otherwise the limit on the audit trail would be worth nothing: these say who claimed what too."""
    need = world.need(by="asha")
    run = world.carrying("ravi", need)
    for path in ("/needs", f"/needs/{need['needId']}", "/bundles", f"/bundles/{run['bundleId']}",
                 "/runs/active", f"/runs/{run['runId']}"):  # fmt: skip
        answer = world.send("GET", path, "someone else", role)
        assert answer.status == 200 and names_in(answer.body) == set(), path
    assert world.send("GET", f"/audit/bundle/{run['bundleId']}", "someone else", role).code == "WRONG_ROLE"


@pytest.mark.parametrize("role", (*STAFF, *OTHERS))
def test_the_live_board_has_no_names_for_anyone(world, role):
    world.carrying("ravi", world.need(by="asha"))
    for path in ("/needs", "/runs/active"):
        answer = world.send("GET", path, "omar", role)
        assert answer.status == 200 and names_in(answer.body) == set()


def test_a_volunteer_can_look_up_their_own_run_with_names(world):
    run = world.claimed("ravi", world.need())
    answer = world.send("GET", f"/runs/{run['runId']}", "ravi", "volunteer")
    assert names_in(answer.body) == {"Name of ravi", "Name of asha"}


def test_a_bundle_that_is_free_again_has_nobodys_name(world):
    run = world.claimed("ravi", world.need())
    world.release("ravi", run)
    assert not {"claimedBy", "claimedByName"} & set(world.stored("Bundles", run))


# ------------------------------------------------------------------ the audit trail ---


def test_the_trail_shows_names_and_the_table_keeps_the_ids(world, travel):
    need = world.need(by="asha")
    late = world.claimed("ravi", need)
    world.claim("meena", late, need)
    travel(minutes=21)
    world.timer(late)
    ask = lambda path: world.send("GET", path, "omar", "organiser").body["entries"]  # noqa: E731
    trail = [(row["action"], row["by"]) for row in ask(f"/audit/bundle/{late['bundleId']}")]
    assert trail == [
        ("LOGGED", "Name of omar"),
        ("CLAIMED", "Name of ravi"),
        ("CLAIM_REJECTED", "Name of meena"),
        ("CLAIM_EXPIRED", "timer"),
    ]
    assert [row["by"] for row in audit.history("bundle", late["bundleId"])] == [
        "omar",
        "ravi",
        "meena",
        "timer",
    ]
    assert ask(f"/audit/need/{need['needId']}")[0]["by"] == "Name of asha"


# ---------------------------------------------------- a stack from before we had names ---


def test_what_an_older_version_stored_can_still_be_shown(world):
    """After an update, the needs, bundles and runs of the demo are still there, without names."""
    need = world.need(by="asha")
    run = world.carrying("ravi", need)
    for table, item in (("Needs", need), ("Bundles", run), ("Runs", run)):
        old = world.stored(table, item)
        for field in ("coordinatorName", "volunteerName", "claimedByName"):
            old.pop(field, None)
        if table == "Runs":
            del old["shelter"]["coordinatorName"]
        db.client().put_item(TableName=f"{table}Table", Item=db._for_dynamo(old))

    for role in (*STAFF, *OTHERS):
        for path in ("/needs", f"/needs/{need['needId']}", "/bundles", f"/bundles/{run['bundleId']}",
                     "/runs/active", f"/runs/{run['runId']}"):  # fmt: skip
            assert world.send("GET", path, "omar", role).status == 200, (role, path)
    assert world.incoming(need).body["runs"][0].get("volunteerName") is None
    assert world.deliver("ravi", run, world.code(run)).status == 200
