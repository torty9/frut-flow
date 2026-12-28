"""Text normalisation and accuracy metrics for the benchmark (stdlib only).

The normaliser makes spellings of the SAME spoken words compare equal: case,
punctuation, digits vs number words ("3 pm" / "three PM"), money ("$42.50" /
"42 dollars and 50 cents"), ordinals ("14th" / "fourteenth"), clock times
("3:45" / "three forty five"). It deliberately does NOT merge different words
("don't" / "do not", "their" / "there", "früt" / "fruit").
"""
from __future__ import annotations

import re
import unicodedata

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000, "billion": 10 ** 9}
_ORDINALS = {w: i for i, w in enumerate(
    "zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh "
    "twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth "
    "nineteenth".split())}
_ORDINALS.update({w: 10 * i for i, w in enumerate(
    "twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth"
    .split(), 2)})
_ORDINALS.update({"hundredth": 100, "thousandth": 1000})

_TOKEN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+(?:'[^\W\d_]+)*")


def _pre(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").replace("’", "'").replace("‘", "'")
    t = t.casefold()
    t = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", t)                  # a.m. / p.m.
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)                  # 1,280
    t = re.sub(r"[$]\s?(\d+)\.(\d\d)(?!\d)",
               lambda m: f"{m[1]} dollars" + (f" {int(m[2])} cents" if int(m[2]) else ""), t)
    t = re.sub(r"[$]\s?(\d+(?:\.\d+)?)(\s(?:hundred|thousand|million|billion)\b)?",
               lambda m: f"{m[1]}{m[2] or ''} dollars", t)
    t = t.replace("%", " percent ")
    t = re.sub(r"(?<!\d)(\d{1,2})\.([0-5]\d)(?=\s?[ap]m\b)", r"\1:\2", t)   # 3.45 pm
    t = re.sub(r"(?<=\d)\s?ms\b", " milliseconds", t)
    t = re.sub(r"(?<=\d):00(?!\d)", " ", t)                        # 3:00 -> 3
    t = re.sub(r"(?<=\d):0(?=\d)", " oh ", t)                      # 3:05 -> 3 oh 5
    t = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", t)                   # 14th -> 14
    return t


def _number_at(toks: list, i: int):
    """(value, next index) for the number phrase starting at toks[i], else None."""
    total = current = 0
    j, last = i, None            # last: what the previous word was
    while j < len(toks):
        w = toks[j]
        nxt = toks[j + 1] if j + 1 < len(toks) else ""
        if w in _UNITS:
            v = _UNITS[w]
            if last == "unit" or (last == "ten" and not 1 <= v <= 9):
                break
            current += v
            last = "unit"
        elif w in _TENS:
            if last in ("unit", "ten"):
                break
            current += _TENS[w]
            last = "ten"
        elif w in _ORDINALS:
            v = _ORDINALS[w]
            if last == "unit" or (last == "ten" and not 1 <= v <= 9):
                break
            current += v
            j += 1
            return total + current, j
        elif w in _SCALES and (last is not None):
            if w == "hundred":
                current = max(current, 1) * 100
            else:
                total += max(current, 1) * _SCALES[w]
                current = 0
            last = "scale"
        elif w == "a" and last is None and nxt in _SCALES:
            current = 1
            last = "unit"
        elif w == "and" and last == "scale" and (nxt in _UNITS or nxt in _TENS):
            pass
        else:
            break
        j += 1
    if last is None:
        return None
    return total + current, j


def words(text: str) -> list:
    """The canonical word list used for WER."""
    toks = _TOKEN.findall(_pre(text))
    out, i = [], 0
    while i < len(toks):
        w = toks[i]
        # "8 thousand", "2.5 million"
        if w[0].isdigit():
            if i + 1 < len(toks) and toks[i + 1] in _SCALES:
                v = float(w)
                while i + 1 < len(toks) and toks[i + 1] in _SCALES:
                    v *= _SCALES[toks[i + 1]]
                    i += 1
                w = str(int(v)) if v == int(v) else str(v)
            elif "." not in w:
                w = str(int(w))
            out.append(w)
            i += 1
            continue
        num = _number_at(toks, i)
        if num is not None:
            value, i = num
            if i + 1 < len(toks) and toks[i] == "point" and toks[i + 1] in _UNITS:
                frac, i = "", i + 1
                while i < len(toks) and toks[i] in _UNITS and _UNITS[toks[i]] < 10:
                    frac += str(_UNITS[toks[i]])
                    i += 1
                number = float(f"{value}.{frac}")
                while i < len(toks) and toks[i] in _SCALES:     # "two point five million"
                    number, i = number * _SCALES[toks[i]], i + 1
                out.append(str(int(number)) if number == int(number) else f"{number:g}")
            else:
                out.append(str(value))
            continue
        out.append({"ok": "okay"}.get(w, w))
        i += 1
    # "3 oh 5" (spoken or from 3:05) and "42 dollars and 50 cents"
    res = []
    for k, w in enumerate(out):
        nxt = out[k + 1] if k + 1 < len(out) else ""
        if w == "oh" and res and res[-1].isdigit() and nxt.isdigit():
            continue
        if w == "and" and res and res[-1] == "dollars" and nxt.isdigit() \
                and out[k + 2:k + 3] == ["cents"]:
            continue
        res.append(w)
    return res


def align(ref: list, hyp: list) -> list:
    """Levenshtein alignment: [(op, ref_index|None, hyp_index|None)], op in = S D I."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        d[i][0] = i
    for j in range(1, m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]),
                          d[i - 1][j] + 1, d[i][j - 1] + 1)
    ops, i, j = [], n, m
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            ops.append(("=" if ref[i - 1] == hyp[j - 1] else "S", i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            ops.append(("D", i - 1, None))
            i -= 1
        else:
            ops.append(("I", None, j - 1))
            j -= 1
    return ops[::-1]


def score(ref_text: str, hyp_text: str) -> dict:
    """errors, ref length, per-reference-word correctness, insertions."""
    return score_words(words(ref_text), hyp_text)


def score_words(ref: list, hyp_text: str) -> dict:
    hyp = words(hyp_text)
    ops = align(ref, hyp)
    correct = [False] * len(ref)
    for op, i, _ in ops:
        if op == "=":
            correct[i] = True
    return {"errors": sum(op != "=" for op, _, _ in ops), "n": len(ref),
            "correct": correct, "insertions": sum(op == "I" for op, _, _ in ops)}


_SURFACE = re.compile(r"(\d+(?:[.,:]\d+)*|[^\W\d_]+(?:['’][^\W\d_]+)*)([^\w\s]*)")


def adjust(ref: list, changes: list) -> list:
    """`ref` with each {"left", "ref", "hyp"} difference replaced by what was heard."""
    out = list(ref)
    for c in changes:
        n = len(c["ref"])
        for i in range(len(out) - n + 1):
            left = out[i - 1] if i else ""
            if left == c["left"] and out[i:i + n] == c["ref"]:
                out[i:i + n] = c["hyp"]
                break
    return out


def punct_caps(ref_text: str, hyp_text: str) -> dict:
    """Capitalisation and sentence-ending errors on the words both texts share."""
    r, h = _SURFACE.findall(ref_text or ""), _SURFACE.findall(hyp_text or "")
    key = lambda w: w.replace("’", "'").casefold()
    cap = end = matched = 0
    for op, i, j in align([key(w) for w, _ in r], [key(w) for w, _ in h]):
        if op != "=":
            continue
        matched += 1
        (rw, rp), (hw, hp) = r[i], h[j]
        if rw[0].isalpha() and rw[0].isupper() != hw[0].isupper():
            cap += 1
        mark = lambda p: next((c for c in p if c in ".?!"), "")
        if mark(rp) != mark(hp):
            end += 1
    return {"cap": cap, "end": end, "matched": matched}


def name_hits(names: list, text: str) -> int:
    """How many of `names` appear with exactly this spelling and capitalisation."""
    return sum(bool(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text or ""))
               for n in names)


def percentile(values: list, p: float) -> float:
    v = sorted(values)
    if not v:
        return float("nan")
    k = (len(v) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)
