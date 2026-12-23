"""Scanner behind the 'no script decides how many to look at' guard (card 8b).

First version: the spellings the first guard knew, python files only, line by line (regular expressions).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

_NUMERIC_KEEP = re.compile(r"\b(keep|top|top_n|topn|n_top|first|head_n|max_items)\w*\s*(:\s*[\w |\[\]]+)?=\s*-?\d")
_FIRST_N_CUT = re.compile(r"\[\s*(0\s*)?:\s*4\s*\]|\.head\(\s*4\s*\)|nlargest\(\s*4\b|nsmallest\(\s*4\b|islice\([^)]*,\s*4\s*\)")
_RANKED_SLICE = re.compile(r"\b(segs|ranked|rows|steps|items|segments|enums|top|main|order\w*|sorted\w*)\[\s*(0\s*)?:\s*\d+\s*\]")


class Hit(NamedTuple):
    file: str
    line: int
    kind: str
    text: str


def scan_py(source: str, file: str = "<memory>") -> list[Hit]:
    hits = []
    for no, line in enumerate(source.splitlines(), 1):
        code = line.split("#", 1)[0]
        for kind, rx in (("count-assign", _NUMERIC_KEEP), ("head-slice", _FIRST_N_CUT), ("head-slice", _RANKED_SLICE)):
            if rx.search(code):
                hits.append(Hit(file, no, kind, code.strip()))
                break
    return hits


def scan_text(source: str, file: str = "<memory>") -> list[Hit]:
    return []


def scan_tree(root) -> list[Hit]:
    root = Path(root)
    hits: list[Hit] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "vendor" in p.parts or "__pycache__" in p.parts:
            continue
        if p.suffix == ".py":
            hits += scan_py(p.read_text(encoding="utf-8"), str(p.relative_to(root)))
    return hits
