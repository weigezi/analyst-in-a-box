"""Helpers for display-only report tests: write fictional report blocks, run draw, read back the Markdown.

Nothing here computes or judges. The blocks are what an AI would write; draw only lays them out.
"""

from __future__ import annotations

import html as _html
import json
import re
from pathlib import Path

from aib import reportpage

HEAD = {"zh": "核对", "en": "Checks"}


def section(title, body, tables=None, charts=None) -> dict:
    out = {"小标题": title, "正文": body}
    if tables:
        out["表格"] = tables
    if charts:
        out["图"] = charts
    return out


def table(headers, rows) -> dict:
    return {"表头": headers, "行": rows}


def check(name, want, got, gap, closed, **extra) -> dict:
    return {"核对项": name, "期望值": want, "实算值": got, "差值": gap, "是否对上": closed, **extra}


def blocks(title, sections, checks=None) -> dict:
    out = {"标题": title, "章节": sections}
    if checks is not None:
        out["核对证据"] = checks
    return out


def draw(tmp_path: Path, *, zh=None, en=None, name="ws") -> dict:
    """Write the given blocks, draw both languages, return {"md": {lang: text}, "html": {lang: text}, "result": ...}."""
    ws = tmp_path / name
    ws.mkdir()
    for lang, data in (("zh", zh), ("en", en)):
        if data is not None:
            (ws / f"report_blocks.{lang}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / f"{name}_out"
    langs = "both" if zh is not None and en is not None else ("zh" if zh is not None else "en")
    result = reportpage.draw(ws, langs, out)
    assert result["problems"] == [], result["problems"]
    md, html = {}, {}
    for lang in ("zh", "en"):
        if (out / f"report.{lang}.md").is_file():
            md[lang] = (out / f"report.{lang}.md").read_text(encoding="utf-8")
            html[lang] = (out / f"report.{lang}.html").read_text(encoding="utf-8")
    return {"md": md, "html": html, "result": result}


def part(md: str, title: str) -> str:
    """One H2 section: the heading line through the line before the next H2."""
    out, on = [], False
    for line in md.splitlines():
        if line.startswith("## "):
            if on:
                break
            on = line == f"## {title}"
        if on:
            out.append(line)
    return "\n".join(out)


def table_lines(md: str) -> list[str]:
    return [ln for ln in md.splitlines() if ln.startswith("|")]


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def expected_md(data: dict, lang: str) -> list[str]:
    """The whole Markdown file a block file should produce, built here from the invented input alone.

    Title, then each section (heading, body, tables), then the check lines in the order want, got, gap, closed,
    other fields. Compare with md.split("\\n") so that any added line, in any wording, fails the test.
    """
    lines = [f"# {data['标题']}", ""]
    for sec in data["章节"]:
        lines += [f"## {sec['小标题']}", "", str(sec["正文"]), ""]
        for tbl in sec.get("表格", []):
            lines.append("| " + " | ".join(str(h) for h in tbl["表头"]) + " |")
            lines.append("|" + "---|" * len(tbl["表头"]))
            lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in tbl["行"]]
            lines.append("")
    checks = data.get("核对证据")
    if checks:
        lines += [f"## {HEAD[lang]}", ""]
        for row in checks:
            fields = [f"want={row['期望值']}", f"got={row['实算值']}", f"gap={row['差值']}", f"closed={row['是否对上']}"]
            fields += [f"{k}={v}" for k, v in row.items() if k not in ("核对项", "期望值", "实算值", "差值", "是否对上")]
            lines.append(f"- {row['核对项']}: " + "; ".join(fields))
        lines.append("")
    return "\n".join(lines).split("\n")


# ---------- the page (HTML) side: the same whole-file comparison ----------

PAGE_WORDS = {
    "zh": {"body": "报告正文", "checks": "核对证据", "suffix": "分析报告", "yes": "对上", "no": "没对上",
           "cols": ["核对项", "实际 got", "期望 want", "差值 gap", "是否对上 closed"], "other": "其他字段"},
    "en": {"body": "Report body", "checks": "Check evidence", "suffix": "Analysis report", "yes": "yes", "no": "no",
           "cols": ["Check", "Got", "Want", "Gap", "Closed"], "other": "Other fields"},
}
_NUMBER_CELL = re.compile(r"[−+\-]?[\d,]+(\.\d+)?(%|pp)?|—")
_CHECK_KEYS = ("核对项", "期望值", "实算值", "差值", "是否对上")


def _esc(value) -> str:
    return _html.escape(str(value), quote=True)


def _plain(text) -> str:
    text = str(text)
    assert not any(mark in text for mark in ("*", "\x60", "\n")) and not text.startswith(("#", "|", ">", "- ", "![")), (
        "expected_html only knows plain one-line text; use plain text in the invented blocks")
    return text


def _check_cell(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return "—" if value is None else _esc(value)


def expected_html(data: dict, lang: str) -> list[str]:
    """The visible part of the page (everything between <body> and </body>), built here from the invented input alone.

    One H1, one "report body" section holding each block as the page lays it out (H3 title, one paragraph, tables),
    then the check table. Compare with page_body(html) so that any added tag or sentence, in any wording, fails.
    """
    ui = PAGE_WORDS[lang]
    blocks = []
    for sec in data["章节"]:
        blocks.append(f"<h3>{_esc(_plain(sec['小标题']))}</h3>")
        blocks.append(f"<p>{_esc(_plain(sec['正文']))}</p>")
        for tbl in sec.get("表格", []):
            head = "".join(("<th>" if i == 0 else '<th class="r">') + _esc(_plain(h)) + "</th>" for i, h in enumerate(tbl["表头"]))
            rows = "".join(
                "<tr>" + "".join(('<td class="r">' if _NUMBER_CELL.fullmatch(str(c).strip()) else "<td>") + _esc(_plain(str(c).strip())) + "</td>" for c in row) + "</tr>"
                for row in tbl["行"]
            )
            blocks.append(f'<div class="tw"><table><tr>{head}</tr>{rows}</table></div>')
    text = f"<h1>{_esc(data['标题'])}</h1>\n" + f'<section class="full"><h2>{ui["body"]}</h2>\n' + "\n".join(blocks) + "\n</section>\n"
    checks = data.get("核对证据")
    if checks:
        has_other = any(k not in _CHECK_KEYS for row in checks for k in row)
        cols = ui["cols"] + ([ui["other"]] if has_other else [])
        rows = ""
        for row in checks:
            closed = row["是否对上"]
            closed_text = (ui["yes"] if closed else ui["no"]) if isinstance(closed, bool) else _check_cell(closed)
            other = "; ".join(f"{k}={v}" for k, v in row.items() if k not in _CHECK_KEYS)
            rows += ("<tr>" f"<td>{_esc(row['核对项'])}</td>" f'<td class="r">{_check_cell(row["实算值"])}</td>'
                     f'<td class="r">{_check_cell(row["期望值"])}</td>' f'<td class="r">{_check_cell(row["差值"])}</td>'
                     f"<td>{closed_text}</td>" + (f"<td>{_esc(other)}</td>" if has_other else "") + "</tr>")
        text += (f'<section class="checks"><h2>{ui["checks"]}</h2><div class="tw"><table><tr>'
                 + "".join(f"<th>{c}</th>" for c in cols) + f"</tr>{rows}</table></div></section>\n")
    else:
        text += "\n"
    return text.split("\n")


def page_body(page: str) -> list[str]:
    assert page.count("<body>\n") == 1 and page.count("</body>") == 1
    return page.split("<body>\n", 1)[1].split("</body>", 1)[0].split("\n")


def assert_page_is_exactly(page: str, data: dict, lang: str) -> None:
    """The page shows what the blocks say and nothing else: language, title, head and the whole body."""
    assert f'<html lang="{lang}">' in page.splitlines()
    assert f"<title>{_esc(data['标题'])} · {PAGE_WORDS[lang]['suffix']}</title>" in page.splitlines()
    head = page.split("<head>\n", 1)[1].split("</head>", 1)[0].splitlines()
    style = "\n".join(head[3:])
    assert head[:2] == ['<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">']
    assert style.startswith("<style>") and style.endswith("</style>") and "<" not in style[7:-8]  # the head holds nothing else
    assert page_body(page) == expected_html(data, lang)


def page_only_edit(monkeypatch, edit) -> None:
    """Make the page layout alter its own output text only; the Markdown is untouched."""
    real = reportpage.render_report_html

    def edited(**kwargs):
        out = dict(real(**kwargs))
        out["html"] = edit(out["html"])
        return out

    monkeypatch.setattr(reportpage, "render_report_html", edited)
