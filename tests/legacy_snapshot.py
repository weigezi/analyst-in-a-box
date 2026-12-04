"""Frozen legacy golden snapshots: first cut, slot ids, cut order, rounded numbers."""


def snapshot(s, ws=None):
    first = next((n["first_cut"] for n in s.get("notes", []) if isinstance(n, dict) and "first_cut" in n), None)
    if first is None and s.get("cuts"):
        first = {"dimension": s["cuts"][0]["dimension"], "rule": None}
    cuts_order = [
        {"dimension": c["dimension"], "role": c.get("role"), "top1": c.get("result", {}).get("top1_key")}
        for c in s.get("cuts", [])
    ]
    slot_ids = [x["id"] for x in s.get("slots", [])]
    numbers = {}
    q = s.get("qualify") or {}
    for k in ("total_base", "total_cur", "delta", "robust_z"):
        if k in q and q[k] is not None:
            numbers[k] = round(float(q[k]), 6) if isinstance(q[k], (int, float)) else q[k]
    if s.get("cuts"):
        r = s["cuts"][0].get("result") or {}
        for k in ("top1_key", "top1_abs_share", "top2_cum_abs_share"):
            if k in r and r[k] is not None:
                numbers[f"cut0_{k}"] = round(float(r[k]), 6) if isinstance(r[k], (int, float)) else r[k]
    return {
        "blocked": bool(s.get("blocked")),
        "first_cut": first,
        "cuts_order": cuts_order,
        "slot_ids": slot_ids,
        "numbers": numbers,
    }