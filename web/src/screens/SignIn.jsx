import { useState } from "react";

import { Notice, Problem, useAction } from "../parts/bits.jsx";
import { PasswordField, TextField } from "../parts/fields.jsx";
import { session } from "../session.js";
import { ROLE_ABOUT } from "../words.js";

/**
 * Email and password. Read from the form itself when it is sent, because a password manager may fill it
 * in without telling the page.
 *
 * @param person  who was here until the sign-in ran out; their page waits underneath
 */
export function SignIn({ person, note }) {
  const action = useAction();
  const [email, setEmail] = useState(person?.email ?? "");

  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    action.run("sign-in", async () => {
      if (!form.get("email").trim() || !form.get("password")) throw new Error("Please type your email and your password.");
      await session.signIn(form.get("email"), form.get("password"));
    });
  }
  return (
    <main className="page narrow signin">
      <p className="name">Blanket Run</p>
      <h1>{person ? `Welcome back, ${person.name}` : "Blankets to the shelters that need them tonight"}</h1>
      {note && <Notice>{note}</Notice>}
      <form onSubmit={submit} noValidate>
        <TextField
          label="Email"
          type="email"
          name="email"
          value={email}
          onChange={setEmail}
          autoComplete="username"
          autoCapitalize="none"
          autoFocus={!person}
        />
        <PasswordField label="Password" name="password" autoComplete="current-password" autoFocus={Boolean(person)} />
        <Problem problem={action.problem} />
        <button type="submit" className="do" disabled={Boolean(action.busy)}>
          {action.busy ? "One moment…" : "Sign in"}
        </button>
      </form>
      <p className="hint">You need an invitation. No email from us, or no password any more? Ask the team.</p>
    </main>
  );
}

/** The first sign-in after an invitation. */
export function NewPassword() {
  const action = useAction();
  function submit(event) {
    event.preventDefault();
    const password = new FormData(event.currentTarget).get("password");
    action.run("new-password", async () => {
      if (!password) throw new Error("Please type a new password.");
      await session.setNewPassword(password);
    });
  }
  return (
    <main className="page narrow signin">
      <p className="name">Blanket Run</p>
      <h1>Choose your own password</h1>
      <p>The one from the email was only for the first time. Take at least 10 characters. A few words in a row are easy to remember.</p>
      <form onSubmit={submit} noValidate>
        <PasswordField label="New password" name="password" autoComplete="new-password" autoFocus />
        <Problem problem={action.problem} />
        <button type="submit" className="do" disabled={Boolean(action.busy)}>
          {action.busy ? "One moment…" : "Save and go on"}
        </button>
      </form>
    </main>
  );
}

/** For someone with more than one role. */
export function ChooseRole({ person }) {
  return (
    <main className="page narrow signin">
      <p className="name">Blanket Run</p>
      <h1>Hello {person.name}, what are you doing tonight?</h1>
      <div className="roles">
        {person.roles.map((role) => (
          <button key={role} type="button" onClick={() => session.pickRole(role)}>
            <b>{ROLE_ABOUT[role][0]}</b>
            <span>{ROLE_ABOUT[role][1]}</span>
          </button>
        ))}
      </div>
    </main>
  );
}

export function NoRole() {
  return (
    <main className="page narrow signin">
      <p>Your account has no role yet. Ask an organiser.</p>
      <button type="button" className="quiet" onClick={session.signOut}>
        Sign out
      </button>
    </main>
  );
}
