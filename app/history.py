"""Question history per world, the feedback log, and the voice commands that never need Claude (used by assist.py).

history.jsonl: one line per answered question, {"id", "t", "world", "q", "a", "rating"}; the last `keep` per world
are kept (older ones are dropped when the file is rewritten). The mod shows them in its history screen.
feedback.jsonl: append-only material for a future eval set: every question with its answer, timings and outcome
({"type": "answer", ...}), and ratings ({"type": "rating", "id", "value": 1 | -1, "source"}).
"""

import json
import re
import threading
import time
import uuid

_DISMISS = re.compile(r"^(?:ok(?:ay)?|alright|cool)?\s*(?:got it|close (?:that|it|this|the answer)|dismiss(?: (?:that|it))?|"
                      r"hide (?:that|it|this|the answer)|thanks?(?: you)?|thank you|never ?mind|that'?s all)$")
_PIN = re.compile(r"^(?:ok(?:ay)?|please)?\s*(?:pin (?:that|it|this)(?: answer)?(?: please)?|save (?:that|it|this)(?: as a note)?|"
                  r"make (?:that|it) a note|keep (?:that|it) on (?:the )?screen)$")
_WRONG = re.compile(r"^(?:no,? )?(?:that'?s|that is|this is|it'?s) (?:wrong|not right|incorrect|not true)$")


def local_command(text):
    """"dismiss" / "pin" / "wrong" for a short spoken command (no Claude needed), else None."""
    t = re.sub(r"[^a-z' ]+", " ", text.lower()).strip()
    t = re.sub(r"\s+", " ", t)
    if len(t) > 40:
        return None
    for name, rx in (("dismiss", _DISMISS), ("pin", _PIN), ("wrong", _WRONG)):
        if rx.match(t):
            return name
    return None


def new_id():
    return uuid.uuid4().hex[:12]


class History:
    def __init__(self, path, keep=50):
        self.path, self.keep = path, keep
        self.lock = threading.Lock()
        self.items = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.items.append(json.loads(line))
        except FileNotFoundError:
            pass

    def _write(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(i) + "\n" for i in self.items), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, world, qid, q, a):
        with self.lock:
            self.items.append({"id": qid, "t": round(time.time()), "world": world or "unknown", "q": q, "a": a})
            mine = [i for i in self.items if i["world"] == (world or "unknown")]
            if len(mine) > self.keep:
                drop = {i["id"] for i in mine[:len(mine) - self.keep]}
                self.items = [i for i in self.items if i["id"] not in drop]
                self._write()
            else:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(self.items[-1]) + "\n")

    def for_world(self, world, limit=50):
        with self.lock:
            return [dict(i) for i in self.items if i["world"] == (world or "unknown")][-limit:][::-1]  # newest first

    def get(self, qid):
        with self.lock:
            return next((dict(i) for i in self.items if i["id"] == qid), None)

    def last(self, world):
        items = self.for_world(world, 1)
        return items[0] if items else None

    def rate(self, qid, value):
        with self.lock:
            for i in self.items:
                if i["id"] == qid:
                    i["rating"] = value
                    self._write()
                    return True
        return False

    def delete(self, qid):
        with self.lock:
            n = len(self.items)
            self.items = [i for i in self.items if i["id"] != qid]
            if len(self.items) != n:
                self._write()
                return True
        return False


class Feedback:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def add(self, **record):
        record.setdefault("t", round(time.time(), 1))
        with self.lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
