"""Short words for what people do, so the tests read like stories."""

from dataclasses import dataclass

from blanket import audit, bundles, claims, db, deliveries, needs, runs, suggestions
from blanket.errors import ApiError

# Made-up places in one city, a few kilometres apart.
DROP = {"lat": 28.6139, "lng": 77.2090}
NEAR = {"lat": 28.6200, "lng": 77.2100}
MIDDLE = {"lat": 28.6500, "lng": 77.2300}
FAR = {"lat": 28.7000, "lng": 77.1000}


@dataclass
class Answer:
    status: int
    body: dict

    @property
    def code(self):
        return self.body["error"]["code"]


def _answer(do):
    try:
        return Answer(200, do())
    except ApiError as error:
        return Answer(error.status, error.body())


class World:
    # ------------------------------------------------------------- people ---

    def need(self, items=None, at=NEAR, by="asha", name="Shelter", **more):
        body = {"shelterName": name, **at, "items": items or {"blanket": 20}, "urgency": "high", **more}
        return needs.view(needs.create(by, body))

    def bundle(self, items=None, at=DROP, by="omar", name="Drop point"):
        return bundles.view(
            bundles.create(by, {"dropPointName": name, **at, "items": items or {"blanket": 20}})
        )

    def claim(self, volunteer, bundle, need):
        return _answer(
            lambda: {"run": runs.view(claims.claim(volunteer, bundle["bundleId"], need["needId"]))}
        )

    def pickup(self, volunteer, run):
        return _answer(lambda: {"run": runs.view(runs.pickup(volunteer, run["runId"]))})

    def deliver(self, volunteer, run, otp):
        def do():
            after, already = deliveries.confirm(volunteer, run["runId"], otp)
            return {"run": runs.view(after), "alreadyConfirmed": already}

        return _answer(do)

    def release(self, volunteer, run):
        return _answer(lambda: {"run": runs.view(runs.release(volunteer, run["runId"]))})

    def hand_back(self, volunteer, run):
        return _answer(lambda: {"run": runs.view(runs.hand_back(volunteer, run["runId"]))})

    def new_code(self, coordinator, run):
        return _answer(
            lambda: {"run": runs.view_for_coordinator(deliveries.new_code(coordinator, run["runId"]))}
        )

    def change(self, need, by="asha", **changes):
        return _answer(lambda: {"need": needs.view(needs.change(by, need["needId"], changes))})

    def close(self, need, by="asha"):
        return self.change(need, by, status="CLOSED")

    def incoming(self, need, by="asha"):
        return _answer(
            lambda: {"runs": [runs.view_for_coordinator(r) for r in runs.incoming(by, need["needId"])]}
        )

    def mine(self, volunteer):
        return [runs.view(run) for run in runs.mine(volunteer)]

    def suggested(self, start=None, **options):
        return suggestions.for_volunteer(start, **options)

    def timer(self, run):
        """The one-time timer of this run's claim goes off."""
        return runs.expire(run["runId"])

    # -------------------------------------------------------- longer steps ---

    def claimed(self, volunteer, need, items=None, at=DROP):
        """A new bundle, claimed for this need. Returns the run."""
        answer = self.claim(volunteer, self.bundle(items, at), need)
        assert answer.status == 200, answer
        return answer.body["run"]

    def carrying(self, volunteer, need, items=None, at=DROP):
        """A new bundle, claimed and picked up."""
        run = self.claimed(volunteer, need, items, at)
        assert self.pickup(volunteer, run).status == 200
        return self.stored("Runs", run)

    def code(self, run):
        """The code the coordinator reads out. Comes from the table, as a shortcut."""
        return self.stored("Runs", run)["otp"]

    # ------------------------------------------------------- what is stored ---

    def stored(self, table, item):
        key = {"Needs": "needId", "Bundles": "bundleId", "Runs": "runId", "Deliveries": "deliveryId"}[table]
        value = item["runId"] if table == "Deliveries" else item[key]
        return db.get(table, **{key: value})

    def everything(self):
        """A copy of every table, to prove that a request changed nothing."""
        names = ("Needs", "Bundles", "Runs", "Deliveries", "Audit")
        scan = db.client().scan
        return {name: sorted(scan(TableName=f"{name}Table")["Items"], key=str) for name in names}

    def trail(self, item):
        """The actions in the audit trail of a bundle or a need, oldest first."""
        kind = "bundle" if "bundleId" in item and "dropPointName" in item else "need"
        return [row["action"] for row in audit.history(kind, item[f"{kind}Id"])]

    def trail_of_bundle(self, run):
        return [row["action"] for row in audit.history("bundle", run["bundleId"])]
