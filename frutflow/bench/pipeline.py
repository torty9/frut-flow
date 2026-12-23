"""The app's dictation path (FlowApp._process) around flow's own functions,
with thin timing wrappers. Nothing from the pipeline is reimplemented here."""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

BENCH = Path(__file__).resolve().parent
APP_NAME = "TextEdit"       # the fixed "frontmost app" every bench dictation targets
STAGES = ("normalize", "transcribe", "pre_llm", "repair_model", "post", "clear_cache", "total")


def isolate_home(personalization: "str | None" = None) -> str:
    """Point HOME at an empty temp dir BEFORE flow is imported, keeping the HF
    model cache. The real ~/.flowdictate is neither read nor written."""
    assert "flow" not in sys.modules
    hf = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
    home = tempfile.mkdtemp(prefix="flowbench-home-")
    os.environ.update(HOME=home, HF_HOME=hf, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    conf = Path(home) / ".flowdictate"
    conf.mkdir(mode=0o700)
    if personalization:
        for name in ("vocab.json", "corrections.json", "correction_examples.json"):
            src = Path(personalization) / name
            if src.is_file():
                (conf / name).write_bytes(src.read_bytes())
    return home


def import_flow():
    sys.path.insert(0, str(BENCH.parent))
    sys.dont_write_bytecode = True
    import flow
    return flow


def bench_config(flow, engine=None, repair_model=None, strength="light") -> dict:
    """Shipping defaults plus this Mac's two non-default settings."""
    cfg = dict(flow.DEFAULT_CONFIG)
    cfg.update(cleanup="local", local_repair_strength=strength)
    if engine and engine.startswith("whisper:"):
        cfg.update(transcribe_backend="local", model=engine.split(":", 1)[1])
    elif engine:
        cfg["parakeet_model"] = engine
    if repair_model:
        cfg["local_repair_model"] = repair_model
    return cfg


def read_wav(path):
    import numpy as np
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise ValueError(f"{path}: need 16 kHz mono 16-bit")
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32767


class Pipeline:
    def __init__(self, flow, cfg):
        self.flow, self.cfg = flow, cfg
        self.lock = threading.Lock()
        self.tr = None
        self.log = io.StringIO()        # flow's own prints, checked for fallbacks
        self._acc: dict = {}

    def _timed(self, owner, name, stage):
        inner = getattr(owner, name)

        def wrapper(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                return inner(*args, **kwargs)
            finally:
                self._acc[stage] = self._acc.get(stage, 0.0) + time.perf_counter() - t0

        setattr(owner, name, wrapper)

    def instrument(self):
        self._timed(self.flow, "normalize_audio", "normalize")
        self._timed(self.flow, "basic_cleanup", "pre_llm")
        self._timed(self.flow._LocalRepairer, "generate_chat", "repair_model")

    def load_engine(self):
        self.tr = self.flow.build_transcriber(self.cfg)
        want = self.cfg["transcribe_backend"]
        if self.flow._ACTIVE_ASR_BACKEND != want:
            raise SystemExit(f"the requested engine did not load (got "
                             f"{self.flow._ACTIVE_ASR_BACKEND}, wanted {want})")

    def load_repairer(self):
        self.flow._get_local_repairer(self.cfg["local_repair_model"])

    def prime_repairer(self):
        """What FlowApp._preload_pipeline does after loading."""
        self.flow.local_repair("Warm up.", self.cfg, {"app": APP_NAME}, gpu_lock=self.lock)
        with self.lock:
            self.flow._clear_mlx_cache()

    def dictate(self, audio) -> dict:
        flow, cfg = self.flow, self.cfg
        self._acc = acc = {}
        with contextlib.redirect_stdout(self.log):
            t0 = time.perf_counter()
            with self.lock:
                raw = self.tr.transcribe(audio, prompt=None,
                                         hotwords=flow.build_hotwords(cfg))
            t1 = time.perf_counter()
            result = flow.clean(raw, cfg, {"app": APP_NAME, "terms": []}, gpu_lock=self.lock)
            text = str(result)
            if text:
                flow.apply_undo(str(getattr(result, "verbatim", text)), cfg)
                flow._shape_for_insert(text, getattr(result, "style", "verbatim"), cfg)
            t2 = time.perf_counter()
            with self.lock:
                flow._clear_mlx_cache()
            t3 = time.perf_counter()
        norm = acc.get("normalize", 0.0)
        pre, model = acc.get("pre_llm", 0.0), acc.get("repair_model", 0.0)
        return {"raw": raw, "final": text, "model_called": "repair_model" in acc,
                "times": {"normalize": norm, "transcribe": t1 - t0 - norm, "pre_llm": pre,
                          "repair_model": model, "post": t2 - t1 - pre - model,
                          "clear_cache": t3 - t2, "total": t3 - t0}}

    def fallbacks(self) -> int:
        bad = ("local repair failed", "prompt cache disabled", "chunking failed")
        return sum(any(b in line for b in bad) for line in self.log.getvalue().splitlines())
