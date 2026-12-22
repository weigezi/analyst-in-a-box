"""With a business hypothesis in world, combination lines omit the unconfirmed-reason tag.

Judgment matches the existing empty-world check: no hypothesis when mechanisms and
events are both empty. Synthetic neutral amounts. Does not edit
test_combination_conclusion.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import report
from aib.report import pct
from aib.reportpage import Nums, _three_lines
from aib.workspace import Workspace


def _secondary_frame():
    cells = [
        {"alpha": "a", "late": "m", "band": "x", "amount_base": 20, "amount_cur": 170},
        {"alpha": "a", "late": "n", "band": "x", "amount_base": 60, "amount_cur": 70},
        {"alpha": "c", "late": "x", "band": "p", "amount_base": 15, "amount_cur": 155},
        {"alpha": "c", "late": "x", "band": "q", "amount_base": 25, "amount_cur": 35},
        {"alpha": "rest", "late": "m", "band": "x", "amount_base": 20, "amount_cur": 28},
        {"alpha": "rest", "late": "x", "band": "p", "amount_base": 20, "amount_cur": 26},
        {"alpha": "noise", "late": "x", "band": "x", "amount_base": 200, "amount_cur": 212},
    ]
    return c4.pair(cells)


def _combo_records(rec) -> list[dict]:
    found = []
    for cut in rec["cuts"]:
        if cut.get("role") == "combination" and cut.get("landing") and cut.get("shares"):
            found.append({"landing": cut["landing"], "shares": cut["shares"]})
        nested = cut.get("combination")
        if (isinstance(nested, dict) and nested.get("role") == "combination"
                and nested.get("landing") and nested.get("shares")):
            found.append({"landing": nested["landing"], "shares": nested["shares"]})
    return found


def _strip_html(text: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", text).replace("\x00", "")


def _html_where(ws, rec, lang="zh") -> str:
    tl = _three_lines(ws, rec, lang, Nums(lang=lang, state=rec))
    return "\n".join(_strip_html(x) for x in tl["where"])


def _assert_landing_and_shares_in(text: str, landing: dict, shares: dict):
    for dim, val in zip(landing["dimensions"], landing["values"]):
        assert f"{dim}={val}" in text, (dim, val, text)
    assert pct(abs(shares["cross"]), signed=False) in text
    for side in shares["sides"]:
        assert pct(side["share"], signed=False) in text
        assert f"{side['dimension']}={side['value']}" in text


def _write_hypothesis(root: Path) -> None:
    """Non-empty mechanisms: the existing empty-world check treats this as a hypothesis present."""
    world = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    assert world["mechanisms"] == [] and world["events"] == []
    world["mechanisms"] = [{
        "id": "mech_neutral",
        "claim": {"en": "a known mechanism", "zh": "一条已知机制"},
        "direction": "higher",
        "metrics": ["amount"],
        "source": {"kind": "user"},
        "status": "confirmed",
    }]
    (root / "world.yaml").write_text(yaml.safe_dump(world, allow_unicode=True, sort_keys=False), encoding="utf-8")
    world2 = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    assert world2["mechanisms"] and world2["events"] == []


def test_with_hypothesis_writes_landing_without_unconfirmed_tag(tmp_path):
    root = c4.write_ws(tmp_path / "ws", _secondary_frame(), tables=c4.DRILL)
    _write_hypothesis(root)
    rec = c4.run_at(root, max_depth=1)
    main = next(c for c in _combo_records(rec) if c["landing"]["from"] == "main")
    ws = Workspace(root)
    zh = c4.section(report.render(ws, rec, lang="zh"), "结论")
    en = c4.section(report.render(ws, rec, lang="en"), "Conclusion")
    _assert_landing_and_shares_in(zh, main["landing"], main["shares"])
    _assert_landing_and_shares_in(en, main["landing"], main["shares"])
    assert "业务原因还没证实" not in zh
    assert "business reason not yet confirmed" not in en.lower()
    where_zh = _html_where(ws, rec, "zh")
    where_en = _html_where(ws, rec, "en")
    _assert_landing_and_shares_in(where_zh, main["landing"], main["shares"])
    _assert_landing_and_shares_in(where_en, main["landing"], main["shares"])
    assert "业务原因还没证实" not in where_zh
    assert "business reason not yet confirmed" not in where_en.lower()
