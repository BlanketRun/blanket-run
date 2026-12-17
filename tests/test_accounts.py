"""Making accounts and signing in without a browser: tools/accounts.py and tools/invite.py."""

import json
from types import SimpleNamespace

import accounts
import boto3
import cfn
import invite
import pytest
from botocore.exceptions import NoCredentialsError
from botocore.stub import Stubber
from conftest import TEMPLATE
from faults import lose_answer

pytestmark = pytest.mark.moto_only

SECRET, OTHER = "Blankets-for-all-1", "Another-Password-2"


@pytest.fixture
def calls(cloud):
    """Every call to Cognito from here on: [(operation, what was sent)]."""
    sent = []
    cloud.cognito.meta.events.register(
        "provide-client-params.cognito-idp.*",
        lambda params, model, **_: sent.append((model.name, dict(params))),
    )
    return sent


@pytest.fixture
def typed(monkeypatch):
    """What the person types when asked for a password, one after the other."""
    answers, questions = [], []

    def getpass(question):
        questions.append(question)
        return answers.pop(0)

    monkeypatch.setattr(accounts.getpass, "getpass", getpass)
    return SimpleNamespace(answers=answers, questions=questions)


@pytest.fixture
def run(cloud, monkeypatch):
    """Runs invite.py as from the command line, against the test's user pool."""
    monkeypatch.setattr(accounts, "open_stack", lambda name, region: ("https://api.test", cloud.accounts))
    return lambda *arguments: invite.main(["--stack", "blanket-run", *arguments])


# ------------------------------------------------------------------------ inviting ---


def test_an_invited_person_gets_an_email_a_name_and_a_role(run, cloud, calls):
    run("--email", "ravi@example.org", "--name", "Ravi Kumar", "--role", "volunteer")
    assert cloud.people() == {"ravi@example.org": ("Ravi Kumar", "FORCE_CHANGE_PASSWORD", ["volunteers"])}
    ((_, sent),) = [call for call in calls if call[0] == "AdminCreateUser"]
    # Cognito's default is an SMS, and then nobody would ever hear from us.
    assert sent["DesiredDeliveryMediums"] == ["EMAIL"] and "MessageAction" not in sent
    assert {"Name": "email_verified", "Value": "true"} in sent["UserAttributes"]


def test_one_person_can_get_two_roles_at_once_or_later(run, cloud):
    run("--email", "bela@example.org", "--name", "Bela", "--role", "volunteer", "--role", "coordinator")
    assert cloud.people()["bela@example.org"][2] == ["coordinators", "volunteers"]
    cloud.accounts.set_password("bela@example.org", SECRET)
    run("--email", "bela@example.org", "--name", "Bela", "--role", "organiser")
    assert cloud.people()["bela@example.org"] == (
        "Bela",
        "CONFIRMED",
        ["coordinators", "organisers", "volunteers"],
    )


def test_someone_with_an_account_gets_no_email_and_keeps_the_password(run, cloud, calls):
    cloud.accounts.create_silently("asha@example.org", "Asa")
    cloud.accounts.set_password("asha@example.org", SECRET)
    calls.clear()
    run("--email", "asha@example.org", "--name", "Asha", "--role", "coordinator")
    assert cloud.people()["asha@example.org"] == ("Asha", "CONFIRMED", ["coordinators"])  # the typo is gone
    assert not [call for call in calls if call[0] in ("AdminCreateUser", "AdminSetUserPassword")]
    assert cloud.accounts.sign_in("asha@example.org", SECRET)


def test_someone_who_has_not_signed_in_yet_is_invited_again(run, calls):
    person = ("--email", "ravi@example.org", "--name", "Ravi", "--role", "volunteer")
    run(*person)
    calls.clear()
    run(*person)
    ((_, sent),) = [call for call in calls if call[0] == "AdminCreateUser"]
    assert (sent["MessageAction"], sent["DesiredDeliveryMediums"]) == ("RESEND", ["EMAIL"])


def test_capital_letters_in_an_email_do_not_make_another_person(run, cloud):
    """This user pool tells Ravi@ and ravi@ apart, and a phone likes to write the first one."""
    run("--email", " Ravi@Example.org ", "--name", "Ravi", "--role", "volunteer")
    assert list(cloud.people()) == ["ravi@example.org"]
    cloud.accounts.set_password("RAVI@example.org", SECRET)
    assert cloud.accounts.sign_in("Ravi@example.org", SECRET)


# ----------------------------------------------------- accounts with a typed password ---


def test_the_three_demo_accounts_work_at_once_and_send_no_email(run, cloud, calls, typed, capsys):
    typed.answers += [word for n in range(3) for word in [f"{SECRET}-{n}"] * 2]
    run("--demo")
    assert cloud.people() == {
        "ravi@example.com": ("Ravi", "CONFIRMED", ["volunteers"]),
        "asha@example.com": ("Asha", "CONFIRMED", ["coordinators"]),
        "omar@example.com": ("Omar", "CONFIRMED", ["organisers"]),
    }
    created = [sent for name, sent in calls if name == "AdminCreateUser"]
    assert [sent["MessageAction"] for sent in created] == ["SUPPRESS"] * 3
    for n, email in enumerate(("ravi@example.com", "asha@example.com", "omar@example.com")):
        assert cloud.accounts.sign_in(email, f"{SECRET}-{n}")
    shown = capsys.readouterr()
    assert "Ready: asha@example.com" in shown.out
    assert SECRET not in shown.out + shown.err + "".join(typed.questions)


def test_making_them_again_gives_them_new_passwords(run, cloud, typed):
    typed.answers += [SECRET] * 6 + [OTHER] * 6
    run("--demo"), run("--demo")
    assert len(cloud.people()) == 3
    assert cloud.accounts.sign_in("ravi@example.com", OTHER)
    with pytest.raises(cloud.cognito.exceptions.NotAuthorizedException):
        cloud.accounts.sign_in("ravi@example.com", SECRET)


def test_a_typing_mistake_or_a_weak_password_is_asked_again(run, cloud, typed, capsys):
    typed.answers += [SECRET, "Blankets-for-all-l", "short", "short", SECRET, SECRET]
    person = ("--email", "ravi@example.org", "--name", "Ravi", "--role", "volunteer")
    run(*person, "--ask-password")
    assert typed.answers == [] and cloud.accounts.sign_in("ravi@example.org", SECRET)
    shown = capsys.readouterr().out
    assert "not the same" in shown and "Please take another one" in shown and "short" not in shown


# ------------------------------------------------------------------ the command line ---


@pytest.mark.parametrize(
    "arguments",
    [
        (),
        ("--email", "ravi@example.org"),
        ("--email", "ravi@example.org", "--name", "Ravi"),
        ("--email", "ravi@example.org", "--name", "Ravi", "--role", "boss"),
        ("--demo", "--email", "ravi@example.org"),
    ],
)
def test_half_an_order_does_nothing(run, cloud, arguments, capsys):
    with pytest.raises(SystemExit) as stop:
        run(*arguments)
    assert stop.value.code == 2 and cloud.people() == {}


def test_there_is_no_option_for_a_password_because_the_shell_would_remember_it(capsys):
    with pytest.raises(SystemExit):
        invite.main(["--help"])
    words = capsys.readouterr().out.split()
    assert [word for word in words if word.startswith("--") and "pass" in word] == ["--ask-password"]


def test_when_aws_says_no_a_person_can_read_why(cloud, run):
    cloud.cognito.delete_user_pool(UserPoolId=cloud.pool_id)
    with pytest.raises(SystemExit, match="^AWS says: "):
        run("--email", "ravi@example.org", "--name", "Ravi", "--role", "volunteer")
    with (
        pytest.raises(SystemExit, match="^Could not ask AWS: Unable to locate credentials"),
        accounts.plain_errors(),
    ):
        raise NoCredentialsError


# ------------------------------------------------------------- signing in without a browser ---


def test_a_token_from_the_tools_opens_the_api_with_the_right_name_and_role(cloud):
    cloud.accounts.create_silently("asha@example.org", "Asha Verma")
    cloud.accounts.set_password("asha@example.org", SECRET)
    cloud.accounts.add_role("asha@example.org", "coordinator")
    claims = cloud.claims(cloud.accounts.sign_in("asha@example.org", SECRET))
    assert (claims["name"], claims["cognito:groups"]) == ("Asha Verma", "coordinators")


def test_an_invited_person_has_to_choose_a_password_first(cloud):
    cloud.cognito.admin_create_user(
        UserPoolId=cloud.pool_id, Username="ravi@example.org", TemporaryPassword=SECRET
    )
    with pytest.raises(SystemExit, match="has not chosen a password yet"):
        cloud.accounts.sign_in("ravi@example.org", SECRET)


def test_an_answer_that_gets_lost_does_not_stop_anything(run, cloud):
    """The account was made, but the answer got lost. boto3 asks again, and hears that it exists."""
    seen = lose_answer("AdminCreateUser", client=cloud.cognito)
    run("--email", "ravi@example.org", "--name", "Ravi", "--role", "volunteer")
    assert seen["calls"] == 2
    assert cloud.people() == {"ravi@example.org": ("Ravi", "FORCE_CHANGE_PASSWORD", ["volunteers"])}


def test_deleting_an_account_twice_is_fine(cloud):
    cloud.accounts.create_silently("ravi@example.org", "Ravi")
    cloud.accounts.delete("ravi@example.org"), cloud.accounts.delete("ravi@example.org")
    assert cloud.people() == {}


def test_only_the_tools_client_takes_a_plain_password_and_only_with_aws_credentials():
    """ADMIN_USER_PASSWORD_AUTH is a call that has to be signed with AWS credentials. The web app keeps
    the client and the ways to sign in that it had from the first day."""
    clients = cfn.resources(TEMPLATE, "AWS::Cognito::UserPoolClient")
    assert {name: client["ExplicitAuthFlows"] for name, client in clients.items()} == {
        "UserPoolClient": ["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        "ToolsClient": ["ALLOW_ADMIN_USER_PASSWORD_AUTH"],
    }


# ------------------------------------------------------------------------ the stack ---


class Session:
    """Just enough of a boto3 session to ask for the outputs of a stack."""

    def __init__(self, outputs):
        self.cloudformation = boto3.client("cloudformation")
        stack = {
            "StackName": "blanket-run",
            "CreationTime": "2026-12-18T00:00:00Z",
            "StackStatus": "UPDATE_COMPLETE",
            "Outputs": [{"OutputKey": key, "OutputValue": value} for key, value in outputs.items()],
        }
        stub = Stubber(self.cloudformation)
        stub.add_response("describe_stacks", {"Stacks": [stack]}, {"StackName": "blanket-run"})
        stub.activate()

    def client(self, name, **more):
        return self.cloudformation if name == "cloudformation" else boto3.client(name, **more)


def test_the_tools_find_everything_in_the_outputs_of_the_stack():
    outputs = {name: f"the {name}" for name in TEMPLATE["Outputs"]}
    api, stack = accounts.open_stack("blanket-run", session=Session(outputs))
    assert (api, stack.pool_id, stack.client_id) == ("the ApiUrl", "the UserPoolId", "the ToolsClientId")
    web_app = {
        "ApiUrl": "VITE_API_URL",
        "UserPoolId": "VITE_USER_POOL_ID",
        "UserPoolClientId": "VITE_USER_POOL_CLIENT_ID",
    }
    for name, variable in web_app.items():
        assert variable in TEMPLATE["Outputs"][name]["Description"], json.dumps(TEMPLATE["Outputs"][name])


def test_a_stack_from_before_sign_in_says_what_to_do():
    with pytest.raises(SystemExit, match="from before sign-in"):
        accounts.open_stack("blanket-run", session=Session({"ApiUrl": "x", "UserPoolId": "y"}))
