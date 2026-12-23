"""Judge review item 1: is_blank / seg_label show every non-empty string exactly as given.

Only None, NaN, the empty string and a whitespace-only string are blank. The word NULL (any case, with or
without spaces) is a real value that can be a real code, so it is never rewritten to the blank label, and it must
never share a name with the empty string. Fictional values only.
"""

from __future__ import annotations

import pytest

from aib.report import BLANK, is_blank, seg_label


class _World:
    entities: dict = {}

    @staticmethod
    def entity_for(dim, key):
        return None


@pytest.mark.parametrize("key", [None, float("nan"), "", " ", "   ", "\t", "\n "])
def test_blank_is_only_none_nan_empty_or_whitespace(key):
    assert is_blank(key) is True


@pytest.mark.parametrize("key", ["NULL", "null", "Null", " Null ", " NULL", "None", "N/A", "nil", "0", 0, "x"])
def test_every_other_value_is_not_blank(key):
    assert is_blank(key) is False


@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("key", ["NULL", "null", " Null ", "None", "N/A", "nil"])
def test_seg_label_prints_a_non_empty_string_exactly_as_given(key, lang):
    assert seg_label(None, _World(), "agent", key, lang) == key


@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("key", [None, float("nan"), "", "  "])
def test_seg_label_prints_the_blank_label_for_a_blank_key(key, lang):
    assert seg_label(None, _World(), "agent", key, lang) == BLANK[lang]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_null_and_the_empty_string_never_get_one_name(lang):
    names = [seg_label(None, _World(), "agent", key, lang) for key in ("NULL", "")]
    assert len(set(names)) == 2
    assert names[0] == "NULL" and names[1] == BLANK[lang]
