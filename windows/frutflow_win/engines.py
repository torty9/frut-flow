"""Speech-to-text and the cleanup model for Windows.

Drop-in stand-ins for flow.py's ParakeetTranscriber and _LocalRepairer, with
the exact interfaces FlowApp and clean() call, so the whole text pipeline —
prompts, the faithfulness guard, corrections, fuzzy name repair — is shared
with the macOS build unchanged. Only the inference runtime differs (see
models.py for why and for the model files).
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

import numpy as np

import flow
from . import models

SAMPLE_RATE = flow.SAMPLE_RATE

# Called with a ModelSpec when a dictation needs a model that isn't on disk
# yet; the launcher points it at a background download.
on_model_missing = None


class ModelMissing(RuntimeError):
    pass


def physical_cores() -> int:
    """Physical CPU cores. Inference threads beyond that only fight over the
    same cores (hyper-threads share the vector units both runtimes live on)."""
    n = os.cpu_count() or 4
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            class _Info(ctypes.Structure):
                _fields_ = [("Relationship", ctypes.c_int), ("Size", wintypes.DWORD)]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            size = wintypes.DWORD(0)
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
            buf = (ctypes.c_byte * size.value)()
            if k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
                cores, off = 0, 0
                while off < size.value:
                    info = _Info.from_buffer(buf, off)
                    cores += 1
                    off += info.Size
                if cores:
                    return cores
        except Exception:  # noqa: BLE001
            pass
        return max(1, n // 2)
    return max(1, n // 2) if n > 4 else n


# --------------------------------------------------------------------------
# Speech to text: Parakeet through ONNX Runtime
# --------------------------------------------------------------------------

class OnnxParakeetTranscriber:
    """NVIDIA Parakeet TDT (the macOS default engine) on ONNX Runtime's CPU
    provider. The int8 encoder transcribes a 10-second clip in well under a
    second on an ordinary laptop, with the same words, punctuation and
    capitalization as the MLX build. Like the Mac engine it has no decoder
    biasing: names are fixed by the shared correction layer afterwards."""

    _MIN_AUDIO_SECONDS = 1.0
    # Longer clips are cut at the quietest moment near every _CHUNK_SECONDS so
    # no word is split. Measured on a 98 s dictation: whole-clip int8 decoding
    # made twice the word errors of 20 s pieces ("Alstin" for "Austin"), and
    # onnx-asr's issue tracker reports encoder failures at some long lengths.
    _CHUNK_SECONDS = 20.0
    _CHUNK_SEARCH_SECONDS = 5.0

    def __init__(self, model_name: str, language: str, *, normalize: bool = True,
                 normalize_peak: float = 0.95, normalize_method: str = "rms",
                 normalize_rms_dbfs: float = -20.0, warmup: bool = True,
                 progress=None):
        import onnx_asr
        import onnxruntime as ort
        spec = models.asr_spec(model_name)
        self.model_name = spec.key
        self.language = language
        self.normalize = normalize
        self.normalize_peak = normalize_peak
        self.normalize_method = normalize_method
        self.normalize_rms_dbfs = normalize_rms_dbfs
        path = models.ensure(spec, progress=progress)
        so = ort.SessionOptions()
        so.intra_op_num_threads = physical_cores()
        so.log_severity_level = 3
        print(f"[flow] loading Parakeet model '{spec.label}' (ONNX Runtime, "
              f"{so.intra_op_num_threads} threads) ...", flush=True)
        self.model = onnx_asr.load_model(spec.runtime_name, str(path),
                                         quantization="int8", sess_options=so,
                                         providers=["CPUExecutionProvider"])
        try:
            elapsed = self.warm_up()
            print(f"[flow] model ready. (warm-up {elapsed:.1f}s)" if warmup
                  else "[flow] model ready.", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] model ready. (warm-up issue: {e})", flush=True)

    def warm_up(self) -> float:
        t0 = time.monotonic()
        rng = np.random.default_rng(0)
        self.transcribe((rng.standard_normal(SAMPLE_RATE) * 0.01).astype(np.float32))
        return time.monotonic() - t0

    def _recognize(self, audio: np.ndarray) -> str:
        out = self.model.recognize(audio, sample_rate=SAMPLE_RATE)
        return (out if isinstance(out, str) else str(out or "")).strip()

    def transcribe(self, audio: np.ndarray, prompt: str | None = None,
                   hotwords: str | None = None) -> str:
        if audio is None or audio.size == 0:
            return ""
        if self.normalize:
            audio = flow.normalize_audio(audio, method=self.normalize_method,
                                         peak=self.normalize_peak,
                                         rms_dbfs=self.normalize_rms_dbfs)
        else:
            audio = np.ascontiguousarray(audio, dtype=np.float32)
        min_len = int(self._MIN_AUDIO_SECONDS * SAMPLE_RATE)
        if audio.shape[0] < min_len:
            audio = np.concatenate(
                [audio, np.zeros(min_len - audio.shape[0], dtype=np.float32)])
        if audio.shape[0] <= int((self._CHUNK_SECONDS + self._CHUNK_SEARCH_SECONDS)
                                 * SAMPLE_RATE):
            return self._recognize(audio)
        parts = [self._recognize(chunk) for chunk in self._split_at_pauses(audio)]
        return " ".join(p for p in parts if p).strip()

    def _split_at_pauses(self, audio: np.ndarray):
        """Yield pieces of ~_CHUNK_SECONDS, each cut in the quietest 100 ms
        within _CHUNK_SEARCH_SECONDS of the target point."""
        sr = SAMPLE_RATE
        hop = sr // 10
        target = int(self._CHUNK_SECONDS * sr)
        search = int(self._CHUNK_SEARCH_SECONDS * sr)
        start = 0
        n = audio.shape[0]
        while n - start > target + search:
            lo = start + target - search
            hi = start + target + search
            window = audio[lo:hi]
            frames = window[: (window.shape[0] // hop) * hop].reshape(-1, hop)
            energy = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
            cut = lo + int(np.argmin(energy)) * hop + hop // 2
            yield audio[start:cut]
            start = cut
        yield audio[start:]


# --------------------------------------------------------------------------
# The cleanup / writing-style model: Qwen on llama.cpp's own server
# --------------------------------------------------------------------------

def llama_server_path() -> str | None:
    """llama-server.exe from the official llama.cpp release, bundled in the
    app's llama/ folder (FRUTFLOW_LLAMA_SERVER overrides, for development)."""
    from pathlib import Path
    env = os.environ.get("FRUTFLOW_LLAMA_SERVER")
    if env:
        return env if os.path.isfile(env) else None
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).parent / "llama" / "llama-server.exe"
    else:
        exe = Path(__file__).resolve().parents[1] / "build" / "llama" / "llama-server.exe"
    return str(exe) if exe.is_file() else None


class LlamaServerRepairer:
    """flow._LocalRepairer's twin, running the model in llama.cpp's official
    prebuilt llama-server (same generate / generate_chat / warm_up surface, so
    local_repair() and local_restyle() run unchanged).

    Why a separate process rather than Python bindings: the official build
    picks the fastest code path the CPU supports at run time (old or new, x64
    or ARM), needs no compiler, keeps Python's interpreter lock free for the
    keyboard hook, and a crash in it can't take the app down — the next
    dictation simply restarts it.

    Prompt caching is the server's: it reuses the cached prefix of the last
    request, and its RAM prompt cache (--cache-ram) keeps the prefixes of the
    other prompt families (mishearing repair, each writing style) so switching
    between apps with different styles doesn't re-read ~700 prompt tokens —
    the same job as the macOS build's parked MLX caches.
    """

    _CTX = 4096          # one slot: prompt (~750) + 2000-char input + reply fit
    _CACHE_RAM_MB = 256  # ~25 MB per cached prompt family

    def __init__(self, repo_id: str):
        spec = models.llm_spec(repo_id)
        if not models.is_installed(spec):
            # Never download inside a dictation: that would hold the paste for
            # minutes. Ask the app to fetch it in the background; this dictation
            # falls back to basic cleanup (clean() catches the error).
            hook = on_model_missing
            if hook is not None:
                try:
                    hook(spec)
                except Exception:  # noqa: BLE001
                    pass
            raise ModelMissing(f"{spec.label} isn't downloaded yet")
        exe = llama_server_path()
        if exe is None:
            raise ModelMissing("llama-server.exe is missing from the install")
        self.repo_id = repo_id
        self.spec = spec
        self._exe = exe
        self._gguf = str(spec.directory / spec.runtime_name)
        self._proc = None
        self._port = 0
        self._key = ""
        self._start()
        try:
            self.warm_up()
            print("[flow] repair model ready.", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] repair model ready. (warm-up issue: {e})", flush=True)

    # -- the server process ---------------------------------------------------

    def _start(self) -> None:
        import secrets
        import socket
        import subprocess
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self._port = s.getsockname()[1]
        s.close()
        self._key = secrets.token_hex(16)
        threads = physical_cores()
        cmd = [self._exe, "-m", self._gguf, "--host", "127.0.0.1",
               "--port", str(self._port), "--api-key", self._key,
               "-np", "1", "-c", str(self._CTX), "--cache-ram", str(self._CACHE_RAM_MB),
               "--no-webui", "-t", str(threads), "-tb", str(threads),
               "--no-warmup"]
        log_path = flow.CONFIG_DIR / "llama-server.log"
        print(f"[flow] starting the cleanup model ({self.spec.label}, llama.cpp, "
              f"{threads} threads) ...", flush=True)
        t0 = time.monotonic()
        flags = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW
        log = open(log_path, "w", encoding="utf-8", errors="replace")
        try:
            self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=subprocess.STDOUT,
                                          creationflags=flags, close_fds=True)
        finally:
            log.close()
        if sys.platform == "win32":
            from . import winplat
            winplat.kill_with_this_process(self._proc)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                tail = _tail(log_path)
                raise RuntimeError(f"llama-server exited with code "
                                   f"{self._proc.returncode}: {tail}")
            try:
                if self._get("/health", timeout=1.0).get("status") == "ok":
                    break
            except Exception:  # noqa: BLE001  still loading
                pass
            time.sleep(0.1)
        else:
            self.close()
            raise RuntimeError("llama-server didn't become ready within 2 minutes")
        print(f"[flow] cleanup model loaded ({time.monotonic() - t0:.1f}s).", flush=True)

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except Exception:  # noqa: BLE001
                proc.kill()

    def _request(self, path: str, body: dict | None, timeout: float) -> dict:
        import json
        import urllib.request
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self._port}{path}", data=data,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self._key}"})
        # Never through a system proxy: this is our own child on localhost.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def _get(self, path: str, timeout: float) -> dict:
        return self._request(path, None, timeout)

    def _post(self, path: str, body: dict, timeout: float = 120.0) -> dict:
        if not self._alive():
            print("[flow] the cleanup model stopped — restarting it.", flush=True)
            self._start()
        try:
            return self._request(path, body, timeout)
        except OSError:
            if self._alive():
                raise
            print("[flow] the cleanup model crashed — restarting it.", flush=True)
            self._start()
            return self._request(path, body, timeout)

    # -- the _LocalRepairer surface ---------------------------------------------

    @staticmethod
    def _sampling(temp: float) -> dict:
        temp = float(temp or 0.0)
        if temp <= 0.0:   # greedy, like the Mac's make_sampler(temp=0)
            return dict(temperature=0.0, top_k=1, top_p=1.0, min_p=0.0,
                        repeat_penalty=1.0)
        return dict(temperature=temp, repeat_penalty=1.0)

    def generate(self, prompt, *, max_tokens: int, temp: float, **_kw) -> str:
        out = self._post("/completion", {"prompt": prompt, "n_predict": max_tokens,
                                         "cache_prompt": True, **self._sampling(temp)})
        return out.get("content") or ""

    def generate_chat(self, messages: list[dict], *, max_tokens: int,
                      temp: float, cache_key: str = "repair") -> str:
        out = self._post("/v1/chat/completions",
                         {"messages": messages, "max_tokens": max_tokens,
                          "cache_prompt": True, **self._sampling(temp)})
        t = out.get("timings") or {}
        if t:
            print(f"[flow] cleanup model: {t.get('prompt_n')} new prompt tokens "
                  f"({t.get('cache_n', 0)} cached), {t.get('predicted_n')} generated "
                  f"in {(t.get('prompt_ms', 0) + t.get('predicted_ms', 0)) / 1000:.2f}s",
                  flush=True)
        return ((out.get("choices") or [{}])[0].get("message") or {}).get("content") or ""

    def warm_up(self) -> float:
        t0 = time.monotonic()
        self.generate("hi", max_tokens=1, temp=0.0)
        return time.monotonic() - t0


def _tail(path, n: int = 600) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-n:].strip()
    except OSError:
        return ""


_REPAIRER = None


def get_local_repairer(repo_id: str) -> LlamaServerRepairer:
    """flow._get_local_repairer for Windows (the singleton lives in flow too,
    so FlowApp's `_LOCAL_REPAIRER is not None` checks keep working)."""
    rep = flow._LOCAL_REPAIRER
    if rep is not None and rep.repo_id == repo_id:
        return rep
    with flow._local_repair_lock:
        if flow._LOCAL_REPAIRER is None or flow._LOCAL_REPAIRER.repo_id != repo_id:
            old, flow._LOCAL_REPAIRER = flow._LOCAL_REPAIRER, None
            if old is not None:      # free the old model before loading another
                old.close()
            flow._LOCAL_REPAIRER = LlamaServerRepairer(repo_id)
        return flow._LOCAL_REPAIRER


def build_transcriber(cfg: dict) -> OnnxParakeetTranscriber:
    """flow.build_transcriber for Windows: Parakeet only (the language setting
    picks v3 for anything but English, exactly as on the Mac)."""
    return OnnxParakeetTranscriber(
        flow._resolve_parakeet_model(cfg), cfg.get("language", "en"),
        normalize=cfg.get("normalize_audio", True),
        normalize_peak=cfg.get("normalize_peak", 0.95),
        normalize_method=cfg.get("normalize_method", "rms"),
        normalize_rms_dbfs=cfg.get("normalize_rms_dbfs", -20.0),
        warmup=cfg.get("warmup_on_start", True))
