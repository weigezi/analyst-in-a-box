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


def _run_nonmain(tmp_path, detail_a, detail_b, north_star="price_usd"):
    frames = _three_table_frames(detail_a, detail_b)
    d = _init(tmp_path, frames)
    out = _confirm(tmp_path / "ws", _answers_main_skip_two_details(d, detail_a, detail_b, north_star=north_star))
    model = _model(tmp_path / "ws")
    assert out["intake"]["main"] == "orders", "main must stay orders (not flipped to a detail)"
    return out, model, d


def test_nonmain_conflict_problems_name_the_actual_north_star_pick(tmp_path):
    """Bare north_star with two non-main price_usd metrics: problems must name the real pick and the other id."""
    out, model, _ = _run_nonmain(tmp_path, "aa_lines", "zz_lines")
    north = model["north_star"]
    assert north == "aa_lines__price_usd"
    other = "zz_lines__price_usd"
    assert other in model["metrics"]
    aov = model["metrics"]["per_id"]["numerator"]
    joined = "\n".join(str(p) for p in out["problems"])
    assert f"北极星按『{north}』算" in joined and f"the north star uses '{north}'" in joined
    assert f"客单价按『{aov}』算" in joined and f"average order value uses '{aov}'" in joined
    assert other in joined
    assert "都不是主表" in joined and "none of which is the main table" in joined
    assert "要换北极星，请把 north_star 答成" in joined and "To switch the north star, answer north_star as" in joined


def test_nonmain_conflict_table_name_sort_reversal_discloses_that_run_pick(tmp_path):
    """Same shared table flips sort rank across two pairs: first wins, then loses.

    Pair 1 (mm_lines, zz_lines): mm sorts before zz → mm is north_star.
    Pair 2 (aa_lines, mm_lines): aa sorts before mm → aa is north_star; mm is not.
    Not counted as red-proof for tip wording (pick behaviour may already be green on d31ed1a).
    """
    cases = [
        # (detail_a, detail_b, expected_north, other_id)
        ("mm_lines", "zz_lines", "mm_lines__price_usd", "zz_lines__price_usd"),
        ("aa_lines", "mm_lines", "aa_lines__price_usd", "mm_lines__price_usd"),
    ]
    picks = []
    for a, b, expected, other in cases:
        sub = tmp_path / f"{a}_{b}"
        sub.mkdir()
        out, model, _ = _run_nonmain(sub, a, b)
        assert model["north_star"] == expected
        picks.append(model["north_star"])
        assert out["intake"]["main"] == "orders"
        joined = "\n".join(str(p) for p in out["problems"])
        assert expected in joined
        assert other in joined
        assert (
            f"要换北极星，请把 north_star 答成『{other}』" in joined
            and f"To switch the north star, answer north_star as '{other}'" in joined
        )
    # Second pair: shared mm_lines lost the sort race and is not north_star
    assert picks[0] == "mm_lines__price_usd"
    assert picks[1] == "aa_lines__price_usd"
    assert model["north_star"] != "mm_lines__price_usd"


def test_nonmain_after_switching_north_star_still_discloses_aov_unchanged(tmp_path):
    """Follow the tip: set north_star to the other id; tip must still name 客单价 and say intake cannot change it."""
    import json
    detail_a, detail_b = "aa_lines", "zz_lines"
    frames = _three_table_frames(detail_a, detail_b)
    d = _init(tmp_path, frames)
    _confirm(tmp_path / "ws", _answers_main_skip_two_details(d, detail_a, detail_b, north_star="price_usd"))
    model1 = _model(tmp_path / "ws")
    assert model1["north_star"] == "aa_lines__price_usd"
    aov_id = model1["metrics"]["per_id"]["numerator"]
    assert aov_id == "aa_lines__price_usd"

    # draft.json was rewritten by the first confirm — rebuild answers from it
    d2 = json.loads((tmp_path / "ws" / "draft.json").read_text(encoding="utf-8"))
    switched = "zz_lines__price_usd"
    out2 = _confirm(tmp_path / "ws",
                    _answers_main_skip_two_details(d2, detail_a, detail_b, north_star=switched))
    model2 = _model(tmp_path / "ws")
    assert model2["north_star"] == switched
    assert model2["metrics"]["per_id"]["numerator"] == aov_id
    joined = "\n".join(str(p) for p in out2["problems"])
    assert f"北极星按『{switched}』算" in joined and f"the north star uses '{switched}'" in joined
    assert f"客单价按『{aov_id}』算" in joined and f"average order value uses '{aov_id}'" in joined
    assert "这次在采集里改不了" in joined and "cannot be changed during intake this time" in joined
    assert "客单价" in joined and "average order value" in joined
