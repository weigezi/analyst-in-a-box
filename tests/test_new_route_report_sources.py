"""New-route reports name each recorded scope, filter, and source.

Neutral tables only: orders with day, region, channel, kind, amount.
Wording is read from record.json fields; tests do not fetch git history.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import yaml

from aib import cli, evolve, followup
from aib.defaults import rules as default_rules
from aib.run import run

TODAY = dt.date(2026, 12, 22)
CONFIRM_QUOTE = "west only, confirmed in these words"
CUR = ["2026-10-01", "2026-10-30"]
BASE = ["2026-09-01", "2026-09-30"]
CUR7 = ["2026-10-01", "2026-10-07"]
BASE7 = ["2026-09-01", "2026-09-07"]

ZH_CONFIRMED = "你确认过（AI 记录）"
EN_CONFIRMED = "You confirmed this (recorded by AI)"
ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
ZH_STATED = "题目里写明的"
EN_STATED = "Stated in the question"
ZH_DRILL = "下钻条件，来自上一轮"
EN_DRILL = "Drill-down condition from the previous run"
ZH_INFERRED = "只是从数据推的"
EN_INFERRED = "Inferred from the data only"
ZH_FAILED = "没能复算，猜的项影响多大不知道"
EN_FAILED = "The second calculation could not be run, so how much the guessed items matter is unknown"
ZH_EMPTY_BASE = "基期没有数据"
EN_EMPTY_BASE = "The base period has no data"
ZH_OVERRIDDEN = "已被下钻条件替代"
EN_OVERRIDDEN = "Replaced by the drill-down condition"
ZH_WITH = "按现在的设定"
EN_WITH = "Under the current settings"
ZH_WITHOUT = "去掉 AI 猜的项之后"
EN_WITHOUT = "After dropping the AI-guessed items"
ZH_CHECKED = "核对过"
EN_CHECKED_ALL = "were all checked"


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    payload = json.loads(cap.out) if cap.out.strip() else None
    return rc, payload, cap.err


def _cli_followup(capsys, ws: Path, parent: Path, out: Path, slot: str | None = None):
    argv = ["followup", "--workspace", str(ws), "--from", str(parent), "--out", str(out)]
    if slot:
        argv.extend(["--slot", slot])
    rc, payload, err = _invoke(capsys, *argv)
    rec = json.loads((out / "record.json").read_text(encoding="utf-8")) if (out / "record.json").exists() else None
    cfg = followup.config(parent, slot, None)
    return rc, payload, err, rec, cfg


def _jump_rows(*, days=30, proportional=False):
    rows = []
    months = (("2026-09", False), ("2026-10", True))
    for month, current in months:
        for day in range(1, days + 1):
            for region in ("east", "west"):
                for channel in ("app", "web"):
                    for kind in ("k1", "k2"):
                        if proportional:
                            amt = (20 if region == "west" else 10) * (1.2 if current else 1.0)
                        else:
                            amt = 10
                            if current:
                                if region == "west" and channel == "app" and kind == "k1":
                                    amt = 50
                                elif region == "west" and channel == "app":
                                    amt = 20
                                elif region == "west":
                                    amt = 12
                                else:
                                    amt = 11
                        rows.append({
                            "day": f"{month}-{day:02d}", "region": region, "channel": channel,
                            "kind": kind, "amount": amt,
                        })
    return pd.DataFrame(rows)


def _write_ws(root: Path, *, new_route: bool, proportional=False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    df = _jump_rows(proportional=proportional)
    df.to_csv(root / "orders.csv", index=False)
    _dump(root / "project.yaml", {
        "name": "neutral-orders",
        "language": "en",
        "sources": {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", {
        "north_star": "amount",
        "measures": {
            "amount_m": {
                "source": "orders", "agg": "sum", "column": "amount", "date": "day",
                "dimensions": ["region", "channel", "kind"],
            },
        },
        "metrics": {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}},
        "dimensions": {
            "region": {"label": "Region", "column": "region"},
            "channel": {"label": {"en": "Channel", "zh": "渠道"}, "column": "channel"},
            "kind": {"label": "Kind", "column": "kind"},
        },
        "priorities": {},
        "comparisons": [],
        "scopes": {},
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    if new_route:
        (root / "new_route.json").write_text(
            json.dumps({"route": "new", "created": TODAY.isoformat()}), encoding="utf-8"
        )
    return root


def _add_scope(root: Path, entry: dict, quote: str = CONFIRM_QUOTE) -> dict:
    return evolve.apply(root, {"type": "add_scope", "quote": quote, "entry": entry}, today=TODAY)


def _write_model_scope(root: Path, sid: str, body: dict) -> None:
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model.setdefault("scopes", {})[sid] = body
    _dump(root / "model.yaml", model)


def _cfg(**extra) -> dict:
    cfg = {
        "metric": "amount", "current": list(CUR), "base": list(BASE),
        "dimensions": ["channel", "region", "kind"],
    }
    cfg.update(extra)
    return cfg


def _run(root: Path, out: Path, **extra) -> dict:
    return run(root, _cfg(**extra), out_dir=out)


def _reports(out: Path) -> dict[str, str]:
    return {
        name: (out / name).read_text(encoding="utf-8")
        for name in ("report.zh.md", "report.en.md", "report.zh.html", "report.en.html")
    }


def _opening(text: str) -> str:
    if "## 结论" in text:
        return text.split("## 结论", 1)[0]
    if "## Conclusion" in text:
        return text.split("## Conclusion", 1)[0]
    return text[:1200]


def _conclusion(text: str) -> str:
    if "## 结论" in text:
        rest = text.split("## 结论", 1)[1]
        return rest.split("\n## ", 1)[0]
    if "## Conclusion" in text:
        rest = text.split("## Conclusion", 1)[1]
        return rest.split("\n## ", 1)[0]
    return text


def _assert_all(reports: dict[str, str], phrase: str, *, present: bool) -> None:
    for name, text in reports.items():
        found = phrase in text
        assert found is present, (name, phrase, present, text[:400])


def _assert_md_opening(reports: dict[str, str], phrase: str, *, present: bool) -> None:
    for name in ("report.zh.md", "report.en.md"):
        found = phrase in _opening(reports[name])
        assert found is present, (name, phrase, present, _opening(reports[name]))


def _slot_id(rec: dict, dimension: str, value: str | None = None) -> str:
    for slot in rec.get("slots") or []:
        if slot.get("dimension") == dimension and (value is None or str(slot.get("value")) == str(value)):
            return slot["id"]
    raise AssertionError(f"no slot {dimension}={value}")


def _one(rec: dict, **match) -> dict:
    found = [item for item in rec.get("sources_used") or [] if all(item.get(k) == v for k, v in match.items())]
    assert len(found) == 1, (match, rec.get("sources_used"))
    return found[0]


def _write_understanding(root: Path, rows: list[dict]) -> None:
    (root / "understanding.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


# ---------- origin labels ----------

def test_confirmed_scope_with_quote_is_labelled_confirmed(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(root, tmp_path / "out", scope="west_only", id="c1")
    assert _one(rec, item_type="scope")["origin"] == "confirmed_with_quote"
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_CONFIRMED, present=True)
    _assert_md_opening(reports, EN_CONFIRMED, present=True)
    _assert_all(reports, CONFIRM_QUOTE, present=True)
    _assert_md_opening(reports, ZH_GUESS, present=False)
    _assert_md_opening(reports, EN_GUESS, present=False)


def test_confirmed_scope_without_quote_is_labelled_guess(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _write_model_scope(root, "west_only", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY.isoformat()},
        "status": "confirmed",
    })
    rec = _run(root, tmp_path / "out", scope="west_only", id="c2")
    assert _one(rec, item_type="scope")["origin"] == "guessed"
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_GUESS, present=True)
    _assert_md_opening(reports, EN_GUESS, present=True)
    _assert_md_opening(reports, ZH_CONFIRMED, present=False)
    _assert_md_opening(reports, EN_CONFIRMED, present=False)


def test_guessed_scope_is_labelled_guess(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_only", id="c3")
    assert _one(rec, item_type="scope")["origin"] == "guessed"
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_GUESS, present=True)
    _assert_md_opening(reports, EN_GUESS, present=True)


def test_question_stated_filter_is_labelled_stated(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = _run(
        root, tmp_path / "out",
        filters={"region": "west"}, question="west 这周 amount 为什么变了", id="c4",
    )
    assert _one(rec, dimension="region")["origin"] == "question_stated"
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_STATED, present=True)
    _assert_md_opening(reports, EN_STATED, present=True)
    _assert_md_opening(reports, ZH_GUESS, present=False)


def test_filter_not_in_question_is_labelled_guess(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = _run(
        root, tmp_path / "out",
        filters={"region": "west"}, question="amount 这周为什么变了", id="c5",
    )
    assert _one(rec, dimension="region")["origin"] == "unconfirmed"
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_GUESS, present=True)
    _assert_md_opening(reports, EN_GUESS, present=True)
    _assert_md_opening(reports, ZH_STATED, present=False)
    _assert_md_opening(reports, EN_STATED, present=False)


def test_drill_down_is_labelled_from_previous_run(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(root, tmp_path / "p", id="p6")
    slot = _slot_id(parent, "channel", "app")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", slot)
    assert rc in (0, 1), err
    assert _one(rec, dimension="channel")["origin"] == "drill_down"
    reports = _reports(tmp_path / "c")
    _assert_md_opening(reports, ZH_DRILL, present=True)
    _assert_md_opening(reports, EN_DRILL, present=True)


def test_ordinary_filter_is_not_labelled_drill_down(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = _run(root, tmp_path / "out", filters={"channel": "app"}, question="amount", id="c7")
    assert _one(rec, dimension="channel")["origin"] == "unconfirmed"
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_DRILL, present=False)
    _assert_md_opening(reports, EN_DRILL, present=False)
    _assert_md_opening(reports, ZH_GUESS, present=True)


# ---------- dual numbers ----------

def test_changed_recalc_writes_both_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_only", dimensions=["region"], id="c8")
    assert rec["recalc"]["changed"] is True
    reports = _reports(tmp_path / "out")
    for name in ("report.zh.md", "report.zh.html"):
        text = reports[name] if name.endswith(".html") else _conclusion(reports[name])
        assert ZH_WITH in text, name
        assert ZH_WITHOUT in text, name
    for name in ("report.en.md", "report.en.html"):
        text = reports[name] if name.endswith(".html") else _conclusion(reports[name])
        assert EN_WITH in text, name
        assert EN_WITHOUT in text, name


def test_unchanged_recalc_does_not_write_two_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True, proportional=True)
    _add_scope(root, {"id": "all_regions", "include": {"region": ["east", "west"]}})
    rec = _run(root, tmp_path / "out", scope="all_regions", dimensions=["region"], id="c9")
    assert rec["recalc"]["status"] == "done"
    assert rec["recalc"]["changed"] is False
    reports = _reports(tmp_path / "out")
    _assert_all(reports, ZH_WITH, present=False)
    _assert_all(reports, EN_WITH, present=False)
    _assert_all(reports, ZH_WITHOUT, present=False)
    _assert_all(reports, EN_WITHOUT, present=False)
    _assert_all(reports, ZH_FAILED, present=False)
    _assert_all(reports, EN_FAILED, present=False)


# ---------- inferred understanding ----------

def test_data_only_understanding_is_labelled_inferred(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    (root / "materials.json").write_text("[]", encoding="utf-8")
    _write_understanding(root, [{
        "id": "u1",
        "content": "west rows moved with the rest",
        "status": "inferred",
        "basis": {"type": "data"},
        "quote": "",
        "applies_to": "orders",
        "recorded": TODAY.isoformat(),
    }])
    _run(root, tmp_path / "out", id="c10")
    reports = _reports(tmp_path / "out")
    _assert_all(reports, ZH_INFERRED, present=True)
    _assert_all(reports, EN_INFERRED, present=True)
    _assert_all(reports, "west rows moved with the rest", present=True)


def test_user_confirmed_understanding_is_not_labelled_data_only(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    (root / "materials.json").write_text(
        json.dumps([{"id": "m1", "path": "orders.csv", "received": TODAY.isoformat()}]),
        encoding="utf-8",
    )
    _write_understanding(root, [{
        "id": "u2",
        "content": "west is the slice we mean",
        "status": "user_confirmed",
        "basis": {"type": "material", "material": "m1"},
        "quote": "west is the slice we mean",
        "applies_to": "orders",
        "recorded": TODAY.isoformat(),
    }])
    _run(root, tmp_path / "out", id="c11")
    reports = _reports(tmp_path / "out")
    _assert_all(reports, ZH_INFERRED, present=False)
    _assert_all(reports, EN_INFERRED, present=False)
    _assert_all(reports, "west is the slice we mean", present=True)


# ---------- footnotes when guessed items exist ----------

def test_guessed_items_do_not_imply_everything_was_checked(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    _run(root, tmp_path / "out", scope="west_only", id="c12")
    reports = _reports(tmp_path / "out")
    _assert_all(reports, ZH_CHECKED, present=False)
    _assert_all(reports, "都确认过", present=False)
    _assert_all(reports, EN_CHECKED_ALL, present=False)
    _assert_all(reports, "all checked", present=False)


def test_confirmed_scope_without_guess_keeps_existing_outside_wording(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}, "status": "confirmed"}, quote=CONFIRM_QUOTE)
    rec = _run(root, tmp_path / "out", scope="west_only", id="c13")
    assert all(item.get("origin") not in ("guessed", "unconfirmed") for item in rec["sources_used"])
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_CONFIRMED, present=True)


# ---------- identity controls (no git) ----------

def test_new_route_without_scope_or_filter_has_no_source_block(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = _run(root, tmp_path / "out", id="c14")
    assert rec["sources_used"] == []
    reports = _reports(tmp_path / "out")
    for phrase in (ZH_CONFIRMED, EN_CONFIRMED, ZH_GUESS, EN_GUESS, ZH_STATED, EN_STATED,
                   ZH_DRILL, EN_DRILL, ZH_WITH, EN_WITH, ZH_FAILED, EN_FAILED):
        _assert_all(reports, phrase, present=False)


def test_old_workspace_report_has_no_new_source_wording(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=False)
    _write_model_scope(root, "west_only", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY.isoformat(), "quote": CONFIRM_QUOTE},
        "status": "confirmed",
    })
    rec = _run(root, tmp_path / "out", scope="west_only", filters={"channel": "app"}, question="amount", id="c15")
    assert "sources_used" not in rec
    reports = _reports(tmp_path / "out")
    for phrase in (ZH_CONFIRMED, EN_CONFIRMED, ZH_GUESS, EN_GUESS, ZH_STATED, EN_STATED,
                   ZH_DRILL, EN_DRILL, ZH_WITH, EN_WITH, ZH_INFERRED, EN_INFERRED,
                   ZH_FAILED, EN_FAILED):
        _assert_all(reports, phrase, present=False)


# ---------- review extras ----------

def test_failed_recalc_says_impact_unknown(tmp_path, monkeypatch):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    real_run = run

    def wrapped(ws, config, out_dir=None, write=True, **kwargs):
        if kwargs.get("_recalc_pass"):
            raise RuntimeError("second pass boom")
        return real_run(ws, config, out_dir=out_dir, write=write, **kwargs)

    monkeypatch.setattr("aib.run.run", wrapped)
    rec = real_run(root, _cfg(scope="west_only", dimensions=["region"], id="c16"), out_dir=tmp_path / "out")
    assert rec["recalc"]["status"] == "failed"
    reports = _reports(tmp_path / "out")
    for name in ("report.zh.md", "report.zh.html"):
        text = reports[name] if name.endswith(".html") else _conclusion(reports[name])
        assert ZH_FAILED in text, name
    for name in ("report.en.md", "report.en.html"):
        text = reports[name] if name.endswith(".html") else _conclusion(reports[name])
        assert EN_FAILED in text, name
    _assert_all(reports, ZH_WITH, present=False)
    _assert_all(reports, EN_WITH, present=False)


def test_successful_unchanged_recalc_does_not_say_failed(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True, proportional=True)
    _add_scope(root, {"id": "all_regions", "include": {"region": ["east", "west"]}})
    rec = _run(root, tmp_path / "out", scope="all_regions", dimensions=["region"], id="c17")
    assert rec["recalc"]["status"] == "done"
    assert rec["recalc"]["changed"] is False
    reports = _reports(tmp_path / "out")
    _assert_all(reports, ZH_FAILED, present=False)
    _assert_all(reports, EN_FAILED, present=False)


def test_empty_base_side_is_written_as_no_base_data(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = run(root, {
        "metric": "amount", "current": list(CUR), "base": ["2026-08-01", "2026-08-30"],
        "filters": {"channel": "app"}, "question": "amount", "id": "c18",
        "dimensions": ["region", "kind"],
    }, out_dir=tmp_path / "out")
    assert rec["recalc"]["changed"] is True
    assert rec["recalc"]["with_base_empty"] is True
    reports = _reports(tmp_path / "out")
    zh = _conclusion(reports["report.zh.md"])
    en = _conclusion(reports["report.en.md"])
    assert ZH_WITH in zh and ZH_WITHOUT in zh
    assert EN_WITH in en and EN_WITHOUT in en
    dual_zh = zh[zh.index(ZH_WITH):]
    dual_en = en[en.index(EN_WITH):]
    assert ZH_EMPTY_BASE in dual_zh
    assert EN_EMPTY_BASE in dual_en
    # The empty-base side is not written as a zero total or an ordinary change.
    with_zh = dual_zh.split(ZH_WITHOUT, 1)[0]
    with_en = dual_en.split(EN_WITHOUT, 1)[0]
    assert ZH_EMPTY_BASE in with_zh
    assert EN_EMPTY_BASE in with_en
    assert "0.00" not in with_zh
    assert "0.00" not in with_en
    assert ZH_EMPTY_BASE in reports["report.zh.html"]
    assert EN_EMPTY_BASE in reports["report.en.html"]
    assert ZH_WITH in reports["report.zh.html"]
    assert EN_WITH in reports["report.en.html"]


def test_both_sides_with_base_data_write_numbers(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    _add_scope(root, {"id": "west_only", "include": {"region": "west"}})
    rec = _run(root, tmp_path / "out", scope="west_only", dimensions=["region"], id="c19")
    assert rec["recalc"]["changed"] is True
    assert rec["recalc"]["with_base_empty"] is False
    assert rec["recalc"]["without_base_empty"] is False
    reports = _reports(tmp_path / "out")
    zh = _conclusion(reports["report.zh.md"])
    en = _conclusion(reports["report.en.md"])
    assert ZH_WITH in zh and ZH_WITHOUT in zh
    assert EN_WITH in en and EN_WITHOUT in en
    # Dual-number lines themselves should carry figures, not the empty-base sentence.
    dual_zh = zh[zh.index(ZH_WITH):]
    dual_en = en[en.index(EN_WITH):]
    assert ZH_EMPTY_BASE not in dual_zh
    assert EN_EMPTY_BASE not in dual_en
    assert any(ch.isdigit() for ch in dual_zh)
    assert any(ch.isdigit() for ch in dual_en)


def test_overridden_item_is_not_listed_as_used(tmp_path, capsys):
    root = _write_ws(tmp_path / "ws", new_route=True)
    parent = _run(
        root, tmp_path / "p",
        filters={"channel": "web"}, question="amount 这周为什么变了",
        dimensions=["region", "kind"], id="p20",
    )
    rec_path = tmp_path / "p" / "record.json"
    stored = json.loads(rec_path.read_text(encoding="utf-8"))
    stored["slots"] = [{
        "id": "channel=app", "dimension": "channel", "value": "app",
        "path": [], "filters": dict(stored.get("filters") or {"channel": "web"}),
        "cut": 0, "extra": [],
    }]
    rec_path.write_text(json.dumps(stored, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rc, _, err, rec, _ = _cli_followup(capsys, root, tmp_path / "p", tmp_path / "c", "channel=app")
    assert rc in (0, 1), err
    overridden = [x for x in rec["sources_used"] if x.get("overridden_by_drill_down")]
    assert overridden
    reports = _reports(tmp_path / "c")
    zh_open = _opening(reports["report.zh.md"])
    en_open = _opening(reports["report.en.md"])
    assert ZH_DRILL in zh_open
    assert EN_DRILL in en_open
    # Replaced items are either omitted from the used list or marked as replaced.
    if "web" in zh_open:
        assert ZH_OVERRIDDEN in zh_open
    else:
        assert "channel" in zh_open or "渠道" in zh_open or "Channel" in zh_open
    if "web" in en_open:
        assert EN_OVERRIDDEN in en_open
    assert ZH_DRILL in reports["report.zh.html"]
    assert EN_DRILL in reports["report.en.html"]


def test_live_filter_is_listed_without_replaced_mark(tmp_path):
    root = _write_ws(tmp_path / "ws", new_route=True)
    rec = _run(
        root, tmp_path / "out",
        filters={"channel": "web"}, question="amount 这周为什么变了", id="c21",
    )
    assert _one(rec, dimension="channel")["overridden_by_drill_down"] is False
    reports = _reports(tmp_path / "out")
    _assert_md_opening(reports, ZH_GUESS, present=True)
    _assert_md_opening(reports, ZH_OVERRIDDEN, present=False)
    _assert_md_opening(reports, EN_OVERRIDDEN, present=False)
    _assert_all(reports, "web", present=True)
