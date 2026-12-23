"""The command line hands back what it knows on stdout, as one JSON object, so a tool that reads stdout is never left with nothing.

Before: a confirm that still needed answers (exit 3 by design), a wrong path to `network`, and every failure left stdout empty;
the sentence went to stderr only. Now: questions come back on stdout ({ok: false, needs_answers: true, questions: [...]},
exit NEEDS_ANSWERS_EXIT), `network` says when the path is not a workspace, and every error is also one JSON line on stdout
({ok: false, error, message}) while stderr keeps the log line. The script only hands the questions back and names what
went wrong; it decides nothing. Fictional data only.
"""

import csv
import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import cli

NEEDS_ANSWERS_EXIT = getattr(cli, "NEEDS_ANSWERS_EXIT", None)


def run(capsys, *argv):
    rc = cli.main([str(x) for x in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def as_json(out: str) -> dict:
    assert out.strip(), "stdout is empty"
    return json.loads(out)  # one JSON document, nothing else on stdout


def error_json(out: str) -> dict:
    """An error or a follow-up is exactly one compact line on stdout, and that line is one JSON object."""
    assert out.endswith("\n") and out.strip() and "\n" not in out.strip(), "stdout is not exactly one line"
    return json.loads(out)


def answers_file(tmp_path, name, body) -> Path:
    p = tmp_path / name
    p.write_text(yaml.safe_dump(body), encoding="utf-8")
    return p


# ---------- fictional tables, one per place that asks a follow-up question ----------


def _days(n, start="2026-01-01"):
    return pd.date_range(start, periods=n).strftime("%Y-%m-%d")


def sales_table(folder: Path, n_days=20):
    d0 = dt.date(2026, 1, 1)
    f = folder / "sales.csv"
    with f.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "region", "product", "amount"])
        k = 0
        for i in range(n_days):
            for rg in ("north", "south"):
                for p in ("tea", "cake"):
                    k += 1
                    w.writerow([(d0 + dt.timedelta(days=i)).isoformat(), rg, p, round(10 + (k * 7.37) % 80, 2)])
    return f


def scenario_measure_roles(tmp_path):
    t = sales_table(tmp_path)
    ans = {"main_table": "sales", "date_column": "day", "measure_columns": ["amount"], "north_star": "amount",
           "dimensions": ["region", "product"], "single_point_share": 0.5, "reversal_column": "none"}
    return [t], ans


def scenario_reversal_values(tmp_path):
    n = 600
    f = tmp_path / "bookings.csv"
    pd.DataFrame({"day": _days(n), "order_id": range(n), "amount": [round(40 + (i * 3.17) % 40, 2) for i in range(n)],
                  "status": ["paid", "cancelled", "refunded", "paid", "paid"] * (n // 5),
                  "channel": ["web", "app", "phone"] * (n // 3)}).to_csv(f, index=False)
    ans = {"date_column": "day", "role:amount": "amount", "order_id": "order_id", "dimensions": [], "reversal_column": "status"}
    return [f], ans


def scenario_conversion_denominator(tmp_path):
    n = 60
    f = tmp_path / "shop.csv"
    pd.DataFrame({"day": _days(n), "order_id": range(n), "amount": [round(100 + (i * 5.3) % 50, 2) for i in range(n)],
                  "web_visits": [700 + (i % 5) * 9 for i in range(n)],
                  "app_visits": [500 + (i % 4) * 7 for i in range(n)]}).to_csv(f, index=False)
    ans = {"date_column": "day", "order_id": "order_id", "template": "orders", "dimensions": [], "north_star": "amount",
           "single_point_share": 0.5, "reversal_column": "none", "unit_price": "none", "sum_columns": [],
           "measure_columns": ["amount", "web_visits", "app_visits"],
           "measure_roles": {"amount": "amount", "web_visits": "visits", "app_visits": "visits"},
           "agg:amount": "additive", "agg:web_visits": "additive", "agg:app_visits": "additive"}
    return [f], ans


def scenario_other_main_table(tmp_path):
    a = sales_table(tmp_path, n_days=30)
    b = tmp_path / "extra.csv"
    pd.DataFrame({"day": _days(12), "region": ["north", "south"] * 6,
                  "refund_total": [round(3 + (i * 1.9) % 7, 2) for i in range(12)]}).to_csv(b, index=False)
    ans = {"main_table": "extra", "date_column": "day"}
    return [a, b], ans


SCENARIOS = {
    "measure_roles": scenario_measure_roles,
    "reversal_values": scenario_reversal_values,
    "conversion_denominator": scenario_conversion_denominator,
    "other_main_table": scenario_other_main_table,
}


@pytest.fixture(params=sorted(SCENARIOS))
def asking(request, tmp_path, capsys):
    """A workspace that has been through init, and answers that make confirm ask a follow-up."""
    tables, answers = SCENARIOS[request.param](tmp_path)
    ws = tmp_path / "ws"
    rc, out, err = run(capsys, "init", *tables, "--workspace", ws, "--lang", "en")
    assert rc == 0, err
    return ws, answers_file(tmp_path, "answers.yaml", answers)


# ---------- A: follow-up questions come back on stdout ----------


def test_the_follow_up_exit_code_is_one_named_constant():
    assert NEEDS_ANSWERS_EXIT == 3


def test_confirm_that_needs_answers_prints_the_questions_on_stdout(asking, capsys):
    ws, answers = asking
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", answers)
    assert rc == NEEDS_ANSWERS_EXIT
    j = error_json(out)
    assert j["ok"] is False and j["needs_answers"] is True
    assert j["questions"] and all(isinstance(q, dict) and q.get("id") for q in j["questions"])
    assert j["ids"] == [q["id"] for q in j["questions"]]
    assert j["message"] and "Traceback" not in out + err and "Something went wrong" not in out + err
    assert err.strip()  # the log line stays on stderr


def test_the_questions_on_stdout_are_the_ones_the_draft_saved(asking, capsys):
    ws, answers = asking
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", answers)
    saved = {q["id"]: q for q in json.loads((ws / "draft.json").read_text(encoding="utf-8"))["questions"]}
    assert rc == NEEDS_ANSWERS_EXIT
    for q in error_json(out)["questions"]:
        assert q == saved[q["id"]]


def test_the_progress_page_is_written_on_a_follow_up_round_and_named_in_the_output(asking, capsys):
    ws, answers = asking
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", answers)
    j = error_json(out)
    assert rc == NEEDS_ANSWERS_EXIT and j.get("page") and Path(j["page"]).exists(), j.get("page_error")


def test_a_follow_up_is_not_a_confirmation_and_writes_no_workspace_files(asking, capsys):
    ws, answers = asking
    assert run(capsys, "confirm", "--workspace", ws, "--answers", answers)[0] == NEEDS_ANSWERS_EXIT
    assert not (ws / "model.yaml").exists() and not (ws / "intake.json").exists()


def test_the_second_round_can_be_answered_from_the_stdout_alone(tmp_path, capsys):
    tables, answers = scenario_measure_roles(tmp_path)
    ws = tmp_path / "ws"
    assert run(capsys, "init", *tables, "--workspace", ws, "--lang", "en")[0] == 0
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", answers_file(tmp_path, "a.yaml", answers))
    assert rc == NEEDS_ANSWERS_EXIT
    ask = error_json(out)["questions"][0]
    pick = ask["options"][0]["value"]
    answers["measure_roles"] = {c: pick for c in ask["columns"]}
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", answers_file(tmp_path, "b.yaml", answers))
    assert rc == 0 and as_json(out)["metrics"]


# ---------- C: network knows what a workspace is ----------


@pytest.fixture
def inited(tmp_path, capsys):
    tables, answers = scenario_measure_roles(tmp_path)
    ws = tmp_path / "ws"
    assert run(capsys, "init", *tables, "--workspace", ws, "--lang", "en")[0] == 0
    return tmp_path, ws, answers


def test_network_on_a_path_that_does_not_exist_names_the_path(tmp_path, capsys):
    ghost = tmp_path / "nowhere"
    rc, out, err = run(capsys, "network", "--workspace", ghost)
    assert rc == 2
    j = error_json(out)
    assert j["ok"] is False and j["error"] == "not_a_workspace" and j["path"] == str(ghost)
    assert str(ghost) in j["message"] and "knowledge.html" not in j["message"]
    assert str(ghost) in err
    assert not ghost.exists()


def test_network_on_an_existing_folder_that_is_not_a_workspace_writes_no_page(tmp_path, capsys):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    rc, out, err = run(capsys, "network", "--workspace", folder)
    assert rc == 2
    j = error_json(out)
    assert j["ok"] is False and j["error"] == "not_a_workspace" and str(folder) in j["message"]
    assert sorted(p.name for p in folder.iterdir()) == ["notes.txt"]


def test_network_on_a_workspace_with_nothing_confirmed_says_so_and_still_exits_0(inited, capsys):
    tmp_path, ws, answers = inited
    rc, out, err = run(capsys, "network", "--workspace", ws)
    j = as_json(out)
    assert rc == 0 and Path(j["page"]).exists()
    assert j["tree"]["nodes"] == 0 and j["world"]["nodes"] == 0
    assert isinstance(j.get("note"), str) and j["note"].strip()


def test_network_on_a_confirmed_workspace_has_no_empty_note(inited, capsys):
    tmp_path, ws, answers = inited
    answers["measure_roles"] = {"amount": "amount"}
    assert run(capsys, "confirm", "--workspace", ws, "--answers", answers_file(tmp_path, "a.yaml", answers))[0] == 0
    rc, out, err = run(capsys, "network", "--workspace", ws)
    j = as_json(out)
    assert rc == 0 and j["tree"]["nodes"] > 0 and "note" not in j


# ---------- D: every error is one JSON line on stdout, the log line stays on stderr ----------


def _confirm_before_init(tmp_path):
    return ["confirm", "--workspace", tmp_path / "ws", "--answers", answers_file(tmp_path, "answers.yaml", {"a": 1})], 2


def _missing_answers_file(tmp_path):
    return ["confirm", "--workspace", "ws", "--answers", tmp_path / "nonexistent.yaml"], None


def _bad_yaml(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("main_table: [unclosed\n", encoding="utf-8")
    return ["confirm", "--workspace", "ws", "--answers", bad], 2


def _unknown_main_table(tmp_path):
    return ["confirm", "--workspace", "ws", "--answers", answers_file(tmp_path, "a.yaml", {"main_table": "nosuch"})], 1


def _unreadable_table(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    return ["init", empty, "--workspace", tmp_path / "w2"], 2


ERROR_CASES = {
    "confirm_before_init": _confirm_before_init,
    "bad_yaml": _bad_yaml,
    "unknown_main_table": _unknown_main_table,
    "unreadable_table": _unreadable_table,
}


@pytest.mark.parametrize("case", sorted(ERROR_CASES))
def test_an_error_is_one_json_object_on_stdout_and_the_log_line_stays_on_stderr(case, tmp_path, capsys):
    scenario_measure_roles(tmp_path)  # a table to init for the cases that need a workspace
    argv, expected_rc = ERROR_CASES[case](tmp_path)
    if case in ("bad_yaml", "unknown_main_table"):
        assert run(capsys, "init", tmp_path / "sales.csv", "--workspace", tmp_path / "ws", "--lang", "en")[0] == 0
        argv[argv.index("ws")] = tmp_path / "ws"
    rc, out, err = run(capsys, *argv)
    j = error_json(out)
    assert rc == expected_rc  # the exit codes are the ones the command line always had
    assert j["ok"] is False and isinstance(j["error"], str) and j["error"]
    assert isinstance(j["message"], str) and j["message"].strip() and j["message"].strip() == err.strip()


def test_a_missing_answers_file_is_json_on_stdout(inited, capsys):
    tmp_path, ws, answers = inited
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", tmp_path / "nonexistent.yaml")
    j = error_json(out)
    assert rc == 2 and j["ok"] is False and "nonexistent.yaml" in j["message"]


def test_an_unexpected_exception_is_json_on_stdout_with_exit_1(tmp_path, capsys, monkeypatch):
    def boom(args):
        raise RuntimeError("internal detail")
    monkeypatch.setattr(cli, "cmd_check_workspace", boom)
    rc, out, err = run(capsys, "check", "workspace", "--workspace", tmp_path)
    j = error_json(out)
    assert rc == 1 and j["ok"] is False and j["error"] == "RuntimeError" and "internal detail" in j["message"]
    assert "--debug" in err and "Traceback" not in out + err


def test_a_missing_required_argument_is_json_on_stdout_and_usage_on_stderr(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["confirm", "--answers", str(tmp_path / "a.yaml")])
    cap = capsys.readouterr()
    j = error_json(cap.out)
    assert e.value.code == 2
    assert j["ok"] is False and j["error"] == "usage" and "--workspace" in j["message"]
    assert "usage" in cap.err.lower()


def test_a_command_that_stops_with_a_sentence_is_json_on_stdout_too(tmp_path, capsys):
    rc, out, err = run(capsys, "propose", "--workspace", tmp_path)
    j = error_json(out)
    assert rc == 1 and j["ok"] is False and j["message"] == err.strip()


def test_a_calc_format_error_is_json_on_stdout_too(tmp_path, capsys):
    table = tmp_path / "t.csv"
    table.write_text("country,before,after\nA,1,2\n", encoding="utf-8")
    rc, out, err = run(capsys, "calc", "ratio", "--input", table)
    j = error_json(out)
    assert rc == 2 and j["ok"] is False and j["error"] == "CalcFormatError"
    assert j["message"] == err.strip()


def test_a_calc_that_works_prints_exactly_what_it_printed_before(tmp_path, capsys):
    """Success output of calc is unchanged: byte-for-byte what 8079be8 printed for this input (sha256 of stdout), stderr empty."""
    import hashlib

    table = tmp_path / "ok.csv"
    table.write_text("维度,维度值,基期,当期\nregion,North,100,120\nregion,South,80,70\n", encoding="utf-8")
    rc, out, err = run(capsys, "calc", "add", "--input", table)
    assert rc == 0 and err == ""
    assert hashlib.sha256(out.encode("utf-8")).hexdigest() == "7eaa37832b2233c19ea16820e2f59e89e1466cb65d9884eed731a03449c009a4"
    assert "ok" not in json.loads(out)


def test_a_successful_command_prints_no_error_object(inited, capsys):
    tmp_path, ws, answers = inited
    rc, out, err = run(capsys, "formation", "--workspace", ws)
    assert rc == 0 and err == "" and "ok" not in as_json(out)


# ---------- what works prints exactly what it printed before (indented, byte for byte) ----------


def test_a_successful_init_prints_exactly_what_it_printed_before(tmp_path, capsys):
    """Output of a command that works is untouched by the error/follow-up format: sha256 of stdout as printed by 3f43a9a."""
    import hashlib

    tables, _ = scenario_measure_roles(tmp_path)
    rc, out, err = run(capsys, "init", *tables, "--workspace", tmp_path / "ws", "--lang", "en")
    assert rc == 0 and err == ""
    assert out.startswith('{\n "main"') and out.count("\n") > 10
    assert hashlib.sha256(out.encode("utf-8")).hexdigest() == "18f90363b5fbfc63c0d0118f710b093c6d919fb9775c10128028a9ce75c5a900"


def test_a_successful_confirm_and_network_stay_indented(inited, capsys):
    tmp_path, ws, answers = inited
    answers["measure_roles"] = {"amount": "amount"}
    rc, out, err = run(capsys, "confirm", "--workspace", ws, "--answers", answers_file(tmp_path, "a.yaml", answers))
    assert rc == 0 and out.startswith('{\n "') and out.count("\n") > 10
    rc, out, err = run(capsys, "network", "--workspace", ws)
    assert rc == 0 and out.startswith('{\n "') and out.count("\n") > 5
