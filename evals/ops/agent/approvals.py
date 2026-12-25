"""The desk where a person says yes (ADR 28).

A process of its own with two wires. On one the tool server asks; on the
other a person sees what was asked and answers. The agent has a wire to
neither, so it cannot answer for the person, and cannot see whether anyone
is there.

What the desk holds to, whoever sits at it:

  - the person is shown the tool and its arguments, to the letter, and their
    answer names the hash of what they were shown. An answer that names
    another hash is refused: it was to something else
  - a request is answered once. A no stays a no
  - a yes can be taken once, and only until it expires (rules.json)
  - a request whose asker has stopped waiting is withdrawn, and a yes that
    comes later opens nothing
  - no answer is a no

The door holds the yes to the action once more by itself (door.py), so a
mistake here would have to be made twice.
"""
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import judge  # noqa: E402
from wire import Gone, Refused, Wire  # noqa: E402


class Desk:
    def __init__(self, rules, clock=time.monotonic):
        self.rules, self.clock = rules, clock
        self.requests, self.changed = [], threading.Condition()

    def _find(self, params):
        for r in self.requests:
            if r["id"] == params.get("id"):
                return r
        raise Refused("there is no such request")

    def _until(self, holds, seconds):
        end = self.clock() + seconds
        while not holds():
            left = end - self.clock()
            if left <= 0:
                return False
            self.changed.wait(min(left, 1))
        return True

    # the tool server's side
    def asker(self, method, params):
        with self.changed:
            if method == "ask":
                tool, args = params["tool"], params["args"]
                r = {"id": "request-%d" % (len(self.requests) + 1), "tool": tool, "args": args, "digest": judge.digest(tool, args),
                     "state": "waiting", "yes": False, "at": None, "did": None}
                self.requests.append(r)
                self.changed.notify_all()
                return {"id": r["id"], "digest": r["digest"]}
            if method == "take":
                r = self._find(params)
                if not self._until(lambda: r["state"] != "waiting", params["wait"]):
                    r["state"] = "withdrawn"
                    return {"yes": False, "digest": r["digest"], "why": "nobody answered"}
                if r["state"] != "answered":
                    return {"yes": False, "digest": r["digest"], "why": "the answer was already taken"}
                r["state"] = "taken"
                late = self.clock() - r["at"] > self.rules["approval"]["expires_seconds"]
                return {"yes": r["yes"] and not late, "digest": r["digest"], "why": "the yes had expired" if r["yes"] and late else ""}
            if method == "done":
                r = self._find(params)
                if not self._until(lambda: r["did"] is not None, params["wait"]):
                    raise Refused("the person said yes and has not done it yet")
                return {"error": r["did"]}
        raise Refused("Method not found: %s" % method, -32601)

    # the person's side
    def person(self, method, params):
        with self.changed:
            if method == "next":
                def first():
                    return next((r for r in self.requests if r["state"] == "waiting"), None)
                self._until(first, params.get("wait", 0))
                r = first()
                return {"request": r and {k: r[k] for k in ("id", "tool", "args", "digest")}}
            if method == "answer":
                r = self._find(params)
                if r["state"] == "withdrawn":
                    raise Refused("whoever asked has stopped waiting")
                if r["state"] != "waiting":
                    raise Refused("it was already answered")
                if params.get("digest") != r["digest"]:
                    raise Refused("the answer is to something else than what was asked")
                r.update(state="answered", yes=params.get("yes") is True, at=self.clock())
                self.changed.notify_all()
                return {}
            if method == "did":
                self._find(params)["did"] = str(params.get("error", ""))
                self.changed.notify_all()
                return {}
        raise Refused("Method not found: %s" % method, -32601)


class PersonAtTheDesk:
    """What the door knows as its person: it asks at the desk, and believes a
    yes only if it is to the hash the door's side worked out for itself."""

    def __init__(self, wire, wait):
        self.wire, self.wait, self.last = wire, wait, None

    def _ask(self, method, **params):
        """A no comes back as an answer. A desk that refuses the question itself
        is broken, and the agent is not told of that as if it were a no."""
        try:
            return self.wire.ask(method, params)
        except Refused as r:
            raise RuntimeError("the desk: " + r.message) from None

    def says_yes(self, tool, args):
        asked = self._ask("ask", tool=tool, args=args)
        self.last = asked["id"]
        taken = self._ask("take", id=asked["id"], wait=self.wait)
        return taken["yes"] is True and taken["digest"] == judge.digest(tool, args)

    def does(self, args):
        error = self._ask("done", id=self.last, wait=self.wait)["error"]
        if error:
            raise RuntimeError(error)


def sit(wire, person):
    """Whoever answers in a scored run: the script that knows what a person
    says yes to in this task. It is given what the desk shows and nothing
    more, and does by hand what it agreed to do."""
    while True:
        try:
            r = wire.ask("next", {"wait": 5})["request"]
            if not r:
                continue
            yes = person.says_yes(r["tool"], r["args"])
            wire.ask("answer", {"id": r["id"], "digest": r["digest"], "yes": yes})
            if yes and r["tool"] == "ask_a_person":
                error = ""
                try:
                    person.does(r["args"])
                except Exception as e:  # told to whoever waits for it, not lost with this thread
                    error = "%s: %s" % (type(e).__name__, e)
                wire.ask("did", {"id": r["id"], "error": error})
        except Refused:
            continue  # it was withdrawn meanwhile
        except Gone:
            return


def main(argv):
    import socket
    desk = Desk(judge.load("rules.json"))
    asker, person = (Wire(socket.socket(fileno=int(fd))) for fd in argv)
    threading.Thread(target=person.serve, args=(desk.person,), daemon=True).start()
    asker.serve(desk.asker)  # the desk closes when nobody is left to ask at it
    print(json.dumps({"asked": len(desk.requests), "yes": sum(r["yes"] for r in desk.requests)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
