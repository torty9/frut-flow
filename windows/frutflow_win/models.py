"""The on-device models früt Flow for Windows downloads, and the downloader.

The macOS build runs Parakeet and the cleanup model through Apple's MLX, which
only exists on Apple Silicon. Windows runs the SAME models in portable formats:

    Parakeet TDT 0.6B v2 / v3   ONNX (int8), through onnx-asr + ONNX Runtime
    Qwen2.5 1.5B Instruct       GGUF (Q4_K_M), through llama.cpp

config.json keeps the macOS model ids ("mlx-community/parakeet-tdt-0.6b-v2",
"mlx-community/Qwen2.5-1.5B-Instruct-4bit"), so settings mean the same thing on
both systems and flow.py's validation is untouched; this table maps each id to
the files that implement it here.

Every file is pinned to a repository revision AND checked against its SHA-256
after download, so what runs on your friend's PC is byte-for-byte what was
tested. That also allows several places for one model: in December 2026 the
author of the speech models rebuilt both repositories, the pinned revisions were
gone, and nobody could set up the app any more. Downloads resume after an
interruption. tests/check_sources.py asks whether every file is still there.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import flow


def models_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "frutflow" / "models"


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class ModelSpec:
    key: str                    # the config.json id (macOS model id)
    label: str                  # what Settings shows
    kind: str                   # "asr" | "llm"
    repo: str
    revision: str
    files: tuple[ModelFile, ...]
    runtime_name: str = ""      # onnx-asr model name (asr) / gguf file (llm)
    mirrors: tuple[tuple[str, str], ...] = ()   # (repo, revision): the same files again
    notes: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def sources(self) -> tuple[tuple[str, str], ...]:
        return ((self.repo, self.revision), *self.mirrors)

    @property
    def directory(self) -> Path:
        return models_dir() / self.repo.replace("/", "--") / self.revision[:12]


_PARAKEET_FILES_V2 = (
    ModelFile("config.json", 97,
              "666903c76b9798caf2c210afd4f6cd60b08a8dbf9800ec8d7a3bc0d2148ac466"),
    ModelFile("vocab.txt", 9384,
              "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d"),
    ModelFile("nemo128.onnx", 139764,
              "a9fde1486ebfcc08f328d75ad4610c67835fea58c73ba57e3209a6f6cf019e9f"),
    ModelFile("decoder_joint-model.int8.onnx", 8998286,
              "a449f49acd68979d418651dd2dcb737cc0f1bf0225e009e29ee326354edbf7d3"),
    ModelFile("encoder-model.int8.onnx", 652184014,
              "3e0581fda6ab843888b51e56d7ee78b6d5bc3237ec113af1f732d1d5286aa155"),
)
_PARAKEET_FILES_V3 = (
    ModelFile("config.json", 97,
              "666903c76b9798caf2c210afd4f6cd60b08a8dbf9800ec8d7a3bc0d2148ac466"),
    ModelFile("vocab.txt", 93939,
              "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d"),
    ModelFile("nemo128.onnx", 139764,
              "a9fde1486ebfcc08f328d75ad4610c67835fea58c73ba57e3209a6f6cf019e9f"),
    ModelFile("decoder_joint-model.int8.onnx", 18202004,
              "eea7483ee3d1a30375daedc8ed83e3960c91b098812127a0d99d1c8977667a70"),
    ModelFile("encoder-model.int8.onnx", 652183999,
              "6139d2fa7e1b086097b277c7149725edbab89cc7c7ae64b23c741be4055aff09"),
)

ASR_MODELS = {
    "mlx-community/parakeet-tdt-0.6b-v2": ModelSpec(
        "mlx-community/parakeet-tdt-0.6b-v2", "Parakeet v2 (English)", "asr",
        "istupakov/parakeet-tdt-0.6b-v2-onnx",
        "0bbb45a3365852604aef28b538a8f066f4ccaa85", _PARAKEET_FILES_V2,
        runtime_name="nemo-parakeet-tdt-0.6b-v2", mirrors=(
            ("PalatineVision/parakeet-tdt-0.6b-v2-onnx",
             "052046e18a9a122a786357e4fab1c0de0f7b9816"),
            ("flowmind-app/parakeet-tdt-0.6b-v2-onnx",
             "09a1206ca4a6744be3cf73fa8f49f96f7f1d3984"),
            ("Unravler/parakeet-tdt-0.6b-v2-onnx",
             "b441e556393fcefd2d041988660ff3e77d7c4a7d"),
            ("WisemeAI/parakeet-tdt-0.6b-v2-int8",
             "67ba3b8be1f710c74b8506eb3959193456bb0aa7"))),
    "mlx-community/parakeet-tdt-0.6b-v3": ModelSpec(
        "mlx-community/parakeet-tdt-0.6b-v3", "Parakeet v3 (25 languages)", "asr",
        "istupakov/parakeet-tdt-0.6b-v3-onnx",
        "8f23f0c03c8761650bdb5b40aaf3e40d2c15f1ce", _PARAKEET_FILES_V3,
        runtime_name="nemo-parakeet-tdt-0.6b-v3", mirrors=(
            ("PalatineVision/parakeet-tdt-0.6b-v3-onnx",
             "dd8c3667d2d809c335e70e874a8c832006c45cbc"),
            ("DictionLabs/parakeet-tdt-0.6b-v3-onnx",
             "9b3286ec44a7b31432247ca92ba9da9c84142f45"),
            ("CoderViking/parakeet-tdt-0.6b-v3-onnx",
             "ad1849a1fe068959738cdbf30f5c823b0e49553e"),
            ("WisemeAI/parakeet-tdt-0.6b-v3-int8",
             "b49f325517be55a28b4b03accad19d3a17c7180c"))),
}

LLM_MODELS = {
    "mlx-community/Qwen2.5-1.5B-Instruct-4bit": ModelSpec(
        "mlx-community/Qwen2.5-1.5B-Instruct-4bit", "Qwen2.5 1.5B", "llm",
        "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "91cad51170dc346986eccefdc2dd33a9da36ead9",
        (ModelFile("qwen2.5-1.5b-instruct-q4_k_m.gguf", 1117320736,
                   "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"),),
        runtime_name="qwen2.5-1.5b-instruct-q4_k_m.gguf"),
    "mlx-community/Llama-3.2-1B-Instruct-4bit": ModelSpec(
        "mlx-community/Llama-3.2-1B-Instruct-4bit", "Llama 3.2 1B (lighter)", "llm",
        "bartowski/Llama-3.2-1B-Instruct-GGUF",
        "067b946cf014b7c697f3654f621d577a3e3afd1c",
        (ModelFile("Llama-3.2-1B-Instruct-Q4_K_M.gguf", 807694464,
                   "6f85a640a97cf2bf5b8e764087b1e83da0fdb51d7c9fab7d0fece9385611df83"),),
        runtime_name="Llama-3.2-1B-Instruct-Q4_K_M.gguf"),
    "mlx-community/Qwen2.5-3B-Instruct-4bit": ModelSpec(
        "mlx-community/Qwen2.5-3B-Instruct-4bit", "Qwen2.5 3B (sharper)", "llm",
        "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "7dabda4d13d513e3e842b20f0d435c732f172cbe",
        (ModelFile("qwen2.5-3b-instruct-q4_k_m.gguf", 2104932768,
                   "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d"),),
        runtime_name="qwen2.5-3b-instruct-q4_k_m.gguf"),
}

DEFAULT_ASR = "mlx-community/parakeet-tdt-0.6b-v2"
DEFAULT_LLM = "mlx-community/Qwen2.5-1.5B-Instruct-4bit"


def asr_spec(key: str) -> ModelSpec:
    return ASR_MODELS.get(key) or ASR_MODELS[DEFAULT_ASR]


def llm_spec(key: str) -> ModelSpec:
    return LLM_MODELS.get(key) or LLM_MODELS[DEFAULT_LLM]


_VERIFIED = ".verified"


def is_installed(spec: ModelSpec) -> bool:
    d = spec.directory
    if not (d / _VERIFIED).is_file():
        return False
    for f in spec.files:
        p = d / f.name
        try:
            if p.stat().st_size != f.size:
                return False
        except OSError:
            return False
    return True


def installed_bytes(spec: ModelSpec) -> int:
    """Bytes already on disk for this model, finished or partial (for a
    progress bar that resumes where an interrupted download stopped)."""
    total = 0
    for f in spec.files:
        for p in (spec.directory / f.name, spec.directory / (f.name + ".part")):
            try:
                total += min(p.stat().st_size, f.size)
                break
            except OSError:
                continue
    return total


class DownloadCancelled(Exception):
    pass


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(spec: ModelSpec) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(spec.key + spec.revision, threading.Lock())


def file_url(repo: str, revision: str, name: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/{revision}/{urllib.parse.quote(name)}"


def ensure(spec: ModelSpec, progress=None, cancel: threading.Event | None = None,
           log=print) -> Path:
    """Make sure every file of `spec` is on disk and verified; return its folder.

    `progress(done_bytes, total_bytes)` is called as data arrives (from this
    thread). Setting `cancel` stops at the next chunk with DownloadCancelled;
    the partial file stays and the next call resumes it."""
    with _lock_for(spec):
        if is_installed(spec):
            return spec.directory
        d = spec.directory
        d.mkdir(parents=True, exist_ok=True)
        (d / _VERIFIED).unlink(missing_ok=True)
        total = spec.size
        done_before = 0
        log(f"[flow] downloading {spec.label} ({total / 1e6:.0f} MB, one time) "
            f"from huggingface.co/{spec.repo} ...")
        for f in spec.files:
            final = d / f.name
            if final.is_file() and final.stat().st_size == f.size and (
                    _sha256(final) == f.sha256):
                done_before += f.size
                if progress:
                    progress(done_before, total)
                continue
            _download_file(spec, f, final, done_before, total, progress, cancel)
            done_before += f.size
        (d / _VERIFIED).write_text(spec.revision + "\n", encoding="utf-8")
        log(f"[flow] {spec.label} downloaded and verified.")
        return d


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _WrongFile(OSError):
    """All of it arrived, but it isn't the file we know."""


def _download_file(spec, f: ModelFile, final: Path, done_before: int, total: int,
                   progress, cancel) -> None:
    part = final.with_name(final.name + ".part")
    sources = list(spec.sources)
    attempts = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have > f.size:
            part.unlink()
            have = 0
        try:
            if have < f.size:
                req = urllib.request.Request(file_url(*sources[0], f.name), headers={
                    "User-Agent": "frutflow-windows",
                    **({"Range": f"bytes={have}-"} if have else {}),
                })
                with flow._web_opener().open(req, timeout=30) as resp:
                    if have and resp.status != 206:
                        have = 0          # server ignored the range: start over
                    mode = "ab" if have else "wb"
                    last = 0.0
                    with open(part, mode) as out:
                        while True:
                            if cancel is not None and cancel.is_set():
                                raise DownloadCancelled()
                            chunk = resp.read(1 << 20)
                            if not chunk:
                                break
                            out.write(chunk)
                            have += len(chunk)
                            now = time.monotonic()
                            if progress and now - last > 0.1:
                                last = now
                                progress(done_before + min(have, f.size), total)
            if part.stat().st_size != f.size:
                raise OSError(f"{f.name}: got {part.stat().st_size} of {f.size} bytes")
            if _sha256(part) != f.sha256:
                part.unlink()
                raise _WrongFile(f"{f.name}: checksum mismatch (download corrupted)")
            os.replace(part, final)
            if progress:
                progress(done_before + f.size, total)
            return
        except DownloadCancelled:
            raise
        except Exception as e:
            gone = isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404, 410, 451)
            if (gone or isinstance(e, _WrongFile)) and len(sources) > 1:
                print(f"[flow] {sources.pop(0)[0]} doesn't have {f.name} any more ({e}); "
                      f"asking {sources[0][0]}.", flush=True)
                continue
            attempts += 1
            if attempts >= 4:
                raise
            time.sleep(min(10, 2 ** attempts))
