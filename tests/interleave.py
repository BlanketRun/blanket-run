"""Runs requests at the same time and decides, call by call, whose turn it is.

Each request runs in its own thread and stops before every database call. Only one is let through
at a time. So a race is not luck any more: we can try every order.

explore() starts with the simplest order (one request after the other), then switches at every
possible place, up to `switches` times. Two switches are enough to show most real races.
"""

import copy
import threading

from books import backend

from blanket import db

# The calls that decide something. Lists from an index are only hints, and audit rows are never read.
DECISIONS = ("GetItem", "BatchGetItem", "TransactGetItems", "PutItem", "UpdateItem", "TransactWriteItems")


class _Request:
    def __init__(self, stage, do):
        self.turn = threading.Semaphore(0)
        self.done = False
        self.answer = None
        self.thread = threading.Thread(target=self._run, args=(stage, do), daemon=True)

    def _run(self, stage, do):
        stage.mine.request = self
        try:
            self.answer = do()
        except BaseException as error:  # shown by the test, not lost in a thread
            self.answer = error
        self.done = True
        stage.parked.release()


class _Stage:
    def __init__(self):
        self.mine = threading.local()
        self.parked = threading.Semaphore(0)

    def pause(self, params, model, **_):
        request = getattr(self.mine, "request", None)
        if request is None or model.name not in DECISIONS or params.get("TableName") == "AuditTable":
            return
        self.parked.release()
        request.turn.acquire()

    def play(self, jobs, plan):
        """Run the jobs with the first turns as planned. After that, whoever is running goes on."""
        requests = [_Request(self, do) for do in jobs]
        for request in requests:  # each one runs up to its first database call
            request.thread.start()
            self.parked.acquire()
        turns, last = [], None
        while ready := [i for i, request in enumerate(requests) if not request.done]:
            if len(turns) < len(plan):
                now = plan[len(turns)]
            else:
                now = last if last in ready else ready[0]
            turns.append((now, ready, last))
            requests[now].turn.release()
            self.parked.acquire()
            last = now
        return [request.answer for request in requests], turns


def explore(jobs, after, switches=2):
    """Play every order. Calls after(answers, order) each time, on the same starting tables.
    Returns how many orders there were."""
    stage = _Stage()
    db.client().meta.events.register_first("provide-client-params.dynamodb.*", stage.pause)
    start = copy.deepcopy(backend().tables)
    waiting, played = [[]], 0
    while waiting:
        plan = waiting.pop()
        backend().tables = copy.deepcopy(start)
        answers, turns = stage.play(jobs, plan)
        order = [now for now, _, _ in turns]
        after(answers, order)
        played += 1
        for step in range(len(plan), len(turns)):
            _, ready, _ = turns[step]
            for other in ready:
                variant = order[:step] + [other]
                if other != order[step] and _switches(variant, turns) <= switches:
                    waiting.append(variant)
    return played


def _switches(order, turns):
    """How often a request that could have gone on was made to wait."""
    return sum(
        order[step] != order[step - 1] and order[step - 1] in turns[step][1] for step in range(1, len(order))
    )
