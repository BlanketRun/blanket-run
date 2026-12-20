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

The bundle is still held by this run; the run is still CLAIMED; the run is listed in
`need.incoming`. (That the 20 minutes are not over is checked just before. If someone took the
bundle over, the first check refuses.) The last check closes a small hole: if the Lambda dies after it
saved the run but before it listed it on the need, that run must not go on the road, because a
reroute would never find it.

### A lost NeedChanged event is sent again by the volunteer's own app

If the Lambda dies after the need is filled but before the event is sent, nobody is rerouted.
`GET /runs/mine` looks at the need of each active run and sends the event again when that need is
no longer open. Rerouting twice is harmless: every move is conditional on the run still being where
we read it.

### Python 3.12, not 3.13

`sam build` needs the same Python version on the computer that builds. This one has 3.12.

## 17 December 2026 - while writing the rules

### A claim is refused only if the shelter has already received what is in the bundle

It is not refused because someone else is on the way: they may never arrive. If both arrive, the
first one fills the need and the reroute sends the second one on. The suggestions do count runs on
the way, so the app does not offer two bundles for one gap.

### Urgency counts 1, 2, 4, 8

Low, medium, high, critical. Each step doubles. So one step of urgency is worth about half the
distance, and a stale need (halved) counts like a need one step less urgent.

### A delivery to a need that was closed a moment ago still counts

For about a second, a run can still point to a need that has just closed. If the volunteer enters
the right code in that second, the coordinator has handed it over, so the blankets are in the
shelter. The count must say what is true.

### Who is moved first in a reroute

Runs that are already carrying a bundle, then the rest, oldest first. Cancelling a run that has not
picked up yet costs nobody a trip.

### A volunteer may also bring a bundle back without being asked

Otherwise a bundle is stuck on the road for ever when the volunteer cannot finish.

### When boto3 repeats our own write

If the answer to a write is lost, boto3 sends it again. The repeat of a successful claim is refused,
because the bundle is taken, by this very claim. So after a refusal we look at the run id on the
bundle. If it is ours, we won.

### How we test races

moto does one thing at a time, so it cannot show a real race. Instead a test gives a request the old
copy it would have read in a race (`stale`), or changes something right before its write
(`just_before`). The write must then be refused. This proves the logic of the conditions. That
DynamoDB checks a condition and writes in one step is a promise of AWS, and `tools/prove.py`
against the deployed API is the test for it.

Those are the races we thought of. For the others, `tests/interleave.py` runs two requests at the
same time, stops each before every database call, and plays every order of those calls with up to two
switches between them. After each order the books must balance (`tests/books.py`). They are checked
before anyone's app looks again, because `GET /runs/mine` repairs lost events and would hide a mistake.

## 17 December 2026 - handlers, API and permissions

### Permissions are tested, because moto does not check them

A missing permission would only show after a deploy. So the tests read the policies from
template.yaml and refuse every call that the running Lambda's own policy does not allow. One more
test goes the other way: a policy may not allow anything that the code never does.

### A missing AuthMode setting means closed

The demo headers are believed only if `AUTH_MODE` is exactly `demo`. Without the setting, the code
wants checked claims, and nobody gets in.

### Countdowns are counted by the server

Answers carry `secondsLeft`. A phone with a wrong clock would otherwise show a wrong countdown.

### The live board does not say who is on the road

Everyone who is signed in sees the runs, but only the coordinator of the need sees the volunteer.

### No DLQ for the reroute Lambda

Lambda tries a failed event again twice. If it still fails, the volunteer's app sends the event
again with its next look at `GET /runs/mine`. A queue for dead events would need someone to watch it.

## 17 December 2026 - local tools and the proof

### The local API answers one request at a time

moto does not promise that a conditional write is atomic when two threads use it at once. So a
lock lets one request through at a time, and a local pass checks our logic, not real parallel
requests. The README says so next to the result.

### How the proof tells "throttled" from "our answer"

Every answer from our code has the header `X-Blanket-Run`. An answer without it came from API
Gateway: 429 for its own limit, or a plain 500 when Lambda has no free copy. Only those are sent
again. A request that got no answer at all is never sent again, because our code may have run; it
counts as a failure.

### The proof warms up first

It sends 100 claims for a bundle that does not exist. They change nothing, but the connections are
open and the Lambdas are awake when the real 100 arrive. Otherwise slow starts would spread them
out and make the test easier than it looks.

### The proof was made to fail before it was believed

We ran it against two broken copies: one where a claim ignores that the bundle is taken, and one
that writes a second delivery row. It failed both.

## 17 December 2026 - the web app

### The look: a blanket on the loom

Each need is a strip of cloth. Woven means arrived, running stitches mean on the way, bare threads
mean still missing. Four colours, each with one job: marigold for what to do and what is on the
way, red for missing and urgent, green for arrived, indigo for the ground. Nothing is said by colour
alone: every state also has its own pattern and its words. Dark ground and large type, because it is
read outdoors at night.

### The server's copy always wins

After a claim, the run may be missing from the list for a moment. The app keeps it on screen until
the server lists it. From then on only the server's copy is shown, because a local copy on top would
hide a reroute. `web/src/logic.js` has this rule and `npm test` checks it.

### A slow old answer must not cover a newer one

The app numbers its requests and drops an answer that is older than the last one it asked for.

### Each browser tab can be another person

The role is kept per tab, so three windows can show three roles side by side in the demo.
`?role=volunteer&name=Ravi` in the address signs in directly.

### A list of areas instead of a map

Without a map, a shelter's place comes from a short list of areas (`web/src/places.js`) or from the
phone's own position. The map will replace the list.

## 18 December 2026 - a second opinion on the races

### The same tests also run on DynamoDB Local

moto is an open-source imitation of DynamoDB. DynamoDB Local is Amazon's own offline
version: it checks our expressions by Amazon's rules and takes requests in parallel. One setting
(`AWS_ENDPOINT_URL_DYNAMODB`) sends the tests there. They refuse any address that is not on this
computer, and they delete only our own five tables.

`tests/test_parallel.py` is the hardest case we could build: 100 volunteers all read "this bundle is
free", and only then may anyone write. On moto each database call takes a lock, because that is what
DynamoDB promises. On DynamoDB Local there is no lock, and Amazon's program decides who wins.

Result on 18 December 2026, version 3.3.2: every test that does not look inside moto passed. One winner,
99 refused; one code sent 10 times counted once.

What it still does not show: DynamoDB Local never reports a `TransactionConflict`. Our code for that
error is only tested with a faked one. The proof against the deployed API stays the test that counts.

## 18 December 2026 - real sign-in

### What we looked up first

Knowledge about Cognito gets old, so these were read in AWS's documents and tools on 18 December 2026:

- **Which token.** A Cognito authorizer on a route without scopes wants the **ID token**, not the access
  token ([docs](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-enable-cognito-user-pool.html)).
- **Which header.** `Authorization`. The docs never say if the word "Bearer" belongs in front. Two examples
  by AWS send the token alone ([article](https://aws.amazon.com/blogs/compute/authorizing-access-through-a-proxy-resource-to-amazon-api-gateway-and-aws-lambda-using-amazon-cognito-user-pools/),
  [workshop](https://github.com/aws-samples/aws-serverless-webapp-workshop)), so we do the same.
- **The first sign-in of an invited person.** The account is in the state `FORCE_CHANGE_PASSWORD`. The
  password from the email is accepted, but instead of tokens Cognito answers `NEW_PASSWORD_REQUIRED`, and
  only the new password brings the tokens. The emailed password works for 7 days.
- **Can SAM switch the authorizer by a parameter?** Not by itself. We asked SAM's own translator: an `!If`
  gives "DefaultAuthorizer is not a string", and a `!Ref` can only name an authorizer, not switch it off. With
  a second transform, `AWS::LanguageExtensions`, it works, at least in the copy inside the SAM CLI. Then one
  parameter opens all 19 routes. That is exactly what we do not want on AWS, so we do not use it.

### On AWS sign-in is always on, and `AuthMode` is gone

The plan was to let the parameter `AuthMode` default to `cognito`. A default only counts for a new stack.
An update keeps the old value of every parameter, and `samconfig.toml` may name it too, so a stack from
before would have stayed on `demo` without a word. Behind the authorizer that means: every signed-in person
can be anyone, by adding a demo header. So the parameter is gone and the template says `cognito`.

The code has a second lock. Demo sign-in needs `AUTH_MODE=demo` **and** a place that is not AWS: Lambda sets
`AWS_LAMBDA_FUNCTION_NAME` itself, and nobody can change it.

### The tests now sign in like on AWS

Before, they used the demo headers, where the id of a person is also the name. That hides mistakes. Now every
test sends what API Gateway hands to a Lambda: the claims of a token, with an id, a name and an email that
differ. Only the tests of the local API use the demo headers.

### The gateway's own "no" is written out

A request without a token never reaches our code, so API Gateway has to answer it in our shape and with the
CORS header, or a browser hides the answer from the web app. Its docs say that most refusals fall back to
`DEFAULT_4XX`, but for `UNAUTHORIZED` they do not say so. So that one has its own entry.

### Names for people, ids for the rules

The rules compare ids, so two people called Ravi are still two people. Answers show names only. The name comes
from the token: `name`, or else the part of the email before the @. It is copied onto the need and the run
when they are made, like the place names.

It is also written on the bundle, next to `claimedBy`, because the organiser's screen shows who is coming to
pick it up. The condition of the claim did not change. And the run keeps the name of the shelter's
coordinator: at the door, a volunteer has to know whom to ask for the code.

The helper of the tests checks every answer of every request: it may not hold the id or the email of anyone.

### Who sees names

One rule for the whole API: **coordinators and organisers see names, a volunteer sees them on their own runs,
and nobody sees them on the live board.**

Limiting only the audit trail would have been worth nothing. `GET /bundles` and `GET /runs/{runId}` are open
to everyone who is signed in, and they said who claimed what as well. So there the names are left out for
volunteers and donors.

### A name is for reading, not for deciding

By default, Cognito lets a signed-in person change their own `name` through its API (our app has no button for
it). So no rule looks at a name, and the audit trail also keeps the account id in the table. To close it,
set `WriteAttributes` on the app client; we left the client as it was.

### Old rows have no names

After an update, the needs, bundles and runs of the demo are still in the tables. They are shown without a
name, not with an error.

### The tools have their own way in

`seed.py` and `prove.py` have no browser, so they cannot do the web app's sign-in (SRP, where the password
never leaves the phone). The template has a second app client for them, `ToolsClient`. It only knows
`ADMIN_USER_PASSWORD_AUTH`: that call needs the password **and** AWS credentials of our account, so a web page
cannot use it. The web app's client did not change.

### Invitations ask for an email by name

Cognito's default for an invitation is an SMS. Our accounts have no phone number, so nobody would ever hear
from us. `invite.py` asks for email. Running it again for someone who never signed in sends the email again.

### Emails are always in small letters

For this user pool `Ravi@` and `ravi@` are two people. That is Cognito's default, and it can never be changed
on a pool that exists. A phone likes to write the first letter as a capital. So the tools and the web app both
turn an email into small letters before Cognito sees it.

### Passwords are typed, never given as an option

An option on the command line stays in the history of the shell. So `invite.py` asks for passwords and does not
show them. `--ask-password` is also the way out for someone who forgot theirs: there is no "forgot password" in
the app yet, and a new account would lose their runs and needs.

The demo accounts are at `example.com`, which belongs to nobody, so no email can reach a stranger.

### The pass rule for the proof on a signed-in API (fixed before the first run)

The rule of 17 December stays as it is. Two things are added for a deployed stack:

- The 100 volunteers are 100 accounts, each signed in with its own token. They are made for this run and
  deleted at the end, also if the run fails half way.
- "The bundle is held by the volunteer who got the `200`" is checked by the run id and the name on the bundle,
  because no answer shows the id of a person any more.

4. The API is closed. Every route of `template.yaml` is asked in three ways by someone who is not signed in:
   - without a token, with only the demo headers, and with a token we made ourselves. Every one of these
     requests is refused with 401 or 403, and the answer comes from API Gateway, not from our code
   - without a token the refusal is exactly `401 SIGN_IN`, as JSON and with the CORS header, so the web app
     can read it
   - the browser's first question (`OPTIONS`) needs no token: 200 on every path, and it allows the header
     `Authorization`

The local API has demo sign-in, so there part 4 is not asked.

### How the proof makes 100 people, and gets rid of them

It creates 102 accounts (100 volunteers, a coordinator, an organiser) with random passwords that only exist in
the memory of that run, and signs each of them in. No email is sent. At the end it deletes every account it
may have made, not only those it knows about: an answer can get lost. This also happens when the run breaks
or someone presses Ctrl+C. While it deletes, Ctrl+C has to wait and says so: stopping there would leave
accounts behind without a word. If the program is killed, nobody is left to delete them; then
`--clean-up` does it. The addresses are at `proof.example.com`, which belongs to nobody, so the clean-up can
never hit a real person.

**What it costs.** On 18 December 2026 Cognito counted 10,000 active people per month for free, and an account that is
created counts as one, so deleting it probably does not help. A run is 102. That is about 98 runs per month
for free, and 0.015 dollars for each person after that.

### When boto3 repeats a request to make an account

If the answer gets lost, boto3 asks again, and Cognito says that the account exists. It does, because the first
request made it. So "already exists" is not an error here. It is the same idea as for a lost answer of the
database.

### The tools were only tested against a stand-in

The tests run the seed and the proof against moto's Cognito, which signs real tokens, and a small gateway of our
own that checks them. So they show that the tools work, not that AWS agrees. One thing moto is stricter about
than Cognito: it stumbles when several threads make accounts at once, so there the calls wait for each other.

### The library for signing in: `amazon-cognito-identity-js`, version 10.0.3 exactly

Two libraries by AWS can do this without Cognito's own sign-in page. On 18 December 2026 we compared them:

| | `amazon-cognito-identity-js` 10.0.3 | `aws-amplify` 6.22.3 |
|---|---|---|
| Comes with | 13 packages, 4 MB | 96 packages, 101 MB |
| In the page, compressed | 25 kB | 37 kB |
| Age | rewritten, [announced by AWS on 14 December 2026](https://aws.amazon.com/about-aws/whats-new/2026/12/cognito-js-sdk-v10/) | years of use |

Both did the same against a stand-in for Cognito that checks the password proof (SRP): the same answers, the
same calls, and 800 of 800 sign-ins each. We took the small one. AWS made it for exactly this, it renews a
token some minutes before its end by itself, and it keeps the old one if that fails.

The risk is its age, so the version is pinned without a `^`. The way out is short: Amplify has the same method
names, and only `web/src/session.js` knows the library.

### The page waits under the sign-in screen

When a sign-in runs out, the page is not removed. It stays underneath, cannot be touched, and is still there
after signing in again, with a half-filled form and the same scroll position. If someone else signs in there, they get a new
page. A request that was waiting is never sent in the name of another person.

A 401 means that nothing was done, so the app renews the token once and sends the request again, also a POST.
No connection is not a 401: then nobody is signed out.

Every request belongs to one visit, from one sign-in screen to the next. When that visit is over, a late
answer changes nothing any more: it cannot open the page again, cannot close the page of someone who has just
signed in, and the request is never sent again in another name. Without this, an API that refuses tokens
which Cognito still renews made the sign-in screen come and go many times a second.

### Each browser tab is still its own person

Three windows can show three roles, as before. Each tab keeps its own tokens. The browser keeps one copy, of
the last sign-in, and a new tab starts with that. Signing out ends that sign-in in every tab that has a copy
of it, and in no other tab: the tab that signs out says which sign-in has ended, and a sign-in is known by its
refresh token.

The library can sync tabs by itself, but that is made for tabs that share one person. With one person per tab it made
Ravi's tab look signed out for a second when Omar signed in next door. Only a test in a real browser with three windows
showed it. So the sync is off, and `storageOfThisTab` does the one thing we need.

The first version of `storageOfThisTab` was wrong in two ways, and a second reader found both. A new tab
copied the tokens of everyone, so Asha signing out could throw Omar out. And it guessed which sign-in had ended
from the browser's copy, so with two sign-ins of the same person the wrong window closed.

### A page without its user pool does not offer the demo

If the API is not on this computer and the user pool is missing from the settings, the page says which setting is
missing. Otherwise a forgotten setting would show the role picker on the public page, and every request would fail.
The other way round too: with a user pool, the address of the API has to be given. The local API knows no
accounts, so falling back to it would end in a sign-in screen that comes back for ever.

### The screen for "no role" has one button

It says "Your account has no role yet. Ask an organiser." and nothing else, but there is a button to sign
out. Without it, someone who used the wrong account would be stuck.

### Donors see the live board

The user pool has a group for donors, but the app has no screen for them. They see the live board, which the API
already allowed.

## 19 December 2026 - reading a need from a message

Shelters already send their needs on WhatsApp, in Hinglish. Typing that into a form again is the step that
gets skipped at 11 pm. So the form can be filled in from the message.

**A draft, never a post.** `POST /needs/draft` stores nothing. The coordinator sees the form filled in and
posts it as before, through the same checks. A wrong guess costs a look, not a wrong delivery.

**Rules, not a model, for now.** The plan was Amazon Bedrock. This account gets "Operation not allowed" for
every model, so the rules came first. They also have real upsides: every answer can be explained, they run in
a millisecond and cost nothing. The answer has the same shape whichever reads the message, so Bedrock can be
put behind it later.

**Say what is unsure.** Each field is sure, `check` (a guess: "sweaters" became jackets) or `missing`. An
item we do not carry ("gloves") is named, not swapped for another. A shelter the coordinator named before
keeps that name, so the board does not show one shelter twice.

**Measured.** tests/intake_cases.py holds messages with the draft a careful person would make. Cases the rules
get wrong stay in, marked as known limits, so the score is honest. A second set was written after the rules
were frozen.

## 20 December 2026 - a need that asks for less reroutes at once

A coordinator posts 60 blankets, three volunteers claim 30, 20 and 10, and then she lowers it to 20. Until
now the need stayed OPEN, so nobody was told and 40 extra blankets arrived. Only a need that became FILLED
or CLOSED rerouted.

**Write first, then announce.** `PATCH /needs/{needId}` writes the change, then puts one NeedChanged event
on the bus, exactly as filling and closing already did. The same reroute Lambda does the work, and it reuses
the same `_move`, so there is one place where a run changes shelter.

**The table decides, not the event.** `reroute_need` reads the need again and looks at its status there. An
event can arrive late: for a need that has filled since, the full reroute runs, and a run already on the road
is moved too. An event that arrives after the coordinator raised the number back finds no surplus and does
nothing. The status in the event is only for reading in a log.

**Lowered to what has arrived is not a lower.** `needs.change` turns that into FILLED before it writes, so it
takes the older path and announces FILLED. "Fewer" only ever means: the shelter still needs something.

**Only what is not needed at all.** Per item type, every type a run carries must fit inside that type's
surplus, counted again after each move. A type the shelter no longer asks for is surplus in full. A bundle of
30 for a gap of 20 keeps going: we do not split bundles, and 30 at the door beats 0.

**Only claims, latest first.** A volunteer already carrying a bundle keeps going: they have travelled, the
shelter still wants something, and a lower must never ask for a bundle back. Of the claims, the latest one is
moved first: that volunteer has waited least. A claim that ran out does not count as being on the way, or the
surplus would look bigger than it is and a bundle the shelter still needs would be moved.

**Its own words.** `reroutedFrom.because` is FILLED, CLOSED or LOWERED, and the end reason is NEED_LOWERED.
"Kashmere Gate needs fewer of these now" - not "is full now", which would be untrue, and not "blankets",
which would be untrue of a bundle of jackets. A test reads `WHY_LEFT` out of `web/src/words.js`, so a new
reason cannot ship without words.

**Only when something went down.** An amount lowered or a type removed announces; confirming a need, or
changing its urgency or its time, does not. A new AWS account runs about ten Lambdas at once, and a reroute
per edit would spend them on needs where nothing moves.

**A lost event falls back to what we did before.** `GET /runs/mine` sends a lost NeedChanged again only for a
need that has left OPEN, never for one that was only lowered. Every volunteer's app asks every four seconds,
and each answer would otherwise start a reroute of every lowered need. The cost of losing one is what the
README said until today: the surplus runs keep going, and they are rerouted when the shelter fills.

**Two reroutes of one need at once.** The need is read again before each move, and the move itself is still
conditional on the run's own status and shelter. So two reroutes that look at the same list pick the same run
and collide on it; one wins and the other reads again. What is left is this: a reroute that picked its first
run from the list as it was before another's move can move one run too many. Then the shelter shows a
shortfall, the suggestions offer it a bundle again, and no count is wrong - a bundle is never on two lists,
and nobody is cancelled or sent back by it. A version on the need that every change to its list bumps would
close that window; it would also make every claim and every delivery write that attribute, and tonight the
shortfall is the cheaper mistake.
