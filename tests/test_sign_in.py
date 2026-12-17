"""Sign-in on AWS. Nobody gets in without a token that API Gateway has checked.

There are two walls. API Gateway has an authorizer on every route (the template), and the code
believes only the claims that come from it (auth.py). Both are tested on their own here.
"""

import json
import re

import boto3
import cfn
import pytest
from conftest import APP, TEMPLATE
from samtranslator.parser.parser import Parser
from samtranslator.translator.translator import Translator
from world import claims_of

ROUTES = sorted(f"{method} {path}" for method, path, _ in cfn.routes(TEMPLATE))
DEMO_HEADERS = [{"X-Demo-User": "ravi", "X-Demo-Role": role} for role in ("volunteer", "organiser")]


def ask(route, headers=None, claims=None):
    method, path = route.split(" ")
    body = None if method == "GET" else "{}"
    status, _, answer = APP.http(method, re.sub(r"\{\w+\}", "x", path), headers, body, claims=claims)
    return status, json.loads(answer).get("error", {}).get("code")


# ----------------------------------------------------------- the wall in the code ---


@pytest.mark.parametrize("route", ROUTES)
def test_without_a_token_every_route_is_closed(route):
    assert ask(route) == (401, "SIGN_IN")


@pytest.mark.parametrize("route", ROUTES)
def test_the_demo_headers_open_nothing(route):
    assert [ask(route, headers) for headers in DEMO_HEADERS] == [(401, "SIGN_IN")] * 2


def test_the_demo_headers_do_not_change_who_is_asking():
    """A signed-in volunteer who adds them is still only a volunteer."""
    headers = {"X-Demo-User": "asha", "X-Demo-Role": "coordinator"}
    assert ask("POST /needs", headers, claims_of("ravi", "volunteer")) == (403, "WRONG_ROLE")


def test_on_aws_no_setting_can_switch_demo_sign_in_on(monkeypatch):
    """An update keeps a stack's old settings, and one of them used to be AuthMode=demo."""
    monkeypatch.setenv("AUTH_MODE", "demo")
    assert ask("GET /needs", DEMO_HEADERS[0]) == (200, None)  # on a laptop
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "blanket-run-NeedsFunction")  # set by AWS itself
    assert ask("GET /needs", DEMO_HEADERS[0]) == (401, "SIGN_IN")
    assert ask("GET /needs", claims=claims_of("ravi", "volunteer")) == (200, None)


def test_a_missing_setting_is_closed_not_open(monkeypatch):
    monkeypatch.delenv("AUTH_MODE")
    assert ask("GET /needs", DEMO_HEADERS[0]) == (401, "SIGN_IN")


@pytest.mark.parametrize(
    ("groups", "answer"),
    [
        ("volunteers", (200, None)),
        ("donors,volunteers", (200, None)),
        ("[donors volunteers]", (200, None)),
        ("coordinators", (403, "WRONG_ROLE")),
        ("volunteer", (403, "WRONG_ROLE")),  # not one of our groups
        (None, (403, "WRONG_ROLE")),
    ],
)
def test_the_groups_in_the_token_decide_the_role(groups, answer):
    claims = {"sub": "123"} | ({"cognito:groups": groups} if groups else {})
    assert ask("GET /runs/mine", claims=claims) == answer


# -------------------------------------------------------- the wall in the template ---


@pytest.fixture(scope="module")
def deployed():
    """The API as AWS builds it: SAM's own translator turns template.yaml into an API definition."""
    template = cfn.load()
    template["Globals"]["Function"]["CodeUri"] = "s3://bucket/key"  # "sam deploy" uploads and fills this in
    session = boto3.Session(region_name="us-east-1")
    result = Translator({}, Parser(), boto_session=session).translate(template, {})
    return result["Resources"]["Api"]["Properties"]["Body"]


def test_every_route_needs_the_authorizer_but_not_the_browsers_first_question(deployed):
    needs = {
        f"{method.upper()} {path}": [name for rule in what.get("security", []) for name in rule]
        for path, methods in deployed["paths"].items()
        for method, what in methods.items()
    }
    questions = {route: names for route, names in needs.items() if route.startswith("OPTIONS ")}
    assert needs == dict.fromkeys(ROUTES, ["SignedIn"]) | questions
    assert {path.split(" ")[1] for path in questions} == {route.split(" ")[1] for route in ROUTES}
    assert not any(questions.values())


def test_the_authorizer_asks_our_user_pool_and_wants_an_id_token(deployed):
    authorizer = deployed["components"]["securitySchemes"]["SignedIn"]
    assert (authorizer["in"], authorizer["name"]) == ("header", "Authorization")
    assert authorizer["x-amazon-apigateway-authtype"] == "cognito_user_pools"
    details = authorizer["x-amazon-apigateway-authorizer"]
    assert details["providerARNs"] == [{"Fn::GetAtt": ["UserPool", "Arn"]}]
    # A route with scopes would want an access token instead, and that one holds no name.
    assert "AuthorizationScopes" not in json.dumps(TEMPLATE["Resources"]["Api"])


def test_a_no_from_the_gateway_can_be_read_in_a_browser(deployed):
    answers = deployed["x-amazon-apigateway-gateway-responses"]
    assert {"UNAUTHORIZED", "DEFAULT_4XX", "DEFAULT_5XX"} <= set(answers)
    for name, answer in answers.items():
        origin = answer["responseParameters"]["gatewayresponse.header.Access-Control-Allow-Origin"]
        assert origin == {"Fn::Sub": "'${AllowedOrigin}'"}, name
        text = answer["responseTemplates"]["application/json"]
        text = text.replace("$context.error.messageString", '"why"')  # API Gateway adds the quotes
        assert set(json.loads(text)["error"]) == {"code", "message"}, name


def test_the_deployed_stack_knows_no_demo_sign_in(deployed):
    assert "AuthMode" not in TEMPLATE["Parameters"]
    assert cfn.environment(TEMPLATE)["AUTH_MODE"] == "cognito"
    assert "x-demo" not in json.dumps(deployed).lower()


def test_the_user_pool_is_the_one_of_the_first_deploy():
    """Cognito cannot change these on a pool that exists. CloudFormation would have to make a new
    pool, and every account would be gone."""
    (pool,) = cfn.resources(TEMPLATE, "AWS::Cognito::UserPool").items()
    assert pool[0] == "UserPool" and pool[1]["UsernameAttributes"] == ["email"]
    assert not {"AliasAttributes", "Schema", "UsernameConfiguration"} & set(pool[1])
