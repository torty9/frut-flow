#!/usr/bin/env python3
"""One fresh-process launch up to the first dictation. Run by run_bench.py, which
passes an isolated HOME in the environment."""
import json
import sys
import time

start = time.perf_counter()
import pipeline  # noqa: E402  (stdlib only, so the flow import below is timed whole)

args = json.loads(sys.argv[1])
marks = [time.perf_counter()]
flow = pipeline.import_flow()
marks.append(time.perf_counter())

warm = {}
inner = flow.ParakeetTranscriber.warm_up


def timed_warm(self):
    t0 = time.perf_counter()
    try:
        return inner(self)
    finally:
        warm["s"] = time.perf_counter() - t0


flow.ParakeetTranscriber.warm_up = timed_warm
p = pipeline.Pipeline(flow, args["cfg"])
p.instrument()
p.load_engine()
marks.append(time.perf_counter())
flow._english_words()
p.load_repairer()
p.prime_repairer()
marks.append(time.perf_counter())
audio = pipeline.read_wav(args["wav"])
first = p.dictate(audio)
marks.append(time.perf_counter())
out = {"import": marks[1] - marks[0],
       "engine_load": marks[2] - marks[1] - warm.get("s", 0.0),
       "engine_warmup": warm.get("s", 0.0),
       "repair_load": marks[3] - marks[2],
       "ready_total": marks[3] - start}
out.update({f"first_{k}": v for k, v in first["times"].items()})
print("\nCOLD " + json.dumps(out), flush=True)
