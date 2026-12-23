"""run_intake.py: how it stops, and what it says, when an input or a step is broken.

  * a `check workspace` that crashes (non-zero exit, nothing parseable on stdout) is an error report naming the step and
    the exit code; it must not be recorded as "no problems" and carried on;
  * a `check workspace` that exits non-zero but prints its problem list is evidence, and the flow carries on (nothing
    is judged, nothing blocks);
  * answers.yaml missing or empty gives a plain-language error, not an AttributeError from deep inside confirm;
  * main(runs=...) is accepted for old callers, ignored, and says so with a DeprecationWarning.
Public / fictional demo data only.
"""

from __future__ import annotations

import shutil
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INTAKE = ROOT / "demo" / "intake"
sys.path.insert(0, str(INTAKE))

from aib import cli  # noqa: E402


def _fake_check_workspace(real, *, code, text):
    """A cli.main that answers `check workspace` with the given exit code and stdout, and runs everything else for real."""

    def main(argv=None):
        argv = list(argv or [])
        if argv[:2] == ["check", "workspace"]:
            if text is not None:
                print(text)
            return code
        return real(argv)

    return main


def _error_of(fn):
    """The exception `fn` raised, or None. Recorded so the assertions below fail on their own, not as a crash."""
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        return exc
    return None


def _copy_of_the_intake_folder(tmp_path):
    dst = tmp_path / "intake"
    shutil.copytree(INTAKE, dst, ignore=shutil.ignore_patterns("workspace", "__pycache__"))
    return dst


# ---------------------------------------------------------------- check workspace

def test_a_crashed_check_workspace_is_an_error_naming_the_step_and_the_exit_code(tmp_path, monkeypatch):
    import run_intake

    monkeypatch.setattr(cli, "main", _fake_check_workspace(cli.main, code=3, text=None))
    err = _error_of(lambda: run_intake.form(tmp_path / "ws", tmp_path / "tables", write_tracked=False))
    assert err is not None, "check workspace exited 3 with no output; the flow carried on as if it had found no problems"
    assert isinstance(err, RuntimeError), repr(err)
    assert "check workspace" in str(err) and "3" in str(err), str(err)


def test_check_workspace_that_prints_text_that_is_not_json_is_also_an_error(tmp_path, monkeypatch):
    import run_intake

    monkeypatch.setattr(cli, "main", _fake_check_workspace(cli.main, code=1, text="Traceback: something broke"))
    err = _error_of(lambda: run_intake.form(tmp_path / "ws", tmp_path / "tables", write_tracked=False))
    assert err is not None, "check workspace exited 1 and printed no JSON; the flow carried on"
    assert isinstance(err, RuntimeError) and "check workspace" in str(err) and "1" in str(err), repr(err)


def test_check_workspace_that_exits_non_zero_with_its_problem_list_is_evidence_and_the_flow_goes_on(tmp_path, monkeypatch):
    import run_intake

    problems = [{"where": "model.yaml", "what": "a made-up problem for this test"}]
    text = '{"problems": [{"where": "model.yaml", "what": "a made-up problem for this test"}]}'
    monkeypatch.setattr(cli, "main", _fake_check_workspace(cli.main, code=1, text=text))
    facts = run_intake.form(tmp_path / "ws", tmp_path / "tables", write_tracked=False)
    assert facts["problems"] == problems
    assert (tmp_path / "ws" / "reports").is_dir(), "the flow must run on to draw"


# ---------------------------------------------------------------- answers.yaml

def test_a_missing_answers_yaml_is_a_plain_error(tmp_path, monkeypatch):
    import run_intake

    here = _copy_of_the_intake_folder(tmp_path)
    (here / "answers.yaml").unlink()
    monkeypatch.setattr(run_intake, "HERE", here)
    err = _error_of(lambda: run_intake.form(tmp_path / "ws", tmp_path / "tables", write_tracked=False))
    assert err is not None
    assert not isinstance(err, AttributeError), repr(err)
    assert "answers.yaml is missing" in str(err), str(err)


def test_an_empty_answers_yaml_is_a_plain_error(tmp_path, monkeypatch):
    import run_intake

    here = _copy_of_the_intake_folder(tmp_path)
    (here / "answers.yaml").write_text("", encoding="utf-8")
    monkeypatch.setattr(run_intake, "HERE", here)
    err = _error_of(lambda: run_intake.form(tmp_path / "ws", tmp_path / "tables", write_tracked=False))
    assert err is not None
    assert not isinstance(err, AttributeError), repr(err)
    assert "answers.yaml is empty" in str(err), str(err)


# ---------------------------------------------------------------- runs=

def test_the_runs_argument_is_ignored_and_says_so(tmp_path, monkeypatch):
    import run_intake

    monkeypatch.setattr(run_intake, "form", lambda *a, **k: {})
    with pytest.warns(DeprecationWarning, match="runs"):
        run_intake.main(ws=tmp_path / "ws", tables=tmp_path / "tables", write_tracked=False, runs=tmp_path / "runs")


def test_no_runs_argument_no_warning(tmp_path, monkeypatch):
    import run_intake

    monkeypatch.setattr(run_intake, "form", lambda *a, **k: {})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        run_intake.main(ws=tmp_path / "ws", tables=tmp_path / "tables", write_tracked=False)
