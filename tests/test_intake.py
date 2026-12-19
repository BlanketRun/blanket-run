"""Reading a need from a message: the rules, the evaluation set, and the route that serves them."""

import re
from pathlib import Path

import eval_intake
import pytest
from intake_cases import CASES, HELD_OUT

from blanket import intake

WEB_PLACES = Path(__file__).parent.parent / "web" / "src" / "places.js"


@pytest.mark.parametrize("cases", [CASES, HELD_OUT], ids=["built with", "held out"])
def test_every_message_is_read_right_or_is_a_known_limit(cases):
    rows = eval_intake.judge(cases)
    assert [row for row in rows if not row["passed"] and not row["limit"]] == []


def test_a_known_limit_that_starts_to_pass_is_noticed():
    """Then take `limit` off the case, so it is guarded from now on."""
    rows = eval_intake.judge([case for case in CASES if case[1].get("limit")])
    assert [row["message"] for row in rows if row["passed"]] == []


def test_the_areas_are_the_ones_the_web_app_offers():
    pattern = r'\{ name: "([^"]+)", lat: ([\d.]+), lng: ([\d.]+) \}'
    found = re.findall(pattern, WEB_PLACES.read_text(encoding="utf-8"))
    in_web = [(name, float(lat), float(lng)) for name, lat, lng in found]
    assert in_web == [(name, lat, lng) for name, lat, lng, _ in intake.AREAS]


def test_nothing_is_made_up():
    result = intake.draft("please help, it is very cold here")
    assert result["draft"]["items"] == {}
    assert set(result["missing"]) == {"items", "area", "shelterName", "needBy"}


def test_an_item_we_do_not_carry_is_said_and_not_swapped_for_another():
    result = intake.draft("Karol Bagh 15 gloves aur 10 kambal")
    assert result["draft"]["items"] == {"blanket": 10}
    assert result["notUnderstood"] == ["15 gloves"]


def test_a_close_word_is_used_but_marked_for_a_look():
    result = intake.draft("AIIMS 20 sweaters")
    assert result["draft"]["items"] == {"jacket": 20}
    assert "items" in result["check"]


def test_a_shelter_named_before_keeps_its_name():
    before = [{"shelterName": "Gurudwara shelter, Kashmere Gate"}]
    result = intake.draft("Kashmere gate 40 kambal", before)
    assert result["draft"]["shelterName"] == "Gurudwara shelter, Kashmere Gate"
    assert "shelterName" not in result["check"]


# ----------------------------------------------------------------- the route ---


def test_a_coordinator_gets_a_draft_and_nothing_is_stored(world):
    body = {"message": "Nizamuddin 30 kambal turant"}
    answer = world.send("POST", "/needs/draft", "asha", "coordinator", body)
    assert answer.status == 200, answer
    assert answer.body["draft"]["items"] == {"blanket": 30}
    assert answer.body["draft"]["area"]["name"] == "Nizamuddin"
    assert answer.body["draft"]["urgency"] == "critical"
    assert world.everything()["Needs"] == []


def test_the_draft_uses_the_name_the_coordinator_gave_the_shelter_before(world):
    world.need(name="Gurudwara shelter, Kashmere Gate")
    answer = world.send("POST", "/needs/draft", "asha", "coordinator", {"message": "kashmiri gate 10 jacket"})
    assert answer.body["draft"]["shelterName"] == "Gurudwara shelter, Kashmere Gate"


def test_another_coordinators_shelter_names_are_not_used(world):
    world.need(name="Gurudwara shelter, Kashmere Gate", by="meena")
    answer = world.send("POST", "/needs/draft", "asha", "coordinator", {"message": "kashmiri gate 10 jacket"})
    assert answer.body["draft"]["shelterName"] == "Night shelter, Kashmere Gate"


@pytest.mark.parametrize("who, role", [("ravi", "volunteer"), ("omar", "organiser"), ("dev", "donor")])
def test_only_a_coordinator_may_ask(world, who, role):
    answer = world.send("POST", "/needs/draft", who, role, {"message": "Nizamuddin 30 kambal"})
    assert (answer.status, answer.code) == (403, "WRONG_ROLE")


@pytest.mark.parametrize("body", [{}, {"message": "   "}, {"message": 5}, {"message": "k" * 501}])
def test_an_empty_or_huge_message_is_refused(world, body):
    answer = world.send("POST", "/needs/draft", "asha", "coordinator", body)
    assert (answer.status, answer.code) == (400, "BAD_INPUT")
