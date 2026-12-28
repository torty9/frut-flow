"""CI: judge the built app's --selftest report.

    python windows/tests/check_selftest.py selftest.json

Fails unless the frozen app ran in UTF-8 mode, transcribed the test sentence
with the real Parakeet model, and ran the cleanup model through llama-server
(the writing styles either applied or were refused by the faithfulness guard —
both are correct behaviour; an exception is not). Whether GitHub named the newest
version is only printed; a problem with the root certificates fails.
"""

import json
import re
import sys


def main(path: str, speech: bool = True) -> int:
    with open(path, encoding="utf-8") as f:
        r = json.load(f)
    problems = []
    if r.get("error"):
        problems.append(f"error: {r['error']}\n{r.get('traceback', '')}")
    if not r.get("frozen"):
        problems.append("not run from the frozen app")
    if not r.get("utf8_mode"):
        problems.append("the frozen app is not in UTF-8 mode")
    raw = (r.get("raw") or "").lower()
    words = set(re.findall(r"[a-z]+", raw))
    expected = {"meeting", "thursday", "friday", "henrik", "deployment", "issues"}
    hit = words & expected
    print(f"transcript: {r.get('raw')!r}")
    print(f"recognised {len(hit)}/{len(expected)} key words: {sorted(hit)}")
    if speech and len(hit) < 4:
        problems.append("the transcript doesn't contain the test sentence "
                        "(no Windows TTS voice on the runner, or ASR broke)")
    if speech:
        for key in ("local", "polish", "email", "notes"):
            if not r.get(key):
                problems.append(f"no '{key}' output")
    for key in ("asr_s", "local_s", "polish_s"):
        print(f"{key}: {r.get(key)}")
    newest_error = r.get("newest_release_error") or ""
    print(f"newest version, says GitHub: {r.get('newest_release') or newest_error}")
    if "CERTIFICATE_VERIFY_FAILED" in newest_error:
        problems.append(f"the app doesn't trust GitHub's certificate: {newest_error}")
    if r.get("certifi_error"):
        problems.append(f"the app carries no root certificates: {r['certifi_error']}")
    if problems:
        print("SELF-TEST FAILED:\n- " + "\n- ".join(problems))
        return 1
    print("self-test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], speech="--no-speech" not in sys.argv[2:]))
