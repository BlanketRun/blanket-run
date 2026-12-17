import { get } from "../api.js";
import { addItems, byUrgency } from "../logic.js";
import { Freshness, Route, Urgency } from "../parts/bits.jsx";
import { NeedStrips } from "../parts/Weave.jsx";
import { useLive } from "../useLive.js";
import { itemsText, timeText } from "../words.js";

const DOING = { CLAIMED: "Going to pick it up", IN_TRANSIT: "On the road", RETURNING: "Coming back to the drop point" };

/** The live board: the same for everyone, and nobody's name on it. */
export default function Board() {
  const live = useLive(async () => {
    const [{ needs }, { runs }] = await Promise.all([get("/needs"), get("/runs/active")]);
    return { needs: needs.sort(byUrgency), runs };
  });
  if (live.data === null) return live.problem ? <Freshness live={live} /> : <p className="hint">Loading the board…</p>;

  const { needs, runs } = live.data;
  const missing = needs.reduce((sum, need) => {
    return addItems(sum, Object.fromEntries(Object.entries(need.progress).map(([kind, n]) => [kind, n.missing])));
  }, {});
  const anyMissing = Object.values(missing).some(Boolean);
  return (
    <>
      <Freshness live={live} />
      <h1>Tonight</h1>
      <p className="lead">
        {anyMissing ? (
          <>
            Nobody is bringing <b>{itemsText(missing)}</b> yet.
          </>
        ) : needs.length ? (
          "Everything the shelters asked for is on its way."
        ) : (
          "No shelter is asking for anything right now."
        )}
      </p>
      {needs.map((need) => (
        <article key={need.needId} className="blanket small">
          <p className="line">
            <Urgency level={need.urgency} />
            <span>by {timeText(need.needBy)}</span>
          </p>
          <h2>{need.shelterName}</h2>
          <NeedStrips need={need} />
        </article>
      ))}

      <h2>On the road now</h2>
      {runs.length === 0 && <p className="hint">No run is under way.</p>}
      <ul className="runs">
        {runs.map((run) => (
          <li key={run.runId}>
            <p className="line">
              <b>{itemsText(run.items)}</b>
              <span>{DOING[run.status]}</span>
            </p>
            <Route from={run.dropPoint} to={run.status === "RETURNING" ? run.dropPoint : run.shelter} />
            {run.reroutedFrom && run.status !== "RETURNING" && <p className="hint">First went to {run.reroutedFrom.name}</p>}
          </li>
        ))}
      </ul>
    </>
  );
}
