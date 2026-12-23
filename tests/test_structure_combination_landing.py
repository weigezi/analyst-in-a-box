"""A dimension derived from the analysed metric stays out of causes and combination landings.

Fictional orders only. Real path: intake.init → intake.confirm → run →
report.render / reportpage.render. A native-dimension workspace with no
derived column is the control: its combination landing stays.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402
import test_combination_conclusion as combo  # noqa: E402
import test_structure_cause_pr31_e2e as e2e  # noqa: E402

from aib import intake
from aib.run import run
from aib.structure_cause import dimension_comes_from_metric
from aib.workspace import Workspace


def _landings(state: dict) -> list[dict]:
    found = []
    for cut in state.get("cuts") or []:
        if cut.get("role") == "combination" and isinstance(cut.get("landing"), dict):
            found.append(cut["landing"])
        nested = cut.get("combination")
        if isinstance(nested, dict) and isinstance(nested.get("landing"), dict):
            found.append(nested["landing"])
        for extra in cut.get("combinations") or []:
            if isinstance(extra, dict) and isinstance(extra.get("landing"), dict):
                found.append(extra["landing"])
    for combo_row in (state.get("narrative") or {}).get("combinations") or []:
        if isinstance(combo_row, dict) and isinstance(combo_row.get("landing"), dict):
            found.append(combo_row["landing"])
    return found


def _conclusion(texts: dict, lang: str) -> str:
    heading = "结论" if lang == "zh" else "Conclusion"
    return e2e._section(texts[f"md_{lang}"], heading)


def _html_has(texts: dict, lang: str, needle: str) -> bool:
    return needle in texts[f"html_{lang}"]


def _amount_workspace(tmp_path: Path):
    paths = e2e._write_tables(tmp_path / "tables", {"orders": e2e._multi_row_orders()})
    ws = tmp_path / "ws"
    draft = intake.init(paths, ws, lang="en")
    props = e2e._proposals(draft)
    out, _ = e2e._confirm(ws, draft, dict(
        date_column="dt", order_id="order_id", template="orders",
        measure_columns=["amount"], measure_roles={"amount": "amount"},
        dimensions=["channel", "region"], single_point_share=0.5,
    ))
    return ws, out, props["per_key_ratio"]["dimension"], props["per_key_rows"]["dimension"]


def test_derived_band_alone_is_not_named_main_or_secondary(tmp_path):
    ws, out, amount_band, _rows_band = _amount_workspace(tmp_path)
    W, state, texts = e2e._run_cut(ws, out["first_run"], "amount", amount_band, tmp_path / "out")
    assert dimension_comes_from_metric(W, "amount", amount_band)
    narr = state.get("narrative") or {}
    main = narr.get("main") or {}
    secondary = narr.get("secondary") or {}
    assert main.get("dimension") != amount_band, main
    assert secondary.get("dimension") != amount_band, secondary
    zh_label = e2e._dim_label(W, amount_band, "zh")
    en_label = e2e._dim_label(W, amount_band, "en")
    for lang, label in (("zh", zh_label), ("en", en_label)):
        conclusion = _conclusion(texts, lang)
        assert f"{label}=" not in conclusion, conclusion
        assert not _html_has(texts, lang, f"{label}="), texts[f"html_{lang}"][:1500]
    for landing in _landings(state):
        assert amount_band not in (landing.get("dimensions") or []), landing
        assert landing.get("from") not in ("main", "secondary") or amount_band not in (landing.get("dimensions") or [])


def test_derived_band_does_not_enter_combination_landings(tmp_path):
    ws, out, amount_band, rows_band = _amount_workspace(tmp_path)
    W = Workspace(ws)
    assert dimension_comes_from_metric(W, "amount", amount_band)
    assert not dimension_comes_from_metric(W, "amount", rows_band)
    state = run(W, {**out["first_run"], "metric": "amount", "dimensions": ["channel"]}, out_dir=tmp_path / "out")
    assert not state.get("blocked"), state.get("errors")
    texts = e2e._render_both(W, state)
    for landing in _landings(state):
        assert amount_band not in (landing.get("dimensions") or []), landing
    zh_label = e2e._dim_label(W, amount_band, "zh")
    en_label = e2e._dim_label(W, amount_band, "en")
    for lang, label in (("zh", zh_label), ("en", en_label)):
        conclusion = _conclusion(texts, lang)
        assert f"{label}=" not in conclusion, conclusion
        assert f"{label}=" not in texts[f"html_{lang}"]


def test_native_dimensions_still_record_combination_landings(tmp_path):
    root = c4.write_ws(tmp_path / "ws", combo._secondary_frame(), tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=1)
    combos = combo._combo_records(rec)
    by_from = {c["landing"]["from"]: c for c in combos}
    assert set(by_from) == {"main", "secondary"}
    for origin in ("main", "secondary"):
        landing = by_from[origin]["landing"]
        assert "alpha" in landing["dimensions"]
        combo._assert_combo_in_md_and_html(root, rec, landing, by_from[origin]["shares"])
