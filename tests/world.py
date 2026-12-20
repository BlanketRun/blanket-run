"""Short words for what people do, so the tests read like stories. Every step is a request to
the real handlers, found through the routes of template.yaml."""

import json
from dataclasses import dataclass
from urllib.parse import quote

from blanket import audit, config, db

# Made-up places in one city, a few kilometres apart.
DROP = {"lat": 28.6139, "lng": 77.2090}
NEAR = {"lat": 28.6200, "lng": 77.2100}
MIDDLE = {"lat": 28.6500, "lng": 77.2300}
FAR = {"lat": 28.7000, "lng": 77.1000}


def claims_of(who, *roles):
    """What an ID token says about a person, the way API Gateway hands it to a Lambda: all as text.
    The id is not the name, so a test notices when the code mixes them up."""
    return {
        "sub": who,
        "name": f"Name of {who}",
        "email": f"{who}@mail.test",
        "cognito:groups": ",".join(f"{role}s" for role in roles),
    }


def values(body):
    """Every key and every text value anywhere in an answer."""
    if isinstance(body, dict):
        for key, value in body.items():
            yield key
            yield from values(value)
    elif isinstance(body, list):
        for value in body:
            yield from values(value)
    elif isinstance(body, str):
        yield body


@dataclass
class Answer:
    status: int
    body: dict
    headers: dict

    @property
    def code(self):
        return self.body["error"]["code"]


class World:
    def __init__(self, app):
        self.app = app
        self.tokens = {}  # who: claims that are different for this person
        self.secrets = set()  # the ids and emails of everyone who has sent a request

    def send(self, method, path, who, role, body=None, query=None):
        """A request by someone who is signed in. With the fixture `demo`: by the demo headers."""
        demo = config.demo_sign_in()
        headers = {"X-Demo-User": quote(who), "X-Demo-Role": role} if demo else {}
        claims = None if demo else claims_of(who, role) | self.tokens.get(who, {})
        text = None if body is None else json.dumps(body)
        status, headers, answer = self.app.http(method, path, headers, text, query, claims)
        answer = Answer(status, json.loads(answer), headers)
        if claims:  # in every test, for every request: people see names, never an id or an email
            self.secrets.update((claims["sub"], claims["email"]))
            assert self.secrets.isdisjoint(values(answer.body)), (method, path, answer)
        return answer

    # ------------------------------------------------------------- people ---

    def need(self, items=None, at=NEAR, by="asha", name="Shelter", **more):
        body = {"shelterName": name, **at, "items": items or {"blanket": 20}, "urgency": "high", **more}
        answer = self.send("POST", "/needs", by, "coordinator", body)
        assert answer.status == 200, answer
        return answer.body["need"]

    def bundle(self, items=None, at=DROP, by="omar", name="Drop point"):
        body = {"dropPointName": name, **at, "items": items or {"blanket": 20}}
        answer = self.send("POST", "/bundles", by, "organiser", body)
        assert answer.status == 200, answer
        return answer.body["bundle"]

    def claim(self, volunteer, bundle, need):
        body = {"bundleId": bundle["bundleId"], "needId": need["needId"]}
        return self.send("POST", "/claims", volunteer, "volunteer", body)

    def _on_run(self, verb, who, run, role="volunteer", body=None):
        return self.send("POST", f"/runs/{run['runId']}/{verb}", who, role, body)

    def pickup(self, volunteer, run):
        return self._on_run("pickup", volunteer, run)

    def deliver(self, volunteer, run, otp):
        return self._on_run("deliver", volunteer, run, body={"otp": otp})

    def release(self, volunteer, run):
        return self._on_run("release", volunteer, run)

    def hand_back(self, volunteer, run):
        return self._on_run("return", volunteer, run)

    def new_code(self, coordinator, run):
        return self._on_run("otp", coordinator, run, role="coordinator")

    def change(self, need, by="asha", **changes):
        return self.send("PATCH", f"/needs/{need['needId']}", by, "coordinator", changes)

    def close(self, need, by="asha"):
        return self.change(need, by, status="CLOSED")

    def board(self, who="asha", **query):
        return self.send("GET", "/needs", who, "coordinator", query=query).body["needs"]

    def incoming(self, need, by="asha"):
        return self.send("GET", f"/needs/{need['needId']}/incoming", by, "coordinator")

    def mine(self, volunteer):
        return self.send("GET", "/runs/mine", volunteer, "volunteer").body["runs"]

    def suggested(self, start=None):
        return self.send("GET", "/runs/suggested", "ravi", "volunteer", query=start).body["suggestions"]

    def timer(self, run):
        """The one-time timer of this run's claim goes off."""
        return self.app.call("ExpireClaimFunction", {"runId": run["runId"]})["expired"]

    def event(self, need, status="CLOSED"):
        """EventBridge delivers NeedChanged to the reroute Lambda (once more). The status in the
        event is on purpose not read by the Lambda, so a test may send any."""
        detail = {"needId": need["needId"], "status": status}
        return self.app.call("RerouteFunction", {"detail-type": "NeedChanged", "detail": detail})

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
