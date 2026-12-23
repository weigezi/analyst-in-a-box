"""Checks a workspace and reports what it finds. This module is a tool: it lists references to things that do not
exist (as what is missing) and returns numbers as evidence. It never rules on a label, a status word or a list of
allowed words, and it never decides whether the analysis may go on."""

from __future__ import annotations

import datetime as dt
import math

from . import date_evidence, judge
from .sources import AGGS
from .workspace import Workspace, label


def _cannot(where: str, field: str, value, why: str, fix: str) -> str:
    """One fixable message: which field, what it holds, why the calculator cannot use it, what to change.
    The reader fixes the field and submits again; nothing is changed here and nothing is stopped."""
    shown = "missing" if value is None else repr(value)
    return f"{where}: field {field} = {shown} cannot be computed: {why}; {fix}"


OPERATORS = ("multiply", "divide")


def model_problems(ws: Workspace) -> list[str]:
    p = []
    dims = ws.dimensions
    for name, m in ws.measures.items():
        w = f"measure {name}"
        if m.get("source") not in ws.sources.specs:
            p.append(f"{w}: unknown source '{m.get('source')}'")
        if m.get("agg") not in AGGS:
            p.append(_cannot(w, "agg", m.get("agg"), "the calculator knows only " + ", ".join(sorted(AGGS)),
                             "set agg to one of them"))
        if m.get("agg") != "count" and not m.get("column"):
            p.append(_cannot(w, "column", m.get("column"), f"agg {m.get('agg')!r} needs a column to read",
                             "set column to a column of the source (count needs none)"))
        if not m.get("date"):
            p.append(_cannot(w, "date", m.get("date"), "without a date column the measure cannot be cut by time",
                             "set date to a date column of the source"))
        for d in m.get("dimensions", []):
            if d not in dims:
                p.append(f"{w}: unknown dimension '{d}'")
    for name, m in ws.metrics.items():
        w = f"metric {name}"
        if m.get("kind") == "ratio":
            for part in ("numerator", "denominator"):
                if m.get(part) not in ws.metrics:
                    p.append(f"{w}: {part} '{m.get(part)}' is not a metric")
        elif m.get("measure") not in ws.measures:
            p.append(f"{w}: unknown measure '{m.get('measure')}'")
    for ident in ws.model.get("identities", []):
        w = f"identity {ident.get('id')}"
        for x in [ident.get("left")] + list(ident.get("factors", [])):
            if x not in ws.metrics:
                p.append(f"{w}: '{x}' is not a metric")
        if ident.get("operator") not in OPERATORS:
            p.append(_cannot(w, "operator", ident.get("operator"),
                             "only multiply (left = the product of the factors) and divide (left = first factor / "
                             "second factor) are calculated", "set operator to multiply or divide"))
        elif ident.get("operator") == "divide" and len(ident.get("factors", [])) != 2:
            p.append(_cannot(w, "factors", list(ident.get("factors", [])),
                             f"divide needs exactly two factors, found {len(ident.get('factors', []))}",
                             "list the numerator and the denominator, in that order"))
    for metric, pr in (ws.model.get("priorities") or {}).items():
        w = f"priority {metric}"
        if metric not in ws.metrics:
            p.append(f"{w}: unknown metric")
            continue
        allowed = ws.metric_dimensions(metric)
        for d in pr.get("order", []):
            if d not in dims:
                p.append(f"{w}: unknown dimension '{d}'")
            elif d not in allowed:
                p.append(f"{w}: '{d}' cannot cut this metric (its data has no such column)")
    for i, pv in enumerate(ws.model.get("pvm", []) or []):
        w = f"pvm {i}"
        for part in ("metric", "quantity"):
            if pv.get(part) not in ws.metrics:
                p.append(f"{w}: {part} '{pv.get(part)}' is not a metric")
        if pv.get("dimension") not in dims:
            p.append(f"{w}: unknown dimension '{pv.get('dimension')}'")
        elif pv.get("metric") in ws.metrics and pv["dimension"] not in ws.metric_dimensions(pv["metric"]):
            p.append(f"{w}: '{pv['dimension']}' cannot cut {pv['metric']}")
    for c in ws.model.get("comparisons", []):
        w = f"comparison {c.get('id')}"
        if c.get("dimension") not in dims:
            p.append(f"{w}: unknown dimension")
        if c.get("segment_by") and c.get("segment_by") not in dims:
            p.append(f"{w}: unknown segment_by dimension")
        if len(c.get("sides") or []) != 2:
            p.append(_cannot(w, "sides", c.get("sides"),
                             f"a comparison is calculated between exactly two sides, found {len(c.get('sides') or [])}",
                             "list exactly two sides"))
    for sid, sc in (ws.model.get("scopes") or {}).items():
        w = f"scope {sid}"
        if not isinstance(sc, dict):
            p.append(f"{w}: must be a mapping")
            continue
        for part in ("include", "exclude"):
            block = sc.get(part) or {}
            if not isinstance(block, dict):
                p.append(f"{w}: {part} must be a mapping of dimension to value list")
                continue
            for d in block:
                if d not in dims:
                    p.append(f"{w}: unknown dimension '{d}' in {part}")
    return p


def rules_problems(ws: Workspace) -> list[str]:
    p = []
    for name, prm in ws.params.items():
        if "value" not in prm:
            p.append(f"param {name}: needs a value")
    for t in ws.rules.get("tables", []):
        p.extend(judge.validate(t, ws.params))
    return p


def world_problems(ws: Workspace) -> list[str]:
    p = []
    w = ws.world
    ents = {}
    for e in w.get("entities", []):
        if e.get("id") in ents:
            p.append(f"entity {e.get('id')}: duplicate id")
        ents[e.get("id")] = e
        if e.get("dimension") and e["dimension"] not in ws.dimensions:
            p.append(f"entity {e.get('id')}: unknown dimension '{e['dimension']}'")
    names = {}
    for e in ents.values():
        for n in [label(e.get("label"), "en"), label(e.get("label"), "zh")]:
            names.setdefault(n, e["id"])
    for e in ents.values():
        for a in e.get("aliases", []):
            if names.get(a) not in (None, e["id"]):
                p.append(_cannot(f"entity {e['id']}", "aliases", a,
                                 f"it is already the name of entity {names[a]}, so the name would point at two entities",
                                 "remove it or give it a name of its own"))
    for kind in ("relations", "mechanisms", "events", "actions"):
        seen = set()
        for x in w.get(kind, []):
            xid = x.get("id")
            where = f"{kind[:-1]} {xid}"
            if xid in seen:
                p.append(f"{where}: duplicate id")
            seen.add(xid)
            refs = [x.get("subject"), x.get("object")] if kind == "relations" else list(x.get("entities", []))
            for r in refs:
                if r not in ents:
                    p.append(f"{where}: unknown entity '{r}'")
            for m in x.get("metrics", []):
                if m not in ws.metrics:
                    p.append(f"{where}: unknown metric '{m}'")
            if kind == "events":
                a = None
                try:
                    a = dt.date.fromisoformat(str(x["start"]))
                except (KeyError, ValueError):
                    p.append(_cannot(where, "start", x.get("start"), "an event window needs an ISO date (YYYY-MM-DD)",
                                     "set start to a date (end is optional: missing means still going)"))
                if x.get("end") is not None:
                    try:
                        b = dt.date.fromisoformat(str(x["end"]))
                        if a is not None and b < a:
                            p.append(_cannot(where, "end", x["end"], f"it is before start = {x['start']!r}, so the window "
                                             "would run backwards", "correct start or end (nothing was swapped for you)"))
                    except ValueError:
                        p.append(_cannot(where, "end", x["end"], "an event window needs an ISO date (YYYY-MM-DD)",
                                         "set end to a date, or leave it out for an event still going"))
                ev = x.get("evidence") or {}
                if ev.get("source") and ev["source"] not in ws.external.specs:
                    p.append(f"{where}: evidence source '{ev['source']}' is not an external source")
    return p


def world_evidence(ws: Workspace) -> dict:
    """Facts about the world file, nothing ruled on: which actions have no owner written down."""
    return {"actions_without_owner": [x.get("id") for x in ws.world.get("actions", []) if not x.get("owner")]}


def identity_evidence(ws: Workspace, w: tuple, filters: dict | None = None) -> list[dict]:
    """For every identity, the numbers on the data: left, right, their difference and whether they are equal.
    Nothing is ruled on or stopped here; the caller reads the numbers. With filters, the identity is also evaluated
    inside that slice; identities whose parts cannot be cut by the filter are left out.
    An identity that cannot be computed is listed with its error text and no numbers."""
    out = []
    for ident in ws.model.get("identities", []):
        try:
            if filters and not all(set(filters) <= ws.metric_dimensions(x) for x in [ident["left"], *ident["factors"]]):
                continue
            if ident.get("operator") not in OPERATORS:
                raise ValueError(f"operator {ident.get('operator')!r} cannot be computed (only multiply or divide)")
            if ident["operator"] == "divide" and len(ident["factors"]) != 2:
                raise ValueError(f"divide needs exactly two factors, found {len(ident['factors'])}")
            left = float(ws.total(ident["left"], w, filters))
            vals = [ws.total(f, w, filters) for f in ident["factors"]]
            right = float(math.prod(vals) if ident["operator"] == "multiply" else vals[0] / vals[1])
            out.append({"id": ident.get("id"), "left": left, "right": right, "diff": left - right,
                        "closed": math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9)})
        except Exception as exc:  # the numbers cannot be had: say which identity and why, keep going
            out.append({"id": ident.get("id"), "left": None, "right": None, "diff": None, "closed": None,
                        "error": f"{type(exc).__name__}: {exc}"})
    return out


def _walk_sources(obj, where: str, out: list):
    if isinstance(obj, dict):
        src = obj.get("source")
        if isinstance(src, dict):
            out.append((where, str(src.get("kind")), bool(str(src.get("quote") or "").strip())))
        for k, v in obj.items():
            if k in ("source", "history", "alias_sources"):
                continue
            _walk_sources(v, f"{where}.{k}" if where else k, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            label = v.get("id", i) if isinstance(v, dict) else i
            _walk_sources(v, f"{where}[{label}]", out)


def provenance_evidence(ws: Workspace) -> dict:
    """How the sources are filled in, counted per source label (every label alike) with the places that carry
    no quote. A count, not a verdict: nothing is judged by what the label says."""
    found: list = []
    _walk_sources(ws.model, "model", found)
    _walk_sources(ws.rules, "rules", found)
    _walk_sources(ws.world, "world", found)
    by_kind: dict = {}
    for _, kind, quoted in found:
        c = by_kind.setdefault(kind, {"total": 0, "with_quote": 0, "without_quote": 0})
        c["total"] += 1
        c["with_quote" if quoted else "without_quote"] += 1
    return {"by_kind": by_kind, "without_quote": [where for where, _, quoted in found if not quoted]}


def check(ws: Workspace, data_window: tuple | None = None) -> dict:
    """Missing references (problems) plus evidence: provenance counts, world facts and, when a window is given,
    the identity numbers on the data. Evidence never counts as a problem."""
    evidence = world_evidence(ws)
    if data_window:
        evidence["identities"] = identity_evidence(ws, data_window)
        in_identities = [x for i in ws.model.get("identities", []) for x in [i.get("left"), *(i.get("factors") or [])]]
        evidence[date_evidence.FIELD] = ws.rows_with_unparsed_date(metrics=in_identities)
    return {"problems": all_problems(ws), "provenance": provenance_evidence(ws), "evidence": evidence}


def all_problems(ws: Workspace) -> list[str]:
    return model_problems(ws) + rules_problems(ws) + world_problems(ws)
