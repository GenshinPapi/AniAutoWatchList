from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Iterable

from .paths import get_paths


LATEST_SCHEMA_VERSION = 4


MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS anime (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        canonical_title TEXT NOT NULL UNIQUE,
        display_title TEXT NOT NULL,
        source_title TEXT NOT NULL,
        anilist_id INTEGER,
        status TEXT NOT NULL DEFAULT 'watching'
            CHECK (status IN ('watching', 'completed', 'dropped', 'on_hold', 'plan_to_watch')),
        total_episodes INTEGER,
        available_episode_count INTEGER,
        cover_url TEXT,
        cover_path TEXT,
        notes TEXT,
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        last_watched_at TEXT
    );

    CREATE TABLE IF NOT EXISTS episodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        anime_id INTEGER NOT NULL REFERENCES anime(id) ON DELETE CASCADE,
        episode_key TEXT NOT NULL,
        episode_number TEXT,
        title TEXT,
        watched INTEGER NOT NULL DEFAULT 0 CHECK (watched IN (0, 1)),
        watched_at TEXT,
        first_started_at TEXT,
        last_started_at TEXT,
        source_label TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(anime_id, episode_key)
    );

    CREATE TABLE IF NOT EXISTS watch_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        anime_id INTEGER REFERENCES anime(id) ON DELETE SET NULL,
        episode_id INTEGER REFERENCES episodes(id) ON DELETE SET NULL,
        event_type TEXT NOT NULL
            CHECK (event_type IN (
                'launch',
                'title_selected',
                'episodes_listed',
                'playback_started',
                'playback_finished',
                'playback_failed'
            )),
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS metadata_matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        anime_id INTEGER NOT NULL REFERENCES anime(id) ON DELETE CASCADE,
        provider TEXT NOT NULL DEFAULT 'anilist',
        provider_media_id TEXT NOT NULL,
        confidence_score REAL NOT NULL,
        selected INTEGER NOT NULL DEFAULT 0 CHECK (selected IN (0, 1)),
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(anime_id, provider, provider_media_id)
    );

    CREATE INDEX IF NOT EXISTS idx_anime_status_sort ON anime(status, sort_order, display_title);
    CREATE INDEX IF NOT EXISTS idx_episodes_anime ON episodes(anime_id, episode_key);
    CREATE INDEX IF NOT EXISTS idx_watch_events_created ON watch_events(created_at);
    CREATE INDEX IF NOT EXISTS idx_metadata_matches_anime ON metadata_matches(anime_id, provider);
    """,
    2: """
    CREATE TABLE IF NOT EXISTS discovery_cache (
        cache_key TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_discovery_cache_expires ON discovery_cache(expires_at);
    """,
    3: """
    CREATE INDEX IF NOT EXISTS idx_episodes_anime_watched ON episodes(anime_id, watched);
    CREATE INDEX IF NOT EXISTS idx_episodes_watched ON episodes(watched);
    CREATE INDEX IF NOT EXISTS idx_watch_events_anime_created ON watch_events(anime_id, created_at DESC, id DESC);
    """,
    # AllAnime renames shows ("Spare Me, Great Lord! Season 3" became "Master's Mercy 3"), so the
    # tracking hook remembers which entry each AllAnime show belongs to instead of relying on titles
    4: """
    CREATE TABLE IF NOT EXISTS allanime_links (
        allanime_id TEXT PRIMARY KEY,
        anime_id INTEGER NOT NULL REFERENCES anime(id) ON DELETE CASCADE,
        updated_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_allanime_links_anime ON allanime_links(anime_id);
    """,
}


def connect(path: Path | None = None) -> sqlite3.Connection:
    db_path = Path(path) if path is not None else get_paths().db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _applied_versions(conn: sqlite3.Connection) -> set[int]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    return {int(row["version"]) for row in conn.execute("SELECT version FROM schema_migrations")}


def _backfill_allanime_links(conn: sqlite3.Connection) -> None:
    """Link every AllAnime show the app has launched to the entry its history is recorded on.

    Each launch event holds ani-cli's argv with --allanime-id, and the title-selected event that
    the same ani-cli run recorded next names the entry it was tracked under. The latest run wins.
    """
    rows = conn.execute(
        """
        SELECT id, event_type, anime_id, payload_json, created_at FROM watch_events
        WHERE event_type IN ('launch', 'title_selected')
        ORDER BY id
        """
    ).fetchall()
    # history written by other tools may name entries that no longer exist; linking those would
    # break the foreign key and stop the upgrade, so they are skipped
    existing = {int(row["id"]) for row in conn.execute("SELECT id FROM anime")}
    links: dict[str, tuple[int, str]] = {}
    for index, row in enumerate(rows):
        if row["event_type"] != "launch":
            continue
        try:
            argv = json.loads(row["payload_json"]).get("argv") or []
        except (json.JSONDecodeError, AttributeError):
            continue
        if not isinstance(argv, list) or "--allanime-id" not in argv[:-1] or not argv:
            continue
        allanime_id = str(argv[argv.index("--allanime-id") + 1]).strip()
        title = str(argv[-1]).replace("+", " ")
        if not allanime_id or title.startswith("-"):
            continue
        # other ani-cli runs can interleave their events, so only the matching title counts
        for following in rows[index + 1 : index + 6]:
            if following["event_type"] != "title_selected" or following["anime_id"] is None:
                continue
            try:
                selected_title = json.loads(following["payload_json"]).get("title")
            except (json.JSONDecodeError, AttributeError):
                continue
            if selected_title == title:
                if int(following["anime_id"]) in existing:
                    links[allanime_id] = (int(following["anime_id"]), str(following["created_at"]))
                break
    conn.executemany(
        "INSERT OR REPLACE INTO allanime_links(allanime_id, anime_id, updated_at) VALUES (?, ?, ?)",
        [(allanime_id, anime_id, updated_at) for allanime_id, (anime_id, updated_at) in links.items()],
    )


# work that SQL alone cannot do, run once right after its migration
POST_MIGRATION = {4: _backfill_allanime_links}


def snapshot_path(db_file: str | Path, version: int) -> Path:
    return Path(f"{db_file}.before-schema-{version}.bak")


def _snapshot_before_migration(conn: sqlite3.Connection, version: int) -> None:
    """Copy an existing watchlist aside, once, before an upgrade changes its schema."""
    row = conn.execute("PRAGMA database_list").fetchone()
    db_file = row["file"] if row is not None else ""
    if not db_file:
        return
    target = snapshot_path(db_file, version)
    if target.exists():
        return
    partial = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        copy = sqlite3.connect(partial)
        try:
            conn.backup(copy)
        finally:
            copy.close()
        try:
            # a hard link never replaces a file, so a snapshot another process made first is kept
            os.link(partial, target)
        except FileExistsError:
            pass
        except OSError:
            if not target.exists():
                os.replace(partial, target)
    except (OSError, sqlite3.Error):
        # the snapshot is a safety net; the upgrade itself only adds to the database
        pass
    finally:
        try:
            partial.unlink()
        except OSError:
            pass


def migrate(conn: sqlite3.Connection) -> None:
    applied = _applied_versions(conn)
    pending = [version for version in sorted(MIGRATIONS) if version not in applied]
    if pending and applied:
        _snapshot_before_migration(conn, pending[-1])
    for version in pending:
        with conn:
            conn.executescript(MIGRATIONS[version])
            if version in POST_MIGRATION:
                POST_MIGRATION[version](conn)
            # every migration is safe to repeat, so two processes upgrading at once (the app
            # restarting while an episode's hook runs) both finish instead of one crashing
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, datetime('now'))",
                (version,),
            )


def initialize(path: Path | None = None) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn


def current_version(conn: sqlite3.Connection) -> int:
    versions: Iterable[sqlite3.Row] = conn.execute("SELECT version FROM schema_migrations ORDER BY version DESC")
    row = next(iter(versions), None)
    return int(row["version"]) if row else 0
