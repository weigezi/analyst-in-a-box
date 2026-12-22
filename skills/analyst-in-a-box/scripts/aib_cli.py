"""Entry point that works from any folder: python scripts/aib_cli.py <command> ..."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# ---------------------------------------------------------------------------
# Knowledge archive CLI (independent block; keeps aib.cli untouched)
# ---------------------------------------------------------------------------

KNOWLEDGE_COMMANDS = (
    "knowledge-record",
    "knowledge-list",
    "knowledge-check-questions",
)


def _k_out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def _k_load_json_or_yaml(arg: str):
    import yaml

    looks_inline = arg.lstrip().startswith(("{", "[")) or "\n" in arg
    text = arg if looks_inline else Path(arg).read_text(encoding="utf-8")
    return yaml.safe_load(text)


def knowledge_cli(argv: list[str] | None = None) -> int:
    """Run knowledge-record / knowledge-list / knowledge-check-questions.

    ``argv`` is the argument vector starting with the subcommand name
    (the same shape tests and ``main_entry`` pass).
    """
    from aib import knowledge

    ap = argparse.ArgumentParser(prog="aib_cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("knowledge-record", help="append one knowledge archive record")
    p.add_argument("--workspace", required=True)
    p.add_argument("--json", required=True, help="a JSON/YAML file or string with one knowledge record")

    p = sub.add_parser("knowledge-list", help="list active knowledge records")
    p.add_argument("--workspace", required=True)
    p.add_argument(
        "--all",
        dest="list_all",
        action="store_true",
        help="include superseded rows (default: active view only)",
    )

    p = sub.add_parser(
        "knowledge-check-questions",
        help="hard-check a question list for evidence and confirmed re-asks",
    )
    p.add_argument("--workspace", required=True)
    p.add_argument("--file", required=True, help="path to a questions YAML/JSON list")

    args = ap.parse_args(list(argv) if argv is not None else None)

    if args.cmd == "knowledge-record":
        try:
            row = knowledge.record(args.workspace, _k_load_json_or_yaml(args.json))
        except knowledge.KnowledgeRejected as exc:
            _k_out({"ok": False, "error": exc.error_id, "message": str(exc)})
            return 1
        _k_out({"ok": True, "record": row})
        return 0

    if args.cmd == "knowledge-list":
        rows = knowledge.load_records(args.workspace) if args.list_all else knowledge.active_records(args.workspace)
        _k_out({"records": rows})
        return 0

    if args.cmd == "knowledge-check-questions":
        try:
            result = knowledge.check_questions(args.workspace, path=args.file)
        except knowledge.KnowledgeRejected as exc:
            _k_out({"ok": False, "error": exc.error_id, "message": str(exc)})
            return 1
        _k_out(result)
        return 0 if result.get("ok") else 1

    return 2


def main_entry(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in KNOWLEDGE_COMMANDS:
        return knowledge_cli(argv)
    from aib.cli import main

    return main(argv) or 0


if __name__ == "__main__":
    sys.exit(main_entry())
