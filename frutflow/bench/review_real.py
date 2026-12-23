#!/usr/bin/env python3
"""Find real takes where the speaker probably read something other than the prompt.

    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/review_real.py

Each real clip is decoded three ways: the app's engine (Parakeet v2, greedy), the
same model with beam search, and Parakeet v3. A difference from the prompt that
all three produce identically is written to private/clips/doubtful.json as
"reference doubtful"; run_bench.py then also reports WER with those excluded.
Differences on a name in names[] are never marked (engines cannot spell those).
Agreement between related models is evidence, not proof: listen to be sure.
Re-run this after recording clips again.
"""
from __future__ import annotations

import gc
import json

import metrics
import pipeline

BEAM = 8


def chunks(ref: list, hyp: list) -> list:
    """Contiguous differences as (left_ref_word, ref_words, hyp_words)."""
    out, cur, last_i = [], None, -1
    for op, i, j in metrics.align(ref, hyp):
        if op == "=":
            cur, last_i = None, i
            continue
        if cur is None:
            cur = [ref[last_i] if last_i >= 0 else "", [], []]
            out.append(cur)
        if i is not None:
            cur[1].append(ref[i])
            last_i = i
        if j is not None:
            cur[2].append(hyp[j])
    return [(a, tuple(b), tuple(c)) for a, b, c in out]


def main() -> int:
    pipeline.isolate_home()
    import run_bench
    clips = run_bench.load_real()
    if not clips:
        print("no real clips")
        return 0
    flow = pipeline.import_flow()
    from parakeet_mlx.parakeet import Beam, DecodingConfig
    heard: dict = {}
    for repo, label in ((flow.DEFAULT_CONFIG["parakeet_model"], "v2"),
                        ("mlx-community/parakeet-tdt-0.6b-v3", "v3")):
        tr = flow.ParakeetTranscriber(repo, "en", warmup=False)
        for c in clips:
            audio = pipeline.read_wav(c["path"])
            heard.setdefault(c["id"], {})[label] = tr.transcribe(audio)
            if label == "v2":
                greedy = tr.model.generate
                tr.model.generate = lambda mel, **_k: greedy(
                    mel, decoding_config=DecodingConfig(decoding=Beam(beam_size=BEAM)))
                heard[c["id"]]["beam"] = tr.transcribe(audio)
                tr.model.generate = greedy
        del tr
        gc.collect()
        flow._clear_mlx_cache()

    doubtful = {}
    for c in clips:
        ref = metrics.words(c["reference"])
        h = heard[c["id"]]
        diffs = {k: chunks(ref, metrics.words(t)) for k, t in h.items()}
        names = {w for n in c["names"] for w in metrics.words(n)}
        for d in diffs["v2"]:
            agreed = d in diffs["beam"] and d in diffs["v3"]
            named = bool(names & set(d[1]))
            verdict = "name" if named else "DOUBTFUL" if agreed else "engine error"
            print(f"{c['id']:4} after '{d[0]}': prompt {' '.join(d[1]) or '(nothing)'!r} "
                  f"heard {' '.join(d[2]) or '(nothing)'!r}  "
                  f"[beam {'same' if d in diffs['beam'] else 'differs'}, "
                  f"v3 {'same' if d in diffs['v3'] else 'differs'}] -> {verdict}")
            if verdict == "DOUBTFUL":
                doubtful.setdefault(c["id"], []).append(
                    {"left": d[0], "ref": list(d[1]), "hyp": list(d[2])})
    (run_bench.REAL / "doubtful.json").write_text(json.dumps(doubtful, indent=1), "utf-8")
    print(f"{sum(map(len, doubtful.values()))} doubtful difference(s) in "
          f"{len(doubtful)} clip(s) of {len(clips)}")
    return 0


if __name__ == "__main__":
    import sys
    sys.dont_write_bytecode = True
    raise SystemExit(main())
