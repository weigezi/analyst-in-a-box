"""Generate frozen baseline outputs for test_27 and test_28.

The source directory must be the 1dbea6b4 tree (or its skills package).
This script never runs the current checkout's analysis code.

Usage:
  uv run --frozen python tests/make_new_route_recalc_baseline.py \\
      --source /path/to/1dbea6b4 --out tests/fixtures/new_route_recalc
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASE_SHA = "1dbea6b42a5b64deeac575efac5bf2da2eb9893f"
CREATED_MARK = "CREATED_AT"


def _scripts_dir(source: Path) -> Path:
    source = source.resolve()
    candidates = [
        source / "skills" / "analyst-in-a-box" / "scripts",
        source / "scripts",
        source,
    ]
    for cand in candidates:
        if (cand / "aib" / "run.py").is_file():
            return cand
    raise SystemExit(f"no aib/run.py under {source}")


def _refuse_current_engine(scripts: Path) -> None:
    if (scripts / "aib" / "recalc.py").is_file():
        raise SystemExit(
            "source contains aib/recalc.py; fixtures must be generated from "
            f"{BASE_SHA} skills, not from the new head"
        )


def _baseline_env(scripts: Path) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(scripts)
    return env


def _run_baseline(env: dict, ws: Path, out: Path, config: dict) -> None:
    payload = json.dumps({"ws": str(ws), "out": str(out), "config": config})
    script = (
        "import json,sys\n"
        "from aib.run import run\n"
        "p=json.loads(sys.argv[1])\n"
        "run(p['ws'], p['config'], out_dir=p['out'])\n"
    )
    subprocess.check_call([sys.executable, "-c", script, payload], env=env, cwd=str(REPO))


def _followup_baseline(env: dict, ws: Path, parent: Path, out: Path, slot: str) -> dict:
    payload = json.dumps({
        "ws": str(ws), "parent": str(parent), "out": str(out),
        "slot": slot, "dimensions": None,
    })
    script = (
        "import json,sys\n"
        "from aib.followup import config\n"
        "from aib.run import run\n"
        "p=json.loads(sys.argv[1])\n"
        "cfg=config(p['parent'], p['slot'], p['dimensions'])\n"
        "run(p['ws'], cfg, out_dir=p['out'])\n"
        "print(json.dumps(cfg, default=str))\n"
    )
    raw = subprocess.check_output([sys.executable, "-c", script, payload], env=env, cwd=str(REPO))
    return json.loads(raw.decode("utf-8"))


def _slot_id(rec: dict, dimension: str) -> str:
    for slot in rec.get("slots") or []:
        if slot.get("dimension") == dimension:
            return slot["id"]
    raise SystemExit(f"no slot {dimension} in baseline parent record")


def _write_record_fixture(src: Path, dest: Path) -> None:
    rec = json.loads(src.read_text(encoding="utf-8"))
    rec.pop("created_at", None)
    dest.write_text(
        json.dumps(rec, ensure_ascii=False, indent=1, allow_nan=False, default=str) + "\n",
        encoding="utf-8",
    )


def _write_html_fixture(src: Path, dest: Path, created: str | None) -> None:
    text = src.read_text(encoding="utf-8")
    if created:
        text = text.replace(created, CREATED_MARK)
    dest.write_text(text, encoding="utf-8")


def _freeze_run(src_out: Path, dest: Path, *, html: bool, record: bool) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    rec = json.loads((src_out / "record.json").read_text(encoding="utf-8"))
    created = rec.get("created_at")
    for name in ("report.zh.md", "report.en.md"):
        (dest / name.replace(".md", ".txt")).write_bytes((src_out / name).read_bytes())
    if html:
        for name in ("report.zh.html", "report.en.html"):
            _write_html_fixture(src_out / name, dest / name, created)
    if record:
        _write_record_fixture(src_out / "record.json", dest / "record.json")


def generate(source: Path, out: Path) -> None:
    scripts = _scripts_dir(source)
    _refuse_current_engine(scripts)
    sys.path.insert(0, str(REPO / "tests"))
    sys.path.insert(0, str(REPO / "skills" / "analyst-in-a-box" / "scripts"))
    import test_new_route_recalc as t

    env = _baseline_env(scripts)
    if out.exists():
        for child in sorted(out.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
    out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="aib-baseline-") as tmp:
        tmp_path = Path(tmp)
        root27 = t._write_ws(tmp_path / "ws27", new_route=False)
        t._write_model_scope(root27, "west_only", {
            "include": {"region": "west"}, "exclude": {},
            "source": {"kind": "user", "date": t.TODAY.isoformat(), "quote": t.CONFIRM_QUOTE},
            "status": "confirmed",
        })
        cfg = t._cfg(scope="west_only", filters={"channel": "app"}, question="amount", id="old27")
        parent_cfg = t._cfg(scope="west_only", filters={"channel": "app"}, id="old27p")
        _run_baseline(env, root27, tmp_path / "old27", cfg)
        _run_baseline(env, root27, tmp_path / "old27p", parent_cfg)
        parent = json.loads((tmp_path / "old27p" / "record.json").read_text(encoding="utf-8"))
        slot = _slot_id(parent, "kind")
        follow_cfg = _followup_baseline(env, root27, tmp_path / "old27p", tmp_path / "old27f", slot)

        root28 = t._write_ws(tmp_path / "ws28", new_route=True)
        _run_baseline(env, root28, tmp_path / "s28", t._cfg(id="s28"))

        _freeze_run(tmp_path / "old27", out / "old27", html=True, record=True)
        follow_dest = out / "old27_followup"
        _freeze_run(tmp_path / "old27f", follow_dest, html=True, record=True)
        (follow_dest / "config.json").write_text(
            json.dumps(follow_cfg, ensure_ascii=False, indent=1, default=str) + "\n",
            encoding="utf-8",
        )
        (follow_dest / "slot.txt").write_text(slot + "\n", encoding="utf-8")
        _freeze_run(tmp_path / "s28", out / "s28", html=False, record=False)

    manifest = {
        "base_sha": BASE_SHA,
        "normalization": {
            "report.md": "stored byte-for-byte; tests compare bytes",
            "report.html": "created_at replaced with CREATED_AT, same as the tests",
            "record.json": "created_at removed, same as the tests",
            "followup config": "stored as JSON; tests compare the parsed object",
        },
    }
    (out / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="1dbea6b4 source tree or skills package")
    parser.add_argument("--out", required=True, type=Path, help="fixture output directory")
    args = parser.parse_args()
    generate(args.source, args.out)


if __name__ == "__main__":
    main()
