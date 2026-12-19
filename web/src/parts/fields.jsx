import { useId, useState } from "react";

import { PLACES, whereAmI } from "../places.js";
import { ITEM_KINDS, itemName, URGENCIES, URGENCY_WORD } from "../words.js";

export function TextField({ label, value, onChange, ...rest }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="text" value={value} onChange={(event) => onChange(event.target.value)} {...rest} />
    </div>
  );
}

/** Several lines of text, like a message pasted from WhatsApp. */
export function MessageField({ label, value, onChange, ...rest }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <textarea id={id} value={value} onChange={(event) => onChange(event.target.value)} {...rest} />
    </div>
  );
}

/** A password that can be shown: it is hard to type blind, outdoors and with cold fingers. */
export function PasswordField({ label, ...rest }) {
  const id = useId();
  const [shown, setShown] = useState(false);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type={shown ? "text" : "password"} autoCapitalize="none" autoCorrect="off" spellCheck={false} {...rest} />
      <button type="button" className="link" aria-controls={id} onClick={() => setShown(!shown)}>
        {shown ? "Hide the password" : "Show the password"}
      </button>
    </div>
  );
}

/** How many of each item. Buttons for cold fingers, and the number can also be typed. */
export function ItemsField({ label, items, onChange }) {
  const set = (kind, count) => onChange({ ...items, [kind]: Math.min(10_000, Math.max(0, count || 0)) });
  return (
    <fieldset className="field">
      <legend>{label}</legend>
      {ITEM_KINDS.map((kind) => (
        <ItemCount key={kind} kind={kind} count={items[kind] ?? 0} onChange={(count) => set(kind, count)} />
      ))}
    </fieldset>
  );
}

function ItemCount({ kind, count, onChange }) {
  const id = useId();
  return (
    <div className={count ? "count" : "count zero"}>
      <label htmlFor={id}>{itemName(kind)}</label>
      <button type="button" aria-label={`5 fewer ${itemName(kind)}`} disabled={!count} onClick={() => onChange(count - 5)}>
        −5
      </button>
      <input
        id={id}
        type="text"
        inputMode="numeric"
        value={count}
        onFocus={(event) => event.target.select()}
        onChange={(event) => onChange(Number.parseInt(event.target.value.replace(/\D/g, ""), 10))}
      />
      <button type="button" aria-label={`5 more ${itemName(kind)}`} onClick={() => onChange(count + 5)}>
        +5
      </button>
    </div>
  );
}

/** A few big choices in words. */
export function ChoiceField({ label, choices, value, onChange }) {
  const name = useId();
  return (
    <fieldset className="field">
      <legend>{label}</legend>
      <div className="choices">
        {choices.map(([key, words]) => (
          <label key={key} className={key === value ? "chosen" : undefined}>
            <input type="radio" name={name} checked={key === value} onChange={() => onChange(key)} />
            {words}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export const URGENCY_CHOICES = URGENCIES.map((level) => [level, URGENCY_WORD[level]]);

/** An area from the list, or where this phone is now. */
export function PlaceField({ label, place, onChange }) {
  const id = useId();
  const [problem, setProblem] = useState("");
  async function here() {
    setProblem("");
    try {
      onChange({ name: "here", ...(await whereAmI()) });
    } catch (error) {
      setProblem(error.message);
    }
  }
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={place?.name ?? ""}
        onChange={(event) => onChange(PLACES.find((option) => option.name === event.target.value) ?? null)}
      >
        <option value="" disabled>
          Choose an area
        </option>
        {place?.name === "here" && <option value="here">Where I am now</option>}
        {place?.name === "same" && <option value="same">Same place as last time</option>}
        {PLACES.map((option) => (
          <option key={option.name}>{option.name}</option>
        ))}
      </select>
      <button type="button" className="link" onClick={here}>
        Use where I am now
      </button>
      {problem && <p className="hint">{problem}</p>}
    </div>
  );
}
