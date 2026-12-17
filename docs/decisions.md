# Decisions

Each entry: what we decided, and why. Newest entries at the end.

## 17 December 2026 - before the first line of code

### The pass rule for the proof (fixed before any run)

`tools/prove.py` passes only if **all** of these are true. Nothing is rounded and nothing is
"close enough".

1. 100 different volunteers claim one bundle at the same moment:
   - exactly 1 answer is `200`
   - exactly 99 answers are `409 BUNDLE_TAKEN`
   - the bundle's audit trail holds exactly 1 `CLAIMED` row and exactly 99 `CLAIM_REJECTED` rows
   - the bundle is held by the volunteer who got the `200`
2. The same correct code is sent 10 times at the same moment:
   - all 10 answers are `200`, exactly 1 of them with `alreadyConfirmed: false`
   - the need's `delivered` count went up by the bundle once, not more
   - the audit trails hold exactly 1 delivery row for the bundle and 1 for the need
3. A request that was throttled before it reached our code is sent again, and the report says how
   many there were. Any other unexpected answer is a failure; it is never sent again.

### The claim condition is not the one in the design doc

The design doc says `status = AVAILABLE OR claimExpiresAt < now`. That is wrong. Twenty minutes
after a claim, a bundle that is already on the road, or already delivered, also has an old
`claimExpiresAt`, so it could be claimed again. We use:

`attribute_exists(bundleId) AND (status = AVAILABLE OR (status = RESERVED AND claimExpiresAt < now))`

Pickup also removes `claimExpiresAt`, so there are two reasons it cannot happen.

### Fields we added to Needs

`shelterName`, `lat`, `lng`: the score divides by the distance, so a need must know where it is.
`confirmedAt`: the score is halved when the coordinator has not confirmed the need for 3 hours.
`updatedAt` cannot tell us that, because it also moves when a delivery arrives.

### `needBy` always has a value

`needBy` is the sort key of the `byStatus` index. DynamoDB leaves an item out of an index when the
key is missing, so a need without it would never show on the board. If the coordinator gives none,
it is 12 hours from now.

### A need that has left OPEN never opens again

FILLED and CLOSED are final. To ask for more, post a new need. This is what makes guarantee 4
simple: after the one write that leaves OPEN nothing can join `incoming`, so the list we reroute
from is complete.

### Taking over an expired claim also closes the old run

Otherwise the first volunteer's run would stay "on the way" at the shelter for ever if the timer
was lost.

### Pickup checks three things in one transaction

The bundle is still held by this run and the claim has not expired; the run is still CLAIMED; the
run is listed in `need.incoming`. The last check closes a small hole: if the Lambda dies after it
saved the run but before it listed it on the need, that run must not go on the road, because a
reroute would never find it.

### A lost NeedChanged event is sent again by the volunteer's own app

If the Lambda dies after the need is filled but before the event is sent, nobody is rerouted.
`GET /runs/mine` looks at the need of each active run and sends the event again when that need is
no longer open. Rerouting twice is harmless: every move is conditional on the run still being where
we read it.

### Python 3.12, not 3.13

`sam build` needs the same Python version on the computer that builds. This one has 3.12.
