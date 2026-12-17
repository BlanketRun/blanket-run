import { useEffect, useRef, useState } from "react";

import { get, post } from "../api.js";
import { isActive, newsInRuns, secondsLeftNow, withJustAdded } from "../logic.js";
import { Directions, Do, Freshness, Notice, Problem, Route, Urgency, useAction } from "../parts/bits.jsx";
import { whereAmI } from "../places.js";
import { useLive, useNow } from "../useLive.js";
import { itemsText, kmText, minutesText, timeText, WHY_LEFT } from "../words.js";

const received = (run) => ({ ...run, receivedAt: Date.now() });

export default function Volunteer() {
  const [justClaimed, setJustClaimed] = useState(null);
  const [lost, setLost] = useState(null);
  const [more, setMore] = useState(false);
  const [start, setStart] = useState(null);

  const mine = useLive(async () => (await get("/runs/mine")).runs.map(received));
  const listed = mine.data ?? [];
  const runs = withJustAdded(listed, justClaimed, "runId");
  const active = runs.filter(isActive);

  // The server lists the run now: from here on only its copy counts.
  useEffect(() => {
    if (justClaimed && mine.data?.some((run) => run.runId === justClaimed.runId)) setJustClaimed(null);
  }, [mine.data, justClaimed]);
  const moved = useNews(mine.data);

  const looking = mine.data !== null && (active.length === 0 || more);
  const where = start ? `?lat=${start.lat}&lng=${start.lng}` : "";
  const suggested = useLive(looking ? async () => (await get(`/runs/suggested${where}`)).suggestions : null, where);

  async function take(run) {
    setLost(null);
    try {
      const answer = await post("/claims", { bundleId: run.bundleId, needId: run.needId });
      setJustClaimed(received(answer.run));
      setMore(false);
      window.scrollTo({ top: 0 });
      mine.refresh();
    } catch (problem) {
      if (!("next" in problem.body)) throw problem;
      setLost({ message: problem.message, next: problem.body.next });
      window.scrollTo({ top: 0 });
      suggested.refresh();
    }
  }

  if (mine.data === null) return mine.problem ? <Freshness live={mine} /> : <p className="hint">Looking for runs…</p>;
  return (
    <>
      <Freshness live={mine} />
      {active.map((run) => (
        <ActiveRun key={run.runId} run={run} moved={moved.has(run.runId)} onChange={mine.refresh} />
      ))}
      {active.length === 0 && <LastRun run={runs[0]} />}

      {lost && (
        <Notice tone="warn" title={lost.message}>
          <p>{lost.next ? "This is the next best run:" : "There is no other run right now."}</p>
          {lost.next && <Suggestion run={lost.next} onTake={take} button="Take this one instead" />}
        </Notice>
      )}

      {active.length > 0 && !more && (
        <button type="button" className="quiet" onClick={() => setMore(true)}>
          I can carry one more
        </button>
      )}
      {looking && !lost?.next && <Suggestions live={suggested} onTake={take} />}
      {looking && <StartFrom start={start} onChange={setStart} />}
    </>
  );
}

/** Remembers which runs got a new shelter (or have to come back) while this page was open. */
function useNews(runs) {
  const before = useRef(null);
  const [moved, setMoved] = useState(new Set());
  useEffect(() => {
    if (!runs) return;
    const news = before.current ? newsInRuns(before.current, runs) : [];
    before.current = runs;
    if (news.length === 0) return;
    navigator.vibrate?.([200, 100, 200]);
    setMoved((old) => new Set([...old, ...news.map((run) => run.runId)]));
  }, [runs]);
  return moved;
}

// ------------------------------------------------------------- the run I am on ---

function ActiveRun({ run, moved, onChange }) {
  const action = useAction();
  const act = (name, body) =>
    action.run(name, async () => {
      await post(`/runs/${run.runId}/${name}`, body);
      await onChange();
    });
  const Step = { CLAIMED: PickUp, IN_TRANSIT: Deliver, RETURNING: BringBack }[run.status];
  return (
    <article className="blanket now" aria-label={`Your run: ${itemsText(run.items)}`}>
      {run.reroutedFrom && run.status !== "RETURNING" && (
        <div className={moved ? "rerouted fresh" : "rerouted"} role="alert">
          <h2>New shelter</h2>
          <p>
            {run.reroutedFrom.name} {WHY_LEFT[run.reroutedFrom.because]}. Please go to <b>{run.shelter.name}</b> instead.
            {run.status === "IN_TRANSIT" && " They have a new code for you."}
          </p>
        </div>
      )}
      <Step run={run} act={act} action={action} />
    </article>
  );
}

function PickUp({ run, act, action }) {
  const left = secondsLeftNow(run.secondsLeft, run.receivedAt, useNow());
  return (
    <>
      <p className="step">Pick this up</p>
      <h1>{itemsText(run.items)}</h1>
      <p className="where">{run.dropPoint.name}</p>
      <p className={left < 180 ? "countdown soon" : "countdown"} role="timer">
        <b>{minutesText(left)}</b> {left ? "left to pick it up" : "Time is up. Others can take it now."}
      </p>
      <Problem problem={action.problem} />
      <Do name="pickup" action={action} onClick={() => act("pickup")} disabled={Boolean(action.busy) || left === 0}>
        I have picked it up
      </Do>
      <div className="pair">
        <Directions to={run.dropPoint} />
        <button type="button" className="quiet" disabled={Boolean(action.busy)} onClick={() => act("release")}>
          I cannot go
        </button>
      </div>
      <Route from={run.dropPoint} to={run.shelter} />
    </>
  );
}

function Deliver({ run, act, action }) {
  const [code, setCode] = useState("");
  const locked = run.codeTriesLeft === 0;
  function confirm(event) {
    event.preventDefault();
    act("deliver", { otp: code }).then(() => setCode(""));
  }
  return (
    <>
      <p className="step">Take it to</p>
      <h1>{run.shelter.name}</h1>
      <p className="where">You have {itemsText(run.items)}</p>
      {locked ? (
        <Notice tone="warn" title="Too many wrong codes">
          <p>Ask the shelter's coordinator for a new code. This page will notice when there is one.</p>
        </Notice>
      ) : (
        <form className="code" onSubmit={confirm}>
          <label htmlFor="code">
            {run.shelter.coordinatorName ? `Ask for ${run.shelter.coordinatorName} and hand over the bundle.` : "Give them the bundle."}{" "}
            They tell you a 4-digit code.
          </label>
          <input
            id="code"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            maxLength={4}
            placeholder="0000"
            value={code}
            onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
          />
          <Problem problem={action.problem} />
          <button type="submit" className="do" disabled={code.length < 4 || Boolean(action.busy)}>
            {action.busy === "deliver" ? "One moment…" : "It is delivered"}
          </button>
        </form>
      )}
      <div className="pair">
        <Directions to={run.shelter} />
        <AskFirst question="Bring the bundle back to the drop point instead?" yes="Yes, it is back there" action={action} onYes={() => act("return")}>
          I cannot finish
        </AskFirst>
      </div>
    </>
  );
}

function BringBack({ run, act, action }) {
  return (
    <>
      <p className="step">Please bring it back</p>
      <h1>{run.dropPoint.name}</h1>
      <p>
        {run.shelter.name} {WHY_LEFT[run.endReason?.replace("NEED_", "")] ?? "needs nothing more"}, and no other
        shelter needs {itemsText(run.items)} right now. Please take the bundle back, so it can go out again.
      </p>
      <Problem problem={action.problem} />
      <Do name="return" action={action} onClick={() => act("return")}>
        It is back at the drop point
      </Do>
      <Directions to={run.dropPoint} />
    </>
  );
}

/** A button that asks once more, without a browser pop-up. */
function AskFirst({ question, yes, action, onYes, children }) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" className="quiet" onClick={() => setAsking(true)}>
        {children}
      </button>
    );
  }
  return (
    <div className="ask">
      <p>{question}</p>
      <button type="button" className="quiet" disabled={Boolean(action.busy)} onClick={onYes}>
        {yes}
      </button>
      <button type="button" className="quiet" onClick={() => setAsking(false)}>
        No, I go on
      </button>
    </div>
  );
}

/** What happened to the last run, for a quarter of an hour. */
function LastRun({ run }) {
  if (!run || Date.now() - new Date(run.updatedAt).getTime() > 15 * 60_000) return null;
  const what = itemsText(run.items);
  const place = run.shelter.name;
  if (run.status === "DELIVERED") {
    return <Notice tone="good" title={`Delivered: ${what}`}>{`${place} has them now. Thank you.`}</Notice>;
  }
  if (run.status === "CANCELLED" && run.endReason.startsWith("NEED_")) {
    const why = WHY_LEFT[run.endReason.replace("NEED_", "")];
    return (
      <Notice tone="warn" title="You do not need to go">
        {`${place} ${why}, and no other shelter needs ${what} right now.`}
      </Notice>
    );
  }
  if (run.status === "EXPIRED" || run.expired) {
    return (
      <Notice tone="warn" title="The time to pick it up ran out">
        {`${what} from ${run.dropPoint.name} can be taken by others again. If you still can, take it once more.`}
      </Notice>
    );
  }
  if (run.status === "RETURNED") return <Notice tone="good" title="Thank you">{`${what} can go out again.`}</Notice>;
  return null;
}

// ------------------------------------------------------------------ suggestions ---

function Suggestions({ live, onTake }) {
  if (live.data === null) return <Freshness live={live} />;
  const [best, ...others] = live.data;
  if (!best) {
    return (
      <section>
        <h1>Nothing to carry right now</h1>
        <p>Every open need is covered, or no bundle is ready. This page looks again every few seconds.</p>
      </section>
    );
  }
  return (
    <section>
      <Freshness live={live} />
      <h1>Best run for you now</h1>
      <Suggestion run={best} onTake={onTake} button="Take this run" />
      {others.length > 0 && (
        <>
          <h2>Other runs</h2>
          <ul className="others">
            {others.map((run) => (
              <OtherRun key={run.bundleId} run={run} onTake={onTake} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function OtherRun({ run, onTake }) {
  const action = useAction();
  return (
    <li>
      <div>
        <Urgency level={run.score.urgency} />
        <h3>{itemsText(run.items)}</h3>
        <p className="hint">
          {run.dropPoint.name} to {run.shelter.name}, {kmText(run.score.km)}
        </p>
      </div>
      <button
        type="button"
        className="quiet"
        disabled={Boolean(action.busy)}
        aria-label={`Take ${itemsText(run.items)} from ${run.dropPoint.name}`}
        onClick={() => action.run("take", () => onTake(run))}
      >
        {action.busy ? "…" : "Take it"}
      </button>
      <Problem problem={action.problem} />
    </li>
  );
}

function Suggestion({ run, onTake, button }) {
  const action = useAction();
  const { score } = run;
  const toPickup = score.kmToPickup ? `${kmText(score.kmToPickup)} to the drop point, then ` : "";
  return (
    <article className="blanket">
      <p className="line">
        <Urgency level={score.urgency} />
        <span>by {timeText(run.needBy)}</span>
      </p>
      <h3>{itemsText(run.items)}</h3>
      <Route from={run.dropPoint} to={run.shelter} note={`${toPickup}${kmText(score.km - score.kmToPickup)}`} />
      {score.stale && <p className="hint">The shelter has not confirmed this for 3 hours.</p>}
      <Do name="take" action={action} onClick={() => action.run("take", () => onTake(run))}>
        {button}
      </Do>
      <Problem problem={action.problem} />
    </article>
  );
}

function StartFrom({ start, onChange }) {
  const [problem, setProblem] = useState("");
  async function share() {
    setProblem("");
    try {
      onChange(await whereAmI());
    } catch (error) {
      setProblem(error.message);
    }
  }
  return (
    <p className="hint">
      {start ? "Runs near you come first. " : "We do not know where you are. "}
      <button type="button" className="link" onClick={start ? () => onChange(null) : share}>
        {start ? "Forget my position" : "Show runs near me first"}
      </button>
      {problem && ` ${problem}`}
    </p>
  );
}
