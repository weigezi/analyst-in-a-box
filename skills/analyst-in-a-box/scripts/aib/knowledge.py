"""Open knowledge archive and question-evidence hard checks.

Records live in ``knowledge/records.jsonl`` (append-only). Readable pages under
``knowledge/*.md`` are regenerated from that file. Question lists must carry
in-workspace evidence and must not re-ask a still-active confirmed item unless
they declare a new conflict.

Source calibration reuses the materials list and the workspace-bound path rule
from ``understanding`` (resolve + in-root check, including symlinks that leave
the workspace). Path checks catch ``RuntimeError`` / ``ValueError`` / ``OSError``
and treat them as invalid instead of crashing.

New writes accept only ``user_confirmed`` / ``material`` / ``data_inferred``.
Reading an older workspace keeps legacy source labels without raising.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import yaml

from . import understanding

TOPICS = (
    "tables",
    "relations",
    "metrics",
    "conventions",
    "sql-patterns",
    "pitfalls",
    "glossary",
    "open-questions",
)
SOURCE_KINDS = frozenset({"user_confirmed", "material", "data_inferred"})
# Historical labels that may appear in an older records.jsonl (read-only compat).
LEGACY_SOURCE_KINDS = frozenset(
    {
        "user",
        "document",
        "inferred",
        "data",
        "data_checked",
        "system_record",
        "formula",
        "default",
        "general_knowledge",
        "demo_setting",
    }
)
STATUSES = frozenset({"confirmed", "inferred", "open"})

# path, optional :start or :start-end (1-based inclusive line range)
_EVIDENCE_REF = re.compile(r"^(?P<path>.+?)(?::(?P<start>\d+)(?:-(?P<end>\d+))?)?$")
# material where as a line / span; optional leading minus so negatives are caught
_WHERE_LINES = re.compile(r"^(?P<start>-?\d+)(?:-(?P<end>-?\d+))?$")


class KnowledgeRejected(ValueError):
    error_id = "knowledge_rejected"

    def __init__(self, message: str):
        super().__init__(message)


def _today() -> str:
    return dt.date.today().isoformat()


def is_enabled(workspace) -> bool:
    """True when the workspace carries landing.json (new-route style)."""
    return (Path(workspace) / "landing.json").is_file()


def _resolve_inside(workspace, rel) -> Path | None:
    """Return the resolved file path if it is a file inside the workspace root.

    Mirrors ``understanding._recalc_ok``: ``resolve()`` then ``is_relative_to``.
    Absolute paths, ``..`` escapes, and symlinks that leave the root are refused.
    ``RuntimeError`` / ``ValueError`` / ``OSError`` yield None (invalid, no crash).
    """
    if rel is None or rel == "":
        return None
    try:
        root = Path(workspace).resolve()
        raw = Path(str(rel))
        candidate = raw if raw.is_absolute() else (Path(workspace) / raw)
        path = candidate.resolve()
        if not path.is_relative_to(root):
            return None
        if not path.is_file():
            return None
        return path
    except (RuntimeError, ValueError, OSError):
        return None


def parse_evidence_ref(ref: str) -> tuple[str, int | None, int | None]:
    """Split ``path``, ``path:12``, or ``path:12-18`` into (path, start, end)."""
    if not isinstance(ref, str) or not ref.strip():
        raise KnowledgeRejected("evidence ref must be a non-empty string")
    m = _EVIDENCE_REF.match(ref.strip())
    if not m:
        raise KnowledgeRejected(f"evidence ref is not a path: {ref!r}")
    path = m.group("path")
    start_s, end_s = m.group("start"), m.group("end")
    start = int(start_s) if start_s else None
    end = int(end_s) if end_s else (start if start_s else None)
    return path, start, end


def _line_range_reason(path: Path, start: int, end: int, *, label: str) -> str | None:
    """Shared bounds check for evidence refs and material ``where`` spans."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return f"{label} file unreadable ({exc})"
    n = len(text.splitlines())
    if start < 1 or end < start or end > n:
        return f"{label} line range out of bounds (file has {n} lines)"
    return None


def check_evidence_ref(workspace, ref: str) -> str | None:
    """Return a failure reason, or None when the evidence ref is valid."""
    try:
        rel, start, end = parse_evidence_ref(ref)
    except KnowledgeRejected as exc:
        return str(exc)
    path = _resolve_inside(workspace, rel)
    if path is None:
        return f"evidence path missing or outside workspace: {ref}"
    if start is None:
        return None
    hi = end if end is not None else start
    return _line_range_reason(path, start, hi, label=f"evidence {ref}")


def _material_row_path(workspace, material_ref: str | None) -> Path | None:
    """Listed material whose registered path resolves to a file inside the workspace."""
    if not material_ref or not isinstance(material_ref, str):
        return None
    materials = understanding.load_materials(workspace)
    row = understanding._material_row(materials, material_ref)
    if row is None:
        return None
    rel = row.get("path") or material_ref
    return _resolve_inside(workspace, rel)


def _validate_where(path: Path, where: str) -> None:
    """When ``where`` looks like a line / span (including negatives), require a valid range."""
    m = _WHERE_LINES.match(where.strip())
    if not m:
        return
    start = int(m.group("start"))
    end_s = m.group("end")
    end = int(end_s) if end_s is not None else start
    reason = _line_range_reason(path, start, end, label=f"material where {where!r}")
    if reason:
        raise KnowledgeRejected(reason)


def _probe_from_evidence(evidence: list) -> str | None:
    for item in evidence or []:
        if not isinstance(item, str) or not item.strip():
            continue
        try:
            rel, _, _ = parse_evidence_ref(item)
        except KnowledgeRejected:
            continue
        return rel
    return None


def _normalize_source(workspace, source, status: str, evidence: list) -> tuple[dict, str]:
    if not isinstance(source, dict):
        raise KnowledgeRejected("source must be a mapping")
    kind = source.get("kind")
    if kind not in SOURCE_KINDS:
        raise KnowledgeRejected(
            f"source.kind must be one of {', '.join(sorted(SOURCE_KINDS))}"
        )

    if kind == "user_confirmed":
        quote = source.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            # Do not pretend the user confirmed: demote to data_inferred.
            probe = source.get("probe") or _probe_from_evidence(evidence)
            if not probe or _resolve_inside(workspace, probe) is None:
                raise KnowledgeRejected(
                    "user_confirmed without quote demoted to data_inferred, "
                    "but no in-workspace probe was provided"
                )
            return (
                {"kind": "data_inferred", "probe": str(probe)},
                "inferred",
            )
        out = {"kind": "user_confirmed", "quote": quote.strip()}
        if status not in STATUSES:
            status = "confirmed"
        return out, status

    if kind == "material":
        ref = source.get("material")
        where = source.get("where")
        if not where or not isinstance(where, str) or not where.strip():
            raise KnowledgeRejected("material source requires a non-empty where")
        mat_path = _material_row_path(workspace, ref if isinstance(ref, str) else None)
        if mat_path is None:
            raise KnowledgeRejected(
                f"material not found, not listed, or path outside workspace: {ref!r}"
            )
        where_s = where.strip()
        _validate_where(mat_path, where_s)
        out = {
            "kind": "material",
            "material": str(ref),
            "where": where_s,
        }
        if status not in STATUSES:
            status = "confirmed"
        return out, status

    # data_inferred
    probe = source.get("probe")
    if not probe or not isinstance(probe, str):
        raise KnowledgeRejected("data_inferred source requires probe")
    if _resolve_inside(workspace, probe) is None:
        raise KnowledgeRejected(
            f"data_inferred probe missing or outside workspace: {probe!r}"
        )
    return {"kind": "data_inferred", "probe": str(probe)}, "inferred"


def _knowledge_dir(workspace) -> Path:
    return Path(workspace) / "knowledge"


def _records_path(workspace) -> Path:
    return _knowledge_dir(workspace) / "records.jsonl"


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _compat_row(row: dict) -> dict:
    """Leave legacy source kinds readable; do not raise on unknown historical labels."""
    out = dict(row)
    src = out.get("source")
    if isinstance(src, dict):
        kind = src.get("kind")
        # Accepted as-is whether current or legacy; unknown kinds stay for the reader.
        if kind in SOURCE_KINDS or kind in LEGACY_SOURCE_KINDS or kind is not None:
            out["source"] = dict(src)
    return out


def load_records(workspace) -> list[dict]:
    """Load every jsonl row. Legacy source labels are kept without error."""
    return [_compat_row(r) for r in _load_jsonl(_records_path(workspace)) if isinstance(r, dict)]


def active_records(workspace) -> list[dict]:
    """Records whose id is not named in another row's ``supersedes``."""
    rows = load_records(workspace)
    superseded = {
        r.get("supersedes")
        for r in rows
        if isinstance(r, dict) and r.get("supersedes")
    }
    return [r for r in rows if isinstance(r, dict) and r.get("id") not in superseded]


def _validate_supersedes(workspace, rid: str, supersedes: str | None) -> None:
    """Refuse duplicate ids, missing/self targets, and supersedes cycles of any length."""
    rows = load_records(workspace)
    ids = {r.get("id") for r in rows if isinstance(r, dict) and r.get("id")}
    if rid in ids:
        raise KnowledgeRejected(f"duplicate id: {rid}")
    if supersedes is None:
        return
    if supersedes == rid:
        raise KnowledgeRejected("supersedes cannot point to self")
    if supersedes not in ids:
        raise KnowledgeRejected(f"supersedes target not found: {supersedes}")
    edges = {
        r.get("id"): r.get("supersedes")
        for r in rows
        if isinstance(r, dict) and r.get("id")
    }
    # Walk existing edges from the target; hitting rid closes a cycle
    # (A<->B via reused id, or A->B->C->A).
    seen: set[str] = set()
    cur: str | None = supersedes
    while cur:
        if cur == rid:
            raise KnowledgeRejected(f"supersedes would form a cycle involving {rid}")
        if cur in seen:
            break
        seen.add(cur)
        nxt = edges.get(cur)
        cur = nxt if isinstance(nxt, str) and nxt else None


def _source_label(row: dict) -> str:
    src = row.get("source") if isinstance(row.get("source"), dict) else {}
    kind = src.get("kind")
    if kind == "user_confirmed":
        quote = src.get("quote") or ""
        return f"user confirmed / 用户确认 — quote: {quote!r}"
    if kind == "material":
        mid = src.get("material") or ""
        where = src.get("where") or ""
        return f"material / 材料提取 — {mid} where {where}"
    if kind == "data_inferred":
        probe = src.get("probe") or ""
        return f"data inferred (to confirm) / 数据推断（待确认） — {probe}"
    return f"source: {kind}"


def render_markdown(workspace) -> None:
    """Rewrite ``knowledge/index.md`` and per-topic pages from active records."""
    root = _knowledge_dir(workspace)
    root.mkdir(parents=True, exist_ok=True)
    active = active_records(workspace)
    by_topic: dict[str, list[dict]] = {t: [] for t in TOPICS}
    for row in active:
        topic = row.get("topic")
        if topic in by_topic:
            by_topic[topic].append(row)

    index_lines = [
        "# Knowledge archive",
        "",
        "Generated from `records.jsonl`. Active records only (superseded ids stay in the log).",
        "",
        "## Topics",
        "",
    ]
    present: set[str] = set()
    for topic, rows in by_topic.items():
        if not rows:
            continue
        present.add(topic)
        index_lines.append(f"- [{topic}]({topic}.md) — {len(rows)} active")
        for row in rows:
            index_lines.append(f"  - `{row.get('id')}`: {row.get('content')}")
        page = [
            f"# {topic}",
            "",
        ]
        for row in rows:
            page.append(f"## {row.get('id')}")
            page.append("")
            page.append(str(row.get("content") or ""))
            page.append("")
            about = row.get("about") or []
            if about:
                page.append(f"- about: {', '.join(str(a) for a in about)}")
            page.append(f"- status: {row.get('status')}")
            page.append(f"- source: {_source_label(row)}")
            ev = row.get("evidence") or []
            if ev:
                page.append(f"- evidence: {', '.join(str(e) for e in ev)}")
            if row.get("supersedes"):
                page.append(f"- supersedes: {row['supersedes']}")
            page.append("")
        (root / f"{topic}.md").write_text("\n".join(page).rstrip() + "\n", encoding="utf-8")

    for path in root.glob("*.md"):
        if path.name == "index.md":
            continue
        stem = path.stem
        if stem in TOPICS and stem not in present:
            path.unlink()

    if not present:
        index_lines.append("_No active records._")
        index_lines.append("")
    (root / "index.md").write_text("\n".join(index_lines).rstrip() + "\n", encoding="utf-8")


def record(workspace, payload: dict, today: str | None = None) -> dict:
    """Append one knowledge record and regenerate markdown pages.

    Explicit call is the enable path (together with ``landing.json`` for callers
    that gate on ``is_enabled``). Invalid sources are refused and nothing is written.
    """
    if not isinstance(payload, dict):
        raise KnowledgeRejected("knowledge record must be a mapping")
    rid = payload.get("id")
    if not rid or not isinstance(rid, str):
        raise KnowledgeRejected("id is required")
    topic = payload.get("topic")
    if topic not in TOPICS:
        raise KnowledgeRejected(f"topic must be one of {', '.join(TOPICS)}")
    about = payload.get("about") or []
    if not isinstance(about, list) or any(not isinstance(a, str) for a in about):
        raise KnowledgeRejected("about must be a list of strings")
    evidence = payload.get("evidence") or []
    if not isinstance(evidence, list):
        raise KnowledgeRejected("evidence must be a list")
    for ref in evidence:
        reason = check_evidence_ref(workspace, ref) if isinstance(ref, str) else "evidence item must be a string"
        if reason:
            raise KnowledgeRejected(reason)

    status = payload.get("status") or "inferred"
    if status not in STATUSES:
        status = "inferred"
    source, status = _normalize_source(workspace, payload.get("source"), status, evidence)

    supersedes = payload.get("supersedes")
    if supersedes is not None and not isinstance(supersedes, str):
        raise KnowledgeRejected("supersedes must be a string id or null")
    _validate_supersedes(workspace, rid, supersedes)

    row = {
        "id": rid,
        "topic": topic,
        "about": list(about),
        "content": payload.get("content", ""),
        "source": source,
        "evidence": list(evidence),
        "status": status,
        "supersedes": supersedes,
        "recorded": today or _today(),
    }
    root = _knowledge_dir(workspace)
    root.mkdir(parents=True, exist_ok=True)
    path = _records_path(workspace)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    render_markdown(workspace)
    return row


def _load_questions(workspace, questions, path) -> list:
    if questions is not None:
        if not isinstance(questions, list):
            raise KnowledgeRejected("questions must be a list")
        return questions
    if path is None:
        raise KnowledgeRejected("questions list or path is required")
    p = Path(path)
    if not p.is_file():
        alt = Path(workspace) / path
        if alt.is_file():
            p = alt
        else:
            raise KnowledgeRejected(f"questions file not found: {path}")
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "questions" in data:
        data = data["questions"]
    if not isinstance(data, list):
        raise KnowledgeRejected("questions file must be a list (or {questions: [...]})")
    return data


def _confirmed_active_ids(workspace) -> set[str]:
    """Active ids that are confirmed via a real user_confirmed source (with quote)."""
    out = set()
    for row in active_records(workspace):
        if row.get("status") != "confirmed":
            continue
        src = row.get("source") if isinstance(row.get("source"), dict) else {}
        if src.get("kind") != "user_confirmed":
            continue
        quote = src.get("quote")
        if isinstance(quote, str) and quote.strip():
            out.add(row.get("id"))
    return out


def check_questions(workspace, questions=None, *, path=None) -> dict:
    """Hard-check a question list. Pass only when every question clears both gates."""
    items = _load_questions(workspace, questions, path)
    failures: list[dict] = []
    confirmed = _confirmed_active_ids(workspace)

    for i, q in enumerate(items):
        if not isinstance(q, dict):
            failures.append({"index": i, "reason": "question must be a mapping"})
            continue
        qid = q.get("id")
        if not qid:
            failures.append({"index": i, "id": qid, "reason": "missing id"})
            continue
        if not q.get("question"):
            failures.append({"id": qid, "reason": "missing question text"})
            continue
        evidence = q.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            failures.append({"id": qid, "reason": "evidence is empty or missing"})
            continue
        for ref in evidence:
            if not isinstance(ref, str):
                failures.append({"id": qid, "reason": f"evidence item must be a string: {ref!r}"})
                continue
            reason = check_evidence_ref(workspace, ref)
            if reason:
                failures.append({"id": qid, "reason": reason, "evidence": ref})

        about = q.get("about_knowledge_ids") or []
        if about and not isinstance(about, list):
            failures.append({"id": qid, "reason": "about_knowledge_ids must be a list"})
            continue
        # Strict boolean only: strings like "false"/"true" and ints must not bypass.
        conflict = q.get("conflict") is True
        if not conflict:
            hits = [kid for kid in about if kid in confirmed]
            if hits:
                failures.append(
                    {
                        "id": qid,
                        "reason": (
                            "re-asks confirmed knowledge without conflict:true; "
                            f"ids={hits}"
                        ),
                        "confirmed_ids": hits,
                    }
                )

    return {"ok": not failures, "failures": failures}
