"""Intake: from a folder of tables (and the shop's documents) to a workspace, built from the caller's own answers.

What it reads is the data, never what a column is called, and it decides nothing. For each table it lists what can be
counted (rows, columns with their raw type, filled and empty cells, distinct values, smallest and largest value, samples).
Between tables it lists which columns share values, as raw counts (how many rows find a match, how many keys repeat).
No table is picked as the main one, no kind is suggested, no link is hidden or marked yes or no: those are the caller's
answers, and a missing answer is only named.

Documents are read by the user's AI tool, not by this script (a script reading prose would be guessing). The tool proposes
mechanisms and events with the sentence they came from; propose records each with evidence about that sentence (whether it is
in the document, how long it is, where it sits) and marks it 'from a document, to confirm'.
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
from .sources import MISSING_TEXT, apply_derived_columns, to_dates, unparsed_dates

TABLE_SUFFIXES = (".csv", ".csv.gz", ".xlsx", ".xls")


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


def _rn(col, lang):
    """Readable name of a column, for question text (the ids keep the raw names)."""
    return draft.readable(col)[lang]


def _q(qid, zh, en, options, lang, **extra):
    return {"id": qid, "ask": zh if lang == "zh" else en, "options": options, **extra}


def _link_id(lk):
    return f"link:{lk['left_table']}.{lk['left_column']}>{lk['right_table']}.{lk['right_column']}"


def _number_columns(df) -> list:
    """Columns whose raw type is a number (a yes/no column is not one)."""
    return [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]


def _table_facts(name, path, df):
    """What can be counted about one table, and nothing else (see draft.profile)."""
    prof = draft.profile(df)
    return {"name": name, "path": str(path), "rows": prof["rows"], "duplicate_rows": prof["duplicate_rows"],
            "columns": prof["columns"]}


def _links(tables, frames):
    """Pairs of columns of two tables that share values, as raw numbers only: left_table.left_column values found among
    right_table.right_column values. coverage is the share of the left column's filled cells that find a match
    (matched_rows of rows); right_unique says whether the right column has one row per value and no gap
    (right_distinct values in right_rows filled cells). For each left column and each other table the pair with the
    highest coverage is listed (a unique right column first when coverage is equal); a pair that shares no value is not."""
    right = {}
    for t in tables.values():
        df = frames[t["name"]]
        for c in df.columns:
            s = df[c].dropna()
            right[(t["name"], c)] = (set(s.astype(str).unique()), int(s.nunique()), int(len(s)), len(s) == len(df) and s.is_unique)
    out = []
    for t in tables.values():
        df = frames[t["name"]]
        for c in df.columns:
            vc = df[c].dropna().astype(str).value_counts()
            if vc.empty:
                continue
            best = {}
            for (rt, rc), (vals, distinct, filled, unique) in right.items():
                if rt == t["name"]:
                    continue
                matched = int(vc[vc.index.isin(vals)].sum())
                if not matched:
                    continue
                cov = float(matched / vc.sum())
                cand = {"left_table": t["name"], "left_column": c, "right_table": rt, "right_column": rc,
                        "coverage": cov, "matched_rows": matched, "rows": int(vc.sum()), "right_unique": bool(unique),
                        "right_distinct": distinct, "right_rows": filled}
                if rt not in best or (cov, unique) > (best[rt]["coverage"], best[rt]["right_unique"]):
                    best[rt] = cand
            out += list(best.values())
    return out


def _chain(links, main):
    """The links that bring other tables' columns onto the main table, in the order they are applied: first the tables the
    main table points at, then the tables those point at. A table is joined once, by the first link found to it."""
    have, hops, grew = {main}, [], True
    while grew:
        grew = False
        for lk in links:
            if lk["left_table"] in have and lk["right_table"] not in have:
                hops.append(lk)
                have.add(lk["right_table"])
                grew = True
    return hops


def _joined(main_df, links, frames, main):
    """The main table with the columns of every table the given links reach from it, directly or through another one.

    A column whose name the table already has is not brought in, and its name is kept in skipped_same_name. A key that
    repeats in the other table repeats the row (the row count then differs from the main table's)."""
    df, joins = main_df.copy(), []
    for lk in _chain(links, main):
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
    """For each link to a column with one row per value, from a table with more rows to one with fewer: which number
    columns of the first add up, per key, to a number column of the second. Found from the values only:
    {child, parent, child_link, parent_link, child_rows, parent_rows, sums: [{child_column, parent_column,
    parent_rows_matching, child_total, parent_total}]}, the sums ordered by parent_rows_matching, highest first. A pair is listed
    when the sum agrees on at least one of the parent's rows that have a value; the share is the evidence."""
    tol = 1e-6
    out = []
    for lk in links:
        c, p = lk["left_table"], lk["right_table"]
        ct, pt = tables[c], tables[p]
        if not (lk["right_unique"] and ct["rows"] > pt["rows"]):
            continue
        cf, pf = frames[c], frames[p]
        parent_key = pf[lk["right_column"]].astype(str)
        child_key = cf[lk["left_column"]].astype(str)
        sums = []
        for cc in _number_columns(cf):
            per = cf[cc].groupby(child_key).sum(min_count=1).reindex(parent_key.values)
            for pc in _number_columns(pf):
                have = pf[pc].notna().values
                if not have.any():
                    continue
                agree = np.isclose(per.values[have], pf[pc].values[have], rtol=tol, atol=tol)
                share = float(agree.mean())
                if share > 0:
                    sums.append({"child_column": cc, "parent_column": pc, "parent_rows_matching": share,
                                 "child_total": float(cf[cc].sum()), "parent_total": float(pf[pc].sum())})
        if sums:
            sums.sort(key=lambda x: -x["parent_rows_matching"])
            out.append({"child": c, "parent": p, "child_link": lk["left_column"], "parent_link": lk["right_column"],
                        "child_rows": ct["rows"], "parent_rows": pt["rows"], "sums": sums})
    return out


def _one_row(t, grain, lang):
    """What one row of the table is, said from the columns that never repeat and have no gap, and for a detail table how
    often the column that points at its parent repeats."""
    keys = [c["name"] for c in t["columns"] if t["rows"] and c["null_count"] == 0 and c["distinct_count"] == t["rows"]]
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
    names = list(dict.fromkeys([*([main] if main else []), *[x for g in grain for x in (g["parent"], g["child"])]]))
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


def _main_evidence(grain, lang):
    """The numbers found for each detail-and-parent pair, in words. No table is recommended."""
    zh = lang == "zh"
    text = ""
    for g in grain:
        s = g["sums"][0]
        c, p = g["child"], g["parent"]
        if zh:
            text += (f"「{c}」{g['child_rows']:,} 行，按 {g['child_link']} 把「{s['child_column']}」加起来，"
                     f"在「{p}」（{g['parent_rows']:,} 行）的 {s['parent_rows_matching']:.1%} 的行上等于「{s['parent_column']}」，"
                     f"总数分别是 {s['child_total']:,.2f} 与 {s['parent_total']:,.2f}。")
        else:
            text += (f"\"{c}\" has {g['child_rows']:,} rows; adding up \"{s['child_column']}\" per {g['child_link']} gives "
                     f"\"{s['parent_column']}\" of \"{p}\" ({g['parent_rows']:,} rows) on {s['parent_rows_matching']:.1%} of its rows; "
                     f"the totals are {s['child_total']:,.2f} and {s['parent_total']:,.2f}. ")
    return text.strip()


KINDS = {"lookup": ("查找表（一行一个编号，其余是属性）", "a lookup table (one row per key, the rest are attributes)"),
         "business": ("另一份业务数据（要拿来算数的，比如访问量；若它同时被主表按编号指向，也兼作查找表）",
                      "more business data (to compute with, e.g. visits). If the main table also points at it by key, it is the lookup of those rows too"),
         "events": ("事件记录（活动、调价之类，每行一件事、有起止日期）", "event records (campaigns, price changes: one per row, with start and end)"),
         "calendar": ("节假日日历", "a holiday calendar"),
         "series": ("外部的连续数据（天气之类）", "outside daily data (weather and the like)"),
         "market": ("行业大盘", "a market benchmark"),
         "ignore": ("不用", "not used")}

# The answers confirm reads, so a caller knows what to give; none of them is asked as a question except the first two kinds.
ANSWERS_READ = {
    "main_table": "the table to analyse (required)",
    "date_column": "the main table's date column (required)",
    "kind:<table>": "what each other table is: " + ", ".join(KINDS),
    "link:<left_table>.<left_column>><right_table>.<right_column>": "yes to join the right table onto the left one (ids are in links)",
    "dimensions": "columns to cut the numbers by",
    "measure_columns": "numbers of the main table to analyse; role:<column> (any words) names each one's role, agg:<column> its aggregation word",
    "order_id": "the column that identifies one order, or none",
    "sum_columns": "two or more columns to add into one", "unit_price": "a column multiplied by unit_price_times",
    "role:<table>.<column>, date_column:<table>": "a business table's numbers and its date column",
    "date_column:<table>, value_column:<table>": "a series or market table's date and value columns",
    "event_text:<table>, event_start:<table>, event_end:<table>": "an events table's text, start and end columns",
    "calendar_start:<table>, calendar_end:<table>, event_text:<table>": "a calendar's start (and end) dates and name",
    "exact_copies, reversal_column, reversal_values:<column>": "how exact copies and reversed rows are read",
}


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


def _is_date_series(s: pd.Series) -> bool:
    """True when every non-missing value parses as a date via to_dates (pure parsing fact, no name heuristics)."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return True
    if pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
        return False
    words = s.dropna().astype(str)
    real = words[~words.str.strip().str.lower().isin(MISSING_TEXT)].head(200)
    if not len(real):
        return False
    return bool(to_dates(real).notna().all())


def _landing_questions(ws: Path, d: dict, lang: str, frames: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Build minimal evidenced onboarding questions for continuous landing.

    Uses only raw table/column facts (no shape classification, no suggested pre-pick).
    Emits only genuinely open high-level ambiguities (at most 3-5), attaches concrete
    workspace evidence to every question, and suppresses categories previously rejected
    by the user on the same table with explicit 'suppressed by prior rejection' evidence.
    """
    from . import knowledge

    zh = lang == "zh"
    tables = d["tables"]
    main = d.get("main")
    t_names = sorted(tables.keys())
    focus = main if main in tables else (t_names[0] if len(t_names) == 1 else None)
    ev_table = focus or t_names[0]
    ev_meta = tables[ev_table]
    ev_rows = int(ev_meta.get("rows") or 0)
    mat_rel = _find_table_material(ws, ev_meta)

    def _ev(cols: list[str], matched: int, detail: str, table_name: str = ev_table, sample_rows: int = ev_rows) -> dict:
        return {
            "material": mat_rel,
            "table": table_name,
            "sample_size": int(sample_rows),
            "matched_rows": int(matched),
            "columns": list(cols),
            "detail": detail,
        }

    candidates: list[dict] = []

    if len(t_names) > 1:
        table_counts = ", ".join(
            f"{name}: {int((tables[name] or {}).get('rows') or 0)} rows"
            for name in t_names
        )
        total_rows = sum(int((tables[name] or {}).get("rows") or 0) for name in t_names)
        text = (
            f"检测到 {len(t_names)} 张表（{', '.join(t_names)}），本次分析的主分析表是哪张？"
            if zh else
            f"Found {len(t_names)} tables ({', '.join(t_names)}). Which table is the main table for this analysis?"
        )
        candidates.append({
            "id": "main_table",
            "category": "main_table",
            "table": ev_table,
            "question": text,
            "ask": text,
            "options": t_names,
            "evidence": _ev(t_names, total_rows, f"{len(t_names)} tables ({table_counts})", sample_rows=total_rows),
        })

    if focus is not None:
        mt = tables[focus]
        rows = int(mt.get("rows") or 0)
        df = frames[focus] if frames and focus in frames else draft.load_table(_abs(mt["path"], ws))[0]
        cols_meta = {c["name"]: c for c in (mt.get("columns") or []) if isinstance(c, dict) and c.get("name")}
        date_candidates: list[str] = []
        measure_candidates: list[str] = []
        dim_candidates: list[str] = []
        for col in df.columns:
            s = df[col]
            cm = cols_meta.get(col) or {}
            distinct = int(cm.get("distinct_count") or s.nunique(dropna=True))
            if _is_date_series(s):
                date_candidates.append(col)
            elif pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                if not (rows > 0 and distinct == rows and pd.api.types.is_integer_dtype(s)):
                    measure_candidates.append(col)
            else:
                if rows > 0 and 2 <= distinct < rows:
                    dim_candidates.append(col)

        def _non_null(cols: list[str]) -> int:
            return max(
                (int((cols_meta.get(c) or {}).get("non_null_count") or 0) for c in cols if c in cols_meta),
                default=rows,
            )

        if len(date_candidates) != 1:
            text = (
                f"「{focus}」有 {len(date_candidates)} 个日期列候选（{', '.join(date_candidates) or '无'}），本次分析按哪个日期列切时间？"
                if zh else
                f"Table '{focus}' has {len(date_candidates)} date column candidates ({', '.join(date_candidates) or 'none'}). Which date column should be used?"
            )
            candidates.append({
                "id": "date_column",
                "category": "date_column",
                "table": focus,
                "question": text,
                "ask": text,
                "options": date_candidates,
                "evidence": _ev(date_candidates, _non_null(date_candidates), f"{len(date_candidates)} date candidates in {focus} ({rows} rows)", table_name=focus, sample_rows=rows),
            })

        if len(measure_candidates) > 1:
            text = (
                f"「{focus}」有 {len(measure_candidates)} 个数值列（{', '.join(measure_candidates[:6])}），核心分析指标是哪一个？"
                if zh else
                f"Table '{focus}' has {len(measure_candidates)} numeric columns ({', '.join(measure_candidates[:6])}). Which metric is the primary focus?"
            )
            candidates.append({
                "id": "north_star",
                "category": "metric_definition",
                "table": focus,
                "question": text,
                "ask": text,
                "options": measure_candidates,
                "evidence": _ev(measure_candidates, _non_null(measure_candidates), f"{len(measure_candidates)} numeric columns in {focus} ({rows} rows)", table_name=focus, sample_rows=rows),
            })

        if dim_candidates:
            text = (
                f"「{focus}」有 {len(dim_candidates)} 个可切分维度候选（{', '.join(dim_candidates[:6])}），本次优先按哪些维度拆解？"
                if zh else
                f"Table '{focus}' has {len(dim_candidates)} dimension candidates ({', '.join(dim_candidates[:6])}). Which dimensions should be prioritized?"
            )
            candidates.append({
                "id": "dimensions",
                "category": "dimensions",
                "table": focus,
                "question": text,
                "ask": text,
                "options": dim_candidates,
                "evidence": _ev(dim_candidates, _non_null(dim_candidates), f"{len(dim_candidates)} dimension candidates in {focus} ({rows} rows)", table_name=focus, sample_rows=rows),
            })

    all_links = list(d.get("links") or [])
    if len(t_names) > 1 and all_links:
        link_cols = [f"{lk['left_table']}.{lk['left_column']}={lk['right_table']}.{lk['right_column']}" for lk in all_links]
        matched_lk = max((int(lk.get("matched_rows") or 0) for lk in all_links), default=0)
        text = (
            f"发现 {len(all_links)} 条候选表连接（{', '.join(link_cols[:4])}），哪些需要关联使用？"
            if zh else
            f"Found {len(all_links)} candidate table links ({', '.join(link_cols[:4])}). Which links should be joined?"
        )
        candidates.append({
            "id": "table_links",
            "category": "table_links",
            "table": ev_table,
            "question": text,
            "ask": text,
            "options": link_cols,
            "evidence": _ev(link_cols, matched_lk, f"{len(all_links)} candidate links; max matched rows={matched_lk}"),
        })

    rejected = knowledge.rejected_categories(ws, table=ev_table)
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
                "table": ev_table,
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
                "table": ev_table,
                "reason": "suppressed by prior rejection",
                "rejection_ids": rids,
            })

    return emitted, suppressed


def init(paths, workspace, lang="zh", main=None) -> dict:
    """Continuous-landing onboarding: register materials, profile tables as raw evidence, and emit minimal evidenced questions."""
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
    t_names = sorted(d["tables"].keys())
    focus = d["main"] if d.get("main") in d["tables"] else (t_names[0] if len(t_names) == 1 else None)
    d["landing"] = True
    d["materials"] = reg["materials"]
    d["questions"] = questions
    d["suppressed_questions"] = suppressed
    d["evidence"] = {
        "suppressed": suppressed,
        "materials_count": len(reg["materials"]),
        "main_table": d["main"],
        "main_rows": d["tables"][focus]["rows"] if focus else sum(t["rows"] for t in d["tables"].values()),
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
    if main is not None and main not in tables:
        raise ValueError(f"--main {main}: no table of that name; the tables are {', '.join(tables)}")
    links = _links(tables, frames)
    grain = _grain(tables, frames, links)
    zh = lang == "zh"
    options = [{"value": n, "rows": t["rows"], "number_columns": _number_columns(frames[n]),
                "columns": [{k: c[k] for k in ("name", "raw_dtype", "min", "max")} for c in t["columns"]]}
               for n, t in tables.items()]
    mq = _q("main_table", "哪一张是主表（每行一笔交易、要分析的那张）？各表的行数和各列的类型、最小值、最大值都列在选项里。",
            "Which table is the main table (one row per transaction, the one to analyse)? Every table's rows and each column's raw type, "
            "smallest and largest value are in the options.", options, lang)
    if grain:
        mq["evidence"] = _main_evidence(grain, lang)
        mq["candidates"] = _candidates(tables, grain, None, lang)
    qs = [mq]
    for t in tables.values():
        names = ", ".join(c["name"] for c in t["columns"])
        ev = f"{t['rows']:,} 行；列：{names}" if zh else f"{t['rows']:,} rows; columns: {names}"
        qs.append({"id": f"kind:{t['name']}", "ask": (f"「{t['name']}」这张表是什么？（{ev}）" if zh else f"What is the table \"{t['name']}\"? ({ev})"),
                   "options": [{"value": k, "label": v[0] if zh else v[1]} for k, v in KINDS.items()], "evidence": ev})
    return {"kind": "tables", "language": lang, "main": main, "tables": tables, "links": links, "grain": grain,
            "answers_read": ANSWERS_READ, "questions": qs}


# ---------------------------------------------------------------- confirm

def _agg_fields(answers, column):
    """How the caller wants a number aggregated: agg:<column> as written. count_distinct and count count; any other word
    is the measure's agg as given."""
    a = answers.get(f"agg:{column}")
    if a is None:
        return {}
    if a == "count_distinct":
        return {"count": {"column": column}}
    if a == "count":
        return {"count": {"column": None}}
    return {"agg": a}


def _main_roles(answers, joined):
    """{column: role} for the numbers of the main table that the caller named, in measure_columns or by a role:<column>
    answer. The role is the caller's own words (role:<column>, or measure_roles[column]), or None."""
    legacy = {k[5:]: v for k, v in answers.items() if k.startswith("role:") and "." not in k}
    given = answers.get("measure_roles") or {}
    cols = list(dict.fromkeys([*(answers.get("measure_columns") or []), *legacy]))
    missing = [c for c in cols if c not in joined.columns]
    if missing:
        raise ValueError(f"named as numbers to analyse, but the main table has no column of that name: {', '.join(map(str, missing))}")
    return {c: legacy.get(c, given.get(c)) for c in cols}


def _need(answers, key):
    value = answers.get(key)
    if value in (None, ""):
        raise ValueError(f"missing answer: {key}")
    return value


def confirm(workspace, answers: dict, today: dt.date | None = None) -> dict:
    """Build the workspace from the caller's answers. Only a missing required answer stops it, and the message names it."""
    ws = Path(workspace)
    d = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    lang, tables = d["language"], d["tables"]
    main = answers.get("main_table") or d.get("main")
    if not main:
        raise ValueError("missing answer: main_table")
    if main not in tables:
        raise ValueError(f"main_table was answered as '{main}', but there is no table of that name; the tables are {', '.join(tables)}")
    today_s = (today or dt.date.today()).isoformat()
    said = {"kind": "user", "date": today_s}
    kind = {n: (answers.get(f"kind:{n}") or "ignore") if n != main else "main" for n in tables}
    unanswered = [n for n in tables if n != main and f"kind:{n}" not in answers]
    frames = {n: draft.load_table(_abs(t["path"], ws))[0] for n, t in tables.items() if kind[n] != "ignore"}
    links = [lk for lk in d["links"] if _yes(answers, lk) and kind.get(lk["left_table"]) != "ignore"
             and kind.get(lk["right_table"]) != "ignore"]
    joined, joins = _joined(frames[main], links, frames, main)

    mt = tables[main]
    date_col = _need(answers, "date_column")
    if date_col not in joined.columns:
        raise ValueError(f"date_column was answered as '{date_col}', but the main table has no column of that name")
    derived = _derived_specs(answers, frames[main], joined)
    if derived:
        joined = apply_derived_columns(joined, derived)
    wanted = list(answers.get("dimensions") or [])
    dims = [x for x in wanted if x in joined.columns]
    problems = [(f"「{x}」不能用来切分：从主表「{main}」出发，没有一条确认过的链接能走到这一列。" if lang == "zh" else
                 f"\"{x}\" cannot be used to cut the numbers: no confirmed link leads from the main table \"{main}\" to a column of that name.")
                for x in wanted if x not in joined.columns]
    id_col = answers.get("order_id") if answers.get("order_id") not in (None, "none") else None
    if id_col and id_col not in joined.columns:
        raise ValueError(f"order_id was answered as '{id_col}', but the main table has no column of that name")
    sources, external = {}, {}
    main_src = _spec(mt, ws)
    if derived:
        main_src["derive_columns"] = list(derived)
    # nothing is removed at import: the answer is written down as given, and what depends on it reads it
    copies = answers.get("exact_copies") or {"keep": "every_row", "drop": "once"}.get(answers.get("duplicate_rows"))
    if copies:
        main_src["exact_copies"] = copies
    rc = answers.get("reversal_column")
    if rc and rc != "none":
        if rc not in joined.columns:
            raise ValueError(f"reversal_column was answered as '{rc}', but the main table has no column of that name")
        rv = _need(answers, f"reversal_values:{rc}")
        main_src["exclude_rows"] = {rc: list(rv)}
        joined = joined[~joined[rc].astype(str).isin([str(v) for v in rv])]
    if joins:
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
    if id_col and joined[id_col].notna().all() and joined[id_col].is_unique:
        sources[main]["key"] = id_col

    specs = []
    for c, r in _main_roles(answers, joined).items():
        specs.append({"column": c, "source": main, "date": date_col, "dimensions": dims,
                      **({"role": r} if r is not None else {}), **_agg_fields(answers, c)})
    for dc in derived:
        if dc["name"] not in {s["column"] for s in specs}:
            specs.append({"column": dc["name"], "source": main, "date": date_col, "dimensions": dims})
    id_spec = {"column": id_col, "source": main, "date": date_col, "dimensions": draft._additive_dims(joined, id_col, dims)} if id_col else None
    if id_spec is None and copies:
        id_spec = {"column": None, "rows_only": True, "source": main, "date": date_col, "dimensions": list(dims)}

    events, skipped = [], []
    for n, t in tables.items():
        k = kind[n]
        if k in ("main", "lookup", "ignore"):
            continue
        df = frames[n]
        mine = [lk for lk in links if lk["left_table"] == n and lk["right_column"] in dims]
        if k == "business":
            date = _need(answers, f"date_column:{n}")
            cols = {lk["right_column"]: lk["left_column"] for lk in mine}
            src = {**_spec(t, ws), "date_columns": [date]}
            lent = next((j for j in joins if j["source"] == n), None)
            if lent:
                # also the lookup of the main table's rows: its key stays, and the columns it lent are its own groups
                src["key"] = sources[n]["key"]
                cols = {**{c: c for c in lent["columns"] if c in dims}, **cols}
            sources[n] = src
            key = src["key"] if isinstance(src.get("key"), str) else None
            prefix = f"role:{n}."
            named = [k2[len(prefix):] for k2 in answers if k2.startswith(prefix)]
            absent = [c for c in named if c not in df.columns]
            if absent:
                raise ValueError(f"named as numbers to analyse in '{n}', but it has no column of that name: {', '.join(absent)}")
            for c in named:
                sp = {"column": c, "source": n, "date": date, "dimensions": list(cols),
                      "columns": {dm: lc for dm, lc in cols.items() if dm != lc}, **_agg_fields(answers, c)}
                if answers.get(prefix + c) is not None:
                    sp["role"] = answers[prefix + c]
                specs.append(sp)
            if answers.get(f"records:{n}") == "yes":
                # a list of records: the records are what is counted
                specs.append({"column": f"{n}_records", "role": "records", "source": n, "date": date, "dimensions": list(cols),
                              "columns": {dm: lc for dm, lc in cols.items() if dm != lc}, "count": {"column": key},
                              "label": {"en": f"Rows of {n}", "zh": f"「{n}」的行数"}})
        elif k in ("series", "market"):
            date, value = _need(answers, f"date_column:{n}"), _need(answers, f"value_column:{n}")
            comp = answers.get(f"market_compares:{n}")
            ext = {**_spec(t, ws), "date_columns": [date], "value": value, "date": date,
                   "role": "market" if (k == "market" or (comp and comp != "none")) else "series"}
            if ext["role"] == "market":
                ext["compares_with"] = comp if comp and comp != "none" else None
            if mine:
                ext["dimension_columns"] = {lk["right_column"]: lk["left_column"] for lk in mine}
            external[n] = ext
        elif k == "calendar":
            text, a = _need(answers, f"event_text:{n}"), _need(answers, f"calendar_start:{n}")
            b = answers.get(f"calendar_end:{n}") or a
            single_day = a == b
            if single_day:
                problems.append(draft.CALENDAR_SINGLE_DAY_PROBLEM["zh"].format(table=n, column=a))
                problems.append(draft.CALENDAR_SINGLE_DAY_PROBLEM["en"].format(table=n, column=a))
            check = draft.inspect_calendar_rows(frames[n], text, a, b)
            if check["start_after_end"]:
                problems.append(f"「{n}」有的行开始日期晚于结束日期，已按原样读入。")
                problems.append(f"Table \"{n}\": some rows have a start date after the end date; they are read as they are.")
            if check["dropped_duplicates"]:
                problems.append(draft.CALENDAR_DUP_DROPPED_PROBLEM["zh"].format(table=n, n=check["dropped_duplicates"]))
                problems.append(draft.CALENDAR_DUP_DROPPED_PROBLEM["en"].format(table=n, n=check["dropped_duplicates"]))
            if check["empty_names"]:
                problems.append(draft.CALENDAR_EMPTY_NAME_PROBLEM["zh"].format(table=n, n=check["empty_names"]))
                problems.append(draft.CALENDAR_EMPTY_NAME_PROBLEM["en"].format(table=n, n=check["empty_names"]))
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
            a, b = _need(answers, f"event_start:{n}"), _need(answers, f"event_end:{n}")
            text = _need(answers, f"event_text:{n}")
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
    names = draft.name_map(every_column, answers)
    _name_derived(derived, names, answers)
    metric_conflicts = []
    measures, metrics = draft.build_metrics(specs, id_spec, said, names, conflicts_out=metric_conflicts, main_source=main)
    north_ans = answers.get("north_star")
    if north_ans in metrics:
        north = north_ans
    elif north_ans and f"{main}__{north_ans}" in metrics:
        north = f"{main}__{north_ans}"      # a bare column name that two tables share: the main table's one
    else:
        north = next(iter(metrics), None)
    for conflict in metric_conflicts:
        col, entries = conflict["column"], conflict["entries"]
        tabs = [e["source"] for e in entries]
        parts_zh = "，".join(f"{e['source']} 的叫『{e['label']['zh']}』" for e in entries)
        parts_en = ", ".join(f"the one from {e['source']} is '{e['label']['en']}'" for e in entries)
        msg_zh = f"『{col}』在『{'』和『'.join(tabs)}』里都有，而且两张表都被选来算数。两个都保留了：{parts_zh}。"
        msg_en = (f"'{col}' appears in {' and '.join(repr(t) for t in tabs)}, and both tables were chosen to compute numbers. "
                  f"Both are kept: {parts_en}.")
        north_here = north if north in [e["metric_id"] for e in entries] else None
        if north_here:
            msg_zh += f"北极星按『{north_here}』算。"
            msg_en += f" The north star uses '{north_here}'."
            others = [e["metric_id"] for e in entries if e["metric_id"] != north_here]
            if others:
                msg_zh += f"要换北极星，请把 north_star 答成『{others[0]}』。"
                msg_en += f" To switch the north star, answer north_star as '{others[0]}'."
        problems.extend([msg_zh, msg_en] if lang == "zh" else [msg_en, msg_zh])

    project = {"name": _abs(mt["path"], ws).parent.name, "language": lang, "sources": sources}
    if external:
        project["external"] = external
    quiet = draft.quiet_weekdays(joined, date_col) if answers.get("closed_weekdays") else []
    q = draft.closed_block(answers, quiet, said, today_s)
    if q:
        project["quality"] = q
    draft._dump(ws / "project.yaml", project)
    model = {"north_star": north, "measures": measures, "metrics": metrics, "identities": [],
             "dimensions": {x: {"label": names.get(x) or draft._as_name(x), "column": x} for x in dims},
             "priorities": draft.proposed_priorities(measures, metrics, dims, said),
             "comparisons": []}
    draft._dump(ws / "model.yaml", model)
    rules = defaults.rules()
    from .workspace import threshold_from_answer
    rules["params"]["single_point_min_share"] = threshold_from_answer(answers, "single_point_share", 0.5, today_s)
    draft._dump(ws / "rules.yaml", rules)

    entities, relations = [], []
    for x in dims:
        for v in sorted(map(str, joined[x].dropna().unique())):
            entities.append({"id": f"{x}:{v}", "type": x, "dimension": x, "key": v, "label": v, "source": {"kind": "data"}, "status": "confirmed"})
    ids = {e["id"] for e in entities}
    for f in draft.belongs_to_candidates(joined, dims):
        if answers.get(f"belongs:{f['child']}>{f['parent']}") != "yes":
            continue
        for c, p in joined[[f["child"], f["parent"]]].dropna().drop_duplicates().itertuples(index=False):
            a, b = f"{f['child']}:{c}", f"{f['parent']}:{p}"
            if a in ids and b in ids:
                relations.append({"id": f"rel:{a}>{b}", "subject": a, "predicate": "belongs_to", "object": b,
                                  "source": {"kind": "data", "note": "confirmed by the user"}, "status": "confirmed"})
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
              "order_id": id_col, "read_seq": d.get("read_seq")}
    (ws / "intake.json").write_text(json.dumps({"draft": "draft.json", "answers": answers, "confirmed": record},
                                               ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    from . import explore
    return {"north_star": north, "metrics": list(metrics), "dimensions": dims, "intake": record, "problems": problems,
            "date_range": draft.available_range(ws, north) if north else None, "next": explore.next_after_intake_confirm(lang)}


def _name_derived(derived, names, answers):
    """Labels for derived columns, added to names in order (a later one may use an earlier one): "A + B + C" and "A × (B)".
    Chinese uses full-width punctuation. A name the person gave ("name:<id>") stays."""
    for sp in derived:
        given = answers.get(f"name:{sp['name']}")
        if given:
            names[sp["name"]] = draft._as_name(given)
            continue
        parts = [names.get(c) or draft.readable(c) for c in sp["columns"]]
        if sp["op"] == "add":
            names[sp["name"]] = {"zh": "＋".join(p["zh"] for p in parts), "en": " + ".join(p["en"] for p in parts)}
        else:
            a, b = parts
            names[sp["name"]] = {"zh": f"{a['zh']}×（{b['zh']}）" if "＋" in b["zh"] else f"{a['zh']}×{b['zh']}",
                                 "en": f"{a['en']} × ({b['en']})" if " + " in b["en"] else f"{a['en']} × {b['en']}"}


def _derived_specs(answers, main_df, joined):
    """derive_columns from the answers: a sum of two or more columns (sum_columns), and a unit price times a column
    (unit_price, unit_price_times). Nothing else is read from the answers; a unit price with no column named to multiply
    gives no column."""
    specs = []
    cols = answers.get("sum_columns") or []
    cols = [c for c in (cols if isinstance(cols, list) else [cols]) if c != "none"]
    sum_name = None
    if cols:
        if len(cols) < 2:
            raise ValueError(f"sum_columns takes two or more columns, got {len(cols)}: {cols}")
        sum_name = (_short_name(cols[0], cols[1], set(joined.columns)) if len(cols) == 2 else None) or "_plus_".join(cols)
        specs.append({"name": sum_name, "op": "add", "columns": cols})
    price = answers.get("unit_price")
    if price not in (None, "none"):
        times = answers.get("unit_price_times")
        if times == "sum_columns":
            if not sum_name:
                raise ValueError("unit_price_times is sum_columns, but no columns were given in sum_columns")
            times = sum_name
        if times not in (None, "none"):
            specs.append({"name": f"{price}_x_{times}", "op": "mul", "columns": [price, times]})
    for sp in specs:
        for c in sp["columns"]:
            if c not in main_df.columns and c not in {x["name"] for x in specs}:
                raise ValueError(f"derived column '{sp['name']}' needs '{c}', which is not a column of the main table")
    return specs


# ---------------------------------------------------------------- propose

def _norm(text: str) -> str:
    """Whitespace, line breaks and Markdown emphasis are ignored; every other character must match."""
    return re.sub(r"[\s*`]+", "", text)


def quote_in(doc_text: str, quote: str) -> dict:
    """Evidence about a quote: whether it is in the document (quote_found), its length once blanks and emphasis marks are
    taken out (char_len) and where it starts in the document text treated the same way (match_offset, None when not found)."""
    q = _norm(quote or "")
    at = _norm(doc_text).find(q) if q else -1
    return {"quote_found": at >= 0, "char_len": len(q), "match_offset": at if at >= 0 else None}


def propose(workspace, doc, items: list, today: dt.date | None = None) -> dict:
    """Record mechanisms and events an AI tool proposes from a document. Every item is recorded with the evidence about its
    quote (quote_found, char_len, match_offset); none is turned away for its type or its quote. An item that lacks a field
    the entry cannot do without, or names a group that is not in the data, is returned in rejected with what is missing.
    Accepted entries are 'from a document, to confirm'."""
    from .evolve import _next_id, _hint
    ws = Path(workspace)
    doc = Path(doc)
    text = doc.read_text(encoding="utf-8")
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8")) or {}
    ents = {e["id"] for e in world.get("entities", [])}
    today_s = (today or dt.date.today()).isoformat()
    accepted, rejected = [], []
    for it in items:
        kind = it.get("type")
        entry = dict(it.get("entry") or {})
        ev = quote_in(text, it.get("quote", ""))
        need = ["entities"] if not entry.get("entities") else []
        need += [f for f in (("start", "what") if kind == "event" else ("claim",)) if not entry.get(f)]
        unknown = [x for x in entry.get("entities") or [] if x not in ents]
        why = ("missing: " + ", ".join(need)) if need else (f"unknown entities: {unknown}" if unknown else None)
        if why:
            rejected.append({"quote": it.get("quote"), "type": kind, "reason": why, **ev})
            continue
        bucket = world.setdefault("events" if kind == "event" else "mechanisms", [])
        entry["id"] = entry.get("id") or _next_id({x["id"] for x in bucket}, "ev" if kind == "event" else "mech", _hint(entry))
        entry.pop("hint", None)
        if kind == "event":
            entry.setdefault("kind", "internal")
        entry["source"] = {"kind": "document", "ref": os.path.relpath(doc.resolve(), ws.resolve()), "quote": it.get("quote", ""), "date": today_s,
                           "note": "proposed by the user's AI tool after reading the document", **ev}
        entry["status"] = "proposed"
        bucket.append(entry)
        accepted.append({"id": entry["id"], "type": kind, "quote": it.get("quote", ""), **ev})
    draft._dump(ws / "world.yaml", world)
    with open(ws / "proposals.jsonl", "a", encoding="utf-8") as f:
        at = today.isoformat() if today else dt.datetime.now().isoformat(timespec="seconds")
        f.write(json.dumps({"at": at, "doc": os.path.relpath(doc.resolve(), ws.resolve()),
                            "accepted": accepted, "rejected": rejected}, ensure_ascii=False) + "\n")
    return {"accepted": accepted, "rejected": rejected}


# ---------------------------------------------------------------- where each part came from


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
