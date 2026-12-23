"""Retired: decision-table judging is offline (card 2).

`validate` returns no problems so transitional callers (e.g. workspace rules listing)
do not block. `evaluate` refuses to produce drill/stop/verdict conclusions.
"""

from __future__ import annotations


class JudgeRetired(RuntimeError):
    """Raised when code still asks the retired decision-table engine to judge."""


def gather_inputs(table, results):
    return {}


def evaluate(table, results, params):
    raise JudgeRetired("judge.evaluate retired; decision tables removed (card 2)")


def validate(table, params):
    """No longer enforces param sources or field whitelists."""
    return []
