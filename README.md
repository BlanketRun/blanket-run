# Blanket Run

**Gets donated blankets and jackets to the night shelters that need them tonight.**

People donate warm clothes every winter, but the coordination between drop points, volunteers and
shelters still happens in WhatsApp groups. Blanket Run replaces that with one live board: a shelter
says what it is missing, a drop point logs what it has, and a volunteer gets the best run, picks the
bundle up and hands it over with a 4-digit code. It runs serverless on AWS in Mumbai (ap-south-1),
and its hardest guarantee is proven there: 100 claims for one bundle at the same moment gave
exactly 1 winner.

- **Demo video (under 3 minutes):** https://youtu.be/eLv9zGvqFw4
- **Proof run on AWS:** [docs/results/prove-aws.json](docs/results/prove-aws.json)
- **Team:** Varad Pakhale, Vaibhav Panchal, Arsh Singh

Built for AWS Winter Hacks 2026 (Bharat Builds Tour, WeMakeDevs).

## The problem

Every winter, colleges, housing societies and NGOs in Delhi collect blankets and jackets at drop
points. On the same nights, night shelters across the city run short. The link between the two is
usually a group chat, and it breaks in two ways:

- **Two volunteers take the same bundle.** One of them crosses the city to find it gone, and a
  shelter waits for blankets that never come.
- **Needs change mid-route.** A shelter fills up, closes, or gets blankets from elsewhere, but the
  volunteers already on the way do not hear in time. The trip is wasted, and another shelter that
  still needs those blankets gets nothing.

This is the hard part named in the brief: *keeping stock accurate when two volunteers claim the same
bundle or a shelter's needs change mid-route.*

### Who it is for

- **Shelter coordinators**, who post what their shelter needs tonight.
- **NGO organisers**, who log donated bundles at the drop points and watch the whole city's board.
- **Volunteers** with a scooter and a free evening, who carry the bundles.

## What we built

A web app with a screen for each role, all on one live board.

1. **The organiser logs bundles** at the drop points: 20 blankets at Dwarka, 20 jackets at Karol Bagh.
2. **The coordinator posts a need:** what, how many, by when and how urgently. The need can also be
   pasted as it arrived, often in Hinglish, and the form fills itself (see below).
3. **The volunteer gets the best run for them now,** a bundle and a shelter ranked by urgency and
   distance, and takes it with one tap. Only one volunteer can ever hold a bundle. A claim that is not
   picked up within 20 minutes frees the bundle again.
4. **When a need changes, volunteers on the way are moved.** If a shelter fills up or closes, every
   run heading there goes to the next shelter that still needs those items. If a shelter lowers its
   need, the bundles it no longer needs are moved at once, as long as nobody has picked them up yet.
5. **The handover is proven with a 4-digit code** that only the shelter's coordinator can see. The
   delivery counts once, however often the code is sent, and five wrong tries lock it.

**Reading a need from a message.** A coordinator pastes *"Kashmere Gate pe aaj raat 40 kambal chahiye,
bahut urgent"* and the form fills in 40 blankets, Kashmere Gate, critical, tonight. The reader in
[src/blanket/intake.py](src/blanket/intake.py) understands English, Hinglish and Hindi script, number
words ("do sau", "bees", "3 dozen"), times ("2 ghante mein", "subah tak"), urgency ("turant",
"jaldi nahi", "कोई जल्दी नहीं") and WhatsApp-style spellings. It marks the fields it is unsure of,
names anything it did not understand ("15 gloves") instead of guessing, and never posts by itself:
the coordinator checks the form and posts.

**No public sign-up.** The app shows where vulnerable people sleep, so every account is invited by the
team. A person's group (volunteer, coordinator, organiser or donor) decides what they may do, and no
API answer ever contains an email address or an account id.

## Built on AWS

The whole stack is one AWS SAM template ([template.yaml](template.yaml)), deployed to Mumbai. Nothing
runs while nobody uses it, which suits a volunteer project that is busy for a few winter nights.

| Service | What it does in Blanket Run | Why this one |
|---|---|---|
| Amazon Cognito | Invited accounts in four groups: volunteer, coordinator, organiser, donor | Sign-in and roles without storing passwords ourselves |
| Amazon API Gateway | 20 routes, each behind a Cognito authorizer | A request without a valid token is refused before our code runs |
| AWS Lambda | 8 functions in Python 3.12 on Arm, each with only the permissions it needs | Pay per request; one function per job keeps permissions small |
| Amazon DynamoDB | 5 tables: needs, bundles, runs, deliveries, audit | Conditional writes and transactions make a claim and a delivery happen exactly once |
| Amazon EventBridge | A "need changed" event starts the reroute function | The coordinator gets an answer at once, while volunteers are moved in the background, with retries |
| EventBridge Scheduler | One 20-minute timer per claim | Frees a bundle that was claimed but never picked up |
| Amazon CloudWatch Logs | One log group, kept for two weeks | Enough to debug a night, not paid for forever |
| AWS SAM and CloudFormation | The whole stack from one template | One command to deploy, one to delete |

```mermaid
flowchart LR
  web[Web app] -- email and password --> cognito[Cognito] -- signed token --> web
  web -- token --> api[API Gateway checks the token] --> L[6 Lambdas, one per area]
  L --> db[(DynamoDB: needs, bundles, runs, deliveries, audit)]
  L -- need is full, closed or asks for less --> bus[EventBridge] --> reroute[Reroute Lambda] --> db
  L -- one timer per claim --> timer[EventBridge Scheduler] --> expire[Expire Lambda] --> db
```

## The hard parts, and how they are kept

The database decides, not the app. Every write says what it expects to find; if that is no longer
true, nothing is written and the code reads again.

| Promise | How it is kept | Code |
|---|---|---|
| **One winner per bundle** | A claim is one conditional update: the bundle must be free, or its claim must have run out. | `claims.py` |
| **20 minutes to pick up** | The time limit is part of that condition. The timer only tidies up and can never free a bundle someone holds. | `runs.py` |
| **A delivery counts once** | The run, the bundle, the shelter's count, the delivery and the audit rows change in one transaction, or not at all. | `deliveries.py` |
| **No run heads to a shelter that no longer needs it** | When a need is full or closed, every run on its way is moved, cancelled or asked back. When a need is lowered, the bundles it no longer needs at all are moved, and nobody already carrying one is disturbed. | `reroute.py` |
| **The code proves the handover** | Only the coordinator who posted the need sees it. Five wrong tries lock it. | `deliveries.py` |

### Proven on AWS

[tools/prove.py](tools/prove.py) attacks the deployed stack and writes what it saw to
[docs/results/prove-aws.json](docs/results/prove-aws.json). The pass rule was written down in
[docs/decisions.md](docs/decisions.md) before the first run. Last run: 20 December 2026, after the last
deploy.

| Check | Result |
|---|---|
| 100 volunteers claim the same bundle at the same moment | Exactly 1 accepted, 99 refused with `BUNDLE_TAKEN`, in 2.0 seconds |
| The audit trail of that race | Exactly 1 `CLAIMED` and 99 `CLAIM_REJECTED` |
| One handover code sent 10 times at once | The delivery counted once; the shelter's count went up once |
| No token, a home-made token, local-only demo headers | Refused on all 20 routes by API Gateway, before our code runs |
| A need of 40 with two bundles of 20 on the way, lowered to 20 (by hand) | The second bundle moved to another shelter at once |

The account is new, so AWS runs at most 10 Lambda invocations at the same time. 74 requests in the
warm-up round were throttled and sent again by the tool; none of the 100 real claims was.

**Tests.** 432 automated tests pass against a simulated AWS (moto), including tests that interleave two
requests in many different orders. 357 of them also pass against DynamoDB Local, Amazon's own offline
DynamoDB; the other 75 look inside the simulator. The web app has 66 tests of its own.

**The message reader** is measured on [tests/intake_cases.py](tests/intake_cases.py): 49 of 52 messages
read fully right (the 3 misses are kept as known limits), and 12 of 12 messages written after the
rules were frozen.

## Try it

You need Python 3.12 and Node 22.12 or newer. Locally, no AWS account is needed:

```
python -m venv .venv
.venv\Scripts\Activate.ps1          # macOS and Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python tools/local_api.py --seed    # API on http://localhost:8000 with demo data
```

In a second window, `cd web`, `npm install`, `npm run dev`, then open
http://localhost:5173/?role=volunteer&name=Ravi, `?role=coordinator&name=Asha` and
`?role=organiser&name=Omar` side by side. Tests: `python -m pytest`, and `npm test` in `web`.
For the stricter run, start [DynamoDB Local](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.DownloadingAndRunning.html)
on port 8123 and set `AWS_ENDPOINT_URL_DYNAMODB=http://localhost:8123` before `pytest`.

**On AWS** (needs the SAM CLI and AWS credentials):

```
sam build
sam deploy --guided                                         # stack name: blanket-run
python tools/invite.py --stack blanket-run --demo           # Ravi, Asha and Omar
python tools/seed.py --stack blanket-run --coordinator asha@example.com --organiser omar@example.com
python tools/prove.py --stack blanket-run --out docs/results/prove-aws.json
```

For the web app against AWS, put `VITE_API_URL`, `VITE_USER_POOL_ID` and `VITE_USER_POOL_CLIENT_ID`
from `sam list stack-outputs --stack-name blanket-run` into `web/.env.local`. To invite a real person:
`python tools/invite.py --stack blanket-run --email EMAIL --name "NAME" --role volunteer`. Remove
everything with `sam delete`. On Windows, if Smart App Control blocks `pip.exe` or the web build, use
`python -m pip` and run the web app from WSL.

## Design decisions

- **Whole bundles only.** A bundle that is partly needed still goes: 30 at the door beats 0.
- **A full or closed need never opens again.** To ask for more, post a new one.
- **A claim is not refused because someone else is on the way.** They may never arrive; the reroute
  sorts it out.
- **The message reader is rules, not a model.** Amazon Bedrock was the plan, but this new account
  cannot call Bedrock models yet. The reader's answer has the same shape either way, so a model can
  replace the rules without the web app noticing.
- **The claim condition is stricter than our first design:** `AVAILABLE`, or `RESERVED` and expired.
  The plain "or expired" would let a bundle on the road be claimed again.

Every decision and its reason is in [docs/decisions.md](docs/decisions.md).

## The API

Errors look like `{"error": {"code", "message"}}`. Send the Cognito ID token in `Authorization`.

| | |
|---|---|
| `GET /needs`, `POST /needs`, `GET /needs/{id}`, `PATCH /needs/{id}` | The board; post, change or close a need |
| `POST /needs/draft` | Read a need from a message; stores nothing |
| `GET /needs/{id}/incoming` | Who is on the way, with the codes; only for the coordinator who posted it |
| `GET /bundles`, `POST /bundles`, `GET /bundles/{id}` | Stock at the drop points |
| `GET /runs/suggested`, `GET /runs/mine`, `GET /runs/active`, `GET /runs/{id}` | Best runs first; my runs; everything on the road |
| `POST /claims` | 200, or 409 with the next-best run |
| `POST /runs/{id}/pickup`, `/release`, `/return`, `/deliver`, `/otp` | Picked up; cannot go; bring back; hand over with the code; a new code |
| `GET /audit/bundle/{id}`, `GET /audit/need/{id}` | Everything that happened, in order |

## What is where

```
template.yaml      all of AWS: tables, API, Lambdas with one policy each, events, timers, sign-in
src/blanket/       the rules: claims, runs, deliveries, reroute, the message reader
src/handlers/      one small file per Lambda
tools/             local_api.py, invite.py, seed.py, prove.py, eval_intake.py
tests/             unit, interleaving, permission and sign-in tests
web/               React and Vite, plain CSS
docs/              decisions with their reasons, and the results of the proof
```

## AI tools used

## AI tools used

We used Claude (Anthropic), through Claude Code and claude.ai, as a development assistant for code,
tests and documentation. The architecture, design decisions, code reviews, AWS deployment and the
proof run on AWS were handled by the team.
