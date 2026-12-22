"""Conversion-rate denominator: classify visits columns, auto-pick a clear traffic column,
or ask when ambiguous / click-only / same-grain total magnitude fails.

All tables here are invented (neutral names, fictional numbers). No employer data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, intake
from aib.workspace import Workspace


# --------------------------------------------------------------------------- helpers


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_tables(folder: Path, frames: dict[str, pd.DataFrame]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return folder


def _base_answers(**extra):
    a = {
        "date_column": "day",
        "order_id": "order_id",
        "template": "orders",
        "dimensions": [],
        "north_star": "amount",
        "single_point_share": 0.5,
        "reversal_column": "none",
        "unit_price": "none",
        "sum_columns": [],
    }
    a.update(extra)
    return a


def _confirm(ws, answers):
    """confirm, answering any agg: follow-ups as additive so the denominator question can surface."""
    ans = dict(answers)
    for _ in range(8):
        try:
            return intake.confirm(ws, ans)
        except intake.NeedsAnswers as need:
            only_agg = all(i.startswith("agg:") for i in need.ids)
            if only_agg:
                for qid in need.ids:
                    ans[qid] = "additive"
                continue
            raise
    raise AssertionError("too many agg follow-ups")


def _daily_shop(n=60, **cols):
    """One row per day: amount + order_id + extra numeric columns."""
    data = {
        "day": pd.date_range("2024-01-01", periods=n),
        "order_id": range(1, n + 1),
        "amount": [12.5 + (i % 7) for i in range(n)],
    }
    data.update(cols)
    return pd.DataFrame(data)


def _option_values(q):
    return [o["value"] if isinstance(o, dict) else o for o in q["options"]]


def _ask_text(q):
    ask = q["ask"]
    if isinstance(ask, dict):
        return ask
    return {"en": ask, "zh": ask}


# --------------------------------------------------------------------------- unit: name classification


class TestClassifyVisitsColumnName:
    def test_clear_visit_stems(self):
        for name in ("site_visits", "sessions", "web_visits", "app_visitors", "page_views",
                     "pageviews", "traffic", "uv", "pv", "访问量", "访客数", "会话数"):
            assert draft.classify_visits_column_name(name) == "visit", name

    def test_clear_click_stems(self):
        for name in ("ad_clicks", "promo_clicks", "clicks", "impressions", "ad_impression",
                     "reach", "点击量", "曝光数", "展现", "触达"):
            assert draft.classify_visits_column_name(name) == "click", name

    def test_unclear_or_mixed(self):
        for name in ("funnel_cnt_a", "funnel_cnt_b", "metric_x", "visits_clicks", "click_sessions"):
            assert draft.classify_visits_column_name(name) == "unclear", name


# --------------------------------------------------------------------------- positive 1: single clear visit denominator


def test_single_clear_visit_builds_conversion_without_asking(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(site_visits=[800 + (i % 5) * 10 for i in range(60)]),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    _confirm(ws, _base_answers(
        measure_columns=["amount", "site_visits"],
        measure_roles={"amount": "amount", "site_visits": "visits"},
    ))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "conversion" in model["metrics"]
    assert model["metrics"]["conversion"]["denominator"] == "site_visits"
    draft_q = {q["id"] for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]}
    assert "conversion_denominator" not in draft_q


# --------------------------------------------------------------------------- positive 2: visit + clicks → pick visit, not click


def test_visit_plus_clicks_auto_picks_visit_not_click_order_independent(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            sessions=[900 + (i % 6) * 8 for i in range(60)],
            ad_clicks=[120 + (i % 4) * 3 for i in range(60)],
            promo_clicks=[40 + (i % 3) for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    # Put click columns before the clear visit column so a silent "first wins" would pick wrong.
    _confirm(ws, _base_answers(
        measure_columns=["amount", "ad_clicks", "promo_clicks", "sessions"],
        measure_roles={
            "amount": "amount",
            "ad_clicks": "visits",
            "promo_clicks": "visits",
            "sessions": "visits",
        },
    ))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == "sessions"
    assert "conversion_denominator" not in {
        q["id"] for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]
    }


# --------------------------------------------------------------------------- positive 3: ambiguity → NeedsAnswers


def test_two_clear_visit_columns_asks_and_does_not_write_model(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    assert not (ws / "model.yaml").exists()
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "web_visits", "app_visits"],
            measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
        ))
    assert need.value.ids == ["conversion_denominator"]
    q = need.value.questions[0]
    opts = set(_option_values(q))
    assert {"web_visits", "app_visits", "none"} <= opts
    ask = str(q["ask"])
    assert "web_visits" in ask and "app_visits" in ask
    # bilingual: question stored in draft must be usable in both languages
    stored = {x["id"]: x for x in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]}
    sq = stored["conversion_denominator"]
    assert "暂不建转化率" in str(sq) or any(
        (o.get("label") or {}).get("zh") == "暂不建转化率" or o.get("label") == "暂不建转化率"
        or "暂不建转化率" in str(o)
        for o in sq["options"] if isinstance(o, dict)
    ) or "暂不建转化率" in str(sq["ask"])
    assert "Do not build conversion rate" in str(sq) or "Do not build conversion rate" in ask
    assert not (ws / "model.yaml").exists()


def test_unclear_funnel_columns_ask(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            funnel_cnt_a=[400 + (i % 5) * 6 for i in range(60)],
            funnel_cnt_b=[350 + (i % 4) * 5 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "funnel_cnt_a", "funnel_cnt_b"],
            measure_roles={"amount": "amount", "funnel_cnt_a": "visits", "funnel_cnt_b": "visits"},
        ))
    assert need.value.ids == ["conversion_denominator"]
    assert {"funnel_cnt_a", "funnel_cnt_b", "none"} <= set(_option_values(need.value.questions[0]))
    assert not (ws / "model.yaml").exists()


def test_same_grain_total_smaller_than_numerator_asks(tmp_path):
    """Candidate denominator total < order count at the same grain → ask (not silent)."""
    n = 60
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            n=n,
            # totals deliberately below order count (60)
            tiny_visits=[0.5] * n,  # sum = 30 < 60
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "tiny_visits"],
            measure_roles={"amount": "amount", "tiny_visits": "visits"},
        ))
    assert need.value.ids == ["conversion_denominator"]
    assert not (ws / "model.yaml").exists()


def test_answering_denominator_builds_conversion(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    base = _base_answers(
        measure_columns=["amount", "web_visits", "app_visits"],
        measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
    )
    with pytest.raises(intake.NeedsAnswers):
        _confirm(ws, base)
    _confirm(ws, {**base, "conversion_denominator": "app_visits"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == "app_visits"


def test_answering_none_skips_conversion(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    base = _base_answers(
        measure_columns=["amount", "web_visits", "app_visits"],
        measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
    )
    with pytest.raises(intake.NeedsAnswers):
        _confirm(ws, base)
    _confirm(ws, {**base, "conversion_denominator": "none"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "conversion" not in model["metrics"]
    # identity that multiplies visits × conversion must also be absent
    assert not any(
        "conversion" in (ident.get("id") or "") or "conversion" in (ident.get("factors") or [])
        for ident in model.get("identities") or []
    )
    assert "web_visits" in model["metrics"] and "app_visits" in model["metrics"]


def test_zh_ask_text_matches_en_structure(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="zh")
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "web_visits", "app_visits"],
            measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
        ))
    q = need.value.questions[0]
    assert q["id"] == "conversion_denominator"
    ask = str(q["ask"])
    assert "web_visits" in ask and "app_visits" in ask
    labels = []
    for o in q["options"]:
        if isinstance(o, dict):
            lab = o.get("label")
            labels.append(lab if isinstance(lab, str) else str(lab))
        else:
            labels.append(str(o))
    blob = ask + " ".join(labels)
    assert "转化率" in blob or "分母" in blob
    assert any("暂不" in x or x == "none" or (isinstance(o, dict) and o.get("value") == "none")
               for o, x in zip(q["options"], labels))


# --------------------------------------------------------------------------- positive 4: clicks only → ask; none keeps base metrics


def test_clicks_only_asks_even_when_click_total_exceeds_orders(tmp_path):
    n = 60
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            n=n,
            ad_clicks=[200 + (i % 4) * 3 for i in range(n)],  # sum >> order count
            promo_clicks=[80 + (i % 3) for i in range(n)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "ad_clicks", "promo_clicks"],
            measure_roles={"amount": "amount", "ad_clicks": "visits", "promo_clicks": "visits"},
        ))
    assert need.value.ids == ["conversion_denominator"]
    q = need.value.questions[0]
    opts = set(_option_values(q))
    assert {"ad_clicks", "promo_clicks", "none"} <= opts
    ask = str(q["ask"]).lower()
    assert "click" in ask or "impression" in ask or "中间" in str(q["ask"]) or "mid" in ask
    assert not (ws / "model.yaml").exists()


def test_clicks_only_none_keeps_base_metrics_without_conversion(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            ad_clicks=[200 + (i % 4) * 3 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    base = _base_answers(
        measure_columns=["amount", "ad_clicks"],
        measure_roles={"amount": "amount", "ad_clicks": "visits"},
    )
    with pytest.raises(intake.NeedsAnswers):
        _confirm(ws, base)
    _confirm(ws, {**base, "conversion_denominator": "none"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "conversion" not in model["metrics"]
    assert "amount" in model["metrics"] and "ad_clicks" in model["metrics"]
    assert "id_count" in model["metrics"] and "per_id" in model["metrics"]
    assert not any("conversion" in (ident.get("factors") or []) for ident in model.get("identities") or [])


def test_clicks_only_explicit_column_builds_conversion(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            ad_clicks=[200 + (i % 4) * 3 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    base = _base_answers(
        measure_columns=["amount", "ad_clicks"],
        measure_roles={"amount": "amount", "ad_clicks": "visits"},
    )
    with pytest.raises(intake.NeedsAnswers):
        _confirm(ws, base)
    _confirm(ws, {**base, "conversion_denominator": "ad_clicks"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == "ad_clicks"


# --------------------------------------------------------------------------- counterexample 1: no visits → unchanged


def test_amount_only_unchanged_no_conversion_question(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            cost=[4.0 + (i % 3) for i in range(60)],
            pieces=[1 + (i % 4) for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    _confirm(ws, _base_answers(
        measure_columns=["amount", "cost", "pieces"],
        measure_roles={"amount": "amount", "cost": "cost", "pieces": "quantity"},
        north_star="amount",
    ))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "conversion" not in model["metrics"]
    assert {"amount", "cost", "pieces", "id_count", "per_id"} <= set(model["metrics"])
    assert "conversion_denominator" not in {
        q["id"] for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]
    }


# --------------------------------------------------------------------------- counterexample 2: records_as_visits preserved


def test_records_as_visits_unchanged_without_visits_role(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "orders": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=40),
            "order_id": range(1, 41),
            "amount": [20.0 + i for i in range(40)],
            "channel": (["web", "app"] * 20),
        }),
        "hits": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=40),
            "channel": (["web", "app"] * 20),
            "hit_key": range(1000, 1040),
        }),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en", main="orders")
    _confirm(ws, _base_answers(
        main_table="orders",
        date_column="day",
        measure_columns=["amount"],
        measure_roles={"amount": "amount"},
        dimensions=["channel"],
        **{"kind:hits": "business", "link:orders.channel>hits.channel": "yes",
           "role:hits.hit_key": "records", "agg:hits.hit_key": "distinct_count"},
    ))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "conversion" in model["metrics"]
    assert model["metrics"]["conversion"]["denominator"] == "hit_key"
    assert "conversion_denominator" not in {
        q["id"] for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]
    }


# --------------------------------------------------------------------------- counterexample 3: old model.yaml must not leak


def test_old_model_yaml_not_used_as_confirmed_denominator(tmp_path):
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(
            web_visits=[700 + (i % 5) * 9 for i in range(60)],
            app_visits=[500 + (i % 4) * 7 for i in range(60)],
        ),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    # Stale workspace leftover from a previous confirm — must not be treated as this round's answer.
    (ws / "model.yaml").write_text(yaml.safe_dump({
        "north_star": "amount",
        "measures": {},
        "metrics": {
            "conversion": {
                "kind": "ratio",
                "numerator": "id_count",
                "denominator": "web_visits",
                "status": "proposed",
            }
        },
        "identities": [],
        "dimensions": {},
        "priorities": {},
        "comparisons": [],
    }, allow_unicode=True, sort_keys=False), encoding="utf-8")
    old = (ws / "model.yaml").read_text(encoding="utf-8")
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, _base_answers(
            measure_columns=["amount", "web_visits", "app_visits"],
            measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
        ))
    assert need.value.ids == ["conversion_denominator"]
    # No new model written; leftover file must be unchanged (not rewritten from old den).
    assert (ws / "model.yaml").read_text(encoding="utf-8") == old
    # Answering a different column must win over the stale file.
    _confirm(ws, _base_answers(
        measure_columns=["amount", "web_visits", "app_visits"],
        measure_roles={"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
        conversion_denominator="app_visits",
    ))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == "app_visits"


# --------------------------------------------------------------------------- counterexample 4: single-day dip must not force ask


def test_single_day_dip_does_not_ask_when_total_ok(tmp_path):
    n = 60
    visits = [100] * n
    visits[3] = 0  # one day with zero visits while there is still an order that day
    tables = _write_tables(tmp_path / "tables", {
        "sales": _daily_shop(n=n, site_visits=visits),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    _confirm(ws, _base_answers(
        measure_columns=["amount", "site_visits"],
        measure_roles={"amount": "amount", "site_visits": "visits"},
    ))
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == "site_visits"
    assert "conversion_denominator" not in {
        q["id"] for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]
    }


# --------------------------------------------------------------------------- multi-table same column name


def test_conflicted_visits_metric_id_uses_source_prefix(tmp_path):
    n = 40
    tables = _write_tables(tmp_path / "tables", {
        "orders": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=n),
            "order_id": range(1, n + 1),
            "amount": [15.0 + (i % 5) for i in range(n)],
            "channel": (["web", "app"] * (n // 2)),
            "traffic": [10 + (i % 3) for i in range(n)],  # unclear-ish name on main; role visits
        }),
        "traffic": pd.DataFrame({
            "day": pd.date_range("2024-01-01", periods=n),
            "channel": (["web", "app"] * (n // 2)),
            "traffic": [900 + (i % 6) * 8 for i in range(n)],  # clear total on side table
        }),
    })
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en", main="orders")
    base = _base_answers(
        main_table="orders",
        date_column="day",
        measure_columns=["amount", "traffic"],
        measure_roles={"amount": "amount", "traffic": "visits"},
        dimensions=["channel"],
        **{
            "kind:traffic": "business",
            "link:orders.channel>traffic.channel": "yes",
            "role:traffic.traffic": "visits",
        },
    )
    with pytest.raises(intake.NeedsAnswers) as need:
        _confirm(ws, base)
    assert need.value.ids == ["conversion_denominator"]
    opts = set(_option_values(need.value.questions[0]))
    # Both sides kept with table-qualified metric ids when the bare name conflicts.
    assert "none" in opts
    qualified = {o for o in opts if "__" in o}
    assert qualified, f"expected source__col options, got {opts}"
    chosen = sorted(qualified)[0]
    _confirm(ws, {**base, "conversion_denominator": chosen})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == chosen
    assert chosen in model["metrics"]


# --------------------------------------------------------------------------- draft.confirm path


def test_draft_confirm_supports_conversion_denominator_answer(tmp_path):
    data = tmp_path / "shop.csv"
    _daily_shop(
        web_visits=[700 + (i % 5) * 9 for i in range(60)],
        app_visits=[500 + (i % 4) * 7 for i in range(60)],
    ).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang="en")
    base = {
        "date_column": "day",
        "order_id": "order_id",
        "template": "orders",
        "north_star": "amount",
        "dimensions": [],
        "single_point_share": 0.5,
        "role:order_id": "skip",
        "role:amount": "amount",
        "role:web_visits": "visits",
        "role:app_visits": "visits",
    }
    with pytest.raises(intake.NeedsAnswers) as need:
        draft.confirm(ws, base)
    assert need.value.ids == ["conversion_denominator"]
    assert not (ws / "model.yaml").exists()
    draft.confirm(ws, {**base, "conversion_denominator": "web_visits"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["metrics"]["conversion"]["denominator"] == "web_visits"


def test_this_file_sha256_is_stable_marker():
    """Presence check so red/green logs name this module; hash recorded outside the assertion."""
    path = Path(__file__).resolve()
    assert path.name == "test_conversion_denominator_disambiguation.py"
    assert len(_sha256(path)) == 64
