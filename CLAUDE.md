# Blanket Run: notes for working on this repository

Routes donated blankets from drop points to night shelters. AWS SAM, Python 3.12 Lambdas, DynamoDB,
React. Read `README.md` first, then `docs/decisions.md` for the reasons.

## Commands

- Tests: `.venv/bin/python -m pytest` (a few minutes), quick: add `-k "not interleavings and not parallel"`
- Same tests on DynamoDB Local, if it runs on port 8123: put
  `AWS_ENDPOINT_URL_DYNAMODB=http://localhost:8123` in front
- Template: `.venv/bin/cfn-lint template.yaml`, `sam validate --lint`, `sam build`
- Local API: `.venv/bin/python tools/local_api.py --seed` then `cd web && npm run dev`
- Proof: `.venv/bin/python tools/prove.py --api http://localhost:8000`
- Web: `cd web && npm test && npm run build`
- Style: `uvx ruff format src tests tools && uvx ruff check src tests tools`

Never run `sam deploy` or anything else that touches the AWS account. Give the command instead.

## Rules that must not break

1. One winner per bundle: a claim is one conditional update on the bundle (`claims._reserve`).
2. The 20 minutes are in that condition. Timers only tidy up.
3. A delivery is one transaction, with `ledgerVersion` on the need.
4. A run gets on `need.incoming` only while the need is OPEN. FILLED and CLOSED are final.
5. The code (OTP) is never in an answer to a volunteer, in the audit trail or in a log.

## When you change something

- All database access goes through `src/blanket/db.py`. Write every attribute name as `#name`.
- A refused write is an answer: read again and decide. Never just send it again.
- A new database call needs a permission in `template.yaml`. The tests refuse it otherwise, and they
  also refuse a permission that nothing uses.
- A new kind of write that can race another one gets a case in `tests/test_interleavings.py`.
- To trust a new test, break the rule once and see the test fail.
- Write the decision and its reason in `docs/decisions.md`.
- Numbers in the README come from `docs/results/`, written by `tools/prove.py`.
