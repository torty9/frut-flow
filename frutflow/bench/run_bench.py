#!/usr/bin/env python3
"""Speed, memory and accuracy of früt Flow's dictation path.

    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/run_bench.py [--quick]
    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/compare.py A.json B.json

Uses an isolated HOME (never the real ~/.flowdictate), stays offline, and never
touches the real clipboard, keyboard or microphone. Synthetic clips come from
make_synth.py; real clips from record_clips.py are picked up when present.
Run it on an otherwise idle Mac: it shares the GPU with everything else.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import metrics
import pipeline
from pipeline import STAGES

BENCH = Path(__file__).resolve().parent
REAL = BENCH / "private" / "clips"

SPEED_IDS = {
    "full": ["s01", "s02", "s03", "s05", "s06", "s08", "s09", "s10",
             "m01", "m02", "m03", "m04", "m06", "m07", "m09", "x20",
             "l01", "l02", "l03", "l04"],
    "quick": ["s01", "s03", "s06", "s09", "m01", "m03", "m06", "m09", "l01", "l02"],
}
COLD_CLIP = "m04"


def footprint_mb() -> dict:
    """Physical footprint (what Activity Monitor shows), now and lifetime peak."""
    try:
        class Info(ctypes.Structure):
            _fields_ = [("uuid", ctypes.c_uint8 * 16), ("v", ctypes.c_uint64 * 36)]
        info = Info()
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        if lib.proc_pid_rusage(os.getpid(), 4, ctypes.byref(info)) != 0:
            return {}
        return {"footprint_mb": info.v[7] / 2 ** 20, "footprint_peak_mb": info.v[28] / 2 ** 20}
    except Exception:  # noqa: BLE001
        return {}


def load_real() -> list:
    path = REAL / "refs.json"
    if not path.is_file():
        return []
    clips = []
    for r in json.loads(path.read_text("utf-8"))["clips"]:
        f = REAL / r["file"]
        if f.is_file():
            variant = "whisper" if "whisper" in r.get("tags", []) else "clean"
            clips.append(dict(r, path=str(f), set="real", variant=variant))
    return clips


def excluding_doubtful(clips: list, results: dict) -> "dict | None":
    """WER with the differences review_real.py marked "reference doubtful" removed.
    raw_ideal and final share one reference, so their difference is what the cleanup
    did; "wer_raw" is the engine against the words that were spoken. A mark counts only
    where it still fits what was heard (they were made with an older engine setting)."""
    path = REAL / "doubtful.json"
    if not path.is_file():
        return None
    doubtful = json.loads(path.read_text("utf-8"))
    t = dict.fromkeys(("er", "nr", "ei", "ni", "ef", "nf"), 0)
    for c in clips:
        changes = doubtful.get(c.get("base", c["id"]), [])
        r = results[c["id"]]
        for text, out, e, n in ((c["reference"], r["raw"], "er", "nr"),
                                (c["ideal"], r["raw"], "ei", "ni"),
                                (c["ideal"], r["final"], "ef", "nf")):
            ref = metrics.words(text)
            s = min((metrics.score_words(x, out) for x in (metrics.adjust(ref, changes), ref)),
                    key=lambda s: s["errors"])
            t[e] += s["errors"]
            t[n] += s["n"]
    return {"clips_marked": sum(c["id"] in doubtful for c in clips),
            "differences": sum(len(doubtful.get(c["id"], [])) for c in clips),
            "wer_raw": t["er"] / max(1, t["nr"]),
            "wer_raw_vs_ideal": t["ei"] / max(1, t["ni"]),
            "wer_final": t["ef"] / max(1, t["nf"])}


def fingerprint(clips: list) -> str:
    h = hashlib.sha256()
    for c in sorted(clips, key=lambda c: c["id"]):
        h.update(c["id"].encode() + c["reference"].encode() + c["ideal"].encode())
        h.update(hashlib.sha256(Path(c["path"]).read_bytes()).digest())
    return h.hexdigest()[:16]


def select(synth: list, quick: bool) -> list:
    if not quick:
        return synth
    keep = {"s01", "s03", "s05", "m04"}
    out = []
    for i, c in enumerate(synth):
        base = c["id"].split("-")[0]
        if (c["variant"] in ("clean", "quiet") and "-" not in c["id"]
                and (i % 2 == 0 or c["id"] in SPEED_IDS["quick"] or c["id"] == COLD_CLIP)):
            out.append(c)
        elif "-" in c["id"] and base in keep:
            out.append(c)
        elif c["variant"] == "one_word" or c["id"] == "xl1":
            out.append(c)
    return out


def summarise(clips: list, results: dict) -> dict:
    """Accuracy totals. wer_raw is scored against the spoken text; everything that
    compares raw with final uses the ideal cleaned text for both."""
    t = dict.fromkeys((
        "words_spoken", "err_raw", "words_ideal", "err_final", "err_raw_ideal", "raw_correct", "harmed",
        "raw_wrong", "fixed", "ins_raw", "ins_final", "clips_worse", "clips_better",
        "first_raw", "first_final", "last_raw", "last_final", "names_total", "names_raw",
        "names_final", "cap_raw", "cap_final", "end_raw", "end_final"), 0)
    for c in clips:
        r = results[c["id"]]
        spoken = metrics.score(c["reference"], r["raw"])
        raw = metrics.score(c["ideal"], r["raw"])
        fin = metrics.score(c["ideal"], r["final"])
        t["words_spoken"] += spoken["n"]
        t["err_raw"] += spoken["errors"]
        t["words_ideal"] += fin["n"]
        t["err_final"] += fin["errors"]
        t["err_raw_ideal"] += raw["errors"]
        for a, b in zip(raw["correct"], fin["correct"]):
            t["raw_correct"] += a
            t["harmed"] += a and not b
            t["raw_wrong"] += not a
            t["fixed"] += b and not a
        t["ins_raw"] += raw["insertions"]
        t["ins_final"] += fin["insertions"]
        t["clips_worse"] += fin["errors"] > raw["errors"]
        t["clips_better"] += fin["errors"] < raw["errors"]
        t["first_raw"] += not spoken["correct"][0]
        t["last_raw"] += not spoken["correct"][-1]
        t["first_final"] += not fin["correct"][0]
        t["last_final"] += not fin["correct"][-1]
        t["names_total"] += len(c["names"])
        t["names_raw"] += metrics.name_hits(c["names"], r["raw"])
        t["names_final"] += metrics.name_hits(c["names"], r["final"])
        for which, hyp in (("raw", r["raw"]), ("final", r["final"])):
            pc = metrics.punct_caps(c["ideal"], hyp)        # one reference: comparable
            t[f"cap_{which}"] += pc["cap"]
            t[f"end_{which}"] += pc["end"]
    n = max(1, len(clips))
    div = lambda a, b: a / b if b else 0.0
    return {
        "clips": len(clips),
        "wer_raw": div(t["err_raw"], t["words_spoken"]),
        "wer_final": div(t["err_final"], t["words_ideal"]),
        "wer_raw_vs_ideal": div(t["err_raw_ideal"], t["words_ideal"]),
        "name_recall_raw": div(t["names_raw"], t["names_total"]),
        "name_recall_final": div(t["names_final"], t["names_total"]),
        "harm_rate": div(t["harmed"], t["raw_correct"]),
        "fix_rate": div(t["fixed"], t["raw_wrong"]),
        "clips_worse_share": t["clips_worse"] / n,
        "clips_better_share": t["clips_better"] / n,
        "first_word_err_raw": t["first_raw"] / n,
        "first_word_err_final": t["first_final"] / n,
        "last_word_err_raw": t["last_raw"] / n,
        "last_word_err_final": t["last_final"] / n,
        "cap_errors_raw": t["cap_raw"], "cap_errors_final": t["cap_final"],
        "end_errors_raw": t["end_raw"], "end_errors_final": t["end_final"],
        "counts": t,
    }


def score_accuracy(sets: dict, results: dict) -> dict:
    out = {}
    for name, clips in sets.items():
        main_clips = [c for c in clips if c["variant"] != "chunk_join" and "base" not in c]
        variants = sorted({c["variant"] for c in clips})
        out[name] = {
            "overall": summarise(main_clips, results[name]),
            "by_variant": {v: summarise([c for c in clips if c["variant"] == v],
                                        results[name]) for v in variants}}
        if name == "real":
            out[name]["excluding_doubtful"] = excluding_doubtful(main_clips, results[name])
    return out


def rescore(path: Path) -> None:
    """Recompute a saved run's accuracy from its transcripts (after a metric or
    doubtful.json change). Speed, memory and transcripts stay as measured."""
    res = json.loads(path.read_text("utf-8"))
    pipeline.isolate_home()
    import make_synth
    import trims
    known = {"synthetic": {c["id"]: c for c in make_synth.build()}}
    real = load_real()
    known["real"] = {c["id"]: c for c in real + (trims.build(real) if real else [])}
    sets, results = {}, {}
    for r in res["clips"]:
        sets.setdefault(r["set"], []).append(known[r["set"]][r["id"]])
        results.setdefault(r["set"], {})[r["id"]] = r
        spoken = known[r["set"]][r["id"]]
        r["errors_raw"] = metrics.score(spoken["reference"], r["raw"])["errors"]
        r["errors_final"] = metrics.score(spoken["ideal"], r["final"])["errors"]
    for name, clips in sets.items():
        if fingerprint(clips) != res["fingerprints"][name]:
            raise SystemExit(f"{name}: the clips changed since this run; cannot rescore")
    res["accuracy"] = score_accuracy(sets, results)
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False), "utf-8")
    path.with_suffix(".txt").write_text(table(res) + "\n", "utf-8")
    print(f"rescored {path}")


def stats(samples: list) -> dict:
    return {s: {"p50": metrics.percentile([x[s] for x in samples], .5),
                "p95": metrics.percentile([x[s] for x in samples], .95)} for s in STAGES
            } | {"n": len(samples)}


def cold_runs(cfg: dict, wav: str, n: int) -> dict:
    runs = []
    for _ in range(n):
        t0 = time.perf_counter()
        p = subprocess.run([sys.executable, str(BENCH / "cold_child.py"),
                            json.dumps({"cfg": cfg, "wav": wav})],
                           capture_output=True, text=True, timeout=240)
        lines = [x for x in p.stdout.splitlines() if x.startswith("COLD ")]
        if p.returncode or not lines:
            raise SystemExit("cold run failed:\n" + p.stderr[-2000:])
        run = json.loads(lines[-1][5:])
        run["process_wall"] = time.perf_counter() - t0
        runs.append(run)
    return {"n": n, **{k: metrics.percentile([r[k] for r in runs], .5) for k in runs[0]},
            "ready_total_max": max(r["ready_total"] for r in runs),
            "first_total_max": max(r["first_total"] for r in runs)}


def time_paste(flow, cfg: dict, text: str, n: int = 10) -> dict:
    """insert_text against a private, uniquely named pasteboard with the Cmd-V
    post mocked out. The real clipboard and keyboard are never touched."""
    from AppKit import NSPasteboard, NSPasteboardTypeString
    board = NSPasteboard.pasteboardWithUniqueName()

    def forbidden(*_a, **_k):
        raise RuntimeError("bench: the real clipboard must not be touched")

    saved = {k: getattr(flow, k) for k in
             ("_NSPB", "_send_paste", "_ax_trusted", "_secure_input_active",
              "_pbcopy", "_pbpaste")}
    flow._NSPB = board
    flow._send_paste = lambda: True
    flow._ax_trusted = lambda: True
    flow._secure_input_active = lambda: False
    flow._pbcopy = flow._pbpaste = forbidden
    try:
        assert flow._pasteboard() is board
        times = []
        for _ in range(n):
            board.clearContents()
            board.setString_forType_("previous clipboard", NSPasteboardTypeString)
            t0 = time.perf_counter()
            assert flow.insert_text(" " + text, cfg)
            times.append(time.perf_counter() - t0)
            flow._clip_take_pending_snapshot()      # cancels the 2 s restore timer
        return {"p50": metrics.percentile(times, .5), "p95": metrics.percentile(times, .95),
                "n": n}
    finally:
        for k, v in saved.items():
            setattr(flow, k, v)
        board.releaseGlobally()


def table(res: dict) -> str:
    out = []
    m = res["meta"]
    out.append(f"früt Flow bench  {m['when']}  mode={m['mode']}  engine={m['engine']}  "
               f"repair={m['repair_model']}  strength={m['strength']}  commit={m['commit']}")
    out.append("\nWARM speed, seconds, p50/p95 (xlong: one pass each)")
    out.append(f"{'set/bucket':20}{'n':>4} " + "".join(f"{s:>14}" for s in STAGES))
    for name, buckets in res["speed"].items():
        for b, v in buckets.items():
            out.append(f"{name + '/' + b:20}{v['n']:4} " + "".join(
                f"{v[s]['p50']:7.3f}/{v[s]['p95']:6.3f}" for s in STAGES))
    if res.get("cold"):
        c = res["cold"]
        out.append(f"\nCOLD (median of {c['n']} fresh processes, s): " + "  ".join(
            f"{k}={c[k]:.2f}" for k in ("import", "engine_load", "engine_warmup",
                                        "repair_load", "ready_total", "first_total",
                                        "first_transcribe", "first_repair_model",
                                        "process_wall")))
    out.append("\nMEMORY (MB): " + "  ".join(f"{k}={v:.0f}" for k, v in res["memory"].items()))
    p = res["paste"]
    out.append(f"PASTE insert_text, private pasteboard, Cmd-V mocked: "
               f"p50={p['p50'] * 1000:.1f} ms p95={p['p95'] * 1000:.1f} ms (n={p['n']})")
    for name, acc in res["accuracy"].items():
        label = "SYNTHETIC (TTS)" if name == "synthetic" else "REAL voice"
        o = acc.get("overall")
        out.append(f"\nACCURACY {label}: {o['clips']} clips (variants such as chunk_join/trims below)")
        out.append(f"  WER raw {o['wer_raw']:.2%} (vs spoken)   vs ideal: raw "
                   f"{o['wer_raw_vs_ideal']:.2%} -> final {o['wer_final']:.2%}")
        x = acc.get("excluding_doubtful")
        if x:
            out.append(f"  excluding {x['differences']} 'reference doubtful' difference(s) in "
                       f"{x['clips_marked']} clip(s): WER raw {x['wer_raw']:.2%} (vs spoken)"
                       + (f"   vs ideal: raw {x['wer_raw_vs_ideal']:.2%} -> final "
                          if "wer_raw_vs_ideal" in x else "  final ") + f"{x['wer_final']:.2%}")
        out.append(f"  name recall raw {o['name_recall_raw']:.1%}  final "
                   f"{o['name_recall_final']:.1%}  (of {o['counts']['names_total']})")
        out.append(f"  cleanup: harm {o['harm_rate']:.2%} ({o['counts']['harmed']}/"
                   f"{o['counts']['raw_correct']} correct words)  fix {o['fix_rate']:.2%} "
                   f"({o['counts']['fixed']}/{o['counts']['raw_wrong']} wrong words)  "
                   f"clips worse {o['clips_worse_share']:.1%} better {o['clips_better_share']:.1%}")
        out.append(f"  first-word error raw {o['first_word_err_raw']:.1%} final "
                   f"{o['first_word_err_final']:.1%}   last-word raw {o['last_word_err_raw']:.1%}"
                   f" final {o['last_word_err_final']:.1%}")
        out.append(f"  sentence-end errors raw {o['end_errors_raw']} final "
                   f"{o['end_errors_final']}   capital errors raw {o['cap_errors_raw']} "
                   f"final {o['cap_errors_final']}")
        out.append(f"  {'variant':12}{'n':>4}{'WERraw*':>8}{'WERfin':>8}{'first':>7}"
                   f"{'last':>7}{'harm':>7}")
        for v, a in acc["by_variant"].items():
            out.append(f"  {v:12}{a['clips']:4}{a['wer_raw_vs_ideal']:8.2%}{a['wer_final']:8.2%}"
                       f"{a['first_word_err_final']:7.0%}{a['last_word_err_final']:7.0%}"
                       f"{a['harm_rate']:7.2%}")
    out.append("  * both WER columns are scored against the ideal cleaned text")
    d = res["determinism"]
    out.append(f"\nrepeat outputs that differed: {d['differing']}  silent fallbacks in flow: "
               f"{d['fallbacks']}   run time {m['run_seconds']:.0f} s")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--quick", action="store_true", help="smaller set, under 90 s")
    ap.add_argument("--out", type=Path, help="JSON path (a .txt table goes beside it)")
    ap.add_argument("--engine", help="Parakeet repo id, or whisper:NAME (cached models only)")
    ap.add_argument("--repair-model", help="MLX repo id (cached models only)")
    ap.add_argument("--strength", choices=("light", "full"), default="light")
    ap.add_argument("--repeats", type=int, default=3, help="warm repeats of the speed set")
    ap.add_argument("--personalization", metavar="DIR",
                    help="copy vocab/corrections from DIR into the isolated HOME "
                         "(off by default, so results do not depend on them)")
    ap.add_argument("--set", choices=("all", "synthetic", "real"), default="all")
    ap.add_argument("--rescore", type=Path, nargs="+", metavar="RUN.json",
                    help="recompute accuracy of saved runs without running any model")
    args = ap.parse_args(argv)
    if args.rescore:
        for path in args.rescore:
            rescore(path)
        return 0
    started = time.perf_counter()
    mode = "quick" if args.quick else "full"
    pipeline.isolate_home(args.personalization)

    import make_synth
    import trims
    synth = make_synth.build()
    cold_wav = next(c["path"] for c in synth if c["id"] == COLD_CLIP)
    sets = {}
    if args.set in ("all", "synthetic"):
        sets["synthetic"] = select(synth, args.quick)
    real = load_real() if args.set in ("all", "real") else []
    if real:
        sets["real"] = real + ([] if args.quick else trims.build(real))

    flow = pipeline.import_flow()
    cfg = pipeline.bench_config(flow, args.engine, args.repair_model, args.strength)

    # Cold first, while this process holds no model.
    cold = cold_runs(cfg, cold_wav, 1 if args.quick else 3)

    import mlx.core as mx
    pl = pipeline.Pipeline(flow, cfg)
    pl.instrument()
    pl.load_engine()
    flow._english_words()
    pl.load_repairer()
    if flow._LOCAL_REPAIRER.repo_id != cfg["local_repair_model"]:
        raise SystemExit("the requested repair model did not load")
    pl.prime_repairer()
    audio = {c["path"]: pipeline.read_wav(c["path"]) for cl in sets.values() for c in cl}
    pl.dictate(pipeline.read_wav(cold_wav))          # discarded
    time.sleep(2.0)      # macOS takes a moment to take freed GPU buffers back
    memory = {"mlx_active_idle_mb": mx.get_active_memory() / 2 ** 20,
              **{k: v for k, v in footprint_mb().items() if k == "footprint_mb"}}
    memory["footprint_idle_mb"] = memory.pop("footprint_mb", float("nan"))
    mx.reset_peak_memory()

    speed, results, differing = {}, {}, 0
    for name, clips in sets.items():
        if name == "synthetic":
            wanted = [c for c in clips if c["id"] in SPEED_IDS[mode]]
        else:
            wanted = [c for c in clips if "base" not in c]
        samples: dict = {}
        results[name] = {}
        for _rep in range(max(1, args.repeats)):
            for c in wanted:                          # interleaved passes, not back to back
                r = pl.dictate(audio[c["path"]])
                samples.setdefault(c["bucket"], []).append(r["times"])
                first = results[name].setdefault(c["id"], r)
                differing += (first["raw"], first["final"]) != (r["raw"], r["final"])
        speed[name] = {b: stats(samples[b]) for b in ("short", "medium", "long")
                       if b in samples}
    memory["mlx_peak_dictation_mb"] = mx.get_peak_memory() / 2 ** 20
    memory["footprint_peak_before_xlong_mb"] = footprint_mb().get("footprint_peak_mb", float("nan"))
    mx.reset_peak_memory()

    prints, per_clip = {}, []
    for name, clips in sets.items():
        long_samples = []
        for c in clips:
            r = results[name].get(c["id"])
            if r is None:
                r = results[name][c["id"]] = pl.dictate(audio[c["path"]])
                if c["bucket"] == "xlong":
                    long_samples.append(r["times"])
            spoken = metrics.score(c["reference"], r["raw"])
            final = metrics.score(c["ideal"], r["final"])
            per_clip.append({
                "set": name, "id": c["id"], "variant": c["variant"], "bucket": c["bucket"],
                "duration_s": c["duration_s"], "words": spoken["n"],
                "errors_raw": spoken["errors"], "errors_final": final["errors"],
                "model_called": r["model_called"], "raw": r["raw"], "final": r["final"],
                "times": r["times"]})
        if long_samples:
            speed[name]["xlong"] = stats(long_samples)
        prints[name] = fingerprint(clips)
    accuracy = score_accuracy(sets, results)
    memory["mlx_peak_with_xlong_mb"] = max(memory["mlx_peak_dictation_mb"],
                                           mx.get_peak_memory() / 2 ** 20)

    paste = time_paste(flow, cfg, "This is a medium length sentence that stands in for a "
                                  "typical dictation when timing the paste stage.")
    memory.update({k: v for k, v in footprint_mb().items() if k == "footprint_peak_mb"})
    memory["ru_maxrss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20

    commit = subprocess.run(["git", "-C", str(BENCH), "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    flow_sha = hashlib.sha256((BENCH.parent / "flow.py").read_bytes()).hexdigest()[:12]
    res = {
        "meta": {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": mode,
                 "engine": args.engine or cfg["parakeet_model"],
                 "repair_model": cfg["local_repair_model"], "strength": args.strength,
                 "repeats": args.repeats, "personalization": bool(args.personalization),
                 "commit": commit, "flow_sha": flow_sha, "macos": platform.mac_ver()[0],
                 "run_seconds": time.perf_counter() - started},
        "speed": speed, "cold": cold, "memory": memory, "paste": paste,
        "accuracy": accuracy, "fingerprints": prints,
        "determinism": {"differing": differing, "fallbacks": pl.fallbacks()},
        "clips": per_clip,
    }
    text = table(res)
    # Per-clip transcripts of real recordings are private: default under private/.
    out = args.out or BENCH / "private" / "results" / f"bench-{mode}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, ensure_ascii=False), "utf-8")
    out.with_suffix(".txt").write_text(text + "\n", "utf-8")
    print(text)
    print(f"\nsaved {out}")
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
