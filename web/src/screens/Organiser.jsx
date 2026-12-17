import { useEffect, useState } from "react";

import { get, post } from "../api.js";
import { addItems, secondsLeftNow, withJustAdded } from "../logic.js";
import { Do, Freshness, Problem, useAction } from "../parts/bits.jsx";
import { ItemsField, PlaceField, TextField } from "../parts/fields.jsx";
import { useLive, useNow } from "../useLive.js";
import { itemsText, minutesText, timeText } from "../words.js";

const GROUPS = [
  ["ready", "Ready to go"],
  ["claimed", "Claimed, waiting for pickup"],
  ["road", "On the road"],
  ["delivered", "Delivered"],
];

/** A claim that ran out is ready again, even if the server has not tidied it up yet. */
function groupOf(bundle) {
  if (bundle.claimable) return "ready";
  return { RESERVED: "claimed", IN_TRANSIT: "road", DELIVERED: "delivered" }[bundle.status];
}

export default function Organiser() {
  const [logging, setLogging] = useState(false);
  const [justLogged, setJustLogged] = useState(null);
  const live = useLive(async () =>
    (await get("/bundles")).bundles.map((bundle) => ({ ...bundle, receivedAt: Date.now() })),
  );

  useEffect(() => {
    if (justLogged && live.data?.some((bundle) => bundle.bundleId === justLogged.bundleId)) setJustLogged(null);
  }, [live.data, justLogged]);

  if (live.data === null) return live.problem ? <Freshness live={live} /> : <p className="hint">Counting the stock…</p>;
  const bundles = withJustAdded(live.data, justLogged, "bundleId");

  if (logging) {
    return (
      <LogBundle
        last={bundles[0]}
        onCancel={() => setLogging(false)}
        onLogged={(bundle) => {
          setJustLogged(bundle);
          setLogging(false);
          window.scrollTo({ top: 0 });
          live.refresh();
        }}
      />
    );
  }
  return (
    <>
      <Freshness live={live} />
      <h1>Stock at the drop points</h1>
      <button type="button" className="do" onClick={() => setLogging(true)}>
        Log a new bundle
      </button>
      {GROUPS.map(([key, title]) => (
        <Group key={key} title={title} name={key} bundles={bundles.filter((bundle) => groupOf(bundle) === key)} />
      ))}
    </>
  );
}

function Group({ name, title, bundles }) {
  const total = bundles.reduce((sum, bundle) => addItems(sum, bundle.items), {});
  return (
    <section className={`stock ${name}`}>
      <h2>
        {title} <b>{bundles.length}</b>
      </h2>
      {bundles.length === 0 ? (
        <p className="hint">No bundles here.</p>
      ) : (
        <>
          <p className="hint">Together: {itemsText(total)}</p>
          <ul>
            {bundles.slice(0, name === "delivered" ? 5 : 30).map((bundle) => (
              <Bundle key={bundle.bundleId} bundle={bundle} group={name} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Bundle({ bundle, group }) {
  return (
    <li>
      <b>{itemsText(bundle.items)}</b>
      <span>{bundle.dropPointName}</span>
      {group === "claimed" && <Waiting bundle={bundle} />}
      {group === "road" && <span>Left at {timeText(bundle.updatedAt)} with {bundle.claimedByName ?? "a volunteer"}</span>}
      {group === "delivered" && <span>Arrived at {timeText(bundle.updatedAt)}</span>}
    </li>
  );
}

function Waiting({ bundle }) {
  const left = secondsLeftNow(bundle.secondsLeft, bundle.receivedAt, useNow());
  return (
    <span>
      {bundle.claimedByName ?? "A volunteer"} has {minutesText(left)} left to pick it up
    </span>
  );
}

function LogBundle({ last, onLogged, onCancel }) {
  const action = useAction();
  const [name, setName] = useState(last?.dropPointName ?? "");
  const [place, setPlace] = useState(last ? { name: "same", lat: last.lat, lng: last.lng } : null);
  const [items, setItems] = useState({});

  const missing = !Object.values(items).some(Boolean) ? "at least one item" : !name.trim() ? "the drop point's name" : !place ? "the area" : "";
  const send = () =>
    action.run("log", async () => {
      const body = { dropPointName: name, lat: place.lat, lng: place.lng, items };
      onLogged({ ...(await post("/bundles", body)).bundle, receivedAt: Date.now() });
    });
  return (
    <div className="form">
      <h1>What is in the bundle?</h1>
      <p className="hint">One bundle is what one person can carry. It always travels as a whole.</p>
      <ItemsField label="How many?" items={items} onChange={setItems} />
      <TextField label="Drop point" value={name} onChange={setName} placeholder="Lajpat Nagar community hall" maxLength={80} />
      <PlaceField label="Where is it?" place={place} onChange={setPlace} />
      <Problem problem={action.problem} />
      <Do name="log" action={action} onClick={send} disabled={Boolean(missing || action.busy)}>
        {missing ? `Please add ${missing}` : "Add it to the stock"}
      </Do>
      <button type="button" className="quiet" onClick={onCancel}>
        Back
      </button>
    </div>
  );
}
