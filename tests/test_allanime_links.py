from __future__ import annotations

import json
import sqlite3

from ani_watchlist import launcher
from ani_watchlist.db import initialize, migrate
from ani_watchlist.hook import run
from ani_watchlist.paths import get_paths
from ani_watchlist.store import (
    anime_for_allanime_id,
    delete_anime,
    episodes_for_anime,
    get_or_create_anime,
    link_allanime_id,
    list_anime,
    merge_anime,
    record_event,
    update_anime_fields,
)


SHOW_ID = "SB3Ehb3gAxGYHYJ2n"
OLD_TITLE = "Spare Me, Great Lord! Season 3 (Dawang Raoming 3) (11 episodes)"
NEW_TITLE = "Master's Mercy 3 (Dawang Raoming 3) (12 episodes)"


def finish(title: str, episode: str, *, allanime_id: str | None = SHOW_ID) -> None:
    args = ["playback-finished", "--title", title, "--source-title", title, "--episode", episode]
    args += ["--exit-code", "0", "--duration-seconds", "1400"]
    if allanime_id is not None:
        args += ["--allanime-id", allanime_id]
    assert run(args) == 0


def watched(conn: sqlite3.Connection, anime_id: int) -> list[str]:
    return [row["episode_key"] for row in episodes_for_anime(conn, anime_id) if row["watched"]]


def spare_me(conn: sqlite3.Connection):
    anime, _created = get_or_create_anime(conn, "Spare Me, Great Lord! Season 3 (Dawang Raoming 3)", OLD_TITLE)
    update_anime_fields(conn, anime["id"], anilist_id=199353)
    return anime


def test_a_show_renamed_on_allanime_stays_on_the_entry_the_app_launched(app_env, monkeypatch) -> None:
    conn = initialize()
    entry = spare_me(conn)
    # what the app sets when Continue launches ani-cli for this entry
    monkeypatch.setenv("ANI_WATCH_ANIME_ID", str(entry["id"]))
    monkeypatch.setenv("ANI_WATCH_ALLANIME_ID", SHOW_ID)

    for event in (
        ["title-selected", "--title", NEW_TITLE, "--source-title", NEW_TITLE],
        ["episodes-listed", "--title", NEW_TITLE, "--source-title", NEW_TITLE, "--episodes-json", json.dumps([str(n) for n in range(1, 13)])],
        ["playback-started", "--title", NEW_TITLE, "--source-title", NEW_TITLE, "--episode", "12"],
    ):
        assert run([*event, "--allanime-id", SHOW_ID]) == 0
    finish(NEW_TITLE, "12")

    assert [row["id"] for row in list_anime(conn)] == [entry["id"]]
    assert watched(conn, entry["id"]) == ["12"]
    assert anime_for_allanime_id(conn, SHOW_ID)["id"] == entry["id"]


def test_ani_cli_run_by_hand_follows_the_show_after_a_rename(app_env) -> None:
    conn = initialize()
    entry = spare_me(conn)
    # an earlier run under the old title, matched by title, teaches the hook which show this is
    finish(OLD_TITLE, "11")
    assert anime_for_allanime_id(conn, SHOW_ID)["id"] == entry["id"]

    # no app launch this time, and a title that matches nothing on the watchlist
    finish(NEW_TITLE, "12")

    assert [row["id"] for row in list_anime(conn)] == [entry["id"]]
    assert watched(conn, entry["id"]) == ["11", "12"]


def test_the_launched_entry_only_claims_the_show_it_was_launched_for(app_env, monkeypatch) -> None:
    conn = initialize()
    entry = spare_me(conn)
    monkeypatch.setenv("ANI_WATCH_ANIME_ID", str(entry["id"]))
    monkeypatch.setenv("ANI_WATCH_ALLANIME_ID", SHOW_ID)

    # ani-cli ended up playing another show (a title search that landed elsewhere)
    finish("Solo Leveling (Ore dake Level Up na Ken) (12 episodes)", "3", allanime_id="otherShowId")

    titles = sorted(row["display_title"] for row in list_anime(conn))
    assert titles == ["Solo Leveling (Ore dake Level Up na Ken)", "Spare Me, Great Lord! Season 3 (Dawang Raoming 3)"]
    assert watched(conn, entry["id"]) == []


def test_events_without_an_allanime_id_still_match_by_title(app_env) -> None:
    conn = initialize()
    entry = spare_me(conn)

    finish(OLD_TITLE, "4", allanime_id=None)

    assert [row["id"] for row in list_anime(conn)] == [entry["id"]]
    assert watched(conn, entry["id"]) == ["4"]


def test_merging_keeps_the_link_and_deleting_drops_it(app_env) -> None:
    conn = initialize()
    keep = spare_me(conn)
    duplicate, _created = get_or_create_anime(conn, "Master's Mercy 3 (Dawang Raoming 3)", NEW_TITLE)
    link_allanime_id(conn, SHOW_ID, duplicate["id"])

    merge_anime(conn, keep["id"], duplicate["id"])
    assert anime_for_allanime_id(conn, SHOW_ID)["id"] == keep["id"]

    delete_anime(conn, keep["id"])
    assert anime_for_allanime_id(conn, SHOW_ID) is None
    assert conn.execute("SELECT COUNT(*) FROM allanime_links").fetchone()[0] == 0


def test_upgrading_learns_links_from_the_launch_history(app_env) -> None:
    conn = initialize()
    entry = spare_me(conn)
    other, _created = get_or_create_anime(conn, "Overgeared (Tempal: Item no Chikara)")
    # history as an older version recorded it: ani-cli's argv, then the entry its run was tracked under,
    # with another run's event landing in between
    record_event(conn, "launch", {"argv": ["/bin/ani-cli", "--exit-after-play", "--allanime-id", SHOW_ID, "--episode", "11", OLD_TITLE]})
    record_event(conn, "title_selected", {"title": "Overgeared (Tempal: Item no Chikara) (11 episodes)"}, anime_id=other["id"])
    record_event(conn, "title_selected", {"title": OLD_TITLE}, anime_id=entry["id"])
    record_event(conn, "launch", {"argv": ["/bin/ani-cli", "--select-nth", "1", "Some Search"]})
    # roll the database back to before the links existed, then upgrade it again
    conn.execute("DROP TABLE allanime_links")
    conn.execute("DELETE FROM schema_migrations WHERE version = 4")
    conn.commit()

    migrate(conn)

    links = {row["allanime_id"]: row["anime_id"] for row in conn.execute("SELECT * FROM allanime_links")}
    assert links == {SHOW_ID: entry["id"]}


def test_launch_hands_ani_cli_the_entry_only_with_its_show(monkeypatch) -> None:
    seen: list[dict[str, str]] = []

    class FakeProcess:
        pid = 1

    def fake_popen(command, *, start_new_session, env=None, stdout=None, stderr=None):
        seen.append(dict(env) if env is not None else {})
        return FakeProcess()

    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/home/me/.local/bin/ani-cli" if name == "ani-cli" else None)
    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    # left over from whatever started the app; it must never reach a new run
    monkeypatch.setenv("ANI_WATCH_ANIME_ID", "999")
    monkeypatch.setenv("ANI_WATCH_ALLANIME_ID", "stale")
    monkeypatch.setenv("ANI_WATCH_MEDIA_TITLE", "Stale Show")
    title = "Spare Me, Great Lord! Season 3"

    launcher.launch_episode("Master's Mercy 3", "12", prefer_terminal=False, allanime_id=SHOW_ID, anime_id=383, media_title=title)
    # a watch party guest: no watchlist entry of its own, but the host's name for the show
    launcher.launch_episode("Master's Mercy 3", "12", prefer_terminal=False, allanime_id=SHOW_ID, media_title=title)
    launcher.launch_episode("Master's Mercy 3", "12", prefer_terminal=False, anime_id=383, media_title=title)
    launcher.launch_episode("Master's Mercy 3", "12", prefer_terminal=False)

    assert seen[0]["ANI_WATCH_ANIME_ID"] == "383" and seen[0]["ANI_WATCH_ALLANIME_ID"] == SHOW_ID
    assert seen[0]["ANI_WATCH_MEDIA_TITLE"] == title
    assert "ANI_WATCH_ANIME_ID" not in seen[1]
    assert seen[1]["ANI_WATCH_ALLANIME_ID"] == SHOW_ID and seen[1]["ANI_WATCH_MEDIA_TITLE"] == title
    # without the exact AllAnime show, ani-cli searches by title and may land on another show
    for env in seen[2:]:
        assert not {"ANI_WATCH_ANIME_ID", "ANI_WATCH_ALLANIME_ID", "ANI_WATCH_MEDIA_TITLE"} & set(env)


def test_the_database_path_is_the_test_profile(app_env) -> None:
    assert str(get_paths().db_path).startswith(str(app_env))
