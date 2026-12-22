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
  record-understanding --workspace W (--json R | --list)  append one understanding record, or list judged records
  network   --workspace W [--lang zh|en]  write knowledge.html: structure-layer page (graph + sources, measures, rules, world, versions)
  register-materials <path...> --workspace W   archive received materials read-only under materials/
  verify-materials --workspace W               check materials.json hashes against files on disk
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from . import confirm_card, docs_gen, draft, evolve, explore, findings, followup, intake, netpage, understanding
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


def cmd_register_materials(a):
    """Continuous landing: archive arbitrary received materials read-only and write landing.json."""
    out = intake.register_landing_materials(a.data, a.workspace)
    _out({"materials": out["materials"], "landing": out.get("landing", True),
          "added": out.get("added", out["materials"]), "count": len(out["materials"])})


def cmd_verify_materials(a):
    from .landing_materials import verify_materials
    rows = verify_materials(a.workspace)
    _out({"ok": True, "count": len(rows), "materials": rows})


def cmd_init(a):
    # One table is a folder of one table: it gets every question that several tables get (reversed rows, exact copies,
    # composite dates). `confirm` below still reads drafts that `draft.init` wrote (they have no "kind"), so a workspace
    # started before this change can still be confirmed.
    d = intake.init(a.data, a.workspace, a.lang, main=a.main, new_route=getattr(a, "new_route", False))
    _out({"main": d["main"], "tables": {n: {"rows": t["rows"], "suggested_kind": t["suggested_kind"]} for n, t in d["tables"].items()},
          "links": d["links"], "questions": d["questions"],
          "next": "ask every question as multiple choice (show the suggested answer and its evidence), then run confirm; "
                  + explore.next_after_intake_confirm(a.lang, a.workspace)})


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
          "next": out.get("next") or explore.next_after_intake_confirm(lang, a.workspace)})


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
        s = run(a.workspace, cfg, out_dir=a.out, followup_from=a.from_dir)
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


def cmd_record_understanding(a):
    if getattr(a, "list_records", False):
        _out({"records": understanding.read_records(a.workspace)})
        return 0
    if not a.json:
        raise SystemExit("give --json with one understanding record, or --list")
    try:
        row = understanding.record(a.workspace, _load_json_or_yaml(a.json))
    except understanding.UnderstandingRejected as exc:
        _out({"ok": False, "error": exc.error_id, "message": str(exc)})
        return 1
    _out({"ok": True, "record": row})
    return 0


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
    p.add_argument("--new-route", action="store_true", help="write new_route.json and register received materials")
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
    p = commands.add_parser("record-understanding", help="append one understanding record, or list judged records")
    p.add_argument("--workspace", required=True)
    p.add_argument("--json", help="a JSON/YAML file or string with one understanding record")
    p.add_argument("--list", dest="list_records", action="store_true", help="list records with judged status and checked")
    p.set_defaults(fn=cmd_record_understanding)
    p = commands.add_parser("correct")
    p.add_argument("--workspace", required=True)
    p.add_argument("--json", required=True, help="a JSON/YAML file or string describing the correction")
    p.set_defaults(fn=cmd_correct)
    # --- landing materials (incremental; does not change init/confirm) ---
    p = commands.add_parser("register-materials",
                            help="archive received materials read-only under materials/ and write landing.json")
    p.add_argument("data", nargs="+", help="a file, several files, or a folder of materials")
    p.add_argument("--workspace", required=True)
    p.set_defaults(fn=cmd_register_materials)
    p = commands.add_parser("verify-materials", help="check materials.json hashes against files on disk")
    p.add_argument("--workspace", required=True)
    p.set_defaults(fn=cmd_verify_materials)
    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
