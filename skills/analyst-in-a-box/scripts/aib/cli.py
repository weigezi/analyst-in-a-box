"""Command line. Every command prints JSON so the AI tool driving it can read the result.

  init      <data...> --workspace W       profile a table, or a folder / several tables, and write the confirmation questions
  confirm   --workspace W --answers A     turn the answers into a workspace (onboarding E0); next step is explore (E1)
  explore   --workspace W --file F        load exploration.yaml, validate, store E1 draft and card.yaml
  confirm-card --workspace W --answers A  E2: confirm hypothesis card direction; writes card_approval on approve_direction
  propose   --workspace W --doc D (--quote Q --json E | --file P)   record causes an AI tool read in a document
  formation --workspace W                 where every part of the workspace came from
  check     <name> [...]                  closure / add-up evidence tools, or workspace problems
  draw      --workspace W [--lang zh|en|both] [--out D]   render reports via aib.reportpage.draw
  correct   --workspace W --json C        record a correction and create its regression case
  regress   --workspace W                 replay every regression case
  coverage  --workspace W                 how many explanations could cite a record, run by run
  note      --workspace W (--file F | --json J) [--from RUN_DIR]  store observations verbatim into world.yaml findings
  network   --workspace W [--lang zh|en]  write knowledge.html: structure-layer page (graph + sources, measures, rules, world, versions)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from . import checks, confirm_card, draft, evolve, explore, intake, netpage, paths, quality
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
    d = intake.init(a.data, a.workspace, a.lang, main=a.main)
    _out({"main": d["main"], "tables": {n: {"rows": t["rows"], "suggested_kind": t["suggested_kind"]} for n, t in d["tables"].items()},
          "links": d["links"], "questions": d["questions"],
          "next": "ask every question as multiple choice (show the suggested answer and its evidence), then run confirm; "
                  + explore.next_after_intake_confirm(a.lang)})


def cmd_explore(a):
    # Card 2: no business exception catch here; missing-column / user-fix errors stay exit 2 via main.
    out = explore.explore(a.workspace, a.file, depth=a.depth)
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
    # Card 2: no business exit catch here; let errors surface via main if raised.
    out = fn(a.workspace, answers)
    page = netpage.write_intake(a.workspace, answers)
    knowledge = netpage.write(Workspace(a.workspace))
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


def cmd_check_quality(a):
    import datetime as dt
    ws = Workspace(a.workspace)
    base = (dt.date.fromisoformat(a.base[0]), dt.date.fromisoformat(a.base[1]))
    cur = (dt.date.fromisoformat(a.current[0]), dt.date.fromisoformat(a.current[1]))
    filters = _load_json_or_yaml(a.filters) if a.filters else {}
    res = quality.assess(
        ws, a.metric, base, cur, filters,
        jump_lookback_weeks=a.jump_lookback_weeks,
        top_rows=a.top_rows,
    )
    _out(res)
    return 0


def cmd_check_workspace(a):
    from . import validate
    report = validate.check(Workspace(a.workspace))
    p = report["problems"]
    out = {"ok": not p, "problems": p, "provenance": report.get("provenance") or []}
    if "evidence" in report:
        out["evidence"] = report["evidence"]
    _out(out)
    return 0 if not p else 1


def _load_check_payload(a):
    if getattr(a, "json", None):
        return _load_json_or_yaml(a.json)
    if getattr(a, "file", None):
        return _load_json_or_yaml(a.file)
    raise SystemExit("give --json or --file with the check input")


def cmd_check_every_decomposition_closes(a):
    payload = _load_check_payload(a)
    rows = payload if isinstance(payload, list) else payload.get("results") or payload.get("rows") or []
    _out(checks.every_decomposition_closes(rows))
    return 0


def cmd_check_contribution_shares(a):
    payload = _load_check_payload(a)
    shares = payload if isinstance(payload, list) else payload.get("shares") or []
    _out(checks.contribution_shares_sum_to_100pct(shares=shares))
    return 0


def cmd_check_segments_add_up(a):
    payload = _load_check_payload(a)
    _out(checks.segments_add_up_to_total(
        groups=payload.get("groups") or [],
        expected_total_base=float(payload["expected_total_base"]),
        expected_total_current=float(payload["expected_total_current"]),
    ))
    return 0


def cmd_check_main_chart(a):
    payload = _load_check_payload(a)
    _out(checks.main_chart_adds_up(
        net_change=float(payload["net_change"]),
        steps=payload.get("steps") or [],
    ))
    return 0


def cmd_check_reconcile(a):
    payload = _load_check_payload(a)
    _out(checks.reconcile(got=float(payload["got"]), want=float(payload["want"])))
    return 0


def cmd_correct(a):
    r = evolve.apply(a.workspace, _load_json_or_yaml(a.json))
    knowledge = netpage.write(Workspace(a.workspace))
    _out({**r, "page": knowledge.get("page")})


def cmd_regress(a):
    rows = evolve.regress(a.workspace)
    not_run = sum(r.get("status") == "not_run" for r in rows)
    pending = evolve.pending_checks(a.workspace)
    ran = sum(r.get("status") in ("pass", "fail") for r in rows)
    did_not_run = not_run + len(pending)  # expectations regress could not run + wanted checks waiting for a method
    # Facts only, in the order a reader meets them: nothing_ran first, the counts next, the long lists last.
    # The exit code is decided below exactly as before.
    out = {"nothing_ran": ran == 0,
           "passed": sum(bool(r["pass"]) for r in rows), "total": len(rows), "not_run": not_run,
           "did_not_run": did_not_run}
    if did_not_run:
        out["did_not_run_note"] = (f"{did_not_run} \u6761\u6ca1\u8dd1 / {did_not_run} did not run: {not_run} expectation(s) not run, "
                                   f"{len(pending)} wanted check(s) waiting for a check method")
    out.update({"pending_checks": len(pending), "rows": rows, "pending": pending})
    if not rows:
        out["note"] = "checks: 0 / nothing ran"
    _out(out)
    return 0 if all(r["pass"] for r in rows) else 1



def cmd_network(a):
    _out(netpage.write(Workspace(a.workspace), a.out, a.lang))


def cmd_draw(a):
    try:
        from .reportpage import draw
    except (ImportError, AttributeError) as exc:
        _out({"files": [], "problems": [{"field": "reportpage.draw", "message": str(exc)}]})
        return 2
    out_path = Path(a.out) if a.out else None
    res = draw(Path(a.workspace), lang=a.lang, out=out_path)
    _out(res)
    return 2 if res.get("problems") else 0


_MISSING = paths.MISSING


def cmd_note(a):
    raw_input = a.file or a.json
    if not raw_input:
        raise ValueError("pass --file or --json with the note(s) to store")
    spec = _load_json_or_yaml(raw_input)
    if isinstance(spec, list):
        items = spec
    elif isinstance(spec, dict) and isinstance(spec.get("findings"), list):
        items = spec["findings"]
    elif isinstance(spec, dict) and isinstance(spec.get("notes"), list):
        items = spec["notes"]
    elif isinstance(spec, dict):
        items = [spec]
    else:
        raise ValueError("note input must be a mapping or list of mappings")

    record = None
    if a.from_dir:
        src_p = Path(a.from_dir)
        rec_path = src_p if src_p.is_file() else (src_p / "record.json")
        if not rec_path.is_file():
            _out({"ok": False, "error": "no_record",
                  "message": f"record.json not found under {a.from_dir}; path check not run", "stored": 0})
            return 1
        record = json.loads(rec_path.read_text(encoding="utf-8"))

    world_p = Path(a.workspace) / "world.yaml"
    if world_p.exists():
        loaded = yaml.safe_load(world_p.read_text(encoding="utf-8"))
        if loaded is None:
            world = {}
        elif isinstance(loaded, dict):
            world = loaded
        else:
            _out({"ok": False, "error": "invalid_world",
                  "message": f"world.yaml must be a mapping, got {type(loaded).__name__}; file left untouched",
                  "stored": 0})
            return 1
    else:
        world = {}
    if "findings" not in world or world["findings"] is None:
        world["findings"] = []
    elif not isinstance(world["findings"], list):
        _out({"ok": False, "error": "invalid_world",
              "message": f"world.yaml findings must be a list, got {type(world['findings']).__name__}; file left untouched",
              "stored": 0})
        return 1
    bucket = world["findings"]

    missing_paths = []
    for idx, item in enumerate(items):
        entry = dict(item) if isinstance(item, dict) else {"note": item}
        nums = entry.get("numbers")
        if record is not None and isinstance(nums, dict):
            for key, path_spec in nums.items():
                path = path_spec if isinstance(path_spec, str) else (path_spec.get("path") if isinstance(path_spec, dict) else None)
                if isinstance(path, str):
                    got, reason = paths.lookup(record, path)
                    if reason is not None:  # a badly written path and a key the record lacks are told apart
                        missing_paths.append({"index": idx, "key": str(key), "path": path, "reason": reason})
        bucket.append(entry)

    world_p.write_text(yaml.safe_dump(world, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    out = {"ok": True}
    if missing_paths:  # still ok and exit 0 (the notes are stored); said first so it is not missed
        names = ", ".join(f"{m['key']} ({m['path']})" for m in missing_paths)
        out["warning"] = (f"{len(missing_paths)} path(s) not found in the record, so the number(s) they name were not "
                          f"checked: {names}. A path may be badly formed, the record may not hold it, or the key name may "
                          f"be misspelled (\u4e5f\u53ef\u80fd\u662f\u952e\u540d\u62fc\u9519); see missing_paths[].reason.")
    out.update({"stored": len(items), "missing_paths": missing_paths, "world": str(world_p)})
    _out(out)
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
    """One sentence saying what to do next for the failures a user causes, else None."""
    import pandas.errors as pde
    from .workspace import FilterColumnMissing
    if isinstance(exc, quality.MissingQualityParam):
        return str(exc)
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


def _add_check_input_args(p):
    p.add_argument("--json", help="JSON/YAML inline or file path with check input")
    p.add_argument("--file", help="JSON/YAML file with check input")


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

    # `aib check <name>` — closure evidence tools + workspace listing
    p_check = commands.add_parser("check", help="closure evidence tools, or workspace problems")
    check_subs = p_check.add_subparsers(dest="check_name", required=True)
    p = check_subs.add_parser("workspace", help="list every problem in the workspace")
    p.add_argument("--workspace", required=True)
    p.set_defaults(fn=cmd_check_workspace)
    p = check_subs.add_parser("every-decomposition-closes", help="got/want/gap/closed for decomposition rows")
    _add_check_input_args(p)
    p.set_defaults(fn=cmd_check_every_decomposition_closes)
    p = check_subs.add_parser("contribution-shares", help="shares sum to 100%")
    _add_check_input_args(p)
    p.set_defaults(fn=cmd_check_contribution_shares)
    p = check_subs.add_parser("segments-add-up", help="group sums vs expected totals")
    _add_check_input_args(p)
    p.set_defaults(fn=cmd_check_segments_add_up)
    p = check_subs.add_parser("main-chart", help="main chart steps add to net change")
    _add_check_input_args(p)
    p.set_defaults(fn=cmd_check_main_chart)
    p = check_subs.add_parser("reconcile", help="one got vs want")
    _add_check_input_args(p)
    p.set_defaults(fn=cmd_check_reconcile)
    p = check_subs.add_parser("quality", help="raw data quality counts and statistics (explicit params required)")
    p.add_argument("--workspace", required=True)
    p.add_argument("--metric", required=True)
    p.add_argument("--base", nargs=2, required=True, metavar=("START", "END"))
    p.add_argument("--current", nargs=2, required=True, metavar=("START", "END"))
    p.add_argument("--jump-lookback-weeks", type=int, default=None, help="weeks of same-weekday history to compare")
    p.add_argument("--top-rows", type=int, default=None, help="number of largest single rows to list")
    p.add_argument("--filters", help="optional JSON/YAML filters mapping")
    p.set_defaults(fn=cmd_check_quality)

    for name, fn in (("regress", cmd_regress), ("coverage", cmd_coverage)):
        p = commands.add_parser(name)
        p.add_argument("--workspace", required=True)
        p.set_defaults(fn=fn)
    p = commands.add_parser("network", help="write knowledge.html: structure-layer page (graph and workspace sections)")
    p.add_argument("--workspace", required=True)
    p.add_argument("--lang", choices=["zh", "en"], help="page language (default: the workspace language)")
    p.add_argument("--out", help="output file (default: <workspace>/knowledge.html)")
    p.set_defaults(fn=cmd_network)
    p = commands.add_parser("note", help="store human or AI observations verbatim into world.yaml findings")
    p.add_argument("--workspace", required=True)
    p.add_argument("--from", dest="from_dir", help="optional run folder containing record.json for path checks")
    p.add_argument("--file", help="YAML/JSON file or inline text with findings/notes")
    p.add_argument("--json", help="inline JSON/YAML string or file path with findings/notes")
    p.set_defaults(fn=cmd_note)
    p = commands.add_parser("draw", help="render reports from workspace report_blocks via aib.reportpage.draw")
    p.add_argument("--workspace", required=True)
    p.add_argument("--lang", default="both", choices=["zh", "en", "both"])
    p.add_argument("--out", help="optional output directory")
    p.set_defaults(fn=cmd_draw)
    p = commands.add_parser("correct")
    p.add_argument("--workspace", required=True)
    p.add_argument("--json", required=True, help="a JSON/YAML file or string describing the correction")
    p.set_defaults(fn=cmd_correct)
    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
