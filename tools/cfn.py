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
