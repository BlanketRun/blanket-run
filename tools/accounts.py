"""The sign-in accounts of a deployed stack, for invite.py, seed.py and prove.py.

This needs your AWS credentials. Passwords and tokens stay in memory: nothing in here prints them,
logs them or writes them to a file.
"""

import contextlib
import getpass

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

ROLES = ("volunteer", "coordinator", "organiser", "donor")


class Accounts:
    def __init__(self, cognito, pool_id, client_id):
        self.cognito, self.pool_id, self.client_id = cognito, pool_id, client_id

    def _call(self, operation, email, **more):
        return getattr(self.cognito, operation)(UserPoolId=self.pool_id, Username=_small(email), **more)

    def state(self, email):
        """None if there is no such account. FORCE_CHANGE_PASSWORD means: invited, but not signed in yet."""
        try:
            return self._call("admin_get_user", email)["UserStatus"]
        except self.cognito.exceptions.UserNotFoundException:
            return None

    def invite(self, email, name):
        """A new account. Cognito emails the person a first password."""
        self._create(email, name, DesiredDeliveryMediums=["EMAIL"])  # without this it would try an SMS

    def invite_again(self, email):
        """The same email with a new first password. Only for someone who has not signed in yet."""
        self._call("admin_create_user", email, MessageAction="RESEND", DesiredDeliveryMediums=["EMAIL"])

    def create_silently(self, email, name):
        """A new account, and nobody gets an email. Give it a password next."""
        self._create(email, name, MessageAction="SUPPRESS")

    def _create(self, email, name, **how):
        about = {"email": _small(email), "email_verified": "true", "name": name}
        # If an answer gets lost, boto3 sends the request again, and by then the account is there.
        with contextlib.suppress(self.cognito.exceptions.UsernameExistsException):
            self._call("admin_create_user", email, UserAttributes=_pairs(about), **how)

    def rename(self, email, name):
        self._call("admin_update_user_attributes", email, UserAttributes=_pairs({"name": name}))

    def add_role(self, email, role):
        """The role is the name of the group. Adding it twice is fine."""
        self._call("admin_add_user_to_group", email, GroupName=f"{role}s")

    def set_password(self, email, password):
        """A password that works at once, without choosing another one at the first sign-in."""
        self._call("admin_set_user_password", email, Password=password, Permanent=True)

    def sign_in(self, email, password):
        """The ID token: what API Gateway wants to see in the header Authorization."""
        answer = self.cognito.admin_initiate_auth(
            UserPoolId=self.pool_id,
            ClientId=self.client_id,
            AuthFlow="ADMIN_USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": _small(email), "PASSWORD": password},
        )
        if "AuthenticationResult" not in answer:
            raise SystemExit(
                f"{email} has not chosen a password yet. Sign in to the web app once, then try again."
            )
        return answer["AuthenticationResult"]["IdToken"]

    def emails(self, start):
        """The emails of all accounts that start like this."""
        pages = self.cognito.get_paginator("list_users").paginate(
            UserPoolId=self.pool_id, Filter=f'email ^= "{start}"'
        )
        users = [user for page in pages for user in page["Users"]]
        return [pair["Value"] for user in users for pair in user["Attributes"] if pair["Name"] == "email"]

    def delete(self, email):
        """Deleting an account that does not exist is fine."""
        with contextlib.suppress(self.cognito.exceptions.UserNotFoundException):
            self._call("admin_delete_user", email)


def demo_headers(who, role):
    """How someone signs in to the local API: they just say who they are. On AWS this opens nothing."""
    return {"X-Demo-User": who, "X-Demo-Role": role}


def _small(email):
    """For this user pool Ravi@ and ravi@ are two people. That is Cognito's default and can never be
    changed on a pool that exists. So an email is always in small letters, here and in the web app."""
    return email.strip().lower()


def _pairs(attributes):
    return [{"Name": key, "Value": value} for key, value in attributes.items()]


def open_stack(name, region=None, session=None):
    """(the address of the API, the Accounts) of a deployed stack. Both come from its outputs."""
    session = session or boto3.Session(region_name=region)
    # Cognito allows 25 to 50 of most of these calls per second. If it says "too many", boto3 waits
    # and tries again.
    patient = Config(retries={"mode": "standard", "max_attempts": 10}, max_pool_connections=20)
    (stack,) = session.client("cloudformation").describe_stacks(StackName=name)["Stacks"]
    outputs = {output["OutputKey"]: output["OutputValue"] for output in stack.get("Outputs", [])}
    if "ToolsClientId" not in outputs:
        raise SystemExit(f"The stack {name} is from before sign-in. Run: sam build, then sam deploy.")
    cognito = session.client("cognito-idp", config=patient)
    return outputs["ApiUrl"], Accounts(cognito, outputs["UserPoolId"], outputs["ToolsClientId"])


def ask_password(email):
    """Typed here, not shown, and not in the history of the shell."""
    return getpass.getpass(f"Password for {email}: ")


@contextlib.contextmanager
def plain_errors():
    """AWS says no: one line that a person can read, instead of a page of code."""
    try:
        yield
    except ClientError as error:
        raise SystemExit(f"AWS says: {error.response['Error']['Message']}") from None
    except BotoCoreError as error:  # no credentials, no Region, no connection
        raise SystemExit(f"Could not ask AWS: {error}") from None
