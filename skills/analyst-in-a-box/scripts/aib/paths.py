"""Read a value out of a JSON-like record by a path string. One small helper, no dependencies.

A path is steps joined as in these examples (dot and bracket forms can be mixed freely):

    cuts.0.result.got        dot form; a digit step indexes a list (and also matches a "0" key of a mapping)
    cuts[0].result.got       bracket form; [n] is a list index (a mapping with the key "n" also matches)
    a["b.c"]  a['b']         bracket with a quoted key; use it for keys that hold dots, brackets or spaces
    [0].x                    a path may start with a bracket step

Nothing here picks, repairs or guesses: a path that is malformed or does not exist in the record is reported as such.

Interface:
    MISSING                  the sentinel that resolve() returns when the path has no value in the record
    parse(path) -> list      the steps, each a str (a key) or an int (an index). Raises PathError on a malformed path.
    resolve(obj, path)       the value at the path, or MISSING. Never raises: a malformed path is MISSING too.
    is_missing(value)        True when value is MISSING
"""
from __future__ import annotations

MISSING = object()


class PathError(ValueError):
    """The path string is not well formed (empty step, unclosed bracket, bad index, unclosed quote)."""


def _fail(path: str, why: str):
    raise PathError(f"bad path {path!r}: {why}")


def parse(path: str) -> list:
    """Split a path into steps. Dot steps that are all digits and [n] steps become ints; other steps stay str.
    A negative or non-numeric [x] without quotes is rejected."""
    if not isinstance(path, str) or not path:
        _fail(path, "empty path")
    steps: list = []
    i, n = 0, len(path)
    while i < n:
        ch = path[i]
        if ch == "[":
            i += 1
            if i < n and path[i] in "\"'":
                quote = path[i]
                i += 1
                buf = []
                while i < n and path[i] != quote:
                    if path[i] == "\\" and i + 1 < n and path[i + 1] in (quote, "\\"):
                        i += 1
                    buf.append(path[i])
                    i += 1
                if i >= n:
                    _fail(path, "unclosed quote")
                i += 1  # closing quote
                if i >= n or path[i] != "]":
                    _fail(path, "expected ] after the quoted key")
                i += 1
                steps.append("".join(buf))
            else:
                j = path.find("]", i)
                if j < 0:
                    _fail(path, "unclosed [")
                inner = path[i:j]
                if not inner.isascii() or not inner.isdigit():
                    _fail(path, f"[{inner}] is not a non-negative index; quote a key as [\"name\"]")
                steps.append(int(inner))
                i = j + 1
            if i < n and path[i] not in ".[":
                _fail(path, "expected . or [ after ]")
            if i < n and path[i] == ".":
                i += 1
                if i >= n:
                    _fail(path, "path ends with a dot")
        else:
            j = i
            while j < n and path[j] not in ".[":
                j += 1
            key = path[i:j]
            if not key:
                _fail(path, "empty step")
            steps.append(int(key) if key.isascii() and key.isdigit() else key)
            i = j
            if i < n and path[i] == ".":
                i += 1
                if i >= n:
                    _fail(path, "path ends with a dot")
    return steps


def resolve(obj, path: str):
    """The value at `path` in a JSON-like `obj` (dicts and lists), or MISSING. Never raises."""
    try:
        steps = parse(path)
    except PathError:
        return MISSING
    cur = obj
    for s in steps:
        if isinstance(cur, dict):
            if s in cur:
                cur = cur[s]
            elif isinstance(s, int) and str(s) in cur:
                cur = cur[str(s)]
            else:
                return MISSING
        elif isinstance(cur, list) and isinstance(s, int) and s < len(cur):
            cur = cur[s]
        else:
            return MISSING
    return cur


def is_missing(value) -> bool:
    return value is MISSING
