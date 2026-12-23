"""Command line. Every command prints JSON so the AI tool driving it can read the result.

  init      <data...> --workspace W       profile a table, or a folder / several tables, and write the confirmation questions
  confirm   --workspace W --answers A     turn the answers into a workspace (onboarding E0); next step is explore (E1)
  explore   --workspace W --file F        load exploration.yaml, validate, store E1 draft and card.yaml
  confirm-card --workspace W --answers A  E2: confirm hypothesis card direction; writes card_approval on approve_direction
  propose   --workspace W --doc D (--quote Q --json E | --file P)   record causes an AI tool read in a document
  formation --workspace W                 where every part of the workspace came from
  check     --workspace W                 list every problem in the workspace
  run       --workspace W --metric M --current START END [--base yoy|pop|START END] [...]
  followup  --workspace W --from RUN_DIR --slot ID [--dimensions D1,D2]   ask inside one cause of an earlier run
  correct   --workspace W --json C        record a correction and create its regression case
  regress   --workspace W                 replay every regression case
  docs      --workspace W                 rebuild the readable Markdown pages
  coverage  --workspace W                 how many explanations could cite a record, run by run
  record-finding --workspace W --from RUN_DIR --file F   store observations from a run into world.yaml findings
  network   --workspace W [--lang zh|en]  write knowledge.html: structure-layer page (graph + sources, measures, rules, world, versions)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from . import calc, confirm_card, docs_gen, draft, evolve, explore, findings, followup, intake, netpage
from .card import CardNotApproved, card_not_approved_message
from .followup import NoSlotError
from .run import PreviousWindowError, run
from .validate import all_problems
from .workspace import Workspace


def _out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def _load_json_or_yaml(arg: str):
    """A file path, or the JSON/YAML text itself."""
    looks_inline = arg.lstrip().startswith(("{", "[")) or "\n" in arg
    text = arg if looks_inline else Path(arg).read_text(encoding="utf-8")
    return yaml.safe_load(text)


def cmd_init(a):
    # One table is a folder of one table: it gets every question that several tables get (reversed rows, exact copies,
    # composite dates). `confirm` below still reads drafts that `draft.init` wrote (they have no "kind"), so a workspace
    # started before this change can still be confirmed.
    d = intake.init(a.data, a.workspace, a.lang, main=a.main)
    _out({"main": d["main"], "tables": {n: {"rows": t["rows"], "suggested_kind": t["suggested_kind"]} for n, t in d["tables"].items()},
          "links": d["links"], "questions": d["questions"],
          "next": "ask every question as multiple choice (show the suggested answer and its evidence), then run confirm; "
                  + explore.next_after_intake_confirm(a.lang)})


def cmd_explore(a):
    try:
        out = explore.explore(a.workspace, a.file, depth=a.depth)
    except explore.ExploreError as exc:
        _out({"ok": False, "error": exc.error_id, "message": str(exc), "details": exc.details})
        return 1
    _out({"ok": True, **out})
    return 0


def cmd_confirm_card(a):
    answers = _load_json_or_yaml(a.answers)
    try:
        out = confirm_card.confirm_card(a.workspace, answers)
    except confirm_card.ConfirmCardError as exc:
        _out({"ok": False, "error": exc.error_id, "message": str(exc)})
        return 1
    _out({"ok": True, **out})
    return 0


def cmd_confirm(a):
    d = json.loads((Path(a.workspace) / "draft.json").read_text(encoding="utf-8"))
    fn = intake.confirm if d.get("kind") == "tables" else draft.confirm
    answers = _load_json_or_yaml(a.answers)
    try:
        out = fn(a.workspace, answers)
    except intake.NeedsAnswers as need:
        # not a failure: a question that only exists after an earlier answer. Ask it, add the answer, run confirm again.
        page = netpage.write_intake(a.workspace, answers)
        _out({"needs_answers": need.questions, "message": str(need), "page": page.get("page"),
              "next": "ask these questions as multiple choice, add the answers to the same answers file, then run confirm again"})
        return 3
    # every confirm round refreshes intake.html; the successful round also refreshes the structure page
    page = netpage.write_intake(a.workspace, answers)
    knowledge = netpage.write(Workspace(a.workspace))
    # what confirm itself had to leave out (a dimension no link reaches) comes first: the workspace check cannot see it
    lang = Workspace(a.workspace).lang
    _out({**out, "page": page.get("page"), "knowledge": knowledge.get("page"),
          "problems": [*out.get("problems", []), *all_problems(Workspace(a.workspace))],
          "next": out.get("next") or explore.next_after_intake_confirm(lang)})


def cmd_propose(a):
    if a.file:
        spec = _load_json_or_yaml(a.file)
        items, doc = spec["items"], a.doc or str(Path(a.file).parent / spec["doc"])
    else:
        if not (a.quote and a.json and a.type):
            raise SystemExit("give --file, or --type, --quote and --json")
        items, doc = [{"type": a.type, "quote": a.quote, "entry": _load_json_or_yaml(a.json)}], a.doc
    r = intake.propose(a.workspace, doc, items)
    _out(r)
    return 1 if r["rejected"] else 0


def cmd_formation(a):
    _out(intake.formation(a.workspace))


def cmd_check(a):
    from . import validate
    report = validate.check(Workspace(a.workspace))
    p = report["problems"]
    _out({"ok": not p, "problems": p, "provenance": report.get("provenance") or []})
    return 0 if not p else 1


def _card_blocked_response(ws_path, exc: CardNotApproved):
    lang = Workspace(ws_path).lang
    msg = card_not_approved_message(exc.reasons, lang)
    print(msg, file=sys.stderr)
    _out({"ok": False, "error": CardNotApproved.error_id, "reasons": exc.reasons, "message": msg})
    return 4


def cmd_run(a):
    cfg = _load_json_or_yaml(a.config) if a.config else {}
    if a.metric:
        cfg["metric"] = a.metric
    if a.current:
        cfg["current"] = a.current
    if a.base:
        cfg["base"] = a.base[0] if len(a.base) == 1 else a.base
    if a.compare:
        cfg["compare"] = a.compare
    if a.previous:
        cfg["previous"] = True
    if getattr(a, "previous_window", None):
        cfg["previous_window"] = list(a.previous_window)
        cfg["previous"] = True
    if a.dimensions:
        cfg["dimensions"] = a.dimensions.split(",")
    if a.filter:
        cfg["filters"] = dict(x.split("=", 1) for x in a.filter)
    if a.scope:
        cfg["scope"] = a.scope
    if a.question:
        cfg["question"] = a.question
    try:
        s = run(a.workspace, cfg, out_dir=a.out)
    except CardNotApproved as exc:
        return _card_blocked_response(a.workspace, exc)
    except Exception as exc:
        from .metric_def import MetricDefinitionNeeded
        if isinstance(exc, MetricDefinitionNeeded):
            _out({"needs_answers": exc.questions, "error": exc.error_id, "metric": exc.metric,
                  "message": str(exc),
                  "next": "ask these questions (especially the denominator), then "
                          "correct --json '{type: confirm_metric, metric, answers, quote}' and run again"})
            return 3
        raise
    out = Path(s["out_dir"])
    _out({"run_id": s["run_id"], "out_dir": s["out_dir"], "blocked": s["blocked"], "coverage": s["coverage"],
          "gaps": s["gaps"], "to_confirm": s["to_confirm"],
          "reports": [str(out / f"report.{x}.md") for x in ("zh", "en")],
          "pages": [str(out / f"report.{x}.html") for x in ("zh", "en")]})
    return 1 if s["blocked"] else 0


def cmd_followup(a):
    cfg = followup.config(a.from_dir, a.slot, a.dimensions.split(",") if a.dimensions else None)
    try:
        s = run(a.workspace, cfg, out_dir=a.out)
    except CardNotApproved as exc:
        return _card_blocked_response(a.workspace, exc)
    except Exception as exc:
        from .metric_def import MetricDefinitionNeeded
        if isinstance(exc, MetricDefinitionNeeded):
            _out({"needs_answers": exc.questions, "error": exc.error_id, "metric": exc.metric,
                  "message": str(exc),
                  "next": "ask these questions (especially the denominator), then "
                          "correct --json '{type: confirm_metric, metric, answers, quote}' and run again"})
            return 3
        raise
    out = Path(s["out_dir"])
    _out({"run_id": s["run_id"], "followed": cfg["parent_run"], "slot": cfg["parent_slot"], "filters": cfg["filters"],
          "out_dir": s["out_dir"], "blocked": s["blocked"], "coverage": s["coverage"], "gaps": s["gaps"],
          "reports": [str(out / f"report.{x}.md") for x in ("zh", "en")],
          "pages": [str(out / f"report.{x}.html") for x in ("zh", "en")]})
    return 1 if s["blocked"] else 0


def cmd_correct(a):
    r = evolve.apply(a.workspace, _load_json_or_yaml(a.json))
    knowledge = netpage.write(Workspace(a.workspace))
    _out({**r, "page": knowledge.get("page")})


def cmd_regress(a):
    rows = evolve.regress(a.workspace)
    _out({"passed": sum(r["pass"] for r in rows), "total": len(rows), "rows": rows})
    return 0 if all(r["pass"] for r in rows) else 1


def cmd_docs(a):
    _out({"docs": str(docs_gen.build(Workspace(a.workspace), a.out))})


def cmd_network(a):
    _out(netpage.write(Workspace(a.workspace), a.out, a.lang))


def cmd_record_finding(a):
    spec = _load_json_or_yaml(a.file)
    try:
        out = findings.record_finding(a.workspace, a.from_dir, spec)
    except findings.FindingsError as exc:
        _out({"ok": False, "error": exc.error_id, "message": str(exc)})
        return 1
    knowledge = netpage.write(Workspace(a.workspace))
    _out({**out, "knowledge": knowledge.get("page")})
    return 0


def cmd_coverage(a):
    rows = []
    for rec in sorted(Path(a.workspace, "runs").glob("*/record.json")):
        s = json.loads(rec.read_text(encoding="utf-8"))
        rows.append({"run": s["run_id"], "created_at": s.get("created_at"), **s["coverage"]})
    rows.sort(key=lambda r: r["created_at"] or "")
    _out({"runs": rows})


def cmd_calc(a):
    """Fixed-header calculator entry. Format errors print one line and exit 2."""
    params = {}
    if a.kind == "ratio":
        # --mode and --relative/--absolute must be passed (no hidden default); calc names what is missing.
        params["mode"] = getattr(a, "mode", None)
        if getattr(a, "absolute", False):
            params["relative"] = False
        elif getattr(a, "relative_flag", False):
            params["relative"] = True
        else:
            params["relative"] = None
    if a.kind == "multiply":
        params["method"] = getattr(a, "method", None)
    if a.kind == "reconcile":
        # No hidden defaults: calc names a missing --basis / --target; values stay strings so calc words the errors.
        params.update(basis=a.basis, target=a.target, tolerance_abs=a.tolerance_abs,
                      tolerance_rel=a.tolerance_rel, scan=a.scan)
    try:
        rows = calc._load_table(a.input)
        result = calc.run_kind(a.kind, rows, **params)
    except calc.CalcFormatError as exc:
        print(exc.message, file=sys.stderr)
        return 2
    _out(result)
    return 0


_REQUIRED_RE = re.compile(r"the following arguments are required: (.+)$")
_BAD_KIND_RE = re.compile(r"argument kind: invalid choice: '([^']*)'")
_EXCLUSIVE_RE = re.compile(r"argument (--[\w-]+): not allowed with argument (--[\w-]+)")
_NO_VALUE_RE = re.compile(r"argument (--[\w-]+): expected one argument")


def _calc_error(self, message):
    """Command-line mistakes under "aib calc": one Chinese sentence on stderr, exit 2 (same as table-content errors).

    Bound onto the calc parsers only, so every other command keeps argparse's own messages."""
    kinds = "、".join(calc.KIND_FUNCS)
    if m := _REQUIRED_RE.match(message):
        names = ["计算类型" if n == "kind" else n for n in m.group(1).split(", ")]
        text = "缺少必填参数：" + "、".join(names)
        if "计算类型" in names:
            text += "，可选：" + kinds
    elif m := _BAD_KIND_RE.search(message):
        text = f"计算类型 值不认识：{m.group(1)}，可选：{kinds}"
    elif _EXCLUSIVE_RE.search(message):
        text = "--relative 和 --absolute 只能给一个"
    elif m := _NO_VALUE_RE.search(message):
        text = f"参数 {m.group(1)} 缺少取值"
    else:
        text = f"命令行用法不对：{message}"
    print(text, file=sys.stderr)
    self.exit(2)


def _value_after(argv, flags):
    return [argv[i + 1] for i, x in enumerate(argv[:-1]) if x in flags]


def _plain_error(exc, argv) -> str | None:
    """One sentence saying what to do next for the failures a user causes (a wrong path, a broken input file), else None."""
    import pandas.errors as pde
    from .workspace import FilterColumnMissing
    if isinstance(exc, FilterColumnMissing):
        if exc.dimension:
            return (
                f"维度「{exc.dimension}」的过滤列「{exc.column}」在来源「{exc.source}」里不存在。请到模型里核对这个维度的 column 是否和表头一致。 / "
                f"Filter column \"{exc.column}\" for dimension \"{exc.dimension}\" does not exist in source \"{exc.source}\". "
                f"Check the dimension's column in the model matches the table header."
            )
        return (
            f"过滤列「{exc.column}」在来源「{exc.source}」里不存在。请到模型里核对这个维度的 column 是否和表头一致。 / "
            f"Filter column \"{exc.column}\" does not exist in source \"{exc.source}\". "
            f"Check the dimension's column in the model matches the table header."
        )
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        if Path(str(exc.filename or "")).name == "draft.json":
            return "There is no draft in this workspace yet. Run `init` on your data first, then `confirm`."
        return f"Cannot find '{exc.filename or exc}'. Check the path (it is read from the folder you run this in) and try again."
    if isinstance(exc, (IsADirectoryError, PermissionError)):
        return f"Cannot open '{exc.filename}'. Give the path of a file you can read."
    if isinstance(exc, (pde.EmptyDataError, pde.ParserError, UnicodeDecodeError)):
        files = [x for x in argv[1:] if not x.startswith("-") and Path(x).suffix] or ["the table"]
        return (f"A table could not be read ({files[0]}: {str(exc).splitlines()[0]}). "
                "Check it is the right file and not empty, or save it again as UTF-8 CSV or xlsx.")
    if isinstance(exc, (yaml.YAMLError, json.JSONDecodeError)):
        given = _value_after(argv, ("--answers", "--config", "--json", "--file"))
        return (f"The input '{given[0]}' is not valid YAML or JSON ({str(exc).splitlines()[0]}). Fix that file and retry."
                if given else f"An input is not valid YAML or JSON ({str(exc).splitlines()[0]}).")
    if isinstance(exc, NoSlotError):
        return str(exc)
    if isinstance(exc, PreviousWindowError):
        return str(exc)
    return None


def main(argv=None):
    """Run one command. A failure the user can fix ends in one sentence and exit code 2; any other failure in a short
    line and exit code 1. --debug (anywhere on the line) lets the traceback through."""
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    debug = "--debug" in argv
    argv = [x for x in argv if x != "--debug"]
    try:
        return _main(argv)
    except Exception as exc:  # noqa: BLE001 - the one place where any failure becomes a sentence
        if debug:
            raise
        msg = _plain_error(exc, argv)
        print(msg or f"Something went wrong ({type(exc).__name__}: {exc}). Run again with --debug to see the full traceback.",
              file=sys.stderr)
        return 2 if msg else 1


def _main(argv):
    ap = argparse.ArgumentParser(prog="aib", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = ap.add_subparsers(dest="cmd", required=True)
    p = commands.add_parser("init")
    p.add_argument("data", nargs="+", help="a table, several tables, or a folder of tables")
    p.add_argument("--workspace", required=True)
    p.add_argument("--lang", default="zh", choices=["zh", "en"])
    p.add_argument("--main", help="name the main table yourself (file name without extension)")
    p.set_defaults(fn=cmd_init)
    p = commands.add_parser("propose", help="record mechanisms or events an AI tool read in a document")
    p.add_argument("--workspace", required=True)
    p.add_argument("--doc", help="the document the quotes come from")
    p.add_argument("--file", help="a YAML/JSON file: {doc, items: [{type, quote, entry}]}")
    p.add_argument("--type", choices=["mechanism", "event"])
    p.add_argument("--quote", help="the sentence, exactly as it is in the document")
    p.add_argument("--json", help="the entry (entities, start, what / claim, ...)")
    p.set_defaults(fn=cmd_propose)
    p = commands.add_parser("formation")
    p.add_argument("--workspace", required=True)
    p.set_defaults(fn=cmd_formation)
    p = commands.add_parser("confirm")
    p.add_argument("--workspace", required=True)
    p.add_argument("--answers", required=True, help="a JSON/YAML file or string")
    p.set_defaults(fn=cmd_confirm)
    p = commands.add_parser("explore", help="E1: load exploration.yaml and write the hypothesis draft + card.yaml")
    p.add_argument("--workspace", required=True)
    p.add_argument("--file", required=True, help="exploration.yaml drafted after intake")
    p.add_argument("--depth", choices=["full", "minimal"], default="full")
    p.set_defaults(fn=cmd_explore)
    p = commands.add_parser("confirm-card", help="E2: confirm hypothesis card and write card_approval")
    p.add_argument("--workspace", required=True)
    p.add_argument("--answers", required=True, help="a JSON/YAML file or string")
    p.set_defaults(fn=cmd_confirm_card)
    for name, fn in (("check", cmd_check), ("regress", cmd_regress), ("coverage", cmd_coverage)):
        p = commands.add_parser(name)
        p.add_argument("--workspace", required=True)
        p.set_defaults(fn=fn)
    p = commands.add_parser("docs")
    p.add_argument("--workspace", required=True)
    p.add_argument("--out")
    p.set_defaults(fn=cmd_docs)
    p = commands.add_parser("network", help="write knowledge.html: structure-layer page (graph and workspace sections)")
    p.add_argument("--workspace", required=True)
    p.add_argument("--lang", choices=["zh", "en"], help="page language (default: the workspace language)")
    p.add_argument("--out", help="output file (default: <workspace>/knowledge.html)")
    p.set_defaults(fn=cmd_network)
    p = commands.add_parser("run")
    p.add_argument("--workspace", required=True)
    p.add_argument("--config", help="a JSON/YAML file or string with the whole run config")
    p.add_argument("--metric")
    p.add_argument("--current", nargs=2, metavar=("START", "END"))
    p.add_argument("--base", nargs="+", help="yoy, pop, or START END")
    p.add_argument("--compare", help="a comparison id from model.yaml (second order, two sides)")
    p.add_argument("--previous", action="store_true", help="second order: compare with the previous window's change")
    p.add_argument("--previous-window", nargs=2, metavar=("START", "END"),
                   help="second order: explicit earlier window (START END); implies --previous")
    p.add_argument("--dimensions", help="comma-separated cut order for this run")
    p.add_argument("--filter", action="append", help="dimension=value, repeatable")
    p.add_argument("--scope", help="named scope id from model.yaml scopes")
    p.add_argument("--question")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_run)
    p = commands.add_parser("record-finding", help="record AI observations from a run into world.yaml findings")
    p.add_argument("--workspace", required=True)
    p.add_argument("--from", dest="from_dir", required=True, help="run folder containing record.json")
    p.add_argument("--file", required=True, help="YAML/JSON with findings: [{observation, numbers, ...}]")
    p.set_defaults(fn=cmd_record_finding)
    p = commands.add_parser("followup", help="ask inside one cause of an earlier run")
    p.add_argument("--workspace", required=True)
    p.add_argument("--from", dest="from_dir", required=True, help="the earlier run's folder (it holds record.json)")
    p.add_argument("--slot", help="a slot id from that run, e.g. channel=marketplace; omit only for an allow-listed top-level stop with --dimensions")
    p.add_argument("--dimensions", help="comma-separated dimensions to cut next")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_followup)
    p = commands.add_parser("correct")
    p.add_argument("--workspace", required=True)
    p.add_argument("--json", required=True, help="a JSON/YAML file or string describing the correction")
    p.set_defaults(fn=cmd_correct)
    calc_p = commands.add_parser("calc", help="fixed-header calculator tools (numbers only)")
    calc_sub = calc_p.add_subparsers(dest="kind", required=True)
    for kind, help_text in (
        ("add", "additive decomposition"),
        ("ratio", "ratio / rate decomposition"),
        ("multiply", "multiplicative decomposition"),
        ("pvm", "price-volume-mix"),
        ("second-order", "second-order across time or sides"),
        ("growth", "growth accounting"),
        ("reconcile", "set a yoy / period-over-period figure against a stated target (numbers only)"),
    ):
        sp = calc_sub.add_parser(kind, help=help_text)
        sp.add_argument("--input", required=True, help="CSV file or JSON list of row objects")
        if kind == "ratio":
            # Not argparse-required / choices: calc reports a missing or unknown value as a fixed Chinese sentence (exit 2).
            sp.add_argument("--mode", default=None,
                            help="three_term | two_term (required; no silent default)")
            rel = sp.add_mutually_exclusive_group()
            rel.add_argument("--relative", dest="relative_flag", action="store_true",
                             help="relative structure (operator default when used via ops directly)")
            rel.add_argument("--absolute", action="store_true",
                             help="absolute structure (relative=False)")
        if kind == "multiply":
            # No default: missing or unknown --method is a Chinese format error (exit 2) from calc.
            sp.add_argument("--method", default=None,
                            help="auto | lmdi | shapley (required; no silent default; auto is resolved by ops: lmdi if every factor is positive, else shapley)")
        if kind == "reconcile":
            # All Not argparse-required: calc reports a missing or unknown value as a fixed Chinese sentence (exit 2).
            sp.add_argument("--basis", default=None,
                            help="yoy_rate | yoy_diff | pop_rate | pop_diff (required; says what 'computed' is)")
            sp.add_argument("--target", default=None,
                            help="the value to reconcile against, same unit as computed (rate as a fraction, 0.05 = 5%%); required unless --scan")
            sp.add_argument("--tolerance-abs", default=None, help="caller's tolerance on abs(gap); omit for none")
            sp.add_argument("--tolerance-rel", default=None, help="caller's tolerance on abs(relative_gap); omit for none")
            sp.add_argument("--scan", action="store_true",
                            help="also reconcile each row on its own against its 目标值 cell")
        sp.set_defaults(fn=cmd_calc)
        sp.error = _calc_error.__get__(sp)
    calc_p.error = _calc_error.__get__(calc_p)
    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
