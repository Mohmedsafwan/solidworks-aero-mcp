"""Reads the size tables of the user's own SolidWorks Toolbox (swbrowser.sldedb, a SQLite file, opened read-only) and works out
the dimensions of one size of a standard part. No SolidWorks in here; the parser is unit-tested with a small made-up table."""

import glob
import os
import re
import sqlite3
from contextlib import closing

SKIP = ("cthread", "holes")
FIELD = re.compile(r"\[([^\]]*)\]")
GRID = re.compile(r"<\s*grid\s*(-?\d+)\s*>", re.I)
IF = re.compile(r"\$IF\$(.*?)\$ENDIF\$", re.I | re.S)


class ToolboxError(Exception):
    pass


def template(text: str, row: dict, grid: dict) -> str:
    """A value rule such as '{[size] x <Grid10>}' or '{$IF$<Grid60>=Full:359|1=1:<Grid60>$ENDIF$}' filled in; pure."""
    text = (text or "").strip()
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]
    low = {str(k).lower().strip(): v for k, v in row.items()}

    def fill(s):
        s = GRID.sub(lambda m: str(grid.get(int(m[1]), "")), s)
        return FIELD.sub(lambda m: "" if low.get(m[1].lower().strip()) is None else str(low[m[1].lower().strip()]), s)

    def choose(m):
        for branch in m[1].split("|"):
            test, _, value = branch.partition(":")
            left, _, right = test.partition("=")
            if fill(left).strip().lower() == fill(right).strip().lower():
                return value
        return ""
    return fill(IF.sub(choose, text)).strip()


def relation(text: str, controller: dict, grid: dict) -> list:
    """[(column, value)] that rows of a table must have, from '[Size=Controller@Size][Length = <Grid10>]'; pure."""
    low, out = {str(k).lower(): v for k, v in controller.items()}, []
    for part in FIELD.findall(text or ""):
        column, _, value = part.partition("=")
        value = value.strip()
        if value.lower().startswith("controller@"):
            value = low.get(value[11:].strip().lower())
        else:
            value = template(value, controller, grid)
        out.append((column.strip(), value))
    return out


def same(a, b) -> bool:
    """Do two table values say the same ('10' and 10.0, 'M6' and 'm6')?"""
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def _text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def number(text) -> float | None:
    """'0.25', '1/4' or '1-1/2' as a number."""
    s = str(text).strip()
    m = re.fullmatch(r"(?:(\d+)[-\s]+)?(\d+)/(\d+)", s)
    if m:
        return int(m[1] or 0) + int(m[2]) / int(m[3])
    try:
        return float(s)
    except ValueError:
        return None


class Toolbox:
    def __init__(self, root: str):
        self.root = root
        found = glob.glob(os.path.join(root, "lang", "*", "swbrowser.sldedb"))
        if not found:
            raise ToolboxError(f"There is no Toolbox database under {root}.")
        self.path = found[0]
        self._names, self._cache = None, {}

    def _open(self):
        db = sqlite3.connect("file:" + self.path.replace("\\", "/").replace("#", "%23") + "?mode=ro", uri=True)
        db.text_factory = _text
        db.row_factory = sqlite3.Row
        return closing(db)

    def _tables(self, db) -> dict:
        if self._names is None:
            self._names = {r[0].lower(): r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        return self._names

    def items(self, query: str = "", standard: str | None = None) -> list:
        """Every kind of standard part whose standard, group or title holds all the words of the query."""
        words = [w for w in re.split(r"\s+", (query or "").lower()) if w]
        out = []
        with self._open() as db:
            tables = self._tables(db)
            for std in db.execute("select Name, DefaultUnits, TableNamePrefix from Standards where Installed = 1").fetchall():
                label = std["Name"].replace("\u00ae", "").strip()
                if standard and standard.lower() not in label.lower():
                    continue
                prefix = std["TableNamePrefix"]
                for low, table in tables.items():
                    if not low.startswith(prefix.lower() + "type_") or low.endswith(SKIP):
                        continue
                    group = low[len(prefix) + 5:]
                    columns = {r[1].lower() for r in db.execute(f'pragma table_info("{table}")')}
                    if not {"title", "filename", "configurationtable", "datatable", "key"} <= columns:
                        continue
                    for r in db.execute(f'select * from "{table}" where enabled = 1'):
                        r = {k.lower(): r[k] for k in r.keys()}
                        hay = f"{label} {group} {r['name']} {r['title']} {r['filename']}".lower()
                        if r["filename"] and all(w in hay for w in words):
                            inch = str(r.get("datatableunits") or std["DefaultUnits"]).upper().startswith("INCH")
                            out.append({"item": f"{table}:{r['key']}", "title": r["title"], "standard": label, "inch": inch, "file": r["filename"]})
        return out

    def _item(self, db, item: str) -> dict:
        table, _, key = item.rpartition(":")
        name = self._tables(db).get(table.lower())
        row = db.execute(f'select * from "{name}" where key = ?', (key,)).fetchone() if name and re.search(r"(?i)_type_", name) else None
        if row is None:
            raise ToolboxError(f"There is no item '{item}': search_library('...', 'toolbox') lists them.")
        r = {k.lower(): row[k] for k in row.keys()}
        prefix = name[:re.search(r"(?i)type_", name).start()]
        std = db.execute("select Name, DefaultUnits from Standards where lower(TableNamePrefix) = ?", (prefix.lower(),)).fetchone()
        r.update(prefix=prefix, inch=str(r.get("datatableunits") or std["DefaultUnits"]).upper().startswith("INCH"), standard=std["Name"])
        return r

    def _rows(self, db, prefix: str, source: str) -> list:
        name = self._tables(db).get((prefix + source[1:] if source.startswith("+") else source).lower())
        if name is None:
            return []
        if name not in self._cache:
            rows = [{k.lower(): r[k] for k in r.keys()} for r in db.execute(f'select * from "{name}"')]
            self._cache[name] = [r for r in rows if r.get("enabled", 1)]
        return self._cache[name]

    def _grid(self, db, item: dict) -> list:
        rows = self._rows(db, item["prefix"], item["configurationtable"])
        return sorted(rows, key=lambda r: int(r["grid_item_number"]))

    def sizes(self, item: str) -> list:
        with self._open() as db:
            it = self._item(db, item)
            controller = next((g for g in self._grid(db, it) if g["controller"]), None)
            if controller is None:
                raise ToolboxError(f"'{it['title']}' has no table of sizes.")
            out = []
            for row in self._rows(db, it["prefix"], it["datatable"]):
                text = template(controller["valuelist"], row, {})
                if text and text not in out:
                    out.append(text)
            return out

    def resolve(self, item: str, size: str, length: float | None = None, options: dict | None = None) -> dict:
        """One size: {dimensions: [(name, value, raw?)], on, off, choices, name, file, inch}."""
        wanted = {k.lower(): v for k, v in (options or {}).items()}
        with self._open() as db:
            it = self._item(db, item)
            grid = self._grid(db, it)
            controller = next((g for g in grid if g["controller"]), None)
            if controller is None:
                raise ToolboxError(f"'{it['title']}' has no table of sizes.")
            data = self._rows(db, it["prefix"], it["datatable"])
            main = next((r for r in data if same(template(controller["valuelist"], r, {}), size)), None)
            if main is None:
                have = ", ".join(dict.fromkeys(template(controller["valuelist"], r, {}) for r in data))
                raise ToolboxError(f"No size '{size}' of {it['title']}. Sizes: {have[:900]}.")
            values, rows, choices, todo, dims, on, off, lengths = {int(controller["grid_item_number"]): size}, {}, {}, [], [], [], [], None
            todo = [g for g in grid if g is not controller]
            for _ in range(8):  # an item can lean on one further down the list
                later = []
                for g in todo:
                    n, text = int(g["grid_item_number"]), " ".join(str(g[k] or "") for k in ("valuelist", "relationfield"))
                    if any(int(m) not in values and any(int(o["grid_item_number"]) == int(m) for o in grid) for m in GRID.findall(text)):
                        later.append(g)
                        continue
                    options_here = [main]
                    if g["altdatasource"]:
                        need = relation(g["relationfield"], main, values)
                        options_here = [r for r in self._rows(db, it["prefix"], g["altdatasource"])
                                        if all(same(r.get(c.lower()), v) for c, v in need)]
                    texts = [template(g["valuelist"], r, values) for r in options_here]
                    if g["orderby"] and all(number(x) is not None for x in texts):  # the lengths, numbers of teeth ... in order
                        options_here = [r for _, r in sorted(zip(map(number, texts), options_here), key=lambda c: c[0])]
                        texts = [template(g["valuelist"], r, values) for r in options_here]
                    label = (g["grid_item_name"] or "").strip()
                    pick = 0
                    if label.lower() == "length" and texts:
                        lengths = texts
                        if length is None:
                            if len(texts) > 1:
                                raise ToolboxError(f"Give length: {', '.join(list(dict.fromkeys(texts))[:60])} ({'inch' if it['inch'] else 'mm'}).")
                        elif not any(same(number(t), length) for t in texts):
                            raise ToolboxError(f"No length {length:g} in size {size}: {', '.join(list(dict.fromkeys(texts))[:60])} ({'inch' if it['inch'] else 'mm'}).")
                        else:
                            pick = next(i for i, t in enumerate(texts) if same(number(t), length))
                    elif len(set(texts)) > 1 and label:
                        choices[label] = list(dict.fromkeys(texts))
                        if label.lower() in wanted:
                            pick = next((i for i, t in enumerate(texts) if same(t, wanted[label.lower()])), None)
                            if pick is None:
                                raise ToolboxError(f"{label} is one of {', '.join(choices[label])}.")
                    values[n] = texts[pick] if texts else ""
                    rows[n] = options_here[pick] if options_here else {}
                if not later or len(later) == len(todo):
                    todo = later
                    break
                todo = later
            unknown = [k for k in wanted if k not in {c.lower() for c in choices}]
            if unknown:
                raise ToolboxError(f"No choice '{unknown[0]}' (there are: {', '.join(choices) or 'none'}).")
            if length is not None and lengths is None:
                raise ToolboxError(f"'{it['title']}' has no length to choose.")
            name = ""
            for g in grid:
                n = int(g["grid_item_number"])
                if n not in values:
                    continue
                row = rows.get(n, main)
                on += [f.strip() for f in template("{" + (g["onfeatures"] or "") + "}", row, values).split(",") if f.strip()]
                off += [f.strip() for f in template("{" + (g["offfeatures"] or "") + "}", row, values).split(",") if f.strip()]
                if n == 999:
                    name = values[n]
                target = (g["dimension"] or "").strip()
                if "@" in target and number(values[n]) is not None:
                    dims.append((target, number(values[n]), bool(g["nounitconversion"])))
            return {"title": it["title"], "standard": it["standard"], "file": it["filename"], "inch": it["inch"], "dimensions": dims, "on": on,
                    "off": [f for f in off if f not in on], "choices": choices, "name": name, "designation": values.get(1001, "")}

    def part_file(self, filename: str) -> str:
        """Where the part lies on disk: newer versions keep it a folder deeper than the table says."""
        first, base = filename.replace("/", "\\").split("\\")[0], os.path.basename(filename.replace("\\", "/"))
        for folder in (os.path.join(self.root, "browser", first), os.path.join(self.root, "browser")):
            for at, _, files in os.walk(folder):
                for f in files:
                    if f.lower() == base.lower():
                        return os.path.join(at, f)
        raise ToolboxError(f"The Toolbox has no file {base}.")
