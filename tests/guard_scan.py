"""Scanner behind the 'no script decides how many to look at' guard (card 8b).

It reads source text and lists the spellings it knows. It does NOT prove behaviour: a spelling that is not listed
below is not caught. Spellings caught (python, by syntax tree, so spacing and keyword/positional do not matter):

  head-slice        x[:4], x[0:4], x[: 5], df.iloc[:4, 0], and the same with a named constant: N = 4; x[:N]
  head-call         .head(4), .head(n=4), nlargest(4, ..), nlargest(n=4, ..), nsmallest, islice(xs, 4)
  count-default     def f(keep=4), def f(limit: int = 4), def f(*, max_rows=4)
  count-keyword     f(limit=4), g(top_n=3)
  count-assign      keep = 4, top = 4
  count-or-default  keep or 4, keep if keep is not None else 4
  count-get-default params.get("keep", 4)
and (text, line by line, for .js .j2 .html):
  js-head-slice     .slice(0, 4), .slice(0, N) with const N = 4
  tpl-head-slice    {{ rows[:4] }}
  js-count-default  keep = 4, limit || 4

Legit forms that are NOT flagged: a slice of a string literal ('2026-12-23'[:4]) or f-string; a slice of str(..),
.hexdigest(), .isoformat(), .strftime(..); a slice whose bound is a variable the caller supplied (x[:keep]);
x[1:], x[-1], x[:-1]; keep=None, limit=None, top_n=None; duplicated(keep=False); head() without a number.
Known legit sites inside skills/ are listed one by one in the whitelist of the test file.
"""

from __future__ import annotations

import ast
import re
from typing import NamedTuple

COUNT_NAME = re.compile(r"^(?:(?:keep|top|limit|first)\w*|max_(?:rows|items|n|count|results|enums)|n_(?:top|rows|items)\w*|nrows|head_n)$")
_STR_RECEIVER_CALLS = {"hexdigest", "isoformat", "strftime", "lower", "upper", "hex"}
_HEAD_CALLS = {"head", "nlargest", "nsmallest"}


class Hit(NamedTuple):
    file: str
    line: int
    kind: str
    text: str


def _norm(seg: str | None) -> str:
    return " ".join((seg or "").split())


def _consts(tree: ast.AST) -> dict[str, int]:
    """Names assigned only whole-number constants anywhere in the file."""
    good: dict[str, int] = {}
    bad: set[str] = set()
    for node in ast.walk(tree):
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        for t in targets:
            if not isinstance(t, ast.Name):
                continue
            if isinstance(value, ast.Constant) and type(value.value) is int:
                if good.get(t.id, value.value) != value.value:
                    bad.add(t.id)
                good[t.id] = value.value
            else:
                bad.add(t.id)
    return {k: v for k, v in good.items() if k not in bad}


def _int(node, consts) -> int | None:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        v = _int(node.operand, consts)
        return None if v is None else -v
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return None


def _names_in(node) -> list[str]:
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.append(n.id)
        elif isinstance(n, ast.Attribute):
            out.append(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
    return out


def _is_text_receiver(node) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name) and f.id == "str":
            return True
        if isinstance(f, ast.Attribute) and f.attr in _STR_RECEIVER_CALLS:
            return True
    return False


def scan_py(source: str, file: str = "<memory>") -> list[Hit]:
    tree = ast.parse(source)
    consts = _consts(tree)
    hits: list[Hit] = []

    def add(node, kind):
        hits.append(Hit(file, getattr(node, "lineno", 0), kind, _norm(ast.get_source_segment(source, node))))

    def positive(node):
        v = _int(node, consts)
        return v is not None and v >= 1

    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript):
            sl = node.slice
            if isinstance(sl, ast.Tuple) and sl.elts:
                sl = sl.elts[0]
            if isinstance(sl, ast.Slice) and positive(sl.upper) and (
                    sl.lower is None or _int(sl.lower, consts) == 0) and not _is_text_receiver(node.value):
                add(node, "head-slice")
        elif isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            kws = {k.arg: k.value for k in node.keywords if k.arg}
            if name in _HEAD_CALLS:
                arg = node.args[0] if node.args else kws.get("n")
                if arg is not None and positive(arg):
                    add(node, "head-call")
            elif name == "islice":
                arg = node.args[-1] if len(node.args) >= 2 else kws.get("stop")
                if arg is not None and positive(arg):
                    add(node, "head-call")
            for k in node.keywords:
                if k.arg and COUNT_NAME.match(k.arg) and positive(k.value):
                    add(node, "count-keyword")
            if name == "get" and len(node.args) == 2 and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str) and COUNT_NAME.match(node.args[0].value) \
                    and positive(node.args[1]):
                add(node, "count-get-default")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            pos = a.posonlyargs + a.args
            for arg, default in list(zip(pos[len(pos) - len(a.defaults):], a.defaults)) + \
                    [(x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]:
                if COUNT_NAME.match(arg.arg) and positive(default):
                    hits.append(Hit(file, node.lineno, "count-default", _norm(f"{arg.arg}={ast.unparse(default)}")))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if value is not None and positive(value) and any(
                    isinstance(t, ast.Name) and COUNT_NAME.match(t.id) for t in targets):
                add(node, "count-assign")
        elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            for i, v in enumerate(node.values[1:], 1):
                if positive(v) and any(COUNT_NAME.match(n) for x in node.values[:i] for n in _names_in(x)):
                    add(node, "count-or-default")
                    break
        elif isinstance(node, ast.IfExp):
            for branch, other in ((node.orelse, node.body), (node.body, node.orelse)):
                if positive(branch) and any(COUNT_NAME.match(n) for x in (node.test, other) for n in _names_in(x)):
                    add(node, "count-or-default")
                    break
    return hits


_JS_CONST = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(\d+)\b")
_JS_SLICE = re.compile(r"\.slice\(\s*0?\s*,\s*(\d+|[A-Za-z_]\w*)\s*\)")
_TPL_SLICE = re.compile(r"\[\s*(?:0\s*)?:\s*([1-9]\d*)\s*\]")
_JS_COUNT = re.compile(r"\b((?:keep|top|limit|first)\w*|max_?(?:rows|items|n|count|results))\s*(?:=|\|\||\?\?)\s*([1-9]\d*)\b")


def scan_text(source: str, file: str = "<memory>") -> list[Hit]:
    consts = {m.group(1): int(m.group(2)) for m in _JS_CONST.finditer(source)}
    hits: list[Hit] = []
    for no, line in enumerate(source.splitlines(), 1):
        for m in _JS_SLICE.finditer(line):
            tok = m.group(1)
            val = int(tok) if tok.isdigit() else consts.get(tok)
            if val is not None and val >= 1:
                hits.append(Hit(file, no, "js-head-slice", _norm(m.group(0))))
        for m in _TPL_SLICE.finditer(line):
            hits.append(Hit(file, no, "tpl-head-slice", _norm(m.group(0))))
        for m in _JS_COUNT.finditer(line):
            hits.append(Hit(file, no, "js-count-default", _norm(m.group(0))))
    return hits


def scan_tree(root) -> list[Hit]:
    """Every .py (syntax tree) and every .js .j2 .html (text) under root, except vendor/ and __pycache__/."""
    from pathlib import Path

    root = Path(root)
    hits: list[Hit] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "vendor" in p.parts or "__pycache__" in p.parts:
            continue
        rel = str(p.relative_to(root))
        if p.suffix == ".py":
            hits += scan_py(p.read_text(encoding="utf-8"), rel)
        elif p.suffix in (".js", ".j2", ".html"):
            hits += scan_text(p.read_text(encoding="utf-8"), rel)
    return hits
