"""Local models through any OpenAI-compatible Chat Completions server: Ollama (http://127.0.0.1:11434/v1),
LM Studio (http://127.0.0.1:1234/v1), llama.cpp's llama-server, vLLM. Used by assist.py when "backend" is "local".

Plain HTTP (http.client), no extra packages. Streams Server-Sent Events (stream: true) and hands text to the caller
as it arrives; collects tool calls; can be aborted from another thread (the socket is shut down).
"""

import base64
import http.client
import json
import re
import socket
import threading
import urllib.parse


class LocalError(Exception):
    """The server answered with an error (status, body) or couldn't be reached (status 0)."""

    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:300]}" if status else body)
        self.status, self.body = status, body


class Aborted(Exception):
    pass


class Request:
    """One chat completion request. stream() yields the parsed SSE chunks; abort() stops it from any thread."""

    def __init__(self, base_url, payload, api_key="", timeout=60):
        u = urllib.parse.urlparse(base_url.rstrip("/"))
        self.path = (u.path or "") + "/chat/completions"
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        self.conn = cls(u.hostname, u.port or (443 if u.scheme == "https" else 80), timeout=timeout)
        self.payload = payload
        self.headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
        self.aborted = threading.Event()
        self.sock = None

    def abort(self):
        self.aborted.set()
        try:
            # the socket itself: after getresponse() http.client may hand it to the response (conn.sock = None)
            sock = self.sock or self.conn.sock
            if sock:
                sock.shutdown(socket.SHUT_RDWR)  # wakes a read blocked in another thread
        except OSError:
            pass
        try:
            self.conn.close()
        except Exception:
            pass

    def _send(self):
        try:
            self.conn.request("POST", self.path, json.dumps(self.payload).encode("utf-8"), self.headers)
            self.sock = self.conn.sock
            if self.aborted.is_set():
                raise Aborted()
            resp = self.conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            if self.aborted.is_set():
                raise Aborted() from None
            raise LocalError(0, f"can't reach the local model server: {e!r}") from None
        if resp.status >= 400:
            body = resp.read().decode("utf-8", "replace")
            raise LocalError(resp.status, body)
        return resp

    def stream(self):
        resp = self._send()
        try:
            for raw in resp:
                if self.aborted.is_set():
                    raise Aborted()
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    yield json.loads(data)
                except ValueError:
                    continue
        except (OSError, http.client.HTTPException, ValueError) as e:
            if self.aborted.is_set():
                raise Aborted() from None
            if isinstance(e, socket.timeout):
                raise LocalError(0, "the local model server stopped sending (timed out)") from None
            raise
        finally:
            self.conn.close()


def chat(base_url, payload, on_text, api_key="", timeout=60, hold=None):
    """Streams one completion. on_text(delta) for content; returns {"text", "tool_calls", "finish"}.
    hold: a dict where the live Request is put as hold["req"] (so another thread can abort it)."""
    req = Request(base_url, {**payload, "stream": True}, api_key, timeout)
    if hold is not None:
        hold["req"] = req
    text, calls, finish = [], {}, None
    try:
        for chunk in req.stream():
            for choice in chunk.get("choices") or []:
                d = choice.get("delta") or choice.get("message") or {}
                if d.get("content"):
                    text.append(d["content"])
                    on_text(d["content"])
                for tc in d.get("tool_calls") or []:
                    c = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "arguments": ""})
                    c["id"] = tc.get("id") or c["id"]
                    f = tc.get("function") or {}
                    c["name"] += f.get("name") or ""
                    c["arguments"] += f.get("arguments") or ""
                finish = choice.get("finish_reason") or finish
    finally:
        if hold is not None:
            hold.pop("req", None)
    return {"text": "".join(text), "tool_calls": [calls[k] for k in sorted(calls)], "finish": finish}


def image_part(path):
    """A screenshot as an OpenAI image content part (data URL)."""
    data = base64.standard_b64encode(open(path, "rb").read()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}


def mentions(err, *words):
    body = (getattr(err, "body", "") or str(err)).lower()
    return any(w in body for w in words)


class ThinkFilter:
    """Drops <think>...</think> (reasoning models) from streamed text, also when the tags are split across chunks."""

    def __init__(self, out):
        """out: a function, or a filter with feed/finish (then finish() is passed on too)."""
        self.then = out if hasattr(out, "feed") else None
        self.out = out.feed if self.then is not None else out
        self.buf, self.inside = "", False

    def feed(self, delta):
        self.buf += delta
        while self.buf:
            if self.inside:
                i = self.buf.find("</think>")
                if i < 0:
                    self.buf = self.buf[-8:]  # keep a possible partial closing tag
                    return
                self.buf, self.inside = self.buf[i + 8:].lstrip(), False
            else:
                i = self.buf.find("<think>")
                if i >= 0:
                    if self.buf[:i]:
                        self.out(self.buf[:i])
                    self.buf, self.inside = self.buf[i + 7:], True
                    continue
                keep = next((k for k in range(min(6, len(self.buf)), 0, -1) if "<think>".startswith(self.buf[-k:])), 0)
                if self.buf[:len(self.buf) - keep]:
                    self.out(self.buf[:len(self.buf) - keep])
                self.buf = self.buf[len(self.buf) - keep:] if keep else ""
                return

    def finish(self):
        if not self.inside and self.buf:
            self.out(self.buf)
        self.buf = ""
        if self.then is not None:
            self.then.finish()


class PlainText:
    """Makes a weaker model's Markdown speakable and readable in the box: drops **, __, `, heading marks and
    list bullets at line starts, and fenced ``` blocks except a fenced @@CHECKLIST line (kept, for the checklist)."""

    _LINE = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)")

    def __init__(self, out):
        self.out, self.line, self.fence, self.start = out, "", False, True

    def feed(self, delta):
        self.line += delta
        while "\n" in self.line:
            head, self.line = self.line.split("\n", 1)
            self._emit(head, True)
        if self.line and not self.fence and len(self.line) > 12 and not (
                self.start and self.line.lstrip().startswith("```")):
            self._emit(self.line, False)  # 12+ characters: enough to see (and strip) a list/heading mark
            self.line = ""

    def _emit(self, text, newline):
        if self.start and text.strip().startswith("```"):
            self.fence = not self.fence
            return
        if self.fence and "@@CHECKLIST" not in text.upper():
            return
        if self.start:
            text = self._LINE.sub("", text)  # only at the start of a line
        text = text.replace("**", "").replace("__", "").replace("`", "")
        self.start = newline
        self.out(text + ("\n" if newline else ""))

    def finish(self):
        if self.line and not self.fence:
            self._emit(self.line, False)
        self.line = ""
