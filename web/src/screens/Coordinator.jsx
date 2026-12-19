import { useEffect, useState } from "react";

import { get, patch, post } from "../api.js";
import { withJustAdded } from "../logic.js";
import { Do, Freshness, Notice, Problem, Urgency, useAction } from "../parts/bits.jsx";
import { ChoiceField, ItemsField, MessageField, PlaceField, TextField, URGENCY_CHOICES } from "../parts/fields.jsx";
import { NeedStrips } from "../parts/Weave.jsx";
import { PLACES } from "../places.js";
import { useLive } from "../useLive.js";
import { itemsText, timeText } from "../words.js";

const THREE_HOURS = 3 * 60 * 60 * 1000;

export default function Coordinator() {
  const [posting, setPosting] = useState(false);
  const [justPosted, setJustPosted] = useState(null);
  const live = useLive(async () => {
    const { needs } = await get("/needs?status=ALL&mine=true");
    const open = needs.filter((need) => need.status === "OPEN");
    const lists = await Promise.all(open.map((need) => get(`/needs/${need.needId}/incoming`)));
    return { needs, incoming: Object.fromEntries(open.map((need, i) => [need.needId, lists[i].runs])) };
  });

  useEffect(() => {
    if (justPosted && live.data?.needs.some((need) => need.needId === justPosted.needId)) setJustPosted(null);
  }, [live.data, justPosted]);

  if (live.data === null) return live.problem ? <Freshness live={live} /> : <p className="hint">Looking up your shelters…</p>;

  const needs = withJustAdded(live.data.needs, justPosted, "needId");
  const open = needs.filter((need) => need.status === "OPEN");
  const ended = needs.filter((need) => need.status !== "OPEN");

  if (posting) {
    return (
      <PostNeed
        lastShelter={needs[0]}
        onCancel={() => setPosting(false)}
        onPosted={(need) => {
          setJustPosted(need);
          setPosting(false);
          window.scrollTo({ top: 0 });
          live.refresh();
        }}
      />
    );
  }
  return (
    <>
      <Freshness live={live} />
      <h1>{open.length ? "What your shelters need" : "Nothing asked for right now"}</h1>
      {open.map((need) => (
        <NeedCard key={need.needId} need={need} runs={live.data.incoming[need.needId] ?? []} onChange={live.refresh} />
      ))}
      <button type="button" className="do" onClick={() => setPosting(true)}>
        Post a new need
      </button>
      {ended.length > 0 && (
        <details>
          <summary>Full or closed ({ended.length})</summary>
          {ended.map((need) => (
            <article key={need.needId} className="blanket small">
              <p className="line">
                <b>{need.shelterName}</b>
                <span>{need.status === "FILLED" ? "Full" : "Closed"}, {timeText(need.updatedAt)}</span>
              </p>
              <p>Arrived: {itemsText(need.delivered)}</p>
            </article>
          ))}
        </details>
      )}
    </>
  );
}

function NeedCard({ need, runs, onChange }) {
  const [mode, setMode] = useState("show");
  const action = useAction();
  const save = (name, changes) =>
    action.run(name, async () => {
      await patch(`/needs/${need.needId}`, changes);
      setMode("show");
      await onChange();
    });
  const old = Date.now() - new Date(need.confirmedAt).getTime() > THREE_HOURS;

  return (
    <article className="blanket">
      <p className="line">
        <Urgency level={need.urgency} />
        <span>by {timeText(need.needBy)}</span>
      </p>
      <h2>{need.shelterName}</h2>
      <NeedStrips need={need} />
      <Incoming runs={runs} onChange={onChange} />
      <Problem problem={action.problem} />

      {old && mode === "show" && (
        <Notice tone="warn">
          You last confirmed this at {timeText(need.confirmedAt)}. Until you confirm, volunteers see it further down.
        </Notice>
      )}
      {mode === "show" && (
        <div className="trio">
          <button type="button" className="quiet" disabled={Boolean(action.busy)} onClick={() => save("confirm", {})}>
            {action.busy === "confirm" ? "One moment…" : "Still needed"}
          </button>
          <button type="button" className="quiet" onClick={() => setMode("change")}>
            Change
          </button>
          <button type="button" className="quiet" onClick={() => setMode("close")}>
            Close
          </button>
        </div>
      )}
      {mode === "change" && <ChangeNeed need={need} action={action} onSave={(changes) => save("save", changes)} onCancel={() => setMode("show")} />}
      {mode === "close" && (
        <div className="ask">
          <p>
            Close this need?{" "}
            {runs.length > 0 && `The ${runs.length === 1 ? "run" : `${runs.length} runs`} on the way will go to another shelter.`}
          </p>
          <Do name="close" action={action} onClick={() => save("close", { status: "CLOSED" })}>
            Yes, we need nothing more
          </Do>
          <button type="button" className="quiet" onClick={() => setMode("show")}>
            No, keep it open
          </button>
        </div>
      )}
    </article>
  );
}

function Incoming({ runs, onChange }) {
  if (runs.length === 0) return <p className="hint">Nobody is on the way yet.</p>;
  return (
    <section className="incoming">
      <h3>On the way to you</h3>
      <p className="hint">Tell the code only when the bundle is in your hands.</p>
      {runs.map((run) => (
        <IncomingRun key={run.runId} run={run} onChange={onChange} />
      ))}
    </section>
  );
}

function IncomingRun({ run, onChange }) {
  const action = useAction();
  const renew = () =>
    action.run("otp", async () => {
      await post(`/runs/${run.runId}/otp`);
      await onChange();
    });
  return (
    <div className="incoming-run">
      <p>
        <b>{itemsText(run.items)}</b>
        <span>{run.volunteerName ?? "A volunteer"}</span>
      </p>
      <p className="digits" role="img" aria-label={`Code ${run.otp.split("").join(" ")}`}>
        {run.otp.split("").map((digit, place) => (
          <i key={place}>{digit}</i>
        ))}
      </p>
      <p className="line">
        <span>
          {run.codeTriesLeft === 0
            ? "Locked after 5 wrong tries"
            : run.status === "CLAIMED"
              ? "Going to pick it up"
              : `On the road since ${timeText(run.pickedUpAt)}`}
        </span>
        <button type="button" className="link" disabled={Boolean(action.busy)} onClick={renew}>
          New code
        </button>
      </p>
      <Problem problem={action.problem} />
    </div>
  );
}

function ChangeNeed({ need, action, onSave, onCancel }) {
  const [items, setItems] = useState(need.items);
  const [urgency, setUrgency] = useState(need.urgency);
  return (
    <div className="form">
      <ItemsField label="How many do you need in total?" items={items} onChange={setItems} />
      <p className="hint">Count what has already arrived too. If that is enough, the need is marked as full.</p>
      <ChoiceField label="How urgent is it?" choices={URGENCY_CHOICES} value={urgency} onChange={setUrgency} />
      <Do name="save" action={action} onClick={() => onSave({ items, urgency })}>
        Save
      </Do>
      <button type="button" className="quiet" onClick={onCancel}>
        Leave it as it was
      </button>
    </div>
  );
}

const UNTIL = [
  ["2h", "In 2 hours"],
  ["6h", "In 6 hours"],
  ["12h", "In 12 hours"],
];

// What a field of the draft is called on the form.
const FIELD_WORD = {
  shelterName: "the shelter's name",
  area: "the area",
  items: "the items",
  urgency: "how urgent it is",
  needBy: "the time",
};
const listed = (fields) => fields.map((field) => FIELD_WORD[field]).join(", ");

/** A message as the shelter sent it fills in the form below. Nothing is posted until "Ask for this". */
function FromMessage({ onDraft }) {
  const action = useAction();
  const [message, setMessage] = useState("");
  const [read, setRead] = useState(null);
  const fill = () =>
    action.run("read", async () => {
      const answer = await post("/needs/draft", { message });
      setRead(answer);
      onDraft(answer.draft);
    });
  const unsure = read ? [...read.check, ...read.missing] : [];
  return (
    <section className="from-message">
      <MessageField
        label="Got the need as a message? Paste it here"
        value={message}
        onChange={setMessage}
        placeholder="Kashmere Gate pe aaj raat 40 kambal aur 10 jacket chahiye, bahut urgent"
        maxLength={500}
      />
      <Problem problem={action.problem} />
      <Do name="read" action={action} onClick={fill} disabled={Boolean(!message.trim() || action.busy)} className="quiet">
        Fill in the form from the message
      </Do>
      {read && (
        <Notice tone={unsure.length || read.notUnderstood.length ? "warn" : "plain"}>
          <p>Filled in from the message. Check everything before you ask for it.</p>
          {read.check.length > 0 && <p>Look closely at {listed(read.check)}: these are guesses.</p>}
          {read.missing.length > 0 && <p>Not in the message, so left as it was: {listed(read.missing)}.</p>}
          {read.notUnderstood.length > 0 && <p>Not understood: {read.notUnderstood.join(", ")}.</p>}
        </Notice>
      )}
    </section>
  );
}

function PostNeed({ lastShelter, onPosted, onCancel }) {
  const action = useAction();
  const [name, setName] = useState(lastShelter?.shelterName ?? "");
  const [place, setPlace] = useState(
    lastShelter ? { name: "same", lat: lastShelter.lat, lng: lastShelter.lng } : null,
  );
  const [items, setItems] = useState({});
  const [urgency, setUrgency] = useState("high");
  const [until, setUntil] = useState("6h");
  const [messageTime, setMessageTime] = useState(null);

  const applyDraft = (draft) => {
    if (Object.keys(draft.items).length) setItems(draft.items);
    if (draft.urgency) setUrgency(draft.urgency);
    if (draft.shelterName) setName(draft.shelterName);
    if (draft.area) setPlace(PLACES.find((option) => option.name === draft.area.name) ?? { ...draft.area });
    setMessageTime(draft.needBy);
    if (draft.needBy) setUntil("message");
    else if (until === "message") setUntil("6h");
  };
  const untilChoices = messageTime ? [["message", `By ${timeText(messageTime)}`], ...UNTIL] : UNTIL;

  const missing = !name.trim() ? "the shelter's name" : !place ? "the area" : !Object.values(items).some(Boolean) ? "at least one item" : "";
  const send = () =>
    action.run("post", async () => {
      const needBy =
        until === "message" ? messageTime : new Date(Date.now() + Number.parseInt(until, 10) * 3_600_000).toISOString();
      const body = { shelterName: name, lat: place.lat, lng: place.lng, items, urgency, needBy };
      onPosted((await post("/needs", body)).need);
    });
  return (
    <div className="form">
      <h1>What does your shelter need?</h1>
      <FromMessage onDraft={applyDraft} />
      <ItemsField label="How many?" items={items} onChange={setItems} />
      <ChoiceField label="How urgent is it?" choices={URGENCY_CHOICES} value={urgency} onChange={setUrgency} />
      <ChoiceField label="When do you need it?" choices={untilChoices} value={until} onChange={setUntil} />
      <TextField label="Shelter" value={name} onChange={setName} placeholder="Night shelter, Kashmere Gate" maxLength={80} />
      <PlaceField label="Where is it?" place={place} onChange={setPlace} />
      <Problem problem={action.problem} />
      <Do name="post" action={action} onClick={send} disabled={Boolean(missing || action.busy)}>
        {missing ? `Please add ${missing}` : "Ask for this"}
      </Do>
      <button type="button" className="quiet" onClick={onCancel}>
        Back
      </button>
    </div>
  );
}
