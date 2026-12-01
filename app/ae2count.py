"""Counts the items stored in AE2 drives, for the checklist (used by assist.py's checklist poller).

Read-only and needs nothing installed on the server: `data get block x y z inv` on each ME Drive returns its cells,
and each cell lists what it holds ({"#t": "ae2:i", "#": 95L, id: "..."}). settings.json "ae2_drives" lists the drives
as [[x, y, z], ...] in the overworld ("ae2_dim" to change). Only items in those drives' cells count: not storage
buses, ME chests or another network over a quantum bridge.
"""

import re

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?[bBsSlLfFdD]?")
_BARE = re.compile(r"[A-Za-z0-9_.+\-]+")


class _P:
    """A small SNBT reader: just enough for `data get block` output."""

    def __init__(self, s):
        self.s, self.i = s, 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def value(self):
        self.ws()
        c = self.s[self.i]
        if c == "{":
            return self.compound()
        if c == "[":
            return self.list()
        if c in "\"'":
            return self.string()
        m = _NUM.match(self.s, self.i)
        if m and m.end() > self.i:
            end = m.end()
            # a bare word that starts like a number ("1x") is a string
            if end < len(self.s) and (self.s[end].isalnum() or self.s[end] == "_"):
                return self.bare()
            self.i = end
            t = m.group(0).rstrip("bBsSlLfFdD")
            try:
                return int(t)
            except ValueError:
                return float(t)
        return self.bare()

    def bare(self):
        m = _BARE.match(self.s, self.i)
        self.i = m.end()
        return m.group(0)

    def string(self):
        q = self.s[self.i]
        self.i += 1
        out = []
        while self.s[self.i] != q:
            if self.s[self.i] == "\\":
                self.i += 1
            out.append(self.s[self.i])
            self.i += 1
        self.i += 1
        return "".join(out)

    def compound(self):
        self.i += 1
        out = {}
        while True:
            self.ws()
            if self.s[self.i] == "}":
                self.i += 1
                return out
            k = self.string() if self.s[self.i] in "\"'" else self.bare()
            self.ws()
            self.i += 1  # ':'
            out[k] = self.value()
            self.ws()
            if self.s[self.i] == ",":
                self.i += 1

    def list(self):
        self.i += 1
        self.ws()
        if re.match(r"[BIL];", self.s[self.i:self.i + 2]):
            self.i += 2
        out = []
        while True:
            self.ws()
            if self.s[self.i] == "]":
                self.i += 1
                return out
            out.append(self.value())
            self.ws()
            if self.s[self.i] == ",":
                self.i += 1


def parse_drive(text):
    """`data get block ... inv` output -> {item id: count} over every cell in the drive; None if it isn't one."""
    if not text or "has the following block data:" not in text:
        return None
    data = _P(text.split("has the following block data:", 1)[1].strip()).value()
    out = {}
    for slot in (data.values() if isinstance(data, dict) else []):
        cells = ((slot or {}).get("components") or {}).get("ae2:storage_cell_inv") or []
        for e in cells:
            if isinstance(e, dict) and e.get("#t", "ae2:i") == "ae2:i" and isinstance(e.get("id"), str):
                k = e["id"].lower()
                out[k] = out.get(k, 0) + int(e.get("#", 1))
    return out


def count_drives(run, drives, dim="minecraft:overworld"):
    """{item id: count} summed over the drives; run(command) -> server text. None if no drive answered."""
    total, ok = {}, False
    for x, y, z in drives:
        got = parse_drive(run(f"execute in {dim} run data get block {x} {y} {z} inv"))
        if got is None:
            continue
        ok = True
        for k, v in got.items():
            total[k] = total.get(k, 0) + v
    return total if ok else None
