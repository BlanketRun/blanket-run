"""Reads template.yaml, so the local API and the tests use the same tables,
routes and permissions that get deployed."""

from pathlib import Path

import yaml

TEMPLATE = Path(__file__).resolve().parent.parent / "template.yaml"


class _Loader(yaml.SafeLoader):
    """Normal YAML plus CloudFormation's short tags (!Ref, !Sub, !GetAtt, ...)."""


def _short_tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    if suffix == "Ref":
        return {"Ref": value}
    if suffix == "GetAtt" and isinstance(value, str):
        value = value.split(".", 1)
    return {f"Fn::{suffix}": value}


_Loader.add_multi_constructor("!", _short_tag)


def load(path=TEMPLATE):
    return yaml.load(Path(path).read_text(encoding="utf-8"), Loader=_Loader)


def resources(template, kind):
    """{logical id: properties} of every resource of one type."""
    return {
        name: resource.get("Properties", {})
        for name, resource in template["Resources"].items()
        if resource["Type"] == kind
    }


def create_tables(client, template):
    """Create every table of the template. The local table name is its logical id."""
    allowed = ("BillingMode", "AttributeDefinitions", "KeySchema", "GlobalSecondaryIndexes")
    for name, properties in resources(template, "AWS::DynamoDB::Table").items():
        request = {key: properties[key] for key in allowed if key in properties}
        if "StreamSpecification" in properties:
            request["StreamSpecification"] = {"StreamEnabled": True, **properties["StreamSpecification"]}
        client.create_table(TableName=name, **request)


def delete_tables(client, template):
    """Delete the tables of the template, and no others, from a database on this computer."""
    existing = client.list_tables()["TableNames"]
    for name in resources(template, "AWS::DynamoDB::Table"):
        if name in existing:
            client.delete_table(TableName=name)


def environment(template):
    """The functions' settings from Globals. Parameters get their default, and a table or bus gets
    its logical id as its name."""
    parameters = template["Parameters"]
    settings = {}
    for name, value in template["Globals"]["Function"]["Environment"]["Variables"].items():
        if isinstance(value, dict):
            target = value["Ref"]
            value = parameters[target]["Default"] if target in parameters else target
        settings[name] = str(value)
    return settings


def functions(template):
    return resources(template, "AWS::Serverless::Function")


def routes(template):
    """[(method, path, function)] for every route of the API."""
    return [
        (event["Properties"]["Method"].upper(), event["Properties"]["Path"], name)
        for name, properties in functions(template).items()
        for event in properties.get("Events", {}).values()
        if event["Type"] == "Api"
    ]
