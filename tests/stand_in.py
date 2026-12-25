"""A stand-in for the model, for the incident agent's own checks (ADR 28).

It answers in the shape Anthropic's Messages API answers in, with what was
written down for it beforehand, and calls nobody. It stands where the API
stands, behind the gate, so everything in front of it is what a scored run
uses: the gate, the agent's process, the tool server, the desk.

It also holds the agent to what the real API would refuse with a 400, or
would quietly charge for: a conversation that was changed and not added to, a
tool's result that is missing, a tool or a system prompt that moved between
two requests.

It leaves old results out of a long conversation, as the API's page on context
editing says: all but the newest, and none of an excepted tool. Whether those
count among the newest the page does not say, so the stand-in can do either.

What it cannot show is what a model would do.
"""
import json


def says(text):
    return {"type": "text", "text": text}


def calls(tool, **args):
    return {"type": "tool_use", "name": tool, "input": args}


class StandIn:
    """steps is what it answers, one a request:
         a list of blocks       an answer that asks for tools, or one that only talks
         (reason, blocks)       the same, with another stop_reason
         (status, headers, {})  an error of the API
         an exception           raised in place of an answer
         a function             given the request, returns one of these
    """

    counts_excepted = True  # among the newest results

    def __init__(self, *steps, length=None, billed=None, wrong=None):
        """length is what it counts a request at when asked beforehand, billed
        what it says the request came to. wrong gives the reason why it takes a
        conversation no further, or nothing."""
        self.no = wrong or (lambda body: "")
        self.steps, self.length = list(steps), length or (lambda body: len(json.dumps(body)) // 3)
        self.billed = billed or self.length
        self.requests, self.counted, self.wrong = [], 0, []
        self.before, self.cached = None, 0
        self.read = []  # each request as a model reads it

    def ready(self):
        pass

    def send(self, path, body, wanted=lambda: True):
        body = json.loads(json.dumps(body))
        if path == "/v1/messages/count_tokens":
            self.counted += 1
            no = self._strange_edit(body)
            if no:
                self.wrong.append(no)
            no = no or self.no(body)
            if no:
                return 400, {}, {"error": {"type": "invalid_request_error", "message": no}}
            said = {"context_management": {"original_input_tokens": self.length(body)}} if "context_management" in body else {}
            return 200, {}, dict(said, input_tokens=self.length(self.left(body)))
        self.requests.append(body)
        self.read.append(self.left(body))
        wrong = self._not_added_to(body) or self._strange_edit(body) or ("" if self.steps else "a request more than answers were written for")
        if wrong:
            self.wrong.append(wrong)
            return 400, {}, {"error": {"type": "invalid_request_error", "message": wrong}}
        step = self.steps.pop(0)
        if callable(step):
            step = step(body)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, tuple) and isinstance(step[0], int):
            return step
        reason, blocks = step if isinstance(step, tuple) else (None, step)
        n = len(self.requests)
        # What it thought, sealed: an agent has to send it back as it came.
        content = [{"type": "thinking", "thinking": "", "signature": "sealed-%d" % n}]
        content += [dict(b, id="toolu_%d_%d" % (n, i)) if b["type"] == "tool_use" else b for i, b in enumerate(blocks)]
        reason = reason or ("tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")
        whole = self.billed(self.read[-1])
        # The prompt cache reads back what is the same as before. Where something was left out since, that is taken to be nothing.
        before = self.read[-2]["messages"] if n > 1 else []
        again, self.cached = min(self.cached, whole - 1) if self.read[-1]["messages"][:len(before)] == before else 0, whole - 1
        if reason != "max_tokens":
            self.before = (body, content)
        out = body["max_tokens"] if reason == "max_tokens" else min(body["max_tokens"], len(json.dumps(blocks)) // 3 + 1) if blocks else 0
        if reason == "refusal" and not blocks:  # declined before a word was written: no thinking either
            content = []
        return 200, {}, {"id": "msg_%d" % n, "type": "message", "role": "assistant", "model": body["model"], "content": content, "stop_reason": reason, "stop_details": None,
                         "usage": {"input_tokens": 1, "cache_creation_input_tokens": whole - 1 - again, "cache_read_input_tokens": again, "output_tokens": out}}

    def left(self, body):
        """What is left of a request once the API has done to it what it asks for."""
        edits = body.get("context_management", {}).get("edits", [])
        length = self.length(body)
        if not edits or not isinstance(length, int) or length <= edits[0]["trigger"]["value"]:
            return body
        body, names, results = json.loads(json.dumps(body)), {}, []
        for b in [b for m in body["messages"] for b in m["content"]]:
            if b["type"] == "tool_use":
                names[b["id"]] = b["name"]
            elif b["type"] == "tool_result":
                results.append((b, names[b["tool_use_id"]] in edits[0]["exclude_tools"]))
        counted = [b["tool_use_id"] for b, excepted in results if self.counts_excepted or not excepted]
        for b, excepted in results:
            if not excepted and b["tool_use_id"] not in counted[-edits[0]["keep"]["value"]:]:
                b["content"] = [says("(left out)")]
        return body

    def _strange_edit(self, body):
        """What is not in the API's reference about how old results are to be left out. A name that is no tool's keeps nothing."""
        for e in body.get("context_management", {"edits": []})["edits"]:
            if (set(e) != {"type", "trigger", "keep", "exclude_tools"} or e["type"] != "clear_tool_uses_20250919" or e["trigger"]["type"] != "input_tokens" or e["keep"]["type"] != "tool_uses"
                    or e["trigger"]["value"] < 1 or e["keep"]["value"] < 0 or not set(e["exclude_tools"]) <= {t["name"] for t in body["tools"]}):
                return "context_management: not as the API's reference has it: %s" % json.dumps(e)
        return ""

    def _not_added_to(self, body):
        """What the API would refuse in this request, coming after the last one."""
        asked = {b["id"] for m in body["messages"][-2:-1] if m["role"] == "assistant" for b in m["content"] if b["type"] == "tool_use"}
        told = {b["tool_use_id"] for b in body["messages"][-1]["content"] if b["type"] == "tool_result"}
        if asked != told:
            return "a tool call and its result do not go together"
        if self.before is None:
            return ""
        last, answer = self.before
        if any(body.get(k) != last.get(k) for k in ("model", "system", "tools", "thinking", "output_config", "cache_control")):
            return "something in front of the conversation was changed"
        n = len(last["messages"])
        if body["messages"][:n] != last["messages"] or body["messages"][n:n + 1] not in ([{"role": "assistant", "content": answer}], []):
            return "the conversation was changed and not added to"
        return ""
