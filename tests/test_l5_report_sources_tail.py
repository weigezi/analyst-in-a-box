"""L5: new-route report sources, knowledge-archive sources, and high-cardinality display merge.

Neutral fictional orders only. Tests read record fields and workspace markers; they do not
use git history. Display merge never changes record.json numbers.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pandas as pd
import yaml

from aib import followup, report
from aib.defaults import rules as default_rules
from aib.run import run, write_run_outputs
from aib.workspace import Workspace

TODAY = "2026-12-22"
CONFIRM_QUOTE = "west only, confirmed in these words"
QUOTE_WITH_CHECKED = "please keep west; I already 核对过 the extract"
CUR = ["2026-10-01", "2026-10-07"]
BASE = ["2026-09-01", "2026-09-07"]

ZH_CONFIRMED = "你确认过，AI 记录"
EN_CONFIRMED = "You confirmed this (recorded by AI)"
ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
ZH_STATED = "题目里写明的"
EN_STATED = "Stated in the question"
ZH_DRILL = "下钻条件，来自上一轮"
EN_DRILL = "Drill-down condition from the previous run"
ZH_INFERRED = "数据推断（待确认）"
EN_INFERRED = "Inferred from data (unconfirmed)"
ZH_MATERIAL = "材料/SQL 提取（出处："
EN_MATERIAL = "Extracted from material/SQL (source:"
ZH_FAILED = "没能复算，猜的项影响多大不知道"
EN_FAILED = "The second calculation could not be run, so how much the guessed items matter is unknown"
ZH_EMPTY_BASE = "基期没有数据"
EN_EMPTY_BASE = "The base period has no data"
ZH_WITH = "按现在的设定"
EN_WITH = "Under the current settings"
ZH_WITHOUT = "去掉 AI 猜的项之后"
EN_WITHOUT = "After dropping the AI-guessed items"
ZH_CHECKED = "核对过"
ZH_LOOKED = "看过"
EN_CHECKED = "were all checked"
EN_LOOKED = "looked at"
ZH_OTHER = "其他（合并"
EN_OTHER = "Other ("
KEEP_N = 15
NEW_ROUTE_SHOW_CAP = 20
ANY_SHOW_CAP = 50

EN_LABELS = (EN_CONFIRMED, EN_GUESS, EN_STATED, EN_DRILL, EN_INFERRED, EN_MATERIAL, EN_FAILED, EN_EMPTY_BASE, EN_WITH, EN_WITHOUT)
ZH_LABELS = (ZH_CONFIRMED, ZH_GUESS, ZH_STATED, ZH_DRILL, ZH_INFERRED, ZH_MATERIAL, ZH_FAILED, ZH_EMPTY_BASE, ZH_WITH, ZH_WITHOUT)


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _jump_rows(*, days=7):
    rows = []
    for month, current in (("2026-09", False), ("2026-10", True)):
        for day in range(1, days + 1):
            for region in ("east", "west", "north", "south"):
                for channel in ("app", "web"):
                    amt = 10
                    qty = 2
                    if current and region == "west" and channel == "app":
                        amt = 40
                    elif current:
                        amt = 12
                    rows.append({
                        "day": f"{month}-{day:02d}",
                        "region": region,
                        "channel": channel,
                        "amount": amt,
                        "qty": qty,
                    })
    return pd.DataFrame(rows)


def _city_rows(n_cities: int, *, days=7, ratio=False):
    rows = []
    for month, current in (("2026-09", False), ("2026-10", True)):
        for day in range(1, days + 1):
            for i in range(n_cities):
                city = f"c{i:02d}"
                qty = 4 + (i % 5)
                if ratio:
                    # Distinct rates so summing group rates is not the pooled rate.
                    rate = 2.0 + i * 0.25
                    amount = qty * (rate + (1.5 if current and i < 8 else 0.2 if current else 0.0))
                else:
                    amount = 8 + i
                    if current:
                        amount += 20 - i * 0.2
                rows.append({
                    "day": f"{month}-{day:02d}",
                    "region": "east" if i % 2 == 0 else "west",
                    "city_code": city,
                    "amount": amount,
                    "qty": qty,
                })
    return pd.DataFrame(rows)


def _write_ws(root: Path, *, marker: str | None, dims=("region", "channel"), df=None, ratio=False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    frame = df if df is not None else _jump_rows()
    frame.to_csv(root / "orders.csv", index=False)
    dim_spec = {}
    for dim in dims:
        dim_spec[dim] = {"label": dim.replace("_", " ").title(), "column": dim}
    measures = {
        "amount_m": {
            "source": "orders", "agg": "sum", "column": "amount", "date": "day",
            "dimensions": list(dims),
        },
    }
    metrics = {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}}
    if ratio or "qty" in frame.columns:
        measures["qty_m"] = {
            "source": "orders", "agg": "sum", "column": "qty", "date": "day",
            "dimensions": list(dims),
        }
        metrics["qty"] = {"label": "Qty", "measure": "qty_m", "unit": "count"}
        metrics["aov"] = {
            "label": "Amount per qty", "kind": "ratio",
            "numerator": "amount", "denominator": "qty", "unit": "currency",
        }
    _dump(root / "project.yaml", {
        "name": "neutral-orders",
        "language": "en",
        "sources": {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", {
        "north_star": "amount",
        "measures": measures,
        "metrics": metrics,
        "dimensions": dim_spec,
        "priorities": {},
        "comparisons": [],
        "scopes": {},
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    if marker == "new_route":
        (root / "new_route.json").write_text(json.dumps({"route": "new", "created": TODAY}), encoding="utf-8")
    elif marker == "landing":
        (root / "landing.json").write_text(json.dumps({"route": "landing", "created": TODAY}), encoding="utf-8")
    return root


def _add_scope(root: Path, entry: dict, quote: str = CONFIRM_QUOTE) -> None:
    from aib import evolve
    import datetime as dt
    evolve.apply(root, {"type": "add_scope", "quote": quote, "entry": entry}, today=dt.date(2026, 12, 22))


def _write_model_scope(root: Path, sid: str, body: dict) -> None:
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model.setdefault("scopes", {})[sid] = body
    _dump(root / "model.yaml", model)


def _cfg(**extra) -> dict:
    cfg = {"metric": "amount", "current": list(CUR), "base": list(BASE), "dimensions": ["channel", "region"]}
    cfg.update(extra)
    return cfg


def _run(root: Path, out: Path, **extra) -> dict:
    return run(root, _cfg(**extra), out_dir=out)


def _read(out: Path, lang: str, kind: str) -> str:
    return (out / f"report.{lang}.{kind}").read_text(encoding="utf-8")


def _assert_monolingual(zh: str, en: str) -> None:
    for label in EN_LABELS:
        assert label not in zh, label
    for label in ZH_LABELS:
        assert label not in en, label
    assert " / You confirmed" not in zh
    assert "你确认过" not in en
    assert ZH_GUESS not in en
    assert EN_GUESS not in zh


def _opening(md: str) -> str:
    # Opening sits above the conclusion heading.
    parts = re.split(r"^## ", md, maxsplit=2, flags=re.M)
    return parts[1] if len(parts) > 1 else md[:800]


def _line_with(text: str, needle: str) -> str:
    return next(line for line in text.splitlines() if needle in line)


def _footnote(text: str, lang: str) -> str:
    heading = "这份报告没有检查什么" if lang == "zh" else "What this report did not check"
    parts = text.split(heading, 1)
    assert len(parts) == 2, heading
    rest = parts[1]
    nxt = re.search(r"(?:^## |<h[1-4]\b)", rest, flags=re.M)
    return rest[:nxt.start()] if nxt else rest


def _assert_conclusion_open(zh: str, en: str) -> None:
    assert "## 结论" in zh
    assert "## Conclusion" in en
    assert "交付前自检没通过" not in zh
    assert "不下结论" not in zh
    assert "Pre-delivery checks failed" not in en
    assert "Not a finding yet" not in en


def _md_tables(text: str) -> list[list[list[str]]]:
    tables, i, lines = [], 0, text.splitlines()
    while i < len(lines):
        if lines[i].startswith("|"):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append([c.strip() for c in lines[i].strip("|").split("|")])
                i += 1
            if len(block) >= 2:
                tables.append(block[2:] if set(block[1][0]) <= {"-", ":"} else block[1:])
        else:
            i += 1
    return tables


def _parse_num(cell: str) -> float | None:
    raw = cell.replace(",", "").replace("%", "").replace("−", "-").replace("+", "")
    raw = re.sub(r"\s*\(.*\)$", "", raw).strip()
    if raw in {"", "—", "-"}:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _city_cut(rec: dict) -> dict:
    return next(c for c in rec["cuts"] if c.get("dimension") == "city_code")


def _slot_id(rec: dict, dimension: str, value: str | None = None) -> str:
    for slot in rec.get("slots") or []:
        if slot.get("dimension") == dimension and (value is None or str(slot.get("value")) == str(value)):
            return slot["id"]
    raise AssertionError(f"no slot {dimension}={value}")


def _rerender(root: Path, out: Path, rec: dict) -> None:
    write_run_outputs(Workspace(root), rec, out)


def _inject_external_event(rec: dict) -> None:
    rec["slots"] = [{
        "id": "channel=app", "dimension": "channel", "value": "app",
        "path": [], "filters": {}, "cut": 0, "extra": [], "leaf": True,
        "status": "gap",
        "citations": [{
            "id": "ev_note", "external": True, "kind": "event",
            "status": "proposed", "checks": {"status": "timing_only"},
        }],
    }]


def _write_knowledge(root: Path, rows: list[dict]) -> None:
    path = root / "knowledge"
    path.mkdir(parents=True, exist_ok=True)
    (path / "records.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def _knowledge_row(**extra) -> dict:
    row = {
        "id": extra.pop("id"),
        "topic": extra.pop("topic", "slice"),
        "about": extra.pop("about", "orders"),
        "content": extra.pop("content"),
        "source": extra.pop("source"),
        "evidence": extra.pop("evidence", ""),
        "status": extra.pop("status", "confirmed"),
        "supersedes": extra.pop("supersedes", None),
        "recorded": extra.pop("recorded", TODAY),
    }
    row.update(extra)
    return row


# ---------- language + source labels ----------

def test_confirmed_quote_is_monolingual_in_zh_and_en(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(root, tmp_path / "out", scope="west_only", dimensions=["channel"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert CONFIRM_QUOTE in zh and CONFIRM_QUOTE in en
    assert ZH_CONFIRMED in zh and EN_CONFIRMED in en
    assert ZH_CONFIRMED in html_zh and EN_CONFIRMED in html_en
    _assert_monolingual(zh, en)
    _assert_monolingual(html_zh, html_en)
    assert rec["sources_used"]


def test_confirmed_without_quote_is_labelled_guess(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _write_model_scope(root, "no_quote", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY},
        "status": "confirmed",
    })
    rec = _run(root, tmp_path / "out", scope="no_quote", dimensions=["channel"])
    item = next(x for x in rec["sources_used"] if x.get("id") == "no_quote")
    assert item["origin"] != "confirmed_with_quote" or not str(item.get("quote") or "").strip()
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    line_zh, line_en = _line_with(zh, "no_quote"), _line_with(en, "no_quote")
    assert "来源标签：user，状态：confirmed，没有原话" in line_zh
    assert "source label: user, status: confirmed, no quote" in line_en
    assert ZH_GUESS not in line_zh and "你确认过" not in line_zh
    assert EN_GUESS not in line_en and "You confirmed" not in line_en
    assert ZH_CONFIRMED not in line_zh and EN_CONFIRMED not in line_en
    _assert_monolingual(zh, en)


def test_guessed_and_unconfirmed_are_labelled_guess(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec = _run(
        root, tmp_path / "out", scope="west_guess",
        filters={"channel": "app"}, question="amount this week", dimensions=["region"],
    )
    origins = {x["origin"] for x in rec["sources_used"]}
    assert "guessed" in origins or "unconfirmed" in origins
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert ZH_GUESS in zh and ZH_GUESS in html_zh
    assert EN_GUESS in en
    _assert_monolingual(zh, en)


def test_question_stated_filter_is_labelled(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    rec = _run(
        root, tmp_path / "out",
        filters={"region": "west"}, question="west amount this week", dimensions=["channel"],
    )
    item = next(x for x in rec["sources_used"] if x.get("dimension") == "region")
    assert item["origin"] == "question_stated"
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert ZH_STATED in zh and EN_STATED in en
    _assert_monolingual(zh, en)


def test_unconfirmed_filter_is_guess_not_stated(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    rec = _run(
        root, tmp_path / "out",
        filters={"region": "west"}, question="amount this week", dimensions=["channel"],
    )
    item = next(x for x in rec["sources_used"] if x.get("dimension") == "region")
    assert item["origin"] == "unconfirmed"
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert ZH_GUESS in zh and EN_GUESS in en
    assert ZH_STATED not in zh and EN_STATED not in en


def test_drill_down_listed_overridden_omitted_ordinary_filter_kept(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    parent = _run(
        root, tmp_path / "p",
        filters={"channel": "web", "region": "west"},
        question="west amount this week", dimensions=["channel"],
    )
    rec_path = tmp_path / "p" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["slots"] = [{
        "id": "channel=app", "dimension": "channel", "value": "app",
        "path": [], "filters": dict(stored.get("filters") or {"channel": "web", "region": "west"}),
        "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    cfg = followup.config(tmp_path / "p", "channel=app")
    rec = run(root, cfg, out_dir=tmp_path / "c", followup_from=tmp_path / "p")
    drill = next(x for x in rec["sources_used"] if x.get("origin") == "drill_down")
    overridden = [x for x in rec["sources_used"] if x.get("overridden_by_drill_down")]
    assert drill["dimension"] == "channel"
    assert overridden
    zh, en = _read(tmp_path / "c", "zh", "md"), _read(tmp_path / "c", "en", "md")
    html_zh = _read(tmp_path / "c", "zh", "html")
    assert ZH_DRILL in zh and EN_DRILL in en and ZH_DRILL in html_zh
    opening_zh, opening_en = _opening(zh), _opening(en)
    # Overridden channel=web must not appear as a used item in the opening list.
    assert "channel=web" not in opening_zh.replace(" ", "")
    assert "channel=web" not in opening_en.replace(" ", "")
    assert "已被下钻条件替代" not in zh
    assert "Replaced by the drill-down condition" not in en
    # Ordinary region filter is not overridden, so it stays listed.
    region = next(x for x in rec["sources_used"] if x.get("dimension") == "region" and not x.get("overridden_by_drill_down"))
    assert region
    assert "region" in opening_zh and "region" in opening_en
    _assert_monolingual(zh, en)


# ---------- recalc wording ----------

def test_recalc_changed_writes_two_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_guess", dimensions=["channel"])
    assert rec["recalc"]["status"] == "done"
    assert rec["recalc"]["changed"] is True
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert ZH_WITH in zh and ZH_WITHOUT in zh
    assert EN_WITH in en and EN_WITHOUT in en
    assert ZH_WITH in html_zh and EN_WITH in html_en
    _assert_monolingual(zh, en)


def test_recalc_unchanged_does_not_write_two_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "all_regions", "include": {"region": ["east", "west", "north", "south"]}})
    rec = _run(root, tmp_path / "out", scope="all_regions", dimensions=["region"])
    assert rec["recalc"]["changed"] is False
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert ZH_WITH not in zh and ZH_WITHOUT not in zh
    assert EN_WITH not in en and EN_WITHOUT not in en
    assert ZH_GUESS in zh  # guessed item still listed


def test_recalc_failed_says_unknown(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_guess", dimensions=["channel"])
    rec["recalc"]["status"] = "failed"
    rec["recalc"]["changed"] = None
    rec["recalc"]["numbers_without"] = None
    _rerender(root, tmp_path / "out", rec)
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert ZH_FAILED in zh and ZH_FAILED in html_zh
    assert EN_FAILED in en
    assert ZH_WITH not in zh
    _assert_monolingual(zh, en)


def test_recalc_empty_base_says_no_base_data(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_guess", dimensions=["channel"])
    rec["recalc"]["status"] = "done"
    rec["recalc"]["changed"] = True
    rec["recalc"]["with_base_empty"] = True
    rec["recalc"]["without_base_empty"] = True
    _rerender(root, tmp_path / "out", rec)
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_en = _read(tmp_path / "out", "en", "html")
    assert ZH_EMPTY_BASE in zh
    assert EN_EMPTY_BASE in en and EN_EMPTY_BASE in html_en
    _assert_monolingual(zh, en)


# ---------- footnotes: change at source, keep quotes ----------

def test_guessed_items_soften_footnote_but_keep_quote_checked_word(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(
        root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"},
        quote=QUOTE_WITH_CHECKED,
    )
    rec = _run(
        root, tmp_path / "out", scope="west_only",
        filters={"channel": "app"}, question="amount this week", dimensions=["region"],
    )
    rec["outside_network"] = {"status": "ok", "columns": [{"dimension": "channel"}], "top": [], "skipped": []}
    rec["network_coverage"] = rec.get("network_coverage") or {
        "family_order": [], "family_order_source": "default",
        "in_network_dimensions": [], "drilled": [], "in_network_share": None,
    }
    _rerender(root, tmp_path / "out", rec)
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert QUOTE_WITH_CHECKED in zh and QUOTE_WITH_CHECKED in html_zh
    assert ZH_CHECKED in QUOTE_WITH_CHECKED
    # Footnote source uses 看过 / looked at; the quote still holds 核对过.
    assert ZH_LOOKED in zh and ZH_LOOKED in html_zh
    footnote_zh = _footnote(zh, "zh").replace(QUOTE_WITH_CHECKED, "")
    footnote_html = _footnote(html_zh, "zh").replace(QUOTE_WITH_CHECKED, "")
    footnote_en = _footnote(en, "en").replace(QUOTE_WITH_CHECKED, "")
    assert ZH_CHECKED in QUOTE_WITH_CHECKED and QUOTE_WITH_CHECKED in zh
    assert "核对" not in footnote_zh and "核对" not in footnote_html
    assert "checked" not in footnote_en.lower()
    assert ZH_LOOKED in footnote_zh
    assert EN_LOOKED in footnote_en.lower() or "looked at" in footnote_en.lower()
    _assert_monolingual(zh, en)
    _assert_monolingual(html_zh, html_en)


def test_guessed_items_without_external_events_footnote_avoids_checked_word(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_guess", dimensions=["channel"])
    assert any(x.get("origin") in ("guessed", "unconfirmed") for x in rec["sources_used"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    html_fn_zh, html_fn_en = _footnote(html_zh, "zh"), _footnote(html_en, "en")
    assert "没有把任何外部事件" in fn_zh
    assert "was looked at alongside this move" in fn_en
    assert "核对" not in fn_zh and "核对" not in html_fn_zh
    assert "checked" not in fn_en.lower() and "checked" not in html_fn_en.lower()
    _assert_monolingual(zh, en)
    _assert_monolingual(html_zh, html_en)


def test_guessed_items_with_external_events_footnote_uses_looked_at(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_guess", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_guess", dimensions=["channel"])
    _inject_external_event(rec)
    rec["outside_network"] = {"status": "ok", "columns": [{"dimension": "channel"}], "top": [], "skipped": []}
    rec["network_coverage"] = rec.get("network_coverage") or {
        "family_order": [], "family_order_source": "default",
        "in_network_dimensions": [], "drilled": [], "in_network_share": None,
    }
    _rerender(root, tmp_path / "out", rec)
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert "ev_note" in fn_zh and "ev_note" in fn_en
    assert "看过" in fn_zh
    assert "looked at" in fn_en.lower()
    assert "核对" not in fn_zh and "核对" not in _footnote(html_zh, "zh")
    assert "checked" not in fn_en.lower()
    _assert_monolingual(zh, en)


def test_no_guessed_items_keeps_checked_footnote(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(root, tmp_path / "out", scope="west_only", dimensions=["channel"])
    rec["outside_network"] = {"status": "ok", "columns": [{"dimension": "kind"}], "top": [], "skipped": []}
    rec["network_coverage"] = rec.get("network_coverage") or {
        "family_order": [], "family_order_source": "default",
        "in_network_dimensions": [], "drilled": [], "in_network_share": None,
    }
    _rerender(root, tmp_path / "out", rec)
    zh = _read(tmp_path / "out", "zh", "md")
    en = _read(tmp_path / "out", "en", "md")
    assert ZH_CHECKED in zh
    assert "were all checked" in en or "checked" in en


# ---------- knowledge archive ----------

def test_understanding_records_three_source_kinds(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    (root / "materials.json").write_text(json.dumps([
        {"id": "m1", "path": "notes.txt", "received": TODAY},
    ]), encoding="utf-8")
    (root / "notes.txt").write_text("west is the slice\n", encoding="utf-8")
    (root / "probe").mkdir()
    (root / "probe" / "amount.txt").write_text("sum\n", encoding="utf-8")
    rows = [
        {"id": "u1", "content": "west confirmed slice", "status": "user_confirmed",
         "basis": {"type": "material", "material": "m1"}, "quote": "west is the slice",
         "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u2", "content": "blank quote stays unconfirmed", "status": "user_confirmed",
         "basis": {"type": "data"}, "quote": "  ",
         "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u3", "content": "from the notes file", "status": "inferred",
         "basis": {"type": "material", "material": "m1", "where": "notes.txt:1"},
         "quote": "", "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u4", "content": "material missing ref", "status": "inferred",
         "basis": {"type": "material"}, "quote": "",
         "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u5", "content": "only inferred from amounts", "status": "inferred",
         "basis": {"type": "data", "recalc": "probe/amount.txt"}, "quote": "",
         "applies_to": "orders.amount", "recorded": TODAY},
    ]
    (root / "understanding.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    _run(root, tmp_path / "out", dimensions=["region"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert "west confirmed slice" in zh
    assert f"{ZH_CONFIRMED}：west is the slice" in zh or f"{ZH_CONFIRMED}: west is the slice" in zh
    assert EN_CONFIRMED in en and "west is the slice" in en
    assert ZH_MATERIAL in zh and "m1" in zh
    assert EN_MATERIAL in en
    assert ZH_INFERRED in zh and EN_INFERRED in en
    blank_zh = _line_with(zh, "blank quote stays unconfirmed")
    blank_en = _line_with(en, "blank quote stays unconfirmed")
    assert "来源标签：user_confirmed，没有原话" in blank_zh
    assert "source label: user_confirmed, no quote" in blank_en
    assert ZH_INFERRED not in blank_zh and "你确认过" not in blank_zh
    missing_zh = _line_with(zh, "material missing ref")
    missing_en = _line_with(en, "material missing ref")
    assert "来源标签：material，没有出处" in missing_zh
    assert "source label: material, no source" in missing_en
    assert "inferred" not in missing_zh.lower()
    assert ZH_INFERRED not in missing_zh
    assert EN_INFERRED not in missing_en
    assert ZH_CHECKED not in zh and "核对过" not in html_zh
    _assert_monolingual(zh, en)


def test_knowledge_records_jsonl_exact_fields_and_supersedes(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    (root / "materials.json").write_text(json.dumps([
        {"id": "sql1", "path": "extract.sql", "received": TODAY},
    ]), encoding="utf-8")
    (root / "extract.sql").write_text("select 1;\n", encoding="utf-8")
    _write_knowledge(root, [
        _knowledge_row(id="k_old", content="old west note", status="confirmed",
                       source={"kind": "user_confirmed", "quote": "old quote"}),
        _knowledge_row(id="k_user", content="west is confirmed", status="confirmed",
                       source={"kind": "user_confirmed", "quote": "keep west"},
                       supersedes="k_old"),
        _knowledge_row(id="k_blank", content="confirmed without quote", status="confirmed",
                       source={"kind": "user_confirmed", "quote": ""}),
        _knowledge_row(id="k_mat", content="from sql extract", status="inferred",
                       source={"kind": "material", "material": "sql1", "where": "extract.sql:1"}),
        _knowledge_row(id="k_mat_empty", content="material without ref", status="inferred",
                       source={"kind": "material", "material": "", "where": ""}),
        _knowledge_row(id="k_data", content="probe inferred amount", status="inferred",
                       source={"kind": "data_inferred", "probe": "probe/xxx.txt"}),
        _knowledge_row(id="k_open", content="still open question", status="open",
                       source={"kind": "data_inferred", "probe": "probe/xxx.txt"}),
    ])
    _run(root, tmp_path / "out", dimensions=["region"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert "old west note" not in zh and "old quote" not in zh
    assert "west is confirmed" in zh and "keep west" in zh
    assert ZH_CONFIRMED in zh and EN_CONFIRMED in en
    blank_zh = _line_with(zh, "confirmed without quote")
    blank_en = _line_with(en, "confirmed without quote")
    assert "来源标签：user_confirmed，没有原话" in blank_zh
    assert "source label: user_confirmed, no quote" in blank_en
    assert ZH_INFERRED not in blank_zh and "你确认过" not in blank_zh
    assert "from sql extract" in zh
    assert ZH_MATERIAL in zh and "sql1" in zh and "extract.sql:1" in zh
    assert EN_MATERIAL in en and "sql1" in en
    bare_zh = _line_with(zh, "material without ref")
    bare_en = _line_with(en, "material without ref")
    assert "来源标签：material，没有出处" in bare_zh
    assert "source label: material, no source" in bare_en
    assert ZH_INFERRED not in bare_zh
    assert "probe inferred amount" in zh and ZH_INFERRED in _line_with(zh, "probe inferred amount")
    assert "still open question" not in zh
    assert "still open question" not in en
    assert "still open question" not in html_zh
    assert "still open question" not in html_en
    assert ZH_CHECKED not in zh and ZH_CHECKED not in html_zh
    assert "核对过" not in en
    _assert_monolingual(zh, en)
    _assert_monolingual(html_zh, html_en)


def test_landing_json_counts_as_new_route_for_knowledge(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="landing")
    _write_knowledge(root, [
        _knowledge_row(id="k1", content="landing confirmed", status="confirmed",
                       source={"kind": "user_confirmed", "quote": "from landing"}),
    ])
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    zh = _read(tmp_path / "out", "zh", "md")
    assert "landing confirmed" in zh
    assert ZH_CONFIRMED in zh
    assert "from landing" in zh
    # landing-only workspaces still must not invent engine record keys here
    assert "sources_used" not in rec or rec.get("sources_used") in (None, [])


def test_knowledge_records_jsonl_skips_three_bad_line_kinds_and_says_so(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    path = root / "knowledge"
    path.mkdir(parents=True, exist_ok=True)
    good = _knowledge_row(
        id="k_ok", content="kept west note", status="confirmed",
        source={"kind": "user_confirmed", "quote": "keep west"},
    )
    (path / "records.jsonl").write_text(
        json.dumps(good, ensure_ascii=False) + "\n"
        + '{"id": "cut off"\n'
        + "not json at all\n"
        + "[]\n"
        + "123\n"
        + "null\n"
        + '"str"\n',
        encoding="utf-8",
    )
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False
    assert "kept west note" in zh and "kept west note" in en
    assert "kept west note" in html_zh and "kept west note" in html_en
    assert "知识档案有 6 条坏记录已跳过" in zh and "知识档案有 6 条坏记录已跳过" in html_zh
    assert "6 unreadable knowledge-archive records skipped" in en
    assert "6 unreadable knowledge-archive records skipped" in html_en
    _assert_conclusion_open(zh, en)
    _assert_monolingual(zh, en)
    _assert_monolingual(html_zh, html_en)


def test_three_standard_source_enums_render_and_unknown_label_still_concludes(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    (root / "materials.json").write_text(json.dumps([
        {"id": "sql1", "path": "extract.sql", "received": TODAY},
    ]), encoding="utf-8")
    (root / "extract.sql").write_text("select 1;\n", encoding="utf-8")
    _write_knowledge(root, [
        _knowledge_row(id="k_user", content="enum confirmed note", status="confirmed",
                       source={"kind": "user_confirmed", "quote": "keep west"}),
        _knowledge_row(id="k_mat", content="enum material note", status="inferred",
                       source={"kind": "material", "material": "sql1", "where": "extract.sql:1"}),
        _knowledge_row(id="k_data", content="enum inferred note", status="inferred",
                       source={"kind": "data_inferred", "probe": "probe/xxx.txt"}),
        _knowledge_row(id="k_hist", content="historical user note", status="confirmed",
                       source={"kind": "user", "quote": "legacy keep west"}),
        _knowledge_row(id="k_unknown", content="unknown tag note", status="inferred",
                       source={"kind": "mystery_tag", "note": "not a core enum"}),
    ])
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    rec["sources_used"] = list(rec.get("sources_used") or []) + [{
        "item_type": "filter", "dimension": "channel", "values": "app",
        "origin": "mystery_origin", "quote": "",
    }]
    rec["meta_label"] = "not_a_core_enum"
    _rerender(root, tmp_path / "out", rec)
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert rec["blocked"] is False
    assert "enum confirmed note" in zh and ZH_CONFIRMED in zh and "keep west" in zh
    assert "enum material note" in zh and ZH_MATERIAL in zh and "sql1" in zh
    assert "enum inferred note" in zh and ZH_INFERRED in zh
    assert "historical user note" in zh and "legacy keep west" in zh
    assert "unknown tag note" in zh and ZH_INFERRED in zh
    mystery_zh = _line_with(zh, "mystery_origin")
    mystery_en = _line_with(en, "mystery_origin")
    assert "来源标签：mystery_origin" in mystery_zh
    assert "source label: mystery_origin" in mystery_en
    assert ZH_GUESS not in mystery_zh
    assert EN_GUESS not in mystery_en
    assert EN_CONFIRMED in en and EN_MATERIAL in en and EN_INFERRED in en
    assert ZH_CONFIRMED in html_zh
    _assert_conclusion_open(zh, en)
    _assert_monolingual(zh, en)


def test_old_workspace_historical_source_labels_keep_conclusion(tmp_path):
    root = _write_ws(tmp_path / "ws", marker=None)
    world = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    world["events"] = [{
        "id": "ev_note",
        "kind": "external",
        "text": "a recorded campaign window",
        "start": "2026-10-02",
        "end": "2026-10-03",
        "source": {"kind": "user", "quote": "campaign ran those days"},
        "status": "confirmed",
    }]
    _dump(root / "world.yaml", world)
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert rec["blocked"] is False
    assert report.source_text({"source": {"kind": "user", "quote": "campaign ran those days"}}, "zh").startswith("用户原话")
    assert report.source_text({"source": {"kind": "document", "ref": "notes.txt"}}, "en").startswith("document")
    assert report.source_text({"source": {"kind": "mystery_tag"}}, "zh")
    _assert_conclusion_open(zh, en)
    for label in ZH_LABELS + EN_LABELS:
        assert label not in zh and label not in en
    assert ZH_OTHER not in zh


def test_math_self_check_failure_still_blocks_conclusion(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    rec["blocked"] = True
    for check in rec.get("checks") or []:
        if check.get("check") == "segments_add_up_to_total":
            check["pass"] = False
            check["tier"] = "wrong"
            check["detail"] = "groups do not add up to the total"
    _rerender(root, tmp_path / "out", rec)
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert "交付前自检没通过" in zh and "不下结论" in zh
    assert "交付前自检没通过" in html_zh
    assert "Pre-delivery checks failed" in en
    assert "Not a finding yet" in en


def test_old_workspace_report_has_no_new_source_labels(tmp_path):
    root = _write_ws(tmp_path / "ws", marker=None)
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    for label in ZH_LABELS + EN_LABELS:
        assert label not in zh
        assert label not in en
        assert label not in html_zh
    assert "sources_used" not in rec
    assert ZH_OTHER not in zh and EN_OTHER not in en
    _assert_conclusion_open(zh, en)
    first = zh
    _rerender(root, tmp_path / "out", rec)
    assert _read(tmp_path / "out", "zh", "md") == first


# ---------- high cardinality display merge ----------

def _assert_additive_conservation(rec: dict, md: str, lang: str) -> None:
    cut = _city_cut(rec)
    segs = cut["result"]["segments"]
    other = f"{ZH_OTHER}" if lang == "zh" else EN_OTHER
    tables = _md_tables(md)
    table = next(t for t in tables if t and any(other in row[0] for row in t))
    visible = [row for row in table if other not in row[0]]
    other_row = next(row for row in table if other in row[0])
    k = len(segs) - len(visible)
    if lang == "zh":
        assert f"其他（合并 {k} 项）" in other_row[0]
    else:
        assert f"Other ({k} items merged)" in other_row[0]
    base = math.fsum(_parse_num(r[1]) or 0 for r in visible) + (_parse_num(other_row[1]) or 0)
    cur = math.fsum(_parse_num(r[2]) or 0 for r in visible) + (_parse_num(other_row[2]) or 0)
    delta = math.fsum(_parse_num(r[3]) or 0 for r in visible) + (_parse_num(other_row[3]) or 0)
    total_base = rec["qualify"]["total_base"]
    total_cur = rec["qualify"]["total_cur"]
    # Displayed numbers are rounded; conservation is checked on the unrounded record sums
    # of kept + merged tail, which the renderer must use.
    ranked = sorted(segs, key=lambda x: abs(x["delta"]), reverse=True)
    kept, tail = ranked[:KEEP_N], ranked[KEEP_N:]
    assert math.isclose(math.fsum(x["base"] for x in kept) + math.fsum(x["base"] for x in tail),
                        math.fsum(x["base"] for x in segs))
    assert math.isclose(math.fsum(x["delta"] for x in segs), total_cur - total_base, rel_tol=1e-9, abs_tol=1e-6)
    assert abs(base - total_base) < 1.0 or abs(base - round(total_base)) < 1.0
    assert abs(cur - total_cur) < 1.0 or abs(cur - round(total_cur)) < 1.0
    assert abs(delta - (total_cur - total_base)) < 1.0
    # record.json itself is unchanged: still one row per city, no Other key.
    assert all(x["key"] != "other" and "合并" not in str(x["key"]) for x in segs)
    assert len(segs) > KEEP_N


def test_new_route_eighty_cities_merge_tail_additive(tmp_path):
    df = _city_rows(80)
    root = _write_ws(tmp_path / "ws", marker="new_route", dims=("region", "city_code"), df=df)
    rec = _run(root, tmp_path / "out", dimensions=["city_code"], metric="amount")
    segs = _city_cut(rec)["result"]["segments"]
    assert len(segs) == 80
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert "其他（合并" in zh and "项）" in zh
    assert "Other (" in en and "items merged)" in en
    assert "其他（合并" in html_zh
    _assert_additive_conservation(rec, zh, "zh")
    _assert_additive_conservation(rec, en, "en")
    svg = (tmp_path / "out" / "charts" / "cut1.zh.svg").read_text(encoding="utf-8")
    assert "其他（合并" in svg
    assert svg.count("<rect") <= KEEP_N + 1
    assert "<svg" in svg and "</svg>" in svg
    _assert_monolingual(zh, en)


def test_four_regions_are_shown_in_full(tmp_path):
    root = _write_ws(tmp_path / "ws", marker="new_route")
    rec = _run(root, tmp_path / "out", dimensions=["region"])
    segs = next(c for c in rec["cuts"] if c["dimension"] == "region")["result"]["segments"]
    assert len(segs) == 4
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert ZH_OTHER not in zh and "Other (" not in en
    for key in ("east", "west", "north", "south"):
        assert key in zh and key in en


def test_new_route_twenty_five_cities_merge_old_workspace_does_not(tmp_path):
    df = _city_rows(25)
    new_root = _write_ws(tmp_path / "new", marker="new_route", dims=("region", "city_code"), df=df)
    old_root = _write_ws(tmp_path / "old", marker=None, dims=("region", "city_code"), df=df)
    rec_new = _run(new_root, tmp_path / "nout", dimensions=["city_code"])
    rec_old = _run(old_root, tmp_path / "oout", dimensions=["city_code"])
    assert len(_city_cut(rec_new)["result"]["segments"]) == 25
    assert len(_city_cut(rec_old)["result"]["segments"]) == 25
    zh_new = _read(tmp_path / "nout", "zh", "md")
    zh_old = _read(tmp_path / "oout", "zh", "md")
    assert "其他（合并" in zh_new
    assert ZH_OTHER not in zh_old
    for i in range(25):
        assert f"c{i:02d}" in zh_old


def test_old_workspace_eighty_cities_merge_because_over_fifty(tmp_path):
    df = _city_rows(80)
    root = _write_ws(tmp_path / "ws", marker=None, dims=("region", "city_code"), df=df)
    rec = _run(root, tmp_path / "out", dimensions=["city_code"])
    assert len(_city_cut(rec)["result"]["segments"]) == 80
    zh = _read(tmp_path / "out", "zh", "md")
    assert "其他（合并" in zh
    _assert_additive_conservation(rec, zh, "zh")
    # old workspace still has no new-route source labels
    assert ZH_GUESS not in zh and ZH_CONFIRMED not in zh


def test_ratio_other_row_uses_pooled_rate_not_sum_of_rates(tmp_path):
    df = _city_rows(80, ratio=True)
    root = _write_ws(tmp_path / "ws", marker="new_route", dims=("region", "city_code"), df=df, ratio=True)
    rec = _run(root, tmp_path / "out", dimensions=["city_code"], metric="aov")
    cut = _city_cut(rec)
    segs = cut["result"]["segments"]
    assert cut["result"]["operator"] == "divisive"
    assert len(segs) == 80
    ranked = sorted(segs, key=lambda x: abs(x["total"]), reverse=True)
    tail = ranked[KEEP_N:]
    pooled_base = math.fsum(x["num_base"] for x in tail) / math.fsum(x["den_base"] for x in tail)
    pooled_cur = math.fsum(x["num_cur"] for x in tail) / math.fsum(x["den_cur"] for x in tail)
    sum_rates_base = math.fsum(x["rate_base"] or 0 for x in tail)
    sum_rates_cur = math.fsum(x["rate_cur"] or 0 for x in tail)
    assert not math.isclose(pooled_base, sum_rates_base, rel_tol=1e-6)
    assert not math.isclose(pooled_cur, sum_rates_cur, rel_tol=1e-6)
    zh = _read(tmp_path / "out", "zh", "md")
    en = _read(tmp_path / "out", "en", "md")
    tables = _md_tables(zh)
    table = next(t for t in tables if t and any("其他（合并" in row[0] for row in t))
    other = next(row for row in table if "其他（合并" in row[0])
    shown_base = _parse_num(other[1])
    shown_cur = _parse_num(other[2])
    assert shown_base is not None and shown_cur is not None
    assert abs(shown_base - pooled_base) < 0.02
    assert abs(shown_cur - pooled_cur) < 0.02
    assert abs(shown_base - sum_rates_base) > 1
    # contribution / change terms of the tail may be summed
    tail_total = math.fsum(x["total"] for x in tail)
    shown_structure = _parse_num(other[3])
    shown_rate = _parse_num(other[4])
    shown_inter = _parse_num(other[5])
    assert None not in (shown_structure, shown_rate, shown_inter)
    merged_change = shown_structure + shown_rate + shown_inter
    assert abs(merged_change - tail_total) < 0.05
    visible = [row for row in table if "其他（合并" not in row[0]]
    parts = []
    for row in visible + [other]:
        s, r, ix = _parse_num(row[3]), _parse_num(row[4]), _parse_num(row[5])
        assert None not in (s, r, ix)
        parts.append(s + r + ix)
    assert parts
    assert abs(math.fsum(parts) - (cut["result"]["rate_cur"] - cut["result"]["rate_base"])) < 0.1
    svg = (tmp_path / "out" / "charts" / "cut1.en.svg").read_text(encoding="utf-8")
    assert "Other (" in svg and "items merged)" in svg
    assert svg.count("<rect") <= KEEP_N + 1
    _assert_monolingual(zh, en)
    # original record still has per-city rates, not a merged other segment
    assert all("num_base" in x and "den_base" in x for x in segs)
