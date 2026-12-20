# Blanket Run

Blanket Run takes donated blankets and jackets from collection points to the night shelters that need
them tonight. A shelter says what is missing. A drop point logs what it has. A volunteer gets the best
run, picks the bundle up and hands it over with a 4-digit code.

Our entry for Winter Hacks, December 2026. The hard part, in the words of the brief:

> Keeping stock accurate when two volunteers claim the same bundle or a shelter's needs change mid-route.

**Status:** deployed on AWS in Mumbai (ap-south-1) on 19 December 2026. The proof passed there: 100
claims for one bundle at once gave exactly 1 winner and 99 refusals, and one handover code sent 10 times at
once counted the delivery once. The result is in [docs/results/prove-aws.json](docs/results/prove-aws.json).
See [What works and what does not](#what-works-and-what-does-not).

## How it works

```mermaid
flowchart LR
  web[Web app] -- email and password --> cognito[Cognito] -- signed token --> web
  web -- token --> api[API Gateway checks the token] --> L[6 Lambdas, one per area]
  L --> db[(DynamoDB: needs, bundles, runs, deliveries, audit)]
  L -- need is full, closed or asks for less --> bus[EventBridge] --> reroute[Reroute Lambda] --> db
  L -- one timer per claim --> timer[EventBridge Scheduler] --> expire[Expire Lambda] --> db
```

The database decides, not the app. Every write says what it expects to find. If that is no longer true,
nothing is written, and the code reads again.

| What we promise | How it is kept | Code |
|---|---|---|
| **One winner per bundle** | A claim is one conditional update. The bundle must be free, or its claim must have run out. | `claims.py`, `_reserve` |
| **20 minutes to pick up** | The time limit is part of that condition. A timer only tidies up, and cannot free a bundle that someone else holds by then. | `runs.py`, `expire` |
| **A delivery counts once** | Run, bundle, the shelter's count, the delivery and the audit rows change in one transaction, or not at all. | `deliveries.py`, `_delivery` |
| **No run is left heading to a full shelter, or one that asks for less** | A run gets on a need's list only while the need is open. When the need is full or closed, every run on the list is moved, cancelled or asked to come back. When it only asks for less, the bundles it does not need at all any more are moved, and nobody who is already carrying one is disturbed. | `reroute.py` |
| **The code proves the handover** | Only the coordinator who posted the need sees it. Five wrong tries lock it. | `deliveries.py`, `confirm` |

These five are in `src/blanket/`. Why things are the way they are is in
[docs/decisions.md](docs/decisions.md).

**Nobody gets in without an account.** The team invites people, there is no sign-up. On every request API
Gateway checks a token that Cognito has signed. The code believes only what comes from there. A person's
group says what they may do: volunteer, coordinator, organiser or donor. Coordinators and organisers see
names, a volunteer sees them on their own runs, and the live board shows none. No answer of the API ever
holds an email or an account id.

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

The API is now on http://localhost:8000 with a few shelters and bundles. Here there are no accounts: you
just say who you are (demo sign-in). That exists only on your computer. In a second window:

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
and a local pass checks our logic only. The proof against the deployed stack is the real test.

### Reading a need from a message

Shelters send their needs as messages, often in Hinglish: *"Kashmere Gate pe aaj raat 40 kambal aur 10
jacket chahiye, bahut urgent"*. A coordinator pastes the message above the "post a need" form, and
`POST /needs/draft` fills the form in: 40 blankets and 10 jackets, Kashmere Gate, critical, by 9 pm. It
stores nothing. The coordinator looks, changes what is wrong, and posts.

The reader is rules, not a model, in [src/blanket/intake.py](src/blanket/intake.py): English, Hinglish and
Hindi, number words ("do sau", "bees", "twenty five", "3 dozen", "डेढ़ सौ"), times ("2 ghante mein",
"9 baje", "subah tak") and urgency ("turant", "फ़ौरन", "jaldi nahi", "कोई जल्दी नहीं", "aaram se"). It says what it is unsure of, field by field, and names
what it did not understand ("15 gloves"), instead of guessing.

How often it is right, from [tests/intake_cases.py](tests/intake_cases.py):

```
python tools/eval_intake.py --out docs/results/intake-eval.json
```

52 messages written while the rules were built: 49 fully right, and the 3 it gets wrong are kept as known
limits (two shelters in one message, "about 50", a number that was corrected). 12 messages written after the
rules were frozen: 12 fully right. The same people wrote both sets, so this is a check, not a promise.

Amazon Bedrock was the plan for this, but this account cannot call Bedrock models yet. The reader keeps the
same answer either way, so a model can replace the rules without the web app noticing.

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

**This can cost money.** DynamoDB on-demand, API Gateway and EventBridge charge per request. For a demo that
is little, and new AWS accounts start with credits, but it is not guaranteed to be zero. Cognito is free for
the first 10,000 people who are active in a month ([prices](https://aws.amazon.com/cognito/pricing/), read
on 18 December 2026). Before you deploy, set an alarm in AWS Budgets. Close browser tabs you do not need: an
open tab asks the API every few seconds. After the judging, run `sam delete`.

You need the [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
and AWS credentials on this computer (install the AWS CLI and run `aws configure`).

### The first deploy

```
sam build
sam deploy --guided
```

`sam build` needs Python 3.12, because the Lambdas use that version. What SAM will ask:

| Question | Answer |
|---|---|
| Stack Name | `blanket-run` |
| AWS Region | the one near you; nothing in the code depends on it |
| Parameter ClaimTtlSeconds | Enter (`1200`), or fewer seconds for a demo |
| Parameter AllowedOrigin | Enter (`*`), or the address of your web app |
| Confirm changes before deploy | `y` |
| Allow SAM CLI IAM role creation | Enter (yes) |
| Disable rollback | Enter (no) |
| Save arguments to configuration file, file name, environment | Enter three times |
| Deploy this changeset? | `y` |

To skip the questions:

```
sam deploy --stack-name blanket-run --region YOUR-REGION --resolve-s3 --capabilities CAPABILITY_IAM
```

Sign-in is on from the start, and nothing has to be switched on. At the end SAM prints four values.
`ApiUrl`, `UserPoolId` and `UserPoolClientId` are for the web app; the tools read theirs by themselves. To
see them again:

```
sam list stack-outputs --stack-name blanket-run
```

### Give people an account

With the Python environment switched on:

```
python tools/invite.py --stack blanket-run --email ravi@example.org --name "Ravi Kumar" --role volunteer
```

Cognito sends the email, from `no-reply@verificationemail.com`. It may land in the spam folder. The password
in it works for 7 days; at the first sign-in the person chooses their own. Cognito sends at most 50 emails a
day.

- The roles are `volunteer`, `coordinator`, `organiser` and `donor`.
- **The email is lost or too old:** run the same command again.
- **A second role:** run it again with the other `--role`. The app then asks which one it is tonight.
- **Someone forgot their password:** run it with `--ask-password`, type a new one, and tell them.

For the demo video, this makes Ravi (volunteer), Asha (coordinator) and Omar (organiser) at `example.com`.
It asks you for their passwords and sends no email:

```
python tools/invite.py --stack blanket-run --demo
```

Then fill the board. The needs belong to Asha, so she sees the codes:

```
python tools/seed.py --stack blanket-run --coordinator asha@example.com --organiser omar@example.com
```

If the stack is not in the Region of your AWS settings, add `--region` to any of these commands.

### You have already deployed the demo version

That version let anyone be anyone. The same two commands close it:

```
sam build
sam deploy
```

(If there is no `samconfig.toml` in this folder, use the long command above, with the same stack name.)

- **What stays:** the address of the API, the user pool, the groups and the data.
- **`AuthMode` is gone.** If your `samconfig.toml` still names it, SAM ignores it. There is nothing to set.
- **The old web page stops working.** Build the new one, see below.
- **Old needs and runs belong to nobody.** They were made under a typed name, and no account has that name.
  After the update they stay on the board, and nobody can change, finish or close them. So tidy up in the old
  web app *before* you update, in this order: finish every run (deliver it, or bring the bundle back), then
  close the needs. The seed posted as Asha and as Farida.
- **The clean way** for a stack that only holds made-up data: `sam delete`, then a first deploy. Then the API
  gets a new address.

### The web app

It needs three values. Vite writes them into the page when it is built. They are no secrets: every visitor's
browser gets them. The user pool is what keeps people out.

**On your computer, against AWS.** Make a file `web/.env.local` (git ignores it) with the values that SAM
printed:

```
VITE_API_URL=https://....amazonaws.com/v1
VITE_USER_POOL_ID=ap-south-1_AbCdEf123
VITE_USER_POOL_CLIENT_ID=1example23456789
```

Then `npm install` and `npm run dev` in the folder `web`. With these values an account is the only way in.
To go back to the demo sign-in with the local API, rename the file.

**On AWS Amplify.** There are two versions of Amplify now. We have not tried either; this is from AWS's
guides on 18 December 2026.

- **The new Amplify** ([guide](https://docs.aws.amazon.com/amplify/latest/userguide/manual-deploys.html))
  builds the page itself. Zip the contents of the folder `web`, without `node_modules` and `dist`. In the
  console choose *Upload code*, leave the root directory as it is, and enter the three variables under
  *environment variables*. If you connect a Git repository instead, the root directory is `web`. After
  changing a variable, deploy again: the old page still has the old value. Its Basic plan is free.
- **The older Amplify Hosting**
  ([guide](https://docs.aws.amazon.com/amplify/hosting/userguide/manual-deploys.html)), *Deploy without
  Git*, takes a finished page, like any other static host. So the values have to be there when **you**
  build: make `web/.env.local` as above, run `npm run build`, and zip the contents of `web/dist`. Variables
  in the console do nothing here.

If a value is missing, the page says which one. With a user pool, the address of the API has to be given
too, also while developing: the local API knows no accounts.

**Three people side by side, for the video:** open three windows first, then sign in in each of them. Each
window is its own person. (A window that you open later starts with the last sign-in of this browser. It is
the same sign-in: if you sign out there, the window it came from is signed out too.)

### Run the proof against AWS

This is the test that counts, because here 100 requests really arrive at once.

```
python tools/prove.py --stack blanket-run --out docs/results/prove-aws.json
```

It makes 100 volunteers, a coordinator and an organiser in your user pool, signs all of them in, runs the
proof, and deletes them again, also if something fails half way. No email is sent. First it checks that
nobody gets in without an account: it asks every route without a token, with the old demo headers and with a
home-made token. While it deletes the accounts at the end, Ctrl+C has to wait.

- These 102 accounts count for Cognito's 10,000 free people per month, each time you run it.
- If the program was killed before it could delete them, run it again with `--clean-up`. That only deletes
  what was left behind.
- A new AWS account may run only a few Lambdas at the same time. Then AWS turns some requests away before
  they reach our code. The tool sends only those again and says how many there were. See your limit with
  `aws lambda get-account-settings`, and ask for more under Service Quotas if it is far below 100: the proof
  is still valid with a low limit, but fewer requests really run side by side.

### Check by hand after the first deploy

1. `curl -i https://....amazonaws.com/v1/needs` says `401` and `SIGN_IN`.
2. The same with `-H "X-Demo-User: Asha" -H "X-Demo-Role: coordinator"` says `401` too.
3. A wrong password is refused, and so is an email nobody invited. Both get the same answer.
4. Invite your own email address. The email arrives, its password leads to "Choose your own password", and
   then the page opens.
5. Sign in as Asha, Omar and Ravi in three windows, and play one delivery from the need to the code.
6. Asha reads Ravi's name, Ravi reads hers, and the list "Tonight" shows no names. Try a name in Hindi too.
7. Run the proof.

## What works and what does not

**Checked on a laptop:** all tests, `cfn-lint`, `sam validate --lint`, `sam build`, `npm test`,
`npm run build`, the proof against the local API, and a whole evening in a browser with all roles. Sign-in
was played in a real browser too: wrong password, first password, several roles, a token that runs out,
three windows. Cognito was played by a stand-in of our own that checks passwords and signs tokens. That test
is not in this repository. The rules also passed on Amazon's DynamoDB Local, before sign-in was added.

**Checked on real AWS, 19 December:** the deploy, sign-in with the real Cognito and authorizer (the proof
sends no token, a home-made token and the demo headers to every route, and all are refused), claims, pickup,
the handover code and delivery in a browser with all roles. Written before that deploy, the things a
simulation cannot show:

- **Sign-in with the real Cognito and the real authorizer.** The tests ask SAM whether every route gets the
  authorizer. That API Gateway then really refuses people is what the first part of the proof is for. Names
  in Hindi inside a token are one thing to look at: AWS's documents do not say how they reach a Lambda.
- **Permissions.** The tests compare each policy with the calls the code makes, but that is our own check,
  not AWS.
- **The timers and the event bus.**
- `TransactionConflict`, the error for two transactions on the same item. DynamoDB Local never reports it;
  we only test it by faking it.

Amplify and the Windows commands have not been tried either.

**Not built yet**, with the place where each one plugs in:

| Missing | Where it goes |
|---|---|
| "Forgot my password" in the app | `web/src/session.js` and `web/src/screens/SignIn.jsx`; the library has `resetPassword`. Until then the team sets a new one with `invite.py --ask-password`. |
| Push messages (WebSocket) | `web/src/useLive.js` is the only place that asks the server on its own. On the server, listen on the event bus. |
| Map | Every place in the API has `lat` and `lng`. `Directions` in `web/src/parts/bits.jsx` opens the phone's map until then, and `web/src/places.js` is a short list of areas. |
| Donor receipts | The stream of the deliveries table is on and nothing reads it yet. |
| Hosting for the web app | Not in `template.yaml`. |

**Where it loses:**

- **Leaving takes up to an hour.** A token is valid for an hour, and API Gateway does not ask Cognito again.
  Someone whose account is deleted, or who loses a role, can still use the API until their token runs out.
- **A name is not a proof.** A signed-in person can change their own name through Cognito's own API. The
  audit trail in the table also keeps the account id.
- **On a laptop the code is not a secret.** With the demo sign-in anyone can type the coordinator's name and
  read it.
- **The sign-in library is young.** AWS rewrote it in December 2026. The version is pinned, and
  [docs/decisions.md](docs/decisions.md) says why we took it and what the way out is.
- **No push.** A volunteer learns about a new shelter when the app is open, within a few seconds. With the
  phone in a pocket, they do not.
- **A reroute starts from the drop point.** We do not know where the volunteer is by then, and distances are
  straight lines, not roads.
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
- A claim is refused if the shelter has already *received* what is in the bundle. It is not refused because
  someone else is on the way: they may never arrive.
- After the 20 minutes a pickup is refused, even if nobody else came. Claim again.
- In a reroute, runs that already carry a bundle are placed first.
- A need that is lowered and still open reroutes at once, but only the bundles it does not need at all
  any more, and only those nobody has picked up yet. A bundle that is partly needed goes on: we do not
  split bundles, and 30 at the door beats 0.
- The right code counts even if the need was closed a moment before: the blankets are in the shelter.
- A volunteer may bring a bundle back without being asked.
- Urgency counts 1, 2, 4 and 8. The distance is from the drop point to the shelter, plus the way to the drop
  point if the volunteer shares their position.
- A need without a time gets one, 12 hours from now. Without it, it would never show on the board.
- Every success is a 200.
- Someone with several roles may do everything that one of them may do. The choice in the app only picks the
  screen.
- A donor sees the live board and nothing else.

## The API

Errors look like `{"error": {"code", "message"}}`. On AWS, send the ID token in the header `Authorization`,
without "Bearer" in front. The local API has no accounts: send `X-Demo-User` (a name) and `X-Demo-Role`
(`coordinator`, `organiser`, `volunteer` or `donor`).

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
| `GET /audit/bundle/{id}`, `GET /audit/need/{id}` | everything that happened, in order, with names; only for coordinators and organisers |

## What is where

```
template.yaml      all of AWS: tables, API, Lambdas, one policy each, events, timers, sign-in
src/blanket/       the rules
src/handlers/      one small file per Lambda
tools/             local_api.py, invite.py, seed.py, prove.py
tests/             test_interleavings.py mixes two requests at once, with up to two switches between them;
                   test_sign_in.py checks that every route is closed
web/               React and Vite, plain CSS; src/session.js is the only file that knows who you are
docs/              decisions with their reasons, and the results of the proof
```

## AI tools used

- **Claude Code** (Anthropic's coding tool), running the model **Claude** (Fable 5.2). It wrote the code,
  the tests and these documents from our specification.

The team wrote the specification: the features, the five promises and how they must hold.
