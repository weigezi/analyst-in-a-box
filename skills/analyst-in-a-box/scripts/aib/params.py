"""Parameters the AI gives on purpose. A script never fills one in for it.

A count the AI asks for (how many values to keep, how many rows to list) must be a positive whole number.
Anything else is an error that names the parameter and the value that came in, and the command line ends in
exit code 2 (cli._plain_error shows the sentence). Not giving the parameter at all is not an error here: each
caller says what happens then (for a list of values: every value is kept).
"""

from __future__ import annotations


class BadParam(ValueError):
    """A parameter the AI gave is not usable. str(exc) is one sentence naming the parameter and the value."""


def positive_int_or_none(name: str, value):
    """None stays None (not given). A positive whole number comes back as it is. Anything else raises BadParam.

    A bool is not a number here, and neither is 2.5 or the text "10": the error shows the value as it was given."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise BadParam(f"参数 {name} 收到 {value!r}，需要正整数")
    return value
