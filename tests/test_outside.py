"""C4 outside-network scan: explored runs only, always reported, never the headline."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib.report import render
from aib.workspace import Workspace


FAMILIES = {
    "geography": {"columns": ["region"], "use": "drill"},
    "other": {"columns": ["payment_method"], "use": "filter_only"},
}
COV_KEYS = {"family_order", "family_order_source", "in_network_dimensions", "drilled",
            "outside_eligible", "in_network_share"}
ALT_KEYS = {"dimension", "top1_key", "share_of_change", "surprise", "d_standalone", "revise_card_suggested"}


def _frame():
    return c4.pair([
        {"region": "north", "payment_method": "ZZPAY", "amount_base": 10, "amount_cur": 80},
        {"region": "south", "payment_method": "card", "amount_base": 10, "amount_cur": 10},
    ])


def _explored(tmp, df=None, families=None, **kw):
    return c4.write_ws(tmp / "ws", df if df is not None else _frame(),
                       families=families or FAMILIES, explored=True, **kw)


def _texts(root, rec):
    ws = Workspace(root)
    return render(ws, rec, "en"), render(ws, rec, "zh")


def test_outside_section_is_present_and_kept_out_of_the_conclusion(tmp_path):
    root = _explored(tmp_path)
    rec = c4.run_at(root)
    assert rec["outside_network"]["status"] == "ok"
    assert rec["outside_network"]["top"][0]["dimension"] == "payment_method"
    assert rec["outside_network"]["top"][0]["top1_key"] == "ZZPAY"
    assert rec["outside_network"]["top"][0]["reach"] == "outside_network"
    assert rec["outside_network"]["top"][0]["rule"] == "outside_scan"
    assert COV_KEYS <= set(rec["network_coverage"])
    assert ALT_KEYS <= set(rec["alternative"])
    assert rec["alternative"]["dimension"] == "payment_method"
    en, zh = _texts(root, rec)
    for text, title, label in (
        (en, "Checked outside the network", "outside the network, definitions unverified"),
        (zh, "网络外核对", "网络外，未经口径验证"),
    ):
        assert title in text
        assert "ZZPAY" in text
        assert label in text
        conclusion = c4.section(text, "Conclusion" if text is en else "结论")
        assert "ZZPAY" not in conclusion
        assert label not in conclusion
    assert "payment_method" not in [c["dimension"] for c in rec["cuts"]]


def test_no_outside_column_still_writes_the_section(tmp_path):
    df = c4.pair([
        {"region": "north", "amount_base": 10, "amount_cur": 40},
        {"region": "south", "amount_base": 10, "amount_cur": 10},
    ])
    root = _explored(tmp_path, df, {"geography": {"columns": ["region"], "use": "drill"}})
    rec = c4.run_at(root)
    assert rec["outside_network"]["status"] == "ok"
    assert rec["outside_network"]["columns"] == []
    assert COV_KEYS <= set(rec["network_coverage"])
    assert ALT_KEYS <= set(rec["alternative"])
    assert rec["alternative"]["dimension"] is None
    en, zh = _texts(root, rec)
    assert "No cut-eligible single column sat outside the network." in en
    assert "网络里没有漏到外面的、可以单列切开的列。" in zh
    assert "Checked outside the network" in en
    assert "Network coverage" in en and "Alternative" in en and "Residual" in en


def test_scan_error_is_recorded_and_does_not_block(tmp_path, monkeypatch):
    root = _explored(tmp_path)

    def boom(ws, s):
        raise RuntimeError("scan blew up")

    monkeypatch.setattr("aib.route._scan_outside", boom)
    rec = c4.run_at(root)
    assert rec["outside_network"]["status"] == "error"
    assert any(e.get("outside_network") for e in rec["errors"])
    assert rec["blocked"] is False
    cut_errors = next(c for c in rec["checks"] if c["check"] == "cut_errors")
    assert cut_errors["pass"] is True
    en, zh = _texts(root, rec)
    assert "The outside-network scan did not finish. The run continued." in en
    assert "网络外核对没有完成。这次运行继续往下走了。" in zh
    assert "scan blew up" not in c4.section(en, "Conclusion")
    assert "scan blew up" not in c4.section(zh, "结论")


def test_partial_and_all_skipped(tmp_path, monkeypatch):
    df = c4.pair([
        {"region": "north", "payment_method": "ZZPAY", "device": "phone", "amount_base": 10, "amount_cur": 40},
        {"region": "south", "payment_method": "card", "device": "web", "amount_base": 10, "amount_cur": 12},
    ])
    families = {
        "geography": {"columns": ["region"], "use": "drill"},
        "other": {"columns": ["payment_method", "device"], "use": "filter_only"},
    }
    root = _explored(tmp_path, df, families)
    real = __import__("aib.search", fromlist=["candidate"]).candidate

    def one_error(ws, metric, dim, base, cur, filters):
        if dim == "device":
            return {"dimension": dim, "error": "cannot cut device", "score": -1.0}
        return real(ws, metric, dim, base, cur, filters)

    monkeypatch.setattr("aib.search.candidate", one_error)
    rec = c4.run_at(root)
    assert rec["outside_network"]["status"] == "partial"
    assert {c["dimension"] for c in rec["outside_network"]["columns"]} == {"payment_method"}
    assert any(s["dimension"] == "device" for s in rec["outside_network"]["skipped"])
    en, _zh = _texts(root, rec)
    assert "Some cut-eligible columns outside the network were checked; others were skipped." in en

    def all_error(ws, metric, dim, base, cur, filters):
        if dim in ("device", "payment_method"):
            return {"dimension": dim, "error": "cannot cut", "score": -1.0}
        return real(ws, metric, dim, base, cur, filters)

    monkeypatch.setattr("aib.search.candidate", all_error)
    rec2 = c4.run_at(root)
    assert rec2["outside_network"]["status"] == "all_skipped"
    assert rec2["outside_network"]["columns"] == []
    en2, zh2 = _texts(root, rec2)
    assert "No cut-eligible column outside the network could be cut." in en2
    assert "网络外可以单列切开的列，这一次都没能切开。" in zh2


def test_top_three_by_share(tmp_path):
    # Factorial: p1's top value carries the most of the change, p4 the least.
    cells = []
    for p1 in ("A", "B"):
        for p2 in ("A", "B"):
            for p3 in ("A", "B"):
                for p4 in ("A", "B"):
                    extra = (20 if p1 == "A" else 0) + (8 if p2 == "A" else 0) + (3 if p3 == "A" else 0) + (1 if p4 == "A" else 0)
                    cells.append({
                        "region": "north" if p1 == "A" else "south",
                        "p1": p1, "p2": p2, "p3": p3, "p4": p4,
                        "amount_base": 10, "amount_cur": 10 + extra,
                    })
    families = {
        "geography": {"columns": ["region"], "use": "drill"},
        "other": {"columns": ["p1", "p2", "p3", "p4"], "use": "filter_only"},
    }
    root = _explored(tmp_path, c4.pair(cells), families)
    rec = c4.run_at(root)
    block = rec["outside_network"]
    assert block["status"] == "ok"
    assert [c["dimension"] for c in block["columns"]] == ["p1", "p2", "p3", "p4"]
    assert [c["dimension"] for c in block["top"]] == ["p1", "p2", "p3"]
    shares = [abs(c["share_of_change"] or 0) for c in block["top"]]
    assert shares == sorted(shares, reverse=True)
    assert abs(block["columns"][3]["share_of_change"]) < shares[-1]


def test_legacy_report_has_no_outside_section(tmp_path):
    df = c4.pair([
        {"region": "north", "amount_base": 10, "amount_cur": 30},
        {"region": "south", "amount_base": 10, "amount_cur": 10},
    ])
    root = c4.write_ws(tmp_path / "ws", df)
    rec = c4.run_at(root)
    en, zh = _texts(root, rec)
    assert "Checked outside the network" not in en
    assert "网络外核对" not in zh
    assert "outside the network, definitions unverified" not in en
    assert "reach" not in rec["cuts"][0]
