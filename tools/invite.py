"""Gives people an account on a deployed stack. There is no sign-up page: only the team invites.

    python tools/invite.py --stack blanket-run --email ravi@example.org --name "Ravi Kumar" --role volunteer

Cognito emails a first password that works for 7 days; at the first sign-in the person chooses their
own. Run it again for someone who has not signed in yet, and the email goes out again. Run it again
with another --role to give someone a second role.

    python tools/invite.py --stack blanket-run --demo

makes the three accounts for the demo video. It asks for their passwords here and sends no email.
"""

import argparse

import accounts

# example.com belongs to nobody, so these addresses can never reach a real person.
DEMO = (
    ("ravi@example.com", "Ravi", "volunteer"),
    ("asha@example.com", "Asha", "coordinator"),
    ("omar@example.com", "Omar", "organiser"),
)


def invite(stack, email, name, roles):
    """A new account with an email to the person, or more roles for one that exists."""
    state = stack.state(email)
    if state is None:
        stack.invite(email, name)
        done = f"Invited {name}. The email comes from Cognito; tell them to look in the spam folder too."
    elif state == "FORCE_CHANGE_PASSWORD":
        stack.rename(email, name)
        stack.invite_again(email)
        done = f"{name} has not signed in yet, so the email went out again, with a new first password."
    else:
        stack.rename(email, name)
        done = f"{email} already has an account. It keeps its password, and no email was sent."
    for role in roles:
        stack.add_role(email, role)
    print(done)
    print(f"Role: {' and '.join(roles)}. If they are signed in now, they see it after signing in again.")


def make_ready(stack, email, name, roles, ask=accounts.ask_password):
    """An account with a password that is typed here. Nobody gets an email. If the account exists, this
    gives it a new password, so it also helps someone who forgot theirs."""
    if stack.state(email) is None:
        stack.create_silently(email, name)
    else:
        stack.rename(email, name)
    for role in roles:
        stack.add_role(email, role)
    while True:
        password = ask(email)
        if password != ask(f"{email}, once more"):
            print("These two are not the same. Please type it again.")
            continue
        try:
            stack.set_password(email, password)
        except stack.cognito.exceptions.InvalidPasswordException as error:
            print(f"Please take another one. {error.response['Error']['Message']}")
            continue
        print(f"Ready: {email} signs in as {name}, {' and '.join(roles)}.")
        return


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Give someone an account on a deployed stack.")
    parser.add_argument("--stack", required=True, help="the name of the stack, like blanket-run")
    parser.add_argument("--region", help="if it is not the Region of your AWS settings")
    parser.add_argument("--email")
    parser.add_argument("--name", help="what other people see")
    parser.add_argument(
        "--role", action="append", choices=accounts.ROLES, help="more than once for more roles"
    )
    parser.add_argument(
        "--ask-password", action="store_true", help="type the password here instead of sending an email"
    )
    parser.add_argument("--demo", action="store_true", help="make the three accounts for the demo video")
    options = parser.parse_args(arguments)
    person = (options.email, options.name, options.role)
    if (options.demo and any(person)) or (not options.demo and not all(person)):
        parser.error("Give --email, --name and --role for one person, or only --demo.")

    with accounts.plain_errors():
        _, stack = accounts.open_stack(options.stack, options.region)
        if options.demo:
            for email, name, role in DEMO:
                make_ready(stack, email, name, [role])
        elif options.ask_password:
            make_ready(stack, *person)
        else:
            invite(stack, *person)


if __name__ == "__main__":
    main()
