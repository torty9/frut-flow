#!/usr/bin/env python3
"""Compare two run_bench JSON files; exit 1 on a regression beyond noise.

    compare.py BEFORE.json AFTER.json
    compare.py --calibrate RUN1.json RUN2.json   # two identical runs -> noise.json

Exit 0: no regression. 1: regression. 2: nothing comparable.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

BENCH = Path(__file__).resolve().parent
NOISE = BENCH / "noise.json"

# relative band floors and absolute floors per class of metric
REL_FLOOR = {"p50": 0.10, "p95": 0.20, "cold": 0.25, "memory": 0.05, "paste": 1.0}
ABS_FLOOR = {"p50": 0.015, "p95": 0.040, "cold": 0.10, "memory": 50.0, "paste": 0.005}
HIGHER_IS_BETTER = {"name_recall_raw", "name_recall_final", "fix_rate", "clips_better_share"}
ACCURACY = ("wer_raw", "wer_raw_vs_ideal", "wer_final", "name_recall_raw",
            "name_recall_final", "harm_rate", "fix_rate", "clips_worse_share",
            "clips_better_share", "first_word_err_raw", "first_word_err_final",
            "last_word_err_raw", "last_word_err_final", "cap_errors_raw",
            "cap_errors_final", "end_errors_raw", "end_errors_final")


def metrics_of(res: dict) -> dict:
    """{name: (value, class, group)}; group decides whether two runs may be compared."""
    out = {}
    for s, buckets in res["speed"].items():
        for b, stages in buckets.items():
            for stage, v in stages.items():
                if stage == "n":
                    continue
                for q in ("p50", "p95"):
                    # one-pass xlong numbers are too thin for a p95
                    if not (b == "xlong" and q == "p95"):
                        out[f"speed.{s}.{b}.{stage}.{q}"] = (v[q], q, f"speed:{s}")
    for k, v in (res.get("cold") or {}).items():
        if k != "n" and not k.endswith("_max"):
            out[f"cold.{k}"] = (v, "cold", "speed:synthetic")
    for k, v in res["memory"].items():
        if k == "ru_maxrss_mb":
            continue        # swings 25% between identical runs; footprint is the measure
        out[f"memory.{k}"] = (v, "memory", "memory")
    out["paste.p50"] = (res["paste"]["p50"], "paste", "any")
    for s, acc in res["accuracy"].items():
        for scope, a in [("overall", acc["overall"]), *acc["by_variant"].items()]:
            for k in ACCURACY:
                out[f"accuracy.{s}.{scope}.{k}"] = (a[k], "accuracy", f"accuracy:{s}")
    return out


def comparable(a: dict, b: dict) -> "tuple[set, list]":
    ok, notes = {"any"}, []
    for s in sorted(set(a["fingerprints"]) | set(b["fingerprints"])):
        if a["fingerprints"].get(s) != b["fingerprints"].get(s):
            notes.append(f"{s}: the two runs used different clips; not compared")
            continue
        ok.add(f"accuracy:{s}")
        if a["meta"]["mode"] != b["meta"]["mode"] or a["meta"]["repeats"] != b["meta"]["repeats"]:
            notes.append(f"{s}: different mode/repeats; speed not compared")
        else:
            ok.add(f"speed:{s}")
    # memory depends on which sets were loaded, so it needs the very same clips
    if a["fingerprints"] == b["fingerprints"] and a["meta"]["mode"] == b["meta"]["mode"]:
        ok.add("memory")
    return ok, notes


def calibrate(a: dict, b: dict) -> dict:
    """Band per class = 1.5 x the 90th percentile of the relative differences
    between two identical runs, never below the floor."""
    ma, mb = metrics_of(a), metrics_of(b)
    ok, _ = comparable(a, b)
    rel: dict = {k: [] for k in REL_FLOOR}
    accuracy_diffs = []
    for name, (va, cls, group) in ma.items():
        if name not in mb or group not in ok:
            continue
        vb = mb[name][0]
        if cls == "accuracy":
            accuracy_diffs.append(abs(va - vb))
        elif max(va, vb) > ABS_FLOOR[cls]:
            rel[cls].append(abs(va - vb) / max(min(va, vb), 1e-9))
    band, observed = {}, {}
    for cls, vals in rel.items():
        vals.sort()
        p90 = vals[int(0.9 * (len(vals) - 1))] if vals else 0.0
        observed[cls] = {"p90": p90, "max": vals[-1] if vals else 0.0, "n": len(vals)}
        band[cls] = max(REL_FLOOR[cls], 1.5 * p90)
    return {"band": band, "observed": observed,
            "accuracy_max_abs_diff": max(accuracy_diffs, default=0.0)}


def compare(a: dict, b: dict, noise: dict) -> "tuple[list, int]":
    """(rows (name, before, after, verdict), number of metrics compared)."""
    ma, mb = metrics_of(a), metrics_of(b)
    ok, _ = comparable(a, b)
    rows, n = [], 0
    for name, (va, cls, group) in ma.items():
        if name not in mb or group not in ok:
            continue
        n += 1
        vb = mb[name][0]
        if cls == "accuracy":
            tol = noise.get("accuracy_max_abs_diff", 0.0) * 2 + 1e-9
        else:
            tol = max(ABS_FLOOR[cls], va * noise.get("band", REL_FLOOR).get(cls, REL_FLOOR[cls]))
        delta = vb - va
        if abs(delta) <= tol:
            continue
        worse = delta < 0 if name.rsplit(".", 1)[-1] in HIGHER_IS_BETTER else delta > 0
        rows.append((name, va, vb, "REGRESSION" if worse else "better"))
    return rows, n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("before", type=Path)
    ap.add_argument("after", type=Path)
    ap.add_argument("--calibrate", action="store_true", help="write noise.json")
    ap.add_argument("--noise", type=Path, default=NOISE)
    args = ap.parse_args(argv)
    a, b = (json.loads(p.read_text("utf-8")) for p in (args.before, args.after))
    if args.calibrate:
        cal = calibrate(a, b)
        args.noise.write_text(json.dumps(cal, indent=1) + "\n", "utf-8")
        print(json.dumps(cal, indent=1))
        return 0
    noise = json.loads(args.noise.read_text("utf-8")) if args.noise.is_file() else {}
    rows, n = compare(a, b, noise)
    for note in comparable(a, b)[1]:
        print("note:", note)
    for key in ("engine", "repair_model", "strength", "personalization", "flow_sha"):
        if a["meta"][key] != b["meta"][key]:
            print(f"changed: {key} {a['meta'][key]} -> {b['meta'][key]}")
    print("headline (before -> after)")
    ma, mb = metrics_of(a), metrics_of(b)
    for name in ma:
        if name in mb and (name.endswith((".total.p50", ".total.p95"))
                           or (".overall." in name and name.endswith(
                               ("wer_final", "name_recall_final", "harm_rate", "fix_rate")))
                           or name in ("cold.ready_total", "cold.first_total")):
            va, vb = ma[name][0], mb[name][0]
            print(f"  {name:48} {va:9.4f} -> {vb:9.4f}  ({vb - va:+.4f})")
    for name, va, vb, verdict in rows:
        print(f"{verdict:10} {name:52} {va:10.4f} -> {vb:10.4f}")
    bad = sum(r[3] == "REGRESSION" for r in rows)
    print(f"{n} metrics compared, {bad} regression(s), {len(rows) - bad} improvement(s)")
    return 2 if n <= 1 else 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
