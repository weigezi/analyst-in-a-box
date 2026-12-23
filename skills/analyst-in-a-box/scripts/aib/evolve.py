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

from .workspace import MODEL_BUCKETS, Workspace, window

KINDS = {"add_mechanism": "mechanisms", "add_event": "events", "add_action": "actions"}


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


def _quote_or_empty(correction: dict) -> str:
    """Missing or blank quote is stored as empty — never raises."""
    quote = correction.get("quote")
    if quote is None or not str(quote).strip():
        return ""
    return str(quote)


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


# Wanted checks that regress cannot replay today (see _pending). Everything written to `expect` must be runnable by check().
NO_METHOD_RUN_STATE = "needs a check method: this check was bound to the retired run state machine, regress cannot replay it"
NO_METHOD_SCOPE_RUN = "needs a check method: the correction carried no run (metric, current and base windows) to replay the scope on"


def _has_explicit_answer(answers) -> bool:
    """True when a human gave at least one answer that is not None or blank. The words of the answer are not judged here."""
    if not isinstance(answers, dict):
        return False
    return any(v is not None and not (isinstance(v, str) and not v.strip()) for v in answers.values())


def _is_window(w) -> bool:
    """A window is a [start, end] pair of ISO dates."""
    if not isinstance(w, (list, tuple)) or len(w) != 2:
        return False
    try:
        window(*w)
    except (ValueError, TypeError):
        return False
    return True


NO_WINDOW_PAIR = ("not written as a regression: run.current and run.base must each be a [start, end] pair of dates; "
                  "this window was not one, so the check could not be replayed")


def _pending(wanted: dict, why: str, status: str = "needs_check_method") -> dict:
    """A check the user's correction calls for but regress cannot run. Written beside the expectations, not in them:
    it is not a regression and never passes or fails; it waits until a check method exists for it."""
    return {"status": status, "wanted": wanted, "why": why}


def apply(ws_root, correction: dict, today: dt.date | None = None) -> dict:
    """Apply one correction. Returns {'correction': ..., 'regression': path}."""
    root = Path(ws_root)
    today = today or dt.date.today()
    kind = correction["type"]
    quote = _quote_or_empty(correction)
    source = {"kind": "user", "date": today.isoformat(), "quote": quote}
    world_p, model_p, rules_p = root / "world.yaml", root / "model.yaml", root / "rules.yaml"
    unanswered = None  # set when a confirm_metric came with no explicit human answer
    expect = []
    pending = []  # wanted checks that regress has no method to run; kept apart from expect, never counted as a regression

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
            pending.append(_pending({"actions_include": target}, NO_METHOD_RUN_STATE))
        elif correction.get("slot"):
            pending.append(_pending({"slot": correction["slot"], "cites": target}, NO_METHOD_RUN_STATE))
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
        entry.setdefault("include", {})
        entry.setdefault("exclude", {})
        entry["source"] = entry.get("source") or source
        entry["status"] = entry.get("status") or "confirmed"
        scopes[sid] = entry
        _dump(model_p, model)
        target = sid
        run_cfg = correction.get("run") or {}
        scope_check = {"scope_resolves_to_same_rows": {
            "id": sid,
            "include": dict(entry.get("include") or {}),
            "exclude": dict(entry.get("exclude") or {}),
            "metric": run_cfg.get("metric"),
            "current": run_cfg.get("current"),
            "base": run_cfg.get("base"),
        }}
        if run_cfg.get("metric") and run_cfg.get("current") and run_cfg.get("base"):
            if _is_window(run_cfg["current"]) and _is_window(run_cfg["base"]):
                expect.append(scope_check)
            else:  # a string or a dict here would crash regress later; it is reported as a wanted check instead
                pending.append(_pending(scope_check, NO_WINDOW_PAIR, status="needs_window_pair"))
        else:  # without the metric and both windows this check could only ever fail, so it is not written as a regression
            pending.append(_pending(scope_check, NO_METHOD_SCOPE_RUN))
    elif kind == "set_priority":
        model = _load(model_p)
        pr = model.setdefault("priorities", {}).setdefault(correction["metric"], {})
        pr["order"] = list(correction["order"])
        # Faithful input: keep caller source/status when given; do not force confirmed.
        if "source" in correction:
            pr["source"] = correction["source"]
        else:
            pr["source"] = source
        pr["status"] = correction.get("status") or pr.get("status") or "proposed"
        _dump(model_p, model)
        target = correction["metric"]
    elif kind == "set_param":
        rules = _load(rules_p)
        prm = rules.setdefault("params", {}).setdefault(correction["name"], {})
        prm["value"] = correction["value"]
        if "source" in correction:
            prm["source"] = correction["source"]
        else:
            prm["source"] = source
        prm["status"] = correction.get("status") or prm.get("status") or "proposed"
        _dump(rules_p, rules)
        target = correction["name"]
        expect.append({"param": correction["name"], "equals": correction["value"]})
    elif kind in ("confirm", "retire"):
        world, model = _load(world_p), _load(model_p)
        bucket_name = correction["bucket"]
        where, block, entry, is_map = _find_bucket_entry(world, model, bucket_name, correction["id"])
        if kind == "confirm":
            if "answer" in correction:
                entry["answer"] = correction["answer"]
            entry["status"] = correction.get("status")
        else:
            entry["status"] = "retired"
        entry.setdefault("history", []).append({**source, "change": kind, "reason": correction.get("reason", "")})
        if where == "model":
            _dump(model_p, model)
        else:
            _dump(world_p, world)
        target = correction["id"]
        if entry["status"] is not None:  # no status given: nothing to replay, so no expectation is written
            expect.append({"status_of": target, "equals": entry["status"]})
        if kind == "retire" and correction.get("slot"):
            pending.append(_pending({"slot": correction["slot"], "not_cites": target}, NO_METHOD_RUN_STATE))
    elif kind == "confirm_metric":
        from .metric_def import apply_metric_definition
        metric = correction["metric"]
        answers = correction.get("answers") or {}
        target = metric
        if not _has_explicit_answer(answers):
            # Calling confirm_metric is not a confirmation. Without a human's non-blank answer the metric stays as it was
            # (not confirmed), nothing is applied, not even a denominator the caller passed, and no expectation is written.
            unanswered = {"metric_confirmed": False,
                          "reason": "not confirmed: no explicit answer was given, the metric definition is unchanged"}
        else:
            if correction.get("denominator") and f"metric:{metric}:denominator" not in answers:
                # Only what the caller gave. No confirmation answer is invented here: empty means not confirmed.
                answers = {**answers, f"metric:{metric}:denominator": correction["denominator"]}
            applied = apply_metric_definition(root, metric, answers, quote, today=today.isoformat())
            expected_status = correction.get("status") if "status" in correction else applied.get("status")
            if expected_status is not None:  # no status given: nothing to replay, so no expectation is written
                expect.append({"status_of": metric, "equals": expected_status})
            if applied.get("denominator"):
                expect.append({"metric_denominator": {"metric": metric, "equals": applied["denominator"]}})
    else:
        raise ValueError(f"unknown correction type {kind}")

    record = {"at": dt.datetime.now().isoformat(timespec="seconds"), "date": today.isoformat(), "type": kind,
              "target": target, "quote": correction.get("quote", ""), "run": correction.get("run")}
    if unanswered:
        record["metric_confirmed"] = False
    with open(root / "corrections.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    reg_dir = root / "regressions"
    reg_dir.mkdir(exist_ok=True)
    case_id = f"{today.isoformat()}_{_slug(target)}"
    case = {"id": case_id, "from_correction": {"type": kind, "target": target, "quote": correction.get("quote", "")},
            "run": correction.get("run"), "expect": expect}
    if pending:
        case["pending_checks"] = pending
    path = reg_dir / f"{case_id}.yaml"
    _dump(path, case)
    return {"correction": record, "regression": str(path), "target": target, "pending_checks": pending, **(unanswered or {})}


def check(ws: Workspace, state: dict | None, expectation: dict) -> tuple[bool | None, str]:
    e = expectation
    # Card 2: slot / first_cut / actions_include bound to the retired run state machine are not executed (never pass).
    if "slot" in e or "first_cut" in e or "actions_include" in e:
        return None, "not_run: retired run-state expectation"
    if "param" in e:
        got = ws.params.get(e["param"], {}).get("value")
        return got == e["equals"], f"{e['param']} = {got}"
    if "status_of" in e:
        got = None
        for k in ("mechanisms", "events", "actions", "findings"):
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
            w = window(*w_cfg)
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
        if not (_is_window(cur) and _is_window(base)):
            return None, "not_run: current and base must each be a [start, end] pair of dates"
        for w in (cur, base):
            if rows(w, inc_s, exc_s) != rows(w, inc_e, exc_e):
                return False, f"row count mismatch in window {w}"
        return True, "scope resolves to same rows"
    return False, f"unknown expectation {e}"


def pending_checks(ws_root) -> list[dict]:
    """Every check waiting for a check method, across all regression cases. They are not expectations and are not
    counted by regress; they are listed so they stay visible."""
    out = []
    for path in sorted((Path(ws_root) / "regressions").glob("*.yaml")):
        case = _load(path)
        for p in case.get("pending_checks") or []:
            out.append({"case": case.get("id"), **p})
    return out


def regress(ws_root) -> list[dict]:
    """Replay regression expectations that do not need the retired run state machine."""
    ws = Workspace(ws_root)
    out = []
    for path in sorted((Path(ws_root) / "regressions").glob("*.yaml")):
        case = _load(path)
        for e in case.get("expect", []):
            ok, detail = check(ws, None, e)
            status = "not_run" if ok is None else ("pass" if ok else "fail")
            out.append({"case": case["id"], "expect": e, "pass": bool(ok), "status": status, "detail": detail})
    return out
