"""Structural check for understanding exploration.yaml files (pandas + yaml only).

No product code. Every exploration must parse; declare process, must_answer and
premortem; reference only existing columns; use the seven family ids (or
custom: true) and the four relation kinds; and keep cut-eligible `other`
within max(3, floor(0.25 * N)).
"""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import yaml

FAMILY_IDS = {"time", "geography", "channel", "people", "product", "other", "data_quality"}
RELATION_KINDS = {"same", "derived", "independent", "exclusive_additive"}
MUST_ANSWER_KEYS = {"grain", "key", "time_definition", "amount_definition", "status_meaning"}
MAX_DIM_VALUES = 50


def other_cap(n_eligible: int) -> int:
    return max(3, int(math.floor(0.25 * n_eligible)))


def cut_eligible(df: pd.DataFrame, key_cols: list, measure_cols: list, date_cols: list) -> list[str]:
    skip = set(key_cols) | set(measure_cols) | set(date_cols)
    out = []
    for c in df.columns:
        if c in skip:
            continue
        n = df[c].dropna().nunique()
        if 2 <= n <= MAX_DIM_VALUES:
            out.append(c)
    return out


def check_one(table_dir: Path) -> list[str]:
    """Return a list of problem strings; empty means ok."""
    problems = []
    csv_path = table_dir / "data.csv"
    exp_path = table_dir / "exploration.yaml"
    if not csv_path.exists():
        return [f"{table_dir.name}: missing data.csv"]
    if not exp_path.exists():
        return [f"{table_dir.name}: missing exploration.yaml"]
    df = pd.read_csv(csv_path)
    try:
        exploration = yaml.safe_load(exp_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — report parse errors as check failures
        return [f"{table_dir.name}: exploration.yaml parse error: {e}"]
    if not isinstance(exploration, dict):
        return [f"{table_dir.name}: exploration.yaml must be a mapping"]

    for req in ("process", "must_answer", "premortem"):
        if req not in exploration:
            problems.append(f"{table_dir.name}: missing required field {req}")

    process = exploration.get("process") or {}
    key_cols = list(process.get("key") or [])
    must = exploration.get("must_answer") or {}
    if isinstance(must, dict) and not MUST_ANSWER_KEYS.issubset(must):
        problems.append(f"{table_dir.name}: must_answer missing keys {sorted(MUST_ANSWER_KEYS - set(must))}")

    # Collect declared columns
    families = exploration.get("families") or {}
    declared_cols = set()
    for fid, fam in families.items():
        if fid not in FAMILY_IDS and not (isinstance(fam, dict) and fam.get("custom") is True):
            problems.append(f"{table_dir.name}: unknown family id {fid} without custom: true")
        if not isinstance(fam, dict):
            problems.append(f"{table_dir.name}: family {fid} must be a mapping")
            continue
        if fid not in FAMILY_IDS and fam.get("custom") is True:
            if not fam.get("label") or not fam.get("six_q"):
                problems.append(f"{table_dir.name}: custom family {fid} needs label and six_q")
        for c in fam.get("columns") or []:
            declared_cols.add(c)
            if c not in df.columns:
                problems.append(f"{table_dir.name}: family {fid} references missing column {c}")
        for rel in fam.get("relations") or []:
            kind = (rel or {}).get("kind")
            if kind not in RELATION_KINDS:
                problems.append(f"{table_dir.name}: relation kind {kind!r} not in {sorted(RELATION_KINDS)}")
            for side in ("a", "b"):
                col = (rel or {}).get(side)
                if col and col not in df.columns:
                    problems.append(f"{table_dir.name}: relation references missing column {col}")

    for c in key_cols:
        if c not in df.columns:
            problems.append(f"{table_dir.name}: process.key column missing: {c}")

    dims = exploration.get("dimensions") or {}
    for col, meta in dims.items():
        if col not in df.columns:
            problems.append(f"{table_dir.name}: dimension references missing column {col}")
        declared_cols.add(col)

    # Date / measure heuristics for cut-eligible: date-like names and numeric amount columns
    date_cols = []
    for fam in families.values():
        if not isinstance(fam, dict):
            continue
        if fam is families.get("time"):
            date_cols.extend(fam.get("columns") or [])
            if fam.get("chosen_date"):
                date_cols.append(fam["chosen_date"])
    date_cols = list(dict.fromkeys(date_cols))
    # amount / fare / tuition style measure columns
    measure_cols = [c for c in df.columns if c.lower() in {"amount", "fare", "tuition", "revenue", "spend"}]
    if not measure_cols:
        # fall back: first numeric non-key non-date
        for c in df.columns:
            if c in key_cols or c in date_cols:
                continue
            if pd.api.types.is_numeric_dtype(df[c]):
                measure_cols.append(c)
                break

    eligible = cut_eligible(df, key_cols, measure_cols, date_cols)
    cap = other_cap(len(eligible))
    other = families.get("other") or {}
    other_cols = list(other.get("columns") or [])
    other_eligible = [c for c in other_cols if c in eligible]
    if len(other_eligible) > cap:
        problems.append(
            f"{table_dir.name}: other_too_large: {other_eligible} "
            f"(cap={cap}, N={len(eligible)})"
        )

    # Top-level relations if present
    for rel in exploration.get("relations") or []:
        kind = (rel or {}).get("kind")
        if kind not in RELATION_KINDS:
            problems.append(f"{table_dir.name}: top-level relation kind {kind!r} invalid")

    return problems


def check_all(root: Path | None = None) -> list[str]:
    root = root or Path(__file__).resolve().parent
    problems = []
    for d in sorted(root.iterdir()):
        if d.name.startswith("__") or d.name.startswith("."):
            continue
        if d.is_dir() and (d / "exploration.yaml").exists():
            problems.extend(check_one(d))
    return problems


if __name__ == "__main__":
    probs = check_all()
    if probs:
        print("FAIL")
        for p in probs:
            print(" -", p)
        raise SystemExit(1)
    print("OK: all explorations pass structural check")
