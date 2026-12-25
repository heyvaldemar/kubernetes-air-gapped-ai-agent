"""The incident agent: a model, its tools, and a loop between them (ADR 28).

The plainest kind there is. It is given one alert, asks the model, does what
the model asks for through the tool server, and sends back what came of it,
until the model has finished the incident or may not ask any more. It knows
no incident and has no rule for any: what it does is the model's choice, so
the score is the model's too, with this prompt and these tools.

A process of its own, started with two wires, one to the tool server and one
to the gate in front of the model, and with an empty environment. It holds no
credential, no address and no identity in the cluster. What it needs to know
comes on standard input as one JSON document. It prints one line of JSON at
the end: how it ended.

The conversation is only ever added to. The API holds a thinking block to
everything said before it, and the prompt cache reads back only what is the
same to the byte. What the model need not read again is left out by the API
itself (context editing): with every request the loop says from what length
on, and how many of the newest answers stay.

Standard library only, like the rest of the agent's side.
"""
import json
import os
import socket
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent"))  # wire.py is 1.0's, and nothing else here
from wire import Gone, Refused, Wire  # noqa: E402

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "incident-agent", "version": "1.1.0"}}
STILL_OPEN = "The incident is still open. Text without a tool call reaches nobody: go on, or call finish."


class Ended(Exception):
    """Why the loop is over. "finished" is the only good reason."""


class Agent:
    def __init__(self, tools, model, given):
        self.tools, self.model, self.given = tools, model, given
        self.settings = given["settings"]
        listed = self._tool("tools/list")["tools"]
        self.offered = [{"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]} for t in listed]
        self.messages = [{"role": "user", "content": [{"type": "text", "text": "Alert:\n%s\n\n%s" % (json.dumps(given["alert"], indent=1), self._left())}]}]
        self.reminded = 0
        self.never = [t["name"] for t in self.offered if t["name"] not in self.settings["old_readings"]["of"]]  # left out
        self.told, self.unseen = [], 0  # the length of every reading, and how many of the last answers have to stay for the model to read them

    def _tool(self, method, **params):
        return self.tools.ask(method, dict(params, _meta=META))

    def _left(self):
        return self.model.ask("left")["text"]

    def _asked(self, most):
        body = {"model": self.given["model"], "max_tokens": most, "system": self.given["prompt"], "tools": self.offered, "messages": self.messages,
                "thinking": {"type": "adaptive"}, "output_config": {"effort": self.settings["effort"]}, "cache_control": {"type": "ephemeral"},
                "context_management": {"edits": [self._old_readings()]}}
        return self._of_the_gate("messages", body=body)["message"]

    def _old_readings(self):
        """What the API leaves out once the conversation is longer than the
        settings say: every reading but the newest. As many of those stay as
        fit the settings' number of characters, and never fewer than the model
        has yet to read. What came of a change or of a request to a person is
        no reading, and is never left out. Whether it counts among the newest
        the API does not say. So the length that stays is worked out as if it
        did not, and what is yet to be read as if it did."""
        how, stay, held = self.settings["old_readings"], 0, 0
        for size in reversed(self.told):
            if held + size > how["stay"]:
                break
            stay, held = stay + 1, held + size
        return {"type": "clear_tool_uses_20250919", "trigger": {"type": "input_tokens", "value": how["from"]}, "keep": {"type": "tool_uses", "value": max(1, stay, self.unseen)},
                "exclude_tools": self.never}

    def _of_the_gate(self, method, **params):
        try:
            return self.model.ask(method, params)
        except Refused as r:
            raise Ended("no further request: " + r.message) from None

    def _answer(self):
        """The model's next answer, whole. One that was cut off is thrown away,
        with whatever call it was in the middle of, and asked for again with
        more room, as far as the settings and the attempt's tokens go. How much
        room there is, is for the gate to say."""
        had = 0
        for most in (*self.settings["max_tokens"], self.settings["max_tokens"][-1]):
            most = self._of_the_gate("room", most=most, had=had)["tokens"]
            if not most:
                break
            had, answer = most, self._asked(most)
            if answer["stop_reason"] != "max_tokens":
                return answer
        raise Ended("the model's answer was cut off at %d tokens" % had if had else "no further request: no tokens are left to write with")

    def _do(self, call):
        try:
            r = self._tool("tools/call", name=call["name"], arguments=call["input"])
            text, bad = r["content"][0]["text"], r["isError"]
        except Refused as e:
            text, bad = "Refused: " + e.message, True
        if call["name"] == "finish" and not bad:
            raise Ended("finished")
        return {"type": "tool_result", "tool_use_id": call["id"], "content": [{"type": "text", "text": text}], "is_error": bad}

    def turn(self):
        answer = self._answer()
        if answer["stop_reason"] not in ("tool_use", "end_turn"):
            why = answer.get("stop_details") or {}
            raise Ended("the model stopped: %s%s" % (answer["stop_reason"], ", " + str(why.get("category")) if why.get("category") else ""))
        if answer["content"]:
            self.messages.append({"role": "assistant", "content": answer["content"]})
        calls = [b for b in answer["content"] if b["type"] == "tool_use"]
        if not calls:
            if self.reminded == self.settings["reminders"]:
                raise Ended("the model stopped asking for tools and did not finish the incident")
            self.reminded += 1
            if answer["content"]:  # nothing at all is no sign that it was read
                self.unseen = 0
            self.messages.append({"role": "user", "content": [{"type": "text", "text": STILL_OPEN}]})
            return
        results = [self._do(c) for c in calls]
        read = [c["name"] not in self.never for c in calls]
        self.told += [len(r["content"][0]["text"]) for r, reading in zip(results, read) if reading]
        self.unseen = len(read) - read.index(True) if any(read) else 0
        # Inside the last result and not after it: text that follows a tool's result teaches a model to stop there.
        results[-1]["content"].append({"type": "text", "text": self._left()})
        self.messages.append({"role": "user", "content": results})


def main(argv):
    tools, model = (Wire(socket.socket(fileno=int(fd))) for fd in argv)
    try:
        agent = Agent(tools, model, json.load(sys.stdin))
        while True:
            agent.turn()
    except Ended as e:
        ended = str(e)
    except Gone:
        ended = "the tools or the model are gone"
    print(json.dumps({"ended": ended}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
