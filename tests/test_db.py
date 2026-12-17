"""The database layer: what is tried again, what is an answer, and what is a fault."""

import dynamo_lint
import pytest
from botocore.exceptions import ClientError
from faults import refuse

from blanket import db
from blanket.errors import Busy

KEY = {"needId": "need-1"}


def new_need(**fields):
    db.write(db.put_new("Needs", {**KEY, "status": "OPEN", "needBy": "x", **fields}, "needId"))


def close(status="OPEN"):
    return db.update("Needs", KEY, "SET #status = :new", "#status = :old", {":new": "CLOSED", ":old": status})


def test_a_single_write_that_meets_a_transaction_is_tried_again():
    new_need()
    seen = refuse("UpdateItem", "TransactionConflictException", times=2)
    db.write(close())
    assert seen["calls"] == 3
    assert db.get("Needs", **KEY)["status"] == "CLOSED"


def test_it_gives_up_after_a_few_tries_and_says_busy():
    new_need()
    refuse("UpdateItem", "TransactionConflictException", times=99)
    with pytest.raises(Busy):
        db.write(close())


def test_a_false_condition_is_the_answer_and_is_never_tried_again():
    new_need(status="FILLED", items={"blanket": 3}, lat=28.5)
    seen = refuse("UpdateItem", "unused", times=0)
    with pytest.raises(db.Refused) as refused:
        db.write(close())
    assert seen["calls"] == 1
    assert refused.value.item == {
        **KEY,
        "status": "FILLED",
        "needBy": "x",
        "items": {"blanket": 3},
        "lat": 28.5,
    }


def test_changing_an_item_that_does_not_exist_creates_nothing():
    with pytest.raises(db.Refused):
        db.write(db.update("Needs", KEY, "SET #status = :new", None, {":new": "OPEN"}))
    assert db.get("Needs", **KEY) is None


def test_creating_an_item_twice_does_not_overwrite_it():
    new_need()
    with pytest.raises(db.Refused):
        new_need(status="CLOSED")
    assert db.get("Needs", **KEY)["status"] == "OPEN"


@pytest.mark.parametrize("reason", ["ConditionalCheckFailed", "TransactionConflict"])
def test_a_cancelled_transaction_is_a_refusal(reason):
    new_need()
    reasons = [{"Code": "None"}, {"Code": reason, "Message": "x"}]
    refuse("TransactWriteItems", "TransactionCanceledException", CancellationReasons=reasons)
    with pytest.raises(db.Refused):
        db.transact(close())


@pytest.mark.parametrize("reason", ["ThrottlingError", "ValidationError", "ItemCollectionSizeLimitExceeded"])
def test_any_other_reason_is_a_fault_and_is_raised(reason):
    new_need()
    reasons = [{"Code": "ConditionalCheckFailed"}, {"Code": reason, "Message": "x"}]
    refuse("TransactWriteItems", "TransactionCanceledException", CancellationReasons=reasons)
    with pytest.raises(ClientError):
        db.transact(close())


def test_a_settled_read_waits_for_the_transaction_to_finish():
    new_need()
    reasons = [{"Code": "TransactionConflict", "Message": "x"}]
    seen = refuse("TransactGetItems", "TransactionCanceledException", times=2, CancellationReasons=reasons)
    assert db.get_settled("Needs", **KEY)["status"] == "OPEN"
    assert seen["calls"] == 3


def test_numbers_come_back_as_they_went_in():
    new_need(lat=28.613912, items={"blanket": 20})
    need = db.get("Needs", **KEY)
    assert need["lat"] == 28.613912 and isinstance(need["lat"], float)
    assert need["items"]["blanket"] == 20 and isinstance(need["items"]["blanket"], int)


def test_many_items_are_read_in_groups_of_100():
    for number in range(130):
        new_need() if number == 0 else db.write(db.put_new("Needs", {"needId": f"n{number}"}, "needId"))
    ids = ["need-1", *(f"n{number}" for number in range(1, 130)), "missing", "n1"]
    assert len(db.get_many("Needs", "needId", ids)) == 130
    assert db.get_many("Needs", "needId", []) == []


@pytest.mark.parametrize(
    ("operation", "request_", "problem"),
    [
        (
            "UpdateItem",
            {"UpdateExpression": "SET status = :s", "ExpressionAttributeValues": {":s": 1}},
            "without #",
        ),
        (
            "UpdateItem",
            {"ConditionExpression": "#a = :s", "ExpressionAttributeNames": {"#a": "a"}},
            "not given",
        ),
        ("Query", {"IndexName": "byStatus", "ConsistentRead": True}, "consistently"),
        (
            "UpdateItem",
            {
                "UpdateExpression": "SET #a = :s REMOVE #a.#b",
                "ExpressionAttributeNames": {"#a": "a", "#b": "b"},
                "ExpressionAttributeValues": {":s": 1},
            },
            "overlapping",
        ),
    ],
)
def test_the_lint_itself_catches_mistakes(operation, request_, problem):
    assert problem in " ".join(dynamo_lint.problems_in(operation, request_))
