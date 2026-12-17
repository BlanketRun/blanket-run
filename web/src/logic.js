// Small rules of the screen, without React, so they can be tested with "npm test".

/**
 * The server's list, plus something this phone has just added, until the server lists it too.
 *
 * Right after a claim the list can be a moment behind. From the moment the server lists the item,
 * only the server's copy counts: a local copy that stays on top would hide a reroute.
 */
export function withJustAdded(list, added, idField) {
  if (!added || list.some((item) => item[idField] === added[idField])) return list;
  return [added, ...list];
}

/** Seconds left now, when the server said `secondsLeft` at `receivedAt` (milliseconds). */
export function secondsLeftNow(secondsLeft, receivedAt, now) {
  return Math.max(0, Math.round(secondsLeft - (now - receivedAt) / 1000));
}

/** Runs that got another shelter, or have to come back, since we last looked. */
export function newsInRuns(before, after) {
  const old = new Map(before.map((run) => [run.runId, run]));
  return after.filter((run) => {
    const was = old.get(run.runId);
    if (!was) return false;
    return was.needId !== run.needId || (was.status !== run.status && ["RETURNING", "CANCELLED"].includes(run.status));
  });
}

export const isActive = (run) =>
  run.status === "IN_TRANSIT" || run.status === "RETURNING" || (run.status === "CLAIMED" && !run.expired);

/** The most urgent need first; if equal, the one that is due first. */
const URGENCY_ORDER = ["critical", "high", "medium", "low"];
export function byUrgency(a, b) {
  return (
    URGENCY_ORDER.indexOf(a.urgency) - URGENCY_ORDER.indexOf(b.urgency) || a.needBy.localeCompare(b.needBy)
  );
}

/** {blanket: 20} + {blanket: 5, jacket: 2} = {blanket: 25, jacket: 2} */
export function addItems(total, items) {
  const sum = { ...total };
  for (const [kind, count] of Object.entries(items)) sum[kind] = (sum[kind] ?? 0) + count;
  return sum;
}
