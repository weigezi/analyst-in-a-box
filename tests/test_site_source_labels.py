"""The site's source label table has the three kinds the landing path records: user_confirmed, material, data_inferred.

Fictional data only. The labels are plain words; nothing here decides anything (the "to confirm" is part of the label text).
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site" / "vendor"))
sys.path.insert(0, str(ROOT / "site"))
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))

LABELS = {
    "user_confirmed": {"zh": "用户确认", "en": "confirmed by user"},
    "material": {"zh": "材料摘录", "en": "from materials"},
    "data_inferred": {"zh": "数据推断（待确认）", "en": "inferred from data (to confirm)"},
}


def _pm():
    return importlib.import_module("pages_more")


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("kind", sorted(LABELS))
def test_the_three_landing_kinds_have_a_label_in_both_languages(kind, lang):
    assert _pm().SOURCE_LABEL[lang][kind] == LABELS[kind][lang]


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("kind", sorted(LABELS))
def test_a_record_of_that_kind_is_shown_with_the_label_not_the_raw_key(kind, lang):
    shown = _pm().src_text({"kind": kind}, lang)
    assert shown == LABELS[kind][lang]
    assert kind not in shown


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_the_reference_is_still_appended_after_the_label(lang):
    ref = "资料第 2 页" if lang == "zh" else "file p. 2"
    shown = _pm().src_text({"kind": "material", "ref": ref}, lang)
    assert shown == (f"材料摘录（{ref}）" if lang == "zh" else f"from materials ({ref})")


def test_both_languages_hold_the_same_kinds():
    pm = _pm()
    assert set(pm.SOURCE_LABEL["zh"]) == set(pm.SOURCE_LABEL["en"])
