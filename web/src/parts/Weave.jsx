import { itemName } from "../words.js";

/**
 * One kind of item of a need, drawn as a strip of blanket on the loom:
 * woven cloth has arrived, running stitches are on the way, bare threads are still missing.
 */
export default function Weave({ kind, asked, arrived, onTheWay, missing }) {
  const parts = [
    ["arrived", arrived, "arrived"],
    ["coming", onTheWay, "on the way"],
    ["missing", missing, "missing"],
  ];
  return (
    <div className="weave">
      <p className="asked">
        <b>{asked}</b> {itemName(kind, asked)}
      </p>
      <div className="strip" aria-hidden="true">
        {parts.map(([name, count]) => (
          <i key={name} className={name} style={{ flexGrow: count }} />
        ))}
      </div>
      <ul className="key">
        {parts.map(([name, count, words]) => (
          <li key={name} className={count ? name : "none"}>
            <b>{count}</b> {words}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function NeedStrips({ need }) {
  return Object.entries(need.progress).map(([kind, numbers]) => <Weave key={kind} kind={kind} {...numbers} />);
}
