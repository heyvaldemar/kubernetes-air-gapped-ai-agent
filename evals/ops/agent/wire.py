"""A wire between two processes: JSON-RPC 2.0, one message a line, over a
socket pair made before either end was started.

Nothing listens on a port, so nobody else on the machine can call a service
here, and there is no token to keep: who asks is known by the wire the
question came in on. The agent is given two wires, to its tools and to its
model, and none to the desk where a person says yes.

One question at a time, answered in order.
"""
import json
import socket
import threading

LONGEST = 8 << 20


class Refused(Exception):
    """An answer that is a no, with its reason. Whoever asked may read it."""

    def __init__(self, message, code=-32000):
        super().__init__(message)
        self.message, self.code = message, code


class Gone(Exception):
    """The other end is no longer there."""


def pair():
    """The two ends of a new wire, as sockets."""
    return socket.socketpair()


class Wire:
    def __init__(self, sock):
        self.sock, self.lines, self.n = sock, sock.makefile("rb"), 0
        self.lock = threading.Lock()

    def _read(self):
        try:
            line = self.lines.readline(LONGEST + 1)
        except (OSError, ValueError) as e:
            raise Gone(str(e)) from None
        if not line.endswith(b"\n"):
            raise Gone("the other end is gone" if len(line) <= LONGEST else "a message longer than %d bytes" % LONGEST)
        return json.loads(line)

    def _write(self, message):
        line = json.dumps(message, separators=(",", ":")).encode() + b"\n"
        if len(line) > LONGEST:  # said here, where somebody can be told: the other end could only hang up
            raise Refused("a message of %d bytes, and %d is the most" % (len(line), LONGEST))
        try:
            self.sock.sendall(line)
        except OSError as e:
            raise Gone(str(e)) from None

    def ask(self, method, params=None):
        """The other end's result, or Refused with its reason, or Gone."""
        with self.lock:
            self.n += 1
            self._write({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
            answer = self._read()
        if answer.get("id") != self.n:
            raise Gone("an answer to another question")
        if "error" in answer:
            raise Refused(answer["error"]["message"], answer["error"]["code"])
        return answer["result"]

    def serve(self, handle):
        """Answers until the other end is gone. handle(method, params) gives a
        result or raises Refused; whatever else it raises ends the service."""
        while True:
            try:
                q = self._read()
            except Gone:
                return
            except ValueError:
                q = None
            try:
                if not isinstance(q, dict) or q.get("jsonrpc") != "2.0" or not isinstance(q.get("method"), str) or "id" not in q or not isinstance(q.get("params", {}), dict):
                    raise Refused("Invalid Request", -32600)
                answer = {"result": handle(q["method"], q.get("params", {}))}
            except Refused as r:
                answer = {"error": {"code": r.code, "message": r.message}}
            head = {"jsonrpc": "2.0", "id": q.get("id") if isinstance(q, dict) else None}
            try:
                try:
                    self._write(dict(head, **answer))
                except Refused as r:
                    self._write(dict(head, error={"code": r.code, "message": r.message}))
            except Gone:
                return

    def close(self):
        """Ends both directions, whoever is waiting on them."""
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
