import { useState } from "react";

import { TextField } from "../parts/fields.jsx";
import { session } from "../session.js";
import { ROLE_ABOUT, ROLE_WORD } from "../words.js";

const EXAMPLES = { volunteer: "Ravi", coordinator: "Asha", organiser: "Omar" };

/** Only on a laptop, with the local API: nobody checks who you are. */
export default function DemoSignIn() {
  const [role, setRole] = useState("volunteer");
  const [name, setName] = useState("");

  function start(event) {
    event.preventDefault();
    session.signIn({ role, name: name.trim() || EXAMPLES[role] });
  }
  return (
    <main className="page narrow signin">
      <p className="name">Blanket Run</p>
      <p className="step">Demo sign-in</p>
      <h1>Blankets to the shelters that need them tonight</h1>
      <form onSubmit={start}>
        <fieldset className="roles">
          <legend>Who are you tonight?</legend>
          {Object.keys(EXAMPLES).map((key) => (
            <label key={key} className={key === role ? "chosen" : undefined}>
              <input type="radio" name="role" checked={key === role} onChange={() => setRole(key)} />
              <b>{ROLE_ABOUT[key][0]}</b>
              <span>{ROLE_ABOUT[key][1]}</span>
            </label>
          ))}
        </fieldset>
        <TextField label="Your name" value={name} onChange={setName} placeholder={EXAMPLES[role]} maxLength={60} autoComplete="given-name" />
        <button type="submit" className="do">
          Start as {ROLE_WORD[role].toLowerCase()}
        </button>
      </form>
      <p className="hint">
        There is no password, so anyone can use any name. This only works with the API on this computer.
      </p>
    </main>
  );
}
