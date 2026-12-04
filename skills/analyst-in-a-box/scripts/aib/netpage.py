"""The business knowledge graph as one self-contained HTML page.

`aib network --workspace W` reads model.yaml (the metric tree) and world.yaml (the business world description)
and writes W/knowledge.html: a force-directed network with a detail panel and a legend of how far each part can be
trusted. The page draws only what the files contain. It adds no node and no claim; where a record has no source
or status of its own, the page says so instead of filling the gap.

Trust tiers are derived from `source.kind` and `status` of the record alone (see `tier_of`).
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path

import yaml

from .report import SOURCE_KINDS
from .workspace import Workspace, label

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "network"

FACT_KINDS = ("user", "system_record", "data", "formula")
INFERENCE_KINDS = ("general_knowledge", "demo_setting", "inferred")
TIERS = ("fact", "confirm", "inference", "retired", "none")
_WEAKNESS = {"fact": 0, "confirm": 1, "inference": 2}

UI = {
    "en": {
        "page_title": "Business knowledge graph", "tab_tree": "Metric tree", "tab_world": "Business world description",
        "tabs_label": "Views", "legend": "How far to trust it", "legend_more": "What the outlines mean",
        "tier_fact": "Fact", "tier_confirm": "To confirm", "tier_inference": "AI inference", "tier_retired": "Retired",
        "text_fact": "A person said it, or it comes from a system record, the data or arithmetic, and it is confirmed.",
        "text_confirm": "Proposed, or taken from a document. Nobody has confirmed it yet.",
        "text_inference": "General knowledge or a setting of the demo. A draft until a person confirms it.",
        "text_retired": "Kept for history. Never used in an analysis.",
        "tier_none": "No source recorded", "text_none": "The model uses it, but no record says where it came from.",
        "badge_none": "no source", "banner_none": "no source recorded",
        "no_record_metric": "This metric appears in the model but no record says where it came from.",
        "badge_confirm": "to confirm", "badge_inference": "inference", "badge_retired": "retired",
        "banner_inference": "inference: a draft until a person confirms it",
        "banner_confirm": "to confirm: nobody has confirmed this yet",
        "banner_fact": "fact: confirmed, from a person, a record, the data or arithmetic",
        "banner_retired": "retired: kept for history, not used",
        "filter_inference": "Hide AI inference", "cards": "cards", "links": "links",
        "hint_tree": "Hover a card to see how it is cut (tap it on a touch screen).",
        "hint": "Drag a card to move it. Click or press Enter for details. Drag the background to pan.",
        "close": "Close", "source": "Source", "said": "Quoted", "date": "Date", "note": "Note", "status": "Status",
        "refuted": "What data would refute it", "connected": "Connected to", "trust": "Trust",
        "no_source": "The file records no source and no status for this entry.",
        "zoom_in": "Zoom in", "zoom_out": "Zoom out", "zoom_fit": "Fit to screen",
        "kind_metric": "Metric", "kind_north": "North star", "kind_dimension": "Cut", "kind_entity": "Entity",
        "kind_outside": "Outside party", "kind_mechanism": "Mechanism", "kind_event": "Event", "kind_action": "Action",
        "kind_finding": "Finding", "kind_candidate": "Outside candidate",
        "edge_formula": "Formula", "edge_cut": "Cut order", "edge_relation": "Relation", "edge_about": "Link",
        "empty_tree": "model.yaml has no metrics to draw yet.", "empty_world": "world.yaml has no entries yet.",
        "footer": "Drawn only from model.yaml and world.yaml in this workspace. The page adds nothing of its own.",
        "time": "time", "from": "from", "to": "to", "also_called": "Also called", "value_in_data": "Value in the data",
        "dimension": "Dimension", "owner": "Owner", "direction": "Direction", "metrics": "Metrics", "evidence": "Checked against",
        "formula": "Formula", "breaks_into": "Breaks into", "computed_from": "Computed from", "cut_by": "Can be cut by",
        "cut_order": "Cut order", "unordered": "no order recorded", "used_in": "Cuts these metrics (its position in their cut order)",
        "defined_by": "Defined by", "weakest": "Takes the weakest tier of the records it rests on.",
        "no_own_record": "No record of its own; takes the weakest tier of the cut orders that name it.",
        "status_confirmed": "confirmed", "status_proposed": "to confirm", "status_retired": "retired",
        "dir_lower": "lowers it", "dir_higher": "raises it", "dir_sensitive": "moves it either way",
        "of": "of", "column": "column", "table": "table", "scatter": "Scatter again",
    },
    "zh": {
        "page_title": "业务知识图谱", "tab_tree": "指标树", "tab_world": "业务世界描述",
        "tabs_label": "视图", "legend": "可信程度", "legend_more": "轮廓的含义",
        "tier_fact": "事实", "tier_confirm": "待确认", "tier_inference": "AI 推断", "tier_retired": "已作废",
        "text_fact": "有人说过，或来自系统记录、数据、公式，并且已确认。",
        "text_confirm": "还是提议，或来自文档。还没有人确认。",
        "text_inference": "通用常识或演示设定。有人确认之前只是草稿。",
        "text_retired": "留作历史，不再用于分析。",
        "tier_none": "无出处记录", "text_none": "模型里用到了它，但没有任何记录说明它从哪来。",
        "badge_none": "无出处", "banner_none": "无出处记录",
        "no_record_metric": "这个指标出现在模型里，但没有任何记录说明它从哪来。",
        "badge_confirm": "待确认", "badge_inference": "推断", "badge_retired": "已作废",
        "banner_inference": "推断：在有人确认之前只是草稿",
        "banner_confirm": "待确认：还没有人确认过",
        "banner_fact": "事实：已确认，来自某个人、系统记录、数据或公式",
        "banner_retired": "已作废：留作历史，不再使用",
        "filter_inference": "隐藏 AI 推断", "cards": "个节点", "links": "条连线",
        "hint_tree": "把鼠标移到卡片上，看它是怎么切分的（触屏上点一下）。",
        "hint": "拖动卡片可以挪位置，点一下或按回车看详情，拖动空白处可以平移。",
        "close": "关闭", "source": "出处", "said": "原话", "date": "日期", "note": "备注", "status": "状态",
        "refuted": "什么数据能推翻它", "connected": "相连的内容", "trust": "可信程度",
        "no_source": "文件里没有记录这一条的出处和状态。",
        "zoom_in": "放大", "zoom_out": "缩小", "zoom_fit": "适应屏幕",
        "kind_metric": "指标", "kind_north": "北极星指标", "kind_dimension": "维度", "kind_entity": "实体",
        "kind_outside": "外部方", "kind_mechanism": "机制", "kind_event": "事件", "kind_action": "动作",
        "kind_finding": "发现", "kind_candidate": "网络外候选",
        "edge_formula": "公式", "edge_cut": "切分顺序", "edge_relation": "关系", "edge_about": "关联",
        "empty_tree": "model.yaml 里还没有可画的指标。", "empty_world": "world.yaml 里还没有内容。",
        "footer": "只画这个工作目录里 model.yaml 和 world.yaml 的内容，页面自己不添加任何东西。",
        "time": "时间", "from": "自", "to": "至", "also_called": "也叫", "value_in_data": "数据里的取值",
        "dimension": "维度", "owner": "负责人", "direction": "方向", "metrics": "涉及指标", "evidence": "对照的数据",
        "formula": "公式", "breaks_into": "拆成", "computed_from": "算自", "cut_by": "可以按这些维度切",
        "cut_order": "切分顺序", "unordered": "未记录顺序", "used_in": "用来切这些指标（括号里是它在该指标切分顺序里的位置）",
        "defined_by": "定义来自", "weakest": "取它所依据的记录里最弱的一档。",
        "no_own_record": "自己没有记录；取提到它的切分顺序里最弱的一档。",
        "status_confirmed": "已确认", "status_proposed": "待确认", "status_retired": "已作废",
        "dir_lower": "拉低", "dir_higher": "拉高", "dir_sensitive": "双向都会动",
        "of": "的", "column": "列", "table": "表", "scatter": "重新打散",
    },
}


# ---------- trust tiers ----------

def tier_of(rec) -> str:
    """fact / confirm / inference / retired, from the record's own source.kind and status and nothing else.

    Order matters when the two fields disagree: retired wins over everything; an inference source (general
    knowledge, a demo setting) stays an inference even when marked confirmed, because confirming a draft
    does not turn general knowledge into an observation; proposed or document means a person still has to
    confirm; only a person, a system record, the data or arithmetic, confirmed, is a fact. A record with no
    usable source is never a fact.
    """
    src = rec.get("source") if isinstance(rec, dict) else None
    kind = src.get("kind") if isinstance(src, dict) else None
    status = rec.get("status") if isinstance(rec, dict) else None
    if status == "retired":
        return "retired"
    if kind in INFERENCE_KINDS:
        return "inference"
    if status == "proposed" or kind == "document":
        return "confirm"
    if kind in FACT_KINDS and status == "confirmed":
        return "fact"
    return "confirm"


def weakest(tiers) -> str | None:
    """The least trusted live tier among `tiers`; retired only if every one of them is retired."""
    tiers = list(tiers)
    live = [t for t in tiers if t != "retired"]
    if live:
        return max(live, key=_WEAKNESS.__getitem__)
    return "retired" if tiers else None


# ---------- small helpers ----------

def _src(rec, lang: str) -> dict:
    s = rec.get("source") if isinstance(rec.get("source"), dict) else {}
    kind = s.get("kind")
    return {
        "kind": kind or "", "kind_text": SOURCE_KINDS[lang].get(kind, kind or ""),
        "name": label(s["label"], lang) if s.get("label") else str(s.get("ref") or ""),
        "quote": str(s.get("quote") or ""), "date": str(s["date"]) if s.get("date") else "",
        "note": label(s.get("note"), lang), "tier": tier_of(rec),
    }


def _shorten(text: str, lang: str) -> str:
    """The first clause of a long sentence for the card; the whole sentence stays in the panel."""
    text = " ".join(str(text).split())
    limit = 30 if lang == "zh" else 60
    m = re.search(r"[。；;！？!?]|\.\s|,\s|，", text)
    if m and m.end() >= 6:
        text = text[: m.start()]
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _date(x):
    try:
        return dt.date.fromisoformat(str(x))
    except (TypeError, ValueError):
        return None


def _metric_dims(ws: Workspace, name: str, seen=()) -> set:
    """Dimensions every measure behind a metric lists; read from the file, no data loaded."""
    m = ws.metrics.get(name) or {}
    if name in seen:
        return set()
    if m.get("kind") == "ratio":
        parts = [_metric_dims(ws, m.get(k), seen + (name,)) for k in ("numerator", "denominator")]
        return set.intersection(*parts)
    return set((ws.measures.get(m.get("measure")) or {}).get("dimensions") or [])


def _fact(k, v):
    return [k, v]


# ---------- the metric tree ----------

def _tree(ws: Workspace, lang: str, ui: dict) -> dict:
    metrics, dims = ws.metrics, ws.dimensions
    ident = [i for i in (ws.model.get("identities") or []) if i.get("left") in metrics]
    prios = {k: v for k, v in (ws.model.get("priorities") or {}).items() if k in metrics and isinstance(v, dict)}
    ml = lambda m: label((metrics.get(m) or {}).get("label", m), lang)  # noqa: E731
    dl = lambda d: label((dims.get(d) or {}).get("label", d), lang)  # noqa: E731

    # depth below the north star, following the formulas; the cut dimensions form the last row
    north = ws.model.get("north_star") if ws.model.get("north_star") in metrics else None
    depth: dict = {}
    roots = [north] if north else [m for m in metrics if not any(m in i.get("factors", []) for i in ident)]
    frontier = [r for r in roots if r in metrics]
    for r in frontier:
        depth[r] = 0
    while frontier:
        nxt = []
        for i in ident:
            if i["left"] in frontier:
                for f in i.get("factors", []):
                    if f in metrics and f not in depth:
                        depth[f] = depth[i["left"]] + 1
                        nxt.append(f)
        frontier = nxt
    for m in metrics:
        depth.setdefault(m, 1 if depth else 0)

    nodes, edges = [], []
    tiers_of_metric: dict = {m: [] for m in metrics}
    for i in ident:
        for m in [i["left"], *[f for f in i.get("factors", []) if f in metrics]]:
            tiers_of_metric[m].append(tier_of(i))
    ident_by_metric: dict = {m: [] for m in metrics}
    for i in ident:
        for m in [i["left"], *[f for f in i.get("factors", []) if f in metrics]]:
            ident_by_metric[m].append(i)
    op = {"multiply": " × ", "divide": " ÷ "}

    def formula_text(i):
        return f"{ml(i['left'])} = " + op.get(i.get("operator"), " ? ").join(ml(f) for f in i.get("factors", []))

    for m, spec in metrics.items():
        measure = ws.measures.get(spec.get("measure")) or {}
        facts = []
        if spec.get("kind") == "ratio":
            facts.append(_fact(ui["formula"], f"{ml(spec.get('numerator'))} ÷ {ml(spec.get('denominator'))}"))
        elif measure:
            facts.append(_fact(ui["computed_from"], f"{ui['table']} {measure.get('source')} · {measure.get('agg')} {ui['of']} {ui['column']} {measure.get('column') or '*'}"))
        for i in ident:
            if i["left"] == m:
                facts.append(_fact(ui["breaks_into"], op[i["operator"]].join(ml(f) for f in i.get("factors", [])) if i.get("operator") in op else ""))
        allowed = _metric_dims(ws, m)
        order = [d for d in (prios.get(m) or {}).get("order", []) if d in dims]
        rest = sorted(d for d in allowed if d not in order and d in dims)
        if order:
            facts.append(_fact(ui["cut_order"], ", ".join(f"{i} {dl(d)}" for i, d in enumerate(order, 1))))
        if rest:
            facts.append(_fact(ui["cut_by"], ", ".join(dl(d) for d in rest) + f" ({ui['unordered']})"))
        own = ident_by_metric[m]
        t = weakest(tiers_of_metric[m])
        sources = []
        for i in own:
            s = _src(i, lang)
            s["what"] = formula_text(i)
            sources.append(s)
        if t is None:
            t = "none"
        nodes.append({
            "id": f"metric:{m}", "kind": "metric", "north": m == north, "depth": depth[m],
            "label": ml(m), "full": ml(m), "tag": ui["kind_north"] if m == north else ui["kind_metric"],
            "tier": t, "status": "", "sources": sources, "no_source": False,
            "note": ui["weakest"] if len(own) > 1 else (ui["no_record_metric"] if not own else ""), "refuted_by": "", "facts": facts,
        })

    cut_edges: list = []
    used: dict = {}
    for m, pr in prios.items():
        for n, d in enumerate([x for x in pr.get("order", []) if x in dims], 1):
            used.setdefault(d, []).append((m, pr, n))
            cut_edges.append((m, d, n, pr))
    for d, uses in used.items():
        spec = dims[d]
        facts = [_fact(ui["column"], str(spec.get("column", d)))]
        facts.append(_fact(ui["used_in"], ", ".join(f"{ml(m)} ({n})" for m, _, n in uses)))
        nodes.append({
            "id": f"dimension:{d}", "kind": "dimension", "depth": 99, "label": dl(d), "full": dl(d), "tag": ui["kind_dimension"],
            "tier": weakest(tier_of(p) for _, p, _n in uses), "status": "", "sources": [],
            "no_source": False, "note": ui["no_own_record"], "refuted_by": "", "facts": facts,
        })

    for n, i in enumerate(ident):
        for f in i.get("factors", []):
            if f not in metrics:
                continue
            glyph = op.get(i.get("operator"), "").strip()
            if i.get("operator") == "divide" and f == i["factors"][0]:
                glyph = ""
            edges.append(_edge(f"formula:{i.get('id', n)}:{f}", f"metric:{i['left']}", f"metric:{f}", "formula", glyph, i, lang,
                               what=formula_text(i), tag=ui["edge_formula"]))
    for m, d, n, pr in cut_edges:
        edges.append(_edge(f"cut:{m}:{d}", f"metric:{m}", f"dimension:{d}", "cut", str(n), pr, lang,
                           what=f"{ml(m)} → {dl(d)} ({n})", tag=ui["edge_cut"], mode=pr.get("mode")))
    return {"nodes": nodes, "edges": edges}


def _edge(eid, s, t, kind, glyph, rec, lang, what, tag, **extra):
    src = _src(rec, lang)
    return {"id": eid, "s": s, "t": t, "kind": kind, "glyph": glyph, "tier": tier_of(rec), "status": rec.get("status") or "",
            "full": what, "tag": tag, "sources": [src], "refuted_by": label(rec.get("refuted_by"), lang), "facts": [], **extra}


# ---------- the business world description ----------

def _world(ws: Workspace, lang: str, ui: dict) -> dict:
    w = ws.world
    ents = {e["id"]: e for e in w.get("entities", []) if isinstance(e, dict) and "id" in e}
    dims, metrics = ws.dimensions, ws.metrics
    el = lambda e: label((ents.get(e) or {}).get("label", e), lang)  # noqa: E731
    ml = lambda m: label((metrics.get(m) or {}).get("label", m), lang)  # noqa: E731
    nodes, edges = [], []

    def base(rec, kind, text, tag, facts, full=None):
        return {"id": f"{kind}:{rec['id']}", "kind": kind, "label": text, "full": full or text, "tag": tag,
                "tier": tier_of(rec), "status": rec.get("status") or "", "sources": [_src(rec, lang)],
                "no_source": not isinstance(rec.get("source"), dict), "note": "",
                "refuted_by": label(rec.get("refuted_by"), lang), "facts": facts}

    for e in ents.values():
        dim = e.get("dimension")
        outside = bool(e.get("external"))
        facts = []
        if dim:
            facts.append(_fact(ui["dimension"], label((dims.get(dim) or {}).get("label", dim), lang)))
        if e.get("key") is not None:
            facts.append(_fact(ui["value_in_data"], str(e["key"])))
        if e.get("aliases"):
            facts.append(_fact(ui["also_called"], ", ".join(str(a) for a in e["aliases"])))
        tag = ui["kind_outside"] if outside else (label((dims.get(dim) or {}).get("label", dim), lang) if dim else ui["kind_entity"])
        nodes.append(base(e, "entity", el(e["id"]), tag, facts))

    for x in w.get("mechanisms", []):
        facts = []
        if x.get("direction"):
            facts.append(_fact(ui["direction"], ui.get("dir_" + str(x["direction"]), str(x["direction"]))))
        if x.get("metrics"):
            facts.append(_fact(ui["metrics"], ", ".join(ml(m) for m in x["metrics"])))
        text = label(x.get("claim"), lang)
        nodes.append(base(x, "mechanism", _shorten(text, lang), ui["kind_mechanism"], facts, text))

    dated = []
    for x in w.get("events", []):
        a, b = _date(x.get("start")), _date(x.get("end"))
        if b and a and b.year == a.year:
            when = f"{a.isoformat()} – {b.strftime('%m-%d')}"
        elif b:
            when = f"{x.get('start')} – {x.get('end')}"
        else:
            when = f"{ui['from']} {x.get('start')}"
        facts = [_fact(ui["date"], f"{x.get('start')} – {x.get('end') or '…'}")]
        ev = x.get("evidence") or {}
        if ev.get("source"):
            flt = ", ".join(f"{k} = {v}" for k, v in (ev.get("filters") or {}).items())
            facts.append(_fact(ui["evidence"], f"{ev['source']}" + (f" ({flt})" if flt else "")))
        if x.get("metrics"):
            facts.append(_fact(ui["metrics"], ", ".join(ml(m) for m in x["metrics"])))
        text = label(x.get("what"), lang)
        n = base(x, "event", _shorten(text, lang), f"{ui['kind_event']} · {when}", facts, text)
        n["t"] = a.toordinal() if a else None
        n["when"] = str(x.get("start") or "")
        nodes.append(n)
        if a:
            dated.append(a)

    for x in w.get("actions", []):
        owner = label(x.get("owner"), lang)
        text = label(x.get("action"), lang)
        nodes.append(base(x, "action", _shorten(text, lang), f"{ui['kind_action']} · {owner}", [_fact(ui["owner"], owner)], text))

    for x in w.get("findings", []):
        text = label(x.get("observation") or x.get("claim"), lang)
        facts = [_fact(ui["date"], str(x.get("recorded_at") or x.get("run_id") or ""))]
        nodes.append(base(x, "finding", _shorten(text, lang), ui.get("kind_finding", "Finding"), facts, text))

    for x in w.get("candidates", []):
        dim = x.get("dimension") or x.get("column") or x.get("id")
        text = label((ws.dimensions.get(dim) or {}).get("label", dim), lang) if dim else str(x.get("id"))
        facts = [_fact(ui["dimension"], text)]
        if x.get("family"):
            facts.append(_fact("family", str(x["family"])))
        nodes.append(base(x, "candidate", _shorten(text, lang), ui.get("kind_candidate", "Candidate"), facts, text))

    for r in w.get("relations", []):
        s, o = f"entity:{r.get('subject')}", f"entity:{r.get('object')}"
        if r.get("subject") in ents and r.get("object") in ents:
            pred = str(r.get("predicate", "")).replace("_", " ")
            edges.append(_edge(f"relation:{r.get('id')}", s, o, "relation", pred, r, lang,
                               what=f"{el(r['subject'])} {pred} {el(r['object'])}", tag=ui["edge_relation"]))
    for kind, key in (("mechanism", "mechanisms"), ("event", "events"), ("action", "actions")):
        for x in w.get(key, []):
            for e in x.get("entities", []):
                if e in ents:
                    edges.append(_edge(f"about:{kind}:{x['id']}:{e}", f"{kind}:{x['id']}", f"entity:{e}", "about", "", x, lang,
                                       what=f"{next(n['full'] for n in nodes if n['id'] == kind + ':' + x['id'])} → {el(e)}", tag=ui["edge_about"]))
    axis = None
    if dated:
        axis = {"min": min(dated).toordinal(), "max": max(dated).toordinal(), "from": min(dated).isoformat(), "to": max(dated).isoformat()}
    return {"nodes": nodes, "edges": edges, "axis": axis}


# ---------- page ----------

def build_data(ws: Workspace, lang: str | None = None) -> dict:
    lang = lang or ws.lang
    lang = lang if lang in UI else "en"
    ui = UI[lang]
    views = {"tree": _tree(ws, lang, ui), "world": _world(ws, lang, ui)}
    for v in views.values():
        v["counts"] = {t: sum(1 for n in v["nodes"] if n["tier"] == t) for t in TIERS}
    name = label(ws.project.get("name"), lang) or ws.root.name
    return {"lang": lang, "name": name, "ui": ui, "views": views}


def _json_for_script(obj) -> str:
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    for ch, rep in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        s = s.replace(ch, rep)
    return s


def structure_panel(ws: Workspace, lang: str | None = None) -> str:
    """Structure-layer blocks wrapped around the knowledge graph (formation, measures, rules, versions)."""
    from . import intake
    from .run import _hash
    lang = lang or ws.lang
    lang = lang if lang in UI else "en"
    form = intake.formation(ws.root)
    counts = form["counts"]
    labels = {
        "zh": {"banner": "这些每道题都复用，不用重来。", "from_data": "来自数据", "user": "来自你的回答",
               "docs": "来自文档", "person": "只有人能补", "measures": "度量常识", "rules": "规则参数", "ver": "版本"},
        "en": {"banner": "Reused for every question.", "from_data": "From data", "user": "From your answers",
               "docs": "From documents", "person": "Needs a person", "measures": "Measure additivity",
               "rules": "Rule params", "ver": "Versions"},
    }[lang]
    cards = "".join(
        f'<div class="struct-card"><div class="k">{html.escape(lab)}</div><div class="v">{counts.get(key, 0)}</div></div>'
        for key, lab in (("from_data", labels["from_data"]), ("user_answers", labels["user"]),
                         ("from_documents", labels["docs"]), ("needs_a_person", labels["person"])))
    measure_rows = []
    for mid, m in (ws.model.get("measures") or {}).items():
        measure_rows.append(
            f"<tr><td><code>{html.escape(mid)}</code></td><td>{html.escape(str(m.get('agg')))}</td>"
            f"<td>{html.escape(str(m.get('additivity') or ''))}</td>"
            f"<td><code>{html.escape(str(m.get('column') or ''))}</code></td></tr>")
    params = ws.rules.get("params") or {}
    by_src: dict = {}
    for p in params.values():
        src = ((p.get("source") or {}).get("kind") or "?") + "/" + (p.get("status") or "?")
        by_src[src] = by_src.get(src, 0) + 1
    rules_line = ", ".join(f"{k}={v}" for k, v in sorted(by_src.items()))
    vers = "".join(f"<li><code>{f}</code> {_hash(ws.root / f) or '—'}</li>"
                   for f in ("project.yaml", "model.yaml", "rules.yaml", "world.yaml"))
    return f'''<section class="struct-layer" id="structure">
<p class="struct-banner">{html.escape(labels["banner"])}</p>
<div class="struct-cards">{cards}</div>
<details class="struct-block" open><summary>{html.escape(labels["measures"])}</summary>
<table class="struct-table"><tr><th>id</th><th>agg</th><th>additivity</th><th>column</th></tr>
{"".join(measure_rows)}</table></details>
<details class="struct-block" open><summary>{html.escape(labels["rules"])}</summary>
<p class="struct-note">{html.escape(rules_line)}</p></details>
<details class="struct-block"><summary>{html.escape(labels["ver"])}</summary><ul>{vers}</ul></details>
</section>'''


def render(ws: Workspace, lang: str | None = None, data: dict | None = None, structure: bool = True) -> str:
    """The whole page. `structure=False` leaves out the structure-layer sections (the report page shows them itself)."""
    data = data or build_data(ws, lang)
    words = {**data["ui"], "name": data["name"], "lang_code": data["lang"]}
    page = (TEMPLATES / "network.html").read_text(encoding="utf-8")
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: html.escape(str(words.get(m.group(1), m.group(0)))), page)
    # structure, style, script and data go in after the placeholders are filled, so a {{...}} inside a user's text is never read as one
    page = page.replace("<!--KNOWLEDGE-->", knowledge_panel_html(ws, data["lang"]))
    page = page.replace("<!--STRUCTURE-->", structure_html(ws, data["lang"]) if structure else "")
    page = page.replace("<!--STYLE-->", (TEMPLATES / "network.css").read_text(encoding="utf-8"))
    page = page.replace("<!--SCRIPT-->", (TEMPLATES / "network.js").read_text(encoding="utf-8"))
    return page.replace("<!--DATA-->", _json_for_script(data))


def write(ws: Workspace, out: Path | None = None, lang: str | None = None) -> dict:
    data = build_data(ws, lang)
    out = Path(out or ws.root / "knowledge.html")
    out.write_text(render(ws, data=data), encoding="utf-8")
    return {"page": str(out), "lang": data["lang"],
            **{k: {"nodes": len(v["nodes"]), "edges": len(v["edges"])} for k, v in data["views"].items()}}


# ---------- the structure layer: what the workspace has already saved ----------

KN = {
    "zh": {
        "title": "假设卡与记录", "layer": "可读知识",
        "approval": "方向确认", "process": "过程", "industry": "行业", "must_answer": "必答题",
        "families": "切片族", "decompositions": "分解式", "route": "路径", "findings": "发现",
        "candidates": "网络外候选", "to_confirm": "待确认", "shape": "数据形状附录",
        "none": "暂无", "approved": "已确认方向", "not_approved": "尚未确认方向",
        "tier_counts": "可信程度计数（含推断与默认）",
    },
    "en": {
        "title": "Hypothesis card and records", "layer": "Readable knowledge",
        "approval": "Direction approval", "process": "Process", "industry": "Industry", "must_answer": "Must answer",
        "families": "Families", "decompositions": "Decompositions", "route": "Route", "findings": "Findings",
        "candidates": "Outside candidates", "to_confirm": "To confirm", "shape": "Shape appendix",
        "none": "none yet", "approved": "direction approved", "not_approved": "direction not approved yet",
        "tier_counts": "Trust counts (includes inference and default)",
    },
}

ST = {
    "zh": {
        "title": "工作区已沉淀", "layer": "结构层",
        "lead": "这些是工作区里已经存下来、每次提问都会复用的东西。它们不随某一次问答改变，每一项都能在工作区文件里找到。",
        "writes": "这次问答写入工作区：{n} 处",
        "writes_note": "一次提问只读工作区，不改它；要改，请走「纠正」，会留下带出处的记录。",
        "f_title": "这个工作区从哪来",
        "f_from_data": "从数据推出", "f_user_answers": "你确认的", "f_from_documents": "从文档提取", "f_needs_a_person": "只有人能补",
        "f_from_data_t": "机器从表的形状读出来：日期、键、金额、表和表之间的指向。",
        "f_user_answers_t": "选择题里你亲自回答的，或你原话记下的。",
        "f_from_documents_t": "AI 工具读文档提出的候选，在你确认之前只是待确认。",
        "f_needs_a_person_t": "表里看不出来、只有人知道的内容，还没补上。",
        "need_mechanism": "机制", "need_action": "动作与负责人", "need_priority": "切分顺序", "need_comparison": "对比的两边",
        "need_pvm": "量价结构", "need_labels": "好读的名称",
        "f_unavailable": "来源统计读不出来：{err}",
        "s_measures": "度量与可加性", "s_metrics": "指标", "s_rules": "切分顺序与规则", "s_world": "业务世界描述",
        "s_learn": "纠正与回归检查", "s_versions": "口径版本",
        "c_measure": "度量", "c_table": "来源表", "c_agg": "汇总方式", "c_add": "可加性", "c_dims": "可切维度",
        "add_additive": "可相加", "add_distinct_count": "去重计数，不能跨组相加", "add_non_additive": "不可相加（均值、最值）",
        "c_metric": "指标", "c_make": "构成", "c_unit": "单位", "c_trust": "可信程度",
        "make_ratio": "{n} ÷ {d}", "make_measure": "来自度量 {m}", "north": "北极星",
        "r_priorities": "切分顺序", "r_priorities_detail": "已确认 {c} · 待确认 {p}", "r_comparisons": "对比", "r_params": "具名参数",
        "r_tables": "判断规则表", "r_identities": "公式（恒等式）",
        "w_entities": "实体", "w_relations": "关系", "w_mechanisms": "机制", "w_events": "事件", "w_actions": "动作与负责人",
        "w_candidates": "网络外候选", "w_findings": "发现",
        "c_kind": "类别", "c_total": "合计", "c_nosrc": "无出处",
        "l_corrections": "纠正记录", "l_regressions": "回归用例", "l_note": "这里只数文件，没有重新跑一遍。",
        "v_same": "和这次运行时一致", "v_changed": "这次运行之后改过", "v_run": "运行时", "v_now": "现在", "v_none": "没有这个文件", "c_file": "文件",
        "empty": "没有", "none_yet": "还没有",
    },
    "en": {
        "title": "Saved in the workspace", "layer": "Structure layer",
        "lead": "What the workspace has already saved and every question reuses. None of it changes with one question, and every item can be found in a workspace file.",
        "writes": "Written to the workspace by this question: {n}",
        "writes_note": "A question only reads the workspace. To change it, make a correction; that leaves a record with its source.",
        "f_title": "Where this workspace came from",
        "f_from_data": "From the data", "f_user_answers": "You confirmed", "f_from_documents": "From documents", "f_needs_a_person": "Only a person can add",
        "f_from_data_t": "Read by the machine from the shape of the tables: dates, keys, amounts, how tables point at each other.",
        "f_user_answers_t": "Answered by you in the multiple-choice questions, or recorded in your own words.",
        "f_from_documents_t": "Candidates an AI tool proposed after reading a document. Only to confirm until you confirm them.",
        "f_needs_a_person_t": "What the tables cannot show and only a person knows. Not added yet.",
        "need_mechanism": "mechanisms", "need_action": "actions and owners", "need_priority": "cut order", "need_comparison": "two sides to compare",
        "need_pvm": "volume, mix, price", "need_labels": "readable names",
        "f_unavailable": "The source counts could not be read: {err}",
        "s_measures": "Measures and additivity", "s_metrics": "Metrics", "s_rules": "Cut order and rules", "s_world": "Business world description",
        "s_learn": "Corrections and regression checks", "s_versions": "Definition versions",
        "c_measure": "Measure", "c_table": "Source table", "c_agg": "Aggregation", "c_add": "Additivity", "c_dims": "Cuts",
        "add_additive": "adds up", "add_distinct_count": "distinct count, never added across groups", "add_non_additive": "does not add (average, min, max)",
        "c_metric": "Metric", "c_make": "Made of", "c_unit": "Unit", "c_trust": "How far to trust",
        "make_ratio": "{n} ÷ {d}", "make_measure": "from measure {m}", "north": "north star",
        "r_priorities": "Cut orders", "r_priorities_detail": "{c} confirmed · {p} to confirm", "r_comparisons": "Comparisons", "r_params": "Named parameters",
        "r_tables": "Decision tables", "r_identities": "Formulas (identities)",
        "w_entities": "Entities", "w_relations": "Relations", "w_mechanisms": "Mechanisms", "w_events": "Events", "w_actions": "Actions and owners",
        "w_candidates": "Outside candidates", "w_findings": "Findings",
        "c_kind": "Kind", "c_total": "Total", "c_nosrc": "No source",
        "l_corrections": "Corrections", "l_regressions": "Regression cases", "l_note": "Files are only counted here; nothing was run again.",
        "v_same": "same as when this was run", "v_changed": "changed since this was run", "v_run": "at run", "v_now": "now", "v_none": "no such file", "c_file": "File",
        "empty": "none", "none_yet": "none yet",
    },
}
DEFINITION_FILES = ("project.yaml", "model.yaml", "rules.yaml", "world.yaml")


def _iter_confirmables(ws: Workspace) -> list[dict]:
    items: list[dict] = []
    model = ws.model
    for key in ("families", "decompositions", "scopes"):
        block = model.get(key)
        if isinstance(block, dict):
            for iid, rec in block.items():
                if isinstance(rec, dict):
                    items.append({**rec, "id": rec.get("id", iid), "bucket": key})
        elif isinstance(block, list):
            for rec in block:
                if isinstance(rec, dict):
                    items.append({**rec, "bucket": key})
    for key in ("dimension_fields",):
        for col, rec in (model.get(key) or {}).items():
            if isinstance(rec, dict):
                items.append({**rec, "id": rec.get("id", col), "bucket": key})
    for key in ("candidates", "findings", "mechanisms", "events", "actions"):
        for rec in ws.world.get(key) or []:
            if isinstance(rec, dict):
                items.append({**rec, "bucket": key})
    return items


def _tier_counts(ws: Workspace) -> dict[str, int]:
    counts = {t: 0 for t in TIERS}
    for rec in _iter_confirmables(ws):
        t = tier_of(rec)
        counts[t] = counts.get(t, 0) + 1
    return counts


def _kv_block(title: str, body: str, open_: bool = True) -> str:
    o = " open" if open_ else ""
    return f'<details class="kn-sec"{o}><summary>{_e(title)}</summary><div class="kn-body">{body}</div></details>'


def _pre(data) -> str:
    if data is None:
        return f'<p class="kn-none">{_e("—")}</p>'
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100) if isinstance(data, (dict, list)) else str(data)
    return f"<pre class=\"kn-pre\">{_e(text)}</pre>"


def knowledge_panel_html(ws: Workspace, lang: str | None = None) -> str:
    """Card-first readable sections for explored workspaces; collapsed shape appendix."""
    from .card import workspace_explored

    lang = lang or ws.lang
    lang = lang if lang in KN else "en"
    kn, ui = KN[lang], UI[lang]
    if not workspace_explored(ws):
        return ""

    model = ws.model
    approval = model.get("card_approval") or {}
    appr_text = kn["approved"] if approval.get("approved_at") else kn["not_approved"]
    appr_detail = approval.get("approved_at") or ""
    counts = _tier_counts(ws)
    tier_line = ", ".join(f'{_e(ui.get("tier_" + t, t))}: {counts[t]}' for t in ("fact", "confirm", "inference", "retired"))

    route_col = None
    for col, meta in (model.get("dimension_fields") or {}).items():
        if col == "route" or (isinstance(meta, dict) and meta.get("route_hint")):
            route_col = col
            break

    sections = [
        _kv_block(kn["approval"], f"<p><b>{_e(appr_text)}</b> {_e(appr_detail)}</p><p class=\"kn-meta\">{_e(kn['tier_counts'])}: {_e(tier_line)}</p>", True),
        _kv_block(kn["process"], _pre(model.get("process")), True),
        _kv_block(kn["industry"], _pre(model.get("industry")), True),
        _kv_block(kn["must_answer"], _pre(model.get("must_answer")), True),
        _kv_block(kn["families"], _pre(model.get("families")), True),
        _kv_block(kn["decompositions"], _pre(model.get("decompositions")), False),
        _kv_block(kn["route"], _pre({"column": route_col}), False),
        _kv_block(kn["findings"], _pre(ws.world.get("findings") or []), False),
        _kv_block(kn["candidates"], _pre(ws.world.get("candidates") or []), False),
    ]

    to_confirm = [r for r in _iter_confirmables(ws) if tier_of(r) in ("confirm", "inference") and r.get("status") != "retired"]
    tc_body = _pre(to_confirm) if to_confirm else f'<p class="kn-none">{_e(kn["none"])}</p>'
    sections.append(_kv_block(kn["to_confirm"], tc_body, False))
    sections.append(_kv_block(kn["shape"], _pre(model.get("profile")), False))

    inner = "".join(sections)
    return (f'<section class="knowledge-panel" id="knowledge">'
            f'<h2 class="kn-title"><span class="kn-badge">{_e(kn["layer"])}</span> {_e(kn["title"])}</h2>'
            f'{inner}</section>')


def _e(x) -> str:
    return html.escape(str(x), quote=True)


def _file_hash(path: Path):
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.exists() else None


def _count_lines(path: Path) -> int:
    return sum(1 for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()) if path.exists() else 0


def _tier_badge(tier: str, ui: dict) -> str:
    return f'<span class="tier {tier}">{_e(ui.get("tier_" + tier, tier))}</span>'


def _rows_table(head: list, rows: list, cls: str = "") -> str:
    th = "".join(f"<th>{_e(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="st-scroll"><table class="st-table {cls}"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def structure_html(ws: Workspace, lang: str | None = None, writes: int | None = None, run_definitions: dict | None = None,
                   collapsible: bool = True) -> str:
    """The structure layer as static HTML: where the workspace came from, what it holds, how far to trust it.

    Everything is counted or read from the workspace files. Nothing is replayed (corrections and regression cases are
    only counted) and nothing is added. `writes` is how many things the question wrote into the workspace (None: say nothing).
    """
    lang = lang or ws.lang
    lang = lang if lang in ST else "en"
    st, ui = ST[lang], UI[lang]
    metrics, measures, model, world = ws.metrics, ws.measures, ws.model, ws.world
    out = []

    if writes is not None:
        out.append(f'<p class="st-writes"><b>{_e(st["writes"].format(n=writes))}</b> <span>{_e(st["writes_note"])}</span></p>')

    # four cards: where each part came from
    out.append(f'<h3 class="st-h">{_e(st["f_title"])}</h3>')
    try:
        from .intake import formation
        f = formation(ws.root)
        counts, items = f["counts"], f["items"]
        cards = []
        for key, tier in (("from_data", "fact"), ("user_answers", "fact"), ("from_documents", "confirm"), ("needs_a_person", "none")):
            extra = ""
            if key == "needs_a_person":
                kinds = [st.get("need_" + x.get("kind", ""), x.get("kind", "")) for x in items[key]]
                extra = '<p class="st-chips">' + "".join(f"<span>{_e(k)}</span>" for k in kinds) + "</p>" if kinds else ""
            cards.append(f'<div class="st-card {tier}"><b class="st-n">{counts[key]}</b><span class="st-l">{_e(st["f_" + key])}</span>'
                         f'<small>{_e(st["f_" + key + "_t"])}</small>{extra}</div>')
        out.append('<div class="st-cards">' + "".join(cards) + "</div>")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        out.append(f'<p class="st-warn">{_e(st["f_unavailable"].format(err=exc))}</p>')

    def section(title: str, count, body: str, open_: bool = False) -> str:
        n = f' <span class="st-count">{count}</span>' if count is not None else ""
        return f'<details class="st-sec"{" open" if open_ else ""}><summary>{_e(title)}{n}</summary>{body}</details>'

    # measures: what each one is, and whether it may be added
    rows = []
    for name, m in measures.items():
        add = ws.measure_additivity(name)
        rows.append([f"<code>{_e(name)}</code>", _e(m.get("source", "")), _e(m.get("agg", "")),
                     f'<span class="add {_e(add)}">{_e(st.get("add_" + add, add))}</span>', str(len(m.get("dimensions") or []))])
    out.append(section(st["s_measures"], len(measures),
                       _rows_table([st["c_measure"], st["c_table"], st["c_agg"], st["c_add"], st["c_dims"]], rows) if rows
                       else f'<p class="st-none">{_e(st["empty"])}</p>', True))

    # metrics and how far each can be trusted
    rows = []
    for name, m in metrics.items():
        if m.get("kind") == "ratio":
            make = st["make_ratio"].format(n=label((metrics.get(m.get("numerator")) or {}).get("label", m.get("numerator")), lang),
                                           d=label((metrics.get(m.get("denominator")) or {}).get("label", m.get("denominator")), lang))
        else:
            make = st["make_measure"].format(m=m.get("measure", ""))
        star = f' <span class="st-star">★ {_e(st["north"])}</span>' if model.get("north_star") == name else ""
        tier = tier_of(m) if isinstance(m.get("source"), dict) else "none"
        rows.append([f'{_e(label(m.get("label", name), lang))}{star}<br><code>{_e(name)}</code>', _e(make), _e(m.get("unit", "")),
                     _tier_badge(tier, ui)])
    out.append(section(st["s_metrics"], len(metrics),
                       _rows_table([st["c_metric"], st["c_make"], st["c_unit"], st["c_trust"]], rows) if rows
                       else f'<p class="st-none">{_e(st["empty"])}</p>', True))

    # cut orders and rules: counts only
    prios = {k: v for k, v in (model.get("priorities") or {}).items() if isinstance(v, dict)}
    confirmed = sum(1 for v in prios.values() if v.get("status") == "confirmed")
    tiles = [(st["r_priorities"], len(prios), st["r_priorities_detail"].format(c=confirmed, p=sum(1 for v in prios.values() if v.get("status") == "proposed"))),
             (st["r_comparisons"], len(model.get("comparisons") or []), ""),
             (st["r_identities"], len(model.get("identities") or []), ""),
             (st["r_params"], len(ws.params), ""),
             (st["r_tables"], len(ws.rules.get("tables") or []), "")]
    body = '<div class="st-tiles">' + "".join(
        f'<div class="st-tile"><b>{n}</b><span>{_e(k)}</span>' + (f"<small>{_e(d)}</small>" if d else "") + "</div>" for k, n, d in tiles) + "</div>"
    out.append(section(st["s_rules"], None, body))

    # the business world description: how many of each, and by trust tier
    rows, world_total = [], 0
    for key, name in (("entities", "w_entities"), ("relations", "w_relations"), ("mechanisms", "w_mechanisms"),
                      ("events", "w_events"), ("actions", "w_actions"), ("candidates", "w_candidates"),
                      ("findings", "w_findings")):
        recs = [x for x in (world.get(key) or []) if isinstance(x, dict)]
        by = {t: sum(1 for x in recs if tier_of(x) == t) for t in ("fact", "confirm", "inference", "retired")}
        nosrc = sum(1 for x in recs if not isinstance(x.get("source"), dict))
        world_total += len(recs)
        rows.append([_e(st[name]), f"<b>{len(recs)}</b>", *[str(by[t]) for t in ("fact", "confirm", "inference", "retired")], str(nosrc)])
    out.append(section(st["s_world"], world_total,
                       _rows_table([st["c_kind"], st["c_total"], ui["tier_fact"], ui["tier_confirm"], ui["tier_inference"],
                                    ui["tier_retired"], st["c_nosrc"]], rows, "num")))

    # corrections and regression cases are counted, never replayed
    corr = _count_lines(ws.root / "corrections.jsonl")
    reg = len(list((ws.root / "regressions").glob("*.yaml"))) if (ws.root / "regressions").is_dir() else 0
    body = ('<div class="st-tiles">' f'<div class="st-tile"><b>{corr}</b><span>{_e(st["l_corrections"])}</span></div>'
            f'<div class="st-tile"><b>{reg}</b><span>{_e(st["l_regressions"])}</span></div></div>'
            f'<p class="st-note">{_e(st["l_note"])}</p>')
    out.append(section(st["s_learn"], None, body))

    # definition versions: the hash of each file now, set against the hashes the run recorded
    rows = []
    for fn in DEFINITION_FILES:
        now = _file_hash(ws.root / fn)
        was = (run_definitions or {}).get(fn)
        if run_definitions is None:
            state = ""
        elif was == now:
            state = f'<span class="same">{_e(st["v_same"])}</span>'
        else:
            state = f'<span class="changed">{_e(st["v_changed"])}</span>'
        rows.append([f"<code>{_e(fn)}</code>", f"<code>{_e(now or st['v_none'])}</code>"]
                    + ([f"<code>{_e(was or st['v_none'])}</code>", state] if run_definitions is not None else []))
    head = [st["c_file"], st["v_now"]]
    if run_definitions is not None:
        head += [st["v_run"], ""]
    out.append(section(st["s_versions"], None, _rows_table(head, rows)))

    inner = "".join(out)
    lead = f'<p class="st-lead">{_e(st["lead"])}</p>'
    badge = f'<span class="st-badge">{_e(st["layer"])}</span>'
    if collapsible:
        return (f'<details class="structure" id="structure" open><summary>{badge} {_e(st["title"])}</summary>'
                f'<div class="st-body">{lead}{inner}</div></details>')
    return f'<section class="structure" id="structure"><h2>{badge} {_e(st["title"])}</h2>{lead}{inner}</section>'


# ---------- the intake page: what was asked, what was answered ----------

IN = {
    "zh": {
        "title": "接入：几个选择题", "layer": "输入阶段",
        "lead": "表读完以后，机器只问它看不出来的事。实线是你已经回答的，虚线是还在等你回答的；每个问题旁边的虚线框是机器的建议。",
        "progress": "已回答 {a} / {n}", "pending_n": "还有 {p} 个问题等你回答",
        "all_done": "所有问题都已回答。", "answered": "已回答", "pending": "待回答",
        "suggested": "建议", "kept": "采纳了建议", "changed": "改了建议（建议是「{s}」）", "no_suggest": "没有建议答案",
        "evidence": "机器看到的", "tables": "读到的表", "rows": "{n} 行", "cols": "{n} 列", "main": "主表",
        "extra": "另外的回答", "extra_t": "这些回答不在最初的问题单里（往往是上一步回答后才出现的追问）。",
        "follow": "追问", "multi": "可多选", "none_q": "没有要问的问题。", "lang_name": "中文",
        "legend_a": "实线：已回答", "legend_p": "虚线：待回答",
        "match_counts": "采纳建议 {n} / 手选 {m}",
    },
    "en": {
        "title": "Intake: a few multiple-choice questions", "layer": "Input phase",
        "lead": "After reading the tables, the machine asks only what it cannot see. Solid cards are answered; dashed cards are waiting for you. The dashed chip on each question is the machine's suggestion.",
        "progress": "Answered {a} of {n}", "pending_n": "{p} questions are waiting for your answer",
        "all_done": "Every question is answered.", "answered": "answered", "pending": "to answer",
        "suggested": "suggested", "kept": "kept the suggestion", "changed": "changed the suggestion (suggested: \"{s}\")", "no_suggest": "no suggested answer",
        "evidence": "What the machine saw", "tables": "Tables read", "rows": "{n} rows", "cols": "{n} columns", "main": "main table",
        "extra": "Other answers", "extra_t": "These answers are not in the first question list (usually follow-ups that appeared after an earlier answer).",
        "follow": "follow-up", "multi": "pick any", "none_q": "There are no questions to ask.", "lang_name": "English",
        "legend_a": "solid: answered", "legend_p": "dashed: to answer",
        "match_counts": "matches suggestion {n} / chosen by hand {m}",
    },
}

INTAKE_CSS = """
:root{--ground:#F7F6F2;--card:#fff;--ink:#16302f;--ink-2:#3d5a58;--ink-3:#5b6b7d;--line:#d9dee3;--teal:#0f766e;--teal-bg:#e6f2f1;--warn:#8a5a12}
*{box-sizing:border-box}body{margin:0;background:var(--ground);color:var(--ink);font:14px/24px -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans SC",Roboto,Arial,sans-serif}
main{max-width:920px;margin:0 auto;padding:24px 16px 48px}
h1{margin:0;font-size:22px;line-height:32px}.proj{margin:0;color:var(--ink-3);font-size:13px}
.badge{display:inline-block;padding:0 8px;border-radius:999px;background:var(--teal);color:#fff;font-size:12px;line-height:20px;margin-right:8px;vertical-align:middle}
.lead{margin:16px 0;color:var(--ink-2)}
.bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;margin:16px 0;padding:8px 16px;border-radius:8px;background:var(--card);box-shadow:0 0 0 1px var(--line)}
.meter{flex:1;min-width:160px;height:8px;border-radius:4px;background:var(--line);overflow:hidden}.meter i{display:block;height:100%;background:var(--teal)}
.legend{display:flex;gap:16px;color:var(--ink-3);font-size:12px}
.tables{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px}.tables span{padding:0 12px;border-radius:999px;background:var(--card);box-shadow:0 0 0 1px var(--line);font-size:13px}
.tables b{color:var(--teal)}
.q{margin:0 0 12px;padding:16px;border-radius:12px;background:var(--card)}
.q.done{border:1.5px solid var(--teal)}.q.todo{border:1.5px dashed var(--ink-3)}
.q h2{margin:0 0 4px;font-size:15px;line-height:24px;font-weight:600}.q .st{float:right;margin-left:8px;font-size:12px;color:var(--teal)}.q.todo .st{color:var(--warn)}
.q .ev{margin:0 0 8px;font-size:12px;color:var(--ink-3)}
.opts{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 0;padding:0;list-style:none}
.opts li{padding:0 12px;border-radius:8px;font-size:13px;line-height:28px;background:var(--ground);border:1px solid var(--line)}
.opts li.chosen{background:var(--teal-bg);border:1.5px solid var(--teal);font-weight:600}
.opts li.sug{border:1.5px dashed var(--ink-2)}.opts li.chosen.sug{border-style:solid}
.opts small{margin-left:4px;color:var(--ink-3);font-weight:400}
.verdict{margin:8px 0 0;font-size:13px;color:var(--ink-2)}
.match-counts{margin:0 0 16px;font-size:13px;color:var(--ink-2)}
.extra{margin:24px 0 8px;font-size:15px}.extra-t{margin:0 0 8px;color:var(--ink-3);font-size:12px}
.kv{margin:0 0 4px;font-size:13px}.kv code{background:var(--teal-bg);padding:0 4px;border-radius:4px}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""


def _opt_value(o):
    return o.get("value") if isinstance(o, dict) else o


def _opt_label(o):
    return str(o.get("label") or o.get("value")) if isinstance(o, dict) else str(o)


def _as_list(v) -> list:
    return list(v) if isinstance(v, (list, tuple)) else [v]


def write_intake(ws_dir, answers: dict | None = None, out: Path | None = None) -> dict:
    """W/intake.html from W/draft.json and the answers so far: which questions are answered (solid), which wait (dashed),
    and what the machine suggested. Static, no script. A confirm round that fails (needs more answers) writes it too."""
    root = Path(ws_dir)
    draft = json.loads((root / "draft.json").read_text(encoding="utf-8"))
    answers = {k: v for k, v in (answers or {}).items()}
    lang = draft.get("language") if draft.get("language") in IN else "en"
    t = IN[lang]
    qs = [q for q in draft.get("questions", []) if isinstance(q, dict) and "id" in q]
    # An empty list is an answered "none of these" choice; missing / None / "" is unanswered.
    given = lambda q: q["id"] in answers and answers[q["id"]] not in (None, "")  # noqa: E731
    n_done = sum(1 for q in qs if given(q))
    n_todo = len(qs) - n_done

    name = root.name
    proj = root / "project.yaml"
    if proj.exists():
        import yaml
        name = label((yaml.safe_load(proj.read_text(encoding="utf-8")) or {}).get("name"), lang) or name

    cards = []
    for q in qs:
        opts = q.get("options") or []
        sug = q.get("suggested")
        done = given(q)
        chosen = [str(x) for x in _as_list(answers[q["id"]])] if done else []
        lis = []
        for o in opts:
            v = str(_opt_value(o))
            cls = " ".join(c for c, on in (("chosen", v in chosen), ("sug", sug is not None and v == str(sug))) if on)
            tag = f"<small>{_e(t['suggested'])}</small>" if sug is not None and v == str(sug) else ""
            lis.append(f'<li class="{cls}">{_e(_opt_label(o))}{tag}</li>')
        for c in chosen:
            if c not in [str(_opt_value(o)) for o in opts]:
                lis.append(f'<li class="chosen">{_e(c)}</li>')
        if done:
            if sug is None:
                verdict = t["no_suggest"]
            elif [str(sug)] == chosen:
                verdict = t["kept"]
            else:
                verdict = t["changed"].format(s=next((_opt_label(o) for o in opts if str(_opt_value(o)) == str(sug)), sug))
        else:
            verdict = ""
        ev = f'<p class="ev">{_e(t["evidence"])}: {_e(q["evidence"])}</p>' if q.get("evidence") else ""
        multi = f' <small>({_e(t["multi"])})</small>' if q.get("multi") else ""
        cards.append(
            f'<section class="q {"done" if done else "todo"}"><span class="st">{_e(t["answered"] if done else t["pending"])}</span>'
            f'<h2>{_e(q.get("ask", q["id"]))}{multi}</h2>{ev}<ul class="opts">{"".join(lis)}</ul>'
            + (f'<p class="verdict">{_e(verdict)}</p>' if verdict else "") + "</section>")

    known = {q["id"] for q in qs}
    # `_via` is metadata for bulk_accept vs picked, not an answer — never list it as "extra".
    extra = [(k, v) for k, v in answers.items() if k not in known and k != "_via"]
    extra_html = ""
    if extra:
        extra_html = (f'<h2 class="extra">{_e(t["extra"])}</h2><p class="extra-t">{_e(t["extra_t"])}</p>'
                      + "".join(f'<p class="kv"><code>{_e(k)}</code> {_e(", ".join(str(x) for x in _as_list(v)))}</p>' for k, v in extra))

    from .workspace import suggestion_match_counts
    match_n, match_m = suggestion_match_counts(qs, answers)
    match_html = (
        f'<p class="match-counts" data-match-n="{match_n}" data-match-m="{match_m}">'
        f'{_e(t["match_counts"].format(n=match_n, m=match_m))}</p>'
        if any(isinstance(q, dict) and q.get("suggested") is not None for q in qs) else ""
    )

    tables = ""
    main = draft.get("main") or answers.get("main_table")
    if isinstance(draft.get("tables"), dict):
        chips = []
        for tname, tb in draft["tables"].items():
            bits = [t["rows"].format(n=format(tb.get("rows", 0), ",")), t["cols"].format(n=len(tb.get("profile") or []))]
            if tname == main:
                bits.append(t["main"])
            chips.append(f'<span><b>{_e(tname)}</b> · {_e(" · ".join(bits))}</span>')
        tables = f'<div class="tables" aria-label="{_e(t["tables"])}">' + "".join(chips) + "</div>"
    elif draft.get("rows") is not None:
        tables = f'<div class="tables"><span><b>{_e(Path(str(draft.get("data", ""))).name or name)}</b> · {_e(t["rows"].format(n=format(draft["rows"], ",")))}</span></div>'

    pct_done = 100 if not qs else round(100 * n_done / len(qs))
    status = t["all_done"] if qs and not n_todo else (t["pending_n"].format(p=n_todo) if n_todo else t["none_q"])
    page = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{_e(name)} · {_e(t["title"])}</title><style>{INTAKE_CSS}</style></head><body><main>'
            f'<h1><span class="badge">{_e(t["layer"])}</span>{_e(t["title"])}</h1><p class="proj">{_e(name)}</p>'
            f'<p class="lead">{_e(t["lead"])}</p>{tables}'
            f'<div class="bar" role="status"><b>{_e(t["progress"].format(a=n_done, n=len(qs)))}</b>'
            f'<span class="meter"><i style="width:{pct_done}%"></i></span><span>{_e(status)}</span>'
            f'<span class="legend"><span>{_e(t["legend_a"])}</span><span>{_e(t["legend_p"])}</span></span></div>'
            f'{match_html}{"".join(cards)}{extra_html}</main></body></html>')
    path = Path(out or root / "intake.html")
    path.write_text(page, encoding="utf-8")
    return {
        "page": str(path), "lang": lang, "total": len(qs), "answered": n_done, "pending": n_todo,
        "extra_answers": len(extra), "matches_suggestion": match_n, "chosen_by_hand": match_m,
    }
