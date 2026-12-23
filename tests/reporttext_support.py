"""Helpers for display-only report tests: write fictional report blocks, run draw, read back the Markdown.

Nothing here computes or judges. The blocks are what an AI would write; draw only lays them out.
"""

from __future__ import annotations

import json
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
