"""乙：不是明确拒绝时，已能提出的派生维度不能被当成「不用」而消失。

三种回答分开查：
1. 明确答「不用」——尊重，不采用。
2. 没有回答（缺键，或写成空字符串：intake 页把 "" 算未回答）——不能当成明确不用；无人回答时按建议采用。
3. 重建主表（lookup join）或同一工作区重新 init 之后，没有再回答派生维度——同样不能当成明确不用。

每张表都是这里自造的中性表（seed 101）；不写死任何考试题的表名、列名或指标名。
"""

import json

import numpy as np
import pandas as pd
import yaml

from aib import intake


def _bookings(seed=101, start="2025-03-01", end="2025-12-28", per_day=10):
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    keys = np.array([f"o{i:05d}" for i in range(n)])
    people = rng.choice([1, 2, 3, 4], n, p=[0.3, 0.3, 0.25, 0.15])
    orders = pd.DataFrame({
        "ord_k": keys,
        "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
        "grp_c": rng.choice(["u", "v", "w"], n),
        "rev_a": (rng.lognormal(np.log(280.0), 0.55, n) + 9 * people).round(2),
    })
    rep = np.repeat(np.arange(n), people)
    lines = pd.DataFrame({
        "pax_k": [f"p{j}" for j in range(len(rep))],
        "ord_k": keys[rep],
        "dt": orders["dt"].to_numpy()[rep],
    })
    groups = pd.DataFrame({"grp_c": ["u", "v", "w"], "gname": ["U", "V", "W"]})
    return orders, lines, groups


def _init(tmp_path, frames: dict, ws_name="ws"):
    folder = tmp_path / "tables"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, f in frames.items():
        f.to_csv(folder / f"{name}.csv", index=False)
        paths.append(folder / f"{name}.csv")
    return intake.init(paths, tmp_path / ws_name, lang="en")


def _dd(d):
    return next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)


def _answers(d, order_id="ord_k", skip=("derived_dimensions",), **extra):
    """Bulk-accept suggestions; leave derived_dimensions out unless given in extra (unanswered → adopt)."""
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(
        date_column="dt", order_id=order_id, template="orders",
        measure_columns=["rev_a"], measure_roles={"rev_a": "amount"},
        dimensions=["grp_c"], single_point_share=0.5, _via=via, **extra,
    )
    return ans


def _records(ws_path):
    return json.loads((ws_path / "intake.json").read_text(encoding="utf-8"))["confirmed"].get(
        "derived_dimensions") or []


def _from_detail(ws_path):
    proj = yaml.safe_load((ws_path / "project.yaml").read_text(encoding="utf-8"))
    return [s for src in proj["sources"].values() for s in (src.get("derive_columns") or [])
            if s.get("op") == "from_detail"]


def _adopted(rec):
    return [x for x in rec if x.get("adopted")]


def test_explicit_none_still_leaves_derived_dimensions_out(tmp_path):
    """明确不用：尊重用户回答，派生维度不采用。"""
    orders, lines, groups = _bookings()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    q = _dd(d)
    assert q is not None and q["suggested"] == "adopt" and (q.get("proposals") or [])
    intake.confirm(tmp_path / "ws", _answers(d, skip=(), derived_dimensions="none"))
    rec = _records(tmp_path / "ws")
    assert rec and all(not x.get("adopted") for x in rec), rec
    assert all(x.get("answer") == "none" for x in rec)
    assert _from_detail(tmp_path / "ws") == []


def test_missing_answer_key_still_defaults_to_adopt(tmp_path):
    """没有回答（答案里没有 derived_dimensions 键）：不能当成明确不用；按建议采用。"""
    orders, lines, groups = _bookings()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    assert _dd(d)["suggested"] == "adopt"
    ans = _answers(d)
    assert "derived_dimensions" not in ans
    intake.confirm(tmp_path / "ws", ans)
    rec = _records(tmp_path / "ws")
    assert _adopted(rec), rec
    assert all(x.get("via") == "suggested_default" for x in rec)
    assert _from_detail(tmp_path / "ws")


def test_empty_string_answer_is_unanswered_not_none(tmp_path):
    """没有回答写成空字符串：intake 页把 "" 算未回答；确认时不能当成「不用」弄没已提出的派生维度。"""
    orders, lines, groups = _bookings()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    assert _dd(d)["suggested"] == "adopt" and (_dd(d).get("proposals") or [])
    # Key present with "" — same shape netpage.write_intake treats as unanswered (not "none").
    intake.confirm(tmp_path / "ws", _answers(d, skip=(), derived_dimensions=""))
    rec = _records(tmp_path / "ws")
    assert _adopted(rec), (
        f"empty-string answer was treated like a refusal; records={[(x.get('adopted'), x.get('via'), x.get('why'), x.get('answer')) for x in rec]}"
    )
    assert all(x.get("via") == "suggested_default" for x in rec)
    assert all(x.get("answer") == "adopt" for x in rec)
    assert _from_detail(tmp_path / "ws")


def test_after_join_rebuild_unanswered_derived_dimensions_still_adopt(tmp_path):
    """重建主表（带 lookup 的 join）且派生维度没有再回答：不能当成明确不用。"""
    orders, lines, groups = _bookings()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    assert _dd(d) is not None
    ans = _answers(d)
    assert "derived_dimensions" not in ans
    intake.confirm(tmp_path / "ws", ans)
    proj = yaml.safe_load((tmp_path / "ws" / "project.yaml").read_text(encoding="utf-8"))
    main = d["main"]
    assert proj["sources"][main].get("type") == "join", proj["sources"][main]
    rec = _records(tmp_path / "ws")
    assert _adopted(rec), rec
    assert _from_detail(tmp_path / "ws")
    assert any(s.get("source") == "lines" for s in _from_detail(tmp_path / "ws"))


def test_after_reinit_restart_unanswered_derived_dimensions_still_adopt(tmp_path):
    """同一工作区重新 init（重新开始）之后没有再回答派生维度：不能当成明确不用。"""
    orders, lines, groups = _bookings()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    intake.confirm(tmp_path / "ws", _answers(d, skip=(), derived_dimensions="none"))
    assert not _adopted(_records(tmp_path / "ws"))
    # Restart: init again on the same workspace; new confirm leaves derived_dimensions unanswered.
    d2 = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    q2 = _dd(d2)
    assert q2 is not None and q2["suggested"] == "adopt" and (q2.get("proposals") or [])
    ans2 = _answers(d2)
    assert "derived_dimensions" not in ans2
    intake.confirm(tmp_path / "ws", ans2)
    rec = _records(tmp_path / "ws")
    assert _adopted(rec), rec
    assert all(x.get("via") == "suggested_default" for x in rec)
    assert _from_detail(tmp_path / "ws")
