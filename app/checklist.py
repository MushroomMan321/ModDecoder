"""The co-pilot's on-screen checklist (used by assist.py).

One checklist at a time, saved in work/checklist.json so it survives a restart, drawn by the chat overlay
(http://127.0.0.1:8770/checklist: the click-through window over the game, and the same page works as an OBS
browser source if viewers should see it).

How it changes:
  - Claude makes or edits it: ask "make a checklist for building a turbine". Claude says a line out loud and
    adds a machine line after it, `@@CHECKLIST {json}`, that is never spoken (see apply()).
  - Quick voice commands handled here without Claude (about 2 s instead of 5): "check off the rotor blades",
    "tick off step three", "mark the casings done", "uncheck two", "I finished the glass", "hide / show /
    clear the checklist".
  - Saved checklists: checklists/<name>.json ({"title", "spoken", "names": [other spoken names], "items"}).
    "Put the turbine checklist on screen" (or show / load / bring up ...) loads checklists/turbine.json unticked,
    without Claude. A name with no saved file goes to Claude as before.
  - Inventory: an item can say what it needs ({"bigreactors:turbine_housing": 34}). assist.py polls the
    server's /mdinv every few seconds, shows "12/34" next to it and ticks it off once you carry enough.
    A need can be an item tag instead ({"#c:ingots/steel": 140}): any item in the tag counts. assist.py asks the
    server for those with vanilla `execute if items entity <player> container.* #tag` (no server script needed).
"""

import difflib
import json
import re
import threading

MARK = "@@CHECKLIST"

NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
NUMBERS.update({w: i for i, w in enumerate(
    "zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
    "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split())})
NUMBERS.update({"to": 2, "too": 2, "for": 4, "won": 1})  # what Whisper writes for a lone "two" / "four"
STOP = set("the a an step item number one ones my off done and of to for it that this all thing please okay ok "
           "now just as is are with on in".split())

_VERB = r"(?:ok(?:ay)?|please|co-?pilot|alright|cool|nice|great|and)?,?\s*"
_PATTERNS = [
    ("uncheck", re.compile(r"^" + _VERB + r"(?:un-?check|un-?tick|un-?mark)(?: off)? (.+)$")),
    ("check", re.compile(r"^" + _VERB + r"(?:check|tick|cross|knock)(?:ed)? off (.+)$")),
    ("check", re.compile(r"^" + _VERB + r"(?:check|tick|cross) (.+?) off$")),
    ("check", re.compile(r"^" + _VERB + r"tick (.+)$")),
    ("check", re.compile(r"^" + _VERB + r"mark (.+?) (?:as )?(?:done|complete|completed|finished)$")),
    ("check", re.compile(r"^" + _VERB + r"(?:i(?:'ve| have)? )?(?:finished|completed|done with) (.+)$")),
    ("check", re.compile(r"^" + _VERB + r"(.+?) (?:is|are) done$")),
]
_LIST = r"(?:the |my )?check ?list"
# "put the turbine checklist on screen", "show the turbine checklist", "load the turbine checklist": a saved one
_LOAD = re.compile(r"^" + _VERB + r"(?:put|show|bring up|pull up|load|open|get|give me) (?:up )?(.+?) check ?list"
                   r"(?: up)?(?: (?:on|onto|up on) (?:the |my )?screen)?(?: up)?$")
_SIMPLE = [
    ("hide", re.compile(r"^" + _VERB + r"(?:hide|close) " + _LIST + r"$")),
    ("show", re.compile(r"^" + _VERB + r"(?:show|open|bring back) " + _LIST + r"$")),
    ("clear", re.compile(r"^" + _VERB + r"(?:clear|delete|remove|reset|scrap|get rid of) " + _LIST + r"$")),
]


def _norm(text):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' -]", " ", text.lower())).strip()


def _tokens(text):
    out = set()
    for w in _norm(text).replace("-", " ").split():
        if w in STOP:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") else w)  # casings ~ casing
    return out


_OP_KEYS = {"set", "check", "uncheck", "add", "remove", "rename", "clear", "hide", "show", "note"}


def _balanced(s, start):
    """End index (exclusive) of the {...} or [...] starting at s[start], or -1."""
    depth, quote = 0, None
    for i in range(start, len(s)):
        c = s[i]
        if quote:
            if c == "\\":
                continue
            if c == quote and s[i - 1] != "\\":
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                return i + 1
    return -1


def _loads_lenient(chunk):
    """JSON, or what weaker models write instead: single quotes, Python True/False/None, trailing commas."""
    try:
        return json.loads(chunk)
    except ValueError:
        pass
    import ast
    try:
        fixed = re.sub(r",\s*([}\]])", r"\1", chunk)
        fixed = re.sub(r"\btrue\b", "True", re.sub(r"\bfalse\b", "False", re.sub(r"\bnull\b", "None", fixed)))
        return ast.literal_eval(fixed)
    except (ValueError, SyntaxError):
        return None


def _ops_after(rest):
    ops = []
    while True:
        starts = [x for x in (rest.find("{"), rest.find("[")) if x >= 0]
        if not starts:
            break
        st = min(starts)
        end = _balanced(rest, st)
        if end < 0:
            break
        obj = _loads_lenient(rest[st:end])
        if obj is None:
            break
        ops += obj if isinstance(obj, list) else [obj]
        rest = rest[end:]
        m = rest.upper().find(MARK)
        if m >= 0:
            rest = rest[m + len(MARK):]
    return ops


def split_answer(text):
    """'spoken words @@CHECKLIST {...}' -> ('spoken words', [op dicts]). Tolerant of what weaker (local) models
    write: any letter case for the marker, single quotes, trailing commas, a ```json fence around it, or a bare
    checklist op object with no marker at all."""
    i = text.upper().find(MARK)
    if i >= 0:
        spoken = text[:i].replace("```json", "").replace("```", "").strip()
        return spoken, _ops_after(text[i + len(MARK):])
    # no marker: a bare {"set": ...} / {"check": [...]} object (often in a ``` fence) still counts
    for m in re.finditer(r"\{", text):
        end = _balanced(text, m.start())
        if end < 0:
            continue
        obj = _loads_lenient(text[m.start():end])
        if isinstance(obj, dict) and obj.keys() & _OP_KEYS and (
                isinstance(obj.get("set"), dict) or any(isinstance(obj.get(k), (list, bool, str)) for k in _OP_KEYS)):
            spoken = text[:m.start()].replace("```json", "").replace("```", "").strip()
            return spoken, [obj]
    return text.strip(), []


class SpokenFilter:
    """Passes streamed text on to `out` until @@CHECKLIST shows up; holds back a half-arrived marker."""

    def __init__(self, out):
        self.out = out
        self.pending = ""
        self.cut = False

    def feed(self, delta):
        if self.cut:
            return
        s = self.pending + delta
        i = s.upper().find(MARK)
        if i >= 0:
            self.cut = True
            self.pending = ""
            if s[:i]:
                self.out(s[:i])
            return
        keep = 0
        for k in range(min(len(MARK) - 1, len(s)), 0, -1):
            if MARK.startswith(s[-k:].upper()):
                keep = k
                break
        self.pending = s[len(s) - keep:] if keep else ""
        if s[:len(s) - keep]:
            self.out(s[:len(s) - keep])

    def finish(self):
        if not self.cut and self.pending:
            self.out(self.pending)
        self.pending = ""


def _count(counts, key):
    key = key.strip().lower()
    if key in counts:
        return counts[key]
    if key.startswith("#"):
        return 0  # a tag the server didn't count (unknown tag): never guess from ids
    path = key.split(":")[-1]
    return sum(v for k, v in counts.items() if k.split(":")[-1] == path)


class Checklist:
    def __init__(self, path, post, log):
        self.path = path
        self.post = post   # post(dict): sends the state to the overlay
        self.log = log
        self.lock = threading.RLock()
        self.data = {"title": "", "items": [], "visible": True}
        try:
            self.data.update(json.loads(path.read_text(encoding="utf-8-sig")))
        except Exception:
            pass

    # ----- state -----

    @property
    def items(self):
        return self.data["items"]

    def _save(self):
        self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        self.push()

    def push(self):
        with self.lock:
            self.post(json.loads(json.dumps(self.data)))

    @staticmethod
    def _item(x):
        if isinstance(x, str):
            return {"text": x, "done": False}
        need = x.get("need") or None
        if need:
            need = {str(k).lower(): int(v) for k, v in need.items() if int(v) > 0} or None
        it = {"text": str(x.get("text", "")).strip(), "done": bool(x.get("done", False))}
        if need:
            it["need"] = need
        return it

    def needed_tags(self):
        """The "#tag" needs of steps not yet done, e.g. {"#c:ingots/steel"}."""
        with self.lock:
            return {k for it in self.items if it.get("need") and not it["done"] for k in it["need"] if k.startswith("#")}

    def wants_inventory(self):
        return self.data.get("visible", True) and any(it.get("need") and not it["done"] for it in self.items)

    def prompt_text(self):
        """The current checklist as Claude sees it in each message (numbers are what ops use)."""
        with self.lock:
            if not self.items:
                return "Checklist on screen: none.\n"
            lines = [f"Checklist on screen: \"{self.data['title']}\"" +
                     ("" if self.data.get("visible", True) else " (hidden)")]
            for i, it in enumerate(self.items, 1):
                extra = ""
                if it.get("need"):
                    have = it.get("have", {})
                    extra = " (needs " + ", ".join(f"{have.get(k, 0)}/{v} {k}" for k, v in it["need"].items()) + ")"
                lines.append(f"{i}. [{'x' if it['done'] else ' '}] {it['text']}{extra}")
            return "\n".join(lines) + "\n"

    # ----- Claude's ops -----

    def apply(self, ops):
        """ops from @@CHECKLIST: {"set": {"title": "...", "items": [{"text": "...", "need": {"id": n}}]}},
        {"add": [...]}, {"check": [n]}, {"uncheck": [n]}, {"remove": [n]}, {"rename": "title"},
        {"clear": true}, {"hide": true}, {"show": true}. Numbers are 1-based, as shown to Claude."""
        done = []
        with self.lock:
            for op in ops:
                if not isinstance(op, dict):
                    continue
                if "set" in op:
                    s = op["set"] or {}
                    self.data = {"title": str(s.get("title", "Checklist")),
                                 "items": [self._item(x) for x in s.get("items", [])], "visible": True}
                    done.append(f"set {len(self.items)} items")
                if op.get("clear"):
                    self.data = {"title": "", "items": [], "visible": True}
                    done.append("cleared")
                if "rename" in op:
                    self.data["title"] = str(op["rename"])
                for x in op.get("add") or []:
                    self.items.append(self._item(x))
                    done.append("added")
                for key, val in (("check", True), ("uncheck", False)):
                    for n in op.get(key) or []:
                        if isinstance(n, int) and 1 <= n <= len(self.items):
                            self.items[n - 1]["done"] = val
                            done.append(f"{key} {n}")
                for n in sorted({n for n in op.get("remove") or [] if isinstance(n, int)}, reverse=True):
                    if 1 <= n <= len(self.items):
                        del self.items[n - 1]
                        done.append(f"remove {n}")
                if op.get("hide"):
                    self.data["visible"] = False
                if op.get("show"):
                    self.data["visible"] = True
            self._save()
        return done

    # ----- quick voice commands -----

    def _find(self, target):
        """Index of the item `target` names, or None if it isn't clear which one."""
        t = _norm(target)
        t = re.sub(r"^(?:the|step|item|number|no)\s+", "", t)
        t = re.sub(r"\s+(?:one|step|item)$", "", t) if t not in ("one",) else t
        if t in ("next", "next step", "current", "current step", "that", "this", "it"):
            for i, it in enumerate(self.items):
                if not it["done"]:
                    return i
            return None
        if t in ("last", "last step", "final", "final step"):
            return len(self.items) - 1 if self.items else None
        words = t.split()
        if words and len(words) <= 2:
            w = words[-1]
            n = int(w) if w.isdigit() else NUMBERS.get(w)
            if n is not None and (len(words) == 1 or words[0] in ("step", "number", "item", "the")):
                return n - 1 if 1 <= n <= len(self.items) else None
        want = _tokens(t)
        if not want:
            return None
        scored = []
        for i, it in enumerate(self.items):
            have = _tokens(it["text"])
            overlap = len(want & have) / len(want)
            ratio = difflib.SequenceMatcher(None, " ".join(sorted(want)), " ".join(sorted(have))).ratio()
            scored.append((overlap + 0.5 * ratio, i))
        scored.sort(reverse=True)
        best = scored[0]
        second = scored[1][0] if len(scored) > 1 else 0
        if best[0] >= 0.75 and best[0] - second >= 0.2:
            return best[1]
        return None

    # ----- saved checklists (checklists/*.json next to this file) -----

    def _saved(self):
        """{file stem: data} for every saved checklist; a file can list other spoken names under "names"."""
        out = {}
        for f in sorted((self.path.parent.parent / "checklists").glob("*.json")):
            try:
                out[f.stem] = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception as e:
                self.log("checklist: can't read", f.name, e)
        return out

    def _load_saved(self, name):
        """Puts the saved checklist `name` names on screen, unticked; returns what to say, or None if none matches."""
        want = _tokens(name)
        if not want:
            return None
        best, score = None, 0.0
        for stem, data in self._saved().items():
            for alias in [stem.replace("-", " ")] + list(data.get("names", [])):
                have = _tokens(alias)
                s = len(want & have) / len(want | have) if have else 0
                if s > score:
                    best, score = data, s
        if not best or score < 0.5:
            return None
        self.data = {"title": str(best.get("title", "Checklist")),
                     "items": [self._item(x) for x in best.get("items", [])], "visible": True}
        self._save()
        return f"{best.get('spoken') or self.data['title']}. It's on screen: {len(self.items)} steps."

    def local(self, question):
        """Handles a quick checklist command; returns what to say, or None to ask Claude instead."""
        q = _norm(question)
        with self.lock:
            m = _LOAD.match(q)
            if m:
                name = re.sub(r"^(?:the|my|a)\s+", "", m.group(1)).strip()
                if name and name not in ("the", "my", "a"):
                    said = self._load_saved(name)
                    if said:
                        return said
            for kind, rx in _SIMPLE:
                if rx.match(q):
                    if kind == "clear":
                        self.data = {"title": "", "items": [], "visible": True}
                        self._save()
                        return "Checklist cleared."
                    if not self.items:
                        return "There's no checklist yet. Ask me to make one."
                    self.data["visible"] = kind == "show"
                    self._save()
                    return "Checklist hidden." if kind == "hide" else "Checklist's back."
            if not self.items:
                return None
            for kind, rx in _PATTERNS:
                m = rx.match(q)
                if not m:
                    continue
                target = m.group(1)
                parts = [target]
                idx = self._find(target)
                found = [idx] if idx is not None else []
                if idx is None and " and " in target:
                    parts = target.split(" and ")
                    found = [self._find(p) for p in parts]
                    if None in found:
                        return None
                if not found:
                    return None
                for i in found:
                    self.items[i]["done"] = kind == "check"
                self.data["visible"] = True
                self._save()
                names = " and ".join(self.items[i]["text"] for i in found)
                if kind == "uncheck":
                    return f"Unchecked {names}."
                left = [it for it in self.items if not it["done"]]
                if not left:
                    return f"Checked off {names}. That's the whole checklist done."
                return f"Checked off {names}. Next: {left[0]['text']}."
        return None

    # ----- inventory -----

    def update_inventory(self, counts):
        """counts {item id: n}; returns the texts of items this ticked off."""
        newly, changed = [], False
        with self.lock:
            for it in self.items:
                if not it.get("need") or it["done"]:
                    continue
                have = {k: min(_count(counts, k), v) for k, v in it["need"].items()}
                if have != it.get("have"):
                    it["have"] = have
                    changed = True
                if all(have[k] >= v for k, v in it["need"].items()):
                    it["done"] = True
                    it["auto"] = True
                    newly.append(it["text"])
                    changed = True
            if changed:
                self._save()
        return newly


def parse_inv(text):
    """'inv: ae2:fluix_crystal=12 minecraft:glass=64' -> {id: n}; None if it isn't an inventory line."""
    if not text or not text.startswith("inv:"):
        return None
    out = {}
    for part in text[4:].split():
        k, _, v = part.rpartition("=")
        if k and v.isdigit():
            out[k.lower()] = out.get(k.lower(), 0) + int(v)
    return out
