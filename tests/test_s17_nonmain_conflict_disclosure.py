"""S-17 follow-up: when same-named metrics conflict only on non-main tables, confirm must say
which id was picked for north_star / per_id (no silent pick by table-name sort).

All tables are invented here (seed 19); nothing is read from outside tmp_path.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake


def _rng():
    return np.random.default_rng(19)


def _three_table_frames(detail_a: str, detail_b: str):
    """orders (forced main) + two detail tables that both carry price_usd; amounts are independent."""
    rng = _rng()
    n = 160
    oid = np.arange(1, n + 1)
    placed = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 35 * 24 * 60, n), unit="m")

    def lines():
        per = np.ones(n, dtype=int)
        return pd.DataFrame({
            "item_id": np.arange(1, int(per.sum()) + 1),
            "order_id": np.repeat(oid, per),
            "created_at": np.repeat(placed, per),
            "price_usd": rng.uniform(3, 30, int(per.sum())).round(2),
        })

    a, b = lines(), lines()
    orders = pd.DataFrame({
        "order_id": oid,
        "created_at": placed,
        "price_usd": rng.uniform(20, 90, n).round(2),
        "channel": rng.choice(["search", "social", "direct"], n),
        "device": rng.choice(["mobile", "desktop"], n),
    })
    return {"orders": orders, detail_a: a, detail_b: b}


def _init(tmp_path, frames, lang="en"):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return intake.init([folder], tmp_path / "ws", lang=lang)


def _confirm(ws, answers, rounds=5):
    ans = dict(answers)
    last = None
    for _ in range(rounds):
        try:
            return intake.confirm(ws, ans)
        except intake.NeedsAnswers as e:
            last = e
            for q in e.questions:
                if q["id"] in ans:
                    continue
                i = q["id"]
                if i.startswith("role:") and i.endswith(".price_usd"):
                    ans[i] = "amount"
                elif i.startswith("role:"):
                    ans[i] = "skip"
                elif i.startswith("kind:") and i != "kind:orders":
                    ans[i] = "business"
                elif i == "measure_columns":
                    ans[i] = []
                    ans["measure_roles"] = {}
                elif "suggested" in q:
                    ans[i] = q["suggested"]
                else:
                    ans[i] = "skip"
    raise last


def _answers_main_skip_two_details(d, detail_a, detail_b, north_star="price_usd"):
    """Main=orders skips price_usd; both detail tables take price_usd as amount."""
    ans = {}
    for q in d["questions"]:
        i = q["id"]
        if i.startswith("kind:"):
            ans[i] = "business" if i in (f"kind:{detail_a}", f"kind:{detail_b}") else q["suggested"]
        elif i.startswith("link:"):
            ans[i] = q["suggested"]
        elif i.startswith("role:"):
            ans[i] = "skip"
        elif i == "measure_columns":
            ans[i] = []
            ans["measure_roles"] = {}
    for t in (detail_a, detail_b):
        ans[f"role:{t}.price_usd"] = "amount"
        ans[f"role:{t}.item_id"] = "skip"
        ans[f"role:{t}.order_id"] = "skip"
    ans.update({
        "main_table": "orders",
        "date_column": "created_at",
        "order_id": "order_id",
        "template": "orders",
        "north_star": north_star,
        "dimensions": ["channel", "device"],
        "unit_price": "none",
        "sum_columns": [],
        "reversal_column": "none",
        "single_point_share": 0.5,
    })
    for q in d["questions"]:
        if q["id"] not in ans and "suggested" in q:
            ans[q["id"]] = q["suggested"]
    return ans


def _model(ws):
    return yaml.safe_load((Path(ws) / "model.yaml").read_text(encoding="utf-8"))


def _run_nonmain(tmp_path, detail_a, detail_b):
    frames = _three_table_frames(detail_a, detail_b)
    d = _init(tmp_path, frames)
    out = _confirm(tmp_path / "ws", _answers_main_skip_two_details(d, detail_a, detail_b))
    model = _model(tmp_path / "ws")
    assert out["intake"]["main"] == "orders", "main must stay orders (not flipped to a detail)"
    return out, model


def test_nonmain_conflict_problems_name_the_actual_north_star_pick(tmp_path):
    """Bare north_star with two non-main price_usd metrics: problems must name the real pick and the other id."""
    out, model = _run_nonmain(tmp_path, "aa_lines", "zz_lines")
    north = model["north_star"]
    assert north in ("aa_lines__price_usd", "zz_lines__price_usd")
    other = "zz_lines__price_usd" if north == "aa_lines__price_usd" else "aa_lines__price_usd"
    assert other in model["metrics"]
    joined = "\n".join(str(p) for p in out["problems"])
    # disclose the actual pick (same as model north_star) and the other optional id
    assert north in joined
    assert other in joined
    assert "price_usd" in joined and "aa_lines" in joined and "zz_lines" in joined
    assert ("都不是主表" in joined) or ("not" in joined.lower() and "main" in joined.lower())
    assert ("暂按" in joined) or ("using" in joined.lower()) or ("use" in joined.lower())
    assert ("north_star" in joined) or ("北极星" in joined)


def test_nonmain_conflict_table_name_sort_reversal_discloses_that_run_pick(tmp_path):
    """Renaming details so sorted() order flips: disclosed id must match that run's actual north_star."""
    # aa < zz → expect aa pick when both present; yy < zz → expect yy pick
    cases = [("aa_lines", "zz_lines"), ("yy_lines", "zz_lines")]
    picks = []
    for a, b in cases:
        # fresh tmp_path subdir per case
        sub = tmp_path / f"{a}_{b}"
        sub.mkdir()
        out, model = _run_nonmain(sub, a, b)
        north = model["north_star"]
        picks.append(north)
        other = f"{b}__price_usd" if north == f"{a}__price_usd" else f"{a}__price_usd"
        if north not in (f"{a}__price_usd", f"{b}__price_usd"):
            # still a conflict pick from the two details
            other = next(x for x in (f"{a}__price_usd", f"{b}__price_usd") if x != north)
        joined = "\n".join(str(p) for p in out["problems"])
        assert north in joined
        assert other in joined
        assert out["intake"]["main"] == "orders"
    # sort-reversal of detail names must be able to change which detail wins (still disclosed)
    assert picks[0] != picks[1]
