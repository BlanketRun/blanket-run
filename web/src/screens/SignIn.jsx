import { useState } from "react";

import { TextField } from "../parts/fields.jsx";
import { ROLE_WORD } from "../words.js";

const ROLES = [
  ["volunteer", "I can carry a bundle", "Pick up blankets and take them to a shelter.", "Ravi"],
  ["coordinator", "I run a shelter", "Say what is missing tonight, and see who is bringing it.", "Asha"],
  ["organiser", "I collect donations", "Log what you have at your drop point.", "Omar"],
];

export default function SignIn({ onStart }) {
  const [role, setRole] = useState("volunteer");
  const [name, setName] = useState("");
  const example = ROLES.find(([key]) => key === role)[3];

  function start(event) {
    event.preventDefault();
    onStart({ role, name: name.trim() || example });
  }
  return (
    <main className="page narrow signin">
      <p className="name">Blanket Run</p>
      <h1>Blankets to the shelters that need them tonight</h1>
      <form onSubmit={start}>
        <fieldset className="roles">
          <legend>Who are you tonight?</legend>
          {ROLES.map(([key, title, text]) => (
            <label key={key} className={key === role ? "chosen" : undefined}>
              <input type="radio" name="role" checked={key === role} onChange={() => setRole(key)} />
              <b>{title}</b>
              <span>{text}</span>
            </label>
          ))}
        </fieldset>
        <TextField label="Your name" value={name} onChange={setName} placeholder={example} maxLength={60} autoComplete="given-name" />
        <button type="submit" className="do">
          Start as {ROLE_WORD[role].toLowerCase()}
        </button>
      </form>
      <p className="hint">This is a demo. There is no password, so anyone can use any name. Not for real shelters yet.</p>
    </main>
  );
}
