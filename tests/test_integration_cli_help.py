"""Integration check: aib --help and every subcommand --help exit 0; aib.cli & aib.run import cleanly."""

from __future__ import annotations

import pytest

from aib import cli, run

SUBCOMMANDS = (
    "init",
    "confirm",
    "explore",
    "confirm-card",
    "propose",
    "formation",
    "check",
    "draw",
    "correct",
    "regress",
    "coverage",
    "note",
    "network",
    "calc",
)


def test_import_cli_and_run_cleanly():
    assert cli is not None
    assert run is not None


def test_root_help_exits_zero():
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0


@pytest.mark.parametrize("sub", SUBCOMMANDS)
def test_subcommand_help_exits_zero(sub):
    with pytest.raises(SystemExit) as exc:
        cli.main([sub, "--help"])
    assert exc.value.code == 0
