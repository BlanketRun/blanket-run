"""The tables in template.yaml are the ones the rules are written for."""

import re

import cfn
import pytest

from blanket import db

TEMPLATE = cfn.load()

KEYS = {
    "NeedsTable": (["needId"], {"byStatus": ["status", "needBy"]}),
    "BundlesTable": (["bundleId"], {"byStatus": ["status", "createdAt"]}),
    "RunsTable": (
        ["runId"],
        {"byVolunteer": ["volunteerId", "createdAt"], "byStatus": ["status", "createdAt"]},
    ),
    "DeliveriesTable": (["deliveryId"], {}),
    "AuditTable": (["pk", "sk"], {}),
}


def key_names(schema):
    return [key["AttributeName"] for key in schema]


def test_the_five_tables_have_the_right_keys():
    client = db.client()  # conftest.py has just created the tables from the template
    assert sorted(client.list_tables()["TableNames"]) == sorted(KEYS)
    for name, (key, indexes) in KEYS.items():
        table = client.describe_table(TableName=name)["Table"]
        assert key_names(table["KeySchema"]) == key
        found = {i["IndexName"]: key_names(i["KeySchema"]) for i in table.get("GlobalSecondaryIndexes", [])}
        assert found == indexes
        assert table["BillingModeSummary"]["BillingMode"] == "PAY_PER_REQUEST"


def test_only_deliveries_has_a_stream():
    tables = cfn.resources(TEMPLATE, "AWS::DynamoDB::Table")
    assert [name for name, p in tables.items() if "StreamSpecification" in p] == ["DeliveriesTable"]


@pytest.mark.parametrize("group", ["coordinators", "organisers", "volunteers", "donors"])
def test_sign_in_groups_are_ready(group):
    groups = cfn.resources(TEMPLATE, "AWS::Cognito::UserPoolGroup")
    assert group in [p["GroupName"] for p in groups.values()]


def test_no_region_is_written_down():
    text = cfn.TEMPLATE.read_text(encoding="utf-8")
    assert not re.search(r"\b(us|eu|ap|sa|ca|me|af|il|mx)-[a-z]+-\d\b", text)
