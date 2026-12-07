from __future__ import annotations

import sqlite3
from pathlib import Path

from ani_watchlist import db
from ani_watchlist.db import current_version, initialize, migrate, snapshot_path
from ani_watchlist.paths import get_paths
from ani_watchlist.store import get_or_create_anime, mark_episode, record_event, upsert_episodes


SHOW_ID = "SB3Ehb3gAxGYHYJ2n"
TITLE = "Spare Me, Great Lord! Season 3 (Dawang Raoming 3) (11 episodes)"


def as_released_before_links(conn: sqlite3.Connection) -> None:
    """Roll a database back to schema 3, the last published release before allanime_links."""
    conn.execute("DROP TABLE IF EXISTS allanime_links")
    conn.execute("DELETE FROM schema_migrations WHERE version >= 4")
    conn.commit()


def user_database() -> sqlite3.Connection:
    conn = initialize()
    anime, _created = get_or_create_anime(conn, "Spare Me, Great Lord! Season 3 (Dawang Raoming 3)", TITLE)
    upsert_episodes(conn, anime["id"], ["1", "2", "3"])
    mark_episode(conn, anime["id"], "2", watched=True)
    record_event(conn, "launch", {"argv": ["/bin/ani-cli", "--exit-after-play", "--allanime-id", SHOW_ID, "--episode", "2", TITLE]})
    record_event(conn, "title_selected", {"title": TITLE}, anime_id=anime["id"])
    as_released_before_links(conn)
    return conn


def table_contents(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables}


def test_an_upgrade_only_adds_the_links_table(app_env) -> None:
    conn = user_database()
    before = table_contents(conn)

    migrate(conn)

    after = table_contents(conn)
    assert current_version(conn) == db.LATEST_SCHEMA_VERSION
    assert set(after) - set(before) == {"allanime_links"}
    for table, rows in before.items():
        if table != "schema_migrations":
            assert after[table] == rows, table
    assert [row[:2] for row in after["allanime_links"]] == [(SHOW_ID, before["anime"][0][0])]


def test_an_existing_watchlist_is_copied_aside_before_it_is_upgraded(app_env) -> None:
    conn = user_database()
    watched_before = conn.execute("SELECT COUNT(*) FROM episodes WHERE watched = 1").fetchone()[0]

    migrate(conn)
    migrate(conn)

    snapshot = snapshot_path(get_paths().db_path, db.LATEST_SCHEMA_VERSION)
    assert snapshot.exists()
    assert [path.name for path in snapshot.parent.iterdir() if path.name.endswith(".tmp")] == []
    copy = sqlite3.connect(snapshot)
    # the copy is the database exactly as it was before the upgrade
    assert copy.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 3
    assert copy.execute("SELECT name FROM sqlite_master WHERE name = 'allanime_links'").fetchone() is None
    assert copy.execute("SELECT COUNT(*) FROM episodes WHERE watched = 1").fetchone()[0] == watched_before
    copy.close()


def test_a_new_watchlist_needs_no_snapshot(app_env) -> None:
    initialize()

    data_dir = get_paths().db_path.parent
    assert [path.name for path in data_dir.iterdir() if ".bak" in path.name] == []


def test_history_naming_a_missing_entry_does_not_stop_the_upgrade(app_env) -> None:
    conn = user_database()
    # an entry deleted by a tool that did not enforce foreign keys leaves its history behind
    conn.execute("PRAGMA foreign_keys = OFF")
    record_event(conn, "launch", {"argv": ["/bin/ani-cli", "--allanime-id", "goneShow", "--episode", "1", "Gone Show (3 episodes)"]})
    record_event(conn, "title_selected", {"title": "Gone Show (3 episodes)"}, anime_id=9999)
    conn.execute("PRAGMA foreign_keys = ON")

    migrate(conn)

    links = {row[0] for row in conn.execute("SELECT allanime_id FROM allanime_links")}
    assert links == {SHOW_ID}
    assert current_version(conn) == db.LATEST_SCHEMA_VERSION


def test_two_processes_upgrading_at_once_both_finish(app_env, monkeypatch) -> None:
    user_database().close()
    first = sqlite3.connect(get_paths().db_path)
    first.row_factory = sqlite3.Row
    second = sqlite3.connect(get_paths().db_path)
    second.row_factory = sqlite3.Row
    # the second process read the applied versions before the first one recorded its upgrade
    stale = db._applied_versions(second)

    migrate(first)
    monkeypatch.setattr(db, "_applied_versions", lambda _conn: set(stale))
    migrate(second)

    assert current_version(first) == db.LATEST_SCHEMA_VERSION
    assert first.execute("SELECT COUNT(*) FROM schema_migrations WHERE version = 4").fetchone()[0] == 1
    assert first.execute("SELECT COUNT(*) FROM allanime_links").fetchone()[0] == 1
