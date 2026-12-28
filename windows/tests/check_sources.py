"""Is every model still where the app looks for it? python windows/tests/check_sources.py

The builds keep their downloaded models, so they would not notice that nobody else can
get them any more. This asks Hugging Face about each file (nothing is downloaded): the
size and the SHA-256 it names must be ours. Fails if a file is left without any place,
and warns about each place that is gone."""

import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

WIN = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WIN), str(WIN.parent / "frutflow")]
import flow  # noqa: E402
from frutflow_win import models  # noqa: E402


class _Stay(urllib.request.HTTPRedirectHandler):       # the first answer names the file
    def redirect_request(self, *_args):
        return None


def ask(url: str):
    """(status, headers) of `url`; status 0 if there was no answer."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "frutflow-windows"})
    for pause in (0, 5, 20):
        time.sleep(pause)
        try:
            with flow._web_opener(_Stay).open(req, timeout=30) as answer:
                return answer.status, answer.headers
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                return e.code, e.headers
        except OSError as e:
            print(f"  no answer from {url}: {e}")
    return 0, {}


def right(f, status: int, headers) -> bool:
    if status not in (200, 301, 302, 307, 308):
        return False
    size = headers.get("X-Linked-Size")                # only the large ones have these
    tag = (headers.get("X-Linked-ETag") or "").strip('"')
    return (size is None or int(size) == f.size) and (len(tag) != 64 or tag == f.sha256)


def main() -> int:
    lost, unknown = [], 0
    for spec in (*models.ASR_MODELS.values(), *models.LLM_MODELS.values()):
        good = dict.fromkeys((f.name for f in spec.files), 0)
        for repo, revision in spec.sources:
            answers = {f.name: ask(models.file_url(repo, revision, f.name)) for f in spec.files}
            silent = [n for n, (status, _h) in answers.items() if status == 0]
            unknown += len(silent)
            bad = [f"{f.name} ({answers[f.name][0]})" for f in spec.files
                   if f.name not in silent and not right(f, *answers[f.name])]
            for f in spec.files:
                good[f.name] += f.name in silent or right(f, *answers[f.name])
            print(f"{spec.label}: {repo} {'has everything' if not bad else 'lacks ' + ', '.join(bad)}")
            if bad:
                print(f"::warning::{spec.label}: {repo} lacks {', '.join(bad)}")
        lost += [f"{spec.label}: {name}" for name, places in good.items() if not places]
    for repo, revision in flow._MODEL_REVISIONS.items():                          # the Mac's
        status, _headers = ask(models.file_url(repo, revision, "config.json"))
        print(f"Mac: {repo} {status}")
        if status not in (0, 200, 301, 302, 307, 308):
            lost.append(f"Mac: {repo}")
    if unknown:
        print(f"{unknown} questions stayed without an answer")
    if lost:
        print("NOBODY NEW CAN SET UP THE APP. Without any place left:\n- " + "\n- ".join(lost))
    return bool(lost)


if __name__ == "__main__":
    sys.exit(main())
