"""Commit 0 guard: understanding and legacy_golden fixtures stay bit-identical.

Understanding fixtures evaluate onboarding (入职) steps E0–E2
(intake / probe and questions / confirm and write the network). Do not call
this S2 or E10/E11/E12; after E2 the per-question flow remains P0–P5.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "fixtures" / "MANIFEST.sha256"
UNDERSTANDING = ROOT / "fixtures" / "understanding"
LEGACY = ROOT / "fixtures" / "legacy_golden"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _listed_files() -> dict[str, str]:
    """relpath -> sha256 from MANIFEST.sha256 (lines: '<sha256>  <relpath>')."""
    out = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, rel = line.partition("  ")
        if not rel:
            digest, _, rel = line.partition(" ")
        out[rel.strip()] = digest.strip()
    return out


def test_manifest_exists_and_covers_frozen_trees():
    assert MANIFEST.is_file(), "tests/fixtures/MANIFEST.sha256 must exist (commit 0)"
    listed = _listed_files()
    assert listed, "manifest is empty"
    for rel in listed:
        assert rel.startswith("understanding/") or rel.startswith("legacy_golden/"), rel
        assert (ROOT / "fixtures" / rel).is_file(), rel


def test_every_frozen_file_matches_manifest():
    listed = _listed_files()
    for rel, want in sorted(listed.items()):
        path = ROOT / "fixtures" / rel
        got = _sha256(path)
        assert got == want, f"{rel}: sha256 changed (commit 0 fixtures must stay frozen)"


def test_no_unlisted_files_under_frozen_trees():
    listed = set(_listed_files())
    on_disk = set()
    for tree in (UNDERSTANDING, LEGACY):
        for path in tree.rglob("*"):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            # generator helpers live under understanding/ but are part of the frozen set
            rel = str(path.relative_to(ROOT / "fixtures")).replace("\\", "/")
            on_disk.add(rel)
    assert on_disk == listed, (
        f"unlisted={sorted(on_disk - listed)} missing={sorted(listed - on_disk)}"
    )


def test_check_exploration_all_ten_pass():
    import sys

    sys.path.insert(0, str(UNDERSTANDING))
    import check_exploration  # noqa: E402

    problems = check_exploration.check_all(UNDERSTANDING)
    assert problems == [], problems


@pytest.mark.parametrize(
    "table_dir",
    sorted(p for p in UNDERSTANDING.iterdir() if p.is_dir() and (p / "expected.yaml").is_file()),
)
def test_expected_has_residual_and_industry_card(table_dir: Path):
    import yaml

    exp = yaml.safe_load((table_dir / "expected.yaml").read_text(encoding="utf-8"))
    assert "residual" in exp and "sets" in exp["residual"]
    for k in "ABCDE":
        assert k in exp["residual"]["sets"]
    assert "d_standalone" in exp["residual"]
    assert "layer0_dimension" in exp
    assert exp["layer0_dimension"] == exp["residual"]["layer0_dimension"]
    card = exp["industry_card"]
    assert card["pack_applies_only_after_user_select"] is True
    assert card["unset_means_no_pack"] is True
    assert "none / not sure" in card["options"]
    # suggested is at most one option or null
    assert card["suggested"] is None or card["suggested"] in card["options"]
