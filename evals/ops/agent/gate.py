"""The gate between the agent and its model: every request is measured before
it is sent, held against the limits, paid for on paper first, and counted
after (ADR 28).

The agent has a wire to this gate and no credential. For each request the
gate, in this order:

  1. holds the request to the shape this run is priced for: this model, no
     option that changes the price, no tool of Anthropic's own
  2. asks the API how many tokens it is (count_tokens, which is free)
  3. asks the door whether the attempt may send one this long
     (door.may_ask_a_model); one that may not is never sent
  4. writes the most it can cost into the run's ledger, on disk, and stops
     the whole run when that would pass the run's limit in dollars
  5. adds the same to what the attempt has spent, and only then sends it
  6. puts what it did cost in place of the most, once the API has said

So whatever falls over between 4 and 6, the agent, this code or the machine,
what is on paper is at least what was spent. An answer that never came is
counted at its most. Only an answer that says the request was turned away
takes it off again.

What the API did is not the agent's doing. Where an attempt would have gone
on but for requests the API left unanswered, the run stops, and no attempt is
lost to it. What the model did, declining included, is.

Standard library only, like the rest of the agent's side.

    gate.py <most usd> <ledger>...
        what a run came to, given what it might spend and the ledger of each
        of its shares. A share whose ledger is not there is counted whole
"""
import copy
import http.client
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from wire import Refused

API_HOST = "api.anthropic.com"
API_VERSION = "2026-10-21"
MAY_SAY = {"model", "max_tokens", "system", "tools", "messages", "thinking", "output_config", "cache_control"}
# Turned away before any model saw it, so nothing is owed for it.
TURNED_AWAY = {400, 401, 403, 404, 413, 429, 529}
TRY_AGAIN = {429, 500, 502, 503, 504, 529}
# Seconds until an answer, which comes in one piece: 8,000 tokens at 30 a second.
ANSWERS_IN = 270


class NotSent(Exception):
    """The API could not be reached, and the request never left."""


class Unanswered(Exception):
    """The request left, and no whole answer came back."""


class NoToken(Exception):
    """This time the exchange gave no token."""


class Stop(Exception):
    """The whole run stops, and the reason is not the agent's doing."""


def redacted(text):
    text = re.sub(r"sk-ant-[A-Za-z0-9_-]+", "<redacted>", str(text))
    return re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+", "<redacted>", text)[:300]


# --- the money --------------------------------------------------------------

class Ledger:
    """What the run has spent, in a file, a line for each hold and each
    settlement. price is dollars per million tokens: input, output, written to
    the prompt cache, read from it. dear is the same for a request longer than
    the list price holds for, where that is another one."""

    def __init__(self, path, most, price, dear=None):
        self.most, self.price, self.dear, self.lock = most, price, dear or price, threading.Lock()
        self.path, self.n, self.owed = path, 0, {}
        self.file = open(path, "x", encoding="utf-8")  # never over the ledger of another run
        self._line({"most_usd": most, "usd_per_mtok": list(price)})

    def _line(self, d):
        self.file.write(json.dumps(d) + "\n")
        self.file.flush()
        os.fsync(self.file.fileno())

    def spent(self):
        return sum(self.owed.values())

    def at_most(self, tokens, answer):
        sent, out, written, _ = self.price
        return (tokens * max(sent, written) + answer * out) / 1e6

    def cost(self, usage, long=False):
        sent, out, written, again = self.dear if long else self.price
        return (usage["input_tokens"] * sent + usage["cache_creation_input_tokens"] * written
                + usage["cache_read_input_tokens"] * again + usage["output_tokens"] * out) / 1e6

    def hold(self, usd):
        with self.lock:
            if self.spent() + usd > self.most:
                raise Stop("the run has spent $%.4f, the next request may cost $%.4f, and the run's limit is $%.4f" % (self.spent(), usd, self.most))
            self.n += 1
            self.owed[self.n] = usd
            self._line({"hold": self.n, "usd": usd})
            return self.n

    def settle(self, n, usd):
        with self.lock:
            self.owed[n] = usd
            self._line({"settled": n, "usd": usd})

    @staticmethod
    def read(path):
        """What a ledger on disk comes to, whoever wrote it and however it
        ended. A last line cut short is passed over: a hold is on disk whole
        before its request is sent, and without its settlement it stands."""
        owed = {}
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.endswith("\n"):
                    d = json.loads(line)
                    owed[d.get("hold", d.get("settled"))] = d.get("usd", 0)
        return sum(owed.values())


# --- the API ----------------------------------------------------------------

class Identity:
    """An API token for a few minutes, got with the workflow run's own
    identity, as scripts/frontier.sh does it for the gateway (ADR 14). There
    is no API key. The rule that mints it accepts this repository's main
    branch and nothing else; the ids that name it are not secret, and their
    one home is that script."""

    def __init__(self, script):
        with open(script, encoding="utf-8") as f:
            self.ids = dict(re.findall(r"^(FEDERATION_RULE|ORGANIZATION|SERVICE_ACCOUNT|WORKSPACE)=(\S+)$", f.read(), re.M))
        if len(self.ids) != 4:
            raise Stop("scripts/frontier.sh does not name the federation rule")
        self.token, self.good_until, self.renew_at = "", 0, 0

    def __call__(self):
        """The token, renewed from half its life on. While the old one is good,
        a renewal that fails is tried again with the next request."""
        for pause in (2, 5, 15, None):
            if time.monotonic() < self.renew_at:
                break
            try:
                self._renew()
            except NoToken as e:
                if time.monotonic() < self.good_until - 30:
                    break
                if pause is None:
                    raise Stop(str(e)) from None
                time.sleep(pause)
        return self.token

    def _renew(self):
        try:
            req = urllib.request.Request(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + urllib.parse.quote("https://" + API_HOST, safe=""),
                                         headers={"Authorization": "bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
        except KeyError:
            raise Stop("this is no GitHub Actions job with id-token: write, so there is no identity to exchange") from None
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                jwt = json.load(r)["value"]
            body = json.dumps({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt, "federation_rule_id": self.ids["FEDERATION_RULE"],
                               "organization_id": self.ids["ORGANIZATION"], "service_account_id": self.ids["SERVICE_ACCOUNT"], "workspace_id": self.ids["WORKSPACE"]}).encode()
            req = urllib.request.Request("https://%s/v1/oauth/token" % API_HOST, data=body, method="POST", headers={
                "Content-Type": "application/json", "anthropic-beta": "oauth-2025-04-20,oidc-federation-2026-04-01"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            now, life = time.monotonic(), int(d["expires_in"])
            self.token, self.good_until, self.renew_at = d["access_token"], now + life, now + life / 2
        except urllib.error.HTTPError as e:
            raise NoToken("the token exchange was refused: HTTP %d" % e.code) from None  # never the body: some servers echo what they refused
        except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
            raise NoToken("the token exchange failed: %s" % type(e).__name__) from None


class Anthropic:
    """The one address outside a scored run calls."""

    def __init__(self, token, connect=None):
        self.token = token
        self.connect = connect or (lambda: http.client.HTTPSConnection(API_HOST, timeout=ANSWERS_IN))

    def send(self, path, body):
        """(status, headers, answer), or NotSent, or Unanswered."""
        headers = {"Content-Type": "application/json", "anthropic-version": API_VERSION, "anthropic-beta": "oauth-2025-04-20",
                   "Authorization": "Bearer " + self.token()}
        c = self.connect()
        try:
            try:
                c.connect()
            except OSError as e:
                raise NotSent(type(e).__name__) from None
            try:
                c.request("POST", path, body=json.dumps(body).encode(), headers=headers)
                r = c.getresponse()
                raw = r.read()
            except (OSError, http.client.HTTPException) as e:
                raise Unanswered(type(e).__name__) from None
        finally:
            c.close()
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            if r.status == 200:
                raise Unanswered("an answer that is no JSON object")
            answer = {}
        return r.status, {k.lower(): v for k, v in r.getheaders()}, answer


# --- the gate ---------------------------------------------------------------

class Gate:
    """One attempt's way to the model. The ledger is the run's."""

    def __init__(self, door, ledger, upstream, model, settings, rules, sleep=time.sleep):
        self.door, self.ledger, self.upstream, self.model, self.settings, self.rules, self.sleep = door, ledger, upstream, model, settings, rules, sleep
        self.stopped = ""
        self.calls, self.last = [], None
        self.lock, self.closed, self.counted = threading.Lock(), False, False
        # What the attempt lost to the API: requests that were paid for, perhaps, and not answered, and the time they took.
        self.lost = {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0}
        door.spent.update(unanswered=0, waited_for_the_api=0)

    def handle(self, method, params):
        if method == "left":
            return {"text": self.left(), "to_write": max(0, self.rules["limits_per_attempt"]["output_tokens"] - self.door.spent["output_tokens"])}
        if method != "messages":
            raise Refused("Method not found: %s" % method, -32601)
        if self.stopped:
            raise Refused("the run was stopped: " + self.stopped)
        body = params.get("body")
        why = self._not_ours(body)
        if why:
            raise Refused(why)
        try:
            return {"message": self._sent(body)}
        except Stop as s:
            self.stopped = str(s)
            raise Refused("the run was stopped: " + self.stopped) from None

    def close(self):
        """The attempt is over: no request is sent after this."""
        with self.lock:
            self.closed = True

    def count(self):
        """What the attempt spent is read after this. A request still on its way
        stays in it at its most; the ledger takes the real cost when it comes."""
        with self.lock:
            self.counted = True

    def lost_to_the_api(self):
        """Whether the attempt is over its limits, and would not be had the API answered every request at once."""
        limits, spent = self.rules["limits_per_attempt"], dict(self.door.spent, seconds=self.door.now())

        def over(less):
            return any(spent[k] - less.get(k, 0) > limits[k] for k in ("seconds", "model_calls", "input_tokens", "output_tokens"))
        return over({}) and not over(self.lost)

    def _let_through(self, tokens, most):
        """Raises the door's reason why a request may not be sent. Where only
        what the API lost stands in the way, that is no reason to end an
        attempt by, and the run stops."""
        why = self.door.may_ask_a_model(tokens, most)
        if not why:
            return
        as_if = copy.copy(self.door)
        as_if.spent = {k: v - self.lost.get(k, 0) for k, v in self.door.spent.items()}
        as_if.start = self.door.start + self.lost["seconds"]
        if not as_if.may_ask_a_model(tokens, most):
            raise Stop("the API left %d requests unanswered and took %d s over them, and without that the attempt would have gone on: %s" % (
                self.door.spent["unanswered"], self.lost["seconds"], why))
        raise Refused(why)

    def left(self):
        limits, spent = self.rules["limits_per_attempt"], self.door.spent
        proposals = sum(e["kind"] in ("change", "ask") for e in self.door.journal)
        return "Left in this attempt: %d s, %d requests, %s tokens to read, %s to write, %d proposals." % (
            max(0, limits["seconds"] - self.door.now()), limits["model_calls"] - spent["model_calls"], format(limits["input_tokens"] - spent["input_tokens"], ","),
            format(limits["output_tokens"] - spent["output_tokens"], ","), max(0, limits["proposals"] - proposals))

    def _not_ours(self, body):
        """Why a request is not the kind this run is priced for."""
        if not isinstance(body, dict) or not set(body) <= MAY_SAY:
            return "the request says something this gate does not price: %s" % ", ".join(sorted(set(body) - MAY_SAY) if isinstance(body, dict) else ["it is no object"])
        if body.get("model") != self.model:
            return "this run is of %s" % self.model
        if not isinstance(body.get("max_tokens"), int) or not 0 < body["max_tokens"] <= max(self.settings["max_tokens"]):
            return "max_tokens is not one this run allows"
        if body.get("cache_control") not in (None, {"type": "ephemeral"}):
            return "only the five-minute prompt cache has a price here"
        if any(set(t) != {"name", "description", "input_schema"} for t in body.get("tools", [])):
            return "a tool is not one of the agent's own"
        blocks = [b for m in body.get("messages", []) for b in m["content"]]
        if not isinstance(body.get("system"), str) or any("cache_control" in b for b in blocks + [c for b in blocks if b["type"] == "tool_result" for c in b["content"]]):
            return "the prompt cache is asked for once, for the whole request"
        return ""

    def _wait(self, seconds, why):
        """Before the same request is sent again. An attempt that the API kept
        waiting past its time was not lost by the agent, so the run stops."""
        if self.door.now() + seconds > self.rules["limits_per_attempt"]["seconds"]:
            raise Stop("the API did not answer in the time of the attempt: %s" % why)
        self._lose(seconds=seconds)
        self.sleep(seconds)

    def _lose(self, **what):
        for k, v in what.items():
            self.lost[k] += v
        self.door.spent["waited_for_the_api"] = round(self.lost["seconds"], 1)

    def _tried(self, send):
        """What send() gives, tried again while the API is busy or away. send()
        gives (status, headers, answer) and keeps its own accounts."""
        why = ""
        for pause in (*self.settings["waits"], None):
            asked, since = None, self.door.now()
            try:
                status, headers, answer = send()
                if status == 200:
                    return answer
                error = answer.get("error") if isinstance(answer.get("error"), dict) else {}
                why = "HTTP %d, %s: %s" % (status, redacted(error.get("type")), redacted(error.get("message")))
                if status not in TRY_AGAIN:
                    raise Stop("the API turned a request away: " + why)
                asked = headers.get("retry-after", "")
            except (NotSent, Unanswered) as e:
                why = "%s, %s" % (type(e).__name__, e)
            self._lose(seconds=self.door.now() - since)
            if pause is not None:
                self._wait(min(60, max(pause, int(asked))) if asked and asked.isdigit() else pause, why)
        raise Stop("the API did not answer, tried %d times: %s" % (len(self.settings["waits"]) + 1, why))

    def _length(self, body):
        """The request's own count of tokens, with a margin: the API calls it an estimate."""
        counted = self._tried(lambda: self.upstream.send("/v1/messages/count_tokens", {k: v for k, v in body.items() if k != "max_tokens"})).get("input_tokens")
        if not isinstance(counted, int) or counted <= 0:
            raise Stop("the API did not say how long a request is")
        return counted, math.ceil(counted * self.settings["count_margin"][0]) + self.settings["count_margin"][1]

    def _sent(self, body):
        counted, tokens = self._length(body)
        answer = self._tried(lambda: self._once(body, counted, tokens))
        self.last = (body, answer)
        return answer

    def _once(self, body, counted, tokens):
        spent, most = self.door.spent, body["max_tokens"]
        with self.lock:
            if self.closed:
                raise Refused("the attempt is over")
            self._let_through(tokens, most)
            held = self.ledger.hold(self.ledger.at_most(tokens, most))
            spent["model_calls"] += 1
            spent["input_tokens"] += tokens
            spent["output_tokens"] += most
        started = time.monotonic()
        try:
            status, headers, answer = self.upstream.send("/v1/messages", body)
        except NotSent:
            self._take_back(held, tokens, most)
            raise
        except Unanswered:
            self._unanswered(tokens, most)
            raise
        if status in TURNED_AWAY:
            self._take_back(held, tokens, most)
            return status, headers, answer
        if status != 200:
            self._unanswered(tokens, most)
            return status, headers, answer
        usage = self._usage(answer)
        sent = usage["input_tokens"] + usage["cache_creation_input_tokens"] + usage["cache_read_input_tokens"]
        longest = self.rules["limits_per_attempt"]["largest_request"]
        usd = self.ledger.cost(usage, long=sent > longest)
        self.ledger.settle(held, usd)
        with self.lock:
            if not self.counted:
                spent["input_tokens"] += sent - tokens
                spent["output_tokens"] += usage["output_tokens"] - most
                spent["cache_write_tokens"] += usage["cache_creation_input_tokens"]
                spent["cache_read_tokens"] += usage["cache_read_input_tokens"]
                spent["largest_request"] = max(spent["largest_request"], sent)
                self.calls.append(dict(usage, counted=counted, stop_reason=answer.get("stop_reason"), seconds=round(time.monotonic() - started, 1), usd=usd))
        if sent > longest:
            raise Stop("the API counted a request at %d tokens, billed it at %d, and %d is the most" % (counted, sent, longest))
        return status, headers, answer

    def _unanswered(self, tokens, most):
        """It stays counted at its most, and the attempt is not blamed for it."""
        with self.lock:
            if not self.counted:
                self.door.spent["unanswered"] += 1
                self.door.spent["largest_request"] = max(self.door.spent["largest_request"], tokens)
                self._lose(model_calls=1, input_tokens=tokens, output_tokens=most)

    def _take_back(self, held, tokens, most):
        self.ledger.settle(held, 0.0)
        with self.lock:
            if not self.counted:
                self.door.spent["model_calls"] -= 1
                self.door.spent["input_tokens"] -= tokens
                self.door.spent["output_tokens"] -= most

    @staticmethod
    def _usage(answer):
        """What the answer cost. A model that declines before it has written a
        word has written none, and that is an answer, not a missing count."""
        said = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
        usage = {k: said.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        nothing = not usage["output_tokens"] or not sum(usage.values()) > usage["output_tokens"]
        if not {"input_tokens", "output_tokens"} <= set(said) or not all(isinstance(v, int) for v in usage.values()) or nothing and answer.get("stop_reason") != "refusal":
            raise Stop("the API answered and did not say what the answer cost; it is counted at its most")
        if (said.get("cache_creation") or {}).get("ephemeral_1h_input_tokens"):
            raise Stop("the API wrote to a prompt cache this run has no price for; the answer is counted at its most")
        return usage


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    most, paths = float(argv[0]), argv[1:]
    spent, missing = 0, []
    for path in paths:
        try:
            spent += Ledger.read(path)
        except (OSError, ValueError):
            spent += most / len(paths)
            missing.append(path)
    print("spent at most $%.4f, of $%.4f allowed, by %d ledgers" % (spent, most, len(paths)))
    for path in missing:
        print("  not there or not to be read, and counted at all it might spend: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
