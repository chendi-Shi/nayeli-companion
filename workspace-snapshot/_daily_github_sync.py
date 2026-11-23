#!/usr/bin/env python3
"""Daily sync of nayeli-work code to stargatetrans/chat-llm.

Target: branch `nayeli-work-sync`, directory `nayeli/`.
Runs on the Mac via launchd at 18:00 on weekdays (com.nayeli.daily-github-sync).

Usage:
  python3 _daily_github_sync.py            # sync, commit, push
  python3 _daily_github_sync.py --dry-run  # sync files and report, no commit/push

Policy (owner decision 2026-11-20):
  - Only Python source (*.py) is pushed. Scripts, docs, json, html, logs and
    data are not pushed.
  - Own test and eval files are not pushed: names containing "test" or "eval".
  - Never pushed: models/outputs/rkllm/runs/logs/venv/caches, binaries, backups
    (*.bak*), .env*, board.local.toml, key/credential files, expect helpers.
  - Files > 2 MB are skipped.
  - Sanitization: LAN IPs -> <LAN_HOST>; local dev key -> <LOCAL_API_KEY>;
    a file that still contains a secret-looking string is NOT pushed.
  - Already-published files are never deleted just because the policy now
    excludes them. A file is removed from nayeli/ only when it is gone from
    nayeli-work entirely.
  - Commit only when something changed; push only when not --dry-run.
"""
import argparse
import datetime as dt
import fnmatch
import os
import re
import subprocess
import sys
import time

WORK = os.path.dirname(os.path.abspath(__file__))
CLONE = os.path.expanduser("~/Library/Application Support/nayeli-sync/chat-llm")
REMOTE = "https://github.com/stargatetrans/chat-llm.git"
BRANCH = "nayeli-work-sync"
DEST = "nayeli"
LOG_DIR = os.path.join(WORK, "logs", "daily_sync")

ALLOWED_EXT = {".py"}
MAX_BYTES = 2 * 1024 * 1024
WALK_SKIP_DIRS = {".git", ".venv", ".venv-rkllm", "venv", "__pycache__",
                  "node_modules", "models", "outputs", "rkllm", "runs"}
EXCLUDE_DIRS = {"logs", "hc32-board", "tmp", ".cache"} | WALK_SKIP_DIRS
EXCLUDE_GLOBS = ["*test*", "*_eval*", "*eval_*",          # own tests / evals
                 "*.bak*", "*.bak", "*.log", "*.pyc",
                 ".env*", "board.local.toml", "*.pem", "*.key", "*.p12",
                 "*secrets*", "*credentials*"]
IP_RE = re.compile(r"\b192\.168\.1\.\d{1,3}\b")
LOCAL_KEY = "nayeli-gen-local"  # local dev API key used by the 4090 gateway
SECRET_RES = [
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # hard-coded values only; "${ENV_VAR}" / "$VAR" references are fine
    re.compile(r"(?i)(password|passwd|api[_-]?key|secret|token)\s*[=:]\s*['\"](?!\$)[^'\"\s]{6,}['\"]"),
]
# git auth via the gh CLI login (chendi-Shi). The default osxkeychain entry
# is for another account and gets "Repository not found" on this repo.
GIT_AUTH = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]

log_lines = []


def log(msg):
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    log_lines.append(line)


def run(cmd, cwd=None, check=True):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r


def run_net(cmd, tries=3, wait=20):
    """clone/fetch/push over the network: GitHub connections time out now and then."""
    for i in range(1, tries + 1):
        try:
            return run(cmd)
        except RuntimeError as e:
            if i == tries:
                raise
            log(f"network step failed (try {i}/{tries}), retrying in {wait}s: {str(e)[:160]}")
            time.sleep(wait)


def policy_excluded(name):
    if os.path.splitext(name)[1].lower() not in ALLOWED_EXT:
        return True
    return any(fnmatch.fnmatch(name, g) for g in EXCLUDE_GLOBS)


def walk_all():
    """Every file in the workspace that still exists (for the deletion check)."""
    present = set()
    for root, dirs, files in os.walk(WORK):
        dirs[:] = [d for d in dirs if d not in WALK_SKIP_DIRS and not d.startswith(".")]
        for f in files:
            present.add(os.path.relpath(os.path.join(root, f), WORK).replace(os.sep, "/"))
    return present


def collect():
    """Return ({rel_path: bytes} to publish, [(rel, reason)] skipped, present set)."""
    present = walk_all()
    keep, skipped = {}, []
    for root, dirs, files in os.walk(WORK):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, WORK).replace(os.sep, "/")
            if policy_excluded(f):
                continue
            if os.path.getsize(full) > MAX_BYTES:
                skipped.append((rel, "too large"))
                continue
            try:
                text = open(full, "rb").read().decode("utf-8")
            except UnicodeDecodeError:
                skipped.append((rel, "not utf-8 text"))
                continue
            text = IP_RE.sub("<LAN_HOST>", text)
            text = text.replace(LOCAL_KEY, "<LOCAL_API_KEY>")
            if any(p.search(text) for p in SECRET_RES):
                skipped.append((rel, "contains secret-like string; NOT pushed"))
                continue
            keep[rel] = text.encode("utf-8")
    return keep, skipped, present


def ensure_clone():
    if not os.path.isdir(os.path.join(CLONE, ".git")):
        os.makedirs(os.path.dirname(CLONE), exist_ok=True)
        run_net(["git", *GIT_AUTH, "clone", REMOTE, CLONE])
    run_net(["git", *GIT_AUTH, "-C", CLONE, "fetch", "origin", BRANCH])
    run(["git", "-C", CLONE, "checkout", "-B", BRANCH, f"origin/{BRANCH}"])
    run(["git", "-C", CLONE, "reset", "--hard", f"origin/{BRANCH}"])
    # leftovers from earlier runs (untracked files) must not ride along
    run(["git", "-C", CLONE, "clean", "-fdq", "--", DEST], check=False)


def mirror(keep, present):
    dest_root = os.path.join(CLONE, DEST)
    existing = []
    if os.path.isdir(dest_root):
        for root, _, files in os.walk(dest_root):
            for f in files:
                existing.append(os.path.relpath(os.path.join(root, f), dest_root).replace(os.sep, "/"))
    for rel in existing:
        # delete only what is gone from the workspace, not what policy skips
        if rel not in keep and rel not in present:
            os.remove(os.path.join(dest_root, rel))
    for rel, data in keep.items():
        p = os.path.join(dest_root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
    for root, dirs, files in os.walk(dest_root, topdown=False):
        if not files and not dirs and root != dest_root:
            os.rmdir(root)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    today = dt.date.today()
    log(f"start daily sync ({'dry-run' if a.dry_run else 'live'}) {today}")

    keep, skipped, present = collect()
    log(f"publishing {len(keep)} .py files; skipped {len(skipped)} (secret or size)")
    for rel, why in skipped:
        log(f"WARNING skipped {rel}: {why}")

    ensure_clone()
    mirror(keep, present)
    run(["git", "-C", CLONE, "add", "-A", DEST])
    status = run(["git", "-C", CLONE, "status", "--porcelain", "--", DEST]).stdout.strip()
    if not status:
        log("no changes since last sync; nothing to commit")
        return finish(a)

    lines = status.splitlines()
    added = sum(1 for ln in lines if ln.startswith(("A", "??")))
    deleted = sum(1 for ln in lines if "D" in ln[:2])
    modified = len(lines) - added - deleted
    log(f"changes: {added} added, {modified} modified, {deleted} deleted")
    for ln in lines[:40]:
        log(f"  {ln}")
    if len(lines) > 40:
        log(f"  ... {len(lines) - 40} more")

    msg = (f"Daily sync nayeli-work {today:%Y-%m-%d}: "
           f"{added} added, {modified} modified, {deleted} deleted")
    if a.dry_run:
        log("dry-run: not committing")
        run(["git", "-C", CLONE, "reset", "-q"], check=False)
        return finish(a)
    run(["git", "-C", CLONE, "commit", "-m", msg])
    log(f"committed: {msg}")
    run_net(["git", *GIT_AUTH, "-C", CLONE, "push", "origin", BRANCH])
    log(f"pushed to {REMOTE} branch {BRANCH}")
    return finish(a)


def finish(a):
    os.makedirs(LOG_DIR, exist_ok=True)
    name = f"{dt.date.today():%Y%m%d}{'_dryrun' if a.dry_run else ''}.log"
    with open(os.path.join(LOG_DIR, name), "a", encoding="utf-8") as fh:
        fh.write("\n".join(log_lines) + "\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"ERROR {e}")
        finish(argparse.Namespace(dry_run=("--dry-run" in sys.argv)))
        sys.exit(1)
