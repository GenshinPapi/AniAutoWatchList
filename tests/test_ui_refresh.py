from __future__ import annotations

import os
import sqlite3

import pytest
from PIL import Image

from ani_watchlist import gui
from ani_watchlist.db import initialize
from ani_watchlist.gui import (
    COLORS,
    COVER_H,
    COVER_W,
    WatchlistApp,
    activity_label,
    cached_cover_thumbnail,
    cover_thumbnail,
    media_status_label,
    style_tab_button,
)
from ani_watchlist.paths import get_paths
from ani_watchlist.store import anime_title_index, get_anime, get_or_create_anime, update_anime_fields


SIZE = (COVER_W, COVER_H)
BACKGROUND = "#101010"
FILL = "#303030"


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[index : index + 2], 16) for index in (1, 3, 5))


def near(pixel: tuple[int, int, int], colour: str, tolerance: int = 12) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(pixel, rgb(colour)))


def write_cover(path, size: tuple[int, int], colour: str = "#c03030") -> str:
    Image.new("RGB", size, colour).save(path)
    return str(path)


def test_activity_and_status_text_reads_in_words() -> None:
    assert activity_label("playback_finished") == "Finished"
    assert activity_label("launch") == "Opened ani-cli"
    # an event this version does not know still reads as words
    assert activity_label("cloud_sync_done") == "Cloud sync done"
    assert media_status_label("NOT_YET_RELEASED") == "Not yet released"
    assert media_status_label(None) == ""


class FakeButton:
    def __init__(self) -> None:
        self.options: dict[str, object] = {}

    def configure(self, **options: object) -> None:
        self.options.update(options)


def test_the_current_tab_is_filled_and_the_others_lift_on_hover() -> None:
    button = FakeButton()

    style_tab_button(button, active=True)
    assert button.options["bg"] == COLORS["accent"]
    assert button.options["activebackground"] == COLORS["accent_hover"]

    style_tab_button(button, active=False)
    assert button.options["bg"] == COLORS["panel_alt"]
    assert button.options["fg"] == COLORS["text"]
    assert button.options["activebackground"] == COLORS["hover"]


def test_a_poster_shaped_cover_fills_its_rounded_frame(tmp_path) -> None:
    cover = write_cover(tmp_path / "poster.jpg", (460, 650))

    thumbnail = cover_thumbnail(cover, SIZE, background=BACKGROUND, fill=FILL)

    assert thumbnail.size == SIZE
    # the picture reaches every edge, and only the rounded corners show what is behind the card
    assert near(thumbnail.getpixel((COVER_W // 2, 1)), "#c03030")
    assert near(thumbnail.getpixel((1, COVER_H // 2)), "#c03030")
    assert near(thumbnail.getpixel((0, 0)), BACKGROUND)
    assert near(thumbnail.getpixel((COVER_W - 1, COVER_H - 1)), BACKGROUND)


def test_an_oddly_shaped_cover_is_shown_whole(tmp_path) -> None:
    banner = write_cover(tmp_path / "banner.png", (800, 300))

    thumbnail = cover_thumbnail(banner, SIZE, background=BACKGROUND, fill=FILL)

    assert thumbnail.size == SIZE
    # nothing is cropped away: the banner sits across the middle with the frame's fill above and below
    assert near(thumbnail.getpixel((COVER_W // 2, COVER_H // 2)), "#c03030")
    assert near(thumbnail.getpixel((COVER_W // 2, 12)), FILL)
    assert near(thumbnail.getpixel((COVER_W // 2, COVER_H - 12)), FILL)


def test_a_thumbnail_is_made_once_and_redone_when_the_cover_changes(tmp_path, monkeypatch) -> None:
    cover = write_cover(tmp_path / "cover.jpg", (460, 650), "#2060c0")
    cache = tmp_path / "thumbs"
    made: list[str] = []
    real = gui.cover_thumbnail

    def counting(path, size, **options):
        made.append(path)
        return real(path, size, **options)

    monkeypatch.setattr(gui, "cover_thumbnail", counting)
    options = {"background": BACKGROUND, "fill": FILL, "cache_dir": cache}

    first = cached_cover_thumbnail(cover, SIZE, **options)
    second = cached_cover_thumbnail(cover, SIZE, **options)

    assert len(made) == 1
    assert len(list(cache.glob("*.jpg"))) == 1
    assert second.size == SIZE and near(second.getpixel((COVER_W // 2, COVER_H // 2)), "#2060c0")
    assert near(first.getpixel((COVER_W // 2, COVER_H // 2)), "#2060c0")

    # the same path with a new picture, as a metadata refresh leaves it
    write_cover(cover, (460, 650), "#20a040")
    later = os.stat(cover).st_mtime_ns + 5_000_000_000
    os.utime(cover, ns=(later, later))
    third = cached_cover_thumbnail(cover, SIZE, **options)

    assert len(made) == 2
    assert near(third.getpixel((COVER_W // 2, COVER_H // 2)), "#20a040")
    # the replacement took the old thumbnail's place rather than piling up beside it
    assert len(list(cache.glob("*.jpg"))) == 1


def test_a_cache_that_cannot_be_written_still_yields_the_cover(tmp_path) -> None:
    cover = write_cover(tmp_path / "cover.jpg", (460, 650))
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("in the way")

    thumbnail = cached_cover_thumbnail(cover, SIZE, background=BACKGROUND, fill=FILL, cache_dir=blocked)

    assert thumbnail.size == SIZE


def test_title_index_answers_exactly_as_the_full_scan(app_env) -> None:
    conn = initialize()
    for title, source in (
        ("Frieren: Beyond Journey's End (Sousou no Frieren)", "Sousou no Frieren (28 episodes)"),
        ("Overgeared (Tempal: Item no Chikara)", "Overgeared (Tempal: Item no Chikara) (12 episodes)"),
        ("ONE PIECE", "1P"),
        ("Dandadan", "DAN DA DAN"),
        ("The Apothecary Diaries Season 3", "Kusuriya no Hitorigoto 3rd Season"),
    ):
        get_or_create_anime(conn, title, source_title=source)
    index = anime_title_index(conn)
    probes = [
        "Sousou no Frieren",
        "frieren: beyond journey's end",
        "Tempal: Item no Chikara",
        "Overgeared",
        "one piece",
        "DAN DA DAN",
        "Kusuriya no Hitorigoto 3rd Season",
        "The Apothecary Diaries",
        "Something Else Entirely",
        "",
    ]

    for probe in probes:
        scanned = get_anime(conn, probe)
        indexed = get_anime(conn, probe, title_index=index)
        assert (scanned["id"] if scanned else None) == (indexed["id"] if indexed else None), probe
    assert get_anime(conn, "Sousou no Frieren", title_index=index) is not None
    assert get_anime(conn, "Something Else Entirely", title_index=index) is None


def card_app() -> WatchlistApp:
    app = object.__new__(WatchlistApp)
    app.conn = initialize()
    return app


def test_card_lookups_follow_changes_from_this_app_and_from_other_processes(app_env) -> None:
    app = card_app()
    item = {"id": 900, "display_title": "Dandadan"}
    assert app.discovery_watchlist_anime(item) is None

    # a change through the app's own connection
    anime, _created = get_or_create_anime(app.conn, "Dandadan", status="plan_to_watch")
    assert app.discovery_watchlist_anime(item)["status"] == "plan_to_watch"
    update_anime_fields(app.conn, anime["id"], status="watching")
    assert app.discovery_watchlist_anime(item)["status"] == "watching"

    # a change committed by another connection, the way ani-cli's hook writes
    other = sqlite3.connect(get_paths().db_path)
    other.execute("DELETE FROM anime WHERE id = ?", (anime["id"],))
    other.commit()
    other.close()
    assert app.discovery_watchlist_anime(item) is None


def test_card_lookups_reuse_the_index_until_the_database_changes(app_env, monkeypatch) -> None:
    app = card_app()
    get_or_create_anime(app.conn, "Dandadan")
    builds: list[int] = []
    real = gui.anime_title_index

    def counting(conn):
        builds.append(1)
        return real(conn)

    monkeypatch.setattr(gui, "anime_title_index", counting)

    for title in ("Dandadan", "One Piece", "Bleach", "Naruto"):
        app.discovery_watchlist_anime({"id": None, "display_title": title})
    assert len(builds) == 1

    get_or_create_anime(app.conn, "Bleach")
    assert app.discovery_watchlist_anime({"id": None, "display_title": "Bleach"}) is not None
    assert len(builds) == 2


def test_thumbnails_live_in_the_cache_directory(app_env) -> None:
    paths = get_paths()

    assert paths.thumbnail_dir == paths.cache_dir / "thumbnails"


@pytest.mark.parametrize("flag", ["--action-smoke-test"])
def test_the_data_changing_smoke_test_is_gone(flag: str) -> None:
    with pytest.raises(SystemExit):
        gui.main([flag])
