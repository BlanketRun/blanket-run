import { useState } from "react";

import { timeText, URGENCIES, URGENCY_WORD } from "../words.js";

/** Urgency as woven stripes, one to four, and always in words too. */
export function Urgency({ level }) {
  return (
    <span className={`urgency ${level}`}>
      <span aria-hidden="true">
        {URGENCIES.slice(0, URGENCIES.indexOf(level) + 1).map((step) => (
          <i key={step} />
        ))}
      </span>
      {URGENCY_WORD[level]}
    </span>
  );
}

/** From the drop point to the shelter, along a stitched thread. */
export function Route({ from, to, note }) {
  return (
    <ol className="route">
      <li>
        {from.name}
        {note && <small>{note}</small>}
      </li>
      <li>{to.name}</li>
    </ol>
  );
}

/** Opens the phone's own map. When the app gets its own map, it goes here. */
export function Directions({ to }) {
  const address = `https://www.google.com/maps/dir/?api=1&destination=${to.lat},${to.lng}`;
  return (
    <a className="quiet" href={address} target="_blank" rel="noreferrer">
      Show me the way
    </a>
  );
}

export function Notice({ tone = "plain", title, children }) {
  return (
    <div className={`notice ${tone}`} role={tone === "plain" ? "status" : "alert"}>
      {title && <h2>{title}</h2>}
      {children}
    </div>
  );
}

export const Problem = ({ problem }) => problem && <Notice tone="warn">{problem.message}</Notice>;

/** Says so when we only show what we knew a while ago. */
export function Freshness({ live }) {
  if (!live.problem) return null;
  if (!live.at) return <Notice tone="warn">{live.problem.message}</Notice>;
  return (
    <Notice tone="warn">
      {live.problem.message} This is what we knew at {timeText(new Date(live.at).toISOString())}.
    </Notice>
  );
}

/** Runs one thing at a time, so a second tap does nothing while the first is on its way. */
export function useAction() {
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState(null);
  async function run(name, work) {
    if (busy) return;
    setBusy(name);
    setProblem(null);
    try {
      await work();
    } catch (error) {
      setProblem(error);
    } finally {
      setBusy("");
    }
  }
  return { busy, problem, run };
}

/** The one thing to do on a screen, as a sewn-on patch. */
export function Do({ name, action, onClick, children, ...rest }) {
  return (
    <button type="button" className="do" disabled={Boolean(action.busy)} onClick={onClick} {...rest}>
      {action.busy === name ? "One moment…" : children}
    </button>
  );
}
