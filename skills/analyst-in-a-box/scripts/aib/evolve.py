"""Self-improvement for one person: each correction is written down and becomes a regression case.

A correction changes a workspace file (world.yaml, model.yaml or rules.yaml), is appended to
corrections.jsonl with the user's own words, and produces regressions/<id>.yaml: the run that prompted
it, plus what must be true from now on. `regress` re-runs every case; a failure means the skill
forgot something it was told.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import yaml

from .workspace import MODEL_BUCKETS, PROMOTE_SOURCE_BUCKETS, Workspace, is_new_route, window

KINDS = {"add_mechanism": "mechanisms", "add_event": "events", "add_action": "actions"}


class QuoteRequired(ValueError):
    error_id = "quote_required"

    def __init__(self):
        super().__init__("error: quote_required: a non-empty quote is required for this correction")


def _load(p: Path):
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


class _NoAliasDumper(yaml.SafeDumper):
    """YAML dumper that never emits anchors/aliases."""
    def ignore_aliases(self, data):
        return True


def _dump(p: Path, data):
    p.write_text(yaml.dump(data, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:32] or "item"


def _next_id(existing: set, prefix: str, hint: str) -> str:
    base = f"{prefix}_{_slug(hint)}"
    out, n = base, 2
    while out in existing:
        out, n = f"{base}_{n}", n + 1
    return out


def _hint(entry: dict) -> str:
    if entry.get("hint"):
        return entry["hint"]
    text = entry.get("claim") or entry.get("what") or entry.get("action") or "user"
    return text.get("en") or next(iter(text.values()), "user") if isinstance(text, dict) else str(text)


def _require_quote(correction: dict) -> str:
    quote = correction.get("quote")
    if quote is None or not str(quote).strip():
        raise QuoteRequired()
    return str(quote)


def _filter_values(val) -> frozenset:
    if val is None or val == "":
        return frozenset()
    if isinstance(val, (list, tuple, set)):
        return frozenset(val)
    return frozenset([val])


def _scope_filters(block) -> dict:
    out = {}
    for key, val in dict(block or {}).items():
        values = _filter_values(val)
        if values:
            out[key] = values
    return out


def _scope_content(entry: dict) -> tuple:
    """Content is include/exclude after defaults. Names and notes are not content."""
    include = entry["include"] if "include" in entry else {}
    exclude = entry["exclude"] if "exclude" in entry else {}
    return _scope_filters(include), _scope_filters(exclude)


def _guessed_scope(entry: dict, today: str, history=None) -> dict:
    out = dict(entry)
    out.setdefault("include", {})
    out.setdefault("exclude", {})
    out["source"] = {"kind": "inferred", "date": today}
    out["status"] = "proposed"
    if history:
        out["history"] = history
    else:
        out.pop("history", None)
    return out


def _confirmed_scope(entry: dict, quote: str, today: str, history=None) -> dict:
    out = dict(entry)
    out.setdefault("include", {})
    out.setdefault("exclude", {})
    out["source"] = {"kind": "user", "date": today, "quote": quote}
    out["status"] = "confirmed"
    if history:
        out["history"] = history
    return out


def _apply_new_route_scope(scopes: dict, sid: str, entry: dict, quote: str, today: str) -> dict:
    """New-route add_scope: confirmed only with a top-level quote and an explicit confirmed mark."""
    existing = scopes.get(sid) if isinstance(scopes.get(sid), dict) else None
    explicit_confirmed = entry.get("status") == "confirmed"
    explicit_proposed = entry.get("status") == "proposed"
    src = entry.get("source") if isinstance(entry.get("source"), dict) else {}
    explicit_inferred = src.get("kind") == "inferred"
    with_words = bool(str(quote).strip()) and explicit_confirmed
    history = list((existing or {}).get("history") or [])

    if with_words:
        stored = _confirmed_scope(entry, quote, today, history or None)
        scopes[sid] = stored
        return stored

    existing_confirmed = (
        existing is not None
        and existing.get("status") == "confirmed"
        and (existing.get("source") or {}).get("kind") == "user"
    )
    if existing_confirmed and (explicit_proposed or explicit_inferred):
        history = history + [{k: v for k, v in existing.items() if k != "history"}]
        stored = _guessed_scope(entry, today, history)
        scopes[sid] = stored
        return stored

    if existing_confirmed and not explicit_proposed and not explicit_inferred:
        if _scope_content(existing) == _scope_content({**entry, "include": entry.get("include", {}), "exclude": entry.get("exclude", {})}):
            stored = dict(existing)
            for key, val in entry.items():
                if key not in ("include", "exclude", "source", "status", "history"):
                    stored[key] = val
            scopes[sid] = stored
            return stored
        history = history + [{k: v for k, v in existing.items() if k != "history"}]
        stored = _guessed_scope(entry, today, history)
        scopes[sid] = stored
        return stored

    stored = _guessed_scope(entry, today, history or None)
    scopes[sid] = stored
    return stored


def _find_bucket_entry(world: dict, model: dict, bucket: str, item_id: str):
    """Locate an entry in world.yaml or model.yaml for the new/legacy buckets."""
    if bucket in MODEL_BUCKETS or bucket in ("families", "decompositions", "scopes"):
        block = (model or {}).get(bucket)
        if isinstance(block, dict):
            if item_id in block:
                return "model", block, block[item_id], True
            # list-shaped
        if isinstance(block, list):
            for i, x in enumerate(block):
                if isinstance(x, dict) and x.get("id") == item_id:
                    return "model", block, x, False
        raise KeyError(bucket)
    block = (world or {}).get(bucket)
    if block is None:
        raise KeyError(bucket)
    if isinstance(block, list):
        for x in block:
            if isinstance(x, dict) and x.get("id") == item_id:
                return "world", block, x, False
    raise KeyError(item_id)


def apply(ws_root, correction: dict, today: dt.date | None = None) -> dict:
    """Apply one correction. Returns {'correction': ..., 'regression': path}."""
    root = Path(ws_root)
    today = today or dt.date.today()
    kind = correction["type"]
    quote = _require_quote(correction)
    source = {"kind": "user", "date": today.isoformat(), "quote": quote}
    world_p, model_p, rules_p = root / "world.yaml", root / "model.yaml", root / "rules.yaml"
    expect = []

    if kind in KINDS:
        world = _load(world_p)
        bucket = world.setdefault(KINDS[kind], [])
        entry = dict(correction["entry"])
        prefix = {"add_mechanism": "mech", "add_event": "ev", "add_action": "act"}[kind]
        entry["id"] = entry.get("id") or _next_id({x["id"] for x in bucket}, prefix, _hint(entry))
        entry.pop("hint", None)
        # The user's own words are confirmed at once. Anything found elsewhere (a news link, a document)
        # keeps the source and status the caller gives it, normally "proposed", until the user confirms.
        entry["source"] = entry.get("source") or source
        entry["status"] = entry.get("status") or ("confirmed" if entry["source"].get("kind") == "user" else "proposed")
        bucket.append(entry)
        _dump(world_p, world)
        target = entry["id"]
        if kind == "add_action":
            expect.append({"actions_include": target})
        elif correction.get("slot"):
            expect.append({"slot": correction["slot"], "cites": target})
    elif kind == "add_alias":
        world = _load(world_p)
        ent = next(e for e in world["entities"] if e["id"] == correction["entity"])
        ent.setdefault("aliases", []).append(correction["alias"])
        ent.setdefault("alias_sources", []).append({**source, "alias": correction["alias"]})
        _dump(world_p, world)
        target = correction["entity"]
        expect.append({"alias": correction["alias"], "dimension": ent.get("dimension"), "resolves_to": target})
    elif kind == "add_scope":
        model = _load(model_p)
        scopes = model.setdefault("scopes", {})
        entry = dict(correction["entry"])
        sid = entry.pop("id", None) or _next_id(set(scopes), "scope", _hint(entry))
        entry.pop("hint", None)
        if is_new_route(root):
            entry = _apply_new_route_scope(scopes, sid, entry, quote, today.isoformat())
        else:
            entry.setdefault("include", {})
            entry.setdefault("exclude", {})
            entry["source"] = entry.get("source") or source
            entry["status"] = entry.get("status") or "confirmed"
            scopes[sid] = entry
        _dump(model_p, model)
        target = sid
        run_cfg = correction.get("run") or {}
        expect.append({"scope_resolves_to_same_rows": {
            "id": sid,
            "include": dict(entry.get("include") or {}),
            "exclude": dict(entry.get("exclude") or {}),
            "metric": run_cfg.get("metric"),
            "current": run_cfg.get("current"),
            "base": run_cfg.get("base"),
        }})
    elif kind == "set_priority":
        model = _load(model_p)
        pr = model.setdefault("priorities", {}).setdefault(correction["metric"], {})
        pr["order"] = list(correction["order"])
        pr["source"], pr["status"] = source, "confirmed"
        _dump(model_p, model)
        target = correction["metric"]
        expect.append({"first_cut": correction["order"][0]})
    elif kind == "set_param":
        rules = _load(rules_p)
        prm = rules.setdefault("params", {}).setdefault(correction["name"], {})
        prm["value"], prm["source"], prm["status"] = correction["value"], source, "confirmed"
        _dump(rules_p, rules)
        target = correction["name"]
        expect.append({"param": correction["name"], "equals": correction["value"]})
    elif kind in ("confirm", "retire"):
        from . import findings as findings_mod

        world, model = _load(world_p), _load(model_p)
        bucket_name = correction["bucket"]
        where, block, entry, is_map = _find_bucket_entry(world, model, bucket_name, correction["id"])
        entry["status"] = "confirmed" if kind == "confirm" else "retired"
        entry.setdefault("history", []).append({**source, "change": kind, "reason": correction.get("reason", "")})
        # New buckets: confirm also promotes source to user+quote. Legacy world buckets: status only.
        if kind == "confirm" and bucket_name in PROMOTE_SOURCE_BUCKETS:
            prev = entry.get("source")
            if prev:
                entry["history"].append({"previous_source": prev})
            entry["source"] = {"kind": "user", "date": today.isoformat(), "quote": quote}
        if kind == "confirm" and bucket_name == "candidates" and correction.get("family"):
            findings_mod.promote_candidate_dimension(root, entry, str(correction["family"]))
        if kind == "retire" and bucket_name == "candidates":
            findings_mod.undo_candidate_promotion(root, entry)
        if where == "model":
            _dump(model_p, model)
        else:
            _dump(world_p, world)
        target = correction["id"]
        expect.append({"status_of": target, "equals": entry["status"]})
        if kind == "retire" and correction.get("slot"):
            expect.append({"slot": correction["slot"], "not_cites": target})
    elif kind == "confirm_metric":
        from .metric_def import apply_metric_definition
        metric = correction["metric"]
        answers = correction.get("answers") or {}
        if correction.get("denominator") and f"metric:{metric}:denominator" not in answers:
            answers = {**answers, f"metric:{metric}:denominator": correction["denominator"],
                       f"metric:{metric}:confirm_formula": "yes"}
        applied = apply_metric_definition(root, metric, answers, quote, today=today.isoformat())
        target = metric
        expect.append({"status_of": metric, "equals": "confirmed"})
        if applied.get("denominator"):
            expect.append({"metric_denominator": {"metric": metric, "equals": applied["denominator"]}})
    else:
        raise ValueError(f"unknown correction type {kind}")

    record = {"at": dt.datetime.now().isoformat(timespec="seconds"), "date": today.isoformat(), "type": kind,
              "target": target, "quote": correction.get("quote", ""), "run": correction.get("run")}
    with open(root / "corrections.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    reg_dir = root / "regressions"
    reg_dir.mkdir(exist_ok=True)
    case_id = f"{today.isoformat()}_{_slug(target)}"
    case = {"id": case_id, "from_correction": {"type": kind, "target": target, "quote": correction.get("quote", "")},
            "run": correction.get("run"), "expect": expect}
    path = reg_dir / f"{case_id}.yaml"
    _dump(path, case)
    return {"correction": record, "regression": str(path), "target": target}


def check(ws: Workspace, state: dict | None, expectation: dict) -> tuple[bool, str]:
    e = expectation
    if "slot" in e:
        slot = next((x for x in state["slots"] if x["id"] == e["slot"]), None)
        if slot is None:
            return False, f"slot {e['slot']} not found in run"
        ids = [c["id"] for c in slot["citations"]]
        if "cites" in e:
            return (e["cites"] in ids), f"{e['slot']} cites {ids}"
        if "not_cites" in e:
            return (e["not_cites"] not in ids), f"{e['slot']} cites {ids}"
    if "first_cut" in e:
        got = state["cuts"][0]["dimension"] if state["cuts"] else None
        return got == e["first_cut"], f"first cut {got}"
    if "actions_include" in e:
        return e["actions_include"] in state["actions"], f"actions {state['actions']}"
    if "param" in e:
        got = ws.params.get(e["param"], {}).get("value")
        return got == e["equals"], f"{e['param']} = {got}"
    if "status_of" in e:
        got = None
        for k in ("mechanisms", "events", "actions", "candidates", "findings"):
            got = next((x.get("status") for x in ws.world.get(k, []) if x.get("id") == e["status_of"]), None)
            if got is not None:
                break
        if got is None:
            metrics = ws.model.get("metrics") or {}
            if e["status_of"] in metrics:
                got = metrics[e["status_of"]].get("status")
        if got is None:
            for mb in ("families", "decompositions", "scopes"):
                block = ws.model.get(mb) or {}
                if isinstance(block, dict) and e["status_of"] in block:
                    got = block[e["status_of"]].get("status")
                    break
        return got == e["equals"], f"status {got}"
    if "metric_denominator" in e:
        spec = e["metric_denominator"]
        got = (ws.metrics.get(spec["metric"]) or {}).get("denominator")
        return got == spec["equals"], f"denominator {got}"
    if "alias" in e:
        from .explain import World
        got = World(ws).entity_for(e["dimension"], e["alias"])
        return got == e["resolves_to"], f"alias resolves to {got}"
    if "scope_resolves_to_same_rows" in e:
        spec = e["scope_resolves_to_same_rows"]
        metric = spec.get("metric")
        if not metric or metric not in ws.metrics:
            return False, f"metric {metric!r} missing for scope check"
        sc = ws.scope(spec["id"])
        inc_s, exc_s = dict(sc.get("include") or {}), dict(sc.get("exclude") or {})
        inc_e, exc_e = dict(spec.get("include") or {}), dict(spec.get("exclude") or {})
        if inc_s != inc_e or exc_s != exc_e:
            return False, f"stored scope {inc_s}/{exc_s} != expected {inc_e}/{exc_e}"

        def rows(w_cfg, include, exclude):
            w = window(*w_cfg) if isinstance(w_cfg, (list, tuple)) else w
            measure = ws.metrics[metric]["measure"]
            prev = ws.run_exclude
            try:
                ws.run_exclude = dict(exclude)
                n, _ = ws.group_size(measure, w, filters=include)
                return n
            finally:
                ws.run_exclude = prev

        cur, base = spec.get("current"), spec.get("base")
        if not cur or not base:
            return False, "scope check needs current and base windows"
        for w in (cur, base):
            if rows(w, inc_s, exc_s) != rows(w, inc_e, exc_e):
                return False, f"row count mismatch in window {w}"
        return True, "scope resolves to same rows"
    return False, f"unknown expectation {e}"


def regress(ws_root) -> list[dict]:
    """Re-run every regression case. Returns one row per expectation."""
    from .run import run
    ws = Workspace(ws_root)
    out = []
    for path in sorted((Path(ws_root) / "regressions").glob("*.yaml")):
        case = _load(path)
        run_cfg = dict(case["run"]) if case.get("run") else None
        if run_cfg is not None:
            run_cfg = {**run_cfg, "gate": "regress"}
        state = run(ws, run_cfg, write=False, gate_caller="regress") if run_cfg else None
        for e in case.get("expect", []):
            needs_run = any(k in e for k in ("slot", "first_cut", "actions_include"))
            if needs_run and state is None:
                out.append({"case": case["id"], "expect": e, "pass": False, "detail": "case has no run to replay"})
                continue
            ok, detail = check(ws, state, e)
            out.append({"case": case["id"], "expect": e, "pass": ok, "detail": detail})
    return out
