"""Offline HTML report packer and a fixed-header history range chart.

Scripts here only format evidence they are given: a history table, a Markdown
body, optional inline SVG assets, and an optional checks table. They do not
judge whether a change is unusual, whether a check should block delivery, or
how far a sentence should be trusted. Missing required columns are reported
as `missing_columns`; nothing is filled in by guessing.
"""

from __future__ import annotations

import html
import math
import os
import re

UI = {
    "zh": {
        "page_suffix": "分析报告",
        "checks_title": "核对证据",
        "check": "核对项",
        "got": "实际 got",
        "want": "期望 want",
        "gap": "差值 gap",
        "closed": "是否对上 closed",
        "other": "其他字段",
        "closed_yes": "对上",
        "closed_no": "没对上",
        "range_title": "过去各期的变化，和这一期",
        "range_now": "本期",
        "range_band": "给定区间",
        "empty": "—",
        "body_title": "报告正文",
    },
    "en": {
        "page_suffix": "Analysis report",
        "checks_title": "Check evidence",
        "check": "Check",
        "got": "Got",
        "want": "Want",
        "gap": "Gap",
        "closed": "Closed",
        "other": "Other fields",
        "closed_yes": "yes",
        "closed_no": "no",
        "range_title": "Past periods' change, and this one",
        "range_now": "now",
        "range_band": "given band",
        "empty": "—",
        "body_title": "Report body",
    },
}

_HISTORY_REQUIRED = ("period_label", "change")
_CHECK_REQUIRED = ("check", "got", "want", "gap", "closed")
_CSS = """
body{font-family:sans-serif;margin:24px;color:#1f2328;line-height:1.5;background:#fff}
h1,h2,h3,h4,h5,h6{line-height:1.25}
table{border-collapse:collapse;width:100%;margin:12px 0}
th,td{border:1px solid #d0d7de;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f6f8fa}
td.r,th.r{text-align:right}
figure.chart{margin:12px 0}
figure.chart svg{max-width:100%;height:auto}
.tw{overflow-x:auto}
figcaption{color:#57606a;font-size:13px}
blockquote{margin:12px 0;padding:4px 12px;border-left:4px solid #d0d7de;color:#57606a}
code{font-family:ui-monospace,monospace;background:#f6f8fa;padding:1px 4px}
.note{color:#57606a}
""".strip()


def _lang(lang: str | None) -> str:
    return lang if lang in UI else "zh"


def _e(x) -> str:
    return html.escape(str(x), quote=True)


def _is_missing_text(value) -> bool:
    return value is None or (isinstance(value, str) and value == "")


def _rows_missing_columns(rows, required: tuple[str, ...]) -> list[str]:
    missing: list[str] = []
    if not isinstance(rows, (list, tuple)):
        return list(required)
    for row in rows:
        if not isinstance(row, dict):
            for col in required:
                if col not in missing:
                    missing.append(col)
            continue
        for col in required:
            if col not in row and col not in missing:
                missing.append(col)
    return missing


def _fmt_value(value, unit: str | None = None) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int) and not isinstance(value, bool):
        text = f"{value:,}"
    elif isinstance(value, float):
        if not math.isfinite(value):
            return "—"
        text = f"{value:g}"
    else:
        text = str(value)
    if unit:
        return f"{text} {unit}"
    return text


def _svg_inline(svg: str) -> str:
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg)
    return svg.strip()


# ---------- markdown subset ----------

def _inline(text: str) -> str:
    out = []
    for part in re.split(r"(`[^`]+`)", text):
        if len(part) > 1 and part.startswith("`") and part.endswith("`"):
            out.append(f"<code>{_e(part[1:-1])}</code>")
        else:
            out.append(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", _e(part)))
    return "".join(out)


def _figure(alt: str, rel: str, svg_assets: dict | None, embedded: list[str]) -> str:
    assets = svg_assets or {}
    svg = assets.get(rel)
    if isinstance(svg, str) and svg.strip():
        embedded.append(rel)
        return f'<figure class="chart">{_svg_inline(svg)}<figcaption>{_e(alt)}</figcaption></figure>'
    return f'<p class="note">{_e(alt)}</p>'


_NUMERIC = re.compile(r"[−+\-]?[\d,]+(\.\d+)?(%|pp)?|—")


def _table(rows: list) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows if not re.fullmatch(r"\|?[\s|:\-]+\|?", r.strip())]
    if not cells:
        return ""
    head, body = cells[0], cells[1:]
    th = "".join(("<th class=\"r\">" if i else "<th>") + _inline(c) + "</th>" for i, c in enumerate(head))
    trs = "".join(
        "<tr>" + "".join(("<td class=\"r\">" if _NUMERIC.fullmatch(c) else "<td>") + _inline(c) + "</td>" for c in r) + "</tr>"
        for r in body
    )
    return f'<div class="tw"><table><tr>{th}</tr>{trs}</table></div>'


def _list(items: list) -> str:
    out, depth = [], -1
    for d, text in items:
        d = min(d, depth + 1)
        if d > depth:
            out.append("<ul>")
            depth += 1
        else:
            out.append("</li>")
            while depth > d:
                out.append("</ul></li>")
                depth -= 1
        out.append(f"<li>{_inline(text)}")
    out.append("</li>" + "</ul></li>" * depth + "</ul>")
    return "".join(out)


def md_to_html(md: str, svg_assets: dict | None = None, embedded: list[str] | None = None) -> str:
    """Headings, tables, lists, bold, inline code and images. Anything else is shown as text."""
    if embedded is None:
        embedded = []
    lines = md.split("\n")
    out, i = [], 0
    starts_block = lambda ln: bool(re.match(r"(#{1,4} |\||>|\s*- |!\[)", ln))  # noqa: E731
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
        elif (m := re.match(r"(#{1,4}) (.*)", ln)):
            level = min(len(m.group(1)) + 1, 6)
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
        elif ln.startswith("|"):
            j = i
            while j < len(lines) and lines[j].startswith("|"):
                j += 1
            out.append(_table(lines[i:j]))
            i = j
        elif re.match(r"\s*- ", ln):
            items = []
            while i < len(lines) and re.match(r"\s*- ", lines[i]):
                m = re.match(r"(\s*)- (.*)", lines[i])
                items.append((len(m.group(1)) // 2, m.group(2)))
                i += 1
            out.append(_list(items))
        elif ln.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(_inline(lines[i][1:].strip()))
                i += 1
            out.append("<blockquote><p>" + "<br>".join(buf) + "</p></blockquote>")
        elif (m := re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", ln.strip())):
            out.append(_figure(m.group(1), m.group(2), svg_assets, embedded))
            i += 1
        else:
            buf = []
            while i < len(lines) and lines[i].strip() and not (buf and starts_block(lines[i])):
                buf.append(_inline(lines[i]))
                i += 1
            out.append("<p>" + "<br>".join(buf) + "</p>")
    return "\n".join(out)


# ---------- history range chart ----------

def render_range_svg(history, *, current_change, band_low=None, band_high=None, unit=None, lang="zh") -> dict:
    """Draw each history period's change and the current change. Required columns: period_label, change.

    A row whose change is not a finite number is left out of the chart and counted in `skipped`.
    """
    lang = _lang(lang)
    ui = UI[lang]
    missing = _rows_missing_columns(history, _HISTORY_REQUIRED)
    if missing:
        return {"svg": "", "history_count": 0, "skipped": 0, "missing_columns": missing}

    rows = []
    skipped = 0
    for row in history:
        change = row["change"]
        if isinstance(change, bool) or not isinstance(change, (int, float)) or not math.isfinite(float(change)):
            skipped += 1
            continue
        rows.append({"period_label": str(row["period_label"]), "change": float(change)})

    cur = None
    if isinstance(current_change, (int, float)) and not isinstance(current_change, bool) and math.isfinite(float(current_change)):
        cur = float(current_change)

    W, H, left, right, top, bottom = 720, 250, 56, 150, 24, 40
    vals = [r["change"] for r in rows] + [0.0]
    if cur is not None:
        vals.append(cur)
    band = None
    if (
        isinstance(band_low, (int, float)) and not isinstance(band_low, bool) and math.isfinite(float(band_low))
        and isinstance(band_high, (int, float)) and not isinstance(band_high, bool) and math.isfinite(float(band_high))
    ):
        band = (float(band_low), float(band_high))
        vals.extend(band)
    lo, hi = min(vals), max(vals)
    pad = ((hi - lo) or 1.0) * 0.06
    lo, hi = lo - pad, hi + pad
    y = lambda v: top + (H - top - bottom) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    n = max(len(rows) + (1 if cur is not None else 0), 1)
    bw = (W - left - right) / n
    out = [
        f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="sans-serif" font-size="12" role="img" '
        f'aria-label="{_e(ui["range_title"])}">'
    ]
    if band is not None:
        a, b = sorted((y(band[0]), y(band[1])))
        out.append(
            f'<rect class="band" x="{left}" y="{a:.1f}" width="{W - left - right}" height="{max(b - a, 1):.1f}" fill="#dafbe1"/>'
        )
        out.append(
            f'<text x="{W - right + 6}" y="{(a + b) / 2 + 4:.1f}" fill="#1a7f37">{_e(ui["range_band"])} '
            f'{_e(_fmt_value(band[0], unit))}~{_e(_fmt_value(band[1], unit))}</text>'
        )
    for i, h in enumerate(rows):
        a, b = sorted((y(0), y(h["change"])))
        x = left + i * bw + bw * 0.18
        out.append(
            f'<rect x="{x:.1f}" y="{a:.1f}" width="{bw * 0.64:.1f}" height="{max(b - a, 1):.1f}" fill="#8c959f">'
            f'<title>{_e(h["period_label"])}: {_e(_fmt_value(h["change"], unit))}</title></rect>'
        )
        out.append(
            f'<text x="{x + bw * 0.32:.1f}" y="{H - 22}" text-anchor="middle" fill="#57606a">{_e(h["period_label"])}</text>'
        )
    if cur is not None:
        a, b = sorted((y(0), y(cur)))
        x = left + len(rows) * bw + bw * 0.18
        out.append(
            f'<rect x="{x:.1f}" y="{a:.1f}" width="{bw * 0.64:.1f}" height="{max(b - a, 1):.1f}" fill="#1f4e79"/>'
        )
        out.append(
            f'<text x="{x + bw * 0.32:.1f}" y="{(a - 5) if cur >= 0 else (b + 13):.1f}" text-anchor="middle" '
            f'font-weight="bold">{_e(_fmt_value(cur, unit))}</text>'
        )
        out.append(
            f'<text x="{x + bw * 0.32:.1f}" y="{H - 8}" text-anchor="middle" font-weight="bold">{_e(ui["range_now"])}</text>'
        )
    out.append(f'<line x1="{left}" y1="{y(0):.1f}" x2="{W - right}" y2="{y(0):.1f}" stroke="#555"/>')
    out.append(f'<text x="{left - 6}" y="{y(0) + 4:.1f}" text-anchor="end" fill="#555">0</text>')
    out.append("</svg>")
    return {"svg": "\n".join(out), "history_count": len(rows), "skipped": skipped, "missing_columns": []}


# ---------- checks evidence table ----------

def _cell(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and math.isnan(value):
        return "NaN"
    if isinstance(value, float) and math.isfinite(value):
        return _e(f"{value:g}" if not value.is_integer() else f"{value:.1f}")
    return _e(value)


def _other_fields(row: dict) -> str:
    """Every field beyond the five required ones, as key=value, in the order given."""
    parts = []
    for key, value in row.items():
        if key in _CHECK_REQUIRED:
            continue
        shown = "NaN" if isinstance(value, float) and math.isnan(value) else str(value)
        parts.append(f"{key}={shown}")
    return "; ".join(parts)


def _checks_html(checks: list, lang: str) -> str:
    ui = UI[lang]
    has_other = any(_other_fields(row) for row in checks)
    cols = ("check", "got", "want", "gap", "closed") + (("other",) if has_other else ())
    head = "".join(f"<th>{_e(ui[k])}</th>" for k in cols)
    body = []
    for row in checks:
        closed = row["closed"]
        if closed is True:
            closed_text = ui["closed_yes"]
        elif closed is False:
            closed_text = ui["closed_no"]
        else:
            closed_text = _cell(closed)
        other = f"<td>{_e(_other_fields(row))}</td>" if has_other else ""
        body.append(
            "<tr>"
            f"<td>{_e(row['check'])}</td>"
            f"<td class=\"r\">{_cell(row['got'])}</td>"
            f"<td class=\"r\">{_cell(row['want'])}</td>"
            f"<td class=\"r\">{_cell(row['gap'])}</td>"
            f"<td>{closed_text}</td>"
            f"{other}"
            "</tr>"
        )
    return (
        f'<section class="checks"><h2>{_e(ui["checks_title"])}</h2>'
        f'<div class="tw"><table><tr>{head}</tr>{"".join(body)}</table></div></section>'
    )


# ---------- offline HTML packer ----------

def render_report_html(*, title, markdown, svg_assets=None, checks=None, lang="zh") -> dict:
    """Pack a Markdown report into one offline HTML file. Missing required fields go in missing_columns."""
    lang = _lang(lang)
    ui = UI[lang]
    missing: list[str] = []
    if _is_missing_text(title):
        missing.append("title")
    if markdown is None:
        missing.append("markdown")
    if checks is not None:
        missing.extend(col for col in _rows_missing_columns(checks, _CHECK_REQUIRED) if col not in missing)
    if missing:
        return {"html": "", "embedded_svgs": 0, "missing_columns": missing}

    assets = svg_assets if isinstance(svg_assets, dict) else {}
    embedded: list[str] = []
    body = md_to_html(str(markdown), assets, embedded)
    # Inline any assets the Markdown did not already place, so the file stays self-contained.
    extras = []
    for rel, svg in assets.items():
        if rel in embedded or not isinstance(svg, str) or not svg.strip():
            continue
        extras.append(f'<figure class="chart">{_svg_inline(svg)}<figcaption>{_e(rel)}</figcaption></figure>')
        embedded.append(rel)
    checks_block = _checks_html(checks, lang) if checks else ""
    extra_block = "\n".join(extras)
    page = (
        "<!doctype html>\n"
        f'<html lang="{_e(lang)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(title)} · {_e(ui['page_suffix'])}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>{_e(title)}</h1>\n"
        f'<section class="full"><h2>{_e(ui["body_title"])}</h2>\n{body}\n{extra_block}</section>\n'
        f"{checks_block}\n"
        "</body>\n"
        "</html>\n"
    )
    return {"html": page, "embedded_svgs": len(embedded), "missing_columns": []}


# ---------- draw: lay out the report blocks the AI wrote ----------
#
# `draw` is the function behind `aib draw`. It reads only the report blocks the
# AI wrote (report_blocks.zh.json / report_blocks.en.json), draws the charts the
# blocks ask for, and lays everything out as Markdown and offline HTML. It does not
# pick, calculate, sort, translate, or block anything. Every name below that starts
# with `_draw_` belongs to it.

import json as _json
from pathlib import Path as _Path

_DRAW_LANGS = ("zh", "en")
_DRAW_BLANK = "—"

# Chinese block keys -> the English parameters of the drawing functions.
_DRAW_BAR_COLS = {"标签": "label", "数值": "value", "占比": "share", "展示文本": "display_value"}
_DRAW_WATERFALL_COLS = {"标签": "label", "数值": "value", "是否余差": "is_residual"}
_DRAW_DAILY_COLS = {"日期": "day", "序列": "series", "数值": "value"}
_DRAW_HISTORY_COLS = {"期标签": "period_label", "变化": "change"}
_DRAW_SERIES_VALUES = {"当期": "current", "基期": "base"}
# Check-evidence names, all in this one place (lead's decision: the card 2 check output
# names got / want / gap / closed). The block's Chinese key -> the underlying field.
# Optional keys (labels, sum_base, closed_base, ...) are passed on as written.
_DRAW_CHECK_COLS = {
    "核对项": "check",
    "期望值": "want",
    "实算值": "got",
    "差值": "gap",
    "是否对上": "closed",
}
_DRAW_CHECK_REQUIRED = ("check", "want", "got", "gap", "closed")
_DRAW_CHECK_NUMBERS = ("want", "got", "gap")
# json.load reads NaN as a float; it is written out as NaN, never as a missing value.
_DRAW_NONFINITE = {"nan": "NaN", "inf": "Infinity", "-inf": "-Infinity"}


def _draw_problem(lang, file, block, field) -> dict:
    return {"lang": lang, "file": file, "block": block, "field": field}


def _draw_back(cols: dict) -> dict:
    return {english: chinese for chinese, english in cols.items()}


def _draw_rows(rows, cols: dict, series_values=None):
    """Rename Chinese row keys to the English column names. Values are copied as they are."""
    if not isinstance(rows, list):
        return rows
    renamed = []
    for row in rows:
        if not isinstance(row, dict):
            renamed.append(row)
            continue
        item = {}
        for chinese, english in cols.items():
            if chinese in row:
                value = row[chinese]
                if series_values is not None and english == "series" and value in series_values:
                    value = series_values[value]
                item[english] = value
        renamed.append(item)
    return renamed


def _draw_absent(rows, cols: dict, required: tuple, key: str) -> list[str]:
    """Names (Chinese) of the required columns that some row lacks, as "<key>.<column>"."""
    back = _draw_back(cols)
    if not isinstance(rows, list):
        return [key + "." + back[col] for col in required]
    absent = []
    for col in required:
        for row in rows:
            if not isinstance(row, dict) or back[col] not in row:
                absent.append(key + "." + back[col])
                break
    return absent


def _draw_chart(spec: dict, lang: str):
    """Return (svg or None, field names that are missing or unreadable)."""
    from . import report as _report

    kind = spec.get("类型")
    unit = spec.get("单位")
    problems: list[str] = []  # nothing can be drawn without these
    soft: list[str] = []  # drawn anyway, but the field is still listed
    if kind in ("条形", "瀑布", "日趋势") and "标题" not in spec:
        soft.append("标题")
    title = spec.get("标题", "")
    try:
        if kind == "条形":
            problems += _draw_absent(spec.get("行"), _DRAW_BAR_COLS, ("label", "value"), "行")
            call = lambda: _report.render_bar_svg(  # noqa: E731
                _draw_rows(spec.get("行"), _DRAW_BAR_COLS), title=title, lang=lang, top_k=spec.get("前K项")
            )
        elif kind == "瀑布":
            problems += [name for name in ("基期", "当期") if name not in spec]
            problems += _draw_absent(spec.get("步"), _DRAW_WATERFALL_COLS, ("label", "value"), "步")
            call = lambda: _report.render_waterfall_svg(  # noqa: E731
                _draw_rows(spec.get("步"), _DRAW_WATERFALL_COLS),
                base=spec["基期"],
                current=spec["当期"],
                title=title,
                unit=unit,
                lang=lang,
            )
        elif kind == "日趋势":
            problems += _draw_absent(spec.get("行"), _DRAW_DAILY_COLS, ("day", "series", "value"), "行")
            call = lambda: _report.render_daily_svg(  # noqa: E731
                _draw_rows(spec.get("行"), _DRAW_DAILY_COLS, _DRAW_SERIES_VALUES), title=title, unit=unit, lang=lang
            )
        elif kind == "历史波动":
            if "当期变化" not in spec:
                problems.append("当期变化")
            problems += _draw_absent(spec.get("历史"), _DRAW_HISTORY_COLS, ("period_label", "change"), "历史")
            call = lambda: render_range_svg(  # noqa: E731
                _draw_rows(spec.get("历史"), _DRAW_HISTORY_COLS),
                current_change=spec["当期变化"],
                band_low=spec.get("区间下沿"),
                band_high=spec.get("区间上沿"),
                unit=unit,
                lang=lang,
            )
        else:
            return None, ["类型"]
        if problems:
            return None, soft + problems
        result = call()
    except (TypeError, ValueError, OverflowError):
        return None, soft + ["参数格式"]
    return result["svg"], soft


def _draw_section(index: int, raw, lang: str, file: str, problems: list, assets: dict, files: list, out: _Path):
    """Return (section dict for render_report_md, number of charts drawn)."""
    block = f"章节[{index}]"
    if not isinstance(raw, dict):
        problems.append(_draw_problem(lang, file, block, "章节内容"))
        return {"title": _DRAW_BLANK, "body_md": "", "tables": [], "charts": []}, 0
    for field in ("小标题", "正文"):
        if field not in raw:
            problems.append(_draw_problem(lang, file, block, field))
    section = {
        "title": raw["小标题"] if "小标题" in raw else _DRAW_BLANK,
        "body_md": str(raw["正文"]) if "正文" in raw else "",
        "tables": [],
        "charts": [],
    }
    tables = raw.get("表格")
    if tables is not None and not isinstance(tables, list):
        problems.append(_draw_problem(lang, file, block, "表格"))
        tables = []
    for t_index, table in enumerate(tables or []):
        t_block = f"{block}.表格[{t_index}]"
        if not isinstance(table, dict):
            problems.append(_draw_problem(lang, file, t_block, "表格内容"))
            continue
        absent = [field for field in ("表头", "行") if field not in table]
        for field in absent:
            problems.append(_draw_problem(lang, file, t_block, field))
        if not absent:
            section["tables"].append({"headers": table["表头"], "rows": table["行"]})
    charts = raw.get("图")
    if charts is not None and not isinstance(charts, list):
        problems.append(_draw_problem(lang, file, block, "图"))
        charts = []
    drawn = 0
    for c_index, spec in enumerate(charts or []):
        c_block = f"{block}.图[{c_index}]"
        if not isinstance(spec, dict):
            problems.append(_draw_problem(lang, file, c_block, "图内容"))
            continue
        rel = f"charts/{lang}/s{index}_c{c_index}.svg"
        alt = str(spec["说明"]) if "说明" in spec else str(spec.get("标题", ""))
        svg, bad = _draw_chart(spec, lang)
        for field in bad:
            problems.append(_draw_problem(lang, file, c_block, field))
        section["charts"].append({"alt": alt, "path": rel})
        if svg:
            assets[rel] = svg
            target = out.joinpath(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(svg, encoding="utf-8")
            files.append(str(target))
            drawn += 1
    return section, drawn


def _draw_checks(raw, lang: str, file: str, problems: list):
    """Return the checks list for the layout functions (English keys), or None."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        problems.append(_draw_problem(lang, file, "报告", "核对证据"))
        return None
    checks = []
    for index, row in enumerate(raw):
        block = f"核对证据[{index}]"
        if not isinstance(row, dict):
            problems.append(_draw_problem(lang, file, block, "核对内容"))
            row = {}
        item = {}
        for chinese, english in _DRAW_CHECK_COLS.items():
            if chinese in row:
                item[english] = row[chinese]
            elif english in _DRAW_CHECK_REQUIRED:
                problems.append(_draw_problem(lang, file, block, chinese))
                item[english] = _DRAW_BLANK
        for key, value in row.items():
            if key not in _DRAW_CHECK_COLS:
                item[key] = value
        checks.append(item)
    return checks or None


def _draw_as_text(checks):
    """Numbers become their own text so the page shows the digits that were written."""
    if checks is None:
        return None
    shown = []
    for row in checks:
        item = dict(row)
        for key in _DRAW_CHECK_NUMBERS:
            value = item.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                text = str(value)
                item[key] = _DRAW_NONFINITE.get(text, text)
        shown.append(item)
    return shown


# ---------- draw: reconciliation and side-by-side figures ----------
#
# Two optional blocks next to the checks. Draw copies what it is given; it computes
# nothing and judges nothing. The only thing it looks at is whether the evidence the AI
# cites for a cause is really in the workspace.
#   "对账":   [{核对项, 目标值, 算出值, 差值, 容差, 容差类型, 算出值口径, 基期值, 当期值, 相对差,
#               是否在容差内, 未定义原因: {字段: 原因}, 原因: {说明, 证据: [{路径, 字段?}]}, ...}]
#   "并排数": [{标题?, 数集: [{编号, 标签, 数值}], 口径差别: [{甲, 乙, 说明}]}]
# The names of calc reconcile's output (target, computed, gap, tolerance, tolerance_kind, base,
# current, computed_basis, relative_gap, within_tolerance, undefined_reasons) are read as well,
# so its result can be pasted in as it is; so are reconcile / compare_sets / sets / diffs and
# their parts (id, label, label_<lang>, value, a, b, basis, basis_<lang>, cause, evidence, path,
# field). Text values may be a string or {"zh": ..., "en": ...}.

_DRAW_ALIASES = {
    "top": {"reconcile": "对账", "compare_sets": "并排数"},
    "recon": {
        "check": "核对项", "target": "目标值", "computed": "算出值", "gap": "差值", "tolerance": "容差",
        "tolerance_kind": "容差类型", "base": "基期值", "current": "当期值", "computed_basis": "算出值口径",
        "relative_gap": "相对差", "within_tolerance": "是否在容差内", "undefined_reasons": "未定义原因",
        "cause": "原因",
    },
    "cause": {"text": "说明", "evidence": "证据"},
    "evidence": {"path": "路径", "field": "字段"},
    "sets": {"title": "标题", "sets": "数集", "diffs": "口径差别"},
    "set": {"id": "编号", "label": "标签", "label_{lang}": "标签", "value": "数值"},
    "basis_line": {"a": "甲", "b": "乙", "basis": "说明", "basis_{lang}": "说明"},
}
_DRAW_RECON_KEYS = (
    "核对项", "目标值", "算出值", "差值", "容差", "容差类型", "基期值", "当期值", "算出值口径", "相对差",
    "是否在容差内", "未定义原因", "原因",
)
_DRAW_REPORT_FILES = ("report_blocks.zh.json", "report_blocks.en.json")
_DRAW_HONEST = {
    "zh": {
        "recon_title": "对账",
        "sets_title": "并排数",
        "sep": "；",
        "colon": "：",
        "open": "（",
        "close": "）",
        "comma": "，",
        "target": "目标值",
        "computed": "算出值",
        "gap": "差值",
        "tolerance": "容差",
        "tolerance_none": "容差 未给出",
        "tolerance_kind": "类型",
        "within": "在容差内",
        "yes": "是",
        "no": "否",
        "base": "基期值",
        "current": "当期值",
        "relative_gap": "相对差",
        "basis": "口径",
        "basis_missing": "口径 缺",
        "missing": "缺",
        "none": "无",
        "no_reason": "未附原因",
        "cause": "原因",
        "cause_unknown": "原因未查明",
        "evidence": "证据",
        "field": "字段",
        "pair": "{a} 与 {b}",
        "pair_missing": "这两套数的口径差别未说明",
    },
    "en": {
        "recon_title": "Reconciliation",
        "sets_title": "Side-by-side figures",
        "sep": "; ",
        "colon": ": ",
        "open": " (",
        "close": ")",
        "comma": ", ",
        "target": "Target",
        "computed": "Computed",
        "gap": "Gap",
        "tolerance": "Tolerance",
        "tolerance_none": "Tolerance not given",
        "tolerance_kind": "kind",
        "within": "within tolerance",
        "yes": "yes",
        "no": "no",
        "base": "Base",
        "current": "Current",
        "relative_gap": "Relative gap",
        "basis": "basis",
        "basis_missing": "basis missing",
        "missing": "missing",
        "none": "none",
        "no_reason": "no reason given",
        "cause": "Cause",
        "cause_unknown": "Cause not established",
        "evidence": "evidence",
        "field": "field",
        "pair": "{a} vs {b}",
        "pair_missing": "Basis difference not stated",
    },
}


def _draw_alias(row, kind: str, lang: str):
    """The same dict with the calc / English key names renamed to the block's own keys."""
    if not isinstance(row, dict):
        return row
    table = {name.replace("{lang}", lang): own for name, own in _DRAW_ALIASES[kind].items()}
    renamed = {}
    for key, value in row.items():
        own = table.get(key, key)
        renamed[key if own in row else own] = value
    return renamed


def _draw_text(value, lang: str):
    """A text as written for this language, on one line, or None when it is blank or absent."""
    if isinstance(value, dict):
        value = value.get(lang)
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        text = " ".join(value.split())
        return text or None
    return None


def _draw_leaves(prefix: str, value):
    """Yield (path, text) for every scalar inside value; a dict or list is never written as Python text."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from _draw_leaves(f"{prefix}.{key}" if prefix else str(key), inner)
    elif isinstance(value, (list, tuple)):
        for i, inner in enumerate(value):
            yield from _draw_leaves(f"{prefix}[{i}]", inner)
    elif value is None:
        yield prefix, None
    else:
        text = str(value)
        yield prefix, _DRAW_NONFINITE.get(text, text)


def _draw_shown(value) -> str:
    if isinstance(value, (dict, list, tuple)):
        # a structure where a single value was expected: its leaves, as path=value, never its Python form
        shown = [f"{path}={_DRAW_BLANK if leaf is None else leaf}" for path, leaf in _draw_leaves("", value)]
        return ", ".join(shown) or _DRAW_BLANK
    text = str(value)
    return _DRAW_NONFINITE.get(text, text)


def _draw_reason(row: dict, logical: str, lang: str) -> str:
    """The reason that came with a null number (calc reconcile's undefined_reasons), copied as it is."""
    reasons = row.get("未定义原因")
    text = _draw_text(reasons.get(logical), lang) if isinstance(reasons, dict) else None
    return text or _DRAW_HONEST[lang]["no_reason"]


def _draw_null(row: dict, name: str, logical: str, lang: str) -> str:
    t = _DRAW_HONEST[lang]
    return f"{name} {t['none']}{t['open']}{_draw_reason(row, logical, lang)}{t['close']}"


def _draw_number(row: dict, key: str, name: str, logical: str, lang: str, block: str, file: str, problems: list):
    """One number of a reconciliation line: as given, missing, or null with the reason that came with it."""
    t = _DRAW_HONEST[lang]
    if key not in row:
        problems.append(_draw_problem(lang, file, block, key))
        return f"{name} {t['missing']}"
    if row[key] is None:
        return _draw_null(row, name, logical, lang)
    return f"{name} {_draw_shown(row[key])}"


def _draw_is_report_block(root: _Path, target: _Path) -> bool:
    """True when target is the same file as one of the two report block files (by identity, not by name).

    A hard link under another name, or a symlink that leads back to the block, is the same file.
    """
    for name in _DRAW_REPORT_FILES:
        block = root / name
        try:
            if block.exists() and os.path.samefile(block, target):
                return True
        except OSError:
            continue
    return False


def _draw_cause(workspace: _Path, cause, lang: str, block: str, file: str, problems: list):
    """Return the cause part of a line. The cause text is drawn only when the evidence is in the workspace."""
    t = _DRAW_HONEST[lang]
    unknown = t["cause_unknown"]
    if not isinstance(cause, dict):
        if cause is not None:
            problems.append(_draw_problem(lang, file, block, "原因"))
        return unknown
    from . import paths as _paths

    cause = _draw_alias(cause, "cause", lang)
    bad = []
    text = _draw_text(cause.get("说明"), lang)
    if text is None:
        text = _draw_text(cause.get(lang), lang)
    if text is None:
        bad.append("原因.说明")
    entries = cause.get("证据")
    if not isinstance(entries, list) or not entries:
        bad.append("原因.证据")
        entries = []
    root = workspace.resolve()
    cited = []
    for j, entry in enumerate(entries):
        where = f"原因.证据[{j}]"
        entry = _draw_alias(entry, "evidence", lang)
        raw = entry.get("路径") if isinstance(entry, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            bad.append(where + ".路径")
            continue
        target = _Path(root, raw.strip()).resolve()
        inside = target == root or root in target.parents
        if not inside or not target.is_file() or _draw_is_report_block(root, target):
            bad.append(where + ".路径")
            continue
        field = entry.get("字段")
        if field is not None:
            try:
                data = _json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = _paths.MISSING
            if not isinstance(field, str) or not field.strip() or _paths.is_missing(_paths.resolve(data, field.strip())):
                bad.append(where + ".字段")
                continue
        cited.append((raw.strip(), field.strip() if isinstance(field, str) else None))
    for field in bad:
        problems.append(_draw_problem(lang, file, block, field))
    if bad:
        return unknown
    pieces = [path if field is None else f"{path}{t['comma']}{t['field']} {field}" for path, field in cited]
    joined = t["sep"].join(pieces)
    return f"{t['cause']}{t['colon']}{text}{t['open']}{t['evidence']}{t['colon']}{joined}{t['close']}"


def _draw_recon_line(index, row, workspace: _Path, lang: str, file: str, problems: list):
    t = _DRAW_HONEST[lang]
    block = index if isinstance(index, str) else f"对账[{index}]"
    if not isinstance(row, dict):
        problems.append(_draw_problem(lang, file, block, "对账内容"))
        return None
    row = _draw_alias(row, "recon", lang)
    label = _draw_text(row.get("核对项"), lang)
    if label is None:
        problems.append(_draw_problem(lang, file, block, "核对项"))
        label = _DRAW_BLANK
    parts = [_draw_number(row, "目标值", t["target"], "target", lang, block, file, problems)]
    computed = _draw_number(row, "算出值", t["computed"], "computed", lang, block, file, problems)
    basis = _draw_text(row.get("算出值口径"), lang)
    if basis is None:
        problems.append(_draw_problem(lang, file, block, "算出值口径"))
    if row.get("算出值") is not None:
        # the basis stands right next to the number it describes
        shown_basis = f"{t['basis']}{t['colon']}{basis}" if basis else t["basis_missing"]
        computed += f"{t['open']}{shown_basis}{t['close']}"
        parts.append(computed)
    else:
        parts.append(computed)
        if basis:
            parts.append(f"{t['basis']}{t['colon']}{basis}")
    parts.append(_draw_number(row, "差值", t["gap"], "gap", lang, block, file, problems))
    tolerance = row.get("容差")
    if tolerance is None:
        parts.append(t["tolerance_none"])
    else:
        shown_tolerance = f"{t['tolerance']} {_draw_shown(tolerance)}"
        kind = _draw_text(row.get("容差类型"), lang)
        if kind:
            shown_tolerance += f"{t['open']}{t['tolerance_kind']}{t['colon']}{kind}{t['close']}"
        parts.append(shown_tolerance)
        if "是否在容差内" in row:
            flag = row["是否在容差内"]
            if flag is None:
                parts.append(_draw_null(row, t["within"], "within_tolerance", lang))
            else:
                word = (t["yes"] if flag else t["no"]) if isinstance(flag, bool) else _draw_shown(flag)
                parts.append(f"{t['within']}{t['colon']}{word}")
    for key, name in (("基期值", t["base"]), ("当期值", t["current"])):
        if key in row:
            parts.append(f"{name} {t['none'] if row[key] is None else _draw_shown(row[key])}")
    if "相对差" in row:
        parts.append(_draw_number(row, "相对差", t["relative_gap"], "relative_gap", lang, block, file, problems))
    for key, value in row.items():
        if key not in _DRAW_RECON_KEYS:
            if isinstance(value, (dict, list, tuple)):
                leaves = list(_draw_leaves(str(key), value)) or [(str(key), None)]
                parts.extend(f"{path}={t['none'] if leaf is None else leaf}" for path, leaf in leaves)
            else:
                parts.append(f"{key}={t['none'] if value is None else _draw_shown(value)}")
    gap = row.get("差值")
    has_gap = isinstance(gap, (int, float)) and not isinstance(gap, bool) and gap != 0
    if "原因" in row or has_gap:
        parts.append(_draw_cause(workspace, row.get("原因"), lang, block, file, problems))
    return f"- **{label}**{t['colon']}" + t["sep"].join(parts)


def _draw_recon_lines(index: int, row, workspace: _Path, lang: str, file: str, problems: list) -> list:
    """The lines of one entry of the block. calc reconcile's result carries its per-row detail
    in "rows" (a list of dicts): each of those rows is a reconciliation line of its own, and the
    entry itself is drawn without them (and not at all when "rows" was all it held)."""
    rows = row.get("rows") if isinstance(row, dict) else None
    if not (isinstance(rows, list) and any(isinstance(r, dict) for r in rows)):
        return [_draw_recon_line(index, row, workspace, lang, file, problems)]
    lines = []
    rest = {k: v for k, v in row.items() if k != "rows"}
    if rest:
        lines.append(_draw_recon_line(index, rest, workspace, lang, file, problems))
    for j, one in enumerate(rows):
        lines.append(_draw_recon_line(f"对账[{index}].rows[{j}]", one, workspace, lang, file, problems))
    return lines


def _draw_recon_section(workspace: _Path, raw, lang: str, file: str, problems: list):
    if raw is None:
        return None
    if not isinstance(raw, list):
        problems.append(_draw_problem(lang, file, "报告", "对账"))
        return None
    lines = []
    for i, row in enumerate(raw):
        lines.extend(_draw_recon_lines(i, row, workspace, lang, file, problems))
    lines = [line for line in lines if line]
    if not lines:
        return None
    return {"title": _DRAW_HONEST[lang]["recon_title"], "body_md": "\n".join(lines), "tables": [], "charts": []}


def _draw_sets_block(index: int, raw, lang: str, file: str, problems: list):
    t = _DRAW_HONEST[lang]
    block = f"并排数[{index}]"
    if not isinstance(raw, dict):
        problems.append(_draw_problem(lang, file, block, "并排数内容"))
        return None
    raw = _draw_alias(raw, "sets", lang)
    sets = raw.get("数集")
    if not isinstance(sets, list):
        problems.append(_draw_problem(lang, file, block, "数集"))
        sets = []
    entries = []  # (id, label)
    set_lines = []
    for k, one in enumerate(sets):
        where = f"数集[{k}]"
        if not isinstance(one, dict):
            problems.append(_draw_problem(lang, file, block, where))
            continue
        one = _draw_alias(one, "set", lang)
        ident = _draw_text(one.get("编号"), lang)
        label = _draw_text(one.get("标签"), lang)
        if ident is None or ident in [known for known, _ in entries]:
            problems.append(_draw_problem(lang, file, block, where + ".编号"))
        else:
            entries.append((ident, label or ident))
        if label is None:
            problems.append(_draw_problem(lang, file, block, where + ".标签"))
        if "数值" not in one:
            problems.append(_draw_problem(lang, file, block, where + ".数值"))
            value = t["missing"]
        else:
            value = t["none"] if one["数值"] is None else _draw_shown(one["数值"])
        name = label or ident or _DRAW_BLANK
        mark = ident if ident is not None else _DRAW_BLANK
        set_lines.append(f"- {name}（{mark}）{t['colon']}{value}" if lang == "zh" else f"- {name} ({mark}){t['colon']}{value}")
    diffs = raw.get("口径差别")
    if diffs is None:
        diffs = []
    if not isinstance(diffs, list):
        problems.append(_draw_problem(lang, file, block, "口径差别"))
        diffs = []
    known = [ident for ident, _ in entries]
    stated = {}
    for k, diff in enumerate(diffs):
        where = f"口径差别[{k}]"
        if not isinstance(diff, dict):
            problems.append(_draw_problem(lang, file, block, where))
            continue
        diff = _draw_alias(diff, "basis_line", lang)
        left, right = _draw_text(diff.get("甲"), lang), _draw_text(diff.get("乙"), lang)
        ok = True
        for side, ident in (("甲", left), ("乙", right)):
            if ident not in known:
                problems.append(_draw_problem(lang, file, block, f"{where}.{side}"))
                ok = False
        text = _draw_text(diff.get("说明"), lang)
        if ok and text and frozenset((left, right)) not in stated:
            stated[frozenset((left, right))] = text
    pair_lines = []
    earlier = []
    for b_id, b_label in entries:
        for a_id, a_label in earlier:
            text = stated.get(frozenset((a_id, b_id)))
            if text is None:
                problems.append(_draw_problem(lang, file, block, f"口径差别.{a_id}-{b_id}"))
                text = t["pair_missing"]
            pair_lines.append(f"- {t['pair'].format(a=a_label, b=b_label)}{t['colon']}{text}")
        earlier.append((b_id, b_label))
    head = _draw_text(raw.get("标题"), lang)
    chunks = ([f"**{head}**"] if head else []) + ["\n".join(set_lines)] + (["\n".join(pair_lines)] if pair_lines else [])
    return "\n\n".join(chunk for chunk in chunks if chunk)


def _draw_sets_section(raw, lang: str, file: str, problems: list):
    if raw is None:
        return None
    if not isinstance(raw, list):
        problems.append(_draw_problem(lang, file, "报告", "并排数"))
        return None
    blocks = [_draw_sets_block(i, one, lang, file, problems) for i, one in enumerate(raw)]
    blocks = [b for b in blocks if b]
    if not blocks:
        return None
    return {"title": _DRAW_HONEST[lang]["sets_title"], "body_md": "\n\n".join(blocks), "tables": [], "charts": []}


def _draw_one_language(workspace: _Path, out: _Path, lang: str, problems: list, files: list):
    from . import report as _report

    file = f"report_blocks.{lang}.json"
    source = workspace.joinpath(file)
    if not source.is_file():
        problems.append(_draw_problem(lang, file, None, None))
        return 0, 0
    try:
        data = _json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        problems.append(_draw_problem(lang, file, None, "JSON格式"))
        return 0, 0
    if not isinstance(data, dict):
        problems.append(_draw_problem(lang, file, None, "顶层对象"))
        return 0, 0

    if "标题" not in data or data["标题"] in (None, ""):
        problems.append(_draw_problem(lang, file, "报告", "标题"))
    title = str(data["标题"]) if "标题" in data and data["标题"] not in (None, "") else _DRAW_BLANK
    raw_sections = data.get("章节")
    if not isinstance(raw_sections, list):
        problems.append(_draw_problem(lang, file, "报告", "章节"))
        raw_sections = []

    assets: dict = {}
    sections, chart_count = [], 0
    for index, raw in enumerate(raw_sections):
        section, drawn = _draw_section(index, raw, lang, file, problems, assets, files, out)
        sections.append(section)
        chart_count += drawn
    top = _draw_alias(data, "top", lang)
    for extra in (
        _draw_recon_section(workspace, top.get("对账"), lang, file, problems),
        _draw_sets_section(top.get("并排数"), lang, file, problems),
    ):
        if extra is not None:
            sections.append(extra)
    checks = _draw_checks(data.get("核对证据"), lang, file, problems)

    shown = _draw_as_text(checks)
    md = _report.render_report_md(sections, title=title, checks=shown, lang=lang)
    plain = _report.render_report_md(sections, title=title, checks=None, lang=lang)
    for col in md["missing_columns"]:
        problems.append(_draw_problem(lang, file, "报告", "排版." + col))
    _title, _gap, body = plain["markdown"].partition("\n\n")
    page = render_report_html(
        title=title, markdown=body, svg_assets=assets, checks=shown, lang=lang
    )
    for col in page["missing_columns"]:
        problems.append(_draw_problem(lang, file, "报告", "网页." + col))

    out.mkdir(parents=True, exist_ok=True)
    for suffix, text in (("md", md.get("markdown", "")), ("html", page["html"])):
        if text:
            target = out.joinpath(f"report.{lang}.{suffix}")
            target.write_text(text, encoding="utf-8")
            files.append(str(target))
    return len(sections), chart_count


def draw(workspace, lang: str = "both", out=None) -> dict:
    """Lay out the report blocks the AI wrote, as Markdown and offline HTML.

    Reads only `<workspace>/report_blocks.zh.json` and `report_blocks.en.json`.
    `lang` is "zh", "en" or "both"; each language uses its own file and nothing is
    translated. Files go to `out` (the workspace when `out` is None):
    `report.<lang>.md`, `report.<lang>.html` and the chart files under
    `charts/<lang>/`.

    Only layout and drawing happen here: numbers are written as given, no block is
    chosen, dropped, sorted, or judged, and no banner is added. A missing file or a
    missing required field never raises and never removes a block: whatever can be
    drawn is written, and each gap is listed in `problems`.

    Returns {"files": [paths written], "sections": {lang: n}, "charts": {lang: n drawn},
    "problems": [{"lang", "file", "block", "field"}]}. For a missing file, block and
    field are None. The command line exits with code 2 when `problems` is not empty.
    """
    workspace = _Path(workspace)
    target = _Path(out) if out is not None else workspace
    langs = _DRAW_LANGS if lang == "both" else (lang,)
    files: list = []
    problems: list = []
    sections: dict = {}
    charts: dict = {}
    for one in langs:
        if one not in _DRAW_LANGS:
            problems.append(_draw_problem(one, None, None, "lang"))
            continue
        sections[one], charts[one] = _draw_one_language(workspace, target, one, problems, files)
    return {"files": files, "sections": sections, "charts": charts, "problems": problems}
