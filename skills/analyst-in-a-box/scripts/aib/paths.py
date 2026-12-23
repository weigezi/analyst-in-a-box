"""Read a value out of a JSON-like record by a path string. One small helper, no dependencies.

A path is steps joined as in these examples (dot and bracket forms can be mixed freely):

    cuts.0.result.got        dot form; a digit step indexes a list (and also matches a "0" key of a mapping)
    cuts[0].result.got       bracket form; [n] is a list index (a mapping with the key "n" also matches)
    a["b.c"]  a['b']         bracket with a quoted key; use it for keys that hold dots, brackets or spaces
    [0].x                    a path may start with a bracket step
    by_month.01              a digit step with a leading zero ("01", "007") matches on a mapping ONLY the key written the
                             same way: a record that has just the key "1" does not answer by_month.01. On a LIST the same
                             step is the index (l.01 is l[1]). A step without a leading zero ("1") matches the key "1",
                             then an int key 1.
    a.k[usd]                 the key "k[usd]": a path that does not parse is read as the older plain form, split on dots,
                             each part taken as a key text (or a list index when it is digits)

If a record holds both a list "b" (or a mapping "b" with the key "0" or 0) and a literal key "b[0]", the path b[0]
reads item 0 of b: b wins. The literal key is reached by quoting it, ["b[0]"]. When b has no item 0, b[0] still finds
the literal key (older plain form).

Every path the older plain dot form could find is still found. Apart from the one rule written above (a same-named list,
or mapping with the key "0", wins over a literal bracket key), nothing here picks, repairs or guesses: a path that is malformed or does not exist in
the record is reported as such.

Interface (parse, resolve, MISSING, PathError, is_missing are stable; lookup, parse_steps and Step were added later):
    MISSING                  the sentinel that resolve() returns when the path has no value in the record
    parse(path) -> list      the steps, each a str (a key) or an int (an index). Raises PathError on a malformed path.
    parse_steps(path)        the same steps as Step(value, raw): raw is the step's own text, so "01" keeps its zero
    resolve(obj, path)       the value at the path, or MISSING. Never raises: a malformed path is MISSING too.
    lookup(obj, path)        (value, reason): reason is None when found, "malformed_path: ..." when the path is badly
                             formed and nothing is found, "not_in_record" when the path is fine but the record lacks it
    is_missing(value)        True when value is MISSING
"""
from __future__ import annotations

from typing import NamedTuple

MISSING = object()


class PathError(ValueError):
    """The path string is not well formed (empty step, unclosed bracket, bad index, unclosed quote)."""


class Step(NamedTuple):
    value: "str | int"  # an int for an index step ([n] or an all-digit dot step), else the key text
    raw: str            # the step's own text as written ("01" stays "01")


def _fail(path: str, why: str):
    raise PathError(f"bad path {path!r}: {why}")


def parse_steps(path: str) -> list[Step]:
    """Split a path into steps. Dot steps that are all digits and [n] steps become ints; other steps stay str.
    A negative or non-numeric [x] without quotes is rejected."""
    if not isinstance(path, str) or not path:
        _fail(path, "empty path")
    steps: list[Step] = []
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
                key = "".join(buf)
                steps.append(Step(key, key))
            else:
                j = path.find("]", i)
                if j < 0:
                    _fail(path, "unclosed [")
                inner = path[i:j]
                if not inner.isascii() or not inner.isdigit():
                    _fail(path, f"[{inner}] is not a non-negative index; quote a key as [\"name\"]")
                steps.append(Step(int(inner), inner))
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
            steps.append(Step(int(key) if key.isascii() and key.isdigit() else key, key))
            i = j
            if i < n and path[i] == ".":
                i += 1
                if i >= n:
                    _fail(path, "path ends with a dot")
    return steps


def parse(path: str) -> list:
    """The step values only (str keys and int indexes). Raises PathError on a malformed path."""
    return [s.value for s in parse_steps(path)]


def _walk(obj, steps: list[Step]):
    cur = obj
    for s in steps:
        if isinstance(cur, dict):
            # A leading-zero step ("01": raw differs from str(int)) matches only its own text on a mapping, never the key "1".
            # Any other step matches its text first, then an int key.
            tries = (s.raw,) if isinstance(s.value, int) and s.raw != str(s.value) else (s.raw, s.value)
            for k in tries:
                if k in cur:
                    cur = cur[k]
                    break
            else:
                return MISSING
        elif isinstance(cur, list) and isinstance(s.value, int) and s.value < len(cur):
            cur = cur[s.value]
        else:
            return MISSING
    return cur


def _plain(obj, path: str):
    """The older plain form: split on dots, every part a key text (or a list index when all digits)."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return MISSING
    return cur


def resolve(obj, path: str):
    """The value at `path` in a JSON-like `obj` (dicts and lists), or MISSING. Never raises.
    The path is read with the dot and bracket rules first; if that finds nothing it is read once more in the older
    plain form, so a key such as "k[usd]" reached as a.k[usd] is still found."""
    if not isinstance(path, str):
        return MISSING
    try:
        got = _walk(obj, parse_steps(path))
    except PathError:
        got = MISSING
    if got is MISSING:
        got = _plain(obj, path)
    return got


def lookup(obj, path: str):
    """(value, reason). reason is None when the value is found. Otherwise value is MISSING and the reason says which
    kind of miss it is: "malformed_path: <what is wrong>" or "not_in_record"."""
    got = resolve(obj, path)
    if got is not MISSING:
        return got, None
    try:
        parse_steps(path)
    except PathError as exc:
        return MISSING, f"malformed_path: {exc}"
    return MISSING, "not_in_record"


def is_missing(value) -> bool:
    return value is MISSING
