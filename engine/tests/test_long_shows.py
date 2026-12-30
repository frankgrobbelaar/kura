"""A long show's library, kept the ways people keep one: Pokémon, whose seasons go by names, whose
films share its name, and whose episodes and specials releases count in ways of their own."""

import json
import sqlite3
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from kura import credentials, review
from kura.anilist import API as ANILIST
from kura.config import DataPaths
from kura.core.names import Kind
from kura.identify import Identifier, Listing, UnplacedError
from kura.tmdb import API as TMDB
from tests.fake_web import Asked, reply
from tests.services import POKEMON, internet, tmdb_show
from tests.shelf import NOW, identify, library
from tests.tmdb_data import movie_search, tv_details


@pytest.fixture
def root(paths: DataPaths, tmp_path: Path) -> Path:
    credentials.save(paths, "tmdb", "a-test-key")
    return tmp_path / "Anime"


type Spot = tuple[int, int] | tuple[int, int, int]  # season and episode, to the last of several


def episodes(conn: sqlite3.Connection) -> dict[str, Spot | None]:
    """Where each video sits in Pokémon, by its path under the library; None for one waiting."""
    rows = conn.execute(
        """SELECT f.path, f.season, f.episode, f.episode_end, t.name FROM files f
           LEFT JOIN titles t ON t.id = f.title_id AND f.matched = 'sure'"""
    ).fetchall()
    found: dict[str, Spot | None] = {}
    for row in rows:
        spot, last = (row["season"], row["episode"]), row["episode_end"]
        name = Path(row["path"]).as_posix().split("/Anime/", 1)[1]
        found[name] = None if row["name"] != "Pokémon" else (*spot, last) if last else spot
    return found


def matched(conn: sqlite3.Connection) -> dict[str, str | None]:
    """The title each video is surely of, by its path under the library; None for one waiting."""
    rows = conn.execute(
        """SELECT f.path, t.name FROM files f
           LEFT JOIN titles t ON t.id = f.title_id AND f.matched = 'sure' ORDER BY f.id"""
    ).fetchall()
    return {Path(row["path"]).as_posix().split("/Anime/", 1)[1]: row["name"] for row in rows}


def test_seasons_kept_by_their_names_land_in_tmdbs_seasons(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/Season 01 - Indigo League/05 - Showdown in Pewter City.mkv": (1, 5),
        "Pokemon/02 - Orange Islands/01 - Pallet Party Panic.mkv": (2, 1),
        "Pokemon/The Johto Journeys/Pokemon - 01.mkv": (3, 1),
        "Pokemon/Pokemon - Johto League Champions/03.mkv": (4, 3),
        "Downloads/Pokemon Master Quest - 07.mkv": (5, 7),
        "Downloads/Pokemon.Master.Quest.S05E08.480p.WEB-DL.x264-GRP.mkv": (5, 8),
        "Pokemon the Series - Johto Journeys/Season 3/01.mkv": (3, 1),
        "Pokemon the Series - Johto Journeys/Season 4/52.mkv": (4, 52),  # season 3 has 41
    }
    library(conn, root, list(where))

    done = identify(paths, conn, internet())

    assert episodes(conn) == where
    assert done.unsure == 0


@pytest.mark.parametrize(
    "folder",
    [
        "Pokemon Season 02 (1999)",
        "Pokemon/Season 2 (1999)",
        "Pokemon/Orange Islands (1999)",
        "Pokemon Orange Islands (1999)",
        "Pokemon.S02.1999.DVDRip.x264-GRP",
    ],
)
def test_a_seasons_own_year_isnt_taken_for_its_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, folder: str
):
    # The show began in 1997: by the season's year, it would be another show of its name.
    library(conn, root, [f"{folder}/Pokemon - 01.mkv", f"{folder}/Pokemon - 02.mkv"])

    done = identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(2, 1), (2, 2)]
    assert done.unsure == 0


@pytest.mark.parametrize(
    "folder",
    [
        "Pokemon/2",
        "Pokemon/02 (1999)",
        "Pokemon 2",
        "Pokemon/Pokemon 02",
        "Pokemon Orange Islands",
        "Pokemon - Orange Islands [480p]",
        "Orange Islands",
        "Pokemon/Orange Islands (Season 2)",
        "Pokemon/Adventures in the Orange Islands",
    ],
)
def test_files_named_for_the_show_are_of_the_season_their_folder_is_called_as(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, folder: str
):
    # Taken for season 1's, a folder of each season's would all look like copies of its first.
    library(conn, root, [f"{folder}/Pokemon - 01.mkv", f"{folder}/Pokemon - 36.mkv"])

    done = identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(2, 1), (2, 36)]
    assert done.unsure == 0


def test_a_seasons_folder_says_nothing_of_the_shows_other_files(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Anime/Orange Islands/Pokemon - 05.mkv": (2, 5),
        "Downloads/Pokemon - 07.mkv": (1, 7),
    }
    library(conn, root, list(where))

    done = identify(paths, conn, internet())

    assert episodes(conn) == where
    assert done.unsure == 0


@pytest.mark.parametrize(
    "folder", ["Pokemon/02", "Pokemon 2", "Pokemon Orange Islands", "Pokemon/Orange Islands"]
)
def test_files_with_no_name_are_of_the_season_their_folder_is_called_as(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, folder: str
):
    library(conn, root, [f"{folder}/01.mkv", f"{folder}/36.mkv"])

    identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(2, 1), (2, 36)]


@pytest.mark.parametrize(
    "folder", ["Pokemon", "Pokemon Complete", "Pokemon/All Episodes", "Pokemon/TV Series", "Kids"]
)
def test_a_folder_of_the_whole_show_counts_through_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, folder: str
):
    library(conn, root, [f"{folder}/Pokemon - 01.mkv", f"{folder}/Pokemon - 83.mkv"])

    identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(1, 1), (2, 1)]


def test_without_tmdb_a_long_shows_parts_wait(
    paths: DataPaths, conn: sqlite3.Connection, tmp_path: Path
):
    # AniList has all of Pokémon as one anime: which of its episodes a part's first is, only
    # TMDB's list says. The show's own numbers still count.
    names = ["Pokemon/Orange Islands/Pokemon - 01.mkv", "Pokemon/Pokemon 02/Pokemon - 01.mkv"]
    library(conn, tmp_path / "Anime", [*names, "Pokemon/Pokemon - 01.mkv"])

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure) == (1, 2)
    assert episodes(conn)["Pokemon/Pokemon - 01.mkv"] == (1, 1)


def test_an_episode_named_for_a_year_isnt_from_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # Taken for its show's, the one episode's year would make another show of all of them.
    where: dict[str, Spot] = {
        "Pokemon/Pokemon - 001.mkv": (1, 1),
        "Pokemon/Pokemon - 002 - Class of 1999.mkv": (1, 2),
        "Pokemon/Pokemon - 003 [480p][001D1999].mkv": (1, 3),
        "Pokemon/Pokemon - 083 (1999).mkv": (2, 1),
        "Pokemon/Season 1/04 - Challenge of the Samurai (1997).mkv": (1, 4),
        "Pokemon/Season 2/A Scare in the Air (1999).mkv": (2, 2),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_the_discs_of_a_season_are_never_copies_of_each_other(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # A ripper names each title for its disc, and each disc's folder may count from 1 again.
    where = {
        "Pokemon/Season 1/Pokemon Disc 1_t00.mkv": None,
        "Pokemon/Season 1/Pokemon Disc 1_t01.mkv": None,
        "Pokemon/Season 1/Pokemon Disc 2_t00.mkv": None,
        "Pokemon/Season 2 (Disc 1)/01.mkv": None,
        "Pokemon/Season 2 (Disc 2)/01.mkv": None,
        "Pokemon/Season 2 (Disc 3)/01 - A Scare in the Air.mkv": (2, 2),  # its title tells
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where
    assert {file.guesses[0]["title"] for file in review.waiting(conn)} == {"Pokémon"}


@pytest.mark.parametrize("called", ["Pokémon Journeys", "Season 23"])
def test_a_series_of_its_own_in_a_long_show_counts_from_its_first_episode(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, called: str
):
    # AniList has Pokémon Journeys as an anime of its own, of 136 episodes; TMDB as three seasons
    # of the one show (here the seasons after its fifth), known by their name or by its first day.
    web = internet()
    web.answers[f"GET {TMDB}/tv/{POKEMON}"] = tmdb_show(
        tv_details(
            POKEMON,
            "Pokémon",
            (82, 36, 41, 52, 65, 48, 42, 46),
            first_aired=date(1997, 4, 1),
            aired={(6, 1): date(2019, 11, 17)},
            season_names={
                6: called,
                7: "Pokémon Master Journeys",
                8: "Pokémon Ultimate Journeys",
            },
        )
    )
    where = {
        "Pokemon Journeys/Pokemon Journeys - 001.mkv": (6, 1),
        "Pokemon Journeys/Pokemon Journeys - 049.mkv": (7, 1),
        "Pokemon Journeys/Pokemon Journeys - 136.mkv": (8, 46),
    }
    library(conn, root, list(where))

    done = identify(paths, conn, web)

    assert episodes(conn) == where
    assert done.unsure == 0


def test_a_video_sits_in_a_show_only_as_the_anime_its_matched_to(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # Picked as Pokémon Journeys, which TMDB keeps in the same show, the video is listed where
    # that choice would put it by its name, not where it sits as Pokémon.
    web = internet()
    web.answers[f"GET {TMDB}/tv/{POKEMON}"] = tmdb_show(
        tv_details(
            POKEMON,
            "Pokémon",
            (82, 36, 41, 52, 65, 48, 42, 46),
            first_aired=date(1997, 4, 1),
            aired={(6, 1): date(2019, 11, 17)},
            season_names={6: "Pokémon Journeys"},
        )
    )
    library(conn, root, ["Pokemon/Pokemon - 002.mkv"])
    identify(paths, conn, web)
    [video] = (row[0] for row in conn.execute("SELECT id FROM files"))
    owner = Identifier(paths, web, now=lambda: NOW)

    def listed(found: Listing) -> tuple[bool, Spot | None]:
        return found.sits, found.at and (found.at.season, found.at.episode)

    assert listed(owner.look(conn, video, 527, Kind.EPISODE)) == (True, (1, 2))
    assert listed(owner.look(conn, video, 112153, Kind.EPISODE)) == (False, (6, 2))


def test_parts_no_season_is_called_as_wait_when_they_all_count_from_one(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # "Johto" is of two of its seasons' names: nothing says which episode its first is. Taken for
    # season 1's, it would look like a copy of the other folder's.
    library(
        conn,
        root,
        [f"Pokemon/{part}/Pokemon - 0{n}.mkv" for part in ("Kanto", "Johto") for n in (1, 2)],
    )

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure) == (0, 4)


@pytest.mark.parametrize(
    "name",
    [
        "Pokemon/Johto/Pokemon - 05.mkv",  # season 3's or 4's fifth, and no fifth of the show's
        "Pokemon/Kanto/05.mkv",  # called as none of its seasons is
        "Downloads/Pokemon Kanto - 05.mkv",
    ],
)
def test_a_lone_file_of_a_part_waits_with_its_show_as_the_guess(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str
):
    library(conn, root, [name])

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure) == (0, 1)
    [file] = review.waiting(conn)
    assert file.guesses[0]["title"] == "Pokémon"


def test_in_a_part_nothing_is_called_as_the_own_titles_tell(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/Kanto/05 - Showdown in Pewter City.mkv": (1, 5),
        "Pokemon/Kanto/84 - A Scare in the Air.mkv": (2, 2),
        "Pokemon/Kanto/06.mkv": (1, 6),  # its folder's titles say it counts through the show
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_parts_nothing_is_called_as_go_by_numbers_that_run_on_from_one_to_the_next(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/Kanto/081.mkv": (1, 81),
        "Pokemon/Kanto/082.mkv": (1, 82),
        "Pokemon/Orange Islands/083.mkv": (2, 1),
        "Pokemon/Orange Islands/118.mkv": (2, 36),
        "Pokemon/Johto/119.mkv": (3, 1),
        "Pokemon/Johto/276.mkv": (5, 65),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


@pytest.mark.parametrize("folder", ["Pokemon Johto Journeys", "Pokemon/The Johto Journeys"])
@pytest.mark.parametrize("name", ["", "Pokemon - ", "Pokemon Johto Journeys - "])
def test_a_series_that_is_several_seasons_of_a_show_counts_on_through_them(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, folder: str, name: str
):
    # From the season it's named for on: that has 41 episodes, the next 52 and the last 65.
    where = {
        f"{folder}/{name}001.mkv": (3, 1),
        f"{folder}/{name}041.mkv": (3, 41),
        f"{folder}/{name}042.mkv": (4, 1),
    }
    library(conn, root, [*where, f"{folder}/{name}094.mkv"])

    done = identify(paths, conn, internet())

    assert episodes(conn) == where | {f"{folder}/{name}094.mkv": (5, 1)}
    assert done.unsure == 0

    library(conn, root, [f"{folder}/{name}158.mkv"])  # one added later goes as they did
    identify(paths, conn, internet())

    assert episodes(conn)[f"{folder}/{name}158.mkv"] == (5, 65)


def test_a_part_with_a_few_more_than_its_season_has_waits(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # TMDB lists 41: which of a release's 43 those are, their numbers don't say.
    library(conn, root, [f"Pokemon/The Johto Journeys/{n:03}.mkv" for n in (1, 41, 43)])

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure) == (0, 3)


@pytest.mark.parametrize(
    ("names", "where"),
    [
        (
            [
                "S01E17 - Island of the Giant Pokemon",
                "S01E18 - Beauty and the Beach",
                "S01E19 - Tentacool & Tentacruel",
                "S01E23",
            ],
            [(1, 17), (1, 18), (1, 19), (1, 23)],
        ),
        (  # counted from 1 by the release
            [
                "01 - Island of the Giant Pokemon",
                "02 - Beauty and the Beach",
                "03 - Tentacool & Tentacruel",
                "04",
            ],
            [(1, 17), (1, 18), (1, 19), (1, 20)],
        ),
        (["S01E18 - Beauty and the Beach"], [(1, 18)]),
        (["S02E05 - Beauty and the Beach"], [None]),  # one title may be another show's too
        (["S01E17", "S01E18"], [None, None]),
    ],
)
def test_a_show_is_known_by_its_episodes_own_titles(
    paths: DataPaths,
    conn: sqlite3.Connection,
    root: Path,
    names: list[str],
    where: list[Spot | None],
):
    # Neither AniList nor TMDB knows it by this name.
    library(conn, root, [f"Pokemon Kanto/Pokemon Kanto - {name}.mkv" for name in names])

    identify(paths, conn, internet())

    assert list(episodes(conn).values()) == where


@pytest.mark.parametrize("last", [36, 40])
def test_a_folder_with_one_word_of_a_seasons_name_may_hold_more_than_that_season(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, last: int
):
    library(conn, root, ["Pokemon/Orange/01.mkv", f"Pokemon/Orange/{last}.mkv"])

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure) == (0, 2)


def test_a_folder_called_as_a_season_with_more_than_that_has_isnt_only_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = ["Pokemon/Orange Islands/01.mkv", "Pokemon/Orange Islands/40.mkv"]  # it has 36
    library(conn, root, names)

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure) == (0, 2)


def test_copies_in_a_releases_own_folders_stay_copies(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/Old rips/Pokemon - 01.avi": (1, 1),
        "Pokemon/New encodes/Pokemon - 01.mkv": (1, 1),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_episodes_a_release_counts_otherwise_go_by_their_own_titles(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # The release leaves out "Beauty and the Beach", TMDB's eighteenth. "S01E20" has no title,
    # and goes as the ones around it.
    season = "Pokemon/Season 01/Pokemon"
    where = {
        f"{season} - S01E17 - Island of the Giant Pokemon.mkv": (1, 17),
        f"{season} - S01E18 - Tentacool and Tentacruel.mkv": (1, 19),
        f"{season} - S01E19 - The Ghost of Maidens Peak.mkv": (1, 20),
        f"{season} - S01E20.mkv": (1, 21),
        f"{season} - S01E21 - Abra and the Psychic Showdown.mkv": (1, 22),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_an_episode_added_later_goes_as_its_folder_does(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    season = "Pokemon/Season 01/Pokemon"
    library(
        conn,
        root,
        [
            f"{season} - S01E19 - The Ghost of Maidens Peak.mkv",
            f"{season} - S01E21 - Abra and the Psychic Showdown.mkv",
        ],
    )
    identify(paths, conn, internet())

    library(conn, root, [f"{season} - S01E20.mkv"])
    identify(paths, conn, internet())

    assert episodes(conn)[f"{season} - S01E20.mkv"] == (1, 21)


def test_episodes_named_by_their_own_titles_alone_are_found(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/Season 01/Challenge of the Samurai.mkv": (1, 4),
        "Pokemon/Pokemon - Ash Catches a Pokemon.mkv": (1, 3),
        "Pokemon/A Scare in the Air.mkv": (2, 2),
    }
    library(conn, root, list(where))

    done = identify(paths, conn, internet())

    assert episodes(conn) == where
    assert done.unsure == 0


def test_a_folder_numbering_season_and_episode_in_one_is_read_so(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/Season 1/101 - I Choose You.avi": (1, 1),
        "Pokemon/Season 1/107.avi": (1, 7),
        "Pokemon/Season 3/Pokemon 312.avi": (3, 12),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_every_film_in_the_shows_folder_is_told_from_the_others(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    films = {
        "Pokemon/Movies/01 - Pokemon - The First Movie (1998).mkv": 75,
        "Pokemon/Movies/Pokemon - The Movie 2000.mkv": 81,
        "Pokemon/Movies/Pokemon Movie 03 - Spell of the Unown.mkv": 74,
        "Pokemon/Movies/Mewtwo Strikes Back Evolution (2019).mkv": 98,
    }
    for name, minutes in films.items():
        library(conn, root, [name], minutes=minutes)
    web = internet()

    done = identify(paths, conn, web)

    rows = conn.execute(
        """SELECT f.path, t.name, t.kind FROM files f JOIN titles t ON t.id = f.title_id
           ORDER BY f.id"""
    ).fetchall()
    assert [(Path(row["path"]).name, row["name"]) for row in rows] == [
        (
            "01 - Pokemon - The First Movie (1998).mkv",
            "Pokémon: The First Movie - Mewtwo Strikes Back",
        ),
        ("Pokemon - The Movie 2000.mkv", "Pokémon: The Movie 2000"),
        ("Pokemon Movie 03 - Spell of the Unown.mkv", "Pokémon 3: The Movie"),
        ("Mewtwo Strikes Back Evolution (2019).mkv", "Pokémon: Mewtwo Strikes Back - Evolution"),
    ]
    assert {row["kind"] for row in rows} == {"movie"}
    assert done.unsure == 0


def test_a_film_isnt_taken_for_its_series_film_of_the_year_before(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # AniList's films for "Pokemon" hold "I Choose You!" of 2017 and not "The Power of Us" of
    # 2018, named much alike and as long: that one is found by its own name.
    chosen = "Movies/Pokémon the Movie - I Choose You! (2017).mkv"
    power = "Movies/Pokemon the Movie - The Power of Us (2018).mkv"
    library(conn, root, [chosen, power], minutes=97)

    done = identify(paths, conn, internet())

    assert matched(conn) == {
        chosen: "Pokémon the Movie: I Choose You!",
        power: "Pokémon the Movie: The Power of Us",
    }
    assert done.unsure == 0


def test_a_film_taken_for_the_one_of_the_year_before_once_goes_to_its_own_title(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    chosen = "Movies/Pokémon the Movie - I Choose You! (2017).mkv"
    power = "Movies/Pokemon the Movie - The Power of Us (2018).mkv"
    library(conn, root, [chosen, power], minutes=97)
    identify(paths, conn, internet())
    with conn:  # as an earlier Kura had it, which a new version has looked up again
        conn.execute(
            """UPDATE files SET identified_at = NULL, title_id =
                      (SELECT id FROM titles WHERE name = 'Pokémon the Movie: I Choose You!')
               WHERE path LIKE '%The Power of Us (2018).mkv'"""
        )
        conn.execute("DELETE FROM titles WHERE name = 'Pokémon the Movie: The Power of Us'")

    identify(paths, conn, internet())

    assert matched(conn) == {
        chosen: "Pokémon the Movie: I Choose You!",
        power: "Pokémon the Movie: The Power of Us",
    }


def test_a_film_only_tmdb_finds_by_its_name_isnt_its_series_film_of_the_year_before(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # AniList finds nothing by the German name of "The Power of Us". TMDB does, and it's no
    # other film AniList lists for the series: AniList is asked for it by TMDB's name.
    power = "Pokemon/Movies/Die Macht in uns (2018).mkv"
    library(conn, root, [power], minutes=97)
    web = internet()
    search = cast("Callable[[Asked], object]", web.answers[f"GET {TMDB}/search/movie"])
    german = movie_search((494407, "Pokémon the Movie: The Power of Us", date(2018, 7, 13)))
    web.answers[f"GET {TMDB}/search/movie"] = lambda asked: (
        german if asked.query["query"].casefold() == "die macht in uns" else search(asked)
    )
    web.answers[f"GET {TMDB}/movie/494407/alternative_titles"] = {
        "id": 494407,
        "titles": [{"iso_3166_1": "DE", "title": "Pokémon – Der Film: Die Macht in uns"}],
    }

    done = identify(paths, conn, web)

    assert matched(conn) == {power: "Pokémon the Movie: The Power of Us"}
    assert done.unsure == 0


def test_films_kept_with_a_shows_specials_are_found(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    films = {
        "Pokemon - The First Movie (1998)": (75, "Pokémon: The First Movie - Mewtwo Strikes Back"),
        "The Movie 2000": (81, "Pokémon: The Movie 2000"),
        "Pokemon 3 - The Movie (2000)": (74, "Pokémon 3: The Movie"),  # and not its third special
        "Mewtwo Strikes Back Evolution (2019)": (98, "Pokémon: Mewtwo Strikes Back - Evolution"),
        "Mewtwo Returns": (63, "Pokémon"),  # a special as long as a film
        "A Film of No Name (2001)": (75, None),
    }
    for name, (minutes, _) in films.items():
        library(conn, root, [f"Pokemon/Specials/{name}.mkv"], minutes=minutes)

    identify(paths, conn, internet())

    assert list(matched(conn).values()) == [title for _, title in films.values()]


@pytest.mark.parametrize(
    "name", ["Pokemon 2", "Pokemon - 02", "02", "2. A Film Of No Name", "Pokemon Movie 02"]
)
def test_a_numbered_film_in_a_librarys_folder_of_films_is_no_episode(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str
):
    library(conn, root, [f"Movies/Pokemon/{name}.mkv"], minutes=81)
    library(conn, root, ["Movies/Pokemon/Pokemon 5.mkv"], minutes=71)

    identify(paths, conn, internet())

    assert set(episodes(conn).values()) == {None}
    assert not any(file.alike for file in review.waiting(conn))  # each is a film of its own


def test_a_film_whose_name_ends_with_a_year_isnt_that_years_film(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Movies/Pokemon 2000.mkv"], minutes=81)  # it's of 1999; the third of 2000

    identify(paths, conn, internet())

    assert list(matched(conn).values()) == ["Pokémon: The Movie 2000"]


def test_a_video_beside_its_film_may_be_anything(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    folder = "Movies/Pokemon 3 - The Movie (2000)"
    film, other = f"{folder}/Pokemon 3 - The Movie (2000).mkv", f"{folder}/In Three Acts.mkv"
    library(conn, root, [film, other], minutes=74)

    identify(paths, conn, internet())

    assert matched(conn) == {film: "Pokémon 3: The Movie", other: None}
    [file] = review.waiting(conn)
    assert file.guesses[0]["title"] == "Pokémon 3: The Movie"


def test_a_film_ripped_from_a_disc_goes_by_its_folder_and_its_length(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    folder = "Movies/Pokemon 3 - The Movie (2000)"
    for name, minutes in {"title_t00": 74, "title_t01": 12, "Pokemon 3 - The Movie_t02": 5}.items():
        library(conn, root, [f"{folder}/{name}.mkv"], minutes=minutes)

    identify(paths, conn, internet())

    # A disc's trailers and extras are no copies of its film.
    assert matched(conn) == {
        f"{folder}/title_t00.mkv": "Pokémon 3: The Movie",
        f"{folder}/title_t01.mkv": None,
        f"{folder}/Pokemon 3 - The Movie_t02.mkv": None,
    }


def test_a_film_in_files_named_for_its_parts_is_one_film(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # No film is called "Mewtwo Strikes Back - Part 1", so its parts are looked up as one.
    names = [f"Downloads/Pokemon - Mewtwo Strikes Back - Part {part}.avi" for part in (1, 2)]
    library(conn, root, names, minutes=38)
    refusing = internet()
    answer = cast("Callable[[Asked], object]", refusing.answers[f"POST {ANILIST}"])
    refusing.answers[f"POST {ANILIST}"] = lambda asked: (
        reply({}, status=400)
        if '"Pokemon - Mewtwo Strikes Back"' in json.dumps(asked.payload)
        else answer(asked)
    )

    done = identify(paths, conn, refusing)

    assert "AniList couldn't be asked" in str(done.note)
    assert matched(conn) == dict.fromkeys(names)

    done = identify(paths, conn, internet())  # the next scan asks again

    title = "Pokémon: The First Movie - Mewtwo Strikes Back"
    assert matched(conn) == dict.fromkeys(names, title)
    assert (done.unsure, done.note) == (0, None)


def test_a_film_in_files_only_numbered_is_the_one_its_folder_is_named_for(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = [f"Movies/Pokemon 3 - The Movie (2000)/Part {part}.avi" for part in (1, 2)]
    library(conn, root, names, minutes=37)

    done = identify(paths, conn, internet())

    assert matched(conn) == dict.fromkeys(names, "Pokémon 3: The Movie")
    assert done.unsure == 0


def test_specials_are_found_by_their_own_names(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where: dict[str, Spot] = {
        "Pokemon/Specials/Mewtwo Returns.mkv": (0, 1),
        "Pokemon/Specials/Pokemon - The Mastermind of Mirage Pokemon.mkv": (0, 5),
        "Pokemon/Specials/Mega Evolution Special 1.mkv": (0, 6),
        "Pokemon Specials/Pokemon - Mega Evolution Special II.mkv": (0, 7),
    }
    library(conn, root, list(where))

    done = identify(paths, conn, internet())

    assert episodes(conn) == where
    assert done.unsure == 0


def test_specials_a_release_counts_otherwise_go_by_their_own_names(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # The release's third special has no name to go by: TMDB's third is another, and it waits.
    where = {
        "Pokemon/Specials/01 - The Mastermind of Mirage Pokemon.mkv": (0, 5),
        "Pokemon/Specials/02 - Mewtwo Returns.mkv": (0, 1),
        "Pokemon/Specials/03.mkv": None,
        "Pokemon/Pokemon OVA 04 - Mega Evolution Special II.mkv": (0, 7),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


@pytest.mark.parametrize(
    "names",
    [
        ("Mewtwo Returns - Part 1", "Mewtwo Returns - Part 2"),
        ("Pokemon - Mewtwo Returns (1 of 2)", "Pokemon - Mewtwo Returns (2 of 2)"),
        ("Pokemon - S00E01 - Mewtwo Returns CD1", "Pokemon - S00E01 - Mewtwo Returns CD2"),
        ("Pokemon - S00E01a - Mewtwo Returns", "Pokemon - S00E01b - Mewtwo Returns"),
    ],
)
def test_a_special_in_several_files_is_one_special(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, names: tuple[str, ...]
):
    library(conn, root, [f"Pokemon/Specials/{name}.avi" for name in names], minutes=38)

    done = identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(0, 1), (0, 1)]
    assert done.unsure == 0


def test_several_specials_in_one_file_are_all_of_them(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # TMDB has The Legend of Thunder in three parts.
    where: dict[str, Spot] = {
        "Pokemon/Specials/The Legend of Thunder.mkv": (0, 2, 4),
        "Pokemon/Season 00/Pokemon - S00E06-E07.mkv": (0, 6, 7),
    }
    library(conn, root, list(where), minutes=69)

    done = identify(paths, conn, internet())

    assert episodes(conn) == where
    assert done.unsure == 0


@pytest.mark.parametrize("folder", ["Pokemon/Specials", "Downloads"])
def test_the_parts_of_a_story_are_its_specials(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, folder: str
):
    where: dict[str, Spot] = {
        f"{folder}/Pokemon - The Legend of Thunder! - Part {part}.mkv": (0, part + 1)
        for part in (1, 2, 3)
    }
    library(conn, root, list(where))

    done = identify(paths, conn, internet())

    assert episodes(conn) == where
    assert done.unsure == 0


def test_a_video_no_film_is_called_as_can_be_a_shows_special(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Downloads/Pokemon - The Legend of Thunder.mkv": (0, 2, 4),
        "Downloads/Pokemon.Mega.Evolution.Special.II.2014.480p.WEB-DL.x264-GRP.mkv": (0, 7),
        "Pokemon/Movies/The Mastermind of Mirage Pokemon.mkv": (0, 5),
        # A year it didn't air in, and an episode: neither is as long as this.
        "Downloads/Pokemon - Mega Evolution Special I (1999).mkv": None,
        "Downloads/Pokemon - Challenge of the Samurai.mkv": None,
    }
    library(conn, root, list(where), minutes=69)

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_a_special_anilist_lists_apart_is_its_shows_when_that_has_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # AniList has each as an anime of its own, Hoopa's a part of Pokémon the Series: XY, whose
    # episodes are the one show's on TMDB.
    library(conn, root, ["Pokemon/Season 01/Pokemon - S01E01.mkv"])
    library(conn, root, ["Downloads/Pokemon - Hoopa - The Mischief Pokemon.mkv"], minutes=14)
    library(conn, root, ["Downloads/Pokemon - Mewtwo Returns (2000).mkv"], minutes=75)

    done = identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(1, 1), (0, 8), (0, 1)]
    assert done.unsure == 0


def _waiting(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, names: list[str], minutes: float = 24
) -> tuple[Identifier, list[review.Waiting]]:
    """These files, waiting for the owner under a name nothing is called ("PKMN"), and the owner
    to choose for them."""
    library(conn, root, names, minutes)
    assert identify(paths, conn, internet()).sure == 0
    return Identifier(paths, internet(), now=lambda: NOW), review.waiting(conn)


def test_one_choice_for_a_folder_of_specials_places_each_by_its_own_name(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = ("Mewtwo Returns", "Party in the Studio", "The Mastermind of Mirage Pokemon")
    specials = [f"PKMN/Specials/PKMN - {name}.mkv" for name in names]
    owner, [first, *others] = _waiting(paths, conn, root, specials)

    assert first.alike == tuple(other.id for other in others)
    assert owner.choose(conn, first.id, 527, Kind.SPECIAL, also=first.alike) == 2
    assert list(episodes(conn).values()) == [(0, 1), None, (0, 5)]  # its list has no party


def test_a_one_off_chosen_for_a_special_leaves_the_others_waiting(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    specials = [f"PKMN/Specials/PKMN - {name}.mkv" for name in ("Mewtu kehrt zurück", "Party")]
    owner, [first, party] = _waiting(paths, conn, root, specials)

    assert owner.choose(conn, first.id, 1709, Kind.SPECIAL, also=first.alike) == 1
    assert [each.id for each in review.waiting(conn)] == [party.id]


def test_a_film_chosen_for_one_file_is_no_other_files(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # Numbered by the release, its films look like episodes of one show.
    films = [f"Downloads/PKMN 0{number}.avi" for number in (1, 2)]
    owner, [first, second] = _waiting(paths, conn, root, films, minutes=75)

    assert first.alike == (second.id,)
    assert owner.choose(conn, first.id, 528, Kind.MOVIE, also=first.alike) == 1
    assert [each.id for each in review.waiting(conn)] == [second.id]


def test_one_choice_for_a_film_in_two_files_is_for_both(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    parts = [f"Downloads/PKMN der Film CD{number}.avi" for number in (1, 2)]
    owner, [first, second] = _waiting(paths, conn, root, parts, minutes=38)

    assert first.alike == (second.id,)
    assert owner.choose(conn, first.id, 528, Kind.MOVIE, also=first.alike) == 2
    assert review.waiting(conn) == []


def test_the_owners_number_for_a_special_in_two_files_is_for_both(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    parts = [f"Downloads/PKMN Special CD{number}.avi" for number in (1, 2)]
    owner, [first, second] = _waiting(paths, conn, root, parts)

    assert first.alike == (second.id,)
    assert owner.choose(conn, first.id, 527, Kind.SPECIAL, also=first.alike, episode=5) == 2
    assert list(episodes(conn).values()) == [(0, 5), (0, 5)]


def test_the_owners_choice_never_makes_copies_of_files_that_say_otherwise(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # One title at two numbers: one of them is named wrongly.
    names = [f"Downloads/PKMN - 0{n} - Showdown in Pewter City.mkv" for n in (5, 6)]
    owner, [first, second] = _waiting(paths, conn, root, names)

    assert owner.choose(conn, first.id, 527, Kind.EPISODE, also=first.alike) == 1
    assert list(episodes(conn).values()) == [(1, 5), None]
    assert [each.id for each in review.waiting(conn)] == [second.id]


def test_the_owners_match_goes_by_the_seasons_own_name_too(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    folders = ("Johto", "Orange Islands")  # one is of two of its seasons' names
    names = [f"PKMN/{folder}/PKMN - 05.mkv" for folder in folders]
    owner, [johto, orange] = _waiting(paths, conn, root, names)

    owner.choose(conn, orange.id, 527, Kind.EPISODE)
    with pytest.raises(UnplacedError) as which:
        owner.choose(conn, johto.id, 527, Kind.EPISODE)

    assert str(which.value) == "Which season is it? Pokémon has seasons 1 to 5."
    assert list(episodes(conn).values()) == [None, (2, 5)]

    owner.choose(conn, johto.id, 527, Kind.EPISODE, season=3)

    assert list(episodes(conn).values()) == [(3, 5), (2, 5)]


def test_the_owners_season_is_where_a_folders_count_starts(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = [f"PKMN/Johto/{number:03}.mkv" for number in (1, 41, 42, 119, 158)]
    owner, [first, *others] = _waiting(paths, conn, root, names)
    assert first.alike == tuple(other.id for other in others)

    assert owner.choose(conn, first.id, 527, Kind.EPISODE, also=first.alike, season=3) == 5

    assert list(episodes(conn).values()) == [(3, 1), (3, 41), (4, 1), (5, 26), (5, 65)]


def test_the_owners_number_is_in_the_season_its_folder_is_called_as(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = [f"PKMN/{folder}/PKMN - 99.mkv" for folder in ("Johto", "Orange Islands")]
    owner, [johto, orange] = _waiting(paths, conn, root, names)

    owner.choose(conn, orange.id, 527, Kind.EPISODE, episode=5)
    with pytest.raises(UnplacedError) as which:
        owner.choose(conn, johto.id, 527, Kind.EPISODE, episode=5)

    assert str(which.value) == "Which season is it? Pokémon has seasons 1 to 5."
    assert list(episodes(conn).values()) == [None, (2, 5)]


def test_searching_for_a_waiting_file_reads_what_the_owner_types(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    owner, [file] = _waiting(paths, conn, root, ["Downloads/PKMN 03.avi"], minutes=74)

    def first(text: str, kind: Kind | None = None) -> tuple[str, str]:
        [best, *_] = owner.search(conn, file.id, text, kind)
        return best.anime.title, best.anime.kind.value if best.anime.kind else ""

    assert first("Pokemon") == ("Pokémon", "series")
    assert first("Pokemon 3", Kind.MOVIE) == ("Pokémon 3: The Movie", "movie")
    assert first("pokemon 2000", Kind.MOVIE) == ("Pokémon the Movie 2000", "movie")
    # A season's own name finds its show.
    assert first("Pokemon Orange Islands") == ("Pokémon", "series")


def test_the_owners_match_goes_by_the_own_title_too(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Kids/tape 4 - S01E18 - Tentacool & Tentacruel.avi"])
    file_id = conn.execute("SELECT id FROM files").fetchone()["id"]
    owner = Identifier(paths, internet(), now=lambda: NOW)

    owner.choose(conn, file_id, 527, Kind.EPISODE)

    assert list(episodes(conn).values()) == [(1, 19)]

    owner.choose(conn, file_id, 527, Kind.EPISODE, season=1, episode=18)

    assert list(episodes(conn).values()) == [(1, 18)]  # their word counts over the title


@pytest.mark.parametrize(
    "name",
    [
        "Showdown in Pewter City - S01E05",
        "Showdown in Pewter City 05",
        "Showdown in Pewter City - Pokemon S01E05",
        "Pokemon - 05 - Showdown in Pewter City",
    ],
)
def test_an_episode_called_by_its_title_is_its_folders_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str
):
    library(conn, root, [f"Pokemon/Season 1/{name}.avi"])

    done = identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(1, 5)]
    assert done.unsure == 0


@pytest.mark.parametrize("name", ["CB - S01E05", "cb.s01e05.480p.dvdrip.xvid-grp"])
def test_an_episode_of_a_show_in_short_is_its_folders_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str
):
    library(conn, root, [f"Cowboy Bebop/Season 1/{name}.avi"])

    identify(paths, conn, internet())

    assert list(matched(conn).values()) == ["Cowboy Bebop"]


def test_a_season_of_files_called_by_their_titles_lands_by_them(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # The release leaves out TMDB's eighteenth, as many did, and has most in another language.
    folder = "Pokemon/Season 1"
    where: dict[str, Spot | None] = {
        f"{folder}/Die Insel - S01E17.avi": None,  # the one left out may be before it
        f"{folder}/Tentacool & Tentacruel - S01E18.avi": (1, 19),
        f"{folder}/Das Gespenst - S01E19.avi": (1, 20),
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_what_a_seasons_folder_holds_is_offered_as_its_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Pokemon/Season 1/Elsewhere - S01E05.avi"])

    done = identify(paths, conn, internet())

    assert done.sure == 0  # its folder may be wrong, and nothing else says what it is
    [file] = review.waiting(conn)
    assert file.guesses[0]["title"] == "Pokémon"


@pytest.mark.parametrize(
    ("name", "minutes", "special"),
    [("Mewtwo Returns", 75, 1), ("Pokemon - Hoopa - The Mischief Pokemon", 8, 8)],
)
def test_a_special_beside_its_shows_files_is_found_however_long_it_is(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str, minutes: float, special: int
):
    library(conn, root, [f"Pokemon/{name}.avi"], minutes=minutes)

    identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(0, special)]


def test_files_windows_numbered_are_its_seasons_in_that_order(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = [f"Pokemon/Season {s}/Pokemon ({n}).avi" for s in (1, 2) for n in (1, 2, 30)]
    library(conn, root, names)

    identify(paths, conn, internet())

    assert list(episodes(conn).values()) == [(1, 1), (1, 2), (1, 30), (2, 1), (2, 2), (2, 30)]


def test_a_folder_for_each_disc_of_a_season_says_no_episodes_number(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where: dict[str, Spot | None] = {
        "Pokemon/Season 1/Disc 1/Pokemon S01E01.avi": (1, 1),
        "Pokemon/Season 1/Disc 2/Pokemon S01E05.avi": (1, 5),
        "Pokemon/Season 1/Disc 3/Beauty and the Beach.avi": (1, 18),
        "Pokemon/Season 2/Disc 1/01.avi": None,  # each disc's may count from 1 again
        "Pokemon/Season 2/Disc 2/01.avi": None,
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert episodes(conn) == where


def test_folders_of_one_name_in_two_shows_are_each_its_shows(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    where = {
        "Pokemon/First Season/05 - Showdown in Pewter City.avi": "Pokémon",
        "Pokemon/Staffel 2/01 - Pallet Party Panic.avi": "Pokémon",
        "Cowboy Bebop/First Season/01.avi": "Cowboy Bebop",
        "Cowboy Bebop/Staffel 1/02.avi": "Cowboy Bebop",
    }
    library(conn, root, list(where))

    identify(paths, conn, internet())

    assert matched(conn) == where
