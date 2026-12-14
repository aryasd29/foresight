"""Build the submission ZIP: the committed repository plus a backend/.env holding the judges' AI key.

    cd backend
    .venv/Scripts/python -m scripts.make_submission        (Windows)
    .venv/bin/python -m scripts.make_submission            (macOS, Linux)

The ZIP holds exactly what is committed (the same files as GitHub), so commit first. Your own
backend/.env, saved days, accounts, the audit log, node_modules and .venv are never included.
The judges' key comes from backend/.env.judges, which is git-ignored. No key is ever printed.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
LIMIT_MB = 20
NEVER = re.compile(r"(^|/)\.env$|\.env\.judges$|backend/data/(state|users|audit|stores|links|secret|foresight\.db)|node_modules/|\.venv/|__pycache__/")


def stop(msg: str) -> None:
    print(f"\nStopped: {msg}")
    sys.exit(1)


def read_key(path: Path) -> str:
    if not path.exists():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("FORESIGHT_AI_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"')
    return ""


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def key_works(key: str) -> bool | None:
    """True if Groq accepts the key, False if it refuses it, None if Groq can't be reached."""
    req = urllib.request.Request("https://api.groq.com/openai/v1/models",
                                 headers={"Authorization": f"Bearer {key}", "User-Agent": "foresight-submission"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        return False if e.code in (401, 403) else None
    except (urllib.error.URLError, TimeoutError):
        return None


def judges_env(key: str) -> str:
    """backend/.env.example with the judges' key and a fixed session secret filled in."""
    text = (BACKEND / ".env.example").read_text(encoding="utf-8")
    text = re.sub(r"(?m)^FORESIGHT_AI_API_KEY=.*$", f"FORESIGHT_AI_API_KEY={key}", text)
    text = re.sub(r"(?m)^FORESIGHT_SECRET_KEY=.*$", f"FORESIGHT_SECRET_KEY={secrets.token_hex(32)}", text)
    head = ("# Settings for the Tek-Qubit judges' copy of Foresight. The AI key below was made for judging\n"
            "# only and will be deleted once judging is over. Please don't share it.\n\n")
    return head + text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--key-file", type=Path, default=BACKEND / ".env.judges")
    ap.add_argument("--out", type=Path, default=ROOT / "submission" / "Foresight-TeamVortex.zip")
    ap.add_argument("--skip-check", action="store_true", help="don't ask Groq whether the key works")
    ap.add_argument("--allow-uncommitted", action="store_true", help="build even if there are uncommitted changes (they are left out)")
    a = ap.parse_args()

    if git("status", "--porcelain", "--untracked-files=no").strip() and not a.allow_uncommitted:
        stop("there are uncommitted changes. The ZIP is built from the last commit, so commit them first.")

    key = read_key(a.key_file)
    if not key:
        stop(f"no key in {a.key_file.name}. Paste the judges' key after FORESIGHT_AI_API_KEY= in that file and save it.")
    own = read_key(BACKEND / ".env")
    if own and key == own:
        stop("that is the same key as your own in backend/.env. Create a separate key just for the judges.")
    if not a.skip_check:
        ok = key_works(key)
        if ok is False:
            stop("Groq refused the judges' key. Check that it was copied whole and hasn't been deleted.")
        print("Groq accepts the judges' key." if ok else "Couldn't reach Groq to test the key; building anyway.")

    buf = io.BytesIO(git("archive", "--format=zip", "--prefix=foresight/", "HEAD"))
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("foresight/backend/.env", judges_env(key))

    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        names = z.namelist()
        bad = [n for n in names if n != "foresight/backend/.env" and NEVER.search(n)]
        if bad:
            stop(f"the ZIP would contain files that must stay private: {bad[:5]}")
        if own:
            leaked = [n for n in names if not n.endswith("/") and own.encode() in z.read(n)]
            if leaked:
                stop(f"your own key appears in {leaked[:3]}. Nothing was written.")

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_bytes(buf.getvalue())
    mb = a.out.stat().st_size / 1_048_576
    commit = git("log", "-1", "--format=%h %s").decode().strip()
    print(json.dumps({"zip": str(a.out), "size_mb": round(mb, 2), "files": len([n for n in names if not n.endswith("/")]),
                      "commit": commit, "under_limit": mb < LIMIT_MB}, indent=2))
    if mb >= LIMIT_MB:
        stop(f"the ZIP is {mb:.1f} MB, over the {LIMIT_MB} MB limit.")


if __name__ == "__main__":
    main()
