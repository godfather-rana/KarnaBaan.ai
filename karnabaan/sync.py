"""Keep private data the same on every computer, through a private git repository.

The data stays where it always was (all gitignored by the public repo). A second git directory,
`.sync.git`, tracks just those paths in place, so nothing is copied around. `./kb` calls before()
ahead of each command and after() behind it. If two computers changed data separately, nothing is
merged or lost: the command stops and asks which copy to keep, and the other stays in the history.
"""
from __future__ import annotations

import datetime as dt
import os
import platform
import re
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import config

PATHS = ["config/profile.yml", "resume", "applications", "reports", "data"]
EXCLUDE = [":(exclude)data/tracker.xlsx", ":(exclude,glob)data/*-journal", ":(exclude,glob)data/*-wal",
           ":(exclude,glob)data/*-shm", ":(exclude,glob)data/*.bak*",
           ":(exclude,glob)**/.DS_Store"]
FETCH_EVERY = 60  # seconds; commands run back to back do not each ask GitHub for news
MAX_LOOSE_KB = 150_000
_thread_lock = threading.RLock()


class SyncError(Exception):
    """The data could not be synced; the message says what to do."""


class Offline(SyncError):
    """GitHub could not be reached, or another command is writing. Work continues and syncs next time."""


def _dir() -> Path:
    return config.ROOT / ".sync.git"


def enabled() -> bool:
    return (_dir() / "karnabaan-ready").exists()


def automatic() -> bool:
    """True when started through ./kb, so tests and direct Python use never touch the network."""
    return os.environ.get("KARNABAAN_AUTOSYNC") == "1" and enabled()


def _git(*args: str, check: bool = True, timeout: int = 1800) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    r = subprocess.run(["git", "--git-dir", str(_dir()), "--work-tree", str(config.ROOT), *args], cwd=config.ROOT,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
    if check and r.returncode != 0:
        raise SyncError(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()[:800]}")
    return r


def _configure() -> None:
    """Git settings for the data repository; ./kb sync reapplies them so every computer stays current."""
    url = config.load("sync.yml")["repo_url"]
    # Store every file byte for byte, whatever the public repo's .gitattributes or this machine's git settings say.
    for key, value in (("core.bare", "false"), ("core.autocrlf", "false"), ("core.longpaths", "true"),
                       ("core.quotepath", "false"), ("core.precomposeunicode", "true"), ("remote.origin.url", url),
                       ("http.postBuffer", "157286400"),  # large uploads fail with HTTP 400 on the default
                       ("http.lowSpeedLimit", "1000"), ("http.lowSpeedTime", "30"),  # give up on a stalled line, not a slow one
                       ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")):
        _git("config", key, value)
    (_dir() / "info").mkdir(exist_ok=True)
    (_dir() / "info" / "attributes").write_text("* -text\n", encoding="utf-8")


def _rev(ref: str) -> str | None:
    r = _git("rev-parse", "--verify", "--quiet", ref, check=False)
    return r.stdout.strip() if r.returncode == 0 else None


@contextmanager
def _locked() -> Iterator[None]:
    """One sync at a time, across threads and processes."""
    path = _dir() / "karnabaan.lock"
    with _thread_lock:
        deadline = time.monotonic() + 60
        while True:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except (FileExistsError, PermissionError):  # PermissionError: Windows, while another process deletes it
                try:
                    if time.time() - path.stat().st_mtime > 900:  # left behind by a crash
                        path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise SyncError(f"another sync is still running (if not, delete {path})")
                time.sleep(0.2)
        try:
            yield
        finally:
            path.unlink(missing_ok=True)


def _fetch() -> None:
    try:
        r = _git("fetch", "--quiet", "origin", check=False)
    except subprocess.TimeoutExpired:
        raise Offline("GitHub did not answer")
    if r.returncode != 0:
        raise Offline((r.stderr or r.stdout).strip()[:400])
    (_dir() / "karnabaan-fetched").touch()


def _fetched_recently() -> bool:
    try:
        return time.time() - (_dir() / "karnabaan-fetched").stat().st_mtime < FETCH_EVERY
    except OSError:
        return False


def _commit() -> bool:
    """Record local changes. The database is locked while it is read so a half-written copy is never saved."""
    paths = [p for p in PATHS if (config.ROOT / p).exists() or _git("ls-files", "--", p).stdout]
    if not paths:
        return False
    dbfile = config.DATA / "karnabaan.db"
    conn = sqlite3.connect(dbfile, timeout=5) if dbfile.exists() else None
    try:
        if conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as e:
                raise Offline(f"another command is using the job database: {e}")
        _git("add", "--force", "--all", "--", *paths, *EXCLUDE)
    finally:
        if conn:
            conn.close()
    if _rev("HEAD") and _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    _git("-c", "user.name=KarnaBaan", "-c", "user.email=karnabaan@localhost", "commit", "--quiet", "--allow-empty",
         "-m", f"Data from {platform.node()} at {dt.datetime.now().astimezone().isoformat(timespec='seconds')}")
    # Each change stores the whole database (about 10 MB) until git packs it down to a few KB.
    loose_kb = re.search(r"^size: (\d+)", _git("count-objects", "-v").stdout, re.M)
    if loose_kb and int(loose_kb.group(1)) > MAX_LOOSE_KB:
        _git("repack", "-d", "--quiet", check=False)
    return True


def _relation() -> str:
    head, remote = _rev("HEAD"), _rev("refs/remotes/origin/main")
    if head == remote:
        return "same"
    if remote is None:
        return "ahead"
    base = _git("merge-base", "HEAD", remote, check=False).stdout.strip()
    return "behind" if base == head else "ahead" if base == remote else "diverged"


def _diverged() -> SyncError:
    def last(ref: str) -> str:
        return _git("log", "-1", "--format=%s", ref).stdout.strip()
    return SyncError(
        "Your data was changed on two computers separately, so it was not synced.\n"
        f"  this computer: {last('HEAD')}\n  GitHub:        {last('refs/remotes/origin/main')}\n"
        "Nothing is lost. Choose which copy to continue with:\n"
        "  ./kb sync --keep mine      use this computer's data\n"
        "  ./kb sync --keep theirs    use the data from GitHub\n"
        "The other copy stays in the history of the private data repository.")


def _reconcile(fetch: bool) -> str:
    changed = _commit()
    if fetch or changed or _relation() != "same":
        _fetch()
    state = _relation()
    if state == "diverged":
        raise _diverged()
    if state == "behind":
        _git("merge", "--ff-only", "--quiet", "refs/remotes/origin/main")
        return "downloaded newer data"
    if state == "ahead":
        try:
            r = _git("push", "--quiet", "origin", "HEAD:refs/heads/main", check=False)
        except subprocess.TimeoutExpired:
            raise Offline("the upload timed out")
        if r.returncode != 0:
            _fetch()  # raises Offline if that is the reason
            if _relation() == "diverged":
                raise _diverged()
            raise SyncError(f"upload failed: {r.stderr.strip()[:800]}")
        return "uploaded this computer's changes"
    return "already up to date"


def now() -> str:
    if not enabled():
        raise SyncError("Sync is not set up on this computer. Run: ./kb sync --setup")
    with _locked():
        _configure()
        return _reconcile(fetch=True)


def before() -> None:
    """Get the newest data ahead of a command. Being offline is only a warning; two diverged copies stop it."""
    if not enabled():
        return
    try:
        with _locked():
            _reconcile(fetch=not _fetched_recently())
    except Offline as e:
        print(f"Sync: skipped for now, using this computer's data ({e})", file=sys.stderr)


def after() -> None:
    """Upload what a command changed. Never fails the command that already ran."""
    if not enabled():
        return
    try:
        with _locked():
            _reconcile(fetch=False)
    except Offline as e:
        print(f"Sync: saved here, will upload next time ({e})", file=sys.stderr)
    except (SyncError, OSError, sqlite3.Error, subprocess.SubprocessError) as e:
        print(f"Sync: {e}", file=sys.stderr)


def keep(which: str) -> str:
    if not enabled():
        raise SyncError("Sync is not set up on this computer. Run: ./kb sync --setup")
    with _locked():
        _commit()
        _fetch()
        if _relation() != "diverged":
            return _reconcile(fetch=False)
        ident = ("-c", "user.name=KarnaBaan", "-c", "user.email=karnabaan@localhost")
        remote = _rev("refs/remotes/origin/main")
        mine = _rev("HEAD")
        if which == "theirs":
            # A merge commit whose content is GitHub's copy, with this computer's copy as its other parent.
            merged = _git(*ident, "commit-tree", f"{remote}^{{tree}}", "-p", remote, "-p", mine,
                          "-m", f"Keep the GitHub copy over {platform.node()}'s").stdout.strip()
            _git("reset", "--hard", "--quiet", merged)
        else:
            _git(*ident, "merge", "--quiet", "--strategy=ours", "--allow-unrelated-histories",
                 "-m", f"Keep {platform.node()}'s copy over the GitHub one", remote)
        return _reconcile(fetch=False)


def _local_files() -> list[Path]:
    files: list[Path] = []
    for p in PATHS:
        full = config.ROOT / p
        files += [full] if full.is_file() else [f for f in full.rglob("*") if f.is_file()] if full.is_dir() else []
    return files


def setup(first_upload: bool) -> str:
    """Connect this computer. The first one uploads its data; every other one downloads it."""
    if enabled():
        raise SyncError("Sync is already set up on this computer. Run: ./kb sync")
    if not _dir().exists():
        subprocess.run(["git", "init", "--quiet", "--bare", str(_dir())], check=True, capture_output=True)
    _git("symbolic-ref", "HEAD", "refs/heads/main")
    _configure()
    with _locked():
        _fetch()
        remote = _rev("refs/remotes/origin/main")
        if remote is None and not first_upload:
            raise SyncError("The private data repository is still empty. On the computer that has your real job data, "
                            "run: ./kb sync --first-upload\nThen run ./kb sync --setup here.")
        if remote is not None and first_upload:
            raise SyncError("The private data repository already has data. Run ./kb sync --setup to download it.")
        if first_upload:
            files = _local_files()
            if not (config.DATA / "karnabaan.db").exists():
                raise SyncError("This computer has no job database (data/karnabaan.db), so it is not the one to upload first.")
            _commit()
            result = _reconcile(fetch=False)
            message = f"{result}: {len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB"
        else:
            backup = config.ROOT / ".sync-backup" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            moved = _local_files()
            for f in moved:  # never overwrite what was here; set it aside
                target = backup / f.relative_to(config.ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                f.rename(target)
            try:
                _git("reset", "--hard", "--quiet", remote)
            except SyncError:
                for f in moved:
                    if not f.exists():
                        f.parent.mkdir(parents=True, exist_ok=True)
                        (backup / f.relative_to(config.ROOT)).rename(f)
                raise
            message = "downloaded your data" + (f"; the files that were here are in {backup}" if moved else "")
        (_dir() / "karnabaan-ready").touch()
        return message
