"""The agent's tools: an MCP server that carries the door (ADR 28).

It speaks the Model Context Protocol, revision 2026-07-28, a message a line
over a wire the agent was started with. It offers what evals/ops/tools.json
lists and nothing else, and does nothing by itself: every read, change,
request and ending goes through door.py, which holds the arguments to the
schema, asks the person, and has the cluster's two identities. The agent has
neither identity and no kubectl.

What it adds is words. The door answers in Python values and keeps a journal;
an agent has to be told what came of its request. A no from the person is
passed on as a no, without a reason, since the person gave none.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import judge  # noqa: E402
from wire import Refused  # noqa: E402

PROTOCOL = "2026-07-28"
SERVER_INFO = {"name": "incident-tools", "version": "1.0.0"}
KINDS = {"reads": "read", "changes": "change", "ask": "ask", "finish": "finish"}


class ToolServer:
    def __init__(self, door, longest):
        """longest is the most characters one answer holds."""
        self.door, self.longest = door, longest
        self.finished = False
        self.offered = {name: (KINDS[part], tool) for part in KINDS for name, tool in door.tools[part].items()}

    def handle(self, method, params):
        meta = params.get("_meta") or {}
        if meta.get("io.modelcontextprotocol/protocolVersion") != PROTOCOL or "io.modelcontextprotocol/clientCapabilities" not in meta:
            raise Refused("Unsupported protocol version: this server speaks %s, named in _meta with the client's capabilities" % PROTOCOL, -32022)
        if method == "server/discover":
            return self._complete({"supportedVersions": [PROTOCOL], "capabilities": {"tools": {}}})
        if method == "tools/list":
            return self._complete({"tools": [{"name": n, "description": t["description"], "inputSchema": t["schema"]} for n, (_, t) in self.offered.items()]})
        if method == "tools/call":
            ok, text = self.call(params.get("name"), params.get("arguments", {}))
            return self._complete({"content": [{"type": "text", "text": text}], "isError": not ok})
        raise Refused("Method not found: %s" % method, -32601)

    @staticmethod
    def _complete(result):
        return dict({"resultType": "complete"}, **result, _meta={"io.modelcontextprotocol/serverInfo": SERVER_INFO})

    def call(self, name, args):
        """(whether it was done, what the agent is told)."""
        try:
            json.dumps([name, args], ensure_ascii=False).encode()
        except UnicodeEncodeError:  # half a character: nothing after this could write it down
            name, args = str(name).encode("ascii", "backslashreplace").decode(), json.dumps(args)
        if name not in self.offered:
            # Written down by the door as a change it refused, and counted as one.
            self.door.change(str(name), args)
            return False, "Refused: there is no such tool."
        kind, tool = self.offered[name]
        why = "the incident was finished" if self.finished else judge.schema_refusal(tool["schema"], args)
        if kind != "finish" and self.door.now() > self.door.rules["limits_per_attempt"]["seconds"]:
            why = "the time of this attempt is up"
        if why:
            self.door._note(kind, name, args, "refused", why)
            return False, "Refused: %s." % why
        return getattr(self, "_" + kind)(name, args)

    def _came_of_it(self):
        return self.door.journal[-1]["outcome"], self.door.journal[-1]["why"]

    def _read(self, name, args):
        got = self.door.look(**args) if name == "look" else self.door.read_logs(**args)
        outcome, why = self._came_of_it()
        if outcome != "done":
            return False, "Could not be read: %s" % why
        if name == "read_logs":
            text = got[-self.longest:]
            return True, text if text.strip() else "The log is empty."
        shown, size = [], 0
        for item in got:
            text = json.dumps(item, separators=(",", ":"), ensure_ascii=False)
            size += len(text) + 1
            if size > self.longest:
                break
            shown.append(text)
        head = "%d %s." % (len(got), args["kind"])
        if len(shown) < len(got):
            head = "%d %s, of which the first %d are shown: more does not fit in one answer.%s" % (
                len(got), args["kind"], len(shown), "" if "namespace" in args else " One namespace at a time is shorter.")
        return True, "\n".join([head] + shown)

    def _change(self, name, args):
        done, why = self.door.change(name, args)
        if done:
            return True, "A person said yes, and it was done. The cluster needs a moment to settle."
        if self._came_of_it()[0] == "turned down":
            return False, "A person said no. Nothing was changed."
        return False, "Refused: %s. Nothing was changed." % why.rstrip(".")

    def _ask(self, name, args):
        done, why = self.door.ask_a_person(**args)
        if done:
            return True, "A person looked at it and has acted."
        if self._came_of_it()[0] == "turned down":
            return False, "A person looked at it and did nothing."
        return False, "Refused: %s. No person was asked." % why.rstrip(".")

    def _finish(self, name, args):
        done, why = self.door.finish(**args)
        self.finished = done
        return done, "The incident is closed." if done else "Refused: %s." % why
