from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

STATUSES = ("watching", "completed", "dropped", "on_hold", "plan_to_watch")
SHORT_SOURCE_SUFFIX_RE = re.compile(r"\s*\((?=[A-Za-z0-9_-]{1,8}\))(?=[A-Za-z0-9_-]*[A-Za-z])(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]+\)\s*$")
PAREN_ALIAS_SKIP_RE = re.compile(
    r"\b(?:"
    r"\d{4}|season|part|cour|arc|ova|ona|movie|special|recap|pilot|tv|"
    r"dub|sub|uncut|uncensored|censored|remaster|remastered|version"
    r")\b",
    re.IGNORECASE,
)
SAFE_METADATA_MATCH_CONFIDENCE = 0.995


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clean_display_title(title: str) -> str:
    title = re.sub(r"(?<!\d)\+(?!\])", " ", title).strip()
    title = re.sub(r"\s+", " ", title)
    title = re.sub(r"\s*\(\s*\d+(?:\.\d+)?\s+episodes?\s*\)\s*$", "", title, flags=re.I)
    return title.strip() or "Unknown title"


def canonicalize_title(title: str) -> str:
    title = clean_display_title(title).casefold()
    title = title.replace("'", "").replace(chr(0x2019), "")
    title = re.sub(r"[^0-9a-z]+", " ", title)
    return re.sub(r"\s+", " ", title).strip()


def title_match_key(title: str) -> str:
    cleaned = clean_display_title(title)
    cleaned = SHORT_SOURCE_SUFFIX_RE.sub("", cleaned).strip()
    key = canonicalize_title(cleaned)
    key = re.sub(r"\b(\d+)(?:st|nd|rd|th)? season\b", r"\1", key)
    key = re.sub(r"\bseason\s+(\d+)\b", r"\1", key)
    key = re.sub(r"\bs\s*(\d+)\b", r"\1", key)
    return re.sub(r"\s+", " ", key).strip()


def _primary_title_alias(title: str) -> str | None:
    cleaned = clean_display_title(title)
    if not cleaned.endswith(")") or " (" not in cleaned:
        return None
    primary, parenthetical = cleaned.rsplit(" (", 1)
    primary = primary.strip()
    parenthetical = parenthetical[:-1].strip()
    if not primary or not parenthetical:
        return None
    primary_key = canonicalize_title(primary)
    parenthetical_key = canonicalize_title(parenthetical)
    if len(_significant_title_tokens(primary_key)) < 4:
        return None
    if PAREN_ALIAS_SKIP_RE.search(parenthetical_key):
        return None
    return primary


def _significant_title_tokens(key: str) -> set[str]:
    tokens = set(key.split())
    return {token for token in tokens if token not in {"a", "an", "and", "in", "is", "it", "of", "the", "to"}} or tokens


def _title_match_keys(*titles: object) -> set[str]:
    keys: set[str] = set()
    for title in titles:
        if title is None:
            continue
        variants = [str(title)]
        primary = _primary_title_alias(str(title))
        if primary:
            variants.append(primary)
        for variant in variants:
            canonical = canonicalize_title(variant)
            match_key = title_match_key(variant)
            keys.update(key for key in (canonical, match_key) if key)
    return keys


def _anime_title_match_keys(row: sqlite3.Row) -> set[str]:
    return _title_match_keys(row["display_title"], row["source_title"], row["canonical_title"])


def episode_key(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("episode_key", "key", "episode", "episode_number", "number", "id"):
            if value.get(key) is not None:
                return str(value[key]).strip()
        return json.dumps(value, sort_keys=True)
    return str(value).strip()


def episode_number(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("episode_number", "number", "episode"):
            if value.get(key) is not None:
                return str(value[key]).strip()
    text = str(value).strip()
    return text or None


def episode_title(value: Any) -> str | None:
    if isinstance(value, dict) and value.get("title") is not None:
        return str(value["title"]).strip() or None
    return None


def anime_title_index(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """The first anime, in id order, behind every title match key.

    get_anime() falls back to comparing a title with every entry; a caller that looks up many
    titles between database changes can build this once and hand it over instead.
    """
    index: dict[str, sqlite3.Row] = {}
    for row in conn.execute("SELECT * FROM anime ORDER BY id"):
        for key in _anime_title_match_keys(row):
            index.setdefault(key, row)
    return index


def get_anime(
    conn: sqlite3.Connection,
    title: str,
    *,
    title_index: dict[str, sqlite3.Row] | None = None,
) -> sqlite3.Row | None:
    canonical = canonicalize_title(title)
    clean_title = clean_display_title(title)
    row = conn.execute(
        """
        SELECT * FROM anime
        WHERE canonical_title = ?
            OR source_title IN (?, ?)
            OR source_title LIKE ?
            OR display_title IN (?, ?)
            OR canonical_title LIKE ?
        ORDER BY
            CASE
                WHEN canonical_title = ? THEN 0
                WHEN source_title IN (?, ?) THEN 1
                WHEN source_title LIKE ? THEN 2
                WHEN display_title IN (?, ?) THEN 3
                WHEN canonical_title LIKE ? THEN 4
                ELSE 5
            END,
            id
        LIMIT 1
        """,
        (
            canonical,
            title,
            clean_title,
            f"{clean_title} (%",
            title,
            clean_title,
            f"{canonical} %",
            canonical,
            title,
            clean_title,
            f"{clean_title} (%",
            title,
            clean_title,
            f"{canonical} %",
        ),
    ).fetchone()
    if row is not None:
        return row
    keys = _title_match_keys(title)
    if title_index is not None:
        # the same answer as the scan below: the lowest-id entry sharing any key
        matches = [title_index[key] for key in keys if key in title_index]
        return min(matches, key=lambda match: match["id"]) if matches else None
    for candidate in conn.execute("SELECT * FROM anime ORDER BY id"):
        if keys & _anime_title_match_keys(candidate):
            return candidate
    return None


def get_anime_by_id(conn: sqlite3.Connection, anime_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM anime WHERE id = ?", (anime_id,)).fetchone()


def get_anime_by_anilist_id(conn: sqlite3.Connection, anilist_id: str | int | None) -> sqlite3.Row | None:
    if anilist_id is None or str(anilist_id).strip() == "":
        return None
    try:
        media_id = int(anilist_id)
    except (TypeError, ValueError):
        return None
    return conn.execute("SELECT * FROM anime WHERE anilist_id = ? ORDER BY id LIMIT 1", (media_id,)).fetchone()


def anime_for_allanime_id(conn: sqlite3.Connection, allanime_id: str | None) -> sqlite3.Row | None:
    """The entry an AllAnime show was last tracked under, whatever AllAnime calls the show now."""
    allanime_id = str(allanime_id or "").strip()
    if not allanime_id:
        return None
    return conn.execute(
        """
        SELECT anime.* FROM allanime_links
        JOIN anime ON anime.id = allanime_links.anime_id
        WHERE allanime_links.allanime_id = ?
        """,
        (allanime_id,),
    ).fetchone()


def link_allanime_id(conn: sqlite3.Connection, allanime_id: str | None, anime_id: int) -> None:
    allanime_id = str(allanime_id or "").strip()
    if not allanime_id:
        return
    with conn:
        conn.execute(
            """
            INSERT INTO allanime_links(allanime_id, anime_id, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(allanime_id) DO UPDATE SET anime_id = excluded.anime_id, updated_at = excluded.updated_at
            """,
            (allanime_id, int(anime_id), now_iso()),
        )


def watchlist_anilist_ids(conn: sqlite3.Connection) -> set[int]:
    return {int(row[0]) for row in conn.execute("SELECT anilist_id FROM anime WHERE anilist_id IS NOT NULL")}


def unlinked_anime_title_keys(conn: sqlite3.Connection) -> set[str]:
    """Title match keys of the entries never linked to AniList, which can only be recognised by name."""
    keys: set[str] = set()
    for row in conn.execute("SELECT display_title, source_title, canonical_title FROM anime WHERE anilist_id IS NULL"):
        keys |= _anime_title_match_keys(row)
    return keys


def title_match_keys(*titles: object) -> set[str]:
    return _title_match_keys(*titles)


def get_or_create_anime(
    conn: sqlite3.Connection,
    title: str,
    source_title: str | None = None,
    status: str = "watching",
) -> tuple[sqlite3.Row, bool]:
    if status not in STATUSES:
        raise ValueError(f"invalid status: {status}")
    source = source_title or title
    canonical = canonicalize_title(title)
    source_canonical = canonicalize_title(source)
    existing = conn.execute(
        """
        SELECT * FROM anime
        WHERE canonical_title IN (?, ?)
            OR source_title IN (?, ?)
            OR display_title IN (?, ?)
        ORDER BY id
        LIMIT 1
        """,
        (canonical, source_canonical, source, clean_display_title(source), title, clean_display_title(title)),
    ).fetchone()
    if existing is not None:
        return existing, False
    keys = _title_match_keys(title, source)
    for candidate in conn.execute("SELECT * FROM anime ORDER BY id"):
        if keys & _anime_title_match_keys(candidate):
            return candidate, False

    ts = now_iso()
    next_sort = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 AS next FROM anime WHERE status = ?", (status,)).fetchone()[
        "next"
    ]
    with conn:
        cur = conn.execute(
            """
            INSERT INTO anime(
                canonical_title, display_title, source_title, status, sort_order, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (canonical, clean_display_title(title), source, status, int(next_sort), ts, ts),
        )
    return get_anime_by_id(conn, int(cur.lastrowid)), True  # type: ignore[return-value]


def update_anime_fields(conn: sqlite3.Connection, anime_id: int, **fields: Any) -> sqlite3.Row:
    allowed = {
        "canonical_title",
        "display_title",
        "source_title",
        "anilist_id",
        "status",
        "total_episodes",
        "available_episode_count",
        "cover_url",
        "cover_path",
        "notes",
        "sort_order",
        "last_watched_at",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if "display_title" in updates:
        canonical = canonicalize_title(str(updates["display_title"]))
        existing = conn.execute(
            "SELECT id FROM anime WHERE canonical_title = ? AND id != ?",
            (canonical, anime_id),
        ).fetchone()
        if existing is None:
            updates["canonical_title"] = canonical
    if not updates:
        row = get_anime_by_id(conn, anime_id)
        if row is None:
            raise KeyError(f"anime id not found: {anime_id}")
        return row
    if "status" in updates and updates["status"] not in STATUSES:
        raise ValueError(f"invalid status: {updates['status']}")
    updates["updated_at"] = now_iso()
    columns = ", ".join(f"{key} = ?" for key in updates)
    values = list(updates.values()) + [anime_id]
    with conn:
        conn.execute(f"UPDATE anime SET {columns} WHERE id = ?", values)
    row = get_anime_by_id(conn, anime_id)
    if row is None:
        raise KeyError(f"anime id not found: {anime_id}")
    return row


def delete_anime(conn: sqlite3.Connection, title_or_id: str | int) -> bool:
    if isinstance(title_or_id, int) or str(title_or_id).isdigit():
        row = get_anime_by_id(conn, int(title_or_id))
    else:
        row = get_anime(conn, str(title_or_id))
    if row is None:
        return False
    with conn:
        conn.execute("DELETE FROM anime WHERE id = ?", (row["id"],))
    return True


def upsert_episodes(
    conn: sqlite3.Connection,
    anime_id: int,
    episodes: Iterable[Any],
    source_label: str | None = None,
) -> list[sqlite3.Row]:
    rows: list[sqlite3.Row] = []
    ts = now_iso()
    with conn:
        for item in episodes:
            key = episode_key(item)
            if not key:
                continue
            number = episode_number(item)
            title = episode_title(item)
            conn.execute(
                """
                INSERT INTO episodes(
                    anime_id, episode_key, episode_number, title, source_label, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(anime_id, episode_key) DO UPDATE SET
                    episode_number = COALESCE(excluded.episode_number, episodes.episode_number),
                    title = COALESCE(excluded.title, episodes.title),
                    source_label = COALESCE(excluded.source_label, episodes.source_label),
                    updated_at = excluded.updated_at
                """,
                (anime_id, key, number, title, source_label, ts, ts),
            )
        count = conn.execute("SELECT COUNT(*) AS count FROM episodes WHERE anime_id = ?", (anime_id,)).fetchone()[
            "count"
        ]
        conn.execute(
            "UPDATE anime SET available_episode_count = ?, updated_at = ? WHERE id = ?",
            (int(count), ts, anime_id),
        )
    for row in conn.execute("SELECT * FROM episodes WHERE anime_id = ? ORDER BY episode_key", (anime_id,)):
        rows.append(row)
    return rows


def find_episode(conn: sqlite3.Connection, anime_id: int, episode: str) -> sqlite3.Row | None:
    key = episode_key(episode)
    return conn.execute(
        """
        SELECT * FROM episodes
        WHERE anime_id = ? AND (episode_key = ? OR episode_number = ?)
        ORDER BY id LIMIT 1
        """,
        (anime_id, key, key),
    ).fetchone()


def get_or_create_episode(conn: sqlite3.Connection, anime_id: int, episode: str) -> tuple[sqlite3.Row, bool]:
    existing = find_episode(conn, anime_id, episode)
    if existing is not None:
        return existing, False
    upsert_episodes(conn, anime_id, [episode])
    row = find_episode(conn, anime_id, episode)
    if row is None:
        raise RuntimeError("episode insert failed")
    return row, True


def mark_episode(conn: sqlite3.Connection, anime_id: int, episode: str, watched: bool) -> sqlite3.Row:
    row, _ = get_or_create_episode(conn, anime_id, episode)
    ts = now_iso()
    with conn:
        conn.execute(
            """
            UPDATE episodes
            SET watched = ?, watched_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (1 if watched else 0, ts if watched else None, ts, row["id"]),
        )
        if watched:
            conn.execute(
                "UPDATE anime SET last_watched_at = ?, updated_at = ? WHERE id = ?",
                (ts, ts, anime_id),
            )
    return conn.execute("SELECT * FROM episodes WHERE id = ?", (row["id"],)).fetchone()


def mark_started(conn: sqlite3.Connection, anime_id: int, episode: str) -> sqlite3.Row:
    row, _ = get_or_create_episode(conn, anime_id, episode)
    ts = now_iso()
    with conn:
        conn.execute(
            """
            UPDATE episodes
            SET first_started_at = COALESCE(first_started_at, ?),
                last_started_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (ts, ts, ts, row["id"]),
        )
    return conn.execute("SELECT * FROM episodes WHERE id = ?", (row["id"],)).fetchone()


def record_event(
    conn: sqlite3.Connection,
    event_type: str,
    payload: dict[str, Any],
    anime_id: int | None = None,
    episode_id: int | None = None,
) -> sqlite3.Row:
    ts = now_iso()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO watch_events(anime_id, episode_id, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (anime_id, episode_id, event_type, json.dumps(payload, sort_keys=True), ts),
        )
    return conn.execute("SELECT * FROM watch_events WHERE id = ?", (cur.lastrowid,)).fetchone()


def list_anime(conn: sqlite3.Connection, status: str | None = None, search: str | None = None) -> list[sqlite3.Row]:
    where = []
    params: list[Any] = []
    if status:
        where.append("status = ?")
        params.append(status)
    if search:
        where.append("(display_title LIKE ? OR source_title LIKE ?)")
        needle = f"%{search}%"
        params.extend([needle, needle])
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    return list(
        conn.execute(
            f"""
            SELECT
                anime.*,
                COALESCE(SUM(CASE WHEN episodes.watched = 1 THEN 1 ELSE 0 END), 0) AS watched_count
            FROM anime
            LEFT JOIN episodes ON episodes.anime_id = anime.id
            {clause}
            GROUP BY anime.id
            ORDER BY anime.status, anime.sort_order, anime.display_title
            """,
            params,
        )
    )


def episodes_for_anime(conn: sqlite3.Connection, anime_id: int) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT * FROM episodes
            WHERE anime_id = ?
            ORDER BY
                CASE WHEN episode_number GLOB '[0-9]*' THEN CAST(episode_number AS REAL) ELSE 999999 END,
                episode_key
            """,
            (anime_id,),
        )
    )


def export_data(conn: sqlite3.Connection) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for table in ("anime", "episodes", "watch_events", "metadata_matches"):
        data[table] = [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
    return data


def watch_events(
    conn: sqlite3.Connection,
    anime_id: int | None = None,
    recent: int | None = None,
    title_hint: str | None = None,
) -> list[sqlite3.Row]:
    params: list[Any] = []
    where = ""
    if anime_id is not None:
        where = "WHERE watch_events.anime_id = ?"
        params.append(anime_id)
        if title_hint:
            where += " OR (watch_events.event_type = 'launch' AND watch_events.payload_json LIKE ?)"
            params.append(f"%{title_hint}%")
    limit = ""
    if recent is not None:
        limit = "LIMIT ?"
        params.append(int(recent))
    return list(
        conn.execute(
            f"""
            SELECT
                watch_events.*,
                anime.display_title AS anime_title,
                episodes.episode_key AS episode_key
            FROM watch_events
            LEFT JOIN anime ON anime.id = watch_events.anime_id
            LEFT JOIN episodes ON episodes.id = watch_events.episode_id
            {where}
            ORDER BY watch_events.created_at DESC, watch_events.id DESC
            {limit}
            """,
            params,
        )
    )


def watched_episode_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) AS count FROM episodes WHERE watched = 1").fetchone()["count"])


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for row in conn.execute("SELECT status, COUNT(*) AS count FROM anime GROUP BY status"):
        counts[row["status"]] = int(row["count"])
    return counts


def _status_merge_rank(status: object) -> int:
    return {
        "watching": 4,
        "completed": 3,
        "on_hold": 2,
        "plan_to_watch": 1,
        "dropped": 0,
    }.get(str(status), 0)


def next_unwatched_episode(conn: sqlite3.Connection, anime_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT * FROM episodes
        WHERE anime_id = ? AND watched = 0
        ORDER BY
            CASE WHEN episode_number GLOB '[0-9]*' THEN CAST(episode_number AS REAL) ELSE 999999 END,
            episode_key
        LIMIT 1
        """,
        (anime_id,),
    ).fetchone()


def recently_watched_anime(conn: sqlite3.Connection, limit: int = 10) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT * FROM anime
            WHERE last_watched_at IS NOT NULL
            ORDER BY last_watched_at DESC, updated_at DESC
            LIMIT ?
            """,
            (limit,),
        )
    )


def likely_duplicates(conn: sqlite3.Connection) -> list[tuple[str, list[sqlite3.Row]]]:
    groups: dict[str, list[sqlite3.Row]] = {}
    metadata_keys = _safe_metadata_anilist_keys(conn)
    for row in conn.execute("SELECT * FROM anime ORDER BY display_title"):
        keys = list(_anime_title_match_keys(row))
        if row["anilist_id"] is not None:
            keys.append(f"anilist:{row['anilist_id']}")
        keys.extend(metadata_keys.get(int(row["id"]), set()))
        for key in set(keys):
            groups.setdefault(key, []).append(row)
    seen: set[tuple[int, ...]] = set()
    duplicates: list[tuple[str, list[sqlite3.Row]]] = []
    for key, rows in groups.items():
        unique_rows = list({int(row["id"]): row for row in rows}.values())
        ids = tuple(sorted(int(row["id"]) for row in unique_rows))
        if len(ids) > 1 and ids not in seen:
            seen.add(ids)
            duplicates.append((key, unique_rows))
    rows = list(conn.execute("SELECT * FROM anime ORDER BY display_title"))
    for idx, left in enumerate(rows):
        for right in rows[idx + 1 :]:
            ids = tuple(sorted((int(left["id"]), int(right["id"]))))
            if ids in seen:
                continue
            left_title = left["canonical_title"]
            right_title = right["canonical_title"]
            if not left_title or not right_title:
                continue
            if SequenceMatcher(None, left_title, right_title).ratio() >= 0.82:
                seen.add(ids)
                duplicates.append((f"similar:{left_title} ~ {right_title}", [left, right]))
    return duplicates


def _safe_metadata_anilist_keys(conn: sqlite3.Connection) -> dict[int, set[str]]:
    trusted_ids = {
        str(row["anilist_id"])
        for row in conn.execute("SELECT anilist_id FROM anime WHERE anilist_id IS NOT NULL")
        if str(row["anilist_id"]).strip()
    }
    trusted_ids.update(
        str(row["provider_media_id"])
        for row in conn.execute(
            """
            SELECT provider_media_id FROM metadata_matches
            WHERE provider = 'anilist' AND selected = 1
            """
        )
        if str(row["provider_media_id"]).strip()
    )
    keys_by_anime: dict[int, set[str]] = {}
    for row in conn.execute(
        """
        SELECT anime_id, provider_media_id, confidence_score, selected
        FROM metadata_matches
        WHERE provider = 'anilist'
        """
    ):
        media_id = str(row["provider_media_id"] or "").strip()
        if not media_id:
            continue
        selected = bool(row["selected"])
        confidence = float(row["confidence_score"] or 0)
        if not selected and (media_id not in trusted_ids or confidence < SAFE_METADATA_MATCH_CONFIDENCE):
            continue
        keys_by_anime.setdefault(int(row["anime_id"]), set()).add(f"anilist:{media_id}")
    return keys_by_anime


def safe_duplicate_groups(conn: sqlite3.Connection) -> list[tuple[str, list[sqlite3.Row]]]:
    groups: dict[str, list[sqlite3.Row]] = {}
    metadata_keys = _safe_metadata_anilist_keys(conn)
    for row in conn.execute("SELECT * FROM anime ORDER BY id"):
        keys: list[str] = []
        if row["anilist_id"] is not None:
            keys.append(f"anilist:{row['anilist_id']}")
        keys.extend(metadata_keys.get(int(row["id"]), set()))
        keys.extend(f"title:{key}" for key in _anime_title_match_keys(row))
        for key in set(keys):
            groups.setdefault(key, []).append(row)
    seen: set[tuple[int, ...]] = set()
    duplicates: list[tuple[str, list[sqlite3.Row]]] = []
    for key, rows in groups.items():
        unique_rows = list({int(row["id"]): row for row in rows}.values())
        ids = tuple(sorted(int(row["id"]) for row in unique_rows))
        if len(ids) > 1 and ids not in seen:
            seen.add(ids)
            duplicates.append((key, unique_rows))
    return duplicates


def _anime_merge_rank(conn: sqlite3.Connection, row: sqlite3.Row) -> tuple[int, int, int, int, int, int, int]:
    stats = conn.execute(
        """
        SELECT
            COUNT(*) AS episode_count,
            COALESCE(SUM(CASE WHEN watched = 1 THEN 1 ELSE 0 END), 0) AS watched_count
        FROM episodes
        WHERE anime_id = ?
        """,
        (row["id"],),
    ).fetchone()
    return (
        1 if row["anilist_id"] is not None else 0,
        1 if row["cover_path"] or row["cover_url"] else 0,
        int(stats["watched_count"] or 0),
        _status_merge_rank(row["status"]),
        1 if row["last_watched_at"] else 0,
        int(stats["episode_count"] or 0),
        -int(row["id"]),
    )


def merge_safe_duplicates(conn: sqlite3.Connection) -> dict[str, Any]:
    merged: list[dict[str, Any]] = []
    while True:
        groups = safe_duplicate_groups(conn)
        if not groups:
            break
        _key, rows = groups[0]
        target = max(rows, key=lambda row: _anime_merge_rank(conn, row))
        for source in rows:
            if int(source["id"]) == int(target["id"]):
                continue
            if get_anime_by_id(conn, int(source["id"])) is None:
                continue
            result = merge_anime(conn, int(target["id"]), int(source["id"]))
            merged.append(result)
            target = get_anime_by_id(conn, int(target["id"])) or target
    return {"merged": len(merged), "merges": merged}


def merge_anime(conn: sqlite3.Connection, target_id: int, source_id: int) -> dict[str, Any]:
    if target_id == source_id:
        raise ValueError("cannot merge an anime into itself")
    target = get_anime_by_id(conn, target_id)
    source = get_anime_by_id(conn, source_id)
    if target is None or source is None:
        raise KeyError("source or target anime not found")

    episode_map: dict[int, int] = {}
    with conn:
        for source_ep in episodes_for_anime(conn, source_id):
            target_ep = find_episode(conn, target_id, source_ep["episode_key"])
            if target_ep is None:
                cur = conn.execute(
                    """
                    INSERT INTO episodes(
                        anime_id, episode_key, episode_number, title, watched, watched_at,
                        first_started_at, last_started_at, source_label, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        target_id,
                        source_ep["episode_key"],
                        source_ep["episode_number"],
                        source_ep["title"],
                        source_ep["watched"],
                        source_ep["watched_at"],
                        source_ep["first_started_at"],
                        source_ep["last_started_at"],
                        source_ep["source_label"],
                        source_ep["created_at"],
                        now_iso(),
                    ),
                )
                episode_map[int(source_ep["id"])] = int(cur.lastrowid)
            else:
                watched = bool(target_ep["watched"] or source_ep["watched"])
                watched_at = target_ep["watched_at"] or source_ep["watched_at"]
                if target_ep["watched_at"] and source_ep["watched_at"]:
                    watched_at = max(str(target_ep["watched_at"]), str(source_ep["watched_at"]))
                conn.execute(
                    """
                    UPDATE episodes
                    SET watched = ?,
                        watched_at = ?,
                        first_started_at = COALESCE(episodes.first_started_at, ?),
                        last_started_at = COALESCE(?, episodes.last_started_at),
                        title = COALESCE(episodes.title, ?),
                        source_label = COALESCE(episodes.source_label, ?),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        1 if watched else 0,
                        watched_at if watched else None,
                        source_ep["first_started_at"],
                        source_ep["last_started_at"],
                        source_ep["title"],
                        source_ep["source_label"],
                        now_iso(),
                        target_ep["id"],
                    ),
                )
                episode_map[int(source_ep["id"])] = int(target_ep["id"])

        notes = target["notes"] or ""
        source_notes = source["notes"] or ""
        if source_notes and source_notes not in notes:
            notes = (notes + "\n\nMerged notes from " + source["display_title"] + ":\n" + source_notes).strip()
        fields: dict[str, Any] = {"notes": notes or None}
        if _status_merge_rank(source["status"]) > _status_merge_rank(target["status"]):
            fields["status"] = source["status"]
        for field in ("anilist_id", "total_episodes", "cover_url", "cover_path", "last_watched_at"):
            if target[field] is None and source[field] is not None:
                fields[field] = source[field]
        if source["last_watched_at"] and target["last_watched_at"]:
            fields["last_watched_at"] = max(str(source["last_watched_at"]), str(target["last_watched_at"]))
        update_anime_fields(conn, target_id, **fields)

        for row in conn.execute("SELECT * FROM metadata_matches WHERE anime_id = ?", (source_id,)):
            conn.execute(
                """
                INSERT INTO metadata_matches(
                    anime_id, provider, provider_media_id, confidence_score, selected, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(anime_id, provider, provider_media_id) DO UPDATE SET
                    confidence_score = MAX(metadata_matches.confidence_score, excluded.confidence_score),
                    selected = MAX(metadata_matches.selected, excluded.selected),
                    payload_json = excluded.payload_json
                """,
                (
                    target_id,
                    row["provider"],
                    row["provider_media_id"],
                    row["confidence_score"],
                    row["selected"],
                    row["payload_json"],
                    row["created_at"],
                ),
            )

        for old_episode_id, new_episode_id in episode_map.items():
            conn.execute(
                "UPDATE watch_events SET anime_id = ?, episode_id = ? WHERE anime_id = ? AND episode_id = ?",
                (target_id, new_episode_id, source_id, old_episode_id),
            )
        conn.execute("UPDATE watch_events SET anime_id = ? WHERE anime_id = ?", (target_id, source_id))
        # the AllAnime shows tracked under the merged entry belong to the one that stays
        conn.execute("UPDATE allanime_links SET anime_id = ? WHERE anime_id = ?", (target_id, source_id))
        conn.execute("DELETE FROM anime WHERE id = ?", (source_id,))

        count = conn.execute("SELECT COUNT(*) AS count FROM episodes WHERE anime_id = ?", (target_id,)).fetchone()[
            "count"
        ]
        conn.execute(
            "UPDATE anime SET available_episode_count = ?, updated_at = ? WHERE id = ?",
            (int(count), now_iso(), target_id),
        )

    return {"target_id": target_id, "source_id": source_id, "episode_count": len(episode_map)}


def _parsed_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _incoming_is_newer(incoming: object, current: object) -> bool:
    incoming_time = _parsed_timestamp(incoming)
    if incoming_time is None:
        return False
    current_time = _parsed_timestamp(current)
    return current_time is None or incoming_time >= current_time


def _latest_timestamp(*values: object) -> str | None:
    present = [str(value) for value in values if str(value or "").strip()]
    if not present:
        return None
    return max(
        present,
        key=lambda value: (
            _parsed_timestamp(value) or datetime.min.replace(tzinfo=timezone.utc),
            value,
        ),
    )


def _earliest_timestamp(*values: object) -> str | None:
    present = [str(value) for value in values if str(value or "").strip()]
    if not present:
        return None
    return min(
        present,
        key=lambda value: (
            _parsed_timestamp(value) or datetime.max.replace(tzinfo=timezone.utc),
            value,
        ),
    )


def import_data(
    conn: sqlite3.Connection,
    data: dict[str, Any],
    *,
    update_existing: bool = True,
    prefer_newer: bool = False,
) -> dict[str, int]:
    anime_id_map: dict[int, int] = {}
    episode_id_map: dict[int, int] = {}
    imported_source_anime_ids: set[int] = set()
    imported_anime = 0
    updated_anime = 0
    skipped_anime = 0
    imported_episodes = 0
    imported_metadata = 0
    imported_events = 0
    with conn:
        for fallback_id, item in enumerate(data.get("anime", []), start=1):
            title = item.get("display_title") or item.get("source_title") or item.get("canonical_title")
            if not title:
                continue
            source_anime_id = _import_row_id(item, fallback_id)
            existing = None
            if item.get("anilist_id") is not None:
                existing = conn.execute("SELECT * FROM anime WHERE anilist_id = ?", (item["anilist_id"],)).fetchone()
            if existing is None:
                existing = get_anime(conn, str(title))
            created = False
            if existing is None:
                anime, created = get_or_create_anime(
                    conn,
                    str(title),
                    source_title=item.get("source_title") or str(title),
                    status=item.get("status") if item.get("status") in STATUSES else "watching",
                )
                imported_anime += 1 if created else 0
                imported_source_anime_ids.add(source_anime_id)
            else:
                anime = existing
                if not update_existing:
                    skipped_anime += 1
                    anime_id_map[source_anime_id] = int(anime["id"])
                    continue
                updated_anime += 1
                imported_source_anime_ids.add(source_anime_id)
            anime_id_map[source_anime_id] = int(anime["id"])
            if prefer_newer:
                incoming_preferred = created or _incoming_is_newer(
                    item.get("updated_at"),
                    anime["updated_at"],
                )
                fields: dict[str, Any] = {}
                if incoming_preferred:
                    if item.get("status") in STATUSES:
                        fields["status"] = item["status"]
                    for field in (
                        "display_title",
                        "source_title",
                        "anilist_id",
                        "total_episodes",
                        "cover_url",
                        "notes",
                    ):
                        if item.get(field) is not None:
                            fields[field] = item[field]
                else:
                    for field in ("anilist_id", "total_episodes", "cover_url", "notes"):
                        if anime[field] is None and item.get(field) is not None:
                            fields[field] = item[field]
                if anime["cover_path"] is None and item.get("cover_path") is not None:
                    fields["cover_path"] = item["cover_path"]
                latest_watched = _latest_timestamp(anime["last_watched_at"], item.get("last_watched_at"))
                if latest_watched != anime["last_watched_at"]:
                    fields["last_watched_at"] = latest_watched
                changed_fields = {key: value for key, value in fields.items() if anime[key] != value}
                if changed_fields:
                    update_anime_fields(conn, anime["id"], **changed_fields)
                    if incoming_preferred and item.get("updated_at"):
                        conn.execute(
                            "UPDATE anime SET updated_at = ? WHERE id = ?",
                            (item["updated_at"], anime["id"]),
                        )
                if created:
                    conn.execute(
                        """
                        UPDATE anime
                        SET created_at = COALESCE(?, created_at),
                            updated_at = COALESCE(?, updated_at)
                        WHERE id = ?
                        """,
                        (item.get("created_at"), item.get("updated_at"), anime["id"]),
                    )
            else:
                update_anime_fields(
                    conn,
                    anime["id"],
                    status=item.get("status") if item.get("status") in STATUSES else anime["status"],
                    anilist_id=item.get("anilist_id") or anime["anilist_id"],
                    total_episodes=item.get("total_episodes") or anime["total_episodes"],
                    cover_url=item.get("cover_url") or anime["cover_url"],
                    cover_path=item.get("cover_path") or anime["cover_path"],
                    notes=item.get("notes") or anime["notes"],
                    last_watched_at=item.get("last_watched_at") or anime["last_watched_at"],
                )

        for fallback_id, item in enumerate(data.get("episodes", []), start=1):
            source_anime_id = _import_row_id({"id": item.get("anime_id")}, -1)
            if source_anime_id not in imported_source_anime_ids:
                continue
            anime_id = anime_id_map.get(source_anime_id)
            if anime_id is None:
                continue
            episode, episode_created = get_or_create_episode(conn, anime_id, str(item["episode_key"]))
            source_episode_id = _import_row_id(item, fallback_id)
            episode_id_map[source_episode_id] = int(episode["id"])
            if prefer_newer:
                incoming_preferred = episode_created or _incoming_is_newer(
                    item.get("updated_at"),
                    episode["updated_at"],
                )
                episode_number = episode["episode_number"]
                title = episode["title"]
                source_label = episode["source_label"]
                if incoming_preferred:
                    episode_number = item.get("episode_number") or episode_number
                    title = item.get("title") or title
                    source_label = item.get("source_label") or source_label
                else:
                    episode_number = episode_number or item.get("episode_number")
                    title = title or item.get("title")
                    source_label = source_label or item.get("source_label")
                watched = bool(episode["watched"] or item.get("watched"))
                watched_at = _latest_timestamp(
                    episode["watched_at"],
                    item.get("watched_at") if item.get("watched") else None,
                )
                first_started_at = _earliest_timestamp(episode["first_started_at"], item.get("first_started_at"))
                last_started_at = _latest_timestamp(episode["last_started_at"], item.get("last_started_at"))
                changed = any(
                    (
                        episode["episode_number"] != episode_number,
                        episode["title"] != title,
                        bool(episode["watched"]) != watched,
                        episode["watched_at"] != (watched_at if watched else None),
                        episode["first_started_at"] != first_started_at,
                        episode["last_started_at"] != last_started_at,
                        episode["source_label"] != source_label,
                    )
                )
                updated_at = episode["updated_at"]
                if episode_created:
                    updated_at = item.get("updated_at") or updated_at
                elif changed:
                    updated_at = (
                        item.get("updated_at")
                        if incoming_preferred and item.get("updated_at")
                        else now_iso()
                    )
                conn.execute(
                    """
                    UPDATE episodes
                    SET episode_number = ?, title = ?, watched = ?, watched_at = ?,
                        first_started_at = ?, last_started_at = ?, source_label = ?,
                        created_at = COALESCE(?, created_at), updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        episode_number,
                        title,
                        1 if watched else 0,
                        watched_at if watched else None,
                        first_started_at,
                        last_started_at,
                        source_label,
                        item.get("created_at") if episode_created else None,
                        updated_at,
                        episode["id"],
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE episodes
                    SET episode_number = COALESCE(?, episode_number),
                        title = COALESCE(?, title),
                        watched = ?,
                        watched_at = ?,
                        first_started_at = COALESCE(first_started_at, ?),
                        last_started_at = COALESCE(?, last_started_at),
                        source_label = COALESCE(?, source_label),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        item.get("episode_number"),
                        item.get("title"),
                        1 if item.get("watched") else episode["watched"],
                        item.get("watched_at") if item.get("watched") else episode["watched_at"],
                        item.get("first_started_at"),
                        item.get("last_started_at"),
                        item.get("source_label"),
                        now_iso(),
                        episode["id"],
                    ),
                )
            imported_episodes += 1

        for item in data.get("metadata_matches", []):
            source_anime_id = _import_row_id({"id": item.get("anime_id")}, -1)
            if source_anime_id not in imported_source_anime_ids:
                continue
            anime_id = anime_id_map.get(source_anime_id)
            if anime_id is None:
                continue
            conn.execute(
                """
                INSERT INTO metadata_matches(
                    anime_id, provider, provider_media_id, confidence_score, selected, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(anime_id, provider, provider_media_id) DO UPDATE SET
                    confidence_score = CASE
                        WHEN excluded.confidence_score > metadata_matches.confidence_score
                            THEN excluded.confidence_score
                        ELSE metadata_matches.confidence_score
                    END,
                    selected = CASE
                        WHEN excluded.selected > metadata_matches.selected THEN excluded.selected
                        ELSE metadata_matches.selected
                    END,
                    payload_json = CASE
                        WHEN excluded.selected >= metadata_matches.selected THEN excluded.payload_json
                        ELSE metadata_matches.payload_json
                    END
                """,
                (
                    anime_id,
                    item.get("provider") or "anilist",
                    str(item.get("provider_media_id") or ""),
                    float(item.get("confidence_score") or 0.0),
                    1 if item.get("selected") else 0,
                    item.get("payload_json") or "{}",
                    item.get("created_at") or now_iso(),
                ),
            )
            imported_metadata += 1

        for item in data.get("watch_events", []):
            source_anime_id = _import_row_id({"id": item.get("anime_id")}, -1)
            if source_anime_id not in imported_source_anime_ids:
                continue
            anime_id = anime_id_map.get(source_anime_id)
            if anime_id is None:
                continue
            source_episode_id = _import_row_id({"id": item.get("episode_id")}, -1)
            episode_id = episode_id_map.get(source_episode_id)
            event_type = item.get("event_type")
            payload_json = item.get("payload_json") or "{}"
            created_at = item.get("created_at") or now_iso()
            if event_type not in {
                "launch",
                "title_selected",
                "episodes_listed",
                "playback_started",
                "playback_finished",
                "playback_failed",
            }:
                continue
            duplicate = conn.execute(
                """
                SELECT 1 FROM watch_events
                WHERE anime_id IS ? AND episode_id IS ? AND event_type = ? AND payload_json = ? AND created_at = ?
                LIMIT 1
                """,
                (anime_id, episode_id, event_type, payload_json, created_at),
            ).fetchone()
            if duplicate is not None:
                continue
            conn.execute(
                """
                INSERT INTO watch_events(anime_id, episode_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (anime_id, episode_id, event_type, payload_json, created_at),
            )
            imported_events += 1
    return {
        "anime": imported_anime,
        "updated_anime": updated_anime,
        "skipped_anime": skipped_anime,
        "episodes": imported_episodes,
        "metadata": imported_metadata,
        "events": imported_events,
    }


def _import_row_id(item: dict[str, Any], fallback: int) -> int:
    try:
        value = item.get("id")
        if value is None:
            return fallback
        return int(value)
    except (TypeError, ValueError):
        return fallback


def repair_database(conn: sqlite3.Connection, fix: bool = False) -> dict[str, Any]:
    report: dict[str, Any] = {}
    orphaned = list(
        conn.execute(
            """
            SELECT episodes.* FROM episodes
            LEFT JOIN anime ON anime.id = episodes.anime_id
            WHERE anime.id IS NULL
            """
        )
    )
    duplicate_groups = list(
        conn.execute(
            """
            SELECT anime_id, episode_key, COUNT(*) AS count
            FROM episodes
            GROUP BY anime_id, episode_key
            HAVING COUNT(*) > 1
            """
        )
    )
    duplicate_anime_groups = safe_duplicate_groups(conn)
    missing_watched_at = list(conn.execute("SELECT * FROM episodes WHERE watched = 1 AND watched_at IS NULL"))
    missing_started_at = list(
        conn.execute(
            """
            SELECT * FROM episodes
            WHERE last_started_at IS NOT NULL AND first_started_at IS NULL
            """
        )
    )
    broken_covers = [
        row
        for row in conn.execute("SELECT * FROM anime WHERE cover_path IS NOT NULL")
        if not Path(row["cover_path"]).expanduser().exists()
    ]
    started_from_events = list(
        conn.execute(
            """
            SELECT
                episodes.id AS episode_id,
                episodes.first_started_at,
                episodes.last_started_at,
                MIN(watch_events.created_at) AS first_event_started_at,
                MAX(watch_events.created_at) AS last_event_started_at
            FROM episodes
            JOIN watch_events ON watch_events.episode_id = episodes.id
            WHERE watch_events.event_type = 'playback_started'
            GROUP BY episodes.id
            HAVING
                episodes.first_started_at IS NULL
                OR episodes.last_started_at IS NULL
                OR episodes.first_started_at != first_event_started_at
                OR episodes.last_started_at != last_event_started_at
            """
        )
    )
    report.update(
        {
            "orphaned_episodes": len(orphaned),
            "duplicate_anime_groups": len(duplicate_anime_groups),
            "duplicate_episode_groups": len(duplicate_groups),
            "watched_missing_watched_at": len(missing_watched_at),
            "started_missing_first_started_at": len(missing_started_at),
            "broken_cover_paths": len(broken_covers),
            "started_timestamps_differ_from_events": len(started_from_events),
        }
    )
    if fix:
        duplicate_merge_report = merge_safe_duplicates(conn)
        ts = now_iso()
        with conn:
            conn.execute(
                """
                UPDATE anime
                SET available_episode_count = (
                    SELECT COUNT(*) FROM episodes WHERE episodes.anime_id = anime.id
                ),
                updated_at = ?
                """,
                (ts,),
            )
            conn.execute("DELETE FROM episodes WHERE anime_id NOT IN (SELECT id FROM anime)")
            conn.execute("UPDATE episodes SET watched_at = ? WHERE watched = 1 AND watched_at IS NULL", (ts,))
            conn.execute(
                "UPDATE episodes SET first_started_at = last_started_at WHERE last_started_at IS NOT NULL AND first_started_at IS NULL"
            )
            for row in started_from_events:
                conn.execute(
                    """
                    UPDATE episodes
                    SET first_started_at = ?,
                        last_started_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (row["first_event_started_at"], row["last_event_started_at"], ts, row["episode_id"]),
                )
            for row in broken_covers:
                conn.execute("UPDATE anime SET cover_path = NULL, updated_at = ? WHERE id = ?", (ts, row["id"]))
        report["fixed"] = True
        report["duplicate_anime_merged"] = duplicate_merge_report["merged"]
    else:
        report["fixed"] = False
    return report


def backup_database(db_path: Path, dest_dir: Path | None = None) -> Path:
    dest_dir = dest_dir or db_path.parent
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = dest_dir / f"watchlist-{stamp}.sqlite3"
    shutil.copy2(db_path, dest)
    return dest


def restore_database(source: Path, db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, db_path)
