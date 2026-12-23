"""Card 2: cli.py no longer imports docs_gen or exposes the retired aib docs subcommand."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from aib import cli

CLI_PATH = Path(__file__).resolve().parents[1] / "skills" / "analyst-in-a-box" / "scripts" / "aib" / "cli.py"


def test_cli_does_not_import_docs_gen():
    src = CLI_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.name)
    assert "docs_gen" not in imported
    assert "docs_gen" not in src
    assert not hasattr(cli, "docs_gen")
    assert not hasattr(cli, "cmd_docs")


def test_cli_has_no_docs_subcommand(tmp_path, capsys):
    with pytest.raises(SystemExit) as ei:
        cli.main(["docs", "--workspace", str(tmp_path)])
    assert ei.value.code == 2
    err = capsys.readouterr().err
    assert "invalid choice: 'docs'" in err
