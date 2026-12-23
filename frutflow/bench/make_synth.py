#!/usr/bin/env python3
"""Deterministic synthetic clips for the benchmark, made with macOS `say`.

    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/make_synth.py

Cached in frutflow/bench/cache/synth/ (git-ignored); only missing clips are
rendered. Everything measured on these clips is SYNTHETIC speech: clean TTS is
far easier than a person, so read it as a regression signal, not as accuracy.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

BENCH = Path(__file__).resolve().parent
CACHE = BENCH / "cache" / "synth"
RATE = 16_000
VERSION = 1            # bump to re-render everything

VOICES = [("Samantha", "en_US"), ("Daniel", "en_GB"), ("Karen", "en_AU"),
          ("Rishi", "en_IN"), ("Tara", "en_IN")]
SPEEDS = [165, 185, 210]
VARIANTS = ["quiet", "noise", "cut_head", "cut_tail", "click"]
VARIANT_BASE = ["s01", "s03", "s04", "s05", "s06", "s09", "m04", "m05", "m06", "x02"]
ONE_WORDS = ["Yes.", "No.", "Okay.", "Stop.", "Done.", "Thanks."]
LONG_TARGETS = [135, 165, 195]


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (RATE, 1, 2), path
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32767


def write_wav(path: Path, audio: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).round().astype("<i2").tobytes())


def _say(text: str, voice: str, speed: int) -> np.ndarray:
    """Speech with leading/trailing silence trimmed."""
    key = hashlib.sha256(f"{VERSION}|{voice}|{speed}|{text}".encode()).hexdigest()[:20]
    raw = CACHE / "tts" / f"{key}.wav"
    if not raw.is_file():
        raw.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "s.wav"
            subprocess.run(["/usr/bin/say", "-v", voice, "-r", str(speed), "-o", str(out),
                            "--data-format=LEI16@16000", "-f", "-"],
                           input=text, text=True, check=True, timeout=120)
            audio = read_wav(out)
        loud = np.flatnonzero(np.abs(audio) > 0.01)
        if not loud.size:
            raise RuntimeError(f"`say -v {voice}` produced silence")
        write_wav(raw, audio[max(0, loud[0] - 80): loud[-1] + 80])
    return read_wav(raw)


def _rms(a: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(a, dtype=np.float64))))


def _rng(key: str):
    return np.random.default_rng(int(hashlib.sha256(key.encode()).hexdigest()[:12], 16))


def _pad(a: np.ndarray, key: str, head=0.25, tail=0.25) -> np.ndarray:
    """Silence around the speech, over a faint (-75 dBFS) room floor."""
    out = np.concatenate([np.zeros(int(head * RATE)), a, np.zeros(int(tail * RATE))])
    return (out + _rng(key).standard_normal(out.size) * 1.8e-4).astype(np.float32)


def _variant(speech: np.ndarray, variant: str, key: str) -> np.ndarray:
    if variant == "cut_head":
        return _pad(speech[int(0.08 * RATE):], key, head=0.0)
    if variant == "cut_tail":
        return _pad(speech[:-int(0.08 * RATE)], key, tail=0.0)
    a = _pad(speech, key)
    if variant == "quiet":
        a = a * (10 ** (-45 / 20) / _rms(speech))
    elif variant == "noise":                         # pink-ish noise, 15 dB SNR
        white = _rng(key + "n").standard_normal(a.size)
        spec = np.fft.rfft(white)
        spec /= np.sqrt(np.arange(spec.size) + 1.0)
        noise = np.fft.irfft(spec, a.size)
        a = a + noise * (_rms(speech) / _rms(noise) / 10 ** (15 / 20))
    elif variant == "click":                         # key click after the speech
        t = np.arange(int(0.012 * RATE))
        click = _rng(key + "c").standard_normal(t.size) * np.exp(-t / 30.0)
        click *= 0.9 / np.abs(click).max()
        start = a.size - int(0.12 * RATE)
        a[start:start + t.size] += click
    return np.clip(a, -1, 1).astype(np.float32)


def specs() -> list:
    """Every clip this set consists of, without rendering anything."""
    data = json.loads((BENCH / "prompts.json").read_text("utf-8"))
    texts = data["prompts"] + data["synth_extra"]
    by_id = {p["id"]: p for p in texts}
    out = []

    def add(cid, variant, parts, **meta):
        bucket = {"one_word": "short", "chunk_join": "xlong"}.get(variant) or meta["src"][0]["bucket"]
        out.append({"id": cid, "variant": variant, "parts": parts, "bucket": bucket,
                    "reference": " ".join(p["text"] for p in meta["src"]),
                    "ideal": " ".join(p.get("ideal", p["text"]) for p in meta["src"]),
                    "names": sorted({n for p in meta["src"] for n in p.get("names", [])}),
                    "tags": sorted({t for p in meta["src"] for t in p.get("tags", [])})})

    voice_of = {}
    for i, p in enumerate(texts):
        voice, speed = VOICES[i % len(VOICES)][0], SPEEDS[i % len(SPEEDS)]
        if p["bucket"] == "long":
            speed = 150                      # keeps the long prompts near 35 s
        voice_of[p["id"]] = (voice, speed)
        variant = "quiet" if "whisper" in p.get("tags", []) else "clean"
        add(p["id"], variant, [(p["text"], voice, speed)], src=[p])
    for variant in VARIANTS:
        for pid in VARIANT_BASE:
            p = by_id[pid]
            add(f"{pid}-{variant}", variant, [(p["text"], *voice_of[pid])], src=[p])
    for i, word in enumerate(ONE_WORDS):
        add(f"w1-{i}", "one_word", [(word, VOICES[i % len(VOICES)][0], 185)],
            src=[{"text": word}])
    pool = [p for p in texts if "filler" not in p.get("tags", [])
            and "whisper" not in p.get("tags", [])]
    for i, target in enumerate(LONG_TARGETS):
        voice = VOICES[i][0]
        chosen, seconds, k = [], 0.0, i * 11
        while seconds < target:
            p = pool[k % len(pool)]
            chosen.append(p)
            seconds += len(p["text"].split()) / (185 / 60) + 0.6     # estimate
            k += 1
        add(f"xl{i + 1}", "chunk_join", [(p["text"], voice, 185) for p in chosen], src=chosen)
    return out


def render(spec: dict) -> np.ndarray:
    speech = [_say(*part) for part in spec["parts"]]
    cid, variant = spec["id"], spec["variant"]
    if variant == "chunk_join":
        gap = np.zeros(int(0.6 * RATE), dtype=np.float32)
        return _pad(np.concatenate([x for s in speech for x in (s, gap)]), cid)
    if variant == "one_word":
        return speech[0]
    return _pad(speech[0], cid) if variant == "clean" else _variant(speech[0], variant, cid)


def build(verbose: bool = False) -> list:
    """Render what is missing; return clips as dicts with a `path`."""
    CACHE.mkdir(parents=True, exist_ok=True)
    clips = []
    for spec in specs():
        key = hashlib.sha256(json.dumps([VERSION, spec["id"], spec["variant"], spec["parts"]])
                             .encode()).hexdigest()[:12]
        path = CACHE / f"{spec['id']}-{key}.wav"
        if not path.is_file():
            if verbose:
                print(f"rendering {spec['id']}", flush=True)
            tmp = path.with_suffix(".tmp")
            write_wav(tmp, render(spec))
            tmp.replace(path)
        clip = {k: v for k, v in spec.items() if k != "parts"}
        clip.update(path=str(path), set="synthetic", voice=spec["parts"][0][1],
                    duration_s=round((path.stat().st_size - 44) / 2 / RATE, 2))
        clips.append(clip)
    return clips


if __name__ == "__main__":
    all_clips = build(verbose=True)
    by = {}
    for c in all_clips:
        by.setdefault(c["variant"], []).append(c["duration_s"])
    for v, d in by.items():
        print(f"synthetic {v:11} n={len(d):3}  {min(d):6.2f}-{max(d):6.2f} s")
    print(f"total {len(all_clips)} synthetic clips, "
          f"{sum(c['duration_s'] for c in all_clips) / 60:.1f} min of audio -> {CACHE}")
