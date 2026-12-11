"""Recipe lookup for the co-pilot: what makes an item in this pack, and what a build needs in total.

With the app running and the ModDecoder mod connected with JEI, every lookup asks the game (JEI's recipes, exactly
what the recipe screen shows, any mod's machines) through the app's local endpoint (MODDECODER_TOOLS, default
http://127.0.0.1:8772). Otherwise, or with --local, it reads an export:
The recipes are the server's own (post-KubeJS: what JEI shows), exported with `/kubejs export debug`
and copied to work/pack/recipes/ (see `update` below). Run from anywhere:

  python recipes.py find turbine casing        item ids that recipes make, best match first
  python recipes.py show colossal_reactors:turbine_casing
                                               the recipes that make it: machine/type, inputs, output count
  python recipes.py need colossal_reactors:turbine_casing 122 [more_id count ...] [--depth 3]
                                               crafting-table breakdown and the totals to gather
  python recipes.py update                     re-copy the export from the server (does NOT run the export):
                                               settings.json "world_ssh" (host) and "recipes_export_dir" (the
                                               server's kubejs/export folder); or copy export/recipes/ into
                                               work/pack/recipes/ by hand

"need" only expands crafting-table recipes (shaped / shapeless); smelting and machine steps are shown as
leaves with "(made in: ...)" so you can say which machine. Tags (#c:ingots/steel) are leaves: any item in
the tag will do, and the checklist can count a tag directly.
The export itself freezes the server for minutes: run `/kubejs export debug` only with nobody online.
"""

import glob
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = HERE / "work" / "pack"
INDEX = PACK / "index.json"
CRAFTING = {"minecraft:crafting_shaped", "minecraft:crafting_shapeless", "crafting_shaped", "crafting_shapeless",
            "minecraft:crafting"}  # the last: the crafting category, when the mod answers (any viewer, or none)
TOOLS = os.environ.get("MODDECODER_TOOLS", "http://127.0.0.1:8772")
OUT_KEYS = re.compile(r"^(result|results|output|outputs|itemresults|itemoutputs|item_output|result_item|"
                      r"outputitem|outputitems|products|product)$", re.I)
SKIP_KEYS = {"neoforge:conditions", "conditions", "type", "category", "group", "pattern", "show_notification",
             "experience", "cookingtime", "time", "energy", "processingtime", "duration", "power"}
BASE = re.compile(r"(_ingot|_nugget|_gem|_dust|_raw|^raw_.*|_log|_planks|_crystal|_shard)$")


# ---------- reading recipes ----------

def _ref(x):
    """An ingredient or result as "mod:id" / "#tag" / "a | b" (alternatives), or None."""
    if isinstance(x, str):
        return x.lower() if ":" in x else None
    if isinstance(x, list):
        alts = [r for r in (_ref(i) for i in x) if r]
        return " | ".join(dict.fromkeys(alts)) or None
    if isinstance(x, dict):
        for k in ("item", "id"):
            if isinstance(x.get(k), str):
                return x[k].lower()
        if isinstance(x.get("tag"), str):
            return "#" + x["tag"].lower().lstrip("#")
        if isinstance(x.get("fluid"), str):
            return "fluid " + x["fluid"].lower()
        for k in ("ingredient", "items", "item", "value"):
            if k in x:
                return _ref(x[k])
    return None


def _count(x):
    if isinstance(x, dict):
        for k in ("count", "amount", "chance_count"):
            v = x.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return int(v) if v >= 1 else 1
    return 1


def _items(node, out, depth=0):
    """Every item reference under node: [(ref, count)]."""
    if depth > 6 or node is None:
        return out
    r = _ref(node) if not isinstance(node, list) else None
    if isinstance(node, list):
        if node and all(isinstance(i, str) for i in node) and len(set(node)) > 1 and depth > 0:
            out.append((_ref(node), 1))  # a list of ids/tags = alternatives for one slot
            return out
        for i in node:
            _items(i, out, depth + 1)
        return out
    if r:
        out.append((r, _count(node)))
        return out
    if isinstance(node, dict):
        for k, v in node.items():
            if k.lower() not in SKIP_KEYS:
                _items(v, out, depth + 1)
    return out


def parse(j):
    """{type, out: [(id, n)], in: [(ref, n)]} for one recipe json, or None if it makes no item."""
    if not isinstance(j, dict):
        return None
    t = str(j.get("type", "?"))
    outs, ins = [], []
    for k, v in j.items():
        if OUT_KEYS.match(k):
            _items(v, outs)
    if t.endswith("crafting_shaped") and isinstance(j.get("pattern"), list) and isinstance(j.get("key"), dict):
        n = defaultdict(int)
        for row in j["pattern"]:
            for ch in str(row):
                if ch != " ":
                    n[ch] += 1
        for ch, c in n.items():
            r = _ref(j["key"].get(ch))
            if r:
                ins.append((r, c))
    else:
        for k, v in j.items():
            if not OUT_KEYS.match(k) and k.lower() not in SKIP_KEYS:
                _items(v, ins)
    outs = [(r, n) for r, n in outs if r and not r.startswith(("#", "fluid "))]
    if not outs:
        return None
    merged = defaultdict(int)
    for r, n in ins:
        merged[r] += n
    return {"type": t, "out": outs, "in": sorted(merged.items())}


def build_index():
    files = glob.glob(str(PACK / "recipes" / "**" / "*.json"), recursive=True)
    by_out = defaultdict(list)
    for f in files:
        try:
            r = parse(json.load(open(f, encoding="utf-8")))
        except Exception:
            continue
        if not r:
            continue
        rid = Path(f).relative_to(PACK / "recipes").as_posix()[:-5]
        rid = rid.replace("/", ":", 1)
        for oid, n in r["out"]:
            by_out[oid].append({"id": rid, "type": r["type"], "makes": n, "in": r["in"],
                                "also": [o for o in r["out"] if o[0] != oid]})
    stamp = max((os.path.getmtime(f) for f in files), default=0)
    INDEX.write_text(json.dumps({"stamp": stamp, "count": len(files), "by_out": by_out}), encoding="utf-8")
    return by_out


# ---------- the running game, through the app and the mod (JEI) ----------

def _tools(path, **params):
    """GET from the app's tools endpoint; the JSON reply, or None when the app or the mod isn't there."""
    url = f"{TOOLS}{path}" + (("?" + urllib.parse.urlencode(params)) if params else "")
    try:
        with urllib.request.urlopen(url, timeout=12) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


class ModIndex(dict):
    """by_out, filled on demand from the mod: item id -> [recipe in the same shape as the export's]."""
    source = "the game (its recipe viewer or, without one, its own recipes, through the ModDecoder mod)"

    def _load(self, item):
        if not dict.__contains__(self, item):
            recipes = []
            if not item.startswith(("#", "fluid ")) and " | " not in item:
                reply = _tools("/recipes", item=item) or {}
                for r in reply.get("recipes") or []:
                    machines = ", ".join(r.get("machines") or [])
                    recipes.append({
                        "id": r.get("type", "?"), "type": r.get("type", "?"),
                        "label": r.get("category", r.get("type", "?")) + (f" in {machines}" if machines else "")
                        + (" (partial: a modded recipe type, its inputs may be incomplete)" if r.get("partial") else ""),
                        "makes": int(r.get("makes") or 1),
                        "in": [(i["ref"], int(i.get("count") or 1)) for i in r.get("inputs") or []],
                        "also": [(a["ref"], int(a.get("count") or 1)) for a in r.get("also") or []]})
            dict.__setitem__(self, item, recipes)
        return dict.__getitem__(self, item)

    def get(self, item, default=None):
        return self._load(item) or default

    def __getitem__(self, item):
        return self._load(item)

    def __contains__(self, item):
        return bool(self._load(item))


def _use_mod():
    if "--local" in sys.argv:
        return False
    st = _tools("/status")
    return bool(st and st.get("mod") and st.get("recipes"))


def index():
    if _use_mod():
        return ModIndex()
    if not (PACK / "recipes").exists():
        sys.exit("No recipe export on this PC yet: run `python recipes.py update`.")
    if INDEX.exists():
        try:
            return json.loads(INDEX.read_text(encoding="utf-8"))["by_out"]
        except Exception:
            pass
    return build_index()


# ---------- answers ----------

def _rank(recipes):
    """Crafting-table first, then recipes from the item's own mod, then simplest."""
    def key(r):
        return (r["type"] not in CRAFTING, len(r["in"]), r["id"])
    return sorted(recipes, key=key)


def _fmt_in(ins, mult=1):
    return ", ".join(f"{n * mult} {r}" for r, n in ins) or "nothing listed"


def find(words):
    if _use_mod():
        reply = _tools("/find", q=" ".join(words)) or {}
        items = reply.get("items") or []
        if not items:
            return f"No item matching {' '.join(words)!r} in the game."
        return "\n".join(f"{i['id']}  ({i['name']})" for i in items)
    idx = index()
    q = [w.lower() for w in words]
    hits = []
    for oid in idx:
        s = oid.replace("_", " ")
        if all(w in s for w in q):
            path = oid.split(":")[1].replace("_", " ")
            hits.append((path != " ".join(q), len(oid), oid))
    hits.sort()
    if not hits:
        return f"No recipe makes anything matching {' '.join(words)!r}."
    return "\n".join(f"{oid}  ({len(idx[oid])} recipes)" for _, _, oid in hits[:15])


def show(item, n=6):
    idx = index()
    item = item.lower()
    rs = idx.get(item)
    if not rs:
        return f"No recipe makes {item} (a base material, a drop, or a wrong id: try `find`)."
    lines = [f"{item}: {len(rs)} recipes"]
    for r in _rank(rs)[:n]:
        also = f" (+ {', '.join(f'{c} {o}' for o, c in r['also'])})" if r["also"] else ""
        where = r.get("label") or f"{r['type']}   [{r['id']}]"
        lines.append(f"- {where} makes {r['makes']}{also}: {_fmt_in(r['in'])}")
    return "\n".join(lines)


def need(targets, depth=3):
    idx = index()
    totals = defaultdict(int)
    made_in = {}
    lines = []

    def craftable(ref):
        return ref in idx and any(r["type"] in CRAFTING for r in idx[ref])

    def expand(ref, count, level, path):
        pad = "  " * level
        alt = ref.split(" | ")[0] if " | " in ref else ref
        if (ref.startswith("#") or " | " in ref or level >= depth or alt in path
                or BASE.search(alt.split(":")[-1]) or not craftable(alt)):
            totals[ref] += count
            if alt in idx and not ref.startswith("#"):
                kinds = sorted({r.get("label", r["type"]) for r in idx[alt] if r["type"] not in CRAFTING})
                made_in[ref] = kinds[:3] or ["crafting table"]
            return
        r = _rank([r for r in idx[alt] if r["type"] in CRAFTING])[0]
        crafts = math.ceil(count / r["makes"])
        extra = crafts * r["makes"] - count
        lines.append(f"{pad}{count} {alt}: {crafts} crafts (makes {r['makes']} each"
                     f"{f', {extra} spare' if extra else ''}) of {_fmt_in(r['in'])} each craft")
        for i, c in r["in"]:
            expand(i, c * crafts, level + 1, path | {alt})

    for item, count in targets:
        expand(item.lower(), count, 0, frozenset())
    out = ["Crafting steps:"] + (lines or ["  (nothing to craft: these are gathered or machine-made)"])
    out.append("Totals to gather:")
    for ref, c in sorted(totals.items(), key=lambda kv: -kv[1]):
        how = f"  (made in: {', '.join(made_in[ref])})" if ref in made_in else ""
        out.append(f"  {c} {ref}{how}")
    return "\n".join(out)


def update():
    """Copies the export from the server. Never runs `/kubejs export debug` (that freezes the server)."""
    settings = HERE / "settings.json"
    s = json.loads(settings.read_text(encoding="utf-8-sig")) if settings.exists() else {}
    host, folder = s.get("world_ssh", ""), s.get("recipes_export_dir", "")
    if not host or not folder:
        sys.exit('Set "world_ssh" and "recipes_export_dir" in settings.json first, or copy the export\'s recipes/ '
                 "folder into work/pack/recipes/ yourself.")
    PACK.mkdir(parents=True, exist_ok=True)
    tgz = PACK / "export.tgz"
    with open(tgz, "wb") as f:
        subprocess.run(["ssh", host, f"nice -n 19 tar czf - -C '{folder}' recipes"], stdout=f, check=True)
    subprocess.run(["tar", "xzf", str(tgz), "-C", str(PACK)], check=True)
    tgz.unlink()
    INDEX.unlink(missing_ok=True)
    return f"{len(build_index())} items have recipes."


def main(argv):
    argv = [a for a in argv if a != "--local"]
    if not argv or argv[0] in ("-h", "--help"):
        return __doc__
    cmd, rest = argv[0], argv[1:]
    if cmd == "find" and rest:
        return find(rest)
    if cmd == "show" and rest:
        return show(rest[0])
    if cmd == "need" and rest:
        depth = 3
        if "--depth" in rest:
            i = rest.index("--depth")
            depth = int(rest[i + 1])
            rest = rest[:i] + rest[i + 2:]
        pairs = [(rest[i], int(rest[i + 1]) if i + 1 < len(rest) else 1) for i in range(0, len(rest), 2)]
        return need(pairs, depth)
    if cmd == "update":
        return update()
    return __doc__


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(main(sys.argv[1:]))
