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
