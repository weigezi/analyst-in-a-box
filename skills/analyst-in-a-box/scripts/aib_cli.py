"""Entry point that works from any folder: python scripts/aib_cli.py <command> ..."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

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
    """Run knowledge-record / knowledge-list / knowledge-check-questions."""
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
        help="check a question list for evidence and prior-rejected categories",
    )
    p.add_argument("--workspace", required=True)
    p.add_argument("--file", help="YAML/JSON file with a question list")
    p.add_argument("--json", help="inline JSON/YAML question list")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "knowledge-record":
            payload = _k_load_json_or_yaml(a.json)
            row = knowledge.record(a.workspace, payload)
            _k_out({"ok": True, "record": row})
            return 0
        if a.cmd == "knowledge-list":
            rows = knowledge.load_records(a.workspace) if a.list_all else knowledge.active_records(a.workspace)
            _k_out({"ok": True, "records": rows})
            return 0
        if a.cmd == "knowledge-check-questions":
            if a.json:
                qs = _k_load_json_or_yaml(a.json)
                res = knowledge.check_questions(a.workspace, questions=qs)
            elif a.file:
                res = knowledge.check_questions(a.workspace, path=a.file)
            else:
                raise knowledge.KnowledgeRejected("give --file or --json with questions to check")
            _k_out(res)
            return 0 if res.get("ok") else 1
    except knowledge.KnowledgeRejected as exc:
        _k_out({"ok": False, "error": exc.error_id, "message": str(exc)})
        return 1
    return 1


def main_entry(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in KNOWLEDGE_COMMANDS:
        return knowledge_cli(args)
    from aib.cli import main  # noqa: E402
    return main(args)


if __name__ == "__main__":
    sys.exit(main_entry())
