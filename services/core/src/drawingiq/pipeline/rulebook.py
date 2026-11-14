"""The rulebook: the project pack checked against what the legend sheets say.

The pack (code tables, symbol names, known gaps) may come from a hand-made
template or be built from the legend reading. Either way the engineer confirms
it here, row by row, with the legend crop beside each value:

  match        pack and legend agree
  differs      both have a value and they disagree (pack wins until edited)
  pack_only    in the pack, not found on the legend sheet
  legend_only  on the legend sheet, not in the pack
  no_meaning   the code is listed but nobody says what it means

Gaps are questions the legend leaves open. Some come with the pack; others
are found by looking at the drawings (codes used there that the legend never
defines). Each gap carries its evidence and the engineer's answer.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any

PRODUCER = "rulebook@0.1"

# Headings on legend sheets -> pack table keys.
TABLE_HINTS: list[tuple[str, str]] = [
    ("fluid", "fluid"), ("temperature", "temp_class"), ("insulation", "insulation"),
    ("material", "material"), ("alarm", "alarm"), ("start", "annotation"), ("annotation", "annotation"),
    ("valve", "valve_spec"), ("equipment", "equipment_prefix"),
]
TABLE_TITLES = {
    "fluid": "Fluid symbol", "temp_class": "Temperature class", "insulation": "Insulation",
    "material": "Piping material", "alarm": "Alarm", "annotation": "Annotations",
    "instrument_location": "Instrument location", "io_type": "I/O type",
    "valve_spec": "Valve spec code", "equipment_prefix": "Equipment tag prefix",
}
# Gaps that are answered by filling a code table.
GAP_TABLES = {"valve-codes": "valve_spec", "equipment-prefixes": "equipment_prefix",
              "process-fluid-meanings": "fluid"}
MATCH = 0.82


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _norm(text: str | None) -> str:
    t = (text or "").lower()
    t = t.replace("°c", "c").replace("deg.c", "c").replace("degc", "c").replace("°", "")
    return re.sub(r"[^a-z0-9]", "", t)


def similar(a: str | None, b: str | None) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def covers(short: str | None, long: str | None) -> float:
    """How much of the shorter text the longer one contains ('Local Instrument' in 'Local instrument (plain circle)')."""
    na, nb = _norm(short), _norm(long)
    if not na or not nb:
        return 0.0
    if len(na) > len(nb):
        na, nb = nb, na
    m = SequenceMatcher(None, na, nb, autojunk=False)
    return sum(b.size for b in m.get_matching_blocks()) / len(na)


_LOOK = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B"})


def same_code(a: str, b: str) -> bool:
    return a == b or a.upper().translate(_LOOK) == b.upper().translate(_LOOK)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "table"


# ---------------------------------------------------------------- legend -> tables

def _legend_tables(readings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten the tables of every legend page, remembering where each row was read."""
    out = []
    for r in readings:
        for t in r["legend"]["tables"]:
            out.append({**t, "sheet_id": r["sheet_id"]})
    return out


def table_key(t: dict[str, Any], pack: dict[str, Any] | None) -> str:
    """Which pack table a legend table fills: most shared codes, else its heading."""
    codes = {e["code"] for e in t["entries"]}
    if pack:
        best, best_n = None, 0
        for key, table in (pack.get("codes") or {}).items():
            n = len(codes & set(table))
            if n > best_n:
                best, best_n = key, n
        if best and best_n >= max(1, 0.4 * len(codes)):
            return best
    head = (t.get("header") or "").lower()
    for word, key in TABLE_HINTS:
        if word in head:
            return key
    return slug(t.get("header") or t.get("group") or "table")


def pack_from_legend(readings: list[dict[str, Any]], name: str = "legend") -> dict[str, Any]:
    """A first pack for a project with no template: every legend table, every symbol name."""
    codes: dict[str, dict[str, str | None]] = {}
    groups: dict[str, dict[str, list[str]]] = {}
    for t in _legend_tables(readings):
        key = table_key(t, {"codes": codes})
        table = codes.setdefault(key, {})
        for e in t["entries"]:
            if e["code"] in ("?", ""):
                continue
            table.setdefault(e["code"], e["meaning"])
        if t.get("group"):
            groups.setdefault(key, {})[slug(t["group"])] = [e["code"] for e in t["entries"]]
    symbols: dict[str, list[str]] = defaultdict(list)
    for r in readings:
        for s in r["legend"]["symbols"]:
            symbols[slug(s.get("section") or "symbols")].append(s["name"])
    pack: dict[str, Any] = {"pack": name, "version": 1, "source": "built from legend sheets", "confirmed": False,
                            "codes": codes, "symbols": dict(symbols), "gaps": []}
    for key, g in groups.items():
        pack["codes"][f"{key}_group"] = {gname: None for gname in g}
        pack.setdefault("groups", {})[key] = g
    return pack


# ---------------------------------------------------------------- reconcile

def _review(pack: dict[str, Any]) -> dict[str, Any]:
    return pack.setdefault("review", {"entries": {}, "gaps": {}, "tables": {}})


def entry_key(table: str, code: str) -> str:
    return f"{table}:{code}"


def reconcile(pack: dict[str, Any], readings: list[dict[str, Any]],
              observed: dict[str, Any] | None = None) -> dict[str, Any]:
    review = pack.get("review") or {}
    confirmed_entries = review.get("entries", {})
    legend_rows: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    legend_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in _legend_tables(readings):
        key = table_key(t, pack)
        if t.get("group"):
            legend_groups[key].append(t)
            continue
        for e in t["entries"]:
            row = {**e, "sheet_id": t["sheet_id"], "header": t.get("header")}
            if e["code"] in legend_rows[key] and e["code"] != "?":
                legend_rows[key][e["code"]].setdefault("also", []).append(e["meaning"])
            elif e["code"] == "?":
                legend_rows[key][f"?{len(legend_rows[key])}"] = {**row, "code": "?"}
            else:
                legend_rows[key][e["code"]] = row

    legend_symbols = [{**s, "sheet_id": r["sheet_id"]} for r in readings for s in r["legend"].get("symbols", [])]
    codes = {k: v for k, v in (pack.get("codes") or {}).items()
             if isinstance(v, dict) and not k.endswith("_group")}
    tables = []
    for key in list(codes) + [k for k in legend_rows if k not in codes]:
        pack_table = codes.get(key, {})
        rows = []
        seen_legend = set()
        for code, meaning in pack_table.items():
            lg = legend_rows[key].get(code)
            if lg is None:
                # an unread code ("?", serif numerals) or a look-alike reading (D0x3) of this row
                for c2, cand in legend_rows[key].items():
                    if c2 in seen_legend or c2 in pack_table:
                        continue
                    if (c2.startswith("?") and meaning and similar(meaning, cand["meaning"]) >= MATCH) or same_code(c2, code):
                        lg = cand
                        seen_legend.add(c2)
                        break
            else:
                seen_legend.add(code)
            if lg is None and meaning:
                # drawn as a symbol on the legend rather than listed as a code (instrument bubbles)
                sym = max(legend_symbols, key=lambda s: covers(s["name"], meaning), default=None)
                if sym and covers(sym["name"], meaning) >= 0.85 and similar(sym["name"], meaning) >= 0.5:
                    lg = {"code": code, "meaning": sym["name"], "score": None, "rect": sym["bbox"],
                          "sheet_id": sym["sheet_id"], "header": sym.get("section"), "as_symbol": True}
            in_group = any(code in {e["code"] for e in g["entries"]} for g in legend_groups.get(key, []))
            if lg is not None:
                sim = max(similar(meaning, lg["meaning"]),
                          covers(lg["meaning"], meaning) if lg.get("as_symbol") else 0.0)
                status = ("no_meaning" if not meaning and not lg["meaning"] else
                          "match" if sim >= MATCH else
                          "differs" if meaning and lg["meaning"] else
                          "legend_only" if not meaning else "pack_only")
            else:
                status = "no_meaning" if not meaning and in_group else "pack_only" if meaning else "no_meaning"
                sim = 0.0
            rows.append(_row(key, code, meaning, lg, status, sim, confirmed_entries, in_group))
        for code, lg in legend_rows[key].items():
            if code in seen_legend or code in pack_table:
                continue
            rows.append(_row(key, code, None, lg, "legend_only", 0.0, confirmed_entries, False))
        if not rows:
            continue
        header = next((r["legend_header"] for r in rows if r.get("legend_header")), None)
        tables.append({"key": key, "title": TABLE_TITLES.get(key) or header or key, "legend_header": header,
                       "in_pack": key in codes, "rows": rows,
                       "counts": dict(Counter(r["status"] for r in rows)),
                       "confirmed": sum(1 for r in rows if r["confirmed"])})

    groups = []
    for key, gs in legend_groups.items():
        for g in gs:
            legend_codes = [e["code"] for e in g["entries"]]
            pack_group = ((pack.get("codes", {}).get("fluid_group") or {}).get(slug(g["group"]))
                          if key == "fluid" else (pack.get("groups", {}).get(key) or {}).get(slug(g["group"])))
            pack_codes = list(pack_group or [])
            groups.append({"table": key, "name": g["group"], "sheet_id": g["sheet_id"], "rect": g.get("rect"),
                           "legend_codes": legend_codes, "pack_codes": pack_codes,
                           "missing_on_legend": [c for c in pack_codes if c not in legend_codes],
                           "missing_in_pack": [c for c in legend_codes if c not in pack_codes]})

    gaps = gap_list(pack, observed)
    summary = {
        "rows": sum(len(t["rows"]) for t in tables),
        "confirmed": sum(t["confirmed"] for t in tables),
        "by_status": dict(sum((Counter(t["counts"]) for t in tables), Counter())),
        "gaps_open": sum(1 for g in gaps if not g["resolved"]),
        "gaps": len(gaps),
    }
    return {"producer": PRODUCER, "tables": tables, "groups": groups, "gaps": gaps, "summary": summary,
            "confirmed": bool(pack.get("confirmed")), "confirmed_at": pack.get("confirmed_at")}


def _row(key: str, code: str, meaning: str | None, lg: dict[str, Any] | None, status: str, sim: float,
         confirmed: dict[str, Any], in_group: bool) -> dict[str, Any]:
    c = confirmed.get(entry_key(key, code)) or {}
    return {
        "code": code, "pack": meaning, "legend": lg["meaning"] if lg else None,
        "legend_code": lg["code"] if lg else None, "status": status, "similarity": round(sim, 3),
        "score": lg.get("score") if lg else None, "sheet_id": lg.get("sheet_id") if lg else None,
        "rect": lg.get("rect") if lg else None, "legend_header": lg.get("header") if lg else None,
        "legend_also": lg.get("also", []) if lg else [],
        "in_group": in_group, "as_symbol": bool(lg and lg.get("as_symbol")),
        "confirmed": bool(c.get("confirmed")), "confirmed_at": c.get("at"),
    }


# ---------------------------------------------------------------- gaps

def gap_list(pack: dict[str, Any], observed: dict[str, Any] | None) -> list[dict[str, Any]]:
    answers = (pack.get("review") or {}).get("gaps", {})
    codes = pack.get("codes") or {}
    out = []
    for g in pack.get("gaps") or []:
        out.append({"id": g["id"], "text": g["text"], "source": "pack", "table": GAP_TABLES.get(g["id"])})
    if observed:
        for field, items in (observed.get("undefined") or {}).items():
            if items:
                out.append({"id": f"undefined-{field}", "source": "drawings", "table": field,
                            "text": f"{len(items)} {field.replace('_', ' ')} code(s) are used on drawings "
                                    f"but not defined in the legend."})
    for g in out:
        a = answers.get(g["id"]) or {}
        g["answer"] = a.get("answer")
        g["resolved"] = bool(a.get("resolved"))
        g["resolved_at"] = a.get("at")
        g["evidence"] = _evidence(g, codes, observed)
    return out


def _evidence(g: dict[str, Any], codes: dict[str, Any], observed: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What the drawings and the pack say about a gap: codes with counts and where they appear."""
    obs = observed or {}
    gid = g["id"]
    if gid == "process-fluid-meanings":
        return [{"code": c, "count": obs.get("fluid_counts", {}).get(c, 0), "defined": False}
                for c, m in (codes.get("fluid") or {}).items() if not m]
    if gid == "valve-codes":
        table = codes.get("valve_spec") or {}
        return [{**v, "defined": bool(table.get(v["code"]))} for v in obs.get("valve_codes", [])]
    if gid == "equipment-prefixes":
        table = codes.get("equipment_prefix") or {}
        return [{**v, "defined": bool(table.get(v["code"]))} for v in obs.get("tag_prefixes", [])]
    if gid.startswith("undefined-"):
        field = gid.removeprefix("undefined-")
        table = codes.get(field) or {}
        return [{**v, "defined": v["code"] in table} for v in (obs.get("undefined") or {}).get(field, [])]
    return []


# ---------------------------------------------------------------- what the drawings use

VALVE_RE = re.compile(r"\bV[A-Z]-[A-Z0-9]{1,2}\b")
TAG_RE = re.compile(r"^([A-Z]{1,3})-\d{3,4}[A-Z]?$")
_ISSUE = re.compile(r"^(?P<field>jacket fluid|fluid|material|insulation) '(?P<code>[^']*)' not in legend")


def observe(sheets: list[tuple[str, str | None, dict[str, Any]]]) -> dict[str, Any]:
    """Count codes the drawings use: valve specs, tag prefixes, line-number codes the legend lacks.

    sheets: (sheet_id, drawing_no, text.json) for every decoded drawing.
    """
    valves: Counter[str] = Counter()
    tags: Counter[str] = Counter()
    fluids: Counter[str] = Counter()
    where: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    undefined: dict[str, Counter[str]] = defaultdict(Counter)
    examples: dict[tuple[str, str], str] = {}
    for sid, dno, text in sheets:
        label = dno or sid
        for r in text.get("runs", []):
            t = r["text"].strip()
            for m in VALVE_RE.findall(t):
                code = m[:3] + m[3:].replace("0", "D")      # VB-0 is VB-D read with a zero
                valves[code] += 1
                where[("valve", code)][label] += 1
            m = TAG_RE.match(t)
            if m:
                tags[m.group(1)] += 1
                where[("tag", m.group(1))][label] += 1
                examples.setdefault(("tag", m.group(1)), t)
        for ln in text.get("line_numbers", []):
            if ln.get("fluid"):
                fluids[ln["fluid"]] += 1
            for issue in ln.get("issues", []):
                im = _ISSUE.match(issue)
                if im:
                    field = {"jacket fluid": "fluid"}.get(im.group("field"), im.group("field"))
                    undefined[field][im.group("code")] += 1
                    where[(field, im.group("code"))][label] += 1
                    examples.setdefault((field, im.group("code")), ln.get("raw") or "")

    def listing(kind: str, counter: Counter[str], limit: int = 60) -> list[dict[str, Any]]:
        return [{"code": c, "count": n, "sheets": [s for s, _ in where[(kind, c)].most_common(5)],
                 "example": examples.get((kind, c))} for c, n in counter.most_common(limit)]

    return {
        "producer": PRODUCER,
        "valve_codes": listing("valve", valves),
        "tag_prefixes": listing("tag", tags),
        "fluid_counts": dict(fluids),
        "undefined": {f: listing(f, c) for f, c in undefined.items()},
    }


# ---------------------------------------------------------------- edits

def set_entry(pack: dict[str, Any], table: str, code: str, meaning: str | None = None, *,
              set_meaning: bool = False, confirmed: bool | None = None, delete: bool = False) -> None:
    codes = pack.setdefault("codes", {})
    review = _review(pack)
    key = entry_key(table, code)
    if delete or set_meaning or code not in codes.get(table, {}):
        pack["confirmed"] = False          # the rules changed: the engineer confirms again
        pack["confirmed_at"] = None
    if delete:
        codes.get(table, {}).pop(code, None)
        review["entries"].pop(key, None)
        return
    t = codes.setdefault(table, {})
    if set_meaning or code not in t:
        t[code] = (meaning or None) if set_meaning else t.get(code)
    if confirmed is not None:
        review["entries"][key] = {"confirmed": confirmed, "at": now()}


def set_gap(pack: dict[str, Any], gap_id: str, answer: str | None, resolved: bool) -> None:
    _review(pack)["gaps"][gap_id] = {"answer": answer, "resolved": resolved, "at": now()}


def confirm(pack: dict[str, Any], confirmed: bool) -> None:
    pack["confirmed"] = confirmed
    pack["confirmed_at"] = now() if confirmed else None
