"""Open knowledge archive and question-evidence checker (tool only).

Records live in `knowledge/records.jsonl` (append-only). Readable pages under
`knowledge/*.md` are regenerated from that file.

Under the AI-leads / scripts-only-calculate principle:
- `record()` registers what the caller gave verbatim with its source and status.
  It does NOT auto-confirm, default missing status, rewrite labels, or invent quotes.
- `check_questions()` checks that each proposed question carries evidence
  (in-workspace file/line refs or structured evidence fields such as sample_size,
  matched_rows, material) and reports any question lacking evidence. It does NOT
  decide whether to ask, what to ask, or rank, filter, or rewrite questions.
- Uniform fixed rule: question categories previously rejected by the user on the
  same table are closed and recorded as `suppressed by prior rejection`.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from copy import deepcopy
from pathlib import Path

import yaml

from . import landing_materials
from .workspace import LANDING_SOURCE_KINDS, SOURCE_KINDS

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
# Shared source-kind definition from workspace.py (recommended landing kinds are a subset).
RECOMMENDED_SOURCE_KINDS = frozenset(LANDING_SOURCE_KINDS)
STATUSES = frozenset({"confirmed", "inferred", "open", "rejected"})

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
    """True when the workspace carries landing.json (continuous-landing mode)."""
    return (Path(workspace) / "landing.json").is_file()


def _resolve_inside(workspace, rel) -> Path | None:
    """Return the resolved file path if it is a file inside the workspace root."""
    if rel is None or rel == "":
        return None
    try:
        root = Path(workspace).resolve()
        raw = Path(str(rel))
        target_path = raw if raw.is_absolute() else (Path(workspace) / raw)
        path = target_path.resolve()
        if not path.is_relative_to(root):
            return None
        if not path.is_file():
            return None
        return path
    except (RuntimeError, ValueError, OSError):
        return None


def parse_evidence_ref(ref: str) -> tuple[str, int | None, int | None]:
    """Split `path`, `path:12`, or `path:12-18` into (path, start, end)."""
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
    """Shared bounds check for evidence refs and material `where` spans."""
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
    materials = landing_materials.load_materials(workspace)
    row = landing_materials.find_material_row(materials, material_ref)
    if row is None:
        return None
    rel = row.get("path") or material_ref
    return _resolve_inside(workspace, rel)


def _validate_where(path: Path, where: str) -> None:
    """When `where` looks like a line / span (including negatives), require a valid range."""
    m = _WHERE_LINES.match(where.strip())
    if not m:
        return
    start = int(m.group("start"))
    end_s = m.group("end")
    end = int(end_s) if end_s is not None else start
    reason = _line_range_reason(path, start, end, label=f"material where {where!r}")
    if reason:
        raise KnowledgeRejected(reason)


def _check_source_paths(workspace, source) -> dict:
    """Validate workspace-bound paths for recommended kinds; store source verbatim.

    Never auto-confirms, never rewrites status, never invents a quote.
    """
    if not isinstance(source, dict):
        raise KnowledgeRejected("missing or invalid field 'source' (must be a mapping)")
    out = deepcopy(source)
    kind = out.get("kind")

    if kind == "material":
        ref = out.get("material")
        where = out.get("where")
        if not where or not isinstance(where, str) or not where.strip():
            raise KnowledgeRejected("missing field 'source.where' for material source")
        mat_path = _material_row_path(workspace, ref if isinstance(ref, str) else None)
        if mat_path is None:
            raise KnowledgeRejected(
                f"material not found, not listed, or path outside workspace: {ref!r}"
            )
        _validate_where(mat_path, where.strip())
        return out

    if kind == "data_inferred":
        probe = out.get("probe")
        if not probe or not isinstance(probe, str):
            raise KnowledgeRejected("missing field 'source.probe' for data_inferred source")
        if _resolve_inside(workspace, probe) is None:
            raise KnowledgeRejected(
                f"data_inferred probe missing or outside workspace: {probe!r}"
            )
        return out

    return out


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


def load_records(workspace) -> list[dict]:
    """Load every jsonl row. Source and status labels are returned verbatim."""
    return [dict(r) for r in _load_jsonl(_records_path(workspace)) if isinstance(r, dict)]


def active_records(workspace) -> list[dict]:
    """Records whose id is not named in another row's `supersedes`."""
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
    """Rewrite `knowledge/index.md` and per-topic pages from active records."""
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
        page = [f"# {topic}", ""]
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
    """Append one knowledge record verbatim and regenerate markdown pages."""
    if not isinstance(payload, dict):
        raise KnowledgeRejected("knowledge record must be a mapping")
    rid = payload.get("id")
    if not rid or not isinstance(rid, str):
        raise KnowledgeRejected("missing required field 'id'")
    topic = payload.get("topic")
    if topic not in TOPICS:
        raise KnowledgeRejected(f"missing or invalid field 'topic' (expected one of {', '.join(TOPICS)})")
    about = payload.get("about") or []
    if not isinstance(about, list) or any(not isinstance(a, str) for a in about):
        raise KnowledgeRejected("field 'about' must be a list of strings")
    evidence = payload.get("evidence") or []
    if not isinstance(evidence, list):
        raise KnowledgeRejected("field 'evidence' must be a list")
    for ref in evidence:
        reason = check_evidence_ref(workspace, ref) if isinstance(ref, str) else "evidence item must be a string"
        if reason:
            raise KnowledgeRejected(reason)

    # Keep status and source verbatim — never auto-confirm or default missing status.
    status = payload.get("status")
    source = _check_source_paths(workspace, payload.get("source"))

    supersedes = payload.get("supersedes")
    if supersedes is not None and not isinstance(supersedes, str):
        raise KnowledgeRejected("field 'supersedes' must be a string id or null")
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
    for extra in ("category", "table", "action"):
        if extra in payload and payload[extra] is not None:
            row[extra] = payload[extra]
    root = _knowledge_dir(workspace)
    root.mkdir(parents=True, exist_ok=True)
    path = _records_path(workspace)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    render_markdown(workspace)
    return row


def record_rejection(
    workspace,
    category: str,
    *,
    table: str | None = None,
    quote: str | None = None,
    reason: str | None = None,
    record_id: str | None = None,
    today: str | None = None,
) -> dict:
    """Record a user rejection of a question category on a table (or workspace-wide).

    Stored in `knowledge/records.jsonl` with status='rejected'. Never invents a quote.
    """
    if not category or not isinstance(category, str):
        raise KnowledgeRejected("missing required field 'category'")
    cat = category.strip()
    existing_ids = {r.get("id") for r in load_records(workspace)}
    base_id = record_id or (f"reject_{table}_{cat}" if table else f"reject_{cat}")
    rid = base_id
    n = 2
    while rid in existing_ids:
        rid = f"{base_id}_{n}"
        n += 1
    src: dict = {"kind": "user_confirmed"}
    if isinstance(quote, str) and quote.strip():
        src["quote"] = quote.strip()
    about = [f"{table}.{cat}"] if table else [cat]
    content = reason or (f"rejected question category '{cat}' on table '{table}'" if table else f"rejected question category '{cat}'")
    return record(
        workspace,
        {
            "id": rid,
            "topic": "conventions",
            "about": about,
            "category": cat,
            "table": table,
            "action": "reject",
            "content": content,
            "source": src,
            "evidence": [],
            "status": "rejected",
        },
        today=today,
    )


def rejected_categories(workspace, table: str | None = None) -> dict[str, list[str]]:
    """Return {category: [record_ids...]} for question categories rejected by the user.

    Reads from:
    1. Active rows in `knowledge/records.jsonl` where status == 'rejected' or action == 'reject'.
    2. `landing.json` field `rejected_categories` (if present).
    Table-scoped rejections (`table` field or `<table>.<category>` in `about`) apply to that table;
    unscoped rejections apply to every table in the workspace.
    """
    out: dict[str, list[str]] = {}
    for row in active_records(workspace):
        src = row.get("source") if isinstance(row.get("source"), dict) else {}
        is_rej = (
            row.get("status") == "rejected"
            or row.get("action") == "reject"
            or src.get("action") == "reject"
        )
        if not is_rej:
            continue
        rid = str(row.get("id") or "rejection")
        row_table = row.get("table")
        cat = row.get("category")
        if cat:
            if row_table is None or table is None or row_table == table:
                out.setdefault(str(cat), []).append(rid)
        for ab in row.get("about") or []:
            s = str(ab)
            if "." in s:
                t_part, c_part = s.split(".", 1)
                if table is None or t_part == table:
                    out.setdefault(c_part, []).append(rid)
            else:
                if row_table is None or table is None or row_table == table:
                    out.setdefault(s, []).append(rid)
    lp = Path(workspace) / "landing.json"
    if lp.is_file():
        try:
            meta = json.loads(lp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        raw_rej = meta.get("rejected_categories") if isinstance(meta, dict) else None
        if isinstance(raw_rej, list):
            for item in raw_rej:
                if isinstance(item, str) and item.strip():
                    out.setdefault(item.strip(), []).append("landing.json")
                elif isinstance(item, dict) and item.get("category"):
                    if item.get("table") in (None, table):
                        out.setdefault(str(item["category"]), []).append("landing.json")
    # Deduplicate record ids preserving order.
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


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
    """Active ids that carry status='confirmed' and a user_confirmed quote."""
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


def _check_structured_evidence(workspace, ev: dict) -> list[str]:
    """Check a structured evidence dict (sample_size, matched_rows, material, etc.)."""
    reasons: list[str] = []
    if not ev:
        return ["evidence dict is empty"]
    meaningful = {k: v for k, v in ev.items() if v not in (None, "", [], {})}
    if not meaningful:
        return ["evidence dict has no non-empty fields"]
    for key in ("material", "path", "file"):
        ref = ev.get(key)
        if isinstance(ref, str) and ref.strip():
            r = check_evidence_ref(workspace, ref)
            if r:
                reasons.append(r)
    return reasons


def check_questions(
    workspace,
    questions: list | None = None,
    *,
    path: str | Path | None = None,
) -> dict:
    """Check that each question carries evidence, and flag prior-rejected categories.

    Tool only: does NOT decide whether to ask, what to ask, or rank, filter, or
    rewrite questions. Returns which questions lack evidence, which hit a prior
    rejection rule, and (informational only) any references to confirmed records.
    """
    items = _load_questions(workspace, questions, path)
    failures: list[dict] = []
    missing_evidence: list[str] = []
    suppressed: list[dict] = []
    already_confirmed: list[dict] = []
    confirmed = _confirmed_active_ids(workspace)

    for i, q in enumerate(items):
        if not isinstance(q, dict):
            failures.append({"index": i, "reason": "question must be a mapping"})
            continue
        qid = q.get("id")
        if not qid:
            failures.append({"index": i, "id": qid, "reason": "missing required field 'id'"})
            continue
        if not (q.get("question") or q.get("ask")):
            failures.append({"id": qid, "reason": "missing required field 'question'"})
            continue

        evidence = q.get("evidence")
        ev_missing = False
        if isinstance(evidence, dict):
            reasons = _check_structured_evidence(workspace, evidence)
            if reasons:
                ev_missing = True
                for r in reasons:
                    failures.append({"id": qid, "reason": r, "evidence": evidence})
        elif isinstance(evidence, list):
            if not evidence:
                ev_missing = True
                failures.append({"id": qid, "reason": "evidence is empty or missing"})
            else:
                for ref in evidence:
                    if isinstance(ref, str):
                        r = check_evidence_ref(workspace, ref)
                        if r:
                            ev_missing = True
                            failures.append({"id": qid, "reason": r, "evidence": ref})
                    elif isinstance(ref, dict):
                        reasons = _check_structured_evidence(workspace, ref)
                        if reasons:
                            ev_missing = True
                            for r in reasons:
                                failures.append({"id": qid, "reason": r, "evidence": ref})
                    else:
                        ev_missing = True
                        failures.append({"id": qid, "reason": f"evidence item must be a string or mapping: {ref!r}"})
        else:
            ev_missing = True
            failures.append({"id": qid, "reason": "evidence is empty or missing"})

        if ev_missing and qid not in missing_evidence:
            missing_evidence.append(qid)

        # Uniform fixed rule: question categories previously rejected on this table are suppressed.
        q_table = q.get("table") or (evidence.get("table") if isinstance(evidence, dict) else None)
        rej_map = rejected_categories(workspace, table=q_table)
        q_cat = q.get("category") or qid
        matched_cat = q_cat if q_cat in rej_map else (qid if qid in rej_map else None)
        if matched_cat is not None:
            entry = {
                "id": qid,
                "category": matched_cat,
                "table": q_table,
                "reason": "suppressed by prior rejection",
                "rejection_ids": rej_map[matched_cat],
            }
            suppressed.append(entry)
            failures.append(entry)

        # Informational only (no blocking): report overlap with already-confirmed records.
        about = q.get("about_knowledge_ids") or []
        if isinstance(about, list):
            hits = [kid for kid in about if kid in confirmed]
            if hits:
                already_confirmed.append({"id": qid, "confirmed_ids": hits})

    return {
        "ok": not failures,
        "missing_evidence": missing_evidence,
        "suppressed": suppressed,
        "already_confirmed": already_confirmed,
        "failures": failures,
    }
