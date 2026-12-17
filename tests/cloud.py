"""A deployed stack for the tests: moto plays Cognito, and a small gateway plays API Gateway.

The user pool, its clients and its groups are made from template.yaml. moto is kinder than Cognito in
one way that matters here: it lets any client use any way to sign in. So Cloud checks that itself.
"""

import gzip
import importlib.resources
import json
import threading

import accounts
import boto3
import cfn
from joserfc import jwt
from joserfc.jwk import KeySet
from local_app import LocalApp


class Cloud:
    def __init__(self, template):
        self.cognito = boto3.client("cognito-idp")
        # The proof makes accounts in several threads. Cognito does not mind, moto does.
        lock, real_call = threading.Lock(), self.cognito._make_api_call

        def one_at_a_time(*call):
            with lock:
                return real_call(*call)

        self.cognito._make_api_call = one_at_a_time
        (pool,) = cfn.resources(template, "AWS::Cognito::UserPool").values()
        self.pool_id = self.cognito.create_user_pool(PoolName="test", **pool)["UserPool"]["Id"]
        self.clients, self.flows = {}, {}
        for name, client in cfn.resources(template, "AWS::Cognito::UserPoolClient").items():
            settings = {key: value for key, value in client.items() if key != "UserPoolId"}
            # On AWS a client may read every standard attribute if nothing is said. moto wants a list.
            made = self.cognito.create_user_pool_client(
                UserPoolId=self.pool_id, ClientName=name, ReadAttributes=["email", "name"], **settings
            )["UserPoolClient"]
            self.clients[name] = made["ClientId"]
            self.flows[made["ClientId"]] = client["ExplicitAuthFlows"]
        for group in cfn.resources(template, "AWS::Cognito::UserPoolGroup").values():
            self.cognito.create_group(UserPoolId=self.pool_id, GroupName=group["GroupName"])
        self.cognito.meta.events.register("provide-client-params.cognito-idp.AdminInitiateAuth", self._flow)
        self.accounts = accounts.Accounts(self.cognito, self.pool_id, self.clients["ToolsClient"])
        packed = importlib.resources.files("moto.cognitoidp") / "resources/jwks-public.json.gz"
        self.keys = KeySet.import_key_set(json.loads(gzip.decompress(packed.read_bytes())))

    def _flow(self, params, **_):
        allowed = self.flows[params["ClientId"]]
        assert f"ALLOW_{params['AuthFlow']}" in allowed, f"this client may only {allowed}"

    def people(self):
        """{email: (name, status, groups)} of everyone in the user pool."""
        found = {}
        pages = self.cognito.get_paginator("list_users").paginate(UserPoolId=self.pool_id)
        for user in [user for page in pages for user in page["Users"]]:  # 60 on a page
            about = {pair["Name"]: pair["Value"] for pair in user["Attributes"]}
            groups = self.cognito.admin_list_groups_for_user(
                UserPoolId=self.pool_id, Username=user["Username"]
            )["Groups"]
            found[about["email"]] = (
                about.get("name"),
                user["UserStatus"],
                sorted(g["GroupName"] for g in groups),
            )
        return found

    def claims(self, token):
        """What API Gateway does with the header: None, or the claims as the text a Lambda gets."""
        try:
            claims = jwt.decode(token or "", self.keys).claims
            jwt.JWTClaimsRegistry(exp={"essential": True}).validate(claims)
        except Exception:
            return None
        if claims["token_use"] != "id" or not claims["iss"].endswith(f"/{self.pool_id}"):
            return None
        return {
            key: ",".join(value) if isinstance(value, list) else str(value) for key, value in claims.items()
        }


class DeployedApp(LocalApp):
    """The app behind API Gateway: without a valid ID token nothing gets through to the code."""

    def __init__(self, template, cloud):
        super().__init__(template)
        self.cloud = cloud
        api = cfn.resources(template, "AWS::Serverless::Api")["Api"]
        self.refusal = api["GatewayResponses"]["UNAUTHORIZED"]["ResponseTemplates"]["application/json"]
        self.refused = 0

    def http(self, method, path, headers=None, body=None, query=None, claims=None):
        sent = {name.lower(): value for name, value in (headers or {}).items()}
        claims = self.cloud.claims(sent.get("authorization"))
        if claims is None:
            self.refused += 1
            return 401, {"Content-Type": "application/json"}, self.refusal
        return super().http(method, path, headers, body, query, claims)
