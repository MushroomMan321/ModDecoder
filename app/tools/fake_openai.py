"""A tiny OpenAI-compatible Chat Completions server for testing backend "local" without a real model.

  python tools/fake_openai.py [--port 18790] [--reject-images] [--reject-tools] [--chunk-delay 0.05]

POST /v1/chat/completions (streaming or not). What it answers depends on the question (the text after "Question:"):
  - "piston" with tools offered: first "Let me check the recipes." and a tool call recipes_show minecraft:piston;
    once the tool result comes back, an answer built from it.
  - "slow": 40 words, half a second apart (for cancel and the time limit).
  - "checklist": a sentence and a checklist op the way weak models write it (```json fence, single quotes, no marker).
  - "look": a plain answer (the app adds the "web search needs Claude" sentence itself).
  - a system prompt about a "pinned note": a two-line note.
  - anything else: <think>...</think> and **markdown** around a short answer (the app should strip both).
--reject-images / --reject-tools answer 400 like servers whose model can't do that.
GET /requests: what it received (images? tools? tool results? the question), GET /reset clears it.
"""

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REQUESTS = []
LOCK = threading.Lock()
OPTS = {}


def _text(content):
    if isinstance(content, str):
        return content
    return " ".join(p.get("text", "") for p in content or [] if isinstance(p, dict) and p.get("type") == "text")


def _question(msgs):
    for m in reversed(msgs):
        if m.get("role") == "user":
            t = _text(m.get("content"))
            return t.split("Question:", 1)[1].strip() if "Question:" in t else t.strip()
    return ""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/requests"):
            with LOCK:
                return self._json(200, REQUESTS)
        if self.path.startswith("/reset"):
            with LOCK:
                REQUESTS.clear()
            return self._json(200, {"ok": True})
        if self.path.rstrip("/").endswith("/models"):
            return self._json(200, {"object": "list", "data": [{"id": "fake-local", "object": "model"}]})
        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self._json(404, {"error": {"message": "not found"}})
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        msgs = req.get("messages") or []
        images = any(isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"])
                     for m in msgs)
        rec = {"t": round(time.time(), 2), "model": req.get("model"), "stream": bool(req.get("stream")),
               "images": images, "tools": [t["function"]["name"] for t in req.get("tools") or []],
               "tool_results": [_text(m.get("content"))[:300] for m in msgs if m.get("role") == "tool"],
               "question": _question(msgs)[:200], "system": _text(msgs[0].get("content"))[:120] if msgs else "",
               "user": next((_text(m.get("content"))[:400] for m in reversed(msgs) if m.get("role") == "user"), ""),
               "auth": self.headers.get("Authorization"), "status": 200}
        with LOCK:
            REQUESTS.append(rec)
        if images and OPTS["reject_images"]:
            rec["status"] = 400
            return self._json(400, {"error": {"message": "model does not support image input"}})
        if req.get("tools") and OPTS["reject_tools"]:
            rec["status"] = 400
            return self._json(400, {"error": {"message": "registry.ollama.ai/library/fake does not support tools"}})
        pieces, tool_call, delay = self._script(req, msgs, rec)
        if not req.get("stream"):
            return self._json(200, {"choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": "".join(pieces)}, "finish_reason": "stop"}]})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for p in pieces:
                self._event({"content": p})
                time.sleep(delay)
            if tool_call:
                args = json.dumps(tool_call[1])
                self._event({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                             "function": {"name": tool_call[0], "arguments": args[:10]}}]})
                self._event({"tool_calls": [{"index": 0, "function": {"arguments": args[10:]}}]})
                self._event({}, "tool_calls")
            else:
                self._event({}, "stop")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except OSError:
            rec["client_went_away"] = True  # the app aborted the stream (cancel / time limit)

    def _event(self, delta, finish=None):
        chunk = {"object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.flush()

    def _script(self, req, msgs, rec):
        q = rec["question"].lower()
        delay = OPTS["chunk_delay"]
        system = rec["system"].lower()

        def chunks(text):
            return [text[i:i + 12] for i in range(0, len(text), 12)]
        if "pinned note" in system:
            return chunks("Piston: 3 planks, 4 cobblestone\n1 iron ingot, 1 redstone dust"), None, delay
        if "reply with ok" in q:
            return ["OK"], None, 0
        if rec["tool_results"]:
            time.sleep(1.5)  # so the box shows "Checking recipes... N s" for a moment
            line = next((l for l in rec["tool_results"][-1].splitlines() if "makes" in l), rec["tool_results"][-1])
            parts = line.split(":", 1)[-1].strip()
            return chunks(f"From the recipe: a piston takes {parts}."), None, delay
        if "checklist" in q:
            return chunks("I put the steps on your checklist.\n```json\n{'set': {'title': 'Piston', 'items': "
                          "[{'text': 'Get 4 cobblestone', 'need': {'minecraft:cobblestone': 4}}, "
                          "{'text': 'Craft the piston'},]}}\n```"), None, delay
        if "piston" in q and req.get("tools"):
            return chunks("Let me check the recipes. "), ("recipes_show", {"item": "minecraft:piston"}), delay
        if "piston" in q:
            return chunks("I can't look recipes up right now, but a piston needs planks, cobblestone, iron and "
                          "redstone."), None, delay
        if "slow" in q:
            return [f"word{i} " for i in range(40)], None, 0.5
        if "look" in q:
            return chunks("Bee fishing is fishing in a river to catch a water bee."), None, delay
        short = re.sub(r"\s+", " ", rec["question"])[:60]
        return chunks(f"<think>They want a short answer.</think>**Hello!** This is the fake local model. "
                      f"You asked: {short}"), None, delay


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=18790)
    ap.add_argument("--reject-images", action="store_true")
    ap.add_argument("--reject-tools", action="store_true")
    ap.add_argument("--chunk-delay", type=float, default=0.05)
    a = ap.parse_args()
    OPTS.update(reject_images=a.reject_images, reject_tools=a.reject_tools, chunk_delay=a.chunk_delay)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"fake OpenAI-compatible server on http://127.0.0.1:{a.port}/v1", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
