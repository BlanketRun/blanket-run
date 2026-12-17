"""The two paths that only run on AWS: the event bus and the timer. moto plays both services."""

import json
import re

import boto3
import cfn
import pytest
from conftest import TEMPLATE

from blanket import clock, events, timers


@pytest.fixture
def bus(monkeypatch):
    """With a bus configured, the event is sent and nothing is rerouted in this process."""
    sent = []

    class Bus:
        failed = 0

        def put_events(self, Entries):
            sent.extend(Entries)
            return {
                "FailedEntryCount": self.failed,
                "Entries": [{"ErrorCode": "InternalFailure"}] * self.failed,
            }

    fake = Bus()
    monkeypatch.setenv("EVENT_BUS_NAME", "my-bus")
    monkeypatch.setattr(events, "_bus_client", lambda: fake)
    fake.sent = sent
    return fake


def test_the_event_matches_the_rule_that_starts_the_reroute(world, bus):
    need = world.need()
    run = world.carrying("ravi", need)
    world.close(need)

    (entry,) = bus.sent
    rule = cfn.functions(TEMPLATE)["RerouteFunction"]["Events"]["NeedChanged"]["Properties"]["Pattern"]
    assert entry["Source"] in rule["source"] and entry["DetailType"] in rule["detail-type"]
    assert entry["EventBusName"] == "my-bus"
    assert world.stored("Runs", run)["status"] == "IN_TRANSIT"  # the other Lambda has not run yet

    detail = json.loads(entry["Detail"])
    assert detail == {"needId": need["needId"], "status": "CLOSED"}
    world.app.call("RerouteFunction", {"detail": detail})
    assert world.stored("Runs", run)["status"] == "RETURNING"


def test_filling_a_need_sends_one_event_and_a_normal_delivery_none(world, bus):
    need = world.need({"blanket": 30})
    first, second = world.carrying("ravi", need), world.carrying("meena", need)
    world.deliver("ravi", first, world.code(first))
    assert bus.sent == []
    world.deliver("meena", second, world.code(second))
    assert [json.loads(entry["Detail"])["status"] for entry in bus.sent] == ["FILLED"]


@pytest.mark.logs_errors
def test_if_the_bus_does_not_take_the_event_the_volunteer_still_gets_an_answer(world, bus):
    """put_events can fail without raising. The next look at /runs/mine sends the event again."""
    need = world.need({"blanket": 20})
    first, second = world.carrying("ravi", need), world.carrying("meena", need)
    bus.failed = 1
    assert world.deliver("ravi", first, world.code(first)).status == 200
    bus.failed = 0
    bus.sent.clear()
    world.mine("meena")
    assert [json.loads(entry["Detail"])["needId"] for entry in bus.sent] == [need["needId"]]
    assert world.stored("Runs", second)["needId"] == need["needId"]


@pytest.fixture
def scheduler(monkeypatch):
    monkeypatch.setenv("EXPIRE_FUNCTION_ARN", "arn:aws:lambda:us-east-1:123456789012:function:expire")
    monkeypatch.setenv("SCHEDULER_ROLE_ARN", "arn:aws:iam::123456789012:role/timer")
    monkeypatch.setenv("SCHEDULE_GROUP", "claims")
    client = boto3.client("scheduler")
    client.create_schedule_group(Name="claims")
    monkeypatch.setattr(timers, "_scheduler", lambda: client)
    return client


@pytest.mark.moto_only
def test_a_claim_sets_one_timer_that_fires_after_the_expiry_and_then_disappears(world, scheduler):
    run = world.claimed("ravi", world.need())
    timer = scheduler.get_schedule(GroupName="claims", Name=f"expire-{run['runId']}")

    fires = re.fullmatch(r"at\((\d{4}-\d\d-\d\dT\d\d:\d\d:00)\)", timer["ScheduleExpression"])[1]
    late = clock.parse(fires) - run["claimExpiresAt"]
    assert 0 < late <= 60  # never early: an early timer would find nothing to do
    assert timer["ScheduleExpressionTimezone"] == "UTC"
    assert timer["ActionAfterCompletion"] == "DELETE"
    assert timer["FlexibleTimeWindow"] == {"Mode": "OFF"}
    assert json.loads(timer["Target"]["Input"]) == {"runId": run["runId"]}
    assert timer["Target"]["Arn"].endswith(":expire") and timer["Target"]["RoleArn"].endswith("/timer")


@pytest.mark.moto_only
@pytest.mark.logs_errors
def test_without_a_timer_the_claim_still_stands_and_still_expires(world, scheduler, travel):
    scheduler.delete_schedule_group(Name="claims")
    need, bundle = world.need(), world.bundle()
    assert world.claim("ravi", bundle, need).status == 200
    travel(minutes=21)
    assert world.claim("meena", bundle, need).status == 200


def test_the_claims_lambda_gets_the_settings_its_timer_needs():
    settings = cfn.functions(TEMPLATE)["ClaimsFunction"]["Environment"]["Variables"]
    assert set(settings) == {"EXPIRE_FUNCTION_ARN", "SCHEDULER_ROLE_ARN", "SCHEDULE_GROUP"}
    globally = TEMPLATE["Globals"]["Function"]["Environment"]["Variables"]
    assert {"EVENT_BUS_NAME", "AUTH_MODE", "CLAIM_TTL_SECONDS", "ALLOWED_ORIGIN"} <= set(globally)


def test_the_gateway_lets_100_claims_through_at_once():
    api = cfn.resources(TEMPLATE, "AWS::Serverless::Api")["Api"]
    assert all(setting["ThrottlingBurstLimit"] >= 200 for setting in api["MethodSettings"])
