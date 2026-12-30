"""The rest of each franchise: what AniList ties to the library's titles, looked up a few entries
at a time and kept current, and what the library has no part of."""

import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import cast

import pytest

from kura import credentials, franchises, titles
from kura.anilist import API as ANILIST
from kura.anilist import AniList
from kura.config import DataPaths
from kura.core.catalog import Anime, Related, TitleKind
from kura.identify import save_links
from kura.web import Service
from tests.fake_web import Asked, FakeWeb, reply
from tests.services import internet, special_as_a_film
from tests.shelf import NOW, identify, library

# Cowboy Bebop's entries on AniList: the series, its film and two specials.
BEBOP, BEBOP_MOVIE, YOSEATSUME_BLUES, EINS_SUMMER_VACATION = 1, 5, 4037, 17205
ONE_PIECE = 21


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "Anime"


@pytest.fixture
def bebop(paths: DataPaths, conn: sqlite3.Connection, root: Path) -> sqlite3.Connection:
    """Cowboy Bebop's first episode and its film, found on AniList and TMDB."""
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - 01.mkv"])
    library(conn, root, ["Movies/Cowboy Bebop - The Movie (2001).mkv"], minutes=115)
    identify(paths, conn, internet())
    return conn


def a_film(number: int, title: str, *related: Related) -> Anime:
    return Anime(
        id=number,
        title=title,
        titles=(title,),
        kind=TitleKind.MOVIE,
        episodes=1,
        minutes=90,
        start=None,
        end=None,
        airing=False,
        next_episode=None,
        cover=None,
        related=related,
    )


def asked_about(web: FakeWeb) -> list[int]:
    """The entries AniList was asked about, in order."""
    found: list[int] = []
    for request in web.asked:
        variables = cast("dict[str, object]", request.payload.get("variables", {}))
        if "id" in variables:
            found.append(cast("int", variables["id"]))
    return found


def look_up_everything(conn: sqlite3.Connection, anilist: AniList) -> None:
    while franchises.look_up(conn, anilist, NOW):
        pass


def rest_of_bebop(conn: sqlite3.Connection) -> franchises.Rest:
    [title_id] = [
        row["id"] for row in conn.execute("SELECT id FROM titles WHERE name = 'Cowboy Bebop'")
    ]
    franchise = titles.franchise_of(conn, title_id, NOW.date())
    assert franchise is not None
    return franchises.rest(conn, franchise)


def test_a_franchise_is_looked_up_a_few_entries_at_a_time_what_the_library_lacks_first(
    bebop: sqlite3.Connection,
):
    web = internet()
    anilist = AniList(web)

    assert franchises.look_up(bebop, anilist, NOW, count=2) == 2
    assert asked_about(web) == [YOSEATSUME_BLUES, EINS_SUMMER_VACATION]
    shown = rest_of_bebop(bebop)  # before the library's own are asked about again
    assert [entry.name for entry in shown.titles] == [
        "Cowboy Bebop: Yoseatsume Blues",
        "Ein's Summer Vacation",
    ]
    assert not shown.looking
    look_up_everything(bebop, anilist)

    assert asked_about(web) == [YOSEATSUME_BLUES, EINS_SUMMER_VACATION, BEBOP, BEBOP_MOVIE]
    kept = {row["id"]: row for row in bebop.execute("SELECT * FROM anilist_entries")}
    assert kept[YOSEATSUME_BLUES]["name"] == "Cowboy Bebop: Yoseatsume Blues"
    assert (kept[YOSEATSUME_BLUES]["format"], kept[YOSEATSUME_BLUES]["status"]) == (
        "SPECIAL",
        "FINISHED",
    )
    assert kept[YOSEATSUME_BLUES]["started"] == "1998-06-26"
    links = bebop.execute(
        "SELECT relation FROM anilist_links WHERE anilist_id = ? AND related_id = ?",
        (YOSEATSUME_BLUES, BEBOP),
    ).fetchone()
    assert links["relation"] == "PARENT"  # how the library's own entries reach it


def test_each_entry_is_asked_about_again_weekly_or_daily_while_it_airs(
    bebop: sqlite3.Connection,
):
    look_up_everything(bebop, AniList(internet()))
    with bebop:
        bebop.execute(
            "UPDATE anilist_entries SET status = 'RELEASING' WHERE id = ?", (EINS_SUMMER_VACATION,)
        )

    assert franchises.next_to_ask(bebop, NOW + timedelta(hours=23), 6) == []
    assert franchises.next_to_ask(bebop, NOW + timedelta(days=1), 6) == [EINS_SUMMER_VACATION]
    assert sorted(franchises.next_to_ask(bebop, NOW + timedelta(days=7), 6)) == [
        BEBOP,
        BEBOP_MOVIE,
        YOSEATSUME_BLUES,
        EINS_SUMMER_VACATION,
    ]


def test_what_the_library_has_no_part_of_once_its_looked_up(bebop: sqlite3.Connection):
    before = rest_of_bebop(bebop)
    assert (before.titles, before.looking) == ([], True)  # its specials are only names so far

    look_up_everything(bebop, AniList(internet()))
    after = rest_of_bebop(bebop)

    assert not after.looking
    assert [(entry.name, entry.kind, entry.start) for entry in after.titles] == [
        ("Cowboy Bebop: Yoseatsume Blues", TitleKind.SPECIAL, date(1998, 6, 26)),
        ("Ein's Summer Vacation", TitleKind.SPECIAL, date(2012, 12, 21)),
    ]


def test_a_special_the_library_has_among_its_shows_specials_isnt_missing(
    paths: DataPaths, bebop: sqlite3.Connection, root: Path
):
    # TMDB lists Yoseatsume Blues as the show's second special, aired the same day.
    library(bebop, root, ["Cowboy Bebop/Specials/Cowboy Bebop - S00E02.mkv"])
    identify(paths, bebop, internet())

    look_up_everything(bebop, AniList(internet()))

    assert [entry.name for entry in rest_of_bebop(bebop).titles] == ["Ein's Summer Vacation"]


def test_an_entry_anilist_no_longer_has_is_left_out_and_asked_about_again_the_next_day(
    bebop: sqlite3.Connection,
):
    class Without(AniList):
        def entry(self, anime_id: int, *, fresh: bool = False) -> Anime | None:
            found = super().entry(anime_id, fresh=fresh)
            return None if anime_id == EINS_SUMMER_VACATION else found

    look_up_everything(bebop, Without(internet()))

    assert [entry.name for entry in rest_of_bebop(bebop).titles] == [
        "Cowboy Bebop: Yoseatsume Blues"
    ]
    assert not rest_of_bebop(bebop).looking
    assert franchises.next_to_ask(bebop, NOW + timedelta(hours=23), 6) == []
    assert franchises.next_to_ask(bebop, NOW + timedelta(days=1), 6) == [EINS_SUMMER_VACATION]


def test_an_entry_anilist_wont_answer_waits_a_day_while_the_rest_go_on(
    bebop: sqlite3.Connection,
):
    def refusing(asked: Asked) -> object:
        variables = cast("dict[str, object]", asked.payload["variables"])
        if variables.get("id") == YOSEATSUME_BLUES:
            return reply({"errors": [{"message": "Internal Server Error"}]}, 500)
        return answer(asked)

    web = internet()
    answer = cast("Callable[[Asked], object]", web.answers[f"POST {ANILIST}"])
    web.answers[f"POST {ANILIST}"] = refusing
    anilist = AniList(web, Service("AniList", web, sleep=lambda _: None))  # no waits between tries
    look_up_everything(bebop, anilist)

    assert sorted(set(asked_about(web))) == [
        BEBOP,
        BEBOP_MOVIE,
        YOSEATSUME_BLUES,
        EINS_SUMMER_VACATION,
    ]
    assert [entry.name for entry in rest_of_bebop(bebop).titles] == ["Ein's Summer Vacation"]
    assert not rest_of_bebop(bebop).looking  # nothing waits forever on the one that failed
    assert franchises.next_to_ask(bebop, NOW + timedelta(days=1), 6) == [YOSEATSUME_BLUES]


def test_whats_looked_up_past_the_library_ties_none_of_its_franchises_together(
    paths: DataPaths, bebop: sqlite3.Connection, root: Path
):
    # A crossover AniList ties by story to one of Cowboy Bebop's specials and to One Piece.
    library(bebop, root, ["One Piece/One Piece - 1000.mkv"])
    identify(paths, bebop, internet())
    look_up_everything(bebop, AniList(internet()))
    crossover = 999
    with bebop:
        bebop.execute(
            "INSERT INTO anilist_links VALUES (?, ?, 'SPIN_OFF'), (?, ?, 'PARENT')",
            (YOSEATSUME_BLUES, crossover, crossover, ONE_PIECE),
        )
        bebop.execute(
            "INSERT INTO anilist_entries (id, name, names, format, status, checked_at)"
            " VALUES (?, 'A Crossover Special', '[]', 'SPECIAL', 'FINISHED', ?)",
            (crossover, NOW.isoformat()),
        )

    shelf = [[t.name for t in f.titles] for f in titles.franchises(bebop, NOW.date())]
    assert ["ONE PIECE"] in shelf
    names = [entry.name for entry in rest_of_bebop(bebop).titles]
    assert "A Crossover Special" in names
    assert not [name for name in names if "ONE PIECE" in name.upper()]  # One Piece isn't Bebop's


# Pokémon on AniList: its first series, the fourth that TMDB has as the show's seasons 10 to 13,
# and a film of that one.
POKEMON, DIAMOND_AND_PEARL, DARKRAI = 527, 1565, 2847


@pytest.mark.parametrize(
    ("series", "started", "together"),
    [
        ("Pokémon the Series: Diamond and Pearl", date(2006, 9, 28), True),
        ("Pokémon Mystery Dungeon", date(2007, 9, 9), False),  # no season of the show's
        ("Death Note", date(2006, 9, 28), False),  # another show, begun that day
    ],
)
def test_a_film_of_a_series_tmdb_has_as_a_shows_later_seasons_is_in_its_franchise(
    conn: sqlite3.Connection, root: Path, series: str, started: date, together: bool
):
    library(conn, root, ["Pokemon - S10E01.mkv", "The Rise of Darkrai (2007).mkv"])
    with conn:
        conn.execute(
            """INSERT INTO titles (id, kind, name, tmdb_type, tmdb_id, anilist_id) VALUES
               (1, 'series', 'Pokémon', 'tv', 60572, ?),
               (2, 'movie', 'Pokémon: The Rise of Darkrai', 'movie', 34067, ?)""",
            (POKEMON, DARKRAI),
        )
        conn.execute(
            """INSERT INTO episodes (title_id, season, number, aired)
               VALUES (1, 1, 1, '1997-04-01'), (1, 10, 1, '2006-09-28')"""
        )
        conn.execute("UPDATE files SET title_id = id, matched = 'sure'")
    parent = Related(DIAMOND_AND_PEARL, "PARENT", TitleKind.SERIES, series, started)

    save_links(conn, a_film(DARKRAI, "Pokémon: The Rise of Darkrai", parent))

    shelf = [{t.id for t in f.titles} for f in titles.franchises(conn, NOW.date())]
    assert shelf == ([{1, 2}] if together else [{1}, {2}])


def test_a_special_called_a_movie_before_is_put_right_when_anilist_is_asked_about_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # Found while Kura called every title TMDB keeps as a film a movie, and not asked about
    # since: the migration had no word of AniList's to go by.
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Downloads/Pokemon - Mewtwo Returns (2000).mkv"], minutes=63)
    library(conn, root, ["Movies/Cowboy Bebop - The Movie (2001).mkv"], minutes=115)
    web = special_as_a_film()
    identify(paths, conn, web)
    with conn:
        conn.execute("UPDATE titles SET kind = 'movie'")

    look_up_everything(conn, AniList(web))

    kinds = conn.execute("SELECT name, kind FROM titles ORDER BY name").fetchall()
    assert [tuple(row) for row in kinds] == [
        ("Cowboy Bebop: The Movie", "movie"),
        ("Pokémon: Mewtwo Returns", "special"),
    ]
