"""Intake: from a folder of tables (and the shop's documents) to a workspace, with every inference confirmed.

What it reads is the shape of each table, never what a column is called:
  main table       has a date, the most rows, and numbers
  lookup tables    one row per key (no date); their other columns are attributes of that key
  links            every value of a column in one table appears among the keys (or values) of a column in another;
                   the share of rows that find a match is the coverage, shown to the user
  event records    two dates per row (start and end, start never after end) plus words or groups: campaigns,
                   price changes, holidays
  daily series     one number per date (or per date and one group): visits, weather, a market index
Each of these is a suggestion with its evidence. `confirm` turns only the answered ones into the workspace.

Documents are read by the user's AI tool, not by this script (a script reading prose would be guessing). The tool
proposes mechanisms and events with the sentence they came from; `propose` accepts a proposal only if that
sentence appears in the document, and records it as 'from a document, to confirm'.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import defaults, draft
from .sources import EXACT_COPIES, apply_derived_columns, derive_dates, to_dates, unparsed_dates

TABLE_SUFFIXES = (".csv", ".csv.gz", ".xlsx", ".xls")


class NoTimeAxis(ValueError):
    """No table has dates together with an amount to add up, so there is no 'this period against that one'."""


class NeedsAnswers(ValueError):
    """`confirm` was given a main table other than the suggested one, re-read the tables for it, and found questions
    that only exist for that table. They are saved in draft.json; answer them and run `confirm` again."""

    def __init__(self, message, ids, questions):
        super().__init__(message)
        self.ids, self.questions = ids, questions


# Thresholds are named params (defaults.PARAMS, with their reasons); a workspace's rules.yaml may override them.
def _param(name, ws_dir=None):
    if ws_dir is not None:
        rules_path = Path(ws_dir) / "rules.yaml"
        if rules_path.exists():
            p = ((yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}).get("params") or {}).get(name)
            if p is not None:
                return p["value"]
    return defaults.PARAMS[name]["value"]


def _suffix(p: Path) -> str:
    return "".join(p.suffixes).lower()


def find_tables(paths) -> list[Path]:
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(x for x in p.iterdir() if x.is_file() and _suffix(x).endswith(TABLE_SUFFIXES))
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(p)
    return out


def _name(p: Path) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", p.name.split(".")[0]) or "table"


def _is_key(s: pd.Series) -> bool:
    """One row per value, no gaps, and not a measured number (a float with decimals is a measurement)."""
    if len(s) == 0 or s.isna().any() or not s.is_unique:
        return False
    if pd.api.types.is_float_dtype(s):
        return False
    return not pd.api.types.is_bool_dtype(s)


def _table_facts(name, path, df):
    prof = draft.profile(df)
    shape = {p["column"]: p["shape"] for p in prof}
    dates = [c for c, k in shape.items() if k == "date"]
    comps = draft.composite_dates(df)
    parts = {c for cd in comps for c in cd["columns"]}
    nums = [c for c, k in shape.items() if k == "number" and c not in parts]
    words = [c for c, k in shape.items() if k in ("category", "text", "unique")]
    # Keys are looked for only in tables without dates: in a two-row campaign table every column is "unique".
    keys = [c for c in df.columns if not dates and _is_key(df[c])]
    # A dated table also has keys of its own (a session id, an order id): a child table can point at them. Only
    # whole numbers and words, never a measured amount, and only when the table is big enough for "unique" to mean something.
    row_keys = [c for c in df.columns if dates and c not in dates and len(df) >= 30 and _is_key(df[c])]
    
    facts = {"name": name, "path": str(path), "rows": len(df), "profile": prof, "date_columns": dates,
             "composite_dates": comps, "number_columns": nums, "measure_columns": draft.measure_columns(df, nums),
             "duplicate_rows": int(df.duplicated().sum()), "row_keys": row_keys,
             "word_columns": words, "keys": keys}
    if len(dates) >= 2:
        a, b = dates[:2]
        da, db = to_dates(df[a]), to_dates(df[b])
        # Two dates in order on every row are a start and an end only for a small table or one with no amounts.
        # An orders table (ordered, shipped) passes the order test too, but it is a fact table with two dates.
        small = len(df) <= _param("intake_event_table_max_rows") or not facts["measure_columns"]
        if small and (da <= db).all():
            facts["start_end"] = [a, b]
        elif small and (db <= da).all():
            facts["start_end"] = [b, a]
    if dates and not facts.get("start_end") and len(df) < 30 and len(df) >= _param("intake_small_key_min_rows"):
        # A short dated table (four products, each with a launch date) has keys too. Only whole numbers: with so few rows
        # any word column is unique by chance. A link to such a key must still pass the id-range test in _links.
        facts["row_keys"] = [c for c in df.columns if c not in dates and pd.api.types.is_integer_dtype(df[c]) and _is_key(df[c])]
    has_datetime_with_time = False
    if len(dates) == 1:
        d = dates[0]
        col = df[d]
        try:
            ts = to_dates(col)
            has_datetime_with_time = not ((ts.dt.hour == 0) & (ts.dt.minute == 0) & (ts.dt.second == 0)).all()
        except (ValueError, TypeError):
            pass
        if not has_datetime_with_time:
            groups = [c for c in words if c not in keys and shape[c] == "category"]
            for g in ([], *[[c] for c in groups]):
                if not df.duplicated([d, *g]).any():
                    facts["per_date"] = g
                    break
    
    if "per_date" in facts and not has_datetime_with_time:
        facts["grain"] = "per_date"
    elif dates and not facts.get("start_end"):
        facts["grain"] = "per_event"
    else:
        facts["grain"] = "undated"
    
    facts["id_columns"] = [c for c in nums if draft.is_identifier(df[c], grain=facts["grain"])]
    
    return facts


def _suggest_kind(t, main, links, df, grain=()):
    if t["name"] == main:
        return "main"
    linked = any(lk["left_table"] == t["name"] for lk in links)
    # The detail of the main table (its items) is already added up in the main table: using it too would count twice.
    if any(g["child"] == t["name"] and g["parent"] == main for g in grain):
        return "ignore"
    # A dated table that the main table reaches by its own key, with the link suggested, describes the main table's
    # rows (a session gives the order its channel; an item reaches the session through its order). It is joined in as a
    # lookup; its own dates stay out of the way.
    if t["name"] in {lk["right_table"] for lk in _chain(links, main)} and t["date_columns"] and not t.get("start_end"):
        return "lookup"
    if not t["date_columns"] and not t["composite_dates"]:
        return "lookup" if t["keys"] else "ignore"
    if not t["date_columns"]:   # dated only by a composite (year + month)
        if any(lk["right_table"] == t["name"] and lk["right_is_key"] for lk in links):
            return "lookup"     # other tables point at its key: it describes them (a member list with an enrolment month)
        return "business" if t["measure_columns"] else "ignore"
    if t.get("start_end"):
        return "events" if linked else "calendar"
    if "per_date" in t and t["number_columns"]:
        if not t["per_date"]:
            return "series"
        # grouped daily numbers: whole counts linked to the main table's groups read like business data (visits);
        # measurements (decimals) read like outside data (rainfall). A suggestion only.
        integer = all(float(x).is_integer() for x in df[t["number_columns"]].iloc[:200].stack())
        return "business" if (linked and integer) else "series"
    return "business" if t["number_columns"] else "ignore"


def _child_not_before_parent(frames, tables, left, lcol, right, rcol):
    """Share of matched rows whose child date is not earlier than the parent's date, or None when either table has no
    ordinary date to compare."""
    ld, rd = tables[left]["date_columns"], tables[right]["date_columns"]
    if not ld or not rd or tables[left].get("start_end") or tables[right].get("start_end"):
        return None
    a = frames[left][[lcol, ld[0]]].dropna().astype({lcol: str})
    b = frames[right][[rcol, rd[0]]].dropna().astype({rcol: str}).rename(columns={rcol: lcol, rd[0]: "_parent"})
    m = a.merge(b, on=lcol)
    if m.empty:
        return None
    a_d, b_d = to_dates(m[ld[0]]), to_dates(m["_parent"])
    ok = a_d.notna() & b_d.notna()
    return float((a_d[ok] >= b_d[ok]).mean()) if ok.any() else None


def _range_use(frames, left, lcol, right, rcol):
    """How much of the parent's range of whole-number ids the child's ids span (1.0 = all of it), or None when the
    columns are not whole numbers."""
    a, b = frames[left][lcol].dropna(), frames[right][rcol].dropna()
    if not (pd.api.types.is_integer_dtype(a) and pd.api.types.is_integer_dtype(b)) or b.max() == b.min():
        return None
    return float(a.max() - a.min()) / float(b.max() - b.min())


def _links(tables, frames, main):
    """Candidate links: left column values found among a right column's values.

    Right side: keys of tables without dates (lookups), the own keys of dated tables (a session id), and grouping
    columns of the main table and of lookups. Left side: words and whole numbers, but not amounts. For each left column
    only the best parent is kept: the one whose rows do not come after the child's, then the best coverage."""
    rights = []
    for t in tables.values():
        df = frames[t["name"]]
        dated = bool(t["date_columns"])
        for c in df.columns:
            if c in t["date_columns"]:
                continue
            is_key = c in t["keys"] or c in t["row_keys"]
            if c in t["number_columns"] and not is_key:
                continue
            if is_key or (not dated or t["name"] == main) and df[c].nunique() <= draft.MAX_DIM_VALUES:
                rights.append((t["name"], c, is_key, set(df[c].dropna().astype(str).unique())))
    out = []
    for t in tables.values():
        df = frames[t["name"]]
        is_lookup = not t["date_columns"] and bool(t["keys"])
        for c in df.columns:
            if c in t["date_columns"] or is_lookup:
                continue
            if c in t["number_columns"] and not draft.is_identifier(df[c]) and df[c].nunique() > draft.MAX_DIM_VALUES:
                continue          # an amount, not a pointer
            if c in t["row_keys"] and not t["date_columns"]:
                continue
            vc = df[c].dropna().astype(str).value_counts()
            if vc.empty:
                continue
            best = None
            for rt, rc, rkey, vals in rights:
                if rt == t["name"]:
                    continue
                cov = float(vc[vc.index.isin(vals)].sum() / vc.sum())
                if cov < _param("intake_link_ask_min"):
                    continue
                order = _child_not_before_parent(frames, tables, t["name"], c, rt, rc) if rkey else None
                spread = _range_use(frames, t["name"], c, rt, rc) if rkey else None
                ok = (order is None or order >= _param("intake_link_order_min")) and (spread is None or spread >= _param("intake_link_range_min"))
                cand = {"left_table": t["name"], "left_column": c, "right_table": rt, "right_column": rc,
                        "right_is_key": rkey, "coverage": cov, "matched_rows": int(vc[vc.index.isin(vals)].sum()),
                        "rows": int(vc.sum()),
                        "suggested": "yes" if (cov >= _param("intake_link_suggest_min") and ok) else "no"}
                if order is not None:
                    cand["child_not_before_parent"] = order
                if spread is not None:
                    cand["id_range_used"] = spread
                rank = (ok, cov, rkey and t["name"] == main, rt == main)
                if best is None or rank > best[0]:
                    best = (rank, cand)
            if best:
                out.append(best[1])
    return out


def _chain(links, main, use=lambda lk: lk["suggested"] == "yes"):
    """The links that bring other tables' columns onto the main table, in the order they are applied: first the tables the
    main table points at by key, then the tables those point at (order_items -> orders -> sessions). A table is joined once."""
    have, hops, grew = {main}, [], True
    while grew:
        grew = False
        for lk in links:
            if lk["left_table"] in have and lk["right_table"] not in have and lk["right_is_key"] and use(lk):
                hops.append(lk)
                have.add(lk["right_table"])
                grew = True
    return hops


def _joined(main_df, links, frames, main, use=lambda lk: lk["suggested"] == "yes"):
    """The main table with the attributes of every lookup it reaches by key, directly or through another lookup.

    A column whose name the table already has is not brought in, and its name is kept in `skipped_same_name`: a
    parent's own amount repeated on every row of its detail would be added up once per row."""
    df, joins = main_df.copy(), []
    for lk in _chain(links, main, use):
        if lk["left_column"] not in df.columns:
            continue          # the column it points from was itself left out for a name clash
        other = frames[lk["right_table"]]
        rest = [c for c in other.columns if c != lk["right_column"]]
        cols = [c for c in rest if c not in df.columns]
        look = other[[lk["right_column"], *cols]].rename(columns={lk["right_column"]: lk["left_column"]})
        look[lk["left_column"]] = look[lk["left_column"]].astype(df[lk["left_column"]].dtype)
        df = df.merge(look, on=lk["left_column"], how="left")
        join = {"source": lk["right_table"], "on": {lk["left_column"]: lk["right_column"]}, "columns": cols}
        if len(cols) < len(rest):
            join["skipped_same_name"] = [c for c in rest if c not in cols]
        joins.append(join)
    return df, joins


def _grain(tables, frames, links):
    """Detail tables: a table with more rows than the table it points at, whose numbers add up (per key) to the parent's
    numbers. Found from the values only, for each pair of a child column and a parent column:
    {child, parent, child_link, parent_link, child_rows, parent_rows, sums: [{child_column, parent_column,
    parent_rows_matching, child_total, parent_total}]}. A pair counts when the sum agrees on at least
    `intake_grain_match_min` of the parent's rows that have a value."""
    need, tol = _param("intake_grain_match_min"), _param("intake_grain_tolerance")
    out = []
    for lk in links:
        c, p = lk["left_table"], lk["right_table"]
        ct, pt = tables[c], tables[p]
        if not (lk["right_is_key"] and lk["suggested"] == "yes" and ct["rows"] > pt["rows"] and ct["date_columns"] and pt["date_columns"]
                and ct["measure_columns"] and pt["measure_columns"]):
            continue
        cf, pf = frames[c], frames[p]
        parent_key = pf[lk["right_column"]].astype(str)
        child_key = cf[lk["left_column"]].astype(str)
        sums = []
        for cc in ct["measure_columns"]:
            per = cf[cc].groupby(child_key).sum(min_count=1).reindex(parent_key.values)
            for pc in pt["measure_columns"]:
                have = pf[pc].notna().values
                if not have.any():
                    continue
                agree = np.isclose(per.values[have], pf[pc].values[have], rtol=tol, atol=tol)
                share = float(agree.mean())
                if share >= need:
                    sums.append({"child_column": cc, "parent_column": pc, "parent_rows_matching": share,
                                 "child_total": float(cf[cc].sum()), "parent_total": float(pf[pc].sum())})
        if sums:
            out.append({"child": c, "parent": p, "child_link": lk["left_column"], "parent_link": lk["right_column"],
                        "child_rows": ct["rows"], "parent_rows": pt["rows"], "sums": sums})
    return out


def _climb(main, grain):
    """The table to analyse: the main table, or its parent when its rows are the parent's detail, and so on upwards."""
    seen = {main}
    while True:
        up = next((g for g in grain if g["child"] == main and g["parent"] not in seen), None)
        if up is None:
            return main
        main = up["parent"]
        seen.add(main)


def _one_row(t, grain, lang):
    """What one row of the table is, said from the columns that never repeat, and for a detail table how often the
    column that points at its parent repeats."""
    keys = t["row_keys"] or t["keys"]
    zh = lang == "zh"
    if keys:
        said = ("每行一个 " if zh else "one row per ") + (" / ".join(keys[:3]))
    else:
        said = "没有一列能唯一标识一行" if zh else "no column identifies one row"
    for g in grain:
        if g["child"] == t["name"]:
            per = g["child_rows"] / max(g["parent_rows"], 1)
            said += (f"；{g['child_link']} 会重复，平均每个 {per:.2f} 行" if zh else
                     f"; {g['child_link']} repeats, {per:.2f} rows for each")
    return said


def _candidates(tables, grain, main, lang):
    """The tables that can be the one to analyse, with what the user needs to choose: rows, what one row is, and the
    totals that were found to agree."""
    names = list(dict.fromkeys([main, *[x for g in grain for x in (g["parent"], g["child"])]]))
    out = []
    for n in names:
        sums = {}
        for g in grain:
            for s in g["sums"]:
                if g["child"] == n:
                    sums[s["child_column"]] = s["child_total"]
                if g["parent"] == n:
                    sums[s["parent_column"]] = s["parent_total"]
        out.append({"table": n, "rows": tables[n]["rows"], "one_row": _one_row(tables[n], grain, lang), "sums": sums})
    return out


def _main_evidence(tables, grain, main, lang):
    zh = lang == "zh"
    t = tables[main]
    text = (f"「{main}」{t['rows']:,} 行（{_one_row(t, grain, lang)}）。" if zh else
            f"\"{main}\" has {t['rows']:,} rows ({_one_row(t, grain, lang)}). ")
    for g in grain:
        s = g["sums"][0]
        c, p = g["child"], g["parent"]
        if zh:
            text += (f"「{c}」{g['child_rows']:,} 行，按 {g['child_link']} 把「{s['child_column']}」加起来，"
                     f"在「{p}」的 {s['parent_rows_matching']:.1%} 的行上等于「{s['parent_column']}」，"
                     f"总数也相同（{s['child_total']:,.2f} 与 {s['parent_total']:,.2f}）。所以「{c}」是「{p}」的明细，一行一行加就会重复算；"
                     f"建议以「{p}」为主表。要按订单里面的东西（商品、每件价格）切，才选「{c}」。")
        else:
            text += (f"\"{c}\" has {g['child_rows']:,} rows; adding up \"{s['child_column']}\" per {g['child_link']} gives "
                     f"\"{s['parent_column']}\" of \"{p}\" on {s['parent_rows_matching']:.1%} of its rows, and the totals are equal "
                     f"({s['child_total']:,.2f} and {s['parent_total']:,.2f}). So \"{c}\" is the detail of \"{p}\": its rows add up to "
                     f"the parent's. \"{p}\" is suggested as the main table. Choose \"{c}\" only to cut by what is inside an order.")
    return text.strip()


def _no_time_axis(tables, lang) -> str:
    """Plain words for data that cannot answer 'why did this number change': no dates, or dates with nothing to add up."""
    dated = [n for n, t in tables.items() if t["date_columns"] or t["composite_dates"]]
    if lang == "zh":
        why = ("这些表里没有日期列" if not dated else f"有日期的表（{'、'.join(dated)}）里既没有可以加总的数（金额、数量），也没有能数个数的编号列")
        return (f"这份数据回答不了「这个数为什么变了」：{why}，没法把这一期和另一期放在一起比。"
                "如果你有按天、按周或按月的记录，请把它们一起给我。")
    why = ("none of the tables has a date column" if not dated else
           f"the tables with dates ({', '.join(dated)}) have no amount to add up and no identifier column to count")
    return (f"This data cannot answer \"why did this number change\": {why}, so there is no period to set against another. "
            "If you have records by day, week or month, give them to me as well.")


def _rn(col, lang):
    """Readable name of a column, for question text (the ids keep the raw names)."""
    return draft.readable(col)[lang]


def _q(qid, zh, en, options, lang, **extra):
    return {"id": qid, "ask": zh if lang == "zh" else en, "options": options, **extra}


def _measure_question(main_qs, prof, joined, exclude, lang):
    """One multi-select, "which of these numbers do you want to analyse?", in place of one role question per number column.
    Offered: the columns that look like amounts or counts (draft.measure_columns). The other number columns (identifiers,
    flags) are listed in `not_analysed` and left out of the model. What each selected column is (amount, cost, ...) is a
    follow-up that `confirm` asks for the selected columns whose role the other answers do not already give."""
    zh = lang == "zh"
    numbers = [p["column"] for p in prof if p["shape"] == "number" and p["column"] not in exclude]
    offered = draft.measure_columns(joined, numbers)
    rest = [c for c in numbers if c not in offered]
    by = {p["column"]: p for p in prof}
    at = next((k for k, q in enumerate(main_qs) if q["id"].startswith("role:")), len(main_qs))
    out = [q for q in main_qs if not q["id"].startswith("role:")]
    for q in out:
        if q["id"] == "north_star":
            q["options"] = list(offered)
    if not offered:
        return [q for q in out if q["id"] != "north_star"]
    empty = {c: by[c]["nulls"] / max(by[c]["nulls"] + by[c]["filled"], 1) for c in offered}

    def label(c):
        ex = ", ".join(by[c]["examples"][:3])
        if zh:
            note = f"（有 {empty[c]:.0%} 的格子是空的：空的不当 0 加，但这些单还在订单数里）" if empty[c] else ""
            return f"{by[c]['name']['zh']}（例：{ex}）{note}"
        note = (f" ({empty[c]:.0%} of the cells are empty: they are not added as 0, yet those orders still count in the order total)"
                if empty[c] else "")
        return f"{by[c]['name']['en']} (e.g. {ex}){note}"

    opts = [{"value": c, "label": label(c)} for c in offered]
    mq = _q("measure_columns", "这些数里，哪些是你要分析的（金额、数量、成本这类，能加起来的）？没勾的当作不分析。",
            "Which of these numbers do you want to analyse (amounts, counts, costs: things that add up)? The rest are not analysed.",
            opts, lang, multi=True, not_analysed=rest, empty_share={c: v for c, v in empty.items() if v})
    out.insert(min(at, len(out)), mq)
    return out


def _link_id(lk):
    return f"link:{lk['left_table']}.{lk['left_column']}>{lk['right_table']}.{lk['right_column']}"


def _why_not(lk, zh):
    """One phrase saying why a link is not suggested, from the numbers that decided it."""
    name = f"{lk['left_table']}.{lk['left_column']} → {lk['right_table']}.{lk['right_column']}"
    if lk.get("child_not_before_parent") is not None and lk["child_not_before_parent"] < _param("intake_link_order_min"):
        why = (f"{1 - lk['child_not_before_parent']:.0%} 的行比它指向的那行还早发生" if zh else
               f"{1 - lk['child_not_before_parent']:.0%} of the rows happen before the row they would point to")
    elif lk.get("id_range_used") is not None and lk["id_range_used"] < _param("intake_link_range_min"):
        why = (f"编号只用到对方编号范围的 {lk['id_range_used']:.1%}" if zh else
               f"its ids use only {lk['id_range_used']:.1%} of the other side's id range")
    else:
        why = (f"只有 {lk['coverage']:.1%} 的行对得上" if zh else f"only {lk['coverage']:.1%} of the rows match")
    return f"{name}（{why}）" if zh else f"{name} ({why})"


def _derived_questions(main_qs, t, df, lang):
    """A rate is never the number to analyse: ask which decimal column is a unit price, and whether a whole-number column is
    the sum of two others. Only when the table has both kinds of column. What the unit price multiplies is asked by
    `confirm` once a unit price is picked (unit_price_times)."""
    zh = lang == "zh"
    decimals = [c for c in t["measure_columns"] if pd.api.types.is_float_dtype(df[c])]
    wholes = [c for c in t["measure_columns"] if pd.api.types.is_integer_dtype(df[c])]
    if not decimals or not wholes:
        return main_qs
    ex = lambda c: ", ".join(draft.profile(df[[c]])[0]["examples"][:3])   # noqa: E731
    new = [
        _q("unit_price", "有没有哪一列是单价（每一晚、每一件的价格），不能直接加起来、要乘上数量才是金额？" + "；".join(f"「{c}」例如 {ex(c)}" for c in decimals),
           "Is any column a unit price (a price for one night, one item) that cannot be added up and must be multiplied by a quantity to give an amount? "
           + "; ".join(f"\"{c}\" e.g. {ex(c)}" for c in decimals), [*decimals, "none"], lang, suggested="none"),
        _q("sum_columns", "有没有一个数量其实是两列相加（比如周末晚数 + 工作日晚数 = 总晚数）？选两列，没有就不选。",
           "Is a quantity the sum of two columns (weekend nights + week nights = nights)? Pick two, or none.", wholes, lang),
    ]
    new[1]["multi"] = True
    i = next((k for k, q in enumerate(main_qs) if q["id"] == "measure_columns"), len(main_qs))
    return [*main_qs[:i], *new, *main_qs[i:]]


# ---------------------------------------------------------------- derived dimensions

# Band edges for a per-unit value: the quartiles of the whole main table at intake, else its tertiles when the quartiles
# tie. Written into project.yaml as literal numbers, never recomputed when the data is loaded again.
DERIVED_DIM_QUANTILES = ((0.25, 0.5, 0.75), (1 / 3, 2 / 3))


def _nice(x: float):
    """Three significant digits, so a band edge reads as a number a person would write (12.5, not 12.4873)."""
    x = float(x)
    if not np.isfinite(x) or x == 0:
        return 0.0 if x == 0 else x
    digits = 2 - int(np.floor(np.log10(abs(x))))
    v = round(x, digits)
    return int(v) if digits <= 0 or float(v).is_integer() else float(v)


def _num_text(v) -> str:
    return f"{v:,.10g}"


def _band_labels(edges: list) -> list:
    """'1) < a', '2) a - b', ..., 'k) >= z': the number in front keeps the bands in order wherever they are sorted as text."""
    out = [f"1) < {_num_text(edges[0])}"]
    out += [f"{i}) {_num_text(a)} - {_num_text(b)}" for i, (a, b) in enumerate(zip(edges, edges[1:]), 2)]
    out.append(f"{len(edges) + 1}) >= {_num_text(edges[-1])}")
    return out


def _band_edges(r: pd.Series):
    """(quantiles, edges, labels, rows per band) for 3 to 5 bands that each hold rows, or None."""
    from .sources import _bands
    for qs in DERIVED_DIM_QUANTILES:
        raw = [float(r.quantile(q)) for q in qs]
        for edges in ([_nice(x) for x in raw], [round(x, 6) for x in raw]):
            if any(b <= a for a, b in zip(edges, edges[1:])):
                continue
            labels = _band_labels(edges)
            counts = _bands(r, edges, labels).value_counts()
            per = {lb: int(counts.get(lb, 0)) for lb in labels}
            if 3 <= len(labels) <= 5 and all(per.values()):
                return list(qs), edges, labels, per
    return None


def _quantity_like(df, c) -> bool:
    """Shape only: whole numbers, every value at least 1, a few distinct values (the people or items on one row)."""
    s = df[c]
    if not pd.api.types.is_integer_dtype(s) or pd.api.types.is_bool_dtype(s) or draft.is_identifier(s):
        return False
    v = s.dropna()
    return len(v) > 0 and v.min() >= 1 and 2 <= v.nunique() <= draft.MAX_DIM_VALUES


def _amount_like(df, c) -> bool:
    """Shape only: decimals, never below zero, too many distinct values to be a group (a measured amount)."""
    s = df[c]
    if not pd.api.types.is_float_dtype(s):
        return False
    v = s.dropna()
    return len(v) > 0 and v.min() >= 0 and v.nunique() > draft.MAX_DIM_VALUES


def _small_int_edges(v: pd.Series):
    """For a few whole numbers (rows per order: 1, 2, 3, 4 ...) whose quantiles tie: one band per value from the second up,
    the last band open ('>= 5'). 3 to 5 bands, each holding values, or None."""
    from .sources import _bands
    uniq = sorted(v.dropna().unique())
    if len(uniq) < 3:
        return None
    edges = [_nice(x) for x in uniq[1:5]]
    if any(b <= a for a, b in zip(edges, edges[1:])):
        return None
    labels = _band_labels(edges)
    counts = _bands(v, edges, labels).value_counts()
    per = {lb: int(counts.get(lb, 0)) for lb in labels}
    if not all(per.values()):
        return None
    return "distinct_values", edges, labels, per


def _quantile_text(qs) -> str:
    return "/".join(f"{x:.2f}" for x in qs) if isinstance(qs, list) else qs


def _same_row_proposal(t, df):
    """A per-unit value of each row, banded: an amount-like column divided by a quantity-like column of the main table,
    chosen by shape alone (never by a column's name). Of several pairs, the one whose two columns rise together most;
    none when no pair rises together. Returns the proposal, or None."""
    skip = set(t.get("id_columns") or []) | set(t.get("row_keys") or [])
    nums = [c for c in t["number_columns"] if c in df.columns and c not in skip]
    qty = [c for c in nums if _quantity_like(df, c)]
    amt = [c for c in nums if c not in qty and _amount_like(df, c)]
    best = None
    for a in amt:
        for q in qty:
            pair = df[[a, q]].dropna().astype(float)
            if len(pair) < 3 or pair[a].std() == 0 or pair[q].std() == 0:
                continue
            corr = float(pair[a].corr(pair[q]))
            if np.isfinite(corr) and corr > 0 and (best is None or corr > best[0]):
                best = (corr, a, q)
    if best is None:
        return None
    corr, a, q = best
    return _same_row_build(df, a, q, corr)


def _same_row_build(df, a, q, corr):
    """The same-row proposal for amount column a over quantity column q (see _same_row_proposal)."""
    ratio = f"{a}_per_{q}"
    while ratio in df.columns or f"{ratio}_band" in df.columns:
        ratio += "_2"
    band = f"{ratio}_band"
    num, den = df[a].astype(float), df[q].astype(float)
    ok = den.notna() & (den > 0) & num.notna()
    r = (num / den.where(ok))[ok]
    if r.nunique() < 3:
        return None
    found = _band_edges(r)
    if found is None:
        return None
    qs, edges, labels, per = found
    qtext = _quantile_text(qs)
    p = {"kind": "same_row_ratio", "dimension": band, "ratio_column": ratio, "numerator": a, "denominator": q,
         "amount_column": a, "rebuild": {"shape": "same_row", "quantity": q}, "source_columns": [a, q], "score": corr, "quantiles": qs, "edges": edges,
         "labels": labels, "rows": int(ok.sum()), "rows_per_band": per,
         "blank_when": "the denominator is blank, zero or below, or the numerator is blank",
         "edges_from": {"zh": f"主表全部 {int(ok.sum()):,} 行的「{a}÷{q}」在 E0 时按分位点 {qtext} 算出，写成固定数字，之后不再重算",
                        "en": f"the {qtext} quantiles of {a} / {q} over all {int(ok.sum()):,} rows of the main table, computed once at "
                              "intake (E0) and written as fixed numbers"}}
    p["specs"] = [{"name": ratio, "op": "div", "columns": [a, q]}, _bands_spec(p)]
    return p


# A column is read as an order key (one order, many rows) when at least this share of its values has two rows or more.
ORDER_KEY_MIN_MULTI_SHARE = 0.1
# ...and when the rows of its typical value (the median over values with 2+ rows) lie within this share of the table's
# whole date range. An order's rows may fall on several days (a trip split by day, a stay); a customer's rows spread over
# most of the range. With several date columns the tightest one counts (rows of one booking share the booking date).
# When shape already shows the main table is one row per order (a unique non-amount id, and no repeating column looks
# like one-order-many-rows on filled-enough dates), a sparse date must not count: it can make a customer's few filled
# rows look close together and falsely pass. Those sparse guards do not apply when shape does not establish that.
ORDER_KEY_MAX_SPAN_SHARE = 0.1
# Under that one-row-per-order shape only: a date column is usable for the span check when at least this share of its
# values are present. Below this, the column is too sparse to judge whether a key's rows fall close in time.
ORDER_KEY_DATE_MIN_NON_NULL = 0.9

# Field-name clues (general words only, English and Chinese): used with shape when ranking order-key candidates.
# Never a statement that the column means that; never an exam-specific table or column name.
_ORDER_NAME_TOKENS = ("order", "orders", "transaction", "subscription", "订单", "交易", "订阅")
_CUSTOMER_NAME_TOKENS = ("customer", "client", "user", "member", "客户", "用户", "会员", "客人")


def _field_name_clues(column) -> tuple[bool, bool]:
    """(looks_like_order, looks_like_customer) from general words in the field name. English matches a token after
    splitting on _ - space; Chinese matches as a substring. Shape still decides whether a column can be an order key."""
    s = str(column)
    tokens = {t.lower() for t in re.split(r"[_\-\s]+", s) if t}
    blob = s.lower()
    order = any(t in tokens or t in blob for t in _ORDER_NAME_TOKENS)
    customer = any(t in tokens or t in blob for t in _CUSTOMER_NAME_TOKENS)
    return order, customer


def _date_frames(t, df):
    """The main table's dates as real dates: each date column, and each composite date built from its parts."""
    out = []
    for c in t.get("date_columns") or []:
        if c in df.columns:
            out.append(pd.to_datetime(df[c], errors="coerce"))
    for cd in t.get("composite_dates") or []:
        if all(c in df.columns for c in cd["columns"]):
            out.append(derive_dates(df, cd))
    return [s.dt.tz_convert(None) if getattr(s.dt, "tz", None) is not None else s for s in out]


def _key_span_share(key: pd.Series, dates: list, multi_index, *, guard_sparse: bool = False) -> float:
    """Median, over the values with 2+ rows, of (last date - first date) of a value's rows, as a share of the whole date
    range; the smallest over the date columns.

    When `guard_sparse` is true (main table already one row per order by shape), only date columns filled enough to
    judge count (see ORDER_KEY_DATE_MIN_NON_NULL), and a key value needs at least two non-null dates in that column to
    enter the median: a single filled date always looks like span zero and must not let a sparse secondary date make a
    customer look like an order. When no date column is usable under that guard, returns +inf so the candidate fails.
    When `guard_sparse` is false, every date column participates and a single non-null date may enter the median
    (baseline e84108b5)."""
    best = float("inf")
    for d in dates:
        if guard_sparse and float(d.notna().mean()) < ORDER_KEY_DATE_MIN_NON_NULL:
            continue
        whole = (d.max() - d.min()).days if d.notna().any() else 0
        g = d.groupby(key)
        if guard_sparse:
            # Non-null count per key: one filled date is not evidence the rows lie close in time.
            cnt = g.count()
            usable = multi_index.intersection(cnt.index[cnt >= 2])
            if not len(usable):
                continue
            span = (g.max() - g.min()).dt.days.loc[usable].dropna()
        else:
            span = (g.max() - g.min()).dt.days.loc[multi_index].dropna()
        if not len(span):
            continue
        share = float(span.median()) / whole if whole > 0 else 0.0
        best = min(best, share)
    return best


def _unique_non_amount_ids(df, date_cols) -> list:
    """Columns that are unique, non-null, id-like, and not an amount — shape only, never by field name."""
    out = []
    for c in df.columns:
        s = df[c]
        if c in date_cols or not _id_like(s) or s.isna().any() or not s.is_unique:
            continue
        if _amount_like(df, c):
            continue
        out.append(c)
    return out


def _repeating_looks_like_order_on_dates(df, dates, date_cols) -> bool:
    """True when some repeating column passes the order-key shape checks on these dates (baseline span, no sparse guard).

    Used to tell a unique order-number column (one row per order) from a unique row number sitting beside a real
    repeating order id. Field names are not consulted."""
    if not dates:
        return False
    for c in df.columns:
        s = df[c]
        if c in date_cols or pd.api.types.is_float_dtype(s) or pd.api.types.is_bool_dtype(s) or s.isna().any():
            continue
        if pd.api.types.is_datetime64_any_dtype(s):
            continue
        sizes = s.value_counts()
        n = len(sizes)
        if n <= draft.MAX_DIM_VALUES or n == len(s):
            continue
        if float((sizes >= 2).mean()) < ORDER_KEY_MIN_MULTI_SHARE:
            continue
        span = _key_span_share(s, dates, sizes.index[sizes >= 2], guard_sparse=False)
        if span > ORDER_KEY_MAX_SPAN_SHARE:
            continue
        if _paired_one_to_one(df, c, date_cols) is not None:
            continue
        return True
    return False


def _one_row_per_order_by_shape(df, dates, date_cols) -> bool:
    """True when shape already shows one row per order: a unique non-amount id exists, and on filled-enough dates no
    repeating column looks like one-order-many-rows.

    Do not treat any unique column alone as a unique order-number column. If every date is sparse, shape cannot tell a
    unique order number from a unique row number — return False so the span check stays at baseline."""
    if not _unique_non_amount_ids(df, date_cols):
        return False
    filled = [d for d in dates if float(d.notna().mean()) >= ORDER_KEY_DATE_MIN_NON_NULL]
    if not filled:
        return False
    return not _repeating_looks_like_order_on_dates(df, filled, date_cols)


def _paired_one_to_one(df, c, skip=()):
    """Another column that pairs one to one with column c (the same number of distinct values, and each value of one
    with exactly one value of the other, both ways): then c is a second name of that column's entity (a customer number
    next to a customer id), not an order of its own. Decimals, dates and yes/no columns are not ids. Else None."""
    n = df[c].nunique(dropna=True)
    for d in df.columns:
        s = df[d]
        if d == c or d in skip or pd.api.types.is_float_dtype(s) or pd.api.types.is_bool_dtype(s) \
                or pd.api.types.is_datetime64_any_dtype(s):
            continue
        if s.nunique(dropna=True) != n:
            continue
        pairs = df[[c, d]].dropna().drop_duplicates()
        if len(pairs) == n and pairs[c].nunique() == n and pairs[d].nunique() == n:
            return d
    return None


# A key of the main table "is found" in another table, or a detail key "finds" its order, when at least this share of
# its rows' values is among the other column's values.
DETAIL_KEY_MIN_COVERAGE = 0.95
# ...and a detail table counts only when at least this share of the orders have rows in it.
DETAIL_MIN_ORDERS_WITH_ROWS = 0.5


def _id_like(s) -> bool:
    return not (pd.api.types.is_float_dtype(s) or pd.api.types.is_bool_dtype(s) or pd.api.types.is_datetime64_any_dtype(s))


def _found_among(values: pd.Series, others: pd.Series) -> float:
    v = values.dropna().astype(str)
    return float(v.isin(set(others.dropna().astype(str))).mean()) if len(v) else 0.0


def _unique_elsewhere(df, others) -> set:
    """Columns of the main table whose values are the unique key of another table (one row per value there)."""
    out = set()
    for _name, (_t, o) in (others or {}).items():
        keys = [oc for oc in o.columns if _id_like(o[oc]) and o[oc].notna().all() and o[oc].is_unique
                and len(o) > draft.MAX_DIM_VALUES]
        for c in df.columns:
            if c in out or not _id_like(df[c]):
                continue
            if any(_found_among(df[c], o[oc]) >= DETAIL_KEY_MIN_COVERAGE for oc in keys):
                out.add(c)
    return out


def _order_key(t, df, others=None):
    """(key, orders, share of orders with 2+ rows) when the main table has many rows per order, by shape first: a column
    with no blank, more distinct values than a dimension can have, repeated (not unique), a share of its values on two
    rows or more, never a date or a decimal, and whose typical value's rows lie close together in time (an order's rows
    within a few days of each other, a customer's spread over the whole range; see ORDER_KEY_MAX_SPAN_SHARE). When shape
    already shows one row per order (unique non-amount id, and repeating columns are not one-order-many-rows on
    filled-enough dates), only date columns filled enough to judge count for that span (see ORDER_KEY_DATE_MIN_NON_NULL)
    and each key needs two non-null dates: a sparse date must not make a customer look like an order. Otherwise the span
    check stays at baseline (every date column, single non-null dates allowed). Of several, field-name clues prefer a
    general order word over a general customer word (English and Chinese), then the tightest in time, then the one with
    the fewest rows per value (the most distinct values). Else None.

    It must be one id per order: a column that pairs one to one with another id column is that column's entity (a
    customer), not an order, and is passed over. Of several, a column that is the unique key of another table (the
    orders table) and repeats here comes first. A name that looks like an order does not pass a column that fails the
    shape checks. Field names are never enough alone to treat a column as a confirmed order number."""
    dates = _date_frames(t, df)
    date_cols = set(t.get("date_columns") or []) | {c for cd in t.get("composite_dates") or [] for c in cd["columns"]}
    if not dates:
        return None
    guard_sparse = _one_row_per_order_by_shape(df, dates, date_cols)
    best, linked = None, None
    for c in df.columns:
        s = df[c]
        if c in date_cols or pd.api.types.is_float_dtype(s) or pd.api.types.is_bool_dtype(s) or s.isna().any():
            continue
        if pd.api.types.is_datetime64_any_dtype(s):
            continue
        sizes = s.value_counts()
        n = len(sizes)
        if n <= draft.MAX_DIM_VALUES or n == len(s):
            continue
        multi = float((sizes >= 2).mean())
        if multi < ORDER_KEY_MIN_MULTI_SHARE:
            continue
        span = _key_span_share(s, dates, sizes.index[sizes >= 2], guard_sparse=guard_sparse)
        if span > ORDER_KEY_MAX_SPAN_SHARE:
            continue
        if _paired_one_to_one(df, c, date_cols) is not None:
            continue
        if linked is None:
            linked = _unique_elsewhere(df, others)
        order_name, customer_name = _field_name_clues(c)
        # lower is better: linked keys first; demote customer-named; prefer order-named; then span; then most distinct
        rank = (c not in linked, customer_name, not order_name, span, -n)
        if best is None or rank < best[3]:
            best = (c, n, multi, rank)
    return best[:3] if best else None


def _free(name, taken):
    while name in taken:
        name += "_2"
    taken.add(name)
    return name


def _amount_guess_rank(v: pd.Series) -> float:
    """At E0 the main measure is not chosen yet. Of several amount columns, the one shown first is the one with the
    largest total (what an order brings in is usually more than any one cost of it), not the one
    that rises most with the rows (a cost per person does). confirm then bands the main measure's column."""
    return float(pd.to_numeric(v, errors="coerce").abs().sum())


def _per_key_proposals(t, df, others=None, amount=None, key=None):
    """Shape A, one order on many rows: per order key, the rows of the order (a quantity: people, items) and the order's
    amount. The amount is taken once when it is the same on every row of every multi-row order (the whole-order amount
    repeated), else added up over the rows. Proposed: the order's amount per row, banded, and the rows per order, banded.
    Edges come from one value per order, and every row of an order carries its order's band. With `amount` given (the
    main measure's column, or the one named in the answer), only that column is banded, whether or not it rises with
    the rows. With `key` given (the order id the person confirmed), that column is used instead of detecting one."""
    if key is None:
        found = _order_key(t, df, others)
        if found is None:
            return []
        key, n_orders, multi = found
    else:
        if key not in df.columns or df[key].isna().any():
            return []
        sizes = df[key].value_counts()
        n_orders, multi = int(len(sizes)), float((sizes >= 2).mean())
        if n_orders <= draft.MAX_DIM_VALUES or n_orders == len(df):
            return []
    skip = set(t.get("id_columns") or []) | set(t.get("row_keys") or []) | {key}
    amts = [c for c in t["number_columns"] if c in df.columns and c not in skip and _amount_like(df, c)]
    if amount is not None:
        amts = [amount] if amount in df.columns and amount != key and _amount_like(df, amount) else []
    g = df.groupby(key)
    rows = g.size().astype(float)
    multi_keys = rows.index[rows >= 2]
    best, amount_given = None, amount is not None
    for a in amts:
        once = bool((g[a].nunique(dropna=True).loc[multi_keys] <= 1).all()) if len(multi_keys) else True
        per_order = g[a].first() if once else g[a].sum(min_count=1)
        pair = pd.DataFrame({"a": per_order, "n": rows}).dropna()
        if len(pair) < 3 or pair["a"].std() == 0 or pair["n"].std() == 0:
            continue
        corr = float(pair["a"].corr(pair["n"]))
        if amount_given and np.isfinite(corr):
            best = (corr, a, once, per_order)
        elif best is None or _amount_guess_rank(pair["a"]) > _amount_guess_rank(best[3]):
            best = (corr if np.isfinite(corr) else 0.0, a, once, per_order)
    from .sources import _bands
    taken = set(df.columns)
    rows_col = _free(f"rows_per_{key}", taken)
    count_spec = {"name": rows_col, "op": "by_key", "agg": "count", "columns": [key]}
    base = {"key": key, "key_status": "proposed", "orders": int(n_orders), "multi_row_order_share": round(multi, 4),
            "rows_per_key_column": rows_col, "blank_when": "the key is blank",
            "rebuild": {"shape": "per_key", "key": key}}
    out = []
    if best is not None:
        corr, a, once, per_order = best
        amt_col = _free(f"{a}_by_{key}", taken)
        ratio = _free(f"{amt_col}_per_row", taken)
        band = _free(f"{ratio}_band", taken)
        r = (per_order / rows)[per_order.notna()]
        found_r = _band_edges(r) if r.nunique() >= 3 else None
        if found_r is not None:
            qs, edges, labels, per = found_r
            rows_per = rows[r.index].groupby(_bands(r, edges, labels)).sum()
            reading = "once" if once else "sum"
            why = ({"zh": f"每个多行的「{key}」里「{a}」都相同（整单金额重复写在每一行），只取一次",
                    "en": f"{a} is the same on every row of every multi-row {key} (the whole-order amount repeated): taken once"} if once else
                   {"zh": f"同一个「{key}」的各行「{a}」不全相同（每行各自的金额），按行加总",
                    "en": f"{a} differs between rows of the same {key} (an amount per row): added up"})
            qtext = _quantile_text(qs)
            p = {**base, "kind": "per_key_ratio", "dimension": band, "ratio_column": ratio, "numerator": amt_col,
                 "denominator": rows_col, "amount_column": a, "amount_reading": reading, "amount_reading_why": why,
                 "source_columns": [key, a], "score": corr, "quantiles": qs, "edges": edges, "labels": labels,
                 "orders_per_band": per, "rows_per_band": {lb: int(rows_per.get(lb, 0)) for lb in labels},
                 "rows": int(rows[r.index].sum()),
                 "edges_from": {"zh": f"全部 {len(r):,} 单（每单一个值，不按行）的「每单{a}÷每单行数」在 E0 时按分位点 {qtext} 算出，写成固定数字，之后不再重算",
                                "en": f"the {qtext} quantiles of {a} per {key} / rows per {key} over all {len(r):,} orders (one value per "
                                      "order, not per row), computed once at intake (E0) and written as fixed numbers"}}
            p["specs"] = [count_spec, {"name": amt_col, "op": "by_key", "agg": "first" if once else "sum", "columns": [key, a]},
                          {"name": ratio, "op": "div", "columns": [amt_col, rows_col]}, _bands_spec(p)]
            out.append(p)
    found_n = _band_edges(rows) or _small_int_edges(rows)
    if found_n is not None:
        qs, edges, labels, per = found_n
        rows_per = rows.groupby(_bands(rows, edges, labels)).sum()
        qtext = _quantile_text(qs)
        p = {**base, "kind": "per_key_rows", "dimension": _free(f"{rows_col}_band", taken), "ratio_column": rows_col,
             "numerator": rows_col, "denominator": None, "source_columns": [key],
             "score": (best[0] if best is not None else 0.0) - 1e-9, "quantiles": qs, "edges": edges, "labels": labels,
             "orders_per_band": per, "rows_per_band": {lb: int(rows_per.get(lb, 0)) for lb in labels}, "rows": int(rows.sum()),
             "edges_from": {"zh": f"全部 {len(rows):,} 单（每单一个值）的「每单行数」在 E0 时按{'分位点 ' + qtext if isinstance(qs, list) else '不同取值'}分档，写成固定数字",
                            "en": f"rows per {key} over all {len(rows):,} orders (one value per order), banded at intake (E0) by "
                                  f"{'the ' + qtext + ' quantiles' if isinstance(qs, list) else 'its distinct values'}, written as fixed numbers"}}
        p["specs"] = [count_spec, _bands_spec(p)]
        out.append(p)
    return out


def _detail_table(t, df, others):
    """Shape B: the main table has one row per order (a key with no blank and no repeat), and another table's column
    repeats that key (its detail: people of a booking, lines of an order). Found by shape first: the detail column has
    more distinct values than a dimension can have, a share of them on two rows or more, nearly all its rows find their
    order, at least half the orders have rows there, and it does not pair one to one with another id column of the
    detail table (then it is that entity's key, not an order's). Of several, the best coverage, then the most orders with
    rows; field-name clues then prefer a general order word over a general customer word on the main key (English and
    Chinese). Returns {key, detail_table, detail_key, ...} or None."""
    if not others:
        return None
    date_cols = set(t.get("date_columns") or []) | {c for cd in t.get("composite_dates") or [] for c in cd["columns"]}
    keys = [c for c in df.columns if c not in date_cols and _id_like(df[c]) and df[c].notna().all() and df[c].is_unique
            and len(df) > draft.MAX_DIM_VALUES]
    best = None
    for name, (dt_, d) in others.items():
        d_dates = set(dt_.get("date_columns") or []) if dt_ else set()
        for dk in d.columns:
            s = d[dk]
            if dk in d_dates or not _id_like(s):
                continue
            sizes = s.dropna().value_counts()
            n = len(sizes)
            if n <= draft.MAX_DIM_VALUES or n == int(s.notna().sum()) or float((sizes >= 2).mean()) < ORDER_KEY_MIN_MULTI_SHARE:
                continue
            for mk in keys:
                cov = _found_among(s, df[mk])
                if cov < DETAIL_KEY_MIN_COVERAGE:
                    continue
                with_rows = _found_among(df[mk], s)
                if with_rows < DETAIL_MIN_ORDERS_WITH_ROWS:
                    continue
                if _paired_one_to_one(d, dk, d_dates) is not None:
                    continue
                order_name, customer_name = _field_name_clues(mk)
                # higher is better: coverage, orders with rows; prefer order-named; demote customer-named
                rank = (cov, with_rows, order_name, not customer_name)
                if best is None or rank > best[0]:
                    best = (rank, {"key": mk, "detail_table": name, "detail_key": dk, "detail_rows": int(len(d)),
                                   "detail_key_coverage": round(cov, 4), "orders_with_detail_rows": round(with_rows, 4),
                                   "multi_row_order_share": round(float((sizes >= 2).mean()), 4)})
    return best[1] if best else None


def _detail_join(df, key, detail, dk):
    """Coverage of the detail key among the main key, and share of main keys with detail rows; or None when either
    falls short."""
    if key not in df.columns or dk not in detail.columns:
        return None
    if df[key].isna().any() or not df[key].is_unique:
        return None
    cov = _found_among(detail[dk], df[key])
    with_rows = _found_among(df[key], detail[dk])
    if cov < DETAIL_KEY_MIN_COVERAGE or with_rows < DETAIL_MIN_ORDERS_WITH_ROWS:
        return None
    sizes = detail[dk].dropna().value_counts()
    return {"key": key, "detail_key": dk, "detail_rows": int(len(detail)),
            "detail_key_coverage": round(cov, 4), "orders_with_detail_rows": round(with_rows, 4),
            "multi_row_order_share": round(float((sizes >= 2).mean()), 4) if len(sizes) else 0.0}


def _detail_proposals(t, df, others, amount=None, key=None, detail_key=None):
    """Shape B proposals: rows per order counted in the detail table and attached to the order (always proposed when it
    bands: a count of people or items per order can be a cause), and the order's amount ÷ those rows (an order
    with no detail rows gets no value). The amount is the main table's own amount column (`amount` when given). With
    `key` (and optional `detail_key`) given — the order id the person confirmed — that main column is used instead of
    detecting one; the from_detail specs read that column."""
    if key is None:
        found = _detail_table(t, df, others)
        if found is None:
            return []
    else:
        if not others or key not in df.columns:
            return []
        found = None
        for name, (_dt, detail) in others.items():
            dks = [detail_key] if detail_key is not None else list(detail.columns)
            for dk in dks:
                if dk is None or dk not in detail.columns:
                    continue
                joined = _detail_join(df, key, detail, dk)
                if joined is None:
                    continue
                cand = {**joined, "detail_table": name}
                if found is None or (cand["detail_key_coverage"], cand["orders_with_detail_rows"]) > (
                        found["detail_key_coverage"], found["orders_with_detail_rows"]):
                    found = cand
        if found is None:
            return []
    from .sources import _bands, _from_detail
    key, dname, dk = found["key"], found["detail_table"], found["detail_key"]
    detail = others[dname][1]
    taken = set(df.columns)
    rows_col = _free(f"rows_in_{dname}_per_{key}", taken)
    count_spec = {"name": rows_col, "op": "from_detail", "agg": "count", "columns": [key], "source": dname, "detail_key": dk}
    rows = _from_detail(df, count_spec, lambda _n: detail)
    base = {**found, "key_status": "proposed", "orders": int(len(df)), "rows_per_key_column": rows_col,
            "blank_when": "the key is blank",
            "rebuild": {"shape": "detail", "key": key, "detail_table": dname, "detail_key": dk}}
    skip = set(t.get("id_columns") or []) | set(t.get("row_keys") or []) | {key}
    amts = [c for c in t["number_columns"] if c in df.columns and c not in skip and _amount_like(df, c)]
    if amount is not None:
        amts = [amount] if amount in df.columns and amount != key and _amount_like(df, amount) else []
    best = None
    for a in amts:
        pair = pd.DataFrame({"a": df[a].astype(float), "n": rows})[rows > 0].dropna()
        if len(pair) < 3 or pair["a"].std() == 0 or pair["n"].std() == 0:
            continue
        corr = float(pair["a"].corr(pair["n"]))
        if amount is not None and np.isfinite(corr):
            best = (corr, a)
        elif best is None or _amount_guess_rank(df[a]) > _amount_guess_rank(df[best[1]]):
            best = (corr if np.isfinite(corr) else 0.0, a)
    out = []
    if best is not None:
        corr, a = best
        ratio = _free(f"{a}_per_{rows_col}", taken)
        ok = rows > 0
        r = (df[a].astype(float) / rows.where(ok))[ok & df[a].notna()]
        found_r = _band_edges(r) if r.nunique() >= 3 else None
        if found_r is not None:
            qs, edges, labels, per = found_r
            qtext = _quantile_text(qs)
            p = {**base, "kind": "detail_ratio", "dimension": _free(f"{ratio}_band", taken), "ratio_column": ratio,
                 "numerator": a, "denominator": rows_col, "amount_column": a, "source_columns": [key, a], "score": corr,
                 "quantiles": qs, "edges": edges, "labels": labels, "orders_per_band": per, "rows_per_band": per,
                 "rows": int(len(r)),
                 "edges_from": {"zh": f"全部 {len(r):,} 单（主表一行一单）的「{a}÷{dname} 里的行数」在 E0 时按分位点 {qtext} 算出，写成固定数字，之后不再重算",
                                "en": f"the {qtext} quantiles of {a} / rows in {dname} over all {len(r):,} orders (one row per order in "
                                      "the main table), computed once at intake (E0) and written as fixed numbers"}}
            p["specs"] = [count_spec, {"name": ratio, "op": "div", "columns": [a, rows_col]}, _bands_spec(p)]
            out.append(p)
    found_n = _band_edges(rows) or _small_int_edges(rows)
    if found_n is not None:
        qs, edges, labels, per = found_n
        qtext = _quantile_text(qs)
        p = {**base, "kind": "detail_rows", "dimension": _free(f"{rows_col}_band", taken), "ratio_column": rows_col,
             "numerator": rows_col, "denominator": None, "source_columns": [key],
             "score": (best[0] if best is not None else 0.0) - 1e-9, "quantiles": qs, "edges": edges, "labels": labels,
             "orders_per_band": per, "rows_per_band": per, "rows": int(len(rows)),
             "edges_from": {"zh": f"全部 {len(rows):,} 单（每单一个值）的「{dname} 里的行数」在 E0 时按{'分位点 ' + qtext if isinstance(qs, list) else '不同取值'}分档，写成固定数字",
                            "en": f"rows in {dname} per {key} over all {len(rows):,} orders (one value per order), banded at intake "
                                  f"(E0) by {'the ' + qtext + ' quantiles' if isinstance(qs, list) else 'its distinct values'}, written as fixed numbers"}}
        p["specs"] = [count_spec, _bands_spec(p)]
        out.append(p)
    return out


def _bands_spec(p):
    about = {k: p[k] for k in ("kind", "numerator", "denominator", "key", "rows_per_key_column", "amount_column",
                                "amount_reading", "amount_reading_why", "detail_table", "detail_key", "blank_when",
                                "quantiles", "edges_from", "derived_from_metric", "reads_as") if k in p}
    about.update(rows_at_intake=p["rows"], rows_per_band_at_intake=p["rows_per_band"])
    if "orders_per_band" in p:
        about.update(orders_at_intake=p.get("orders"), orders_per_band_at_intake=p["orders_per_band"])
    return {"name": p["dimension"], "op": "bands", "columns": [p["ratio_column"]], "edges": list(p["edges"]),
            "labels": list(p["labels"]), "about": about}


# At most this many derived dimensions are proposed (主管: 1 to 2).
DERIVED_DIM_MAX = 2
# Rows per order counted from the detail: always among the proposals when it bands (it can be a cause).
ROWS_KINDS = ("per_key_rows", "detail_rows")
RATIO_KINDS = ("same_row_ratio", "per_key_ratio", "detail_ratio")


def _derived_dimension_proposals(t, df, others=None, confirmed_order_id=None):
    """Every shape that applies, ranked by how strongly its two numbers rise together (the order's amount and its rows,
    or the two same-row columns); at equal strength the per-unit value comes before the plain count. At most two.
    A detail table that joins the main table by its key (shape B) is preferred: when it gives proposals, only those.
    When the detail gives rows per order, that count is always one of the two.
    `confirmed_order_id`: when the person already answered which column is the order id (and that column is still on
    the main table), key-based shapes use only that column — do not auto-pick another column (e.g. customer) as the
    order key after a rebuild/re-read."""
    oid = confirmed_order_id if confirmed_order_id and confirmed_order_id in df.columns else None
    if oid is not None:
        cands = _detail_proposals(t, df, others, key=oid)
        if not cands:
            cands = [p for p in [_same_row_proposal(t, df), *_per_key_proposals(t, df, others, key=oid)] if p is not None]
    else:
        cands = _detail_proposals(t, df, others)
        if not cands:
            cands = [p for p in [_same_row_proposal(t, df), *_per_key_proposals(t, df, others)] if p is not None]
    cands.sort(key=lambda p: -p["score"])
    top = cands[:DERIVED_DIM_MAX]
    rows = [p for p in cands if p["kind"] in ROWS_KINDS]
    if rows and not any(p["kind"] in ROWS_KINDS for p in top):
        top = [*top[:DERIVED_DIM_MAX - 1], rows[0]]
    return top


def _derived_dimension_proposal(t, df, others=None, confirmed_order_id=None):
    ps = _derived_dimension_proposals(t, df, others, confirmed_order_id=confirmed_order_id)
    return ps[0] if ps else None


def _rebuild_with_amount(p, t, df, amount, detail):
    """The same proposal (same shape, same key or quantity) with another amount column. None when it does not band."""
    how = p.get("rebuild") or {}
    if how.get("shape") == "same_row":
        q = how["quantity"]
        pair = df[[amount, q]].dropna().astype(float)
        corr = float(pair[amount].corr(pair[q])) if len(pair) >= 3 and pair[amount].std() > 0 and pair[q].std() > 0 else 0.0
        return _same_row_build(df, amount, q, corr if np.isfinite(corr) else 0.0)
    if how.get("shape") == "per_key":
        ps = _per_key_proposals(t, df, None, amount=amount, key=how.get("key"))
        ps = [x for x in ps if x["kind"] == p["kind"] and x["key"] == how["key"]]
        return ps[0] if ps else None
    if how.get("shape") == "detail" and detail is not None:
        ps = _detail_proposals(t, df, {how["detail_table"]: (None, detail)}, amount=amount,
                               key=how.get("key"), detail_key=how.get("detail_key"))
        ps = [x for x in ps if x["kind"] == p["kind"] and x["key"] == how["key"]]
        return ps[0] if ps else None
    return None


def _rebuild_with_key(p, t, df, key, detail):
    """The same proposal kind with the order key the person confirmed. None when it does not band on that key.
    Specs (by_key / from_detail columns) use the confirmed key, not only the key field on the proposal.
    For a detail-shaped proposal, `detail` must be the detail table's frame; None means that table is not in this
    run's inputs (caller must say so — do not pretend the dimension can still be computed)."""
    how = p.get("rebuild") or {}
    amount = p.get("amount_column")
    if how.get("shape") == "per_key":
        ps = _per_key_proposals(t, df, None, amount=amount, key=key)
        ps = [x for x in ps if x["kind"] == p["kind"]]
        return ps[0] if ps else None
    if how.get("shape") == "detail":
        if detail is None or key not in df.columns:
            return None
        # Shape B: only when the confirmed id still joins the same detail table the way the draft key did.
        dname, dk = how.get("detail_table"), how.get("detail_key")
        if dname is None or dk is None or dk not in detail.columns:
            return None
        if _detail_join(df, key, detail, dk) is None:
            return None
        ps = _detail_proposals(t, df, {dname: (None, detail)}, amount=amount, key=key, detail_key=dk)
        ps = [x for x in ps if x["kind"] == p["kind"] and x.get("detail_key") == dk and x.get("key") == key]
        return ps[0] if ps else None
    return None


def _missing_detail_why(p) -> str | None:
    """Plain-words reason when a detail-shaped proposal cannot be rebuilt because the detail table is not in inputs."""
    how = p.get("rebuild") or {}
    if how.get("shape") != "detail":
        return None
    dname = how.get("detail_table")
    if not dname:
        return "the detail table is missing from this run's inputs; cannot rebuild the derived dimension"
    return (f"detail table '{dname}' is missing from this run's inputs; "
            f"cannot rebuild the derived dimension")


def _explain(p, lang):
    zh = lang == "zh"
    rn = lambda c: _rn(c, lang)  # noqa: E731
    sep = "；" if zh else "; "
    bands = sep.join((f"{lb}（{p['rows_per_band'][lb]:,} 行" + (f"，{p['orders_per_band'][lb]:,} 单" if "orders_per_band" in p else "") + "）") if zh else
                     (f"{lb} ({p['rows_per_band'][lb]:,} rows" + (f", {p['orders_per_band'][lb]:,} orders" if "orders_per_band" in p else "") + ")")
                     for lb in p["labels"])
    k = len(p["labels"])
    if p["kind"] == "same_row_ratio":
        what = (f"「{rn(p['numerator'])}」÷「{rn(p['denominator'])}」（分子「{p['numerator']}」，分母「{p['denominator']}」，分母为空或不大于 0 时留空）" if zh else
                f"\"{rn(p['numerator'])}\" / \"{rn(p['denominator'])}\" (numerator {p['numerator']}, denominator {p['denominator']}, "
                "blank where the denominator is blank, zero or below)")
    elif p["kind"] == "per_key_ratio":
        what = (f"按「{p['key']}」（一单多行）每单的「{p['amount_column']}」÷每单行数（{p['amount_reading_why']['zh']}），每单一个值，同一单的每一行同一档" if zh else
                f"per \"{p['key']}\" (one order, many rows): the order's {p['amount_column']} / the order's rows "
                f"({p['amount_reading_why']['en']}), one value per order, every row of an order in the same band")
    elif p["kind"] == "detail_ratio":
        what = (f"主表每单的「{p['amount_column']}」÷明细表「{p['detail_table']}」里该单的行数（按「{p['detail_key']}」对上主表的「{p['key']}」，没有明细行的单留空）" if zh else
                f"the order's {p['amount_column']} in the main table / the order's rows in the detail table \"{p['detail_table']}\" "
                f"({p['detail_key']} matched to the main table's {p['key']}; blank for an order with no detail rows)")
    elif p["kind"] == "detail_rows":
        what = (f"明细表「{p['detail_table']}」里每单的行数（按「{p['detail_key']}」对上主表的「{p['key']}」，挂回主表每单一行）" if zh else
                f"the rows of each order in the detail table \"{p['detail_table']}\" ({p['detail_key']} matched to the main table's "
                f"{p['key']}, attached back to the order's row)")
    else:
        what = (f"按「{p['key']}」（一单多行）每单的行数，每单一个值，同一单的每一行同一档" if zh else
                f"per \"{p['key']}\" (one order, many rows): the rows of each order, one value per order, every row of an order in the same band")
    return (f"{what}，分成 {k} 档，边界来自{p['edges_from']['zh']}：{bands}" if zh else
            f"{what}, in {k} bands whose edges are {p['edges_from']['en']}: {bands}")


def _column_order_id(value) -> str | None:
    """A confirmed order-id column name, or None when missing / "none" / "" / not a string."""
    if value in (None, "none", "") or not isinstance(value, str):
        return None
    return value


def _prior_confirmed_order_id(ws) -> str | None:
    """Order id the person already confirmed on this workspace (intake.json), if any.

    Used on a re-read so derived-dimension proposals keep that column as the order key and do not auto-pick
    another column (for example a customer id) as if it were the order. Explicit "none" on the last confirm
    clears it. Prefer confirmed.order_id so consecutive re-reads still see the column after a confirm that
    left order_id unanswered. Missing answers with no carried confirmed column means not confirmed.
    """
    path = Path(ws) / "intake.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    confirmed = data.get("confirmed") if isinstance(data.get("confirmed"), dict) else {}
    ans_oid = answers.get("order_id")
    if ans_oid == "none":
        return None
    confirmed_oid = _column_order_id(confirmed.get("order_id"))
    answered_oid = _column_order_id(ans_oid)
    if confirmed_oid:
        # Last confirm named this column, or an unanswered re-read carried it forward.
        if answered_oid == confirmed_oid or confirmed.get("order_id_kept_on_unanswered_reread"):
            return confirmed_oid
        if answered_oid:
            return answered_oid
        # confirmed.order_id is recorded, but this workspace's answers no longer name it and it was
        # not carried across an unanswered re-read — treat as not confirmed (never-confirmed / wiped).
        return None
    return answered_oid


def _draft_read_seq(ws) -> int | None:
    path = Path(ws) / "draft.json"
    if not path.is_file():
        return None
    try:
        draft_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(draft_data, dict):
        return None
    seq = draft_data.get("read_seq")
    return seq if isinstance(seq, int) else None


def _last_confirm_read_seq(ws) -> int | None:
    path = Path(ws) / "intake.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    confirmed = data.get("confirmed") if isinstance(data, dict) else None
    if not isinstance(confirmed, dict):
        return None
    seq = confirmed.get("read_seq")
    return seq if isinstance(seq, int) else None


def _workspace_was_reread_since_confirm(ws) -> bool:
    """True when this draft was written by a later init than the last confirm (same-workspace re-read).

    Same-draft re-confirm keeps the same read_seq. A follow-up question may rewrite draft.json without
    bumping read_seq, so that still counts as the same draft.
    """
    if not (Path(ws) / "intake.json").is_file():
        return False
    draft_seq = _draft_read_seq(ws)
    confirm_seq = _last_confirm_read_seq(ws)
    if draft_seq is None or confirm_seq is None:
        return False
    return draft_seq != confirm_seq


def _effective_order_id_for_confirm(ws, answers: dict) -> tuple[str | None, bool]:
    """Order-id column to use on this confirm, and whether it was carried from a prior confirm.

    Column answer: that column. Explicit "none": none. Unanswered on a same-workspace re-read: keep the
    previously confirmed column unless the last confirm was explicit "none". Unanswered on the same draft:
    do not carry a prior column over.
    """
    oid_kind, oid_col = _order_id_answer_kind(answers)
    if oid_kind == "column":
        return oid_col, False
    if oid_kind == "none":
        return None, False
    prior = _prior_confirmed_order_id(ws)
    if prior and _workspace_was_reread_since_confirm(ws):
        return prior, True
    return None, False


# Explicit refusal for derived_dimensions: option value "none", and the option labels a person may type.
_DERIVED_DIMENSIONS_NONE = frozenset({"none", "不用", "Do not use"})


def _is_explicit_derived_dimensions_none(answers: dict) -> bool:
    """True only when the person explicitly answered 「不用」 / "Do not use" / "none" for derived_dimensions.

    Literal 「不用」, list 「不用」, "Do not use", list "Do not use", "none", and list "none" all refuse.
    Missing key, None, or "" (intake page treats "" as unanswered) are not an explicit refusal.
    """
    if not isinstance(answers, dict) or "derived_dimensions" not in answers:
        return False
    raw = answers.get("derived_dimensions")
    if raw is None or raw == "":
        return False
    chosen = raw if isinstance(raw, list) else [raw]
    picks = [c for c in chosen if not (isinstance(c, str) and c.startswith("amount:"))]
    return bool(picks) and all(p in _DERIVED_DIMENSIONS_NONE for p in picks)


def _order_id_answer_kind(answers: dict) -> tuple[str, str | None]:
    """This confirm's order_id answer: ('none', None) | ('unanswered', None) | ('column', name).

    Explicit "none" is not the same as unanswered (missing key / None / ""). Do not merge those.
    """
    if not isinstance(answers, dict) or "order_id" not in answers:
        return "unanswered", None
    raw = answers.get("order_id")
    if raw is None or raw == "":
        return "unanswered", None
    if raw == "none":
        return "none", None
    if isinstance(raw, str):
        return "column", raw
    return "unanswered", None


def _prior_adopted_detail_to_keep(ws, answers: dict):
    """Prior adopted detail-derived dimensions to keep on this confirm.

    Same workspace re-read may omit the detail table from this run's inputs. If the person already adopted
    detail-derived dimensions, did not explicitly answer 「不用」, and that detail table's file is still in
    the workspace (prior project.yaml path), keep those adopted records and their derive_columns / detail
    sources. Explicit 「不用」 / "Do not use" / "none" returns empty. Missing / None / "" answers are not
    treated as 「不用」. Answering with one (or some) prior adopted dimension name(s) keeps only those
    chosen — unselected prior adopted dims are not added back. "adopt" (or amount-only) keeps all.

    Order id on this confirm is separate from derived_dimensions:
    - Explicit order_id "none": do not keep (order id is not confirmed this time).
    - Unanswered order_id (missing / None / ""): not the same as "none". Keep when this confirm is a
      same-workspace re-read (with or without the detail table) and the workspace still records the
      previously confirmed column. Same-draft re-confirm must not carry a prior order_id over to adopt
      via keep. If the workspace order_id is already "none" or never confirmed, do not keep.
    - order_id answered as a column: keep only prior adopted dims whose key is that column — do not keep
      old-key dims marked confirmed when the person answered a different column.
    """
    if _is_explicit_derived_dimensions_none(answers):
        return [], [], {}
    oid_kind, oid_col = _order_id_answer_kind(answers)
    if oid_kind == "none":
        # Explicit: this confirm says there is no confirmed order id — do not keep prior detail dims.
        return [], [], {}
    intake_path = Path(ws) / "intake.json"
    project_path = Path(ws) / "project.yaml"
    if not intake_path.is_file() or not project_path.is_file():
        return [], [], {}
    try:
        data = json.loads(intake_path.read_text(encoding="utf-8"))
        prior_proj = yaml.safe_load(project_path.read_text(encoding="utf-8")) or {}
    except (OSError, json.JSONDecodeError, TypeError, yaml.YAMLError):
        return [], [], {}
    confirmed = (data.get("confirmed") if isinstance(data, dict) else None) or {}
    prior_recs = [
        x for x in (confirmed.get("derived_dimensions") or [])
        if isinstance(x, dict) and x.get("adopted") and x.get("kind") in ("detail_rows", "detail_ratio")
    ]
    if not prior_recs:
        return [], [], {}
    prior_oid = _prior_confirmed_order_id(ws)
    if oid_kind == "unanswered":
        # Unanswered is not "none". Keep after a same-workspace re-read (detail present or omitted)
        # when the workspace still records the previously confirmed column; never carry that over
        # on same-draft re-confirm.
        if not prior_oid:
            return [], [], {}
        if not _workspace_was_reread_since_confirm(ws):
            return [], [], {}
        prior_recs = [x for x in prior_recs if x.get("key") == prior_oid]
        if not prior_recs:
            return [], [], {}
    elif oid_kind == "column":
        # Use this confirm's column; do not keep dims keyed by a different column as confirmed.
        prior_recs = [x for x in prior_recs if x.get("key") == oid_col]
        if not prior_recs:
            return [], [], {}
    # Explicit named selection (not adopt, not unanswered): keep only the chosen prior adopted dims.
    raw = answers.get("derived_dimensions") if isinstance(answers, dict) else None
    unanswered = raw is None or raw == ""
    if not unanswered:
        chosen = raw if isinstance(raw, list) else [raw]
        picks = [c for c in chosen if not (isinstance(c, str) and c.startswith("amount:"))]
        named = [str(c)[7:] for c in chosen if isinstance(c, str) and c.startswith("amount:")]
        adopt_all = "adopt" in picks or (named and not picks)
        if not adopt_all:
            prior_recs = [x for x in prior_recs if x.get("dimension") in picks]
            if not prior_recs:
                return [], [], {}
    detail_names = []
    for x in prior_recs:
        dn = x.get("detail_table")
        if dn and dn not in detail_names:
            detail_names.append(dn)
    if not detail_names:
        return [], [], {}
    prior_sources = prior_proj.get("sources") if isinstance(prior_proj, dict) else None
    if not isinstance(prior_sources, dict):
        return [], [], {}
    detail_srcs = {}
    for dn in detail_names:
        src = prior_sources.get(dn)
        if not isinstance(src, dict):
            return [], [], {}
        path = src.get("path")
        if not path or not _abs(path, ws).is_file():
            # Detail table no longer in the workspace — do not keep.
            return [], [], {}
        detail_srcs[dn] = {k: v for k, v in src.items() if k in ("type", "path")}
        if "type" not in detail_srcs[dn]:
            detail_srcs[dn]["type"] = "csv"
    needed = set()
    for x in prior_recs:
        if x.get("dimension"):
            needed.add(x["dimension"])
        if x.get("rows_per_key_column"):
            needed.add(x["rows_per_key_column"])
        if x.get("ratio_column"):
            needed.add(x["ratio_column"])
    specs = []
    seen = set()
    for src in prior_sources.values():
        if not isinstance(src, dict):
            continue
        for sp in (src.get("derive_columns") or []):
            if not isinstance(sp, dict) or not sp.get("name"):
                continue
            name = sp["name"]
            if name in seen:
                continue
            keep = name in needed or (
                sp.get("op") == "from_detail" and sp.get("source") in detail_names
            )
            if not keep:
                continue
            specs.append(sp)
            seen.add(name)
            needed.add(name)
    if not specs or not any(sp.get("op") == "from_detail" for sp in specs):
        return [], [], {}
    # Fresh adopted copies for this confirm's intake record (still adopted; not an explicit 「不用」).
    keep_recs = []
    for x in prior_recs:
        keep_recs.append({
            **x,
            "adopted": True,
            "answer": "adopt" if unanswered else raw,
            "via": "prior_adopted_kept" if unanswered else "answer",
        })
    return keep_recs, specs, detail_srcs


def _prior_missing_detail_tables(ws, present_names) -> list[str]:
    """On a re-read, detail tables that earlier drafts needed and that are not in this run's inputs.

    Reads the workspace's existing draft.json (written by a previous init). Sources, in order of first appearance:
    (1) detail tables already recorded as missing on that draft (root or derived_dimensions question) — carried forward
    so a second re-read without the detail table still says so after the first re-read replaced detail proposals;
    (2) detail tables named by that draft's detail-derived proposals. Empty when there is no prior draft, or when every
    previously named detail table is still among the tables being read now.
    """
    path = Path(ws) / "draft.json"
    if not path.is_file():
        return []
    try:
        prev = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return []
    present = set(present_names)
    out = []

    def add(dname):
        if dname and dname not in present and dname not in out:
            out.append(dname)

    # Carry forward a prior missing-detail note: the first re-read without the detail table drops detail proposals,
    # so later re-reads must not rely on proposals alone.
    for dname in (prev.get("missing_detail") or []):
        add(dname)
    q = next((x for x in (prev.get("questions") or []) if x.get("id") == "derived_dimensions"), None)
    if q:
        for dname in (q.get("missing_detail") or []):
            add(dname)
        props = list(q.get("proposals") or [])
        if not props and q.get("proposal"):
            props = [q["proposal"]]
        for p in props:
            dname = p.get("detail_table") or (p.get("rebuild") or {}).get("detail_table")
            kind = p.get("kind")
            shape = (p.get("rebuild") or {}).get("shape")
            if kind in ("detail_rows", "detail_ratio") or shape == "detail":
                add(dname)
    return out


def _missing_detail_reread_note(names, lang) -> str:
    """Plain words: the missing piece is the detail table; earlier detail-derived dimensions are not available."""
    zh = lang == "zh"
    if not names:
        return ""
    if zh:
        joined = "、".join(f"「{n}」" for n in names)
        return (f"先前提出的明细派生维度要用明细表{joined}，但这张表不在这次输入里；"
                f"那些明细派生维度现在不可用（缺的是明细表）。")
    joined = ", ".join(f"'{n}'" for n in names)
    verb = "is" if len(names) == 1 else "are"
    return (f"Earlier detail-derived dimensions need detail table(s) {joined}, which {verb} missing from this "
            f"run's inputs; those detail-derived dimensions are not available (the missing piece is the detail table).")


def _derived_dimension_question(t, df, lang, others=None, missing_detail_tables=None, confirmed_order_id=None):
    """The proposals as one question with a suggested answer: adopt (all of them). An unanswered question is taken as its
    suggestion (see _derived_dimension_specs), so a run nobody watches still gets the dimensions; "none" leaves them out,
    and a list of dimension names keeps only those. "amount:<column>" bands by that amount column instead of the main
    measure's.
    `missing_detail_tables`: on a re-read, detail tables named by an earlier draft's detail-derived proposals that are not
    in this run's inputs. Named in plain words; those earlier detail dims are not listed as available. Per-key
    (e.g. customer) proposals may still appear — they do not replace the missing-detail notice.
    `confirmed_order_id`: prior confirmed order id on this workspace; when set, proposals use that column as the order
    key and do not treat another column (e.g. customer) as the order."""
    ps = _derived_dimension_proposals(t, df, others, confirmed_order_id=confirmed_order_id)
    missing = [n for n in (missing_detail_tables or []) if n]
    if not ps and not missing:
        return None
    zh = lang == "zh"
    miss_note = _missing_detail_reread_note(missing, lang)
    miss_prefix_zh = (f"{miss_note}\n" if miss_note else "")
    miss_prefix_en = (f"{miss_note}\n" if miss_note else "")
    if not ps:
        # Re-read lost the detail table and nothing else bands: still say what is missing; do not invent detail dims.
        return _q("derived_dimensions",
                  f"{miss_prefix_zh}这次输入里算不出可用的派生分档维度。用这些分档当维度切数吗？不回答按建议采用。",
                  f"{miss_prefix_en}No usable derived band dimensions can be computed from this run's inputs. "
                  f"Cut the numbers by these bands? Unanswered means the suggestion is taken.",
                  [{"value": "none", "label": "不用" if zh else "Do not use"},
                   {"value": "adopt", "label": "采用这些分档维度" if zh else "Use these bands as dimensions"}],
                  lang, suggested="none", proposals=[],
                  note=miss_note, missing_detail=list(missing))
    items = ("\n".join(f"{i}. {_explain(p, lang)}" for i, p in enumerate(ps, 1)))
    amt = any(p["kind"] in RATIO_KINDS for p in ps)
    note_zh = "\n金额默认用主指标所在的那一列（确认时按主指标换算一次）；要用别的金额列，回答 amount:<列名>。" if amt else ""
    note_en = ("\nThe amount is by default the column of the main measure (re-banded once at confirm if that is another "
               "column); to band by another amount column, answer amount:<column>.") if amt else ""
    extra = {}
    if missing:
        extra["note"] = miss_note
        extra["missing_detail"] = list(missing)
    return _q("derived_dimensions",
              f"{miss_prefix_zh}可以从数据里算出新的切分维度：\n{items}{note_zh}\n用这些分档当维度切数吗？不回答按建议采用。",
              f"{miss_prefix_en}New dimensions can be computed from the data:\n{items}{note_en}\nCut the numbers by these bands? Unanswered means the suggestion is taken.",
              [{"value": "adopt", "label": "采用这些分档维度" if zh else "Use these bands as dimensions"},
               {"value": "none", "label": "不用" if zh else "Do not use"},
               *[{"value": p["dimension"], "label": (f"只用 {p['dimension']}" if zh else f"Only {p['dimension']}")} for p in ps]],
              lang, suggested="adopt", proposal=ps[0], proposals=ps, **extra)


def _main_measure_column(answers, main_df):
    """The main table's column the main measure adds up, read from the answers: north_star when it names a column of the
    main table (bare or "<main>__<column>"), else the first column answered as an amount, else the first column chosen to
    analyse. None when none says."""
    ns = answers.get("north_star")
    if isinstance(ns, str):
        c = ns.split("__", 1)[1] if "__" in ns and ns.split("__", 1)[1] in main_df.columns else ns
        if c in main_df.columns:
            return c
    roles = {**(answers.get("measure_roles") if isinstance(answers.get("measure_roles"), dict) else {}),
             **{k[5:]: v for k, v in answers.items() if k.startswith("role:") and "." not in k}}
    found = next((c for c, r in roles.items() if r == "amount" and c in main_df.columns), None)
    if found is None:
        # as confirm does for the north star when no column is an amount: the first number chosen to analyse
        mc = answers.get("measure_columns")
        found = next((c for c in (mc if isinstance(mc, list) else []) if c in main_df.columns), None)
    return found


def _derived_dimension_specs(d, answers, main_df, joined, price_col, main_col=None, detail=None,
                            confirmed_order_id=None):
    """(derive_columns specs, records for intake.json) from the derived_dimensions question. No answer = its suggestion.
    Missing key, None, or "" (intake.html treats "" as unanswered) takes the suggestion — not an explicit "none".
    A proposal that divides an amount bands the main measure's column (`main_col`), or the column named in the answer
    ("amount:<column>"): proposed on another amount column, it is computed again on that one; when the main measure's
    column is not an amount, the per-unit proposal is left out. When the person answered which column is the order id,
    key-based proposals use that column (rebuilt when it differs from the draft key) and mark the key confirmed.
    A key-based proposal is not adopted while the order id is unconfirmed: the draft key stays a proposal only.
    `detail`: a detail table's name -> its table."""
    q = next((x for x in d.get("questions", []) if x.get("id") == "derived_dimensions"), None)
    if not q or not (q.get("proposals") or q.get("proposal")):
        return [], []
    ps = q.get("proposals") or [q["proposal"]]
    raw = answers.get("derived_dimensions")
    # Same unanswered forms as netpage.write_intake: missing / None / "" — not an explicit refusal.
    unanswered = raw is None or raw == ""
    via = "suggested_default" if unanswered else "answer"
    ans = q.get("suggested") if unanswered else raw
    chosen = ans if isinstance(ans, list) else [ans]
    named = [str(c)[7:] for c in chosen if isinstance(c, str) and c.startswith("amount:")]
    picks = [c for c in chosen if not (isinstance(c, str) and c.startswith("amount:"))]
    adopt_all = "adopt" in picks or (named and not picks)
    target, why_target = (named[0], "named in the answer") if named else (main_col, "the main measure's column")
    if confirmed_order_id is not None:
        id_col = confirmed_order_id if confirmed_order_id not in (None, "none", "") else None
    else:
        id_col = answers.get("order_id") if answers.get("order_id") not in (None, "none", "") else None
    t = d.get("tables", {}).get(d.get("main")) or {"number_columns": list(main_df.columns)}
    specs, records, names = [], [], set(joined.columns)
    for p in ps:
        rec = {**{k: v for k, v in p.items() if k not in ("specs", "rebuild")}, "answer": ans, "via": via}
        if not (adopt_all or p["dimension"] in picks):
            records.append({**rec, "adopted": False, "why": "answered none" if "none" in picks else "not chosen"})
            continue
        if p.get("key") and not id_col:
            records.append({**rec, "adopted": False,
                            "why": "order id is not confirmed; the draft order key stays a proposal"})
            continue
        if p.get("key") and id_col and id_col != p.get("key"):
            dname = (p.get("rebuild") or {}).get("detail_table")
            dt_ = (detail or {}).get(dname) if dname else None
            if (p.get("rebuild") or {}).get("shape") == "detail" and dname and dt_ is None:
                records.append({**rec, "adopted": False, "why": _missing_detail_why(p)})
                continue
            new_p = _rebuild_with_key(p, t, main_df, id_col, dt_)
            if new_p is None:
                miss = _missing_detail_why(p) if (p.get("rebuild") or {}).get("shape") == "detail" and dt_ is None else None
                records.append({**rec, "adopted": False,
                                "why": miss or (
                                    f"its order key '{p.get('key')}' is not the confirmed order id '{id_col}', "
                                    f"and '{id_col}' cannot be banded this way")})
                continue
            p = {**new_p, "key_from_answer": {"from": rec.get("key"), "to": id_col}}
            rec = {**{k: v for k, v in p.items() if k not in ("specs", "rebuild")}, "answer": ans, "via": via}
        if p.get("key") and id_col:
            p = {**p, "key_status": "confirmed"}
            rec = {**rec, "key": p["key"], "key_status": "confirmed"}
        if p["kind"] in RATIO_KINDS and target and target != p.get("amount_column"):
            dname = (p.get("rebuild") or {}).get("detail_table")
            dt_ = (detail or {}).get(dname) if dname else None
            if (p.get("rebuild") or {}).get("shape") == "detail" and dname and dt_ is None:
                records.append({**rec, "adopted": False, "why": _missing_detail_why(p)})
                continue
            new_p = _rebuild_with_amount(p, t, main_df, target, dt_) \
                if target in main_df.columns and _amount_like(main_df, target) else None
            if new_p is None:
                miss = _missing_detail_why(p) if (p.get("rebuild") or {}).get("shape") == "detail" and dt_ is None else None
                records.append({**rec, "adopted": False,
                                "why": miss or (
                                    f"its amount column '{p.get('amount_column')}' is not {why_target} '{target}', "
                                    f"and '{target}' cannot be banded this way")})
                continue
            moved = {"from": p.get("amount_column"), "to": target, "why": why_target}
            p = {**new_p, "amount_rebound": moved}
            if id_col and p.get("key"):
                p = {**p, "key_status": "confirmed"}
            rec = {**{k: v for k, v in p.items() if k not in ("specs", "rebuild")}, "answer": ans, "via": via}
        if price_col and price_col in p.get("source_columns", []):
            records.append({**rec, "adopted": False, "why": f"'{price_col}' was named a unit price"})
            continue
        # what kind of cut this is: a per-unit value of the measure's own column explains structure only; rows per
        # order is not derived from the measure and can be a cause
        from_metric = (p.get("amount_column") == main_col) if p["kind"] in RATIO_KINDS and main_col else \
            (False if p["kind"] in ROWS_KINDS else None)
        reads = "structural_note" if from_metric else ("can_be_a_cause" if p["kind"] in ROWS_KINDS else "not_known")
        p = {**p, "derived_from_metric": from_metric, "reads_as": reads}
        p["specs"] = [*p["specs"][:-1], _bands_spec(p)]
        rec = {**rec, "derived_from_metric": from_metric, "reads_as": reads}
        if p.get("key_status"):
            rec = {**rec, "key_status": p["key_status"]}
        new = [sp for sp in p["specs"] if sp["name"] not in {x["name"] for x in specs}]
        if any(c not in main_df.columns for c in p.get("source_columns", [])) or any(sp["name"] in names for sp in new):
            records.append({**rec, "adopted": False, "why": "the columns no longer fit the main table"})
            continue
        specs += new
        names |= {sp["name"] for sp in new}
        records.append({**rec, "adopted": True})
    return specs, records


def _name_derived_dimensions(records, names, answers):
    """Labels for the derived columns and their bands ("A ÷ Q", "Rows per K", "A per K per row", each with "(bands)").
    A name the person gave ("name:<column>") stays."""
    def put(col, zh, en):
        given = answers.get(f"name:{col}")
        names[col] = draft._as_name(given) if given else {"zh": zh, "en": en}

    for x in records:
        if not x.get("adopted"):
            continue
        if x["kind"] == "same_row_ratio":
            a = names.get(x["numerator"]) or draft.readable(x["numerator"])
            b = names.get(x["denominator"]) or draft.readable(x["denominator"])
            put(x["ratio_column"], f"{a['zh']}÷{b['zh']}", f"{a['en']} per {b['en']}")
        elif x["kind"] in ("detail_rows", "detail_ratio"):
            k = names.get(x["key"]) or draft.readable(x["key"])
            put(x["rows_per_key_column"], f"每个{k['zh']}在{x['detail_table']}里的行数", f"Rows in {x['detail_table']} per {k['en']}")
            if x["kind"] == "detail_ratio":
                a = names.get(x["amount_column"]) or draft.readable(x["amount_column"])
                rws = names[x["rows_per_key_column"]]
                put(x["ratio_column"], f"{a['zh']}÷{rws['zh']}", f"{a['en']} per {rws['en'].lower()}")
        else:
            k = names.get(x["key"]) or draft.readable(x["key"])
            put(x["rows_per_key_column"], f"每个{k['zh']}的行数", f"Rows per {k['en']}")
            if x["kind"] == "per_key_ratio":
                a = names.get(x["amount_column"]) or draft.readable(x["amount_column"])
                put(x["numerator"], f"每个{k['zh']}的{a['zh']}", f"{a['en']} per {k['en']}")
                put(x["ratio_column"], f"每个{k['zh']}的{a['zh']}÷行数", f"{a['en']} per {k['en']} per row")
        r = names[x["ratio_column"]]
        put(x["dimension"], f"{r['zh']}（分档）", f"{r['en']} (bands)")


def register_landing_materials(paths, workspace, **kwargs) -> dict:
    """Continuous landing entry: archive received materials read-only and write landing.json."""
    from .landing_materials import register_materials
    return register_materials(paths, workspace, landing=True, **kwargs)


def _find_table_material(ws: Path, table_meta: dict) -> str:
    """Locate the registered material path in materials.json for a table."""
    from .landing_materials import load_materials
    mats = load_materials(ws)
    target_name = Path(str(table_meta.get("path") or "")).name
    for row in mats:
        p = str(row.get("path") or "")
        if row.get("original_name") == target_name or Path(p).name == target_name:
            return p
    for row in mats:
        if row.get("kind") == "table" and row.get("path"):
            return str(row["path"])
    return str(table_meta.get("path") or "")


def _landing_questions(ws: Path, d: dict, lang: str) -> tuple[list[dict], list[dict]]:
    """Build minimal evidenced onboarding questions for continuous landing.

    Replaces the legacy init questionnaire dump. Emits only genuinely open
    high-level ambiguities (at most 3-5), attaches concrete workspace evidence
    to every question, and suppresses categories previously rejected by the user
    on the same table with explicit 'suppressed by prior rejection' evidence.
    """
    from . import knowledge

    zh = lang == "zh"
    main = d["main"]
    tables = d["tables"]
    mt = tables[main]
    rows = int(mt.get("rows") or 0)
    mat_rel = _find_table_material(ws, mt)
    prof = d.get("joined_profile") or []
    prof_by_col = {p["column"]: p for p in prof if isinstance(p, dict) and p.get("column")}

    date_candidates = list(mt.get("date_columns") or []) + [
        f"composite:{cd['name']}" for cd in (mt.get("composite_dates") or [])
    ]
    id_cols = set(mt.get("id_columns") or []) | set(mt.get("keys") or [])
    measure_candidates = [c for c in (mt.get("measure_columns") or []) if c not in id_cols]
    dim_candidates = [
        p["column"] for p in prof
        if isinstance(p, dict)
        and p.get("shape") == "category"
        and int(p.get("distinct") or 0) >= 2
        and p["column"] not in id_cols
        and p["column"] not in date_candidates
    ]
    suggested_links = [lk for lk in (d.get("links") or []) if lk.get("suggested") != "no"]

    def _ev(cols: list[str], matched: int, detail: str) -> dict:
        return {
            "material": mat_rel,
            "table": main,
            "sample_size": rows,
            "matched_rows": int(matched),
            "columns": list(cols),
            "detail": detail,
        }

    candidates: list[dict] = []

    if len(tables) > 1:
        t_names = list(tables.keys())
        table_counts = ", ".join(
            f"{name}: {int((tables[name] or {}).get('rows') or 0)} rows"
            for name in t_names
        )
        text = (
            f"检测到 {len(tables)} 张表（{', '.join(t_names)}），本次分析的主分析表是哪张？"
            if zh else
            f"Found {len(tables)} tables ({', '.join(t_names)}). Which table is the main table for this analysis?"
        )
        candidates.append({
            "id": "main_table",
            "category": "main_table",
            "table": main,
            "question": text,
            "ask": text,
            "options": t_names,
            "evidence": _ev(t_names, rows, f"{len(tables)} tables ({table_counts})"),
        })

    if len(date_candidates) != 1:
        matched_dates = max(
            (rows - int((prof_by_col.get(c) or {}).get("missing") or 0) for c in date_candidates if c in prof_by_col),
            default=rows,
        )
        text = (
            f"「{main}」有 {len(date_candidates)} 个日期列候选（{', '.join(date_candidates) or '无'}），本次分析按哪个日期列切时间？"
            if zh else
            f"Table '{main}' has {len(date_candidates)} date column candidates ({', '.join(date_candidates) or 'none'}). Which date column should be used?"
        )
        candidates.append({
            "id": "date_column",
            "category": "date_column",
            "table": main,
            "question": text,
            "ask": text,
            "options": date_candidates,
            "evidence": _ev(date_candidates, matched_dates, f"{len(date_candidates)} date candidates in {main} ({rows} rows)"),
        })

    if len(measure_candidates) > 1:
        matched_m = max(
            (rows - int((prof_by_col.get(c) or {}).get("missing") or 0) for c in measure_candidates if c in prof_by_col),
            default=rows,
        )
        text = (
            f"「{main}」有 {len(measure_candidates)} 个数值指标列（{', '.join(measure_candidates[:6])}），核心分析指标是哪一个？"
            if zh else
            f"Table '{main}' has {len(measure_candidates)} numeric measure columns ({', '.join(measure_candidates[:6])}). Which metric is the primary focus?"
        )
        candidates.append({
            "id": "north_star",
            "category": "metric_definition",
            "table": main,
            "question": text,
            "ask": text,
            "options": measure_candidates,
            "evidence": _ev(measure_candidates, matched_m, f"{len(measure_candidates)} numeric measure columns in {main} ({rows} rows)"),
        })

    if dim_candidates:
        matched_d = max(
            (rows - int((prof_by_col.get(c) or {}).get("missing") or 0) for c in dim_candidates if c in prof_by_col),
            default=rows,
        )
        text = (
            f"「{main}」有 {len(dim_candidates)} 个可切分维度（{', '.join(dim_candidates[:6])}），本次优先按哪些维度拆解？"
            if zh else
            f"Table '{main}' has {len(dim_candidates)} categorical dimensions ({', '.join(dim_candidates[:6])}). Which dimensions should be prioritized?"
        )
        candidates.append({
            "id": "dimensions",
            "category": "dimensions",
            "table": main,
            "question": text,
            "ask": text,
            "options": dim_candidates,
            "evidence": _ev(dim_candidates, matched_d, f"{len(dim_candidates)} categorical dimensions in {main} ({rows} rows)"),
        })

    if len(tables) > 1 and suggested_links:
        link_cols = [f"{lk['left_table']}.{lk['left_column']}={lk['right_table']}.{lk['right_column']}" for lk in suggested_links]
        matched_lk = max((int(lk.get("matched_rows") or 0) for lk in suggested_links), default=0)
        text = (
            f"发现 {len(suggested_links)} 条候选表连接（{', '.join(link_cols[:4])}），哪些需要关联使用？"
            if zh else
            f"Found {len(suggested_links)} candidate table links ({', '.join(link_cols[:4])}). Which links should be joined?"
        )
        candidates.append({
            "id": "table_links",
            "category": "table_links",
            "table": main,
            "question": text,
            "ask": text,
            "options": link_cols,
            "evidence": _ev(link_cols, matched_lk, f"{len(suggested_links)} candidate links; max matched rows={matched_lk}"),
        })

    rejected = knowledge.rejected_categories(ws, table=main)
    emitted: list[dict] = []
    suppressed: list[dict] = []
    seen_suppressed: set[str] = set()

    for q in candidates:
        cat = q["category"]
        qid = q["id"]
        hit = cat if cat in rejected else (qid if qid in rejected else None)
        if hit is not None:
            suppressed.append({
                "id": qid,
                "category": hit,
                "table": main,
                "reason": "suppressed by prior rejection",
                "rejection_ids": rejected[hit],
            })
            seen_suppressed.add(hit)
        else:
            emitted.append(q)

    for cat, rids in rejected.items():
        if cat not in seen_suppressed:
            suppressed.append({
                "id": cat,
                "category": cat,
                "table": main,
                "reason": "suppressed by prior rejection",
                "rejection_ids": rids,
            })

    return emitted, suppressed


def init(paths, workspace, lang="zh", main=None) -> dict:
    """Continuous-landing onboarding: register materials, profile tables as evidence, and emit minimal evidenced questions."""
    ws = Path(workspace)
    prev_seq = 0
    prev_path = ws / "draft.json"
    if prev_path.is_file():
        try:
            prev = json.loads(prev_path.read_text(encoding="utf-8"))
            if isinstance(prev, dict) and isinstance(prev.get("read_seq"), int):
                prev_seq = prev["read_seq"]
        except (OSError, json.JSONDecodeError, TypeError):
            prev_seq = 0
    reg = register_landing_materials(paths, ws)
    d = _derive(paths, workspace, lang, main)
    questions, suppressed = _landing_questions(ws, d, lang)
    d["landing"] = True
    d["materials"] = reg["materials"]
    d["questions"] = questions
    d["suppressed_questions"] = suppressed
    d["evidence"] = {
        "suppressed": suppressed,
        "materials_count": len(reg["materials"]),
        "main_table": d["main"],
        "main_rows": d["tables"][d["main"]]["rows"],
    }
    d["read_seq"] = prev_seq + 1
    (ws / "draft.json").write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return d


def _derive(paths, workspace, lang="zh", main=None) -> dict:
    files = find_tables(paths)
    if not files:
        raise ValueError("no tables found (csv, csv.gz, xlsx)")
    ws = Path(workspace)
    ws.mkdir(parents=True, exist_ok=True)
    frames, tables = {}, {}
    for f in files:
        df, _ = draft.load_table(f.resolve())
        n = _name(f)
        while n in frames:
            n += "_2"
        frames[n] = df
        tables[n] = _table_facts(n, os.path.relpath(f.resolve(), ws.resolve()), df)
    dated = [t for t in tables.values() if (t["date_columns"] or t["composite_dates"]) and (t["measure_columns"] or t["id_columns"])]
    # A table whose two dates are in order on every row looks like a start and an end (a campaign, a holiday). It is
    # passed over for a real fact table, but when it is the only table with something to analyse (a small orders
    # table: ordered, shipped) it is the main table: the row-count line between the two cannot be drawn reliably.
    facts = [t for t in dated if not t.get("start_end")] or dated
    given = main is not None
    if main is None:
        if not facts:
            raise NoTimeAxis(_no_time_axis(tables, lang))
        # amounts first, size second: an event log of keys only (page views) is a main table only when nothing has amounts
        main = max(facts, key=lambda t: (bool(t["measure_columns"]), t["rows"]))["name"]
    elif main not in tables:
        raise ValueError(f"--main {main}: no table of that name; the tables are {', '.join(tables)}")
    links = _links(tables, frames, main)
    grain = _grain(tables, frames, links)
    if not given:
        # A table whose rows add up to the totals of the table it points at is that table's detail: analyse the parent.
        up = _climb(main, grain)
        if up != main:
            main = up
            links = _links(tables, frames, main)
            grain = _grain(tables, frames, links)
    for t in tables.values():
        t["suggested_kind"] = _suggest_kind(t, main, links, frames[t["name"]], grain)
    joined, joins = _joined(frames[main], links, frames, main)

    zh = lang == "zh"
    mq = _q("main_table", f"主表（每行一笔交易、要分析的那张）是「{main}」吗？它有日期、有数字（{tables[main]['rows']:,} 行）。",
            f"Is \"{main}\" the main table (one row per transaction, the one to analyse)? It has dates and numbers "
            f"({tables[main]['rows']:,} rows).", [main, *[t for t in tables if t != main]], lang, suggested=main)
    if grain:
        mq["evidence"] = _main_evidence(tables, grain, main, lang)
        mq["candidates"] = _candidates(tables, grain, main, lang)
    qs = [mq]
    kinds = {"lookup": ("查找表（一行一个编号，其余是属性）", "a lookup table (one row per key, the rest are attributes)"),
             "business": ("另一份业务数据（要拿来算数的，比如访问量；若它同时被主表按编号指向，也兼作查找表）",
                          "more business data (to compute with, e.g. visits). If the main table also points at it by key, it is the lookup of those rows too"),
             "events": ("事件记录（活动、调价之类，每行一件事、有起止日期）", "event records (campaigns, price changes: one per row, with start and end)"),
             "calendar": ("节假日日历", "a holiday calendar"),
             "series": ("外部的连续数据（天气之类）", "outside daily data (weather and the like)"),
             "market": ("行业大盘", "a market benchmark"),
             "ignore": ("不用", "not used")}
    rejected = {}
    for lk in links:
        if lk["suggested"] == "no":
            # not asked: the tool's own suggestion is "no". Said in the evidence of the table it would have joined, and
            # still in d["links"], so a person can confirm it by answering link:<id> "yes".
            home = lk["right_table"] if lk["right_table"] != main else lk["left_table"]
            rejected.setdefault(home, []).append(lk)
    for t in tables.values():
        if t["name"] == main:
            continue
        date_names = ", ".join(_rn(c, lang) for c in t["date_columns"]) or ("无" if zh else "none")
        key_names = ", ".join(_rn(c, lang) for c in t["keys"]) or ("无" if zh else "none")
        ev = (f"{t['rows']:,} 行；日期列 {date_names}；唯一编号列 {key_names}" if zh else
              f"{t['rows']:,} rows; date columns {date_names}; one-per-row columns {key_names}")
        if t.get("start_end"):
            ev += (f"；每行「{_rn(t['start_end'][0], lang)}」都不晚于「{_rn(t['start_end'][1], lang)}」，像是起止日期" if zh else
                   f"; on every row \"{_rn(t['start_end'][0], lang)}\" is not after \"{_rn(t['start_end'][1], lang)}\", like a start and an end")
        if "per_date" in t:
            ev += (f"；每个日期{'和「' + t['per_date'][0] + '」' if t['per_date'] else ''}只有一行" if zh else
                   f"; one row per date{' and ' + t['per_date'][0] if t['per_date'] else ''}")
        for g in grain:
            if g["child"] == t["name"]:
                s = g["sums"][0]
                ev += (f"；按 {g['child_link']} 把「{s['child_column']}」加起来，等于「{g['parent']}」的「{s['parent_column']}」"
                       f"（{s['parent_rows_matching']:.1%} 的行相同），是它的明细，已经加在「{g['parent']}」里了" if zh else
                       f"; its \"{s['child_column']}\" add up per {g['child_link']} to \"{s['parent_column']}\" of \"{g['parent']}\" "
                       f"({s['parent_rows_matching']:.1%} of rows), so it is the detail of \"{g['parent']}\" and already added up there")
        no = rejected.get(t["name"], [])
        if no:
            ev += "；另外找到但不建议连（所以没问）：" if zh else "; also found but not suggested, so not asked: "
            ev += ("；" if zh else "; ").join(_why_not(lk, zh) for lk in no)
        qs.append({"id": f"kind:{t['name']}", "ask": (f"「{t['name']}」这张表是什么？（{ev}）" if zh else f"What is the table \"{t['name']}\"? ({ev})"),
                   "options": [{"value": k, "label": v[0] if zh else v[1]} for k, v in kinds.items()],
                   "suggested": t["suggested_kind"], "evidence": ev,
                   **({"rejected_links": [{"id": _link_id(lk), "reason": _why_not(lk, False)} for lk in no]} if no else {})})
    for lk in links:
        if lk["suggested"] == "no":
            continue
        cov = f"{lk['coverage']:.1%}"
        qs.append(_q(_link_id(lk),
                     f"「{lk['left_table']}」的「{lk['left_column']}」和「{lk['right_table']}」的「{lk['right_column']}」是同一个东西吗？"
                     f"{lk['matched_rows']:,}/{lk['rows']:,} 行能对上（覆盖 {cov}）。",
                     f"Are \"{lk['left_column']}\" in \"{lk['left_table']}\" and \"{lk['right_column']}\" in \"{lk['right_table']}\" the same thing? "
                     f"{lk['matched_rows']:,} of {lk['rows']:,} rows match ({cov}).", ["yes", "no"], lang,
                     suggested=lk["suggested"], coverage=lk["coverage"]))
    for t in tables.values():
        if t["name"] == main:
            continue
        if t["suggested_kind"] in ("events", "calendar"):
            texts = [c for c in t["word_columns"] if not any(lk["left_table"] == t["name"] and lk["left_column"] == c for lk in links)]
            qs.append(_q(f"event_text:{t['name']}", f"「{t['name']}」里哪一列说的是这件事是什么？", f"Which column of \"{t['name']}\" says what happened?",
                         texts or t["word_columns"], lang, suggested=(texts or t["word_columns"] or [None])[0]))
        if t["suggested_kind"] == "events":
            qs.append(_q(f"event_kind:{t['name']}", f"「{t['name']}」里记的是你们自己做的事，还是外面发生的事？",
                         f"Does \"{t['name']}\" record things you did, or things that happened to you?",
                         ["internal", "external"], lang, suggested="internal"))
    comps = tables[main]["composite_dates"]
    for cd in comps:
        joined[cd["name"]] = derive_dates(joined, cd)
    prof = draft.profile(joined)
    # "belongs to" is between groups; a measured number (a list price) is an attribute, not a group to belong to
    cats = [p["column"] for p in prof if p["shape"] in ("category", "unique") and p["distinct"] <= draft.MAX_DIM_VALUES]
    fds = draft.belongs_to_candidates(joined, cats)
    only_date = (tables[main]["date_columns"] + [cd["name"] for cd in comps])
    quiet = draft.quiet_weekdays(joined, only_date[0]) if len(only_date) == 1 else []
    parts = {c for cd in comps for c in cd["columns"]}
    ids = {c for c in tables[main]["number_columns"] if c in joined.columns and draft.is_identifier(joined[c])}
    attributes = {c for j in joins for c in j["columns"] if c in joined.columns}
    row_keys = {c for c in ids if joined[c].is_unique and not joined[c].isna().any()}   # asked as "which column identifies one record"
    main_qs = draft.questions(prof, fds, lang, quiet, exclude=parts | row_keys | attributes, id_columns=ids - row_keys | row_keys)
    main_qs = [q for q in main_qs if not q["id"].startswith("belongs:")]       # asked by confirm, for the pairs both chosen as dimensions
    main_qs = _measure_question(main_qs, prof, joined, parts | row_keys | attributes, lang)
    dups = tables[main]["duplicate_rows"]
    if dups and not row_keys:
        # asked on its own: a table with copies and no key often has no identifier column to hang the warning on
        main_qs.append(_q("exact_copies",
                          f"这张表有 {dups:,} 行与别的行完全相同，而且没有一列能唯一标识一行，没法判断它们是重复录入还是真的发生了两次。哪一种说法对？",
                          f"{dups:,} rows are exact copies of other rows and no column identifies one row, so there is no telling "
                          "whether they are double entries or two real events. Which is true?",
                          [{"value": "every_row", "label": "每一行都是一条真实记录" if zh else "Every row is a real record"},
                           {"value": "once", "label": "完全相同的行是重复录入，只算一次" if zh else "Identical rows are double entries: count each once"},
                           {"value": "unknown", "label": "我不知道（数量、金额、均价按每一行算；条数类的指标两种算法都给出）" if zh else
                            "I do not know (quantities, revenue and average price count every row; counts of rows get both readings)"}],
                          lang, suggested="unknown",
                          note="a sum counts every row either way; a count of rows, revenue per row and the like change with the answer"))
    # a column of a few words could say that a row was cancelled or refunded: ask, never assume
    # a few words, or a two-valued number (0/1): either can mark a reversed row. Asked, never assumed.
    flag_cols = [p["column"] for p in prof if p["column"] in joined.columns and p["column"] not in parts
                 and ((p["shape"] == "category" and 2 <= p["distinct"] <= 12) or (p["shape"] == "number" and p["distinct"] == 2))]
    if flag_cols:
        # the values are asked only for the column picked: `confirm` raises NeedsAnswers with reversal_values:<column>
        main_qs.append(_q("reversal_column", "有没有一列说明这一行是被取消、退款或作废的？（选了的话，下一步只问这一列的取值。）",
                          "Is there a column that says a row was cancelled, refunded or voided? (If so, the next question lists the values of that column only.)",
                          [*flag_cols, "none"], lang, suggested="none"))
    for q in main_qs:
        if q["id"] == "date_column":
            # composite dates are offered as composite:<name>; the single derived column is not offered twice
            q["options"] = [o for o in q["options"] if (o["value"] if isinstance(o, dict) else o) not in {cd["name"] for cd in comps}]
            for cd in comps:
                label = " + ".join(_rn(c, lang) for c in cd["columns"])
                q["options"].append({"value": f"composite:{cd['name']}", "label": label + (("（合起来是一个日期）" if zh else " (together one date)"))})
            if len(q["options"]) == 1:
                q["suggested"] = q["options"][0]["value"] if isinstance(q["options"][0], dict) else q["options"][0]
    for q in main_qs:
        if q["id"].startswith("role:"):
            q["table"] = main
    main_qs = _derived_questions(main_qs, tables[main], frames[main], lang)
    # Re-read of a self-built main: if an earlier draft named detail-derived dims whose detail table is not in this
    # run's inputs, say so in plain words — do not silently switch to other dims as if nothing was missing.
    # If the person already confirmed the order id on this workspace, keep that column as the order key — do not
    # auto-pick a customer column as the order after rebuild/re-read.
    missing_detail = _prior_missing_detail_tables(ws, tables.keys())
    prior_oid = _prior_confirmed_order_id(ws)
    dq = _derived_dimension_question(tables[main], frames[main], lang,
                                     {n: (tables[n], frames[n]) for n in tables if n != main},
                                     missing_detail_tables=missing_detail,
                                     confirmed_order_id=prior_oid)
    if dq is not None:
        main_qs.append(dq)
    qs += main_qs
    unparsed = [e for t in tables.values() for e in unparsed_dates(frames[t["name"]], t["name"], t["date_columns"])]
    out = {"kind": "tables", "language": lang, "main": main, "tables": tables, "links": links, "joins": joins, "grain": grain,
           "unparsed_dates": unparsed,
           "constant_columns": [e for t in tables.values() for e in draft.constant_columns(frames[t["name"]], t["name"])],
           "belongs_to": fds, "quiet_weekdays": quiet, "joined_profile": prof, "questions": qs}
    if missing_detail:
        out["missing_detail"] = list(missing_detail)
        out["notes"] = _missing_detail_reread_note(missing_detail, lang)
    return out


# ---------------------------------------------------------------- confirm

def _rel(path, root):
    return os.path.relpath(Path(root, path).resolve(), Path(root).resolve())


def _abs(path, root) -> Path:
    """draft.json keeps table paths relative to the workspace, so a workspace can be moved or shared."""
    return Path(root, path).resolve()


def _spec(t, root):
    suf = _suffix(Path(t["path"]))  # t["path"] is relative to the workspace (see init)
    return {"type": "excel" if suf.endswith((".xlsx", ".xls")) else "csv", "path": _rel(t["path"], root)}


def _yes(answers, lk):
    return answers.get(f"link:{lk['left_table']}.{lk['left_column']}>{lk['right_table']}.{lk['right_column']}") == "yes"


def confirm(workspace, answers: dict, today: dt.date | None = None) -> dict:
    ws = Path(workspace)
    d = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    lang, main, tables = d["language"], d["main"], d["tables"]
    chosen = answers.get("main_table", main)
    if chosen != main:
        if chosen not in tables:
            raise ValueError(f"main_table was answered as '{chosen}', but there is no table of that name; the tables are {', '.join(tables)}")
        return _confirm_other_main(ws, d, chosen, answers, today)
    today_s = (today or dt.date.today()).isoformat()
    said = {"kind": "user", "date": today_s}
    kind = {n: (answers.get(f"kind:{n}") or "ignore") if n != main else "main" for n in tables}
    unanswered = [n for n in tables if n != main and f"kind:{n}" not in answers]
    frames = {n: draft.load_table(_abs(t["path"], ws))[0] for n, t in tables.items() if kind[n] != "ignore"}
    links = [lk for lk in d["links"] if _yes(answers, lk) and kind.get(lk["left_table"]) != "ignore"
             and kind.get(lk["right_table"]) != "ignore"]
    joined, joins = _joined(frames[main], links, frames, main, use=lambda lk: True)
    for j in joins:
        if kind[j["source"]] not in ("lookup", "business"):
            raise _follow_up(ws, d, _ask_join_kind(j["source"], kind[j["source"]], main, lang), (
                f"「{j['source']}」通过编号连到了主表，所以它至少是查找表；请重新回答它是什么（kind:{j['source']}），再运行 confirm。问题已写进 draft.json。" if lang == "zh" else
                f"\"{j['source']}\" is linked to the main table by key, so it is at least a lookup table. Answer what it is again "
                f"(kind:{j['source']}) and run confirm again. The question is saved in draft.json."))

    mt = tables[main]
    date_col = answers.get("date_column") or (mt["date_columns"][0] if len(mt["date_columns"]) == 1 else None)
    derive = []
    if date_col and str(date_col).startswith("composite:"):
        cd = next((c for c in mt["composite_dates"] if f"composite:{c['name']}" == date_col), None)
        if cd is None:
            raise ValueError(f"'{date_col}' is not a date found in '{main}'")
        derive, date_col = [cd], cd["name"]
        joined[date_col] = derive_dates(joined, cd)
    if not date_col:
        raise ValueError("answer 'date_column' first")
    try:
        derived, price_col, per_unit = _derived_specs(answers, frames[main], joined)
    except _NeedsTimes as need:
        raise _ask_times(ws, d, need.price, joined, lang) from need
    if derived:
        joined = apply_derived_columns(joined, derived)
    dd_detail = {}
    dd_q = next((q for q in d.get("questions", []) if q.get("id") == "derived_dimensions"), None) or {}
    for p in dd_q.get("proposals") or []:
        dn = (p.get("rebuild") or {}).get("detail_table")
        if dn and dn in tables and dn not in dd_detail:
            dd_detail[dn] = frames[dn] if dn in frames else draft.load_table(_abs(tables[dn]["path"], ws))[0]
    id_col, order_id_carried = _effective_order_id_for_confirm(ws, answers)
    if id_col and id_col not in joined.columns:
        id_col, order_id_carried = None, False
    dd_specs, dd_records = _derived_dimension_specs(d, answers, frames[main], joined, price_col,
                                                    _main_measure_column(answers, frames[main]), dd_detail,
                                                    confirmed_order_id=id_col)
    # Same workspace: re-read may omit the detail table from this run's inputs. If prior confirm already adopted
    # detail-derived dimensions, this confirm did not explicitly answer 「不用」 / "Do not use" / "none", and that
    # detail table's file is still in the workspace, keep prior adopted (and their bands). Unanswered / None / ""
    # is not 「不用」. Answering with one prior dim name keeps only that one — unselected are not added back.
    # Order id "none" vs unanswered stay apart: explicit "none" does not keep; unanswered may keep on a
    # same-workspace re-read (detail present or omitted) when the previously confirmed column is still recorded.
    keep_recs, keep_specs, keep_detail_srcs = _prior_adopted_detail_to_keep(ws, answers)
    already_dims = {x.get("dimension") for x in dd_records if x.get("adopted")}
    keep_recs = [x for x in keep_recs if x.get("dimension") not in already_dims]
    already_names = {sp.get("name") for sp in dd_specs}
    keep_specs = [sp for sp in keep_specs if sp.get("name") not in already_names]
    if keep_specs:
        for dn, spec in keep_detail_srcs.items():
            if dn not in dd_detail:
                dd_detail[dn] = draft.load_table(_abs(spec["path"], ws))[0]
        dd_specs = [*dd_specs, *keep_specs]
        dd_records = [*dd_records, *keep_recs]
    if dd_specs:
        joined = apply_derived_columns(joined, dd_specs, lookup=lambda n: dd_detail[n])
    wanted = list(answers.get("dimensions") or [])
    dims = [x for x in wanted if x in joined.columns]
    # an adopted derived dimension is cut like any chosen one (registered as a dimension, never as a number to add up)
    dims += [x["dimension"] for x in dd_records if x.get("adopted") and x["dimension"] not in dims]
    problems = [(f"「{x}」不能用来切分：从主表「{main}」出发，没有一条确认过的链接能走到这一列。" if lang == "zh" else
                 f"\"{x}\" cannot be used to cut the numbers: no confirmed link leads from the main table \"{main}\" to a column of that name.")
                for x in wanted if x not in joined.columns]
    pending = _pending(d, answers, kind, dims, lang)
    if pending:
        ids = ", ".join(x["id"] for x in pending)
        raise _follow_up(ws, d, pending, (f"这些问题要等前面的回答才知道要不要问：{ids}。回答后再运行 confirm。问题已写进 draft.json。" if lang == "zh" else
                                          f"These questions exist only because of earlier answers: {ids}. Answer them and run confirm again. They are saved in draft.json."))
    sources, external = {}, {}
    main_src = _spec(mt, ws)
    if derive:
        main_src["derive_dates"] = derive
    if derived or dd_specs:
        main_src["derive_columns"] = [*derived, *dd_specs]
    # nothing is removed at import: a sum counts every row either way, and the metrics that depend on the answer read it
    copies = answers.get("exact_copies") or {"keep": "every_row", "drop": "once"}.get(answers.get("duplicate_rows"))
    if copies is not None and copies not in EXACT_COPIES:
        raise ValueError(f"exact_copies must be one of {', '.join(EXACT_COPIES)}, not {copies!r}")
    if copies:
        main_src["exact_copies"] = copies
    rc = answers.get("reversal_column")
    if rc and rc != "none":
        if rc not in joined.columns:
            raise ValueError(f"reversal_column was answered as '{rc}', but the main table has no column of that name")
        if f"reversal_values:{rc}" not in answers:
            raise _ask_reversal_values(ws, d, rc, joined, lang)
    rv = answers.get(f"reversal_values:{rc}") if rc and rc != "none" else None
    if rv:
        main_src["exclude_rows"] = {rc: list(rv)}
        joined = joined[~joined[rc].astype(str).isin([str(v) for v in rv])]
    if joins:
        # Rebuild the main as a join of the row source + lookups. Keep derive_columns (including from_detail) on that
        # rebuilt main so detail-based dimensions are not quietly left only on the side base and dropped from main.
        derive_cols = main_src.pop("derive_columns", None)
        sources[f"{main}_rows"] = main_src
        for j in joins:
            sources[j["source"]] = {**_spec(tables[j["source"]], ws), "key": j["on"][next(iter(j["on"]))]}
        sources[main] = {"type": "join", "base": f"{main}_rows", "joins": joins}
        if derive_cols:
            sources[main]["derive_columns"] = derive_cols
    else:
        sources[main] = main_src
    sources[main]["date_columns"] = [date_col]
    if id_col and id_col in joined.columns and joined[id_col].notna().all() and joined[id_col].is_unique:
        sources[main]["key"] = id_col
    # a detail table an adopted derived dimension counts rows in (op from_detail) is read as a source of its own
    for dn in sorted({sp["source"] for sp in dd_specs if sp.get("op") == "from_detail"}):
        if dn in tables:
            sources.setdefault(dn, _spec(tables[dn], ws))
        elif dn in keep_detail_srcs:
            # Prior detail table still in the workspace (path from earlier confirm), though not in this run's inputs.
            sources.setdefault(dn, keep_detail_srcs[dn])
        else:
            raise ValueError(
                f"detail table '{dn}' is missing from this run's inputs; "
                f"cannot compute from_detail derived dimensions that read it"
            )

    roles = _main_roles(ws, d, answers, main, joined, price_col, per_unit, {x["name"] for x in derived}, lang)
    main_grain = mt.get("grain", "per_event")
    specs = []
    for c, r in roles.items():
        sp = {"column": c, "role": r, "source": main, "date": date_col, "dimensions": dims}
        # Ask/apply agg: first so unsure columns never fall back silently to is_identifier.
        sp = _ask_or_apply_agg(ws, d, answers, joined, main, c, r, main_grain, links, main, lang, sp)
        if sp is None:
            continue
        if sp.get("additivity_basis", {}).get("by") == "user":
            # User already fixed additivity; with_count only for visits/records when they chose distinct_count.
            if r in ("visits", "records") and sp.get("additivity") == "distinct_count" and "count" not in sp:
                sp["count"] = {"column": c if c in joined.columns else sources[main].get("key")}
        else:
            sp = draft.with_count(sp, joined, sources[main].get("key"), grain=main_grain)
        specs.append(sp)
    for dc in derived:
        specs.append({"column": dc["name"], "role": "amount" if dc["name"] == (per_unit or {}).get("amount") else "quantity",
                      "source": main, "date": date_col, "dimensions": dims,
                      "additivity": "additive", "additivity_basis": {"by": "shape", "why": "derived column (product or sum)"}})
    missing = [s["column"] for s in specs if s["role"] is None]
    if missing:
        raise ValueError(f"answer what these columns are first: {', '.join(missing)}")
    id_spec = {"column": id_col, "source": main, "date": date_col, "dimensions": draft._additive_dims(joined, id_col, dims)} if id_col else None
    if id_spec is None and copies:
        id_spec = {"column": None, "rows_only": True, "source": main, "date": date_col, "dimensions": list(dims)}

    events, skipped, intake_log = [], [], []
    for n, t in tables.items():
        k = kind[n]
        if k in ("main", "lookup", "ignore"):
            continue
        df = frames[n]
        mine = [lk for lk in links if lk["left_table"] == n and lk["right_column"] in dims]
        if k == "business":
            cd = None if t["date_columns"] else t["composite_dates"][0]
            date = t["date_columns"][0] if cd is None else cd["name"]
            cols = {lk["right_column"]: lk["left_column"] for lk in mine}
            src = {**_spec(t, ws), "date_columns": [date], **({"derive_dates": [cd]} if cd else {})}
            lent = next((j for j in joins if j["source"] == n), None)
            if lent:
                # also the lookup of the main table's rows: its key stays, and the columns it lent are its own groups
                src["key"] = sources[n]["key"]
                cols = {**{c: c for c in lent["columns"] if c in dims}, **cols}
            elif t.get("per_date") is not None:
                src["key"] = [date, *t["per_date"]]
            sources[n] = src
            key = src["key"] if isinstance(src.get("key"), str) else None
            table_grain = t.get("grain", "per_event")
            for c in t["number_columns"]:
                role = answers.get(f"role:{n}.{c}") or "skip"
                sp = {"column": c, "role": role, "source": n, "date": date,
                      "dimensions": list(cols), "columns": {dm: lc for dm, lc in cols.items() if dm != lc}}
                sp = _ask_or_apply_agg(ws, d, answers, df, n, c, role, table_grain, links, main, lang, sp)
                if sp is None:
                    continue
                if sp.get("additivity_basis", {}).get("by") == "user":
                    if role in ("visits", "records") and sp.get("additivity") == "distinct_count" and "count" not in sp:
                        sp["count"] = {"column": c if c in df.columns else key}
                else:
                    sp = draft.with_count(sp, df, key, grain=table_grain)
                specs.append(sp)
            if not t["number_columns"] and answers.get(f"records:{n}") == "yes":
                # nothing to add up here: the table is a list of records, and the records are what is counted
                specs.append({"column": f"{n}_records", "role": "records", "source": n, "date": date, "dimensions": list(cols),
                              "columns": {dm: lc for dm, lc in cols.items() if dm != lc}, "count": {"column": key},
                              "label": {"en": f"Rows of {n}", "zh": f"「{n}」的行数"}})
        elif k in ("series", "market"):
            date = t["date_columns"][0]
            comp = answers.get(f"market_compares:{n}")
            ext = {**_spec(t, ws), "date_columns": [date], "value": t["number_columns"][0], "date": date,
                   "role": "market" if (k == "market" or (comp and comp != "none")) else "series"}
            if ext["role"] == "market":
                ext["compares_with"] = comp if comp and comp != "none" else next((s["column"] for s in specs if s["role"] == "amount"), None)
            if mine:
                ext["dimension_columns"] = {lk["right_column"]: lk["left_column"] for lk in mine}
            external[n] = ext
        elif k == "calendar":
            words = t.get("word_columns") or []
            text = answers.get(f"event_text:{n}")
            if not text or text not in frames[n].columns:
                text = words[0] if words else None
            if not text:
                # No name-like column: stop and re-ask (do not confirm a calendar that KeyErrors on 'name' at run).
                raise _ask_calendar_name_column(ws, d, n, t, lang)
            single_day = False
            if t.get("start_end"):
                a, b = t["start_end"]
            elif draft.is_single_day_calendar(t):
                # Exactly one date column and every other column is name-like: each row is one day.
                a = t["date_columns"][0]
                b = a
                single_day = True
                problems.append(draft.CALENDAR_SINGLE_DAY_PROBLEM["zh"].format(table=n, column=a))
                problems.append(draft.CALENDAR_SINGLE_DAY_PROBLEM["en"].format(table=n, column=a))
            else:
                # Any other shape (no dates, unordered dates, one date plus a measure/number): ask the user.
                start_col = answers.get(f"calendar_start:{n}")
                end_col = answers.get(f"calendar_end:{n}")
                dates = t.get("date_columns") or []
                if (start_col and end_col and start_col in dates and end_col in dates):
                    a, b = start_col, end_col
                    if a == b:
                        # Same column for start and end → one row per day (avoids KeyError: 'start' from rename clash).
                        single_day = True
                        problems.append(draft.CALENDAR_SINGLE_DAY_PROBLEM["zh"].format(table=n, column=a))
                        problems.append(draft.CALENDAR_SINGLE_DAY_PROBLEM["en"].format(table=n, column=a))
                else:
                    raise _ask_calendar_columns(ws, d, n, t, lang)
            # Re-read name/start/end before writing: inverted ranges re-ask; dups and empty names are noted.
            check = draft.inspect_calendar_rows(frames[n], text, a, b if not single_day else a)
            if check["start_after_end"]:
                raise _ask_calendar_columns(
                    ws, d, n, t, lang,
                    reason_zh="有的行开始日期晚于结束日期，请重新选择起止列（不要填反），或改用途。",
                    reason_en="Some rows have a start date after the end date. Please choose the start and end "
                              "columns again (do not swap them), or change the table's role.",
                )
            if check["dropped_duplicates"]:
                problems.append(draft.CALENDAR_DUP_DROPPED_PROBLEM["zh"].format(
                    table=n, n=check["dropped_duplicates"]))
                problems.append(draft.CALENDAR_DUP_DROPPED_PROBLEM["en"].format(
                    table=n, n=check["dropped_duplicates"]))
            if check["empty_names"]:
                problems.append(draft.CALENDAR_EMPTY_NAME_PROBLEM["zh"].format(
                    table=n, n=check["empty_names"]))
                problems.append(draft.CALENDAR_EMPTY_NAME_PROBLEM["en"].format(
                    table=n, n=check["empty_names"]))
            if single_day:
                ren = {text: "name", a: "start"}
                spec = {**_spec(t, ws), "role": "calendar", "rename": ren, draft.CALENDAR_SINGLE_DAY_KEY: True}
            else:
                ren = {text: "name", a: "start", b: "end"}
                spec = {**_spec(t, ws), "role": "calendar", "rename": ren}
            # the calendar reader needs exactly these three names; a column already called that is moved aside
            for target in ("name", "start", "end"):
                clash = next((c for c in frames[n].columns if c == target and ren.get(c) != target and c not in ren), None)
                if clash:
                    ren[clash] = f"{clash}_original"
            external[n] = spec
        elif k == "events":
            a, b = t["start_end"]
            text = answers.get(f"event_text:{n}") or (t["word_columns"] or [None])[0]
            ek = answers.get(f"event_kind:{n}") or "internal"
            for i, row in df.reset_index(drop=True).iterrows():
                ents = [f"{lk['right_column']}:{row[lk['left_column']]}" for lk in mine if pd.notna(row[lk["left_column"]])
                        and str(row[lk["left_column"]]) != ""]
                details = {c: (None if pd.isna(row[c]) else row[c]) for c in df.columns if c not in (a, b, text)}
                if not ents:
                    skipped.append({"table": n, "row": i + 2, "reason": "no column of this row names a group in the data"})
                    continue
                events.append({"id": f"ev_{n}_{i + 1}", "kind": ek, "start": str(pd.to_datetime(row[a]).date()),
                               "end": str(pd.to_datetime(row[b]).date()), "entities": ents,
                               "what": {lang: str(row[text])}, "details": {k2: (float(v) if isinstance(v, (int, float)) else v)
                                                                            for k2, v in details.items() if v is not None},
                               "source": {"kind": "system_record", "ref": f"{_rel(t['path'], ws)} row {i + 2}",
                                          "note": "imported from an event table at intake; the table was confirmed, each row is to confirm"},
                               "status": "proposed"})
    every_column = list(dict.fromkeys([c for f in frames.values() for c in f.columns] + list(joined.columns)))
    names = draft.name_map([{"column": c, "name": draft.readable(c)} for c in every_column], answers)
    _name_derived(derived, names, answers)
    _name_derived_dimensions(dd_records, names, answers)
    has_visits_role = any(sp.get("role") == "visits" for sp in specs)
    has_records_role = any(sp.get("role") == "records" for sp in specs)
    records_as_visits = not has_visits_role and has_records_role
    visit_specs = [sp for sp in specs if sp.get("role") == "visits"]
    skip_conversion = False
    conversion_denominator = None
    if id_spec and visit_specs:
        # Same frames the measures will read: main table after exclusions is `joined`.
        total_frames = {**frames, main: joined}
        decision = draft.resolve_conversion_denominator(
            visit_specs, id_spec, total_frames,
            answer=answers.get("conversion_denominator"), lang=lang, all_specs=specs)
        if decision["action"] == "ask":
            # Do not write a new model.yaml; do not read any leftover model.yaml as this round's answer.
            raise _follow_up(ws, d, decision["question"], decision["message"])
        if decision["action"] == "skip":
            skip_conversion = True
        elif decision["action"] == "use":
            conversion_denominator = decision["metric_id"]
    metric_conflicts = []
    # Pass the confirmed main table explicitly; build_metrics must not infer main from spec order.
    measures, metrics, identities, by_role = draft.build_metrics(specs, id_spec, answers.get("template", "orders"), said, names,
                                                                 per_unit=per_unit, grain=d.get("grain"),
                                                                 links=links, records_as_visits=records_as_visits,
                                                                 conflicts_out=metric_conflicts, main_source=main,
                                                                 conversion_denominator=conversion_denominator,
                                                                 skip_conversion=skip_conversion)
    north_ans = answers.get("north_star")
    if north_ans in metrics:
        north = north_ans
    elif north_ans:
        # Bare column name that conflicted across tables → map to the confirmed main table's qualified id.
        main_qualified = f"{main}__{north_ans}"
        if main_qualified in metrics:
            north = main_qualified
        else:
            north = by_role.get("amount") or next(iter(metrics), None)
    else:
        north = by_role.get("amount") or next(iter(metrics), None)
    for conflict in metric_conflicts:
        col = conflict["column"]
        entries = conflict["entries"]
        tables = [e["source"] for e in entries]
        entry_ids = [e["metric_id"] for e in entries]
        both_zh = "』和『".join(tables)
        both_en = " and ".join(f"'{t}'" for t in tables)
        parts_zh = "，".join(f"{e['source']} 的叫『{e['label']['zh']}』" for e in entries)
        parts_en = ", ".join(f"the one from {e['source']} is '{e['label']['en']}'" for e in entries)
        msg_zh = f"『{col}』在『{both_zh}』里都有，而且两张表都被选来算数。两个都保留了：{parts_zh}。"
        msg_en = (f"'{col}' appears in both {both_en}, and both tables were chosen to compute numbers. "
                  f"Both are kept: {parts_en}.")
        main_src = conflict.get("main_source")
        # Split usage: name north star and 客单价 separately with the actual ids this column provides.
        north_here = north if north in entry_ids else None
        aov_num = (metrics.get("per_id") or {}).get("numerator") if "per_id" in metrics else None
        aov_here = aov_num if aov_num in entry_ids else None
        usage_zh, usage_en = [], []
        if north_here:
            usage_zh.append(f"北极星按『{north_here}』算")
            usage_en.append(f"the north star uses '{north_here}'")
        if aov_here:
            usage_zh.append(f"客单价按『{aov_here}』算")
            usage_en.append(f"average order value uses '{aov_here}'")
        if not main_src:
            msg_zh += "没有确认的主表，比率和北极星不优先任何一方。"
            msg_en += " No confirmed main table, so ratios and the north star do not prefer either side."
        elif not usage_zh:
            msg_zh += "北极星和客单价都不用这一列。"
            msg_en += " Neither the north star nor average order value uses this column."
        else:
            if main_src not in tables:
                tables_plain = "、".join(tables)
                msg_zh += f"『{col}』在 {tables_plain} 里都有，都不是主表。"
                msg_en += f" '{col}' appears in {both_en}, none of which is the main table."
            msg_zh += "。".join(usage_zh) + "。"
            msg_en += " " + "; ".join(usage_en) + "."
            # How to change: north_star is answerable; 客单价 cannot be changed at intake.
            if north_here:
                others = [i for i in entry_ids if i != north_here]
                if others:
                    msg_zh += f"要换北极星，请把 north_star 答成『{others[0]}』。"
                    msg_en += f" To switch the north star, answer north_star as '{others[0]}'."
            if aov_here:
                msg_zh += f"客单价按『{aov_here}』算，这次在采集里改不了。"
                msg_en += (f" Average order value uses '{aov_here}'; "
                           f"it cannot be changed during intake this time.")
        # Always surface both languages so the overwrite is never silent in either locale.
        # problems here are informational only: confirm still writes the workspace (see return below).
        if lang == "zh":
            problems.extend([msg_zh, msg_en])
        else:
            problems.extend([msg_en, msg_zh])

    project = {"name": _abs(mt["path"], ws).parent.name, "language": lang, "sources": sources}
    if external:
        project["external"] = external
    q = draft.closed_block(answers, d.get("quiet_weekdays", []), said, today_s)
    if q:
        project["quality"] = q
    draft._dump(ws / "project.yaml", project)
    model = {"north_star": north, "measures": measures, "metrics": metrics, "identities": identities,
             "dimensions": {x: {"label": names.get(x) or draft._as_name(x), "column": x} for x in dims},
             "priorities": draft.proposed_priorities(measures, metrics, dims, said),
             "comparisons": []}
    draft._dump(ws / "model.yaml", model)
    rules = defaults.rules()
    from .workspace import ACCEPT_ALL_CONFIRMS, threshold_from_answer
    rules["params"]["single_point_min_share"] = threshold_from_answer(answers, "single_point_share", 0.5, today_s)
    draft._dump(ws / "rules.yaml", rules)

    entities, relations = [], []
    for x in dims:
        vals = joined[x].dropna().unique()
        if len(vals) > draft.MAX_DIM_VALUES:
            continue
        for v in sorted(map(str, vals)):
            entities.append({"id": f"{x}:{v}", "type": x, "dimension": x, "key": v, "label": v, "source": {"kind": "data"}, "status": "confirmed"})
    ids = {e["id"] for e in entities}
    via_map = answers.get("_via") or {}
    for f in d["belongs_to"]:
        qid = f"belongs:{f['child']}>{f['parent']}"
        if answers.get(qid) != "yes" or f["child"] not in dims or f["parent"] not in dims:
            continue
        bulk = via_map.get(qid) == "bulk_accept" and not ACCEPT_ALL_CONFIRMS
        rel_status = "proposed" if bulk else "confirmed"
        rel_note = "accepted in bulk" if bulk else "confirmed by the user"
        for c, p in joined[[f["child"], f["parent"]]].dropna().drop_duplicates().itertuples(index=False):
            a, b = f"{f['child']}:{c}", f"{f['parent']}:{p}"
            if a in ids and b in ids:
                relations.append({"id": f"rel:{a}>{b}", "subject": a, "predicate": "belongs_to", "object": b,
                                  "source": {"kind": "data", "note": rel_note}, "status": rel_status})
    good = []
    for e in events:
        if all(x in ids for x in e["entities"]):
            good.append(e)
        else:
            skipped.append({"table": e["id"], "reason": f"names a group that is not a chosen dimension value: {e['entities']}"})
    draft._dump(ws / "world.yaml", {"entities": entities, "relations": relations, "mechanisms": [], "events": good, "actions": []})
    asked = [x["id"] for x in d["questions"]]
    record = {"date": today_s, "main": main, "kinds": kind, "unanswered_tables": unanswered,
              "links_confirmed": [f"{lk['left_table']}.{lk['left_column']}>{lk['right_table']}.{lk['right_column']}" for lk in links],
              "joins": joins, "events_imported": len(good), "events_skipped": skipped,
              "questions": len(asked), "answered": sum(1 for x in asked if x in answers),
              "order_id": id_col, "read_seq": d.get("read_seq"),
              "order_id_kept_on_unanswered_reread": bool(order_id_carried and id_col)}
    if dd_records:
        for x in dd_records:
            if x.get("adopted") and x["dimension"] in joined.columns:
                counts = joined[x["dimension"]].value_counts()
                x["rows_per_band_kept"] = {lb: int(counts.get(lb, 0)) for lb in x["labels"]}
                if x.get("key") in joined.columns:
                    orders = joined.groupby(x["dimension"])[x["key"]].nunique()
                    x["orders_per_band_kept"] = {lb: int(orders.get(lb, 0)) for lb in x["labels"]}
                x["label"] = names.get(x["dimension"])
        record["derived_dimensions"] = dd_records
    (ws / "intake.json").write_text(json.dumps({"draft": "draft.json", "answers": answers, "confirmed": record},
                                               ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    from . import explore
    return {"north_star": north, "metrics": list(metrics), "dimensions": dims, "intake": record, "problems": problems,
            "unparsed_dates": d.get("unparsed_dates", []),
            "first_run": draft.first_run(ws, north), "next": explore.next_after_intake_confirm(lang)}


def _follow_up(ws, d, q, message):
    """Questions that exist only after earlier answers: saved in draft.json (so the next confirm and the count of
    questions see them) and returned as the NeedsAnswers to raise. `q` is one question or a list."""
    qs = q if isinstance(q, list) else [q]
    ids = {x["id"] for x in qs}
    d["questions"] = [x for x in d["questions"] if x["id"] not in ids] + qs
    (ws / "draft.json").write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return NeedsAnswers(message, [x["id"] for x in qs], qs)


AGG_OPTIONS = ("additive", "distinct_count", "skip")


def _agg_qid(table: str, column: str, main: str) -> str:
    """Main-table columns use `agg:<column>`; other tables use `agg:<table>.<column>`."""
    return f"agg:{column}" if table == main else f"agg:{table}.{column}"


def _agg_evidence(df, column: str, grain: str, why: str) -> dict:
    s = df[column]
    n = len(s)
    nunique = int(s.nunique(dropna=True))
    smin, smax = (int(s.min()), int(s.max())) if n and pd.api.types.is_numeric_dtype(s) else (None, None)
    range_ratio = ((smax - smin + 1) / nunique) if nunique and smin is not None else None
    grain_en = {"per_date": "one row per date × groups", "per_event": "multiple rows per date",
                "undated": "no date column"}.get(grain, grain)
    grain_zh = {"per_date": "每个日期×分组一行", "per_event": "同一日期有多行",
                "undated": "没有日期列"}.get(grain, grain)
    return {
        "rows": n, "nunique": nunique,
        "sum": float(s.sum()) if n and pd.api.types.is_numeric_dtype(s) else None,
        "range_ratio": range_ratio, "grain": grain, "why": why,
        "grain_sentence_en": f"Table grain is {grain} ({grain_en}).",
        "grain_sentence_zh": f"表的粒度是 {grain}（{grain_zh}）。",
    }


def _needs_agg_question(cls: dict, role: str) -> bool:
    """Ask when classification is unsure, or the answered role conflicts with a sure classification."""
    if role in ("skip", "unit_price"):
        return False
    if cls.get("confidence") == "unsure":
        return True
    if cls.get("confidence") != "sure":
        return False
    if role == "records" and cls.get("additivity") == "additive":
        return True
    if role in ("amount", "profit", "cost") and cls.get("additivity") is None:
        # Shape says identifier (distinct_count candidate); amount/profit/cost would sum it.
        return True
    return False


def _apply_user_agg(sp: dict, answer: str) -> dict | None:
    """Apply a user answer to an agg: question. Returns None when the column should be skipped."""
    if answer == "skip":
        return None
    if answer == "additive":
        sp["additivity"] = "additive"
        sp["agg"] = sp.get("agg") if sp.get("agg") in ("sum", "count") else "sum"
        sp.pop("count", None)
    elif answer == "distinct_count":
        sp["additivity"] = "distinct_count"
        sp["agg"] = "count_distinct"
        if "count" not in sp:
            sp["count"] = {"column": sp.get("column")}
    else:
        raise ValueError(f"agg answer must be one of {', '.join(AGG_OPTIONS)}, not {answer!r}")
    sp["additivity_basis"] = {"by": "user", "why": f"user answered agg: {answer}"}
    return sp


def _ask_or_apply_agg(ws, d, answers, df, table, column, role, grain, links, main, lang, sp):
    """Set additivity from a prior agg: answer, from a sure classification, or raise NeedsAnswers."""
    qid = _agg_qid(table, column, main)
    if qid in answers:
        return _apply_user_agg(sp, answers[qid])
    if column not in df.columns:
        return sp
    cls = draft.classify_measure(df, column, grain, links)
    if _needs_agg_question(cls, role):
        zh = lang == "zh"
        ev = _agg_evidence(df, column, grain, cls["why"])
        where = f"「{table}」的「{column}」" if zh and table != main else (f"「{column}」" if zh else
                (f"\"{column}\" of \"{table}\"" if table != main else f"\"{column}\""))
        ask_zh = (f"{where}这一列该怎么汇总？形状上看不太确定。"
                  f"{ev['grain_sentence_zh']}行数 {ev['rows']:,}，不重复值 {ev['nunique']:,}，"
                  f"合计 {ev['sum']:,.0f}，(max−min+1)/不重复值 = {ev['range_ratio']:.2f}。"
                  f"依据：{cls['why']}")
        ask_en = (f"How should {where} be aggregated? The shape is not certain. "
                  f"{ev['grain_sentence_en']} rows={ev['rows']:,}, nunique={ev['nunique']:,}, "
                  f"sum={ev['sum']:,.0f}, (max−min+1)/nunique={ev['range_ratio']:.2f}. "
                  f"Evidence: {cls['why']}")
        opts = [
            {"value": "additive", "label": "相加（日汇总、金额）" if zh else "Add up (daily totals, amounts)"},
            {"value": "distinct_count", "label": "数不重复的值（编号、会话）" if zh else "Count distinct values (ids, sessions)"},
            {"value": "skip", "label": "忽略，不分析这一列" if zh else "Skip; do not analyse this column"},
        ]
        q = _q(qid, ask_zh, ask_en, opts, lang)
        q["evidence"] = ev
        # No suggested answer: the point of asking is that we are unsure.
        q.pop("suggested", None)
        raise _follow_up(ws, d, q, (
            f"先回答 {qid}（additive / distinct_count / skip），再运行 confirm。问题已写进 draft.json。" if zh else
            f"Answer {qid} (additive / distinct_count / skip), then run confirm again. The question is saved in draft.json."
        ))
    if cls.get("confidence") == "sure" and cls.get("additivity"):
        sp["additivity"] = cls["additivity"]
        sp["additivity_basis"] = {"by": "shape", "why": cls["why"]}
    return sp


def _pending(d, answers, kind, dims, lang):
    """The questions that only exist because of earlier answers, and have no answer yet: what a number in a second table is
    (business tables), which main-table column an outside series is compared with (series, market), and whether a group
    belongs to another when both were chosen as dimensions."""
    zh = lang == "zh"
    main, tables = d["main"], d["tables"]
    out = []
    for n, t in tables.items():
        if kind.get(n) == "business":
            for c in t["number_columns"]:
                if f"role:{n}.{c}" not in answers:
                    note = draft.ID_NEVER_ADDED[lang] if c in t["id_columns"] else ""
                    out.append({"id": f"role:{n}.{c}", "column": c, "table": n,
                                "ask": (f"「{n}」的「{c}」这一列是什么？{note}" if zh else f"What is the column \"{c}\" of \"{n}\"? {note}".strip()),
                                "options": [{"value": k, "label": v[lang]} for k, v in draft.ROLES.items()]})
            if not t["number_columns"] and f"records:{n}" not in answers:
                out.append(_q(f"records:{n}", f"「{n}」里没有可以加起来的数。每一行是一次访问或一条记录，要数行数吗？",
                              f"\"{n}\" has no number to add up. {draft.ROLES['records']['en']}. Count its rows?", ["yes", "no"], lang,
                              suggested="yes"))
        if kind.get(n) in ("series", "market") and f"market_compares:{n}" not in answers:
            out.append(_q(f"market_compares:{n}", f"如果「{n}」是行业大盘，拿它和主表的哪一列比？不是大盘就选 none。",
                          f"If \"{n}\" is a market benchmark, which main-table column does it compare with? none if it is not one.",
                          ["none", *tables[main]["number_columns"]], lang, suggested="none"))
    for f in d["belongs_to"]:
        qid = f"belongs:{f['child']}>{f['parent']}"
        if qid not in answers and f["child"] in dims and f["parent"] in dims:
            out.append({"id": qid, "ask": (f"数据里每个「{f['child']}」只出现在一个「{f['parent']}」下面。它是不是属于那个「{f['parent']}」？" if zh else
                                           f"Every \"{f['child']}\" appears under exactly one \"{f['parent']}\". Does it belong to that \"{f['parent']}\"?"),
                        "options": ["yes", "no"]})
    return out


def _ask_calendar_name_column(ws, d, table, t, lang):
    """Ask again when a table is chosen as calendar but has no name-like (text/category/unique) column."""
    zh = lang == "zh"
    q = _q(
        f"event_text:{table}",
        f"「{table}」被选成节假日日历，但没有名称类列（文本/类别）。节假日日历需要名称列、开始日期列和结束日期列。"
        f"请改用途（kind:{table}），或换一张带名称列的表。",
        f"Table \"{table}\" was chosen as a holiday calendar, but it has no name-like (text/category) column. "
        f"A holiday calendar needs a name column, a start date column, and an end date column. "
        f"Please change the table's role (kind:{table}), or use a table that has a name column.",
        [{"value": "none", "label": "没有名称列" if zh else "No name column available"}],
        lang,
    )
    msg = (f"「{table}」被选成节假日日历，但没有名称列。请回答 {q['id']}，或改用途（kind:{table}），再运行 confirm。"
           f"问题已写进 draft.json。" if zh else
           f"Table \"{table}\" was chosen as a holiday calendar, but it has no name column. "
           f"Answer {q['id']}, or change the table's role (kind:{table}), then run confirm again. "
           f"The questions are saved in draft.json.")
    return _follow_up(ws, d, q, msg)


def _ask_calendar_columns(ws, d, table, t, lang, reason_zh="", reason_en=""):
    """Ask which columns are the start and end dates when a table is chosen as calendar but its shape is not a clear
    start–end pair and not a one-row-per-day name calendar. Questions are written into draft.json via NeedsAnswers.

    New answer keys: calendar_start:<table>, calendar_end:<table>. The user may also change kind:<table> instead.
    Optional reason_* explains a failed re-read (for example start after end on a row).
    """
    zh = lang == "zh"
    date_cols = t.get("date_columns") or []
    reason_zh = reason_zh or ""
    reason_en = reason_en or ""
    qs = []
    if not date_cols:
        qs.append(_q(
            f"calendar_start:{table}",
            f"「{table}」被选成节假日日历，但这张表没有日期列。{reason_zh}节假日日历需要名称列、开始日期列和结束日期列。"
            f"请补充开始日期列，或重新选择这张表的用途（kind:{table}）。",
            f"Table \"{table}\" was chosen as a holiday calendar, but it has no date columns. {reason_en}"
            f"A holiday calendar needs a name column, a start date column, and an end date column. "
            f"Please add a start date column, or choose a different role for this table (kind:{table}).",
            [{"value": "none", "label": "没有开始日期列" if zh else "No start date column available"}],
            lang,
        ))
    else:
        # One date plus a measure/number, or two+ dates not in start<=end order: ask which columns to use.
        joined = "、".join(date_cols) if zh else ", ".join(date_cols)
        extra_zh = (
            f"这张表除了日期还有数字列，不能按「一行一天」自动读取。" if (t.get("number_columns") or t.get("measure_columns"))
            and len(date_cols) == 1 else ""
        )
        extra_en = (
            " This table also has numeric columns, so it cannot be read automatically as one row per day."
            if (t.get("number_columns") or t.get("measure_columns")) and len(date_cols) == 1 else ""
        )
        # When only one date column is listed, picking it for both start and end means one row per day — label that.
        def _date_opt(c):
            if len(date_cols) == 1:
                return {
                    "value": c,
                    "label": (f"{c}（一行一天：起止同一列）" if zh else
                              f"{c} (one row per day: start and end are this column)"),
                }
            return {"value": c, "label": c}

        qs.append(_q(
            f"calendar_start:{table}",
            f"「{table}」被选成节假日日历，但看不出哪一列是开始日期、哪一列是结束日期。{extra_zh}{reason_zh}"
            f"节假日日历需要名称列、开始日期列和结束日期列。请选择开始日期列，或改用途（kind:{table}）。"
            f"可选的日期列：{joined}。",
            f"Table \"{table}\" was chosen as a holiday calendar, but it is not clear which column is the start date "
            f"and which is the end date.{extra_en} {reason_en}"
            f"A holiday calendar needs a name column, a start date column, "
            f"and an end date column. Please choose the start date column, or change the table's role (kind:{table}). "
            f"Available date columns: {joined}.",
            [_date_opt(c) for c in date_cols],
            lang,
        ))
        end_hint_zh = ("若与开始日期选同一列，按一行一天读取。" if len(date_cols) == 1 else "")
        end_hint_en = (" Choosing the same column as start reads the table as one row per day."
                       if len(date_cols) == 1 else "")
        qs.append(_q(
            f"calendar_end:{table}",
            f"请选择「{table}」的结束日期列。{end_hint_zh}可选的日期列：{joined}。",
            f"Please choose the end date column for \"{table}\".{end_hint_en} Available date columns: {joined}.",
            [_date_opt(c) for c in date_cols],
            lang,
        ))
    ids = ", ".join(q["id"] for q in qs)
    if reason_zh or reason_en:
        msg = (f"「{table}」的节假日日历起止列需要重新确认。{reason_zh}请回答 {ids}，或改用途（kind:{table}），再运行 confirm。"
               f"问题已写进 draft.json。" if zh else
               f"The holiday calendar date columns for \"{table}\" need to be confirmed again. {reason_en} "
               f"Answer {ids}, or change the table's role (kind:{table}), then run confirm again. "
               f"The questions are saved in draft.json.")
    else:
        msg = (f"「{table}」被选成节假日日历，但无法确定日期列。请回答 {ids}，或改用途（kind:{table}），再运行 confirm。"
               f"问题已写进 draft.json。" if zh else
               f"Table \"{table}\" was chosen as a holiday calendar, but the date columns could not be determined. "
               f"Answer {ids}, or change the table's role (kind:{table}), then run confirm again. "
               f"The questions are saved in draft.json.")
    return _follow_up(ws, d, qs, msg)


def _ask_join_kind(table, answered, main, lang):
    """A table the main table reaches by a confirmed key link gives its columns to the main table's rows, so it cannot be
    an event list or an outside series. The answer is asked again with the two kinds that fit; "business" is the one for a
    table that is also counted (a sessions table: the channel of an order, and the number of visits)."""
    zh = lang == "zh"
    return _q(f"kind:{table}",
              f"「{main}」通过一条你确认过的编号链接连到了「{table}」，所以「{table}」会把自己的列借给「{main}」的每一行。你把它答成了「{answered}」，这样对不上。它是哪一种？",
              f"\"{main}\" points at \"{table}\" through a link you confirmed, so \"{table}\" lends its columns to every row of \"{main}\". "
              f"You answered \"{answered}\", which does not fit. Which is it?",
              [{"value": "lookup", "label": "只是查找表：只借列给主表（比如商品名称）" if zh else "only a lookup: it lends columns to the main table (a product name)"},
               {"value": "business", "label": "查找表，同时也要拿来数个数（比如每行是一次访问，要数访问量）" if zh else
                "a lookup that is also counted (each row is a visit, and the visits are to be counted)"}],
              lang, suggested="lookup")


def _ask_reversal_values(ws, d, column, joined, lang):
    zh = lang == "zh"
    vals = sorted(str(v) for v in joined[column].dropna().unique())
    q = _q(f"reversal_values:{column}", f"「{column}」的哪些取值表示这一行是被取消、退款或作废的？这些行会从所有数字里去掉。",
           f"Which values of \"{column}\" mean the row was cancelled, refunded or voided? Those rows are left out of every number.",
           [{"value": v, "label": v} for v in vals], lang)
    q["multi"] = True
    return _follow_up(ws, d, q, (f"先回答「{column}」的哪些取值算取消（{q['id']}），再运行 confirm。问题已写进 draft.json。" if zh else
                                 f"Answer which values of \"{column}\" mean cancelled ({q['id']}), then run confirm again. The question is saved in draft.json."))


def _ask_times(ws, d, price, joined, lang):
    zh = lang == "zh"
    wholes = [c for c in joined.columns if pd.api.types.is_integer_dtype(joined[c]) and not pd.api.types.is_bool_dtype(joined[c])
              and c not in d["tables"][d["main"]]["id_columns"] and joined[c].nunique() >= _param("intake_measure_min_distinct")]
    q = _q("unit_price_times", f"「{price}」是单价，要乘以哪一列才是金额？（sum_columns = 之前选的两列之和）",
           f"\"{price}\" is a unit price. Which column does it multiply to give an amount? (sum_columns = the sum picked earlier)",
           ["sum_columns", *wholes], lang)
    return _follow_up(ws, d, q, (f"「{price}」是单价，但没说它乘以哪一列（unit_price_times）：单价不乘数量不是金额。回答后再运行 confirm。" if zh else
                                 f"\"{price}\" is a unit price, but the column it multiplies was not named (unit_price_times): a unit price is multiplied by a "
                                 "quantity, never added up. Answer it and run confirm again."))


def _main_roles(ws, d, answers, main, joined, price_col, per_unit, derived_names, lang):
    """{column: role} for the numbers of the main table that are analysed.

    A column is analysed when the user selected it (measure_columns) or answered the old per-column question
    (role:<column>). Its role is the old answer, else the answer to measure_roles, else obvious and not asked: a quantity
    that is part of a sum, or the quantity a unit price multiplies. A unit price itself is never added up. A selected
    column with no role raises the follow-up measure_roles for those columns only."""
    legacy = {k[5:]: v for k, v in answers.items() if k.startswith("role:") and "." not in k}
    if "measure_columns" not in {q["id"] for q in d["questions"]}:
        # a draft written when every number column had its own question: all of them must be answered
        old = [q["column"] for q in d["questions"] if q["id"].startswith("role:") and q.get("table") == main
               and q["column"] in joined.columns and f"role:{q['column']}" not in answers]
        if old:
            raise ValueError(f"answer what these columns are first: {', '.join(old)}")
    elif "measure_columns" not in answers and not legacy:
        raise ValueError("answer 'measure_columns' first: which of the numbers do you want to analyse (an empty list is an answer)")
    chosen = [c for c in (answers.get("measure_columns") or []) if c in joined.columns]
    chosen += [c for c in legacy if c in joined.columns and c not in chosen]
    given = answers.get("measure_roles") or {}
    parts = answers.get("sum_columns") or []
    parts = [c for c in (parts if isinstance(parts, list) else [parts]) if c != "none"]
    selected = set(answers.get("measure_columns") or [])
    source = per_unit["quantity_source"] if per_unit and per_unit["quantity_source"] in joined.columns \
        and per_unit["quantity_source"] not in derived_names else None
    roles, missing = {}, []
    for c in dict.fromkeys([*chosen, *([source] if source else [])]):
        if c == price_col or legacy.get(c) == "unit_price":
            roles[c] = "skip"
        elif (c == source or c in parts and c in selected) and legacy.get(c, given.get(c, "skip")) == "skip":
            roles[c] = "quantity"
        elif c in legacy:
            roles[c] = legacy[c]
        elif c in given:
            roles[c] = given[c]
        else:
            missing.append(c)
    if missing:
        zh = lang == "zh"
        by = {p["column"]: p for p in d.get("joined_profile", [])}
        q = _q("measure_roles", "你选的这几列分别是什么？每一列选一项：" + "、".join(missing) + "。" + draft.ID_NEVER_ADDED["zh"],
               "What is each of the numbers you selected? Pick one for each column: " + ", ".join(missing) + ". " + draft.ID_NEVER_ADDED["en"],
               [{"value": k, "label": v[lang]} for k, v in draft.ROLES.items()], lang, columns=missing,
               examples={c: by[c]["examples"][:3] for c in missing if c in by})
        raise _follow_up(ws, d, q, (f"先回答这几列分别是什么（measure_roles）：{', '.join(missing)}。答案写成 {{列名: 选项}}，再运行 confirm。" if zh else
                                    f"Answer what these columns are (measure_roles): {', '.join(missing)}. Give the answer as {{column: option}}, then run confirm again."))
    return roles


class _NeedsTimes(ValueError):
    """A unit price was named but not the column it multiplies."""

    def __init__(self, price):
        super().__init__(f"'{price}' is a unit price, but the column it multiplies was not named (unit_price_times): a unit price on its own is not an amount")
        self.price = price


def _short_name(a, b, taken):
    """An id for a sum of two columns from the words their names end with ("stays_in_weekend_nights" and
    "stays_in_week_nights" -> "nights"), or None when they share no closing word or the id is already a column.
    A name made of the user's own words, not a statement about what the sum means."""
    ta, tb = a.split("_"), b.split("_")
    k = 0
    while k < min(len(ta), len(tb)) and ta[-1 - k] == tb[-1 - k]:
        k += 1
    name = "_".join(ta[len(ta) - k:]) if k else ""
    return name if name.isidentifier() and name not in taken and name not in (a, b) else None


def _name_derived(derived, names, answers):
    """Labels for derived columns, added to `names` in order (a later one may use an earlier one): "A + B" and "A × (B)".
    Chinese uses full-width punctuation. A name the person gave ("name:<id>") stays."""
    for sp in derived:
        given = answers.get(f"name:{sp['name']}")
        if given:
            names[sp["name"]] = draft._as_name(given)
            continue
        a, b = (names.get(c) or draft.readable(c) for c in sp["columns"])
        if sp["op"] == "add":
            names[sp["name"]] = {"zh": f"{a['zh']}＋{b['zh']}", "en": f"{a['en']} + {b['en']}"}
        elif sp["op"] == "mul":
            names[sp["name"]] = {"zh": f"{a['zh']}×（{b['zh']}）" if "＋" in b["zh"] else f"{a['zh']}×{b['zh']}",
                                 "en": f"{a['en']} × ({b['en']})" if " + " in b["en"] else f"{a['en']} × {b['en']}"}
        else:
            names[sp["name"]] = {"zh": f"{a['zh']}－{b['zh']}", "en": f"{a['en']} - {b['en']}"}


def _derived_specs(answers, main_df, joined):
    """derive_columns from the answers: a sum of two columns, and a unit price times a quantity. Returns
    (specs, the unit price column or None, {'amount', 'quantity', 'quantity_source'} for the average price per unit or None)."""
    specs, price, per_unit = [], answers.get("unit_price"), None
    if price in (None, "none"):
        price = next((k[5:] for k, v in answers.items() if k.startswith("role:") and v == "unit_price"), None)
    pair = answers.get("sum_columns") or []
    pair = pair if isinstance(pair, list) else [pair]
    pair = [c for c in pair if c != "none"]
    if pair and len(pair) != 2:
        raise ValueError(f"sum_columns takes exactly two columns, got {len(pair)}: {pair}")
    sum_name = None
    if pair:
        sum_name = _short_name(pair[0], pair[1], set(joined.columns)) or f"{pair[0]}_plus_{pair[1]}"
        specs.append({"name": sum_name, "op": "add", "columns": pair})
    if price:
        if answers.get(f"role:{price}") not in (None, "skip", "unit_price"):
            raise ValueError(f"'{price}' was named a unit price, so it cannot be 'money in' as well: it is multiplied by a quantity, never added up "
                             "(adding up rates gives a meaningless number)")
        times = answers.get("unit_price_times")
        if times in (None, "none"):
            raise _NeedsTimes(price)
        if times == "sum_columns":
            if not sum_name:
                raise ValueError("unit_price_times is sum_columns, but no two columns were given in sum_columns")
            times = sum_name
        amount = f"{price}_x_{times}"
        specs.append({"name": amount, "op": "mul", "columns": [price, times]})
        per_unit = {"amount": amount, "quantity": times, "quantity_source": times, "price": price}
    for sp in specs:
        for c in sp["columns"]:
            if c not in main_df.columns and c not in {x["name"] for x in specs}:
                raise ValueError(f"derived column '{sp['name']}' needs '{c}', which is not a column of the main table")
    return specs, price, per_unit


def _confirm_other_main(ws, d, chosen, answers, today):
    """The user chose a main table other than the suggested one. Read the tables again for that table, keep the answers
    that still fit the new questions, and either confirm or say which questions only exist now."""
    files = [_abs(t["path"], ws) for t in d["tables"].values()]
    new = _derive(files, ws, d["language"], chosen)
    new["main_changed_from"] = d["main"]
    (ws / "draft.json").write_text(json.dumps(new, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    asked_before = {q["id"] for q in d["questions"]}
    fit = {}
    for q in new["questions"]:
        if q["id"] not in answers:
            continue
        vals = [o["value"] if isinstance(o, dict) else o for o in q["options"]]
        v = answers[q["id"]]
        if not vals or all(x in vals for x in (v if isinstance(v, list) else [v])):
            fit[q["id"]] = v
    fresh = [q for q in new["questions"] if q["id"] not in fit and q["id"].startswith(("kind:", "link:", "role:", "measure_columns", "order_id"))
             and (q["id"] not in asked_before or q["id"] in answers)]
    stale = [q for q in fresh if q["id"].startswith("link:") and q.get("suggested") != "yes" and q["id"] not in answers]
    fresh = [q for q in fresh if q not in stale]
    rest = {k: v for k, v in answers.items() if k not in {q["id"] for q in new["questions"]} or k in fit}
    rest["main_table"] = chosen
    if fresh:
        ids = [q["id"] for q in fresh]
        raise NeedsAnswers(f"the main table is now '{chosen}' (it was '{d['main']}'). {len(ids)} questions are new or no longer fit your earlier "
                           f"answers: {', '.join(ids)}. They are saved in draft.json; answer them and run confirm again.", ids, fresh)
    return confirm(ws, rest, today)


# ---------------------------------------------------------------- propose

def _norm(text: str) -> str:
    """Whitespace, line breaks and Markdown emphasis are ignored; every other character must match."""
    return re.sub(r"[\s*`]+", "", text)


def quote_in(doc_text: str, quote: str, min_chars: int | None = None) -> bool:
    q = _norm(quote or "")
    n = _param("intake_quote_min_chars") if min_chars is None else min_chars
    return len(q) >= n and q in _norm(doc_text)


def propose(workspace, doc, items: list, today: dt.date | None = None) -> dict:
    """Record mechanisms and events an AI tool proposes from a document. Each needs the sentence it came from;
    a sentence not found in the document is refused. Accepted entries are 'from a document, to confirm'."""
    from .evolve import _next_id, _hint
    ws = Path(workspace)
    doc = Path(doc)
    text = doc.read_text(encoding="utf-8")
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8")) or {}
    ents = {e["id"] for e in world.get("entities", [])}
    today_s = (today or dt.date.today()).isoformat()
    accepted, rejected = [], []
    min_chars = _param("intake_quote_min_chars", ws)
    for it in items:
        kind = it.get("type")
        entry = dict(it.get("entry") or {})
        why = None
        if kind not in ("mechanism", "event"):
            why = "type must be mechanism or event"
        elif not quote_in(text, it.get("quote", ""), min_chars):
            why = "the quote is not in the document (whitespace aside, it must match word for word)" \
                if len(_norm(it.get("quote", ""))) >= min_chars else f"the quote is shorter than {min_chars} characters"
        elif not entry.get("entities"):
            why = "say which groups it touches (entities)"
        elif [x for x in entry["entities"] if x not in ents]:
            why = f"unknown entities: {[x for x in entry['entities'] if x not in ents]}"
        elif kind == "event" and not entry.get("start"):
            why = "an event needs a start date"
        elif kind == "mechanism" and not entry.get("claim"):
            why = "a mechanism needs a claim"
        elif kind == "event" and not entry.get("what"):
            why = "an event needs a what"
        if why:
            rejected.append({"quote": it.get("quote"), "type": kind, "reason": why})
            continue
        bucket = world.setdefault("mechanisms" if kind == "mechanism" else "events", [])
        entry["id"] = entry.get("id") or _next_id({x["id"] for x in bucket}, "mech" if kind == "mechanism" else "ev", _hint(entry))
        entry.pop("hint", None)
        if kind == "event":
            entry.setdefault("kind", "internal")
        entry["source"] = {"kind": "document", "ref": os.path.relpath(doc.resolve(), ws.resolve()), "quote": it["quote"], "date": today_s,
                           "note": "proposed by the user's AI tool after reading the document"}
        entry["status"] = "proposed"
        bucket.append(entry)
        accepted.append({"id": entry["id"], "type": kind, "quote": it["quote"]})
    draft._dump(ws / "world.yaml", world)
    with open(ws / "proposals.jsonl", "a", encoding="utf-8") as f:
        at = today.isoformat() if today else dt.datetime.now().isoformat(timespec="seconds")
        f.write(json.dumps({"at": at, "doc": os.path.relpath(doc.resolve(), ws.resolve()),
                            "accepted": accepted, "rejected": rejected}, ensure_ascii=False) + "\n")
    return {"accepted": accepted, "rejected": rejected}


# ---------------------------------------------------------------- where each part came from

def formation(workspace) -> dict:
    """Every part of the workspace grouped by where it came from: the data, the user's answers, a document,
    or nobody yet (what only a person can add)."""
    from .workspace import Workspace
    w = Workspace(workspace)
    rec = {}
    p = Path(workspace) / "intake.json"
    if p.exists():
        rec = json.loads(p.read_text(encoding="utf-8"))
    world = w.world
    by = {"from_data": [], "user_answers": [], "from_documents": [], "needs_a_person": []}
    for e in world.get("entities", []):
        if (e.get("source") or {}).get("kind") == "data":
            by["from_data"].append({"kind": "entity", "id": e["id"]})
    for r in world.get("relations", []):
        by["from_data"].append({"kind": "relation", "id": r["id"], "confirmed_by_user": True})
    for name, m in w.metrics.items():
        k = (m.get("source") or {}).get("kind")
        by["from_data" if k == "formula" else "user_answers"].append({"kind": "metric", "id": name, "via": k})
    for i in w.model.get("identities", []):
        by["from_data"].append({"kind": "identity", "id": i["id"], "via": "formula"})
    for name, s in w.sources.specs.items():
        if s.get("type") == "join":
            by["from_data"].append({"kind": "lookup", "id": name, "joins": [j["source"] for j in s["joins"]]})
    for name, s in w.external.specs.items():
        by["from_data"].append({"kind": f"outside_{s.get('role')}", "id": name})
    for k in ("events", "mechanisms", "actions"):
        for x in world.get(k, []):
            src = (x.get("source") or {}).get("kind")
            item = {"kind": k[:-1], "id": x["id"], "status": x.get("status"), "source": x.get("source", {}).get("ref")}
            if src == "document":
                by["from_documents"].append({**item, "quote": x["source"].get("quote")})
            elif src == "system_record" and "intake" in (x["source"].get("note") or ""):
                by["from_data"].append(item)
            elif src == "user":
                by["user_answers"].append(item)
            else:
                by["from_data" if src in ("data", "system_record") else "user_answers"].append(item)
    ans = rec.get("answers") or {}
    for qid, v in ans.items():
        by["user_answers"].append({"kind": "answer", "id": qid, "answer": v})
    # What tables cannot show. Mechanisms are always listed: a document may give some, but why a group is
    # naturally different (a commission, a cheaper category) is mostly in people's heads.
    confirmed_mech = [x for x in world.get("mechanisms", []) if x.get("status") == "confirmed"]
    by["needs_a_person"].append({"kind": "mechanism", "reason": "mechanisms", "have": len(world.get("mechanisms", [])),
                                 "confirmed": len(confirmed_mech)})
    if not world.get("actions"):
        by["needs_a_person"].append({"kind": "action", "reason": "actions"})
    pr = w.model.get("priorities") or {}
    if not any(x.get("status") == "confirmed" for x in pr.values()):
        by["needs_a_person"].append({"kind": "priority", "reason": "priorities"})
    if not w.model.get("comparisons"):
        by["needs_a_person"].append({"kind": "comparison", "reason": "comparisons"})
    if not w.model.get("pvm"):
        by["needs_a_person"].append({"kind": "pvm", "reason": "pvm"})
    if all(str(e.get("label")) == str(e.get("key")) for e in world.get("entities", [])):
        by["needs_a_person"].append({"kind": "labels", "reason": "labels"})
    pending = [x for x in world.get("events", []) + world.get("mechanisms", []) if x.get("status") == "proposed"]
    return {"counts": {k: len(v) for k, v in by.items()}, "items": by, "pending_confirmation": [x["id"] for x in pending],
            "intake": rec.get("confirmed")}
