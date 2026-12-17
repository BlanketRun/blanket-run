# Blanket Run

Blanket Run takes donated blankets and jackets from collection points to the night shelters that need
them tonight. A shelter says what is missing. A drop point logs what it has. A volunteer gets the best
run, picks the bundle up and hands it over with a 4-digit code.

Our entry for Winter Hacks, December 2026. The hard part, in the words of the brief:

> Keeping stock accurate when two volunteers claim the same bundle or a shelter's needs change mid-route.

**Status:** everything below works on a laptop against a simulated AWS. **It has not run on real AWS yet.**
See [What works and what does not](#what-works-and-what-does-not).

## How it works

```mermaid
flowchart LR
  web[Web app] --> api[API Gateway] --> L[6 Lambdas, one per area]
  L --> db[(DynamoDB: needs, bundles, runs, deliveries, audit)]
  L -- need is full or closed --> bus[EventBridge] --> reroute[Reroute Lambda] --> db
  L -- one timer per claim --> timer[EventBridge Scheduler] --> expire[Expire Lambda] --> db
```

The database decides, not the app. Every write says what it expects to find. If that is no longer true,
nothing is written, and the code reads again.

| What we promise | How it is kept | Code |
|---|---|---|
| **One winner per bundle** | A claim is one conditional update. The bundle must be free, or its claim must have run out. | `claims.py`, `_reserve` |
| **20 minutes to pick up** | The time limit is part of that condition. A timer only tidies up, and cannot free a bundle that someone else holds by then. | `runs.py`, `expire` |
| **A delivery counts once** | Run, bundle, the shelter's count, the delivery and the audit rows change in one transaction, or not at all. | `deliveries.py`, `_delivery` |
| **No run is left heading to a full shelter** | A run gets on a need's list only while the need is open. When the need is full or closed, every run on the list is moved, cancelled or asked to come back. | `reroute.py` |
| **The code proves the handover** | Only the coordinator who posted the need sees it. Five wrong tries lock it. | `deliveries.py`, `confirm` |

All of these are in `src/blanket/`. Why things are the way they are is in [docs/decisions.md](docs/decisions.md).

## Run it on your computer

You need Python 3.12 and Node 22.12 or newer. No AWS account.

macOS and Linux:

```
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python tools/local_api.py --seed
```

Windows (PowerShell):

```
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python tools/local_api.py --seed
```

The API is now on http://localhost:8000 with a few shelters and bundles. In a second window:

```
cd web
npm install
npm run dev
```

Open these three next to each other, one per person:

- http://localhost:5173/?role=volunteer&name=Ravi
- http://localhost:5173/?role=coordinator&name=Asha
- http://localhost:5173/?role=organiser&name=Omar

`python tools/local_api.py --seed --claim-ttl 60` makes a claim run out after 60 seconds instead of 20
minutes, which is handy for a demo. Stop it and the data is gone.

### Tests

With the Python environment switched on:

```
pytest
cfn-lint template.yaml
```

`pytest` takes a few minutes. `pytest -k "not interleavings and not parallel"` leaves out the two slowest
files. For the web app, in the folder `web`:

```
npm test
npm run build
```

### The proof

With the local API running:

```
python tools/prove.py --api http://localhost:8000
```

It sends 100 claims for one bundle at the same moment, and one correct code 10 times at the same moment.
The rule for a pass was written down in [docs/decisions.md](docs/decisions.md) before the first run. The
last local result is in [docs/results/prove-local.json](docs/results/prove-local.json): 1 x 200,
99 x 409, 1 `CLAIMED` and 99 `CLAIM_REJECTED` rows, one delivery counted.

**What a local pass does not show.** The local database (moto) is a simulation, and it does not promise
to be atomic when several requests really arrive at once. So the local API answers one request at a time,
and a local pass checks our logic only. The same command against the deployed API is the real test.

### A stricter check, optional

[DynamoDB Local](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.DownloadingAndRunning.html)
is Amazon's own offline version of the database. It needs Java. It has Amazon's rules and takes requests
in parallel, so `tests/test_parallel.py` can send 100 claims that really run side by side, after all 100
have read "this bundle is free". Download it, start it in its own folder, and run the tests against it:

```
java -Djava.library.path=./DynamoDBLocal_lib -jar DynamoDBLocal.jar -inMemory -sharedDb -port 8123
```

macOS and Linux:

```
AWS_ENDPOINT_URL_DYNAMODB=http://localhost:8123 pytest
```

Windows (PowerShell):

```
$env:AWS_ENDPOINT_URL_DYNAMODB="http://localhost:8123"; pytest
```

Tests that look inside moto are skipped there. All others passed on 18 December 2026 with version 3.3.2.

## Deploy it to AWS

**This can cost money.** DynamoDB on-demand, API Gateway and EventBridge charge per request. For a demo
that is little, and new AWS accounts start with credits, but it is not guaranteed to be zero.
Before you deploy, set an alarm in AWS Budgets. Close browser tabs you do not need: an open tab asks the
API every few seconds. After the judging, run `sam delete`.

You need the [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
and AWS credentials on this computer (install the AWS CLI and run `aws configure`).

```
sam build
sam deploy --guided
```

`sam build` needs Python 3.12, because the Lambdas use that version. What SAM will ask:

| Question | Answer |
|---|---|
| Stack Name | `blanket-run` |
| AWS Region | the one near you; nothing in the code depends on it |
| Parameter AuthMode | Enter (`demo`) |
| Parameter ClaimTtlSeconds | Enter (`1200`), or fewer seconds for a demo |
| Parameter AllowedOrigin | Enter (`*`), or the address of your web app |
| Confirm changes before deploy | `y` |
| Allow SAM CLI IAM role creation | Enter (yes) |
| Disable rollback | Enter (no) |
| *...Function has no authentication. Is this okay?* | **`y`, 19 times, once per route.** Just pressing Enter means no, and stops the deploy. It is true: sign-in is not switched on yet. |
| Save arguments to configuration file, file name, environment | Enter three times |
| Deploy this changeset? | `y` |

To skip the questions: `sam deploy --stack-name blanket-run --region YOUR-REGION --resolve-s3 --capabilities CAPABILITY_IAM`

At the end SAM prints `ApiUrl`. Use it for the rest:

```
python tools/seed.py --api https://....amazonaws.com/v1
```

**The web app.** Give it the address when you build it, then put the folder `web/dist` on any static
host, for example AWS Amplify Hosting ("deploy without Git").

macOS and Linux, in the folder `web`:

```
VITE_API_URL=https://....amazonaws.com/v1 npm run build
```

Windows (PowerShell), in the folder `web`:

```
$env:VITE_API_URL="https://....amazonaws.com/v1"; npm run build
```

### Run the proof against AWS

This is the test that counts, because here 100 requests really arrive at once.

```
python tools/prove.py --api https://....amazonaws.com/v1 --out docs/results/prove-aws.json
```

It needs a stack with `AuthMode=demo`, because it plays 100 different volunteers.

A new AWS account may run only a few Lambdas at the same time. Then AWS turns some requests away before
they reach our code. The tool sends only those again and says how many there were. See your limit with
`aws lambda get-account-settings`, and ask for more under Service Quotas if it is far below 100: the
proof is still valid with a low limit, but fewer requests really run side by side.

## What works and what does not

**Checked on a laptop:** all tests, the same tests on Amazon's DynamoDB Local with 100 claims in parallel,
`cfn-lint`, `sam validate --lint`, `sam build`, `npm run build`, the proof against the local API, and a
whole evening played in a browser with all three roles.

**Not checked: anything on real AWS.** Most likely to need a fix on the first deploy are things a
simulation cannot show: permissions (the tests compare each policy with the calls the code makes, but that
is our own check, not AWS), the timers, and the event bus. DynamoDB Local also never reports a
`TransactionConflict`, the error for two transactions on the same item; we only test that by faking it.
The Windows commands have not been tried on Windows either.

**Not built yet**, with the place where each one plugs in:

| Missing | Where it goes |
|---|---|
| Sign-in screens | `web/src/session.js` is the only file that knows who you are. In `template.yaml` the Cognito user pool and groups exist, and the `Auth` block is ready but commented out, with instructions. |
| Push messages (WebSocket) | `web/src/useLive.js` is the only place that asks the server on its own. On the server, listen on the event bus. |
| Map | Every place in the API has `lat` and `lng`. `Directions` in `web/src/parts/bits.jsx` opens the phone's map until then, and `web/src/places.js` is a short list of areas. |
| Hinglish or AI intake | Turn the message into the JSON of `POST /needs`. The checks in `src/blanket/validate.py` stay the same. |
| Donor receipts | The stream of the deliveries table is on and nothing reads it yet. |
| Hosting for the web app | Not in `template.yaml`. |

**Where it loses:**

- **In demo mode the code is not a secret.** Anyone can type the coordinator's name and read it. The code
  proves a handover only when sign-in is on.
- **No push.** A volunteer learns about a new shelter when the app is open, within a few seconds. With the
  phone in a pocket, they do not.
- **A lowered need does not reroute at once.** If a shelter lowers its need but still needs something,
  everyone on the way keeps going. They are rerouted when the need is full.
- **A reroute starts from the drop point.** We do not know where the volunteer is by then, and distances
  are straight lines, not roads.
- **A bundle moves as a whole.** A bundle of 25 for a gap of 5 delivers 25.
- **Suggestions are greedy.** Best pair first, then the next. That is quick and easy to explain, but not
  always the best plan for the whole city. All volunteers see the same best run.
- **One volunteer can claim many bundles.** Nothing limits it yet.
- **If a Lambda dies in the middle of a claim,** the bundle stays reserved until the 20 minutes are over,
  and the audit trail does not say why.
- **Made for one city.** The suggestions read all open needs and all free bundles each time.

## Where the code differs from our design documents

The two design PDFs were not in the repository when this was built, so this lists only what we know.

- **The claim condition.** The design says `status = AVAILABLE OR claimExpiresAt < now`. Twenty minutes
  after a claim, that would let a bundle be claimed again while it is on the road, or even after it was
  delivered. The code asks for `status = AVAILABLE OR (status = RESERVED AND claimExpiresAt < now)`.
- **More fields on a need.** `shelterName`, `lat`, `lng` and `confirmedAt`. Without them there is no
  distance, and no way to tell that a need is old news.

## What we chose where the plan was open

Always the simplest option that keeps the five promises. The reasons are in [docs/decisions.md](docs/decisions.md).

- A need that is full or closed never opens again. To ask for more, post a new one.
- A claim is refused if the shelter has already *received* what is in the bundle. It is not refused
  because someone else is on the way: they may never arrive.
- After the 20 minutes a pickup is refused, even if nobody else came. Claim again.
- In a reroute, runs that already carry a bundle are placed first.
- The right code counts even if the need was closed a moment before: the blankets are in the shelter.
- A volunteer may bring a bundle back without being asked.
- Urgency counts 1, 2, 4 and 8. The distance is from the drop point to the shelter, plus the way to the
  drop point if the volunteer shares their position.
- A need without a time gets one, 12 hours from now. Without it, it would never show on the board.
- Every success is a 200.

## The API

Errors look like `{"error": {"code", "message"}}`. In demo mode, send `X-Demo-User` (a name) and
`X-Demo-Role` (`coordinator`, `organiser`, `volunteer` or `donor`).

| | |
|---|---|
| `GET /needs` `?status=&mine=true`, `POST /needs`, `GET /needs/{id}`, `PATCH /needs/{id}` | the board; post, change or close a need. An empty `PATCH` means "still needed" |
| `GET /needs/{id}/incoming` | who is on the way, with the codes; only for the coordinator who posted it |
| `GET /bundles` `?status=`, `POST /bundles`, `GET /bundles/{id}` | stock at the drop points |
| `GET /runs/suggested` `?lat=&lng=` | best runs first, with the parts of the score |
| `GET /runs/mine`, `GET /runs/active`, `GET /runs/{id}` | my runs; everything on the road; one run |
| `POST /claims` `{bundleId, needId}` | 200, or 409 with the next-best run in `next` |
| `POST /runs/{id}/pickup`, `/release`, `/return` | picked up; cannot go after all; back at the drop point |
| `POST /runs/{id}/deliver` `{otp}` | hand over. The same code again is fine and changes nothing |
| `POST /runs/{id}/otp` | a new code, from the coordinator |
| `GET /audit/bundle/{id}`, `GET /audit/need/{id}` | everything that happened, in order |

## What is where

```
template.yaml      all of AWS: tables, API, Lambdas, one policy each, events, timers, sign-in
src/blanket/       the rules
src/handlers/      one small file per Lambda
tools/             local_api.py, seed.py, prove.py
tests/             test_interleavings.py mixes two requests at once, with up to two switches between them
web/               React and Vite, plain CSS
docs/              decisions with their reasons, and the results of the proof
```

## AI tools used

- **Claude Code** (Anthropic's coding tool), running the model **Claude** (Fable 5.2). It wrote the code,
  the tests and these documents from our specification.

The team wrote the specification: the features, the five promises and how they must hold.
