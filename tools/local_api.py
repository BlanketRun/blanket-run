"""The whole backend on this computer: http://localhost:8000

    python tools/local_api.py --seed

It runs the real Lambda handlers. The routes and tables come from template.yaml, so this cannot
drift away from what gets deployed. moto plays DynamoDB, in memory: stop it and the data is gone.

It answers one request at a time, on purpose. moto is a simulation and does not promise that a
conditional write is atomic when two threads use it at once. DynamoDB does. So a pass here checks
our logic; only a run against the deployed API also checks real parallel requests.
"""

import argparse
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import cfn
from local_app import LocalApp

ONE_AT_A_TIME = threading.Lock()


class Server(ThreadingHTTPServer):
    """Takes many connections, so a browser that opens one and says nothing cannot block the
    others. The lock makes sure that only one request is worked on at a time."""

    daemon_threads = True
    request_queue_size = 200  # 100 claims knock at the same moment


def make_handler(app):
    cors = {
        "Access-Control-Allow-Origin": app.settings()["ALLOWED_ORIGIN"],
        **{f"Access-Control-{name}": value for name, value in _cors(app.template).items()},
    }

    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8") if length else None
            url = urlsplit(self.path)
            with ONE_AT_A_TIME:
                status, headers, text = app.http(
                    self.command, url.path, dict(self.headers), body, dict(parse_qsl(url.query))
                )
            self.reply(status, {**cors, **headers}, text)

        do_GET = do_POST = do_PATCH = answer

        def do_OPTIONS(self):  # the browser asks if it may; API Gateway answers this by itself
            self.reply(200, cors, "")

        def reply(self, status, headers, text):
            data = text.encode("utf-8")
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    return Handler


def _cors(template):
    """AllowHeaders: "'Content-Type,...'" in the template becomes Allow-Headers here, plus the two
    headers of the demo sign-in, which only this API knows."""
    settings = cfn.resources(template, "AWS::Serverless::Api")["Api"]["Cors"]
    names = {"AllowMethods": "Allow-Methods", "AllowHeaders": "Allow-Headers", "MaxAge": "Max-Age"}
    allowed = {names[key]: value.strip("'") for key, value in settings.items() if key in names}
    return allowed | {"Allow-Headers": f"{allowed['Allow-Headers']},X-Demo-User,X-Demo-Role"}


def sweep(app):
    """Stands in for EventBridge Scheduler: calls the same Lambda for every claim that ran out."""
    from blanket import db, runs

    for run in db.query("Runs", "status", "CLAIMED", index="byStatus"):
        if runs.expired(run):
            app.call("ExpireClaimFunction", {"runId": run["runId"]})


def sweep_for_ever(app):
    while True:
        time.sleep(1)
        try:
            with ONE_AT_A_TIME:
                sweep(app)
        except Exception:
            logging.exception("The sweep failed; it tries again in a second")


def main():
    parser = argparse.ArgumentParser(description="Run the Blanket Run API on this computer.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--seed", action="store_true", help="start with a few shelters and bundles")
    parser.add_argument(
        "--claim-ttl", type=int, metavar="SECONDS", help="how long a claim lasts (default 1200)"
    )
    options = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    app = LocalApp()
    app.start(**({"CLAIM_TTL_SECONDS": options.claim_ttl} if options.claim_ttl else {}))
    server = Server(("127.0.0.1", options.port), make_handler(app))
    threading.Thread(target=sweep_for_ever, args=(app,), daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()

    api = f"http://localhost:{server.server_port}"
    if options.seed:
        import seed

        seed.run(api)
    print(f"Blanket Run API on {api}  (simulated DynamoDB, data only in memory)", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
