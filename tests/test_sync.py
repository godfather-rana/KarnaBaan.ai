"""Two simulated computers sharing one private repository."""
import sqlite3
import subprocess

import pytest

from karnabaan import config, sync


@pytest.fixture
def pc(tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    monkeypatch.setattr(sync, "FETCH_EVERY", 0)

    def use(name):
        root = tmp_path / name
        (root / "config").mkdir(parents=True, exist_ok=True)
        (root / "config" / "sync.yml").write_text(f"repo_url: '{remote.as_posix()}'\n")
        for attr, value in (("ROOT", root), ("CONFIG", root / "config"), ("DATA", root / "data")):
            monkeypatch.setattr(config, attr, value)
        return root
    return use


def write_db(root, value):
    (root / "data").mkdir(exist_ok=True)
    c = sqlite3.connect(root / "data" / "karnabaan.db")
    c.execute("CREATE TABLE IF NOT EXISTS t(v)")
    c.execute("INSERT INTO t VALUES(?)", (value,))
    c.commit()
    c.close()


def read_db(root):
    c = sqlite3.connect(root / "data" / "karnabaan.db")
    try:
        return [r[0] for r in c.execute("SELECT v FROM t ORDER BY rowid")]
    finally:
        c.close()


@pytest.fixture
def both(pc):
    mac = pc("mac")
    write_db(mac, "one")
    (mac / "config" / "profile.yml").write_bytes(b"a: 1\r\nb: 2\n")
    (mac / ".env").write_text("ANTHROPIC_API_KEY=secret")
    (mac / "data" / "tracker.xlsx").write_text("derived")
    (mac / "data" / "karnabaan.db.bak-portals").write_text("old copy")
    sync.setup(first_upload=True)
    win = pc("win")
    (win / "config" / "profile.yml").write_text("empty: true")
    sync.setup(first_upload=False)
    return pc, mac, win


def test_setup_copies_data_but_not_secrets(both):
    _, _, win = both
    assert read_db(win) == ["one"]
    assert (win / "config" / "profile.yml").read_bytes() == b"a: 1\r\nb: 2\n"  # byte for byte
    assert not (win / ".env").exists() and not (win / "data" / "tracker.xlsx").exists()
    assert not list((win / "data").glob("*.bak*"))
    assert [p.read_text() for p in (win / ".sync-backup").rglob("profile.yml")] == ["empty: true"]


def test_empty_computer_cannot_upload_first(pc):
    win = pc("win")
    (win / "config" / "profile.yml").write_text("x")
    with pytest.raises(sync.SyncError, match="still empty"):
        sync.setup(first_upload=False)
    with pytest.raises(sync.SyncError, match="no job database"):
        sync.setup(first_upload=True)
    assert not sync.enabled() and (win / "config" / "profile.yml").read_text() == "x"


def test_changes_travel_both_ways_including_deletes(both):
    pc, mac, win = both
    write_db(win, "two")
    (win / "applications" / "acme").mkdir(parents=True)
    (win / "applications" / "acme" / "cover – letter.md").write_text("hi", encoding="utf-8")
    sync.after()
    pc("mac")
    sync.before()
    assert read_db(mac) == ["one", "two"]
    note = mac / "applications" / "acme" / "cover – letter.md"
    assert note.read_text(encoding="utf-8") == "hi"
    note.unlink()
    write_db(mac, "three")
    sync.after()
    pc("win")
    sync.before()
    assert read_db(win) == ["one", "two", "three"]
    assert not (win / "applications" / "acme" / "cover – letter.md").exists()


@pytest.mark.parametrize("which", ["mine", "theirs"])
def test_separate_changes_stop_and_lose_nothing(both, which):
    pc, mac, win = both
    pc("mac")
    write_db(mac, "mac change")
    sync.now()
    pc("win")
    write_db(win, "win change")
    with pytest.raises(sync.SyncError, match="two computers"):
        sync.before()
    assert read_db(win) == ["one", "win change"]
    sync.keep(which)
    expected = ["one", "win change" if which == "mine" else "mac change"]
    assert read_db(win) == expected
    log = sync._git("log", "--format=%s").stdout
    assert log.count("Data from") == 3  # both copies are still in the history
    pc("mac")
    sync.now()
    assert read_db(mac) == expected


def test_offline_keeps_working_then_uploads(both, tmp_path):
    pc, mac, win = both
    remote, away = tmp_path / "remote.git", tmp_path / "away.git"
    remote.rename(away)
    sync.before()
    write_db(win, "offline")
    sync.after()
    away.rename(remote)
    sync.now()
    pc("mac")
    sync.before()
    assert read_db(mac) == ["one", "offline"]


def test_busy_database_is_skipped_not_copied(both):
    _, _, win = both
    write_db(win, "two")
    c = sqlite3.connect(win / "data" / "karnabaan.db")
    c.execute("BEGIN IMMEDIATE")
    try:
        sync.before()  # warns and carries on
        assert sync._git("log", "--format=%s").stdout.count("Data from") == 1
    finally:
        c.close()
    assert sync.now() == "uploaded this computer's changes"


def test_tests_never_sync_automatically():
    assert not sync.automatic()


def test_local_history_is_packed(both, monkeypatch):
    _, _, win = both
    monkeypatch.setattr(sync, "MAX_LOOSE_KB", 0)
    write_db(win, "two")
    sync.now()
    assert "count: 0\n" in sync._git("count-objects", "-v").stdout
    assert sync._git("config", "http.postBuffer").stdout.strip() == "157286400"
