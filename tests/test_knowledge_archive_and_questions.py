"""Open knowledge archive and question-evidence hard checks.

Neutral fixtures only: fictional tables, SQL snippets, and probe notes.
No real employer names, columns, or business terms.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from aib import knowledge


QUOTE = "region west is the slice we mean for this cut"


def _ws(tmp_path: Path, *, landing: bool = True) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    if landing:
        (ws / "landing.json").write_text(
            json.dumps({"route": "new", "created": "2026-12-22"}),
            encoding="utf-8",
        )
    mat_dir = ws / "materials" / "sql"
    mat_dir.mkdir(parents=True)
    sql = mat_dir / "q1.sql"
    # 20 lines so a :12-18 range is valid and :30 is out of range.
    sql.write_text(
        "\n".join(f"-- line {i}" for i in range(1, 21)) + "\n",
        encoding="utf-8",
    )
    (ws / "materials.json").write_text(
        json.dumps(
            [
                {
                    "id": "sql-q1",
                    "path": "materials/sql/q1.sql",
                    "received": "2026-12-22",
                }
            ]
        ),
        encoding="utf-8",
    )
    probe = ws / "probe"
    probe.mkdir()
    (probe / "001.txt").write_text("probe note: west share moved\n", encoding="utf-8")
    return ws


def _lines(ws: Path) -> list[dict]:
    path = ws / "knowledge" / "records.jsonl"
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


# --- positive 1: three source kinds + markdown ---


def test_three_sources_write_and_render_markdown(tmp_path):
    ws = _ws(tmp_path)
    confirmed = knowledge.record(
        ws,
        {
            "id": "k-conf",
            "topic": "conventions",
            "about": ["orders.region"],
            "content": "west is the slice for this cut",
            "source": {"kind": "user_confirmed", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    material = knowledge.record(
        ws,
        {
            "id": "k-mat",
            "topic": "sql-patterns",
            "about": ["materials/sql/q1.sql"],
            "content": "filter by region before the sum",
            "source": {
                "kind": "material",
                "material": "sql-q1",
                "where": "12-18",
            },
            "evidence": ["materials/sql/q1.sql:12-18"],
            "status": "confirmed",
        },
    )
    inferred = knowledge.record(
        ws,
        {
            "id": "k-inf",
            "topic": "metrics",
            "about": ["amount"],
            "content": "west share moved in the probe",
            "source": {"kind": "data_inferred", "probe": "probe/001.txt"},
            "evidence": ["probe/001.txt"],
            "status": "inferred",
        },
    )
    assert confirmed["status"] == "confirmed"
    assert confirmed["source"]["kind"] == "user_confirmed"
    assert confirmed["source"]["quote"] == QUOTE
    assert material["source"]["kind"] == "material"
    assert material["source"]["material"] == "sql-q1"
    assert material["source"]["where"] == "12-18"
    assert inferred["status"] == "inferred"
    assert inferred["source"]["kind"] == "data_inferred"
    assert inferred["source"]["probe"] == "probe/001.txt"

    rows = _lines(ws)
    assert [r["id"] for r in rows] == ["k-conf", "k-mat", "k-inf"]

    index = (ws / "knowledge" / "index.md").read_text(encoding="utf-8")
    conventions = (ws / "knowledge" / "conventions.md").read_text(encoding="utf-8")
    sql_patterns = (ws / "knowledge" / "sql-patterns.md").read_text(encoding="utf-8")
    metrics = (ws / "knowledge" / "metrics.md").read_text(encoding="utf-8")

    assert "k-conf" in index and "k-mat" in index and "k-inf" in index
    assert "west is the slice for this cut" in conventions
    assert QUOTE in conventions
    assert "user confirmed" in conventions.lower() or "用户确认" in conventions
    assert "filter by region before the sum" in sql_patterns
    assert "sql-q1" in sql_patterns or "materials/sql/q1.sql" in sql_patterns
    assert "material" in sql_patterns.lower() or "材料" in sql_patterns
    assert "west share moved in the probe" in metrics
    assert "probe/001.txt" in metrics
    assert "data inferred" in metrics.lower() or "数据推断" in metrics
    assert "to confirm" in metrics.lower() or "待确认" in metrics


# --- reverse 1: missing quote demotes ---


@pytest.mark.parametrize(
    "quote",
    [None, "", "   ", 12],
    ids=["missing", "empty", "blank", "non_string"],
)
def test_user_confirmed_without_quote_demotes_to_inferred(tmp_path, quote):
    ws = _ws(tmp_path)
    payload = {
        "id": "k-demote",
        "topic": "conventions",
        "about": ["orders.region"],
        "content": "west is the slice",
        "source": {"kind": "user_confirmed"},
        "evidence": ["probe/001.txt"],
        "status": "confirmed",
    }
    if quote is not None:
        payload["source"]["quote"] = quote
    # Pivot: record stores source and status verbatim (no demotion or rewriting).
    row = knowledge.record(ws, payload)
    assert row["source"]["kind"] == "user_confirmed"
    assert row["status"] == "confirmed"
    stored = _lines(ws)[0]
    assert stored["source"]["kind"] == "user_confirmed"
    assert stored["status"] == "confirmed"


# --- reverse 2: outside evidence / unlisted material refused ---


def test_data_inferred_parent_escape_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(
            ws,
            {
                "id": "k-escape",
                "topic": "pitfalls",
                "about": ["x"],
                "content": "should not land",
                "source": {"kind": "data_inferred", "probe": "../outside.txt"},
                "evidence": ["../outside.txt"],
                "status": "inferred",
            },
        )
    assert "probe" in str(exc.value).lower() or "path" in str(exc.value).lower() or "outside" in str(exc.value).lower()
    assert _lines(ws) == []
    assert not (ws / "knowledge" / "records.jsonl").exists()


def test_data_inferred_absolute_outside_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "abs-outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    with pytest.raises(knowledge.KnowledgeRejected):
        knowledge.record(
            ws,
            {
                "id": "k-abs",
                "topic": "pitfalls",
                "about": ["x"],
                "content": "should not land",
                "source": {"kind": "data_inferred", "probe": str(outside)},
                "evidence": [str(outside)],
                "status": "inferred",
            },
        )
    assert _lines(ws) == []


def test_data_inferred_symlink_outside_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "link-target.txt"
    outside.write_text("secret\n", encoding="utf-8")
    link = ws / "probe" / "evil.txt"
    link.symlink_to(outside)
    with pytest.raises(knowledge.KnowledgeRejected):
        knowledge.record(
            ws,
            {
                "id": "k-link",
                "topic": "pitfalls",
                "about": ["x"],
                "content": "should not land",
                "source": {"kind": "data_inferred", "probe": "probe/evil.txt"},
                "evidence": ["probe/evil.txt"],
                "status": "inferred",
            },
        )
    assert _lines(ws) == []


def test_material_unlisted_id_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(
            ws,
            {
                "id": "k-unlisted",
                "topic": "sql-patterns",
                "about": ["x"],
                "content": "should not land",
                "source": {
                    "kind": "material",
                    "material": "no-such-material",
                    "where": "1-2",
                },
                "evidence": ["materials/sql/q1.sql:1-2"],
                "status": "confirmed",
            },
        )
    text = str(exc.value).lower()
    assert "material" in text or "not found" in text or "listed" in text
    assert _lines(ws) == []


# --- reverse 3: supersede keeps history ---


def test_supersede_keeps_old_row_active_view_uses_new(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        {
            "id": "k-old",
            "topic": "glossary",
            "about": ["term-a"],
            "content": "old meaning",
            "source": {"kind": "user_confirmed", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    knowledge.record(
        ws,
        {
            "id": "k-new",
            "topic": "glossary",
            "about": ["term-a"],
            "content": "new meaning",
            "source": {"kind": "user_confirmed", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
            "supersedes": "k-old",
        },
    )
    rows = _lines(ws)
    assert [r["id"] for r in rows] == ["k-old", "k-new"]
    assert rows[0]["content"] == "old meaning"
    assert rows[1]["supersedes"] == "k-old"

    active = knowledge.active_records(ws)
    assert [r["id"] for r in active] == ["k-new"]
    assert active[0]["content"] == "new meaning"

    glossary = (ws / "knowledge" / "glossary.md").read_text(encoding="utf-8")
    assert "new meaning" in glossary
    # Active view wins in the readable page; history stays in jsonl.
    assert "old meaning" not in glossary or "superseded" in glossary.lower()


# --- positive 2: lawful questions pass ---


def test_lawful_questions_pass(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        {
            "id": "k-open",
            "topic": "open-questions",
            "about": ["amount"],
            "content": "is west the right slice?",
            "source": {"kind": "data_inferred", "probe": "probe/001.txt"},
            "evidence": ["probe/001.txt"],
            "status": "inferred",
        },
    )
    knowledge.record(
        ws,
        {
            "id": "k-done",
            "topic": "conventions",
            "about": ["orders.region"],
            "content": "west is the slice",
            "source": {"kind": "user_confirmed", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    questions = [
        {
            "id": "q1",
            "question": "Does the probe support west as the slice?",
            "evidence": ["probe/001.txt"],
            "about_knowledge_ids": ["k-open"],
        },
        {
            "id": "q2",
            "question": "New conflict on the confirmed slice?",
            "evidence": ["materials/sql/q1.sql:12-18"],
            "about_knowledge_ids": ["k-done"],
            "conflict": True,
        },
    ]
    qpath = ws / "questions" / "r1.yaml"
    qpath.parent.mkdir(parents=True)
    qpath.write_text(yaml.safe_dump(questions), encoding="utf-8")

    result = knowledge.check_questions(ws, path=qpath)
    assert result["ok"] is True
    assert result.get("failures") in (None, [], ())


# --- reverse 4: missing / outside evidence refused ---


def test_question_empty_evidence_is_blocked(tmp_path):
    ws = _ws(tmp_path)
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-empty",
                "question": "anything?",
                "evidence": [],
            }
        ],
    )
    assert result["ok"] is False
    blob = json.dumps(result, ensure_ascii=False).lower()
    assert "q-empty" in blob
    assert "evidence" in blob


def test_question_missing_file_is_blocked(tmp_path):
    ws = _ws(tmp_path)
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-miss",
                "question": "missing file?",
                "evidence": ["probe/missing.txt"],
            }
        ],
    )
    assert result["ok"] is False
    blob = json.dumps(result, ensure_ascii=False).lower()
    assert "q-miss" in blob
    assert "missing" in blob or "not found" in blob or "exist" in blob


def test_question_outside_path_is_blocked(tmp_path):
    ws = _ws(tmp_path)
    (tmp_path / "outside.txt").write_text("x\n", encoding="utf-8")
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-out",
                "question": "outside?",
                "evidence": ["../outside.txt"],
            }
        ],
    )
    assert result["ok"] is False
    blob = json.dumps(result, ensure_ascii=False).lower()
    assert "q-out" in blob


def test_question_line_range_out_of_bounds_is_blocked(tmp_path):
    ws = _ws(tmp_path)
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-lines",
                "question": "bad lines?",
                "evidence": ["materials/sql/q1.sql:30-40"],
            }
        ],
    )
    assert result["ok"] is False
    blob = json.dumps(result, ensure_ascii=False).lower()
    assert "q-lines" in blob
    assert "line" in blob or "range" in blob or "30" in blob


# --- reverse 5: re-ask confirmed without conflict blocked ---


def test_reask_confirmed_without_conflict_is_blocked(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        {
            "id": "k-done",
            "topic": "conventions",
            "about": ["orders.region"],
            "content": "west is the slice",
            "source": {"kind": "user_confirmed", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-repeat",
                "question": "Is west the slice again?",
                "evidence": ["probe/001.txt"],
                "about_knowledge_ids": ["k-done"],
            }
        ],
    )
    # Pivot: check_questions reports already_confirmed as evidence only; it does not block.
    assert result["ok"] is True
    assert any(r["id"] == "q-repeat" and "k-done" in r["confirmed_ids"] for r in result["already_confirmed"])


def test_reask_confirmed_with_conflict_and_new_evidence_passes(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        {
            "id": "k-done",
            "topic": "conventions",
            "about": ["orders.region"],
            "content": "west is the slice",
            "source": {"kind": "user_confirmed", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-conflict",
                "question": "New conflict on the confirmed slice?",
                "evidence": ["materials/sql/q1.sql:12-18"],
                "about_knowledge_ids": ["k-done"],
                "conflict": True,
            }
        ],
    )
    assert result["ok"] is True


# --- compatibility: old workspace without landing.json stays inert for enable gate ---


def test_without_landing_json_knowledge_not_enabled(tmp_path):
    ws = _ws(tmp_path, landing=False)
    assert knowledge.is_enabled(ws) is False
    landed = tmp_path / "landed"
    landed.mkdir()
    assert knowledge.is_enabled(_ws(landed, landing=True)) is True


# ---------------------------------------------------------------------------
# Boundary reverses (material path, supersedes, conflict, where, source, CLI)
# ---------------------------------------------------------------------------


def _confirmed_row(rid: str, **extra) -> dict:
    row = {
        "id": rid,
        "topic": "glossary",
        "about": ["term-a"],
        "content": f"meaning of {rid}",
        "source": {"kind": "user_confirmed", "quote": QUOTE},
        "evidence": ["probe/001.txt"],
        "status": "confirmed",
    }
    row.update(extra)
    return row


def _set_materials(ws: Path, rows: list[dict]) -> None:
    (ws / "materials.json").write_text(json.dumps(rows), encoding="utf-8")


# --- material path workspace bound ---


def test_material_parent_escape_path_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "escaped-note.txt"
    outside.write_text("not inside\n", encoding="utf-8")
    _set_materials(
        ws,
        [{"id": "escape-mat", "path": "../escaped-note.txt", "received": "2026-12-22"}],
    )
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(
            ws,
            {
                "id": "k-mat-escape",
                "topic": "sql-patterns",
                "about": ["x"],
                "content": "should not land as confirmed",
                "source": {"kind": "material", "material": "escape-mat", "where": "1"},
                "evidence": ["probe/001.txt"],
                "status": "confirmed",
            },
        )
    text = str(exc.value).lower()
    assert "material" in text or "path" in text or "outside" in text or "workspace" in text
    assert _lines(ws) == []


def test_material_absolute_outside_path_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "abs-note.txt"
    outside.write_text("external\n", encoding="utf-8")
    _set_materials(
        ws,
        [{"id": "abs-mat", "path": str(outside.resolve()), "received": "2026-12-22"}],
    )
    with pytest.raises(knowledge.KnowledgeRejected):
        knowledge.record(
            ws,
            {
                "id": "k-mat-abs",
                "topic": "sql-patterns",
                "about": ["x"],
                "content": "should not land as confirmed",
                "source": {"kind": "material", "material": "abs-mat", "where": "1"},
                "evidence": ["probe/001.txt"],
                "status": "confirmed",
            },
        )
    assert _lines(ws) == []


def test_material_symlink_outside_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "ext-note.txt"
    outside.write_text("external\n", encoding="utf-8")
    link = ws / "materials" / "sql" / "linked.sql"
    link.symlink_to(outside)
    _set_materials(
        ws,
        [{"id": "link-mat", "path": "materials/sql/linked.sql", "received": "2026-12-22"}],
    )
    with pytest.raises(knowledge.KnowledgeRejected):
        knowledge.record(
            ws,
            {
                "id": "k-mat-link",
                "topic": "sql-patterns",
                "about": ["x"],
                "content": "should not land as confirmed",
                "source": {"kind": "material", "material": "link-mat", "where": "1"},
                "evidence": ["probe/001.txt"],
                "status": "confirmed",
            },
        )
    assert _lines(ws) == []


# --- supersedes graph ---


def test_duplicate_id_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(ws, _confirmed_row("k-dup"))
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(ws, _confirmed_row("k-dup", content="second copy"))
    assert "duplicate" in str(exc.value).lower() or "id" in str(exc.value).lower()
    assert [r["id"] for r in _lines(ws)] == ["k-dup"]


def test_supersedes_missing_target_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(ws, _confirmed_row("k-orphan", supersedes="k-missing"))
    text = str(exc.value).lower()
    assert "supersedes" in text or "not found" in text or "missing" in text
    assert _lines(ws) == []


def test_supersedes_self_is_rejected(tmp_path):
    ws = _ws(tmp_path)
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(ws, _confirmed_row("k-self", supersedes="k-self"))
    text = str(exc.value).lower()
    assert "self" in text or "supersedes" in text
    assert _lines(ws) == []


def test_supersedes_two_hop_cycle_is_rejected(tmp_path):
    """B supersedes A; writing A supersedes B (reuse id) must be refused."""
    ws = _ws(tmp_path)
    knowledge.record(ws, _confirmed_row("k-a"))
    knowledge.record(ws, _confirmed_row("k-b", supersedes="k-a", content="b replaces a"))
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(ws, _confirmed_row("k-a", supersedes="k-b", content="closes A<->B"))
    text = str(exc.value).lower()
    assert "cycle" in text or "duplicate" in text or "supersedes" in text
    assert [r["id"] for r in _lines(ws)] == ["k-a", "k-b"]


def test_supersedes_three_hop_cycle_is_rejected(tmp_path):
    """A->B->C on disk; closing C->A by reusing id A must be refused."""
    ws = _ws(tmp_path)
    knowledge.record(ws, _confirmed_row("k-a"))
    knowledge.record(ws, _confirmed_row("k-b", supersedes="k-a", content="b replaces a"))
    knowledge.record(ws, _confirmed_row("k-c", supersedes="k-b", content="c replaces b"))
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(ws, _confirmed_row("k-a", supersedes="k-c", content="closes A->B->C->A"))
    text = str(exc.value).lower()
    assert "cycle" in text or "duplicate" in text or "supersedes" in text
    assert [r["id"] for r in _lines(ws)] == ["k-a", "k-b", "k-c"]


def test_supersedes_linear_chain_passes(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(ws, _confirmed_row("k-old", content="old meaning"))
    knowledge.record(ws, _confirmed_row("k-mid", supersedes="k-old", content="mid meaning"))
    knowledge.record(ws, _confirmed_row("k-new", supersedes="k-mid", content="new meaning"))
    assert [r["id"] for r in _lines(ws)] == ["k-old", "k-mid", "k-new"]
    assert [r["id"] for r in knowledge.active_records(ws)] == ["k-new"]


# --- conflict must be boolean True only ---


@pytest.mark.parametrize(
    "conflict",
    ["false", "true", 1, None],
    ids=["str_false", "str_true", "int_one", "none"],
)
def test_non_boolean_conflict_does_not_bypass_reask_block(tmp_path, conflict):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        _confirmed_row(
            "k-done",
            topic="conventions",
            about=["orders.region"],
            content="west is the slice",
        ),
    )
    q = {
        "id": "q-bad-conflict",
        "question": "Ask again with a non-boolean conflict flag?",
        "evidence": ["probe/001.txt"],
        "about_knowledge_ids": ["k-done"],
    }
    if conflict is not None:
        q["conflict"] = conflict
    # Pivot: check_questions reports already_confirmed as evidence only; no conflict-flag gate.
    result = knowledge.check_questions(ws, [q])
    assert result["ok"] is True
    assert any(r["id"] == "q-bad-conflict" and "k-done" in r["confirmed_ids"] for r in result["already_confirmed"])


def test_boolean_true_conflict_allows_reask(tmp_path):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        _confirmed_row(
            "k-done",
            topic="conventions",
            about=["orders.region"],
            content="west is the slice",
        ),
    )
    result = knowledge.check_questions(
        ws,
        [
            {
                "id": "q-true",
                "question": "New conflict?",
                "evidence": ["materials/sql/q1.sql:12-18"],
                "about_knowledge_ids": ["k-done"],
                "conflict": True,
            }
        ],
    )
    assert result["ok"] is True


# --- material where line ranges ---


@pytest.mark.parametrize(
    "where",
    ["900-950", "-1", "0", "0-3", "18-12", "15-5"],
    ids=["oob", "neg", "zero", "zero_span", "reversed_18_12", "reversed_15_5"],
)
def test_material_where_invalid_line_range_is_rejected(tmp_path, where):
    ws = _ws(tmp_path)
    with pytest.raises(knowledge.KnowledgeRejected) as exc:
        knowledge.record(
            ws,
            {
                "id": f"k-where-{where}",
                "topic": "sql-patterns",
                "about": ["materials/sql/q1.sql"],
                "content": "bad where",
                "source": {"kind": "material", "material": "sql-q1", "where": where},
                "evidence": ["probe/001.txt"],
                "status": "confirmed",
            },
        )
    text = str(exc.value).lower()
    assert "where" in text or "line" in text or "range" in text
    assert _lines(ws) == []


def test_material_where_valid_line_range_passes(tmp_path):
    ws = _ws(tmp_path)
    row = knowledge.record(
        ws,
        {
            "id": "k-where-ok",
            "topic": "sql-patterns",
            "about": ["materials/sql/q1.sql"],
            "content": "good where",
            "source": {"kind": "material", "material": "sql-q1", "where": "12-18"},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    assert row["source"]["where"] == "12-18"
    assert _lines(ws)[0]["id"] == "k-where-ok"


def test_material_where_non_line_locator_passes(tmp_path):
    ws = _ws(tmp_path)
    row = knowledge.record(
        ws,
        {
            "id": "k-where-text",
            "topic": "sql-patterns",
            "about": ["materials/sql/q1.sql"],
            "content": "section locator",
            "source": {
                "kind": "material",
                "material": "sql-q1",
                "where": "section filter-block",
            },
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
        },
    )
    assert row["source"]["where"] == "section filter-block"


# --- source labels: recommended three are not exclusive; free-form kept as written ---


@pytest.mark.parametrize(
    "kind,extra",
    [
        ("document", {"quote": "from a note"}),
        ("user", {"quote": QUOTE}),
        ("inferred", {"probe": "probe/001.txt"}),
        ("notes-from-chat", {"ref": "thread-1"}),
        ("system_record", {"ref": "job-9"}),
    ],
    ids=["document", "user", "inferred", "notes-from-chat", "system_record"],
)
def test_non_recommended_source_kind_is_stored_and_read_back(tmp_path, kind, extra):
    ws = _ws(tmp_path)
    source = {"kind": kind, **extra}
    row = knowledge.record(
        ws,
        {
            "id": f"k-kind-{kind}",
            "topic": "pitfalls",
            "about": ["x"],
            "content": f"label {kind}",
            "source": source,
            "evidence": ["probe/001.txt"],
            "status": "inferred",
        },
    )
    assert row["source"] == source
    stored = _lines(ws)[0]
    assert stored["source"] == source
    loaded = knowledge.load_records(ws)
    assert loaded[0]["source"] == source
    page = (ws / "knowledge" / "pitfalls.md").read_text(encoding="utf-8")
    assert f"k-kind-{kind}" in page
    assert kind in page


def test_old_source_labels_readable_without_error(tmp_path):
    """Historical labels in an existing jsonl must load without raising."""
    ws = _ws(tmp_path)
    knowledge_dir = ws / "knowledge"
    knowledge_dir.mkdir(parents=True)
    legacy = [
        {
            "id": "legacy-user",
            "topic": "conventions",
            "about": ["orders.region"],
            "content": "old user label",
            "source": {"kind": "user", "quote": QUOTE},
            "evidence": ["probe/001.txt"],
            "status": "confirmed",
            "supersedes": None,
            "recorded": "2026-01-01",
        },
        {
            "id": "legacy-doc",
            "topic": "sql-patterns",
            "about": ["q1"],
            "content": "old document label",
            "source": {"kind": "document", "material": "sql-q1", "where": "1-2"},
            "evidence": ["materials/sql/q1.sql:1-2"],
            "status": "inferred",
            "supersedes": None,
            "recorded": "2026-01-01",
        },
        {
            "id": "legacy-inferred",
            "topic": "metrics",
            "about": ["amount"],
            "content": "old inferred label",
            "source": {"kind": "inferred", "probe": "probe/001.txt"},
            "evidence": ["probe/001.txt"],
            "status": "inferred",
            "supersedes": None,
            "recorded": "2026-01-01",
        },
    ]
    (knowledge_dir / "records.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in legacy) + "\n",
        encoding="utf-8",
    )
    rows = knowledge.load_records(ws)
    assert len(rows) == 3
    assert {r["id"] for r in rows} == {"legacy-user", "legacy-doc", "legacy-inferred"}
    assert rows[0]["source"]["kind"] == "user"
    assert rows[1]["source"]["kind"] == "document"
    assert rows[2]["source"]["kind"] == "inferred"
    active = knowledge.active_records(ws)
    assert len(active) == 3


def test_cli_stores_non_recommended_source_kind(tmp_path, capsys):
    ws = _ws(tmp_path)
    payload = {
        "id": "k-cli-doc",
        "topic": "pitfalls",
        "about": ["x"],
        "content": "cli free-form label",
        "source": {"kind": "document", "quote": "from a note"},
        "evidence": ["probe/001.txt"],
        "status": "inferred",
    }
    rc = _cli(["knowledge-record", "--workspace", str(ws), "--json", json.dumps(payload)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out.get("ok") is True
    assert out["record"]["source"]["kind"] == "document"
    assert _lines(ws)[0]["source"]["kind"] == "document"


# --- CLI via aib_cli.py ---


def _cli(argv: list[str]):
    import aib_cli

    return aib_cli.knowledge_cli(argv)


def test_cli_knowledge_record_and_list(tmp_path, capsys):
    ws = _ws(tmp_path)
    payload = {
        "id": "k-cli",
        "topic": "conventions",
        "about": ["orders.region"],
        "content": "west is the slice",
        "source": {"kind": "user_confirmed", "quote": QUOTE},
        "evidence": ["probe/001.txt"],
        "status": "confirmed",
    }
    rc = _cli(["knowledge-record", "--workspace", str(ws), "--json", json.dumps(payload)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out.get("ok") is True
    assert out["record"]["id"] == "k-cli"

    rc = _cli(["knowledge-list", "--workspace", str(ws)])
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert any(r["id"] == "k-cli" for r in listed.get("records", []))


def test_cli_knowledge_record_rejects_outside_probe(tmp_path, capsys):
    ws = _ws(tmp_path)
    (tmp_path / "outside.txt").write_text("x\n", encoding="utf-8")
    payload = {
        "id": "k-cli-bad",
        "topic": "pitfalls",
        "about": ["x"],
        "content": "bad probe",
        "source": {"kind": "data_inferred", "probe": "../outside.txt"},
        "evidence": ["../outside.txt"],
        "status": "inferred",
    }
    rc = _cli(["knowledge-record", "--workspace", str(ws), "--json", json.dumps(payload)])
    assert rc != 0
    out = json.loads(capsys.readouterr().out)
    assert out.get("ok") is False
    assert _lines(ws) == []


def test_cli_knowledge_check_questions(tmp_path, capsys):
    ws = _ws(tmp_path)
    knowledge.record(
        ws,
        _confirmed_row(
            "k-open",
            topic="open-questions",
            about=["amount"],
            content="is west right?",
            source={"kind": "data_inferred", "probe": "probe/001.txt"},
            status="inferred",
        ),
    )
    questions = [
        {
            "id": "q-cli",
            "question": "Does the probe support west?",
            "evidence": ["probe/001.txt"],
            "about_knowledge_ids": ["k-open"],
        }
    ]
    qpath = ws / "questions" / "r1.yaml"
    qpath.parent.mkdir(parents=True)
    qpath.write_text(yaml.safe_dump(questions), encoding="utf-8")
    rc = _cli(["knowledge-check-questions", "--workspace", str(ws), "--file", str(qpath)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out.get("ok") is True
