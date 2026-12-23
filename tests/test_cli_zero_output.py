"""The command line hands back what it knows on stdout, as one JSON object, and exits 2 when the person can fix it.

Before: confirm that needed more answers, a confirm with no analysable number column, a wrong path and any other failure
left stdout empty (the sentence went to stderr only), so a tool that reads stdout saw nothing. The script only hands
questions back and names what is missing; it decides nothing. Fictional data only.
"""

import csv
import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

from aib import cli

MISSING_MEASURE = "缺少必填列：可分析的数字列（measure_columns）"


def write_table(path: Path, whole_numbers: bool = False) -> Path:
    d0 = dt.date(2026, 1, 1)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "region", "product", "amount"])
        n = 0
        for i in range(20):
            for rg in ("north", "south"):
                for p in ("tea", "cake"):
                    n += 1
                    w.writerow([(d0 + dt.timedelta(days=i)).isoformat(), rg, p, n if whole_numbers else round(10 + (n * 7.37) % 80, 2)])
    return path


def run(capsys, *argv):
    rc = cli.main([str(x) for x in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def as_json(out: str) -> dict:
    assert out.strip(), "stdout is empty"
    return json.loads(out)


def answers_file(tmp_path, name, body: dict) -> Path:
    p = tmp_path / name
    p.write_text(yaml.safe_dump(body), encoding="utf-8")
    return p


BASE = {"main_table": "sales", "date_column": "day", "dimensions": ["region", "product"],
        "single_point_share": 0.5, "reversal_column": "none"}


@pytest.fixture
def inited(tmp_path, capsys):
    table = write_table(tmp_path / "sales.csv")
    ws = tmp_path / "ws"
    rc, out, err = run(capsys, "init", table, "--workspace", ws, "--lang", "en")
    assert rc == 0
    return tmp_path, ws


# T1: confirm that needs the person's answers


def test_confirm_needing_answers_prints_the_questions_on_stdout_and_exits_2(inited, capsys):
    tmp_path, ws = inited
    a = answers_file(tmp_path, "a.yaml", {**BASE, "measure_columns": ["amount"], "north_star": "amount"})
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", a)
    assert rc == 2
    j = as_json(out)
    assert j["ok"] is False and j["needs_answers"] is True
    assert j["ids"] == ["measure_roles"]
    q = {x["id"]: x for x in j["questions"]}
    assert set(q) == {"measure_roles"} and q["measure_roles"]["options"]
    assert "measure_roles" in j["message"]
    assert "Something went wrong" not in out + err
    assert "measure_roles" in err  # the log line stays on stderr


def test_the_questions_on_stdout_are_the_ones_saved_in_the_draft(inited, capsys):
    tmp_path, ws = inited
    a = answers_file(tmp_path, "a.yaml", {**BASE, "measure_columns": ["amount"], "north_star": "amount"})
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", a)
    saved = {q["id"]: q for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]}
    assert rc == 2
    for q in as_json(out)["questions"]:
        assert q == saved[q["id"]]


def test_the_follow_up_can_be_answered_from_the_stdout_alone(inited, capsys):
    tmp_path, ws = inited
    first = answers_file(tmp_path, "a.yaml", {**BASE, "measure_columns": ["amount"], "north_star": "amount"})
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", first)
    assert rc == 2
    asked = as_json(out)["questions"][0]
    pick = {"measure_roles": {"amount": asked["options"][0]["value"]}}
    second = answers_file(tmp_path, "b.yaml", {**BASE, "measure_columns": ["amount"], "north_star": "amount", **pick})
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", second)
    assert rc == 0
    assert as_json(out)["metrics"] == ["amount"]


# T2: no analysable number column


def test_confirm_with_no_number_column_chosen_names_what_is_missing_and_writes_nothing(inited, capsys):
    tmp_path, ws = inited
    a = answers_file(tmp_path, "a.yaml", {**BASE, "measure_columns": []})
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", a)
    assert rc == 2
    j = as_json(out)
    assert j["ok"] is False and MISSING_MEASURE in j["message"]
    assert MISSING_MEASURE in err
    assert "KeyError" not in out + err
    written = {p.name for p in ws.iterdir()}
    assert written == {"draft.json"}, written


def test_confirm_on_a_table_with_no_amount_like_column_says_the_same(tmp_path, capsys):
    table = write_table(tmp_path / "sales.csv", whole_numbers=True)
    ws = tmp_path / "ws"
    assert run(capsys, "init", table, "--workspace", ws, "--lang", "en")[0] == 0
    draft = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    given = {**BASE, "order_id": "none", "template": "orders"}
    given = {k: v for k, v in given.items() if k in {q["id"] for q in draft["questions"]}}
    a = answers_file(tmp_path, "a.yaml", {"main_table": "sales", "date_column": "day", **given})
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", a)
    assert rc == 2
    assert MISSING_MEASURE in as_json(out)["message"]
    assert {p.name for p in ws.iterdir()} == {"draft.json"}


# T3: network


def test_network_on_a_path_that_does_not_exist_names_the_path(tmp_path, capsys):
    ghost = tmp_path / "nowhere"
    rc, out, err = run(capsys, "network", "--workspace", ghost)
    assert rc == 2
    j = as_json(out)
    assert j["ok"] is False and j["error"] == "not_a_workspace"
    assert j["message"].startswith("这个路径不是工作区：" + str(ghost))
    assert "knowledge.html" not in j["message"]
    assert "这个路径不是工作区" in err
    assert not ghost.exists()


def test_network_on_an_existing_folder_that_is_not_a_workspace_writes_no_page(tmp_path, capsys):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    rc, out, err = run(capsys, "network", "--workspace", folder)
    assert rc == 2
    j = as_json(out)
    assert j["ok"] is False and str(folder) in j["message"]
    assert sorted(p.name for p in folder.iterdir()) == ["notes.txt"]


def test_network_on_a_workspace_with_nothing_confirmed_says_so_and_still_exits_0(inited, capsys):
    tmp_path, ws = inited
    rc, out, err = run(capsys, "network", "--workspace", ws)
    assert rc == 0
    j = as_json(out)
    assert j["tree"]["nodes"] == 0 and j["world"]["nodes"] == 0
    assert "还没有确认过的内容" in j["note"]
    assert Path(j["page"]).exists()


def test_network_on_a_confirmed_workspace_has_no_empty_note(inited, capsys):
    tmp_path, ws = inited
    a = answers_file(tmp_path, "a.yaml", {**BASE, "measure_columns": ["amount"], "north_star": "amount",
                                          "measure_roles": {"amount": "amount"}})
    assert run(capsys, "confirm", "--workspace", ws, "--answers", a)[0] == 0
    rc, out, err = run(capsys, "network", "--workspace", ws)
    assert rc == 0
    j = as_json(out)
    assert j["tree"]["nodes"] > 0 and "note" not in j


# the generic error path: structured on stdout, the sentence kept on stderr, exit codes unchanged


def test_a_user_fixable_error_is_json_on_stdout_and_a_sentence_on_stderr(tmp_path, capsys):
    ok = answers_file(tmp_path, "answers.yaml", {"a": 1})
    rc, out, err = run(capsys, "confirm", "--workspace", tmp_path / "ws", "--answers", ok)
    assert rc == 2
    j = as_json(out)
    assert j["ok"] is False and "init" in j["message"]
    assert j["message"] == err.strip()


def test_an_unexpected_error_is_json_on_stdout_with_exit_1(tmp_path, capsys, monkeypatch):
    def boom(args):
        raise RuntimeError("internal detail")
    monkeypatch.setattr(cli, "cmd_check_workspace", boom)
    rc, out, err = run(capsys, "check", "workspace", "--workspace", tmp_path)
    assert rc == 1
    j = as_json(out)
    assert j["ok"] is False and j["error"] == "RuntimeError" and "internal detail" in j["message"]
    assert "--debug" in err and "Traceback" not in out + err


def test_a_calc_format_error_is_json_on_stdout_too(tmp_path, capsys):
    table = tmp_path / "t.csv"
    table.write_text("country,before,after\nA,1,2\n", encoding="utf-8")
    rc, out, err = run(capsys, "calc", "ratio", "--input", table)
    assert rc == 2
    j = as_json(out)
    assert j["ok"] is False and j["message"] == err.strip()
