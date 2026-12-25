"""One attempt of the agent: its processes, its wires, and what is left of
them afterwards (ADR 28).

  the desk     a process: a request in, a person's yes or no out
  the agent    a process with an empty environment, and two wires
  this one     carries the door (the tool server is a thread of it) and the
               gate in front of the model, so that what was done and what was
               spent is known here, however the other two end

The desk, the tool server and the wires are version 1.0's, from ../agent.

evals/ops/world.py plays the incident, hands the door over and scores what
came of it, the same for the plain script and for this.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
BEFORE = os.path.join(os.path.dirname(HERE), "agent")
sys.path[:0] = [HERE, BEFORE, os.path.dirname(HERE)]
import approvals  # noqa: E402
import wire  # noqa: E402
from gate import ANSWERS_IN, Gate, Stop, redacted  # noqa: E402
from tool_server import ToolServer  # noqa: E402

# The seconds an attempt may run past its limit before its agent is ended for
# it: a request that was sent in time may still be on its way.
GRACE = ANSWERS_IN + 30


class AgentEnded(Exception):
    """The agent's process is over and the incident was not finished. That is
    the agent's own doing and is scored. Whatever else goes wrong here stops
    the run: a desk that did not open or a person whose hands failed says
    nothing about the agent."""


def settings():
    with open(os.path.join(HERE, "settings.json"), encoding="utf-8") as f:
        return json.load(f)


def prompt():
    with open(os.path.join(HERE, "prompt.md"), encoding="utf-8") as f:
        return f.read().strip()


class Runner:
    """What world.attempt calls as run(door, alert), for one run of one model."""

    def __init__(self, model, upstream, ledger, rules, how=None, sleep=None):
        self.model, self.upstream, self.ledger, self.rules = model, upstream, ledger, rules
        self.settings, self.sleep = how or settings(), sleep
        self.stopped = ""     # why the whole run has to stop, once it has to
        self.transcript = []  # what was said, attempt by attempt, for whoever reads the run

    def __call__(self, door, alert):
        try:
            ended = self._attempt(door, alert)
        except Exception as e:
            self.stopped = str(e) if isinstance(e, Stop) else "the kit broke, and not the agent: %s: %s" % (type(e).__name__, redacted(e))
            raise Stop(self.stopped) from None
        if ended != "finished":
            raise AgentEnded(ended)

    def _attempt(self, door, alert):
        """How the agent's process ended. Raises whatever was not its doing."""
        gate = Gate(door, self.ledger, self.upstream, self.model, self.settings, self.rules, **({"sleep": self.sleep} if self.sleep else {}))
        server = ToolServer(door, self.settings["longest_answer"])
        broke, open_wires, threads, over = [], [], [], threading.Event()

        def new_wire():
            mine, theirs = wire.pair()
            open_wires.append(wire.Wire(mine))
            return open_wires[-1], theirs

        def answers(on, handle):
            """A service on its own thread. If it breaks, that is kept, and its
            wire is closed so that nobody waits on it. What it says once the
            attempt is over is that the others are gone, and they were sent."""
            def serve():
                try:
                    on.serve(handle)
                except Exception as e:
                    if not (over.is_set() and isinstance(e, wire.Gone)):
                        broke.append(e)
                    on.close()
            threads.append(threading.Thread(target=serve, daemon=True))
            threads[-1].start()

        asker, desk_a = new_wire()
        seat, desk_b = new_wire()
        tools, agent_tools = new_wire()
        model, agent_model = new_wire()
        desk = agent = hands = None
        ended, late = "it did not say how it ended", ""
        with tempfile.TemporaryDirectory() as nowhere:
            try:
                desk = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(BEFORE, "approvals.py"), str(desk_a.fileno()), str(desk_b.fileno())],
                                        pass_fds=(desk_a.fileno(), desk_b.fileno()), env={}, cwd=nowhere, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                person, door.person = door.person, approvals.PersonAtTheDesk(asker, self.settings["person_waits"])
                hands = threading.Thread(target=approvals.sit, args=(seat, person), daemon=True)
                hands.start()
                answers(tools, server.handle)
                answers(model, gate.handle)
                agent = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(HERE, "loop.py"), str(agent_tools.fileno()), str(agent_model.fileno())],
                                         pass_fds=(agent_tools.fileno(), agent_model.fileno()), env={}, cwd=nowhere, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for s in (desk_a, desk_b, agent_tools, agent_model):
                    s.close()  # theirs alone now, so that their end is seen here
                given = {"alert": alert, "model": self.model, "prompt": prompt(), "settings": self.settings}
                try:
                    out, err = agent.communicate(json.dumps(given).encode(), timeout=max(1, self.rules["limits_per_attempt"]["seconds"] - door.now()) + GRACE)
                    lines = out.decode("utf-8", "replace").strip().splitlines()
                    ended = json.loads(lines[-1])["ended"] if agent.returncode == 0 and lines else "its process ended with %s: %s" % (
                        agent.returncode, " ".join(err.decode("utf-8", "replace").split())[-200:])
                except subprocess.TimeoutExpired:
                    ended = "it was still going %d s past its time" % GRACE
                    if gate.asking:
                        late = "the API had not answered %d s after the time of the attempt was up" % GRACE
            finally:
                over.set()
                gate.close()
                for p in (agent, desk):
                    if p is not None and p.poll() is None:
                        p.kill()
                for p in (agent, desk):
                    if p is not None:
                        p.wait()
                        for f in (p.stdin, p.stdout, p.stderr):
                            if f and not f.closed:
                                f.close()
                for w in open_wires:
                    w.close()
        for t in (*threads, hands):  # a request still on its way to the model is already on paper, at its most
            t.join(self.settings["person_waits"])
        gate.count()
        if hands.is_alive() or threads[0].is_alive():
            raise Stop("a person's hands or the tools were still at work %d s after the attempt" % self.settings["person_waits"])
        body, answer = gate.last or ({}, {})
        self.transcript.append({"ended": ended, "calls": gate.calls, "messages": body.get("messages", []) + ([{"role": "assistant", "content": answer["content"]}] if answer else [])})
        if gate.stopped:
            raise Stop(gate.stopped)
        if broke:
            raise broke[0]
        if late:
            raise Stop(late)
        if gate.lost_to_the_api():
            raise Stop("%d s went into waiting for the API, and that is what put the attempt over its limits" % gate.lost["seconds"])
        return ended
