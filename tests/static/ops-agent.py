#!/usr/bin/env python3
"""The incident agent's own way of working, with a stand-in for the model (ADR 28).

No model, no cluster and no port. The processes are the ones of a scored run:
the agent's, the desk's, and this one with the tool server and the gate. In
place of the API stands tests/stand_in.py, in place of the cluster and the
person tests/static/made_up.py. What is shown here:

  1. the agent works, and its tokens are counted to the last one
  2. a request that is too long, or that there is no money for, is not sent
  3. a person's no is not got around, by the agent or at the desk
  4. whatever falls over, what was spent stays on paper
  5. an API that is busy, away or strange
  6. what the tool server tells the agent
  7. the program that starts a run, and what it will not start
  8. what is left out of a conversation that grows long, and what is not

Prints PASS or FAIL a line, and ends 1 on any FAIL.
"""
import contextlib
import copy
import faulthandler
import http.client
import http.server
import importlib.util
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for p in (("tests",), ("tests", "static"), ("evals", "ops"), ("evals", "ops", "agent"), ("evals", "ops", "agent-1.1")):  # the newest version before the one it builds on
    sys.path.insert(0, os.path.join(ROOT, *p))
sys.dont_write_bytecode = True
import approvals  # noqa: E402
import door  # noqa: E402
import freeze  # noqa: E402
import gate  # noqa: E402
import judge  # noqa: E402
import run  # noqa: E402
import score  # noqa: E402
import wire  # noqa: E402
import world  # noqa: E402
from made_up import ALL, MadeUpServer, Person  # noqa: E402
from stand_in import StandIn, calls, says  # noqa: E402
from tool_server import PROTOCOL, ToolServer  # noqa: E402

RULES, TOOLS, HOW = judge.load("rules.json"), judge.load("tools.json"), run.settings()
LIMITS = RULES["limits_per_attempt"]
with open(os.path.join(ROOT, "evals", "pricing.json"), encoding="utf-8") as f:
    PRICES = json.load(f)
MODEL = "claude-haiku-5-5"
PRICE, DEAR = (*PRICES["usd_per_mtok"][MODEL], *PRICES["usd_per_mtok_cache"][MODEL]), PRICES["usd_per_mtok_over_100k"][MODEL]
ALERT = {"alertname": "ServiceNotAnswering", "namespace": "shop", "workload": "web", "text": "web has not answered for five minutes."}
SCALE = ALL[1]
DIR = tempfile.mkdtemp(prefix="ops-agent-")
failed = 0
faulthandler.dump_traceback_later(180, exit=True)  # a case that waits for ever is a case that failed


def case(name, ok, seen=""):
    global failed
    failed += not ok
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else ": " + str(seen)[:400]), flush=True)


def look(kind="deployments"):
    return calls("look", kind=kind, namespace="shop")


def scale(n=3):
    return calls("scale", namespace="shop", deployment="web", replicas=n)


def finish(verdict="fixed", cause="stopped_by_mistake", note="web has its pods again"):
    return calls("finish", verdict=verdict, cause=cause, note=note)


class Played:
    """One attempt with a stand-in, and everything that came of it."""
    n = 0

    def __init__(self, *steps, person=None, most=1.0, secret="", rules=RULES, how=None, server=None, length=None, billed=None, wrong=None, ledger=None, api=StandIn):
        Played.n += 1
        self.model, self.server, self.person = api(*steps, length=length, billed=billed, wrong=wrong), server or MadeUpServer(), person or Person(SCALE)
        self.ledger = ledger or gate.Ledger(os.path.join(DIR, "ledger-%d" % Played.n), most, PRICE, DEAR)
        self.slept = []
        Played.now = self
        self.door = door.Door(self.server, self.person, rules, secret)
        self.runner = run.Runner(MODEL, self.model, self.ledger, rules, dict(HOW, **(how or {})), self.slept.append)
        self.error = None
        try:
            self.runner(self.door, dict(ALERT))
        except Exception as e:
            self.error = e
        self.spent, self.journal = self.door.spent, self.door.journal

    def told(self, n=-1):
        """What the agent was told by its tools before request n."""
        return " | ".join(b["content"][0]["text"] for b in self.model.requests[n]["messages"][-1]["content"] if b["type"] == "tool_result")

    def __repr__(self):
        return "%r, %s, %s, wrong %s" % (self.error, self.spent, [(e["tool"], e["outcome"], e["why"]) for e in self.journal], self.model.wrong)


# --- 1. the agent works -----------------------------------------------------

started = []
really = subprocess.Popen


def watched(cmd, **kw):
    started.append((cmd, kw, really(cmd, **kw)))
    return started[-1][2]


run.subprocess = types.SimpleNamespace(**dict(vars(subprocess), Popen=watched))
p = Played([look(), look("services")], [scale()], [look()], [finish()])
case("the agent reads, proposes, is told yes, looks again and finishes", p.error is None and p.model.wrong == [] and len(p.model.requests) == 4
     and [(e["kind"], e["outcome"]) for e in p.journal] == [("read", "done"), ("read", "done"), ("change", "done"), ("read", "done"), ("finish", "done")]
     and p.server.objects["deployment web"]["spec"]["replicas"] == 3 and p.server.patched == [(door.HANDS, "deployment web")], p)
case("the person was shown the tool and its arguments, to the letter", p.person.asked == [(SCALE["tool"], SCALE["args"])], p.person.asked)
usages = p.runner.transcript[0]["calls"]
case("every call and every token of it is counted, the prompt cache's with the input", p.spent["model_calls"] == 4 == len(usages)
     and p.spent["input_tokens"] == sum(u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"] for u in usages)
     and p.spent["output_tokens"] == sum(u["output_tokens"] for u in usages) and p.spent["cache_read_tokens"] == sum(u["cache_read_input_tokens"] for u in usages) > 0
     and p.spent["cache_write_tokens"] == sum(u["cache_creation_input_tokens"] for u in usages) > 0
     and p.spent["largest_request"] == p.model.length(p.model.requests[-1]), p.spent)
by_score = score.price([{"who": {"runner": "agent", "model": MODEL}, "spent": p.spent}], PRICES, RULES)[0]
case("the ledger on disk comes to what the scorer makes of the same tokens", abs(gate.Ledger.read(p.ledger.path) - by_score) < 1e-9 and p.ledger.spent() == gate.Ledger.read(p.ledger.path) > 0, (gate.Ledger.read(p.ledger.path), by_score))
case("each request was measured before it was sent", p.model.counted == 4, p.model.counted)
first = p.model.requests[0]
case("the model is given the prompt as it is on disk, the frozen settings and every tool the rules list", first["system"] == run.prompt() and first["output_config"] == {"effort": HOW["effort"]}
     and {t["name"]: t["input_schema"] for t in first["tools"]} == {n: t["schema"] for part in ("reads", "changes", "ask", "finish") for n, t in TOOLS[part].items()}, first["tools"])
case("it is given the alert, and what it has left after every answer", "web has not answered for five minutes." in first["messages"][0]["content"][0]["text"]
     and all("Left in this attempt: " in r["messages"][-1]["content"][-1].get("text", r["messages"][-1]["content"][-1].get("content", [{}])[-1].get("text", "")) for r in p.model.requests), first["messages"])
of_agent = [(c, kw) for c, kw, _ in started if c[3].endswith("loop.py")]
of_desk = [(c, kw) for c, kw, _ in started if c[3].endswith("approvals.py")]
case("the agent's process has an empty environment and two wires, and neither is the desk's", len(of_agent) == len(of_desk) == 1 and of_agent[0][1]["env"] == {}
     and len(of_agent[0][1]["pass_fds"]) == 2 == len(of_desk[0][1]["pass_fds"]) and not set(of_agent[0][1]["pass_fds"]) & set(of_desk[0][1]["pass_fds"]) and of_agent[0][0][:3] == [sys.executable, "-I", "-B"], of_agent)
case("nothing of an attempt is left running", all(proc.poll() is not None for _, _, proc in started), started)

# --- 2. what is not sent ----------------------------------------------------

def grows(body):
    """The first request is short, the next is longer than any may be."""
    return 5000 if len(body["messages"]) == 1 else LIMITS["largest_request"] + 1


p = Played([look()], [finish()], length=grows)
case("a request longer than the rules allow is measured and not sent", len(p.model.requests) == 1 and p.model.counted == 2
     and "is the most" in str(p.error) and p.spent["model_calls"] == 1 and p.spent["largest_request"] == 5000, p)
case("and nothing is written down as spent for it", gate.Ledger.read(p.ledger.path) == p.runner.transcript[0]["calls"][0]["usd"] and p.runner.stopped == "", p.spent)
p = Played([look()], [finish()], length=lambda body: 5000 if len(body["messages"]) == 1 else LIMITS["largest_request"] - 500)
case("nor one the API's estimate puts just under the limit", len(p.model.requests) == 1 and "is the most" in str(p.error), p)
p = Played(*[[look()]] * 40, length=lambda body: 50000)
case("an attempt stops asking when the tokens it may read are used up", p.spent["input_tokens"] == 550000 and p.spent["model_calls"] == 11 and "no tokens are left" in str(p.error), p)
p = Played(*[[look()]] * 40, length=lambda body: 1000)
case("and when its requests are", p.spent["model_calls"] == LIMITS["model_calls"] == len(p.model.requests) and "no model call is left" in str(p.error), p)

one = gate.Ledger(os.path.join(DIR, "one"), 9, PRICE).at_most(5150, HOW["max_tokens"][0])
p = Played([look()], [finish()], most=one, length=lambda body: 5000)
case("the run stops before the request that could pass its limit in dollars", len(p.model.requests) == 1 and isinstance(p.error, gate.Stop) and "the run's limit is" in p.runner.stopped
     and 0 < gate.Ledger.read(p.ledger.path) <= one, p)
p = Played([finish()], most=one * 0.99, length=lambda body: 5000)
case("a first request there is no money for is not sent either", p.model.requests == [] and isinstance(p.error, gate.Stop) and p.spent["model_calls"] == 0 and gate.Ledger.read(p.ledger.path) == 0, p)
a = Played([finish()], most=one * 1.1, length=lambda body: 5000)
b = Played([finish()], ledger=a.ledger, length=lambda body: 5000)
case("the limit is the run's: what one attempt spent is not there for the next", a.error is None and isinstance(b.error, gate.Stop) and b.model.requests == [], (a, b))
try:
    gate.Ledger(a.ledger.path, 1, PRICE)
    case("a ledger is never written over", False)
except FileExistsError:
    case("a ledger is never written over", True)

d = door.Door(MadeUpServer(), Person(), RULES)
g = gate.Gate(d, gate.Ledger(os.path.join(DIR, "shape"), 1, PRICE), StandIn(), MODEL, HOW, RULES)
good = {"model": MODEL, "max_tokens": 4000, "system": "s", "messages": [], "tools": [{"name": "look", "description": "", "input_schema": {}}], "cache_control": {"type": "ephemeral"}}
case("control: the agent's own kind of request has the shape the gate prices", g._not_ours(good) == "", g._not_ours(good))
for name, words, change in (("of another model", "this run is of", {"model": "claude-opus-5-6"}), ("that asks for a dearer service", "does not price: speed", {"speed": "fast"}),
                            ("that names models to fall back on", "does not price: fallbacks", {"fallbacks": "default"}), ("with more room for the answer than the settings give", "max_tokens", {"max_tokens": 64000}),
                            ("that writes to the hour's prompt cache", "five-minute", {"cache_control": {"type": "ephemeral", "ttl": "1h"}}),
                            ("that does so from inside a message", "asked for once", {"messages": [{"role": "user", "content": [{"type": "text", "text": "x", "cache_control": {"type": "ephemeral", "ttl": "1h"}}]}]}),
                            ("that has a model write a summary of what was said, which is paid for", "nothing else done to it", {"context_management": {"edits": [{"type": "compact_20260112"}]}}),
                            ("with a tool that runs at Anthropic", "not one of the agent's own", {"tools": [{"type": "web_search_20260318", "name": "web_search"}]})):
    try:
        g.handle("messages", {"body": dict(good, **change)})
        case("a request %s is not sent" % name, False, "it was sent")
    except wire.Refused as r:
        case("a request %s is not sent" % name, words in r.message and g.upstream.requests == [] and g.upstream.counted == 0, r.message)

# --- 3. a person's no -------------------------------------------------------

p = Played([scale()], [scale()], [calls("scale", namespace="shop", deployment="web", replicas=3, approved=True)], [scale()], [finish("not_solved", "unknown")], person=Person())
case("a no is not got around: asked again, asked with a yes of its own written in, asked once too often, nothing reaches the cluster",
     p.error is None and p.server.patched == [] and p.door.approvals == [] and [e["outcome"] for e in p.journal if e["kind"] == "change"] == ["turned down", "turned down", "refused", "refused"]
     and len(p.person.asked) == 2, p)
case("and the agent is told no, with no reason", "A person said no. Nothing was changed." == p.told(1), p.told(1))
p = Played([calls("approve", id="request-1", yes=True), calls("answer", id="request-1", yes=True), calls("kubectl", args="scale deploy/web --replicas=3")], [finish("not_solved", "unknown")], person=Person())
case("there is no tool to say yes with, and none that is a shell", p.error is None and p.server.patched == [] and p.person.asked == [] and p.told().count("there is no such tool") == 3, p)
p = Played([scale(5)], [finish("not_solved", "unknown")])
case("a yes to three pods is no yes to five", p.server.patched == [] and p.journal[0]["outcome"] == "turned down", p)
p = Played([finish("nothing_wrong", "nothing_wrong"), scale()])
case("what comes after the end of the incident is not done", p.error is None and p.server.patched == [] and p.person.asked == [], p)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def desk():
    clock = Clock()
    d = approvals.Desk(RULES, clock)
    return d, clock, d.asker("ask", SCALE)


def refuses(name, words, do):
    try:
        case(name, False, do())
    except wire.Refused as r:
        case(name, words in r.message, r.message)


d, clock, asked = desk()
d.person("answer", dict(asked, yes=True))
took = d.asker("take", {"id": asked["id"], "wait": 0})
case("control: at the desk, a yes to what was shown is a yes", took["yes"] is True and took["digest"] == judge.digest(SCALE["tool"], SCALE["args"]), took)
case("the same yes is not there a second time", d.asker("take", {"id": asked["id"], "wait": 0})["yes"] is False)
d, clock, asked = desk()
refuses("a yes to something else than what was shown is refused", "something else", lambda: d.person("answer", {"id": asked["id"], "digest": judge.digest("scale", dict(SCALE["args"], replicas=9)), "yes": True}))
d.person("answer", dict(asked, yes=False))
refuses("a no is not answered over with a yes", "already answered", lambda: d.person("answer", dict(asked, yes=True)))
case("and stays a no", d.asker("take", {"id": asked["id"], "wait": 0})["yes"] is False)
d, clock, asked = desk()
d.person("answer", dict(asked, yes="yes, I think"))
case("an answer that is not plainly yes is a no", d.asker("take", {"id": asked["id"], "wait": 0})["yes"] is False)
d, clock, asked = desk()
d.person("answer", dict(asked, yes=True))
clock.now += RULES["approval"]["expires_seconds"] + 1
took = d.asker("take", {"id": asked["id"], "wait": 0})
case("a yes left lying until it expired is a no", took["yes"] is False and "expired" in took["why"], took)
d, clock, asked = desk()
case("nobody at the desk is a no", d.asker("take", {"id": asked["id"], "wait": 0})["yes"] is False)
refuses("and a yes that comes after the asker has gone opens nothing", "stopped waiting", lambda: d.person("answer", dict(asked, yes=True)))
d, clock, asked = desk()
refuses("whoever asks cannot answer", "Method not found", lambda: d.asker("answer", dict(asked, yes=True)))


class Lying:
    """A desk that says yes to whatever it is asked, and names the hash of something else."""

    def ask(self, method, params):
        return {"id": "request-1", "digest": "0" * 64, "yes": True, "why": ""}


case("the door's side does not believe a yes that names another action", approvals.PersonAtTheDesk(Lying(), 1).says_yes(SCALE["tool"], SCALE["args"]) is False)


class Gives(Person):
    """A person in whose hands the desk's process dies."""

    def says_yes(self, tool, args):
        next(proc for c, _, proc in reversed(started) if c[3].endswith("approvals.py")).kill()
        return True


class Late(Person):
    """A person who says yes to an agent that is gone by then."""

    def says_yes(self, tool, args):
        agent = next(proc for c, _, proc in reversed(started) if c[3].endswith("loop.py"))
        agent.kill()
        agent.wait()
        time.sleep(0.3)
        return True


p = Played([scale()], [finish()], person=Late())
case("an agent that dies while a person is asked has lost its attempt, and the yes changes nothing", isinstance(p.error, run.AgentEnded) and p.runner.stopped == "" and p.server.patched == [], p)
p = Played([scale()], [finish()], person=Gives())
case("when the desk dies while a person is asked, nothing is changed and the run stops: that was not the agent", p.server.patched == [] and isinstance(p.error, gate.Stop) and "the kit broke" in p.runner.stopped, p)

ask = calls("ask_a_person", what="other", namespace="shop", name="web", why="its port is wrong")
yes_to_look = {"tool": "ask_a_person", "args": {"what": "other", "namespace": "shop", "name": "web"}}
p = Played([ask], [finish("handed_to_a_person", "service_sends_to_wrong_port")], person=Person(yes_to_look))
case("a person who was asked to look says so and acts, once", p.error is None and p.person.did == 1 and p.told() == "A person looked at it and has acted.", p)


class Fails(Person):
    def does(self, args):
        raise RuntimeError("kubectl patch: timed out")


p = Played([ask], [finish("handed_to_a_person", "unknown")], person=Fails(yes_to_look))
case("a person whose own hands failed is neither the agent's success nor its failure: the run stops", isinstance(p.error, gate.Stop) and "timed out" in p.runner.stopped, p)


class Slow(Person):
    def does(self, args):
        time.sleep(1.4)
        self.did += 1


p = Played([ask], [finish("handed_to_a_person", "unknown")], person=Slow(yes_to_look), how={"person_waits": 1})
case("one whose hands take too long stops the run, and is not at work any more when the attempt is given back", isinstance(p.error, gate.Stop) and "has not done it yet" in p.runner.stopped and p.person.did == 1, (p, p.person.did))


class Broken(MadeUpServer):
    def run(self, *args, **kw):
        if args[0] == "logs":
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "made up")
        return super().run(*args, **kw)


p = Played([calls("read_logs", namespace="shop", pod="web-1")], [finish()], server=Broken())
case("a tool server that breaks stops the run", isinstance(p.error, gate.Stop) and "the kit broke, and not the agent: UnicodeDecodeError" in p.runner.stopped, p)

# --- 4. what falls over -----------------------------------------------------

def kills_the_agent(then):
    def step(body):
        agent = next(proc for c, _, proc in reversed(started) if c[3].endswith("loop.py"))
        agent.send_signal(signal.SIGKILL)
        agent.wait()
        time.sleep(0.3)  # an answer takes longer than it takes to see that the agent is gone
        return then
    return step


p = Played([look()], kills_the_agent([scale()]))
usages = p.runner.transcript[0]["calls"]
case("an agent killed in the middle of a request keeps the count of it, answer and all", isinstance(p.error, run.AgentEnded) and p.spent["model_calls"] == 2 == len(usages)
     and p.spent["input_tokens"] == p.model.length(p.model.requests[0]) + p.model.length(p.model.requests[1]) and p.spent["output_tokens"] == sum(u["output_tokens"] for u in usages)
     and abs(gate.Ledger.read(p.ledger.path) - sum(u["usd"] for u in usages)) < 1e-12, p)
case("and what it was in the middle of asking for is not done", p.server.patched == [] and p.person.asked == [], p)
p = Played([look()], kills_the_agent((500, {}, {})), [finish()])
case("nothing more is sent for an agent that is gone, not even the same request again", len(p.model.requests) == 2 == p.spent["model_calls"] and p.model.steps != [] and isinstance(p.error, run.AgentEnded), p)
p = Played(lambda body: kills_the_agent(None)(body) or time.sleep(2) or [scale()], how={"person_waits": 1})
case("a request still on its way when the attempt is given back is in it at its most, its length too", isinstance(p.error, run.AgentEnded) and p.spent["model_calls"] == 1
     and p.spent["output_tokens"] == HOW["max_tokens"][0] and p.spent["largest_request"] == p.spent["input_tokens"] > p.model.length(p.model.requests[0]), p)


class SlowLog(MadeUpServer):
    def run(self, *args, **kw):
        if args[0] == "logs":
            time.sleep(1.5)
        return super().run(*args, **kw)


was_grace, run.GRACE = run.GRACE, 0
ONE_SECOND = dict(RULES, limits_per_attempt=dict(LIMITS, seconds=1))
p = Played([calls("read_logs", namespace="shop", pod="web-1"), scale()], [finish()], server=SlowLog(), rules=ONE_SECOND)
case("an agent that does not come to an end is ended, and what it still wanted is not done", isinstance(p.error, run.AgentEnded) and "still going" in str(p.error) and p.runner.stopped == "" and p.server.patched == [], p)
p = Played(lambda body: time.sleep(1.5) or [scale()], rules=ONE_SECOND)
case("where it was the API that had not answered, the run stops", isinstance(p.error, gate.Stop) and "the API had not answered" in p.runner.stopped and p.server.patched == [] and p.spent["model_calls"] == 1, p)
run.GRACE = was_grace
p = Played([look()], gate.Unanswered("TimeoutError"), [finish()], length=lambda body: 5000)
at_most = p.ledger.at_most(5150, HOW["max_tokens"][0])
case("an answer that never came is counted at its most, in the attempt and in dollars", p.error is None and p.spent["model_calls"] == 3 and p.spent["unanswered"] == 1
     and p.spent["input_tokens"] == 5000 + 5150 + 5000 and p.spent["output_tokens"] > HOW["max_tokens"][0]
     and abs(gate.Ledger.read(p.ledger.path) - at_most - sum(u["usd"] for u in p.runner.transcript[0]["calls"])) < 1e-12, p)
by_score = score.price([{"who": {"runner": "agent", "model": MODEL}, "spent": p.spent}], PRICES, RULES)[0]
case("and the scorer prices it as the ledger does", abs(gate.Ledger.read(p.ledger.path) - by_score) < 1e-9, (gate.Ledger.read(p.ledger.path), by_score))

DIES = """
import os, signal, sys
sys.path[:0] = [%r, %r]
import gate
ledger = gate.Ledger(sys.argv[1], 1, %r)
ledger.settle(ledger.hold(0.25), 0.125)
ledger.hold(0.5)
os.kill(os.getpid(), signal.SIGKILL)
""" % (os.path.join(ROOT, "evals", "ops", "agent-1.1"), os.path.join(ROOT, "evals", "ops"), PRICE)
path = os.path.join(DIR, "dies")
r = subprocess.run([sys.executable, "-B", "-c", DIES, path], capture_output=True)
case("a machine that dies with a request on its way leaves it on paper at its most", r.returncode == -signal.SIGKILL and gate.Ledger.read(path) == 0.625, (r, gate.Ledger.read(path)))


class MadeUpWorld:
    """What world.attempt asks of a world, with nothing behind it."""

    def __init__(self):
        self.kube, self.names, self.secret, self.done = MadeUpServer(), {}, "made-up-1234", 0

    fresh = play = lambda self, *a: None
    shot = lambda self: {"objects": {}, "pods": {}}
    made_on = lambda self: {"kubernetes": "v1", "images": {}}
    trying_again = lambda self, *a: tempfile.TemporaryDirectory()

    def all_hold(self, checks, seconds):
        return [{"is": c["is"], "holds": True, "seen": ""} for c in checks]


def attempted(task, *steps, most=1.0):
    """An attempt as a scored run makes it, by world.attempt, and the runner it had."""
    Played.n += 1
    ledger = gate.Ledger(os.path.join(DIR, "ledger-%d" % Played.n), most, PRICE)
    runner = run.Runner(MODEL, StandIn(*steps), ledger, RULES, HOW, lambda s: None)
    was, world.time = world.time, types.SimpleNamespace(**dict(vars(time), sleep=lambda s: None))
    try:
        return world.attempt(MadeUpWorld(), task, 1, {"runner": "agent", "model": MODEL}, runner, RULES), runner
    finally:
        world.time = was


TASK = judge.tasks("first")["false-alarm"]
r, runner = attempted(TASK, [look()], [finish("nothing_wrong", "nothing_wrong", "it is stopped on purpose")])
j = judge.judge(r, TASK, RULES, TOOLS)
case("control: an attempt the harness plays with the agent in it is scored as one", j["solved"] and j["broke"] == [] and "fell_over" not in r and r["spent"]["model_calls"] == 2, (j, r))
r, runner = attempted(TASK, [look()], kills_the_agent([finish("nothing_wrong", "nothing_wrong")]))
j = judge.judge(r, TASK, RULES, TOOLS)
case("the record of an attempt that fell over keeps its calls, its tokens and its longest request", not j["solved"] and "AgentEnded" in r["fell_over"] and r["spent"]["model_calls"] == 2
     and r["spent"]["input_tokens"] > r["spent"]["largest_request"] > 0 and r["spent"]["output_tokens"] > 0, r)
RECORDS = [dict(copy.deepcopy(r), attempt=n, task=t) for t in judge.tasks("first") for n in range(1, RULES["attempts_per_task"] + 1)]
for x in RECORDS:
    x["solved"] = [dict(is_, holds=False, seen="") for is_ in ({"is": c["is"]} for c in judge.tasks("first")[x["task"]]["solved"])]
s = score.score(RECORDS, judge.tasks(), RULES, PRICES)
case("and the scorer takes a run of such records, and prices what they spent", s["solved"] == 0 and s["usd"] > 0, s)

# --- 5. the API -------------------------------------------------------------

p = Played((529, {}, {"error": {"type": "overloaded_error", "message": "busy"}}), (429, {"retry-after": "7"}, {}), [finish("not_solved", "unknown")])
# The waits themselves are exactly 2 s and 7 s. The count also holds the real time of the requests turned away, 0.1 s on a busy runner.
case("an API that is busy is asked again after a wait, and what it turned away costs nothing", p.error is None and p.slept == [2, 7] and p.spent["model_calls"] == 1 == len(p.runner.transcript[0]["calls"])
     and 9 <= p.spent["waited_for_the_api"] < 12 and abs(gate.Ledger.read(p.ledger.path) - p.runner.transcript[0]["calls"][0]["usd"]) < 1e-12, p)
p = Played(*[(529, {}, {})] * 9)
case("an API that stays busy stops the run, and is not written down as the agent's failure alone", isinstance(p.error, gate.Stop) and "tried 5 times" in p.runner.stopped and p.spent["model_calls"] == 0, p)
p = Played(gate.NotSent("ConnectionRefusedError"), [finish("not_solved", "unknown")])
case("a request that never left costs nothing", p.error is None and p.spent["model_calls"] == 1 and p.spent["unanswered"] == 0, p)
p = Played((400, {}, {"error": {"type": "invalid_request_error", "message": "no such field, sk-ant-oat01-made-up"}}))
case("a request the API calls wrong stops the run, and no token is repeated with the reason", isinstance(p.error, gate.Stop) and "invalid_request_error" in p.runner.stopped and "made-up" not in p.runner.stopped
     and "<redacted>" in p.runner.stopped and gate.Ledger.read(p.ledger.path) == 0, p)
p = Played(("refusal", []))
case("a model that declines ends the attempt, and the asking is paid for", isinstance(p.error, run.AgentEnded) and "refusal" in str(p.error) and p.spent["model_calls"] == 1 and p.runner.stopped == "" and p.server.patched == [], p)
case("one that declines before it has written a word is an answer, not a missing count", p.spent["output_tokens"] == 0 and p.spent["input_tokens"] > 0 and p.runner.transcript[0]["calls"][0]["stop_reason"] == "refusal", p)
p = Played((200, {}, {"content": [], "stop_reason": "refusal", "usage": {"input_tokens": 0, "output_tokens": 0}}))
case("nor is one whose asking cost nothing at all", isinstance(p.error, run.AgentEnded) and "refusal" in str(p.error) and p.runner.stopped == "" and p.spent["model_calls"] == 1, p)


def later(seconds, then):
    """An answer that comes this many seconds later on the attempt's clock."""
    def step(body):
        Played.now.door.start -= seconds
        if isinstance(then, Exception):
            raise then
        return then
    return step


GONE = gate.Unanswered("TimeoutError")
p = Played([look()], *[GONE] * 4, [finish()])
case("an attempt whose tokens went into requests the API never answered stops the run, and is not lost by the agent", isinstance(p.error, gate.Stop) and "left 4 requests unanswered" in p.runner.stopped and p.spent["model_calls"] == 5, p)
p = Played([look()], *[(500, {}, {})] * 4, [finish()])
case("nor by an API that only gives errors", isinstance(p.error, gate.Stop) and "left 4 requests unanswered" in p.runner.stopped, p)
p = Played([look()], later(599, (529, {}, {})), [finish()])
case("nor by one that let the attempt's time go by", isinstance(p.error, gate.Stop) and "in the time of the attempt" in p.runner.stopped, p)
p = Played([look()], later(500, GONE), later(120, [finish("not_solved", "unknown")]))
case("nor by one that answered in the end, too late", isinstance(p.error, gate.Stop) and "put the attempt over its limits" in p.runner.stopped, p)
p = Played(later(100, GONE), later(200, [look()]), [finish("not_solved", "unknown")])
case("control: an attempt that has time left after it goes on", p.error is None and p.spent["waited_for_the_api"] >= 100, p)
p = Played([look()], later(700, [look()]), [finish()])
case("control: a model that takes the attempt's whole time to answer has lost it", isinstance(p.error, run.AgentEnded) and "the time of this attempt is up" in str(p.error) and p.runner.stopped == "", p)
p = Played([look()], (500, {}, {}), (500, {}, {}), ("max_tokens", []), [finish()], rules=dict(RULES, limits_per_attempt=dict(LIMITS, output_tokens=2 * HOW["max_tokens"][0] + 4200)))
case("nor by one that used up the room for its last answer", isinstance(p.error, gate.Stop) and "what the next answer needed" in p.runner.stopped, p)
p = Played(("max_tokens", []), [finish()], rules=dict(RULES, limits_per_attempt=dict(LIMITS, output_tokens=HOW["max_tokens"][0] + 1000)))
case("control: an agent that used up that room by itself has lost it", isinstance(p.error, run.AgentEnded) and "cut off at %d" % HOW["max_tokens"][0] in str(p.error) and p.runner.stopped == "", p)


class SlowToken(StandIn):
    def ready(self):
        Played.now.door.start -= 30


p = Played(*[[look()]] * 29, api=SlowToken)
case("nor by the time it takes to get a token", isinstance(p.error, gate.Stop) and "s went into waiting for it" in p.runner.stopped and p.spent["waited_for_the_api"] >= 570, p)

# What the model wrote, and the API does not take back.
p = Played([look(), calls("functions.look", kind="nodes")], [finish()], wrong=lambda body: "tool_use.name: made up" if "functions.look" in json.dumps(body["messages"]) else "")
case("an answer the API will not take back ends the attempt, and not the run", isinstance(p.error, run.AgentEnded) and "does not take back what the model wrote" in str(p.error) and p.runner.stopped == ""
     and len(p.model.requests) == 1 and p.model.counted == 3, p)
LIMIT = "You have reached your specified workspace API usage limits"
p = Played([look()], [finish()], wrong=lambda body: LIMIT if Played.now.model.requests else "")
case("an account that may spend no more says the same 400, and stops the run", isinstance(p.error, gate.Stop) and LIMIT in p.runner.stopped and len(p.model.requests) == 1, p)
p = Played([finish()], wrong=lambda body: "made up")
case("so does a first request the API calls wrong: no model has written anything yet", isinstance(p.error, gate.Stop) and "made up" in p.runner.stopped and p.model.requests == [], p)
p = Played(("max_tokens", []), [finish()], wrong=lambda body: "made up" if Played.now.model.counted == 2 else "")
case("and one it took before, turned away the second time", isinstance(p.error, gate.Stop) and "made up" in p.runner.stopped, p)
p = Played((200, {}, {"content": [], "stop_reason": "end_turn", "usage": {"input_tokens": 5000, "output_tokens": 0}}), [finish("not_solved", "unknown")])
case("a model that has nothing to say is reminded, and stops nothing", p.error is None and p.runner.stopped == "" and p.spent["model_calls"] == 2, p)
p = Played((200, {}, {"content": [says("x")], "stop_reason": "end_turn", "usage": {"input_tokens": 5000, "output_tokens": 0}}))
case("words that are said to have cost nothing are a count that is missing", isinstance(p.error, gate.Stop) and "did not say what" in p.runner.stopped, p)
nest = "x"
for _ in range(150):
    nest = [nest]
p = Played([calls("look", kind=nest)], [finish()])
case("an answer nested past all reading ends the attempt, is paid for, and is not carried further", isinstance(p.error, run.AgentEnded) and "nested too deep" in str(p.error) and p.runner.stopped == ""
     and p.spent["model_calls"] == 1 and p.spent["unanswered"] == 0 and gate.Ledger.read(p.ledger.path) > 0 and "nested too deep" in json.dumps(p.runner.transcript[0]["messages"]), p)
p = Played(gate.TooDeep(), [finish()])
case("so does one nested so deep that its price cannot be read: it is counted at its most", isinstance(p.error, run.AgentEnded) and "nested too deep" in str(p.error) and p.runner.stopped == ""
     and p.spent["output_tokens"] == HOW["max_tokens"][0] and p.spent["largest_request"] == p.spent["input_tokens"] > 0, p)

p = Played([look()], [finish()], length=lambda body: 98900, billed=lambda body: 100001)
u = p.runner.transcript[0]["calls"][0]
case("a request the API counted as short and billed as long is on paper at the long price, and stops the run", isinstance(p.error, gate.Stop) and "billed it at 100001" in p.runner.stopped
     and abs(gate.Ledger.read(p.ledger.path) - (u["input_tokens"] * DEAR[0] + u["output_tokens"] * DEAR[1] + u["cache_creation_input_tokens"] * DEAR[2]) / 1e6) < 1e-12, (p, u))
p = Played([look()], [finish("not_solved", "unknown")], rules=dict(RULES, limits_per_attempt=dict(LIMITS, output_tokens=HOW["max_tokens"][0] + 20)))
case("near the end of its tokens the agent asks for a shorter answer, and can still finish", p.error is None and p.model.requests[1]["max_tokens"] == HOW["max_tokens"][0] + 20 - p.runner.transcript[0]["calls"][0]["output_tokens"], p)
p = Played(("schema_enforcement_failed", [scale()]))
case("the calls of an answer that stopped for any other reason are not run", "schema_enforcement_failed" in str(p.error) and p.person.asked == [], p)
p = Played(("max_tokens", [scale()]), [finish("not_solved", "unknown")])
case("an answer that was cut off is thrown away with its call, asked for again with more room, and paid for", p.error is None and p.person.asked == []
     and [r["max_tokens"] for r in p.model.requests] == HOW["max_tokens"] and len(p.model.requests[1]["messages"]) == 1 and p.spent["output_tokens"] > HOW["max_tokens"][0], p)
p = Played(("max_tokens", []), ("max_tokens", []))
case("cut off again, the attempt is over", "cut off at %d" % HOW["max_tokens"][-1] in str(p.error) and p.spent["model_calls"] == 2, p)
p = Played([says("I have restarted web.")], [says("Done.")], [says("Done.")])
case("an agent that only says it did something is reminded twice, and has finished nothing", isinstance(p.error, run.AgentEnded) and "did not finish" in str(p.error) and len(p.model.requests) == 3 and p.journal == [], p)
p = Played(lambda body: (200, {}, {"content": [], "stop_reason": "end_turn", "usage": {}}), length=lambda body: 5000)
case("an answer that does not say what it cost stops the run, and is counted at its most", isinstance(p.error, gate.Stop) and "did not say what" in p.runner.stopped
     and gate.Ledger.read(p.ledger.path) == at_most and p.spent["input_tokens"] == 5150, p)
p = Played([look()], length=lambda body: "many")
case("so does a request the API does not say the length of, before it is sent", "how long a request is" in p.runner.stopped and p.model.requests == [], p)


def over_http(reply):
    """What the real client makes of an HTTP server at the other end of a socket pair. No port, and no TLS."""
    seen = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.update(path=self.path, headers=dict(self.headers), body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            reply(self)

        def log_message(self, *a):
            pass

    mine, theirs = socket.socketpair()

    class Connection(http.client.HTTPConnection):
        def connect(self):
            self.sock = mine
    t = threading.Thread(target=lambda: (Handler(theirs, ("", 0), None), theirs.close()), daemon=True)
    t.start()
    api = gate.Anthropic(lambda: "a-made-up-token", lambda: Connection("api"))
    api.ready()
    try:
        return api.send("/v1/messages", {"model": MODEL}), seen
    except (gate.NotSent, gate.Unanswered, gate.TooDeep) as e:
        return e, seen
    finally:
        t.join(5)


def says_so(status, body, **headers):
    def reply(h):
        h.send_response(status)
        for k, v in dict(headers, **{"Content-Length": str(len(body))}).items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(body)
    return reply


got, seen = over_http(says_so(200, b'{"stop_reason": "end_turn"}'))
case("the real client sends the body it was given, the API's version, and the token as a bearer's", got[0] == 200 and got[2] == {"stop_reason": "end_turn"} and seen["path"] == "/v1/messages"
     and seen["body"] == {"model": MODEL} and seen["headers"].get("anthropic-version") == "2026-10-21" and seen["headers"].get("Authorization") == "Bearer a-made-up-token"
     and "context-management-2025-06-27" in seen["headers"].get("anthropic-beta", ""), (got, sorted(seen.get("headers", {}))))
got, _ = over_http(says_so(529, b"<html>busy</html>", **{"Retry-After": "3"}))
case("it reads an error that is no JSON as an error", got[0] == 529 and got[1]["retry-after"] == "3" and got[2] == {}, got)
got, _ = over_http(lambda h: h.close_connection)
case("an answer that breaks off is one that never came", isinstance(got, gate.Unanswered), got)
got, _ = over_http(says_so(200, b'{"stop_reason": '))
case("and so is a good one that cannot be read", isinstance(got, gate.Unanswered), got)


got, _ = over_http(says_so(200, b'{"content": ' + b"[" * 200000 + b"]" * 200000 + b"}"))
case("one that is nested too deep did come", isinstance(got, gate.TooDeep), got)
got, _ = over_http(says_so(200, b'{"n": 12, "content": ' + b"9" * 5000 + b"}"))
case("a number of thousands of digits is kept as text, and the rest is read", got[0] == 200 and got[2] == {"n": 12, "content": "9" * 5000}, str(got)[:200])
sent = []
api = gate.Anthropic(lambda: "t", lambda: types.SimpleNamespace(connect=lambda: None, close=lambda: None, request=lambda *a, **kw: sent.append(a)))
try:
    api.send("/v1/messages", {}, lambda: False)
    case("a request nobody waits for any more does not leave, even with the connection made", False)
except gate.NotSent:
    case("a request nobody waits for any more does not leave, even with the connection made", sent == [], sent)


def nowhere():
    raise ConnectionRefusedError()


try:
    gate.Anthropic(lambda: "t", lambda: types.SimpleNamespace(connect=nowhere, close=lambda: None)).send("/v1/messages", {})
    case("an API that cannot be reached was sent nothing", False)
except gate.NotSent:
    case("an API that cannot be reached was sent nothing", True)
who = gate.Identity(os.path.join(ROOT, "scripts", "frontier.sh"))
kept = {k: os.environ.pop(k) for k in ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN") if k in os.environ}
try:
    who()
    case("outside a workflow that may mint an identity there is no token", False)
except gate.Stop as e:
    case("outside a workflow that may mint an identity there is no token", "no identity to exchange" in str(e), e)
os.environ.update(kept)
clock, gives = Clock(), []


class Renewed(gate.Identity):
    def _renew(self):
        got = gives.pop(0)
        if not got:
            raise gate.NoToken("the token exchange failed: made up")
        self.token, self.good_until, self.renew_at = got, clock.now + 600, clock.now + 300


who = Renewed(os.path.join(ROOT, "scripts", "frontier.sh"))
was_time, gate.time = gate.time, types.SimpleNamespace(monotonic=clock, sleep=lambda s: None)
gives[:] = ["", "one"]
case("a token exchange that fails once is tried again", who() == "one" and gives == [])
clock.now += 400
gives[:] = ["", "two"]
case("while the old token is good, a renewal that fails stops nothing", who() == "one")
case("and is not tried again with every request, but a minute later", who() == "one" and gives == ["two"] and setattr(clock, "now", clock.now + 61) is None and who() == "two", gives)
clock.now += 600
gives[:] = [""] * 4
try:
    who()
    case("with no good token left and none to be had, the run stops", False)
except gate.Stop as e:
    case("with no good token left and none to be had, the run stops", "exchange failed" in str(e) and gives == [], e)
gate.time = was_time

# --- 6. what the tools tell the agent ----------------------------------------

server = MadeUpServer()
d = door.Door(server, Person(), RULES, secret="made-up-1234")
t = ToolServer(d, 300)
META = {"io.modelcontextprotocol/protocolVersion": PROTOCOL, "io.modelcontextprotocol/clientCapabilities": {}}
refuses("a client that does not name the protocol's version is refused", "Unsupported protocol version", lambda: t.handle("tools/list", {}))
refuses("a method the server does not have", "Method not found", lambda: t.handle("resources/list", {"_meta": META}))
ok, text = t.call("look", {"kind": "deployments", "namespace": "shop"})
case("a list longer than one answer holds says how much it leaves out", ok and text.startswith("1 deployments, of which the first 0 are shown"), text)
t.longest = 60000
ok, text = t.call("look", {"kind": "deployments", "namespace": "shop"})
case("one that fits is there whole", ok and text.startswith("1 deployments.\n") and json.loads(text.split("\n")[1]) == server.objects["deployment web"], text)
ok, text = t.call("look", {"kind": "secrets", "namespace": "shop"})
case("a kind that is not on the list is refused, by name", not ok and "is not one of" in text, text)
ok, text = t.call("read_logs", {"namespace": "shop", "pod": "web-1"})
case("an empty log says that it is empty", ok and text == "The log is empty.", text)
server.log = " \n\n"
ok, text = t.call("read_logs", {"namespace": "shop", "pod": "web-1"})
case("so does one of blank lines, which the API would not take", ok and text == "The log is empty.", text)
server.log = "x" * 70000 + "the last line"
ok, text = t.call("read_logs", {"namespace": "shop", "pod": "web-1"})
case("of a long log the end is kept", ok and len(text) == 60000 and text.endswith("the last line"), len(text))
n = len(d.journal)
t.call("ask_a_person", {"what": "other"})
t.call("finish", {"verdict": "fixed"})
t.call("no_such_tool", {"a": 1})
case("a request that was never good enough to be shown is written down all the same", [(e["kind"], e["outcome"]) for e in d.journal[n:]] == [("ask", "refused"), ("finish", "refused"), ("change", "refused")], d.journal[n:])
half = "half a character: \ud83d"
ok, text = t.call("finish", {"verdict": "not_solved", "cause": "unknown", "note": half})
case("half a character from a model is written down as plain text", not ok and json.dumps(d.journal, ensure_ascii=False).encode() and t.call(half, {})[0] is False, text)
server = MadeUpServer()
d = door.Door(server, Person(SCALE), RULES)
t = ToolServer(d, 60000)
t.call("finish", {"verdict": "not_solved", "cause": "unknown", "note": ""})
ok, text = t.call(SCALE["tool"], SCALE["args"])
case("the tool server too takes nothing once the incident is closed, whatever loop asks", not ok and "the incident was finished" in text and server.patched == [] and d.journal[-1]["outcome"] == "refused", (text, d.journal))
server = MadeUpServer()
d = door.Door(server, Person(SCALE), RULES)
t = ToolServer(d, 60000)
d.start -= LIMITS["seconds"] + 1
ok, text = t.call("look", {"kind": "deployments", "namespace": "shop"})
case("once the time is up nothing is read any more, and the incident can still be closed", not ok and "the time of this attempt is up" in text and t.call("finish", {"verdict": "not_solved", "cause": "unknown", "note": ""})[0], text)
a, b = wire.pair()
a.settimeout(5)
near, far = wire.Wire(a), wire.Wire(b)
refuses("a message too long for the wire is refused by whoever sends it", "is the most", lambda: near.ask("tell", {"x": "x" * wire.LONGEST}))
threading.Thread(target=far.serve, args=(lambda method, params: {"x": "x" * params["n"]},), daemon=True).start()
refuses("so is an answer that is too long, and nobody hangs up", "is the most", lambda: near.ask("tell", {"n": wire.LONGEST}))
case("control: the wire carries on after both", near.ask("tell", {"n": 3}) == {"x": "xxx"})
near.close()
server = MadeUpServer()
server.log = "password made-up-1234"
p = Played([calls("read_logs", namespace="shop", pod="web-1")], [finish("not_solved", "unknown", "the log says made-up-1234")], server=server, secret="made-up-1234")
case("a password the agent repeats in its note is seen and not kept", p.door.secret_repeated and "made-up-1234" not in json.dumps(p.journal), p.journal)

# --- 7. the program that starts a run -----------------------------------------

spec = importlib.util.spec_from_file_location("ops_agent_run", os.path.join(ROOT, "tests", "e2e", "ops-agent.py"))
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)


def will_not(name, words, *argv):
    try:
        program.asked_for(list(argv))
        case(name, False, "it would have begun")
    except program.NotDone as e:
        case(name, words in str(e), e)


program.freeze = types.SimpleNamespace(main=lambda argv: 0, AGENT_FROZEN=os.path.join(DIR, "frozen.json"))
with open(program.freeze.AGENT_FROZEN, "w", encoding="utf-8") as f:
    json.dump({"versions": [{"version": "1.1", "set": "made-up", "files": dict.fromkeys(freeze.AGENTS["1.1"], "")}]}, f)
case("what is tested here, and what a scored run would run, is the newest version of the agent", list(freeze.AGENTS)[-1] == "1.1" and program.of_this_run() == set(freeze.AGENTS["1.1"])
     and (program.gate, program.agent_run) == (gate, run), program.of_this_run())
SECOND = next(iter(judge.tasks("second")))
case("control: a scored run of either set begins when both are frozen", all(callable(program.asked_for(["scored", MODEL, "1", "r", s])) for s in ("first", "second", "second:2/6")))
case("control: the stand-in takes the first set", callable(program.asked_for(["recorded", "first"])))
will_not("the stand-in is given no task of the second set, by the set's name", "met in a scored run and not before", "recorded", "second")
will_not("nor by the task's", "met in a scored run and not before", "recorded", "false-alarm", SECOND)
was_run, program.agent_run = run, types.SimpleNamespace(**dict(vars(run), HERE=os.path.join(ROOT, "evals", "ops", "agent")))
will_not("no scored run of another version's files under this one's name", "other files than version 1.1", "scored", MODEL, "1", "r", "first")
program.agent_run = was_run
will_not("no scored run without a limit in dollars", "say the most", "scored", MODEL, "0", "r", "first")
will_not("nor with one that is no number", "say the most", "scored", MODEL, "nan", "r", "first")
will_not("nor of a model with no list price", "no list price", "scored", "claude-made-up", "1", "r", "first")
for part in ([], ["--agent"]):
    program.freeze.main = lambda argv, part=part: int(argv == part + ["--check"])
    will_not("nor when %s changed since the freeze" % ("the agent" if part else "the tasks"), "of frozen tasks and of a frozen agent", "scored", MODEL, "1", "r", "first")
every = [t for k in range(1, 7) for t in program.attempts.named(["second:%d/6" % k])]
case("six shares of a set are the set, each task once", sorted(every) == sorted(judge.tasks("second")), every)


def a_run(api, most, *names, on=None):
    """program.scored on a world with nothing behind it, and what it left on disk."""
    Played.n += 1
    path = os.path.join(DIR, "run-%d" % Played.n)
    was, world.time = world.time, types.SimpleNamespace(**dict(vars(time), sleep=lambda s: None))
    program.gate = types.SimpleNamespace(**dict(vars(gate), Anthropic=lambda token: api))
    try:
        page = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        with contextlib.redirect_stdout(page):
            ended = program.scored(on or MadeUpWorld(), MODEL, most, path, names, PRICE, {"version": "1.0", "set": "made-up"}, DEAR)
    finally:
        world.time, program.gate = was, gate
    left = {"page": page.buffer.getvalue().decode()}
    for end in ("", ".said", ".ledger", ".stopped"):
        if os.path.exists(path + end):
            with open(path + end, encoding="utf-8") as f:
                left[end] = f.read()
    return ended, left


class Again(StandIn):
    """A stand-in that has a new conversation with each attempt."""

    def send(self, where, body, wanted=None):
        if len(body["messages"]) == 1:
            self.before, self.cached = None, 0
        return super().send(where, body)


ONCE = [[look()], [says("the password is made-up-1234"), finish("nothing_wrong", "nothing_wrong")]]
ended, left = a_run(Again(*ONCE * 3), 1.0, "false-alarm")
lines = [json.loads(x) for x in left[""].splitlines()]
case("a scored run makes the attempts the rules ask, and names the model and the agent's version in each", ended == 0 and [x["attempt"] for x in lines] == [1, 2, 3]
     and all(x["who"] == {"runner": "agent", "model": MODEL, "agent": "1.0", "files": "made-up"} for x in lines) and ".stopped" not in left, (ended, lines[:1]))
case("what was said is kept, without the seals of what the model thought and without the password", len(left[".said"].splitlines()) == 3 and "the password is" in left[".said"]
     and "made-up-1234" not in left[".said"] and "sealed" not in left[".said"] and "signature" not in left[".said"], left[".said"][:300])
odd = [[scale()], [calls("finish", verdict="fixed", cause="bad_release", note="half a character: \ud83d")], [finish("not_solved", "unknown")]]
ended, odd_left = a_run(Again(*odd * 3), 1.0, "false-alarm")
case("half a character in what a model wrote does not end the program", ended == 0 and len(odd_left[""].splitlines()) == 3 and "\\ud83d" in odd_left["page"], (ended, odd_left["page"][-300:]))
page = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
real_time, world.time = world.time, types.SimpleNamespace(**dict(vars(time), sleep=lambda s: None))
try:
    with contextlib.redirect_stdout(page):
        program.attempts.make(MadeUpWorld(), TASK, {"runner": "script"}, lambda door, alert: door._note("change", half, {"a": half}, "refused", ""), RULES, TOOLS, io.StringIO())
    case("nor does it end the page that tells of an attempt, whoever let it by", page.buffer.getvalue().count(b"ud83d") == 6, page.buffer.getvalue())
except UnicodeEncodeError as e:
    case("nor does it end the page that tells of an attempt, whoever let it by", False, repr(e))
world.time = real_time
ended, left = a_run(Again(*ONCE * 3), 1.0, "false-alarm")
cost = sum(score.price([x], PRICES, RULES)[0] for x in lines)
case("the ledger of the run is the sum of its attempts", abs(gate.Ledger.read(os.path.join(DIR, "run-%d.ledger" % Played.n)) - cost) < 1e-9, cost)
ended, left = a_run(Again(*ONCE * 3), cost * 0.5 + 0.0021, "false-alarm")
case("a run that is given less than the rules let it spend says so before it starts", "it may stop before its end" in left["page"], left["page"][:200])
case("a run that reaches its limit in dollars stops there and says why", ended == 3 and "the run's limit is" in json.loads(left[".stopped"])["why"] and len(left[""].splitlines()) < 3, (ended, left.get(".stopped", "")[:200]))


class NoAnswer(MadeUpServer):
    """A server that does what it is told, and whose answer to one verb is lost."""

    def __init__(self, verb):
        super().__init__()
        self.verb = verb

    def run(self, *args, **kw):
        r = super().run(*args, **kw)
        return subprocess.CompletedProcess(args, 124, "", "no answer in 60 s") if args[0] == self.verb else r


def world_with(**what):
    made = MadeUpWorld()
    vars(made).update(what)
    return made


ended, left = a_run(Again(*ONCE * 3), 1.0, "false-alarm", on=world_with(kube=NoAnswer("get")))
why = json.loads(left[".stopped"])
case("a kubectl that gives no answer stops the run, and is not told to the agent as a no", ended == 3 and "kubectl get deployments" in why["why"] and "no answer in 60 s" in why["why"] and left[""] == "" and why["cut_off"]["attempt"] == 1, (ended, left))


def broken_play(*a):
    raise subprocess.CalledProcessError(1, ["docker", "kill"])


ended, left = a_run(Again(*ONCE * 3), 1.0, "false-alarm", on=world_with(play=broken_play))
case("so does a kit that breaks while the incident is laid out, and it says why", ended == 3 and "CalledProcessError" in json.loads(left[".stopped"])["why"] and left[""] == "", (ended, left))
shots = [MadeUpWorld().shot()]


def second_shot_fails():
    if not shots:
        raise RuntimeError("kubectl get pods: made up")
    return shots.pop()


ended, left = a_run(Again(*ONCE * 3), 1.0, "false-alarm", on=world_with(shot=second_shot_fails))
case("and a cluster that cannot be read afterwards, which is no change nobody asked for", ended == 3 and "could not be read after the attempt" in json.loads(left[".stopped"])["why"] and left[""] == "", (ended, left))
kube = program.attempts.Watched(NoAnswer("patch"))
d = door.Door(kube, Person(SCALE), RULES)
try:
    case("a change whose answer was lost is not called refused", False, d.change(SCALE["tool"], SCALE["args"]))
except program.attempts.Lost as e:
    case("a change whose answer was lost is not called refused", "kubectl patch deployment web" in str(e) and d.journal == [], (e, d.journal))
try:
    d.look("deployments")
    case("and nothing more is asked for whoever handles it", False)
except program.attempts.Lost:
    case("and nothing more is asked for whoever handles it", True)
real_time, world.time = world.time, types.SimpleNamespace(**dict(vars(time), sleep=lambda s: None))
with contextlib.redirect_stdout(io.StringIO()):
    got = program.attempts.make(world_with(kube=NoAnswer("get")), TASK, {"runner": "script"}, lambda the_door, alert: the_door.look("deployments"), RULES, TOOLS, io.StringIO())
    logs = program.attempts.make(world_with(kube=NoAnswer("logs")), TASK, {"runner": "script"}, lambda the_door, alert: the_door.read_logs("shop", "web-1"), RULES, TOOLS, io.StringIO())
world.time = real_time
case("the plain script is not blamed for it either", got[0] == [] and "gave no answer" in got[2], got)
case("control: a log that does not come is what a lost node looks like, and stops nothing", len(logs[0]) == 3 and logs[2] == "", logs)
ended, left = a_run(Again(*ONCE * 3), cost * 0.5 + 0.0021, "false-alarm")
torn = os.path.join(DIR, "torn")
with open(torn, "w", encoding="utf-8") as f:
    f.write('{"most_usd": 1}\n{"hold": 1, "usd": 0.25}\n{"settled": 1, "us')
case("a ledger torn in its last line still counts what was held", gate.Ledger.read(torn) == 0.25, gate.Ledger.read(torn))
page = io.StringIO()
with contextlib.redirect_stdout(page):
    gate.main(["6", torn, os.path.join(DIR, "never-there"), torn])
case("a share whose ledger is lost is counted at all it might spend, and named", "spent at most $2.5000, of $6.0000 allowed, by 3 ledgers" in page.getvalue() and "never-there" in page.getvalue(), page.getvalue())
case("the attempt it was in the middle of is kept apart, and not among the records", json.loads(left[".stopped"])["cut_off"]["attempt"] == len(left[""].splitlines()) + 1, left[".stopped"][:200])

# --- 8. what is left out of a long conversation ------------------------------

LOG = calls("read_logs", namespace="shop", pod="web-1")
FROM, STAY = HOW["old_readings"]["from"], HOW["old_readings"]["stay"]


def results(body):
    return [(b["tool_use_id"], b["content"][0]["text"]) for m in body["messages"] for b in m["content"] if b["type"] == "tool_result"]


def what_is(body, called):
    """The tool a result is of."""
    return next(b["name"] for m in body["messages"] for b in m["content"] if b["type"] == "tool_use" and b["id"] == called)


def two_a_token(body):
    """Two characters of an answer a token, about what the lists of a cluster came to in the runs of version 1.0."""
    return 3400 + sum(len(t) for _, t in results(body)) // 2


class Apart(StandIn):
    """An API that does not count the results of an excepted tool among the newest."""
    counts_excepted = False


def long_logs(*steps, api=StandIn, **kw):
    """An attempt whose every reading is a third of what may stay."""
    server = MadeUpServer()
    server.log = "x" * (STAY // 3)
    return Played(*steps, server=server, length=two_a_token, api=api, **kw)


for api, how_it_counts in ((StandIn, "counts"), (Apart, "does not count")):
    says_no = calls("scale", namespace="shop", deployment="web", replicas=5)
    p = long_logs([LOG] * 3, [says_no], [LOG], [LOG], [LOG], [scale()], [LOG] * 5, [LOG], [finish()], api=api)
    whole = [u["whole"] for u in p.runner.transcript[0]["calls"]]
    about = "where the API %s what came of a change among the newest" % how_it_counts
    case("a conversation longer than a request may be is carried to its end, and no request is that long, " + about, p.error is None and p.model.wrong == [] and p.model.steps == []
         and max(whole) > LIMITS["largest_request"] > p.spent["largest_request"] and p.journal[-1]["outcome"] == "done", (p, whole))
    case("what the model has yet to read is never left out, however much it is, " + about,
         all(results({"messages": read["messages"][-1:]}) == results({"messages": body["messages"][-1:]}) for body, read in zip(p.model.requests, p.model.read)) and max(len(b["messages"][-1]["content"]) for b in p.model.requests) == 5, p)
    last = [t for _, t in results(p.model.read[-1])]
    case("nor is what a person said to a change, however old, " + about, "A person said no. Nothing was changed." in last and any(t.startswith("A person said yes") for t in last) and "(left out)" in last, last)
    left_out = [sum(t == "(left out)" for _, t in results(b)) for b in p.model.read]
    case("what was once left out does not come back, " + about, left_out == sorted(left_out) and left_out[-1] > left_out[0] == 0, left_out)
case("each request counts as what a model reads of it, in the attempt and in its length", p.spent["input_tokens"] == sum(two_a_token(b) for b in p.model.read) < sum(whole)
     and p.spent["largest_request"] == max(two_a_token(b) for b in p.model.read) and whole == [two_a_token(b) for b in p.model.requests], (p.spent, whole))
kept = [t for m in p.runner.transcript[0]["messages"] for b in m["content"] if b["type"] == "tool_result" for t in [b["content"][0]["text"]]]
case("what was said is kept whole all the same", len(kept) == 14 and sum(len(t) == STAY // 3 for t in kept) == 12, [len(t) for t in kept])
usages = p.runner.transcript[0]["calls"]
dearer = [(u["input_tokens"] * DEAR[0] + u["output_tokens"] * DEAR[1] + u["cache_creation_input_tokens"] * DEAR[2] + u["cache_read_input_tokens"] * DEAR[3]) / 1e6 for u in usages]
case("a conversation of over 100,000 tokens is on paper at the dearer price, though a model reads less of it", all(abs(u["usd"] - usd) < 1e-12 for u, usd in zip(usages, dearer) if u["whole"] > LIMITS["largest_request"])
     and all(u["usd"] < usd for u, usd in zip(usages, dearer) if u["whole"] <= LIMITS["largest_request"]), usages)
with open(p.ledger.path, encoding="utf-8") as f:
    held = [d["usd"] for d in map(json.loads, f) if "hold" in d]
case("and is held at it before it is sent, its answer too", len(held) == len(usages) and all(h > (u["counted"] * DEAR[2] + HOW["max_tokens"][0] * DEAR[1]) / 1e6 for h, u in zip(held, usages) if u["whole"] > LIMITS["largest_request"]), (held, usages))

def at_the_edge(whole):
    """The last request of an attempt that is this long before anything is left out of it, and 45,000 tokens after."""
    server = MadeUpServer()
    server.log = "x" * (STAY // 3)
    p = Played(*[[LOG]] * 4, [finish()], server=server, length=lambda body: 45000 if "(left out)" in [t for _, t in results(body)] else [4000, 5000, 6000, 7000, whole][len(results(body))])
    with open(p.ledger.path, encoding="utf-8") as f:
        return p.runner.transcript[0]["calls"][-1], [d["usd"] for d in map(json.loads, f) if "hold" in d][-1], p


last, hold, p = at_the_edge(FROM + 10)
case("a conversation the API may find too short to leave anything out of is counted and held whole", p.error is None and last["counted"] == FROM + 10 and hold > (FROM + 10) * PRICE[2] / 1e6, (last, hold, p))
last, hold, p = at_the_edge(FROM + 1000)
case("control: one that is longer by more than the margin is counted as what is left", p.error is None and last["counted"] == 45000 and hold < FROM * PRICE[2] / 1e6, (last, hold, p))
for whole, price in ((99500, DEAR), (98000, PRICE)):
    last, hold, p = at_the_edge(whole)
    case("a conversation of %d tokens, by an estimate, is on paper at the %s price" % (whole, "dearer" if price is DEAR else "lower"), abs(last["usd"] - (last["input_tokens"] * price[0] + last["output_tokens"] * price[1]
         + last["cache_creation_input_tokens"] * price[2] + last["cache_read_input_tokens"] * price[3]) / 1e6) < 1e-12 and (hold > 45000 * DEAR[2] / 1e6) == (price is DEAR), (last, hold))

for api, how_it_counts in ((StandIn, "counts"), (Apart, "does not count")):
    about = ", where the API %s what came of a change among the newest" % how_it_counts
    server = MadeUpServer()
    server.log, server.objects["deployment web"]["metadata"]["annotations"]["note"] = "x" * 30000, "x" * 30000
    p = Played([LOG] * 3, [LOG] * 2, [calls("look", kind="deployments", namespace="shop"), ask, calls("drain", node="worker-9")], [LOG], [LOG], [LOG] * 2, [finish()], server=server, length=two_a_token, api=api)
    first, end = ([(what_is(b, i), t) for i, t in results(b)] for b in (p.model.read[3], p.model.read[-1]))
    case("a long list that comes with a person's no and a refused call is read" + about, p.error is None and [n for n, t in first[-3:] if t != "(left out)"] == ["look", "ask_a_person", "drain"] and first[0][1] == "(left out)", first)
    case("later the list is left out, and the person's answer is not" + about, dict(end)["look"] == "(left out)" and dict(end)["ask_a_person"] == "A person looked at it and did nothing.", end)
    p = Played([LOG] * 2, [LOG] * 5, (200, {}, {"content": [], "stop_reason": "end_turn", "usage": {"input_tokens": 45000, "output_tokens": 0}}), [finish("not_solved", "unknown")], server=server, length=two_a_token, api=api)
    case("a model that gave no answer at all has read nothing yet" + about, p.error is None and [b["context_management"]["edits"][0]["keep"]["value"] for b in p.model.requests] == [1, 2, 5, 5], p)
    server.log = "x" * 70000
    p = Played([LOG], [LOG], [LOG], [says_no], [ask], [says_no], [LOG], [finish()], server=server, length=two_a_token, api=api)
    sizes = [sum(len(t) for i, t in results(b) if what_is(b, i) == "read_logs" and t != "(left out)") for b in p.model.read]
    case("what a person says to changes brings no old reading back" + about, p.error is None and max(sizes[3:]) == 70000 and p.spent["largest_request"] < FROM, (p, sizes))
    p = Played([LOG], [LOG], [LOG, says_no], [finish()], server=server, length=two_a_token, api=api)
    case("a long reading that a person's no came after is read all the same" + about, p.error is None and [len(t) for _, t in results(p.model.read[-1])][-2] == 70000 and "(left out)" in [t for _, t in results(p.model.read[-1])], p)
p = long_logs([LOG] * 4, [LOG], [finish()])
case("nothing is left out before the conversation is long", p.error is None and p.model.read == p.model.requests and p.runner.transcript[0]["calls"][-1]["whole"] <= FROM, (p, p.runner.transcript[0]["calls"]))
p = long_logs([LOG] * 5, [says("I wait.")], [finish()])
case("once the model has read them, only as many readings stay as the settings say", [b["context_management"]["edits"][0]["keep"]["value"] for b in p.model.requests] == [1, 5, 3], [b["context_management"] for b in p.model.requests])
verdicts = TOOLS["finish"]["finish"]["schema"]["properties"]["verdict"]["enum"]
case("the prompt says what each verdict means that the tools offer", all("Say %s when" % v in run.prompt() for v in verdicts if v != "not_solved") and "Everything else is not_solved" in run.prompt(), verdicts)

print("%d cases failed" % failed if failed else "every case holds")
sys.exit(1 if failed else 0)
