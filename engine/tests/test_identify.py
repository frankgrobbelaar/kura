"""Identifying the library, the scan's third stage, with AniList and TMDB stood in for."""

import json
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import cast

import pytest

from kura import credentials
from kura.anilist import API as ANILIST
from kura.config import DataPaths
from kura.core import catalog
from kura.core.catalog import TitleKind, anime_list
from kura.core.names import Kind
from kura.identify import (
    Identifier,
    UnplacedError,
    identify_again,
    save_anilist_title,
    save_show,
)
from kura.library import find_files, folders, read_file, unread
from kura.titles import franchises, title
from kura.tmdb import API as TMDB
from kura.web import Reply, WebError
from tests.fake_ffprobe import REPORT
from tests.fake_web import Asked, FakeWeb, reply
from tests.services import (
    DBZ_DETAILS,
    MEWTWO_RETURNS,
    SAVED,
    internet,
    special_as_a_film,
    tmdb_show,
)
from tests.shelf import NOW, identify, library
from tests.tmdb_data import tv_details

COWBOY_BEBOP = json.loads((SAVED / "cowboy-bebop.json").read_text(encoding="utf-8"))
YOSEATSUME = next(m for m in COWBOY_BEBOP["data"]["Page"]["media"] if m["id"] == 4037)
# The owner's own My Hero Academia: a pack that numbers the show 1 to 159 through its seasons.
PACK = "[Anime Time] Boku No Hero Academia (My Hero Academia) (S01-S07+Movies+OVAs) [BD]"
HEROES = "[Anime Time] My Hero Academia"


def placed(conn: sqlite3.Connection) -> dict[str, tuple[object, ...]]:
    rows = conn.execute(
        """SELECT f.path, f.matched, t.name, t.kind, f.season, f.episode
           FROM files f LEFT JOIN titles t ON t.id = f.title_id"""
    )
    return {Path(row["path"]).name: tuple(row)[1:] for row in rows}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "Anime"


def test_with_a_tmdb_key_every_episode_lands_in_tmdbs_seasons(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(
        conn,
        root,
        [
            "Dragon Ball Z (1989)/Dragon Ball Z - 001.mkv",
            "Dragon Ball Z (1989)/Dragon Ball Z - 150.mkv",
            "Downloads/[Group] DBZ - 291 [480p].mkv",
        ],
    )

    done = identify(paths, conn, internet())

    assert placed(conn) == {
        "Dragon Ball Z - 001.mkv": ("sure", "Dragon Ball Z", "series", 1, 1),
        "Dragon Ball Z - 150.mkv": ("sure", "Dragon Ball Z", "series", 5, 11),
        "[Group] DBZ - 291 [480p].mkv": ("sure", "Dragon Ball Z", "series", 9, 38),
    }
    title = conn.execute("SELECT * FROM titles").fetchone()
    assert (title["tmdb_type"], title["tmdb_id"], title["anilist_id"]) == ("tv", 12971, 813)
    assert (title["year"], title["released"]) == (1989, "1989-04-26")
    assert (title["poster"], title["backdrop"]) == ("/poster-12971.jpg", "/backdrop-12971.jpg")
    assert conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 291
    still = "SELECT still FROM episodes WHERE season = 5 AND number = 11"
    assert conn.execute(still).fetchone()[0] == "/still-12971-5-11.jpg"
    assert done.sure == 3


def test_a_pack_numbered_straight_through_its_season_folders_lands_in_tmdbs_seasons(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # AniList keeps each season apart; the pack's folders hold them, numbered straight through,
    # with its films and OVAs by name.
    credentials.save(paths, "tmdb", "a-test-key")
    library(
        conn,
        root,
        [
            f"{PACK}/{HEROES} Season 01/{HEROES} - 01.mkv",
            f"{PACK}/{HEROES} Season 02/{HEROES} - 14.mkv",
            f"{PACK}/{HEROES} Season 02/{HEROES} - 15.mkv",
            f"{PACK}/{HEROES} Season 07/{HEROES} - 159.mkv",
            f"{PACK}/OVA/{HEROES} OVA - Make It! Do-or-Die Survival Training, Part 2.mkv",
        ],
    )
    library(conn, root, [f"{PACK}/{HEROES} Movies/{HEROES} Movie 01 - Two Heroes.mkv"], minutes=96)

    done = identify(paths, conn, internet())

    show = "My Hero Academia"
    assert placed(conn) == {
        f"{HEROES} - 01.mkv": ("sure", show, "series", 1, 1),
        f"{HEROES} - 14.mkv": ("sure", show, "series", 2, 1),
        f"{HEROES} - 15.mkv": ("sure", show, "series", 2, 2),
        f"{HEROES} - 159.mkv": ("sure", show, "series", 7, 21),
        f"{HEROES} Movie 01 - Two Heroes.mkv": ("sure", f"{show}: Two Heroes", "movie", None, None),
        f"{HEROES} OVA - Make It! Do-or-Die Survival Training, Part 2.mkv": (
            "sure",
            show,
            "series",
            0,
            2,
        ),
    }
    assert done.unsure == 0


def test_a_file_identified_on_its_own_goes_as_its_releases_other_seasons_do(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # "14" and "15" fit season 2 either way; season 7's folder says the pack counts straight
    # through, for a file identified later on its own too.
    credentials.save(paths, "tmdb", "a-test-key")
    files = [(2, 14), (2, 15), (7, 159)]
    library(conn, root, [f"{PACK}/{HEROES} Season 0{s}/{HEROES} - {n}.mkv" for s, n in files])
    identify(paths, conn, internet())
    ids = {Path(row["path"]).name: row["id"] for row in conn.execute("SELECT id, path FROM files")}
    owner = Identifier(paths, internet(), now=lambda: NOW)

    owner.choose(conn, ids[f"{HEROES} - 15.mkv"], 21459, Kind.EPISODE)

    assert placed(conn)[f"{HEROES} - 14.mkv"] == ("sure", "My Hero Academia", "series", 2, 1)
    assert placed(conn)[f"{HEROES} - 15.mkv"] == ("sure", "My Hero Academia", "series", 2, 2)


def test_the_owner_placing_one_file_of_a_folder_counted_straight_through_places_it_so(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # Alone, "20" in season 2's folder could be its 20th; the folder's "38" says it counts on
    # from season 1's 13.
    credentials.save(paths, "tmdb", "a-test-key")
    season = f"{PACK}/{HEROES} Season 02"
    library(conn, root, [f"{season}/{HEROES} - {n}.mkv" for n in (14, 20, 38)])
    identify(paths, conn, internet())
    ids = {Path(row["path"]).name: row["id"] for row in conn.execute("SELECT id, path FROM files")}
    owner = Identifier(paths, internet(), now=lambda: NOW)

    owner.choose(conn, ids[f"{HEROES} - 20.mkv"], 21459, Kind.EPISODE)

    assert placed(conn)[f"{HEROES} - 20.mkv"] == ("sure", "My Hero Academia", "series", 2, 7)


def test_a_film_is_its_own_title(paths: DataPaths, conn: sqlite3.Connection, root: Path):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Movies/Cowboy Bebop - The Movie (2001).mkv"], minutes=115)

    identify(paths, conn, internet())

    assert placed(conn) == {
        "Cowboy Bebop - The Movie (2001).mkv": (
            "sure",
            "Cowboy Bebop: The Movie",
            "movie",
            None,
            None,
        )
    }


def test_without_a_key_anilist_numbers_the_episodes(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 150.mkv"])
    web = internet(tmdb=False)

    identify(paths, conn, web)

    assert placed(conn) == {"Dragon Ball Z - 150.mkv": ("sure", "Dragon Ball Z", "series", 1, 150)}
    title = conn.execute("SELECT * FROM titles").fetchone()
    assert (title["tmdb_id"], title["anilist_id"]) == (None, 813)
    assert conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 291
    assert all(path.startswith("POST https://graphql") for path in web.paths())


def test_without_a_key_a_show_still_airing_lists_what_has_aired(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["One Piece/One Piece - 1000.mkv"])

    identify(paths, conn, internet(tmdb=False))

    row = conn.execute("SELECT id, airing FROM titles").fetchone()
    episodes = conn.execute("SELECT COUNT(*), COUNT(aired) FROM episodes").fetchone()
    assert (row["airing"], tuple(episodes)) == (1, (1180, 0))  # aired so far, never dated
    found = title(conn, row["id"], NOW.date())
    assert found is not None
    assert found.gaps is not None
    assert (len(found.gaps.missing), len(found.gaps.upcoming)) == (1179, 0)


def test_a_show_still_airing_is_saved_from_what_anilist_says_now(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["One Piece/One Piece - 1000.mkv"])
    identify(paths, conn, internet(tmdb=False))  # the search is kept a week
    with conn:
        conn.execute("DELETE FROM titles")
        conn.execute("UPDATE files SET identified_at = NULL, title_id = NULL")

    identify(paths, conn, internet(tmdb=False, airing={21: 1183}))

    assert conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 1182


def test_a_scan_leaves_a_list_from_anilist_until_its_due(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["One Piece/One Piece - 1000.mkv"])
    identify(paths, conn, internet(tmdb=False))
    library(conn, root, ["One Piece/One Piece - 1001.mkv"])
    web = internet(tmdb=False, airing={21: 1185})

    identify(paths, conn, web)  # within the hour

    assert conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 1180
    assert all("search" in str(asked.payload["variables"]) for asked in web.asked)


def test_a_list_anilist_cant_count_now_is_kept_as_it_was(conn: sqlite3.Connection):
    answer = json.loads((SAVED / "one-piece.json").read_text(encoding="utf-8"))
    one_piece = next(entry for entry in anime_list(answer) if entry.id == 21)
    save_anilist_title(conn, one_piece, NOW)

    save_anilist_title(conn, replace(one_piece, next_episode=None), NOW)

    assert conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] == 1180


def test_a_key_added_later_moves_what_anilist_alone_matched_into_tmdbs_seasons(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 150.mkv", "Old DVDs/VTS_01_1.VOB"])
    identify(paths, conn, internet(tmdb=False))
    [dvd] = [row[0] for row in conn.execute("SELECT id FROM files WHERE path LIKE '%.VOB'")]
    owner = Identifier(paths, internet(tmdb=False), now=lambda: NOW)
    owner.choose(conn, dvd, 813, Kind.EPISODE, episode=151)
    assert placed(conn)["VTS_01_1.VOB"] == ("sure", "Dragon Ball Z", "series", 1, 151)
    credentials.save(paths, "tmdb", "a-test-key")

    assert identify_again(conn) == 2
    identify(paths, conn, internet())

    assert placed(conn) == {
        "Dragon Ball Z - 150.mkv": ("sure", "Dragon Ball Z", "series", 5, 11),
        "VTS_01_1.VOB": ("sure", "Dragon Ball Z", "series", 5, 12),  # the owner's choice
    }
    homes = conn.execute(
        "SELECT DISTINCT t.tmdb_id, f.pinned FROM files f JOIN titles t ON t.id = f.title_id"
    ).fetchall()
    assert sorted(tuple(row) for row in homes) == [(12971, 0), (12971, 1)]


def test_a_key_added_later_keeps_the_part_and_the_run_the_owner_said(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = ["Old DVDs/VTS_01_1.VOB", "Old DVDs/VTS_02_1.VOB", "Old DVDs/Dragon Ball Z - 148.mkv"]
    library(conn, root, names)
    identify(paths, conn, internet(tmdb=False))
    named, one, two = (row[0] for row in conn.execute("SELECT id FROM files ORDER BY path"))
    owner = Identifier(paths, internet(tmdb=False), now=lambda: NOW)
    owner.choose(conn, one, 813, Kind.EPISODE, episode=151, part=2)
    owner.choose(conn, two, 813, Kind.EPISODE, episode=152, last=153)
    owner.choose(conn, named, 813, Kind.EPISODE, episode=148, last=149)  # its name says the first
    credentials.save(paths, "tmdb", "a-test-key")

    identify_again(conn)
    identify(paths, conn, internet())

    rows = conn.execute("SELECT season, episode, episode_end, part FROM files ORDER BY path")
    assert [tuple(row) for row in rows] == [(5, 9, 10, None), (5, 12, None, 2), (5, 13, 14, None)]


def test_a_key_added_later_finds_what_waited_without_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = ["Pokemon/Season 2/Pokemon - S02E01.mkv", "Movies/The Red Turtle (2016).mp4"]
    library(conn, root, names, minutes=24)
    identify(paths, conn, internet(tmdb=False))
    assert "sure" not in {matched for matched, *_ in placed(conn).values()}
    credentials.save(paths, "tmdb", "a-test-key")

    assert identify_again(conn) == 2
    identify(paths, conn, internet())

    assert placed(conn)["Pokemon - S02E01.mkv"] == ("sure", "Pokémon", "series", 2, 1)


def test_without_the_key_new_files_join_the_title_their_anime_has(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 001.mkv"])
    identify(paths, conn, internet())
    credentials.forget(paths, "tmdb")
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 150.mkv"])

    identify(paths, conn, internet(tmdb=False))

    assert placed(conn)["Dragon Ball Z - 150.mkv"] == ("sure", "Dragon Ball Z", "series", 5, 11)
    assert conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0] == 1


def test_a_name_kura_cant_match_waits_for_the_owner(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Downloads/Mystery Show - 03.mkv"])

    identify(paths, conn, internet())

    row = conn.execute("SELECT matched, title_id, guesses FROM files").fetchone()
    assert (row["matched"], row["title_id"], json.loads(row["guesses"])) == ("none", None, [])


def test_a_numbered_film_is_found_by_its_own_name(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    film = "Dragon Ball Z - Movie 03 - The Tree of Might (1990 BluRay - 1080p TRI AUDIO).mkv"
    library(conn, root, [f"DRAGON BALL Z (1989-2019)/2a. Movies (1989-2018)/{film}"], minutes=61)

    identify(paths, conn, internet(tmdb=False))

    assert placed(conn) == {film: ("sure", "Dragon Ball Z: The Tree of Might", "movie", None, None)}


def test_a_film_named_with_its_series_initials_is_found_by_them_written_out(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    film = "Dragon Ball Z - Movie 16 - DB Super BROLY, MangaUK Version (2018 BluRay - 1080p).mkv"
    library(conn, root, [f"DRAGON BALL Z (1989-2019)/2a. Movies (1989-2018)/{film}"], minutes=100)

    identify(paths, conn, internet(tmdb=False))

    assert placed(conn) == {film: ("sure", "Dragon Ball Super: Broly", "movie", None, None)}


def test_a_name_only_tmdb_knows_is_found_through_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Bola de Dragon Z/Bola de Dragon Z - 001.mkv"])  # its Spanish name
    web = internet()

    identify(paths, conn, web)

    assert placed(conn) == {"Bola de Dragon Z - 001.mkv": ("sure", "Dragon Ball Z", "series", 1, 1)}
    found = json.loads(conn.execute("SELECT guesses FROM files").fetchone()[0])
    assert found[0]["reasons"][0] == "TMDB knows it as Dragon Ball Z"
    assert all(guess["anilistId"] is not None for guess in found)  # AniList has it
    assert f"GET {TMDB}/tv/12971/alternative_titles" in web.paths()


def test_a_film_anilist_doesnt_list_is_found_on_tmdb_alone(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # The Red Turtle, a co-production of Studio Ghibli's, isn't on AniList at all.
    credentials.save(paths, "tmdb", "a-test-key")
    turtle = "The Red Turtle (2016).mp4"
    library(conn, root, [f"Movies/The Red Turtle (2016)/{turtle}"], minutes=80)

    done = identify(paths, conn, internet())

    assert placed(conn) == {turtle: ("sure", "The Red Turtle", "movie", None, None)}
    row = conn.execute("SELECT * FROM titles").fetchone()
    assert (row["tmdb_type"], row["tmdb_id"], row["anilist_id"]) == ("movie", 337703, None)
    assert conn.execute("SELECT anilist_id FROM files").fetchone()[0] is None
    [guess] = json.loads(conn.execute("SELECT guesses FROM files").fetchone()[0])
    assert (guess["anilistId"], guess["tmdbType"], guess["tmdbId"]) == (None, "movie", 337703)
    assert guess["reasons"][0] == "Only TMDB knows it"
    [shelved] = franchises(conn, NOW.date())  # a franchise of its own
    assert [found.name for found in shelved.titles] == ["The Red Turtle"]
    assert done.sure == 1


# The Red Turtle as AniList would list it, were it to.
LISTED_TURTLE = {
    "id": 99999,
    "title": {"english": "The Red Turtle", "romaji": "Red Turtle", "native": None},
    "format": "MOVIE",
    "episodes": 1,
    "duration": 80,
    "startDate": {"year": 2016, "month": 6, "day": 29},
    "status": "FINISHED",
}


def test_a_film_only_tmdb_knew_takes_the_anilist_entry_matched_to_it_later(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Movies/The Red Turtle (2016)/The Red Turtle (2016).mp4"], minutes=80)
    identify(paths, conn, internet())  # TMDB's alone
    [(file_id, title_id)] = conn.execute("SELECT id, title_id FROM files").fetchall()
    web = internet()
    web.answers[f"POST {ANILIST}"] = lambda asked: (
        {"data": {"Media": LISTED_TURTLE}}
        if "id" in cast("dict[str, object]", asked.payload["variables"])
        else {"data": {"Page": {"media": [LISTED_TURTLE]}}}
    )

    Identifier(paths, web, now=lambda: NOW).rematch(conn, title_id, file_id, 99999, Kind.MOVIE)

    row = conn.execute("SELECT t.id, t.anilist_id FROM titles AS t").fetchone()
    assert tuple(row) == (title_id, 99999)  # the same title, now AniList's too


def test_a_show_only_tmdb_knew_takes_the_anilist_entry_matched_to_it_later(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    dbz = catalog.show(DBZ_DETAILS)
    assert dbz is not None
    save_show(conn, dbz, TitleKind.SERIES, None, NOW)  # TMDB's alone, its list fresh
    library(conn, root, ["Dragon Ball Z (1989)/Dragon Ball Z - 001.mkv"])

    identify(paths, conn, internet())

    assert conn.execute("SELECT anilist_id FROM titles").fetchone()[0] == 813


def test_with_a_key_tmdb_turns_away_titles_wait_and_the_scan_says_why(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"Downloads/{name} Show - 03.mkv" for name in ("Mystery", "Other")])
    web = internet()
    web.answers[f"GET {TMDB}/search/tv"] = reply({"status_message": "Invalid API key"}, 401)

    done = identify(paths, conn, web)

    assert "TMDB couldn't be asked (TMDB didn't accept the key" in str(done.note)
    assert (done.sure, done.unsure) == (0, 0)
    assert {matched for matched, *_ in placed(conn).values()} == {None}


def test_a_special_its_shows_list_doesnt_name_is_found_by_its_own_name(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    special = "Cowboy Bebop - Special 07 - Yoseatsume Blues.mkv"  # the release's own count
    second = "Cowboy Bebop - Special 08 - Yoseatsume Blues 2.mkv"
    names = ("Cowboy Bebop - 01.mkv", special, second)
    library(conn, root, [f"Cowboy Bebop/{name}" for name in names])

    identify(paths, conn, internet())

    assert placed(conn) == {
        "Cowboy Bebop - 01.mkv": ("sure", "Cowboy Bebop", "series", 1, 1),
        special: ("sure", "Cowboy Bebop", "series", 0, 2),  # by the day it first aired
        second: ("unsure", None, None, None, None),  # it has no second
    }
    row = conn.execute("SELECT anilist_id FROM files WHERE path LIKE '%Special 07%'").fetchone()
    assert row["anilist_id"] == 4037


def test_a_special_its_shows_list_names_is_no_ovas_of_the_same_name(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    series = next(m for m in COWBOY_BEBOP["data"]["Page"]["media"] if m["id"] == 1)
    ova: object = {**YOSEATSUME, "title": series["title"], "synonyms": [], "episodes": 6}
    found: object = {"data": {"Page": {"media": [series, ova]}}}
    web = internet()
    web.answers[f"POST {ANILIST}"] = lambda asked: found
    web.answers[f"GET {TMDB}/tv/30991"] = tmdb_show(
        tv_details(
            30991,
            "Cowboy Bebop",
            (26,),
            first_aired=date(1998, 4, 3),
            specials=3,
            titles={(0, 2): "Yoseatsume Blues"},
        )
    )
    special = "Cowboy Bebop - Special 03 - Yoseatsume Blues.mkv"
    library(conn, root, [f"Downloads/{special}"])

    identify(paths, conn, web)

    assert placed(conn) == {special: ("sure", "Cowboy Bebop", "series", 0, 2)}
    assert conn.execute("SELECT anilist_id FROM files").fetchone()["anilist_id"] == 1


def test_a_series_anilist_writes_otherwise_is_asked_for_its_way(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = [
        "Dragonball.GT.01.Ein.fataler.Wunsch.mkv",
        "Dragonball.GT.02.Ein.blinder.Passagier.mkv",
        "Dragonball.GT.64.Das.grosse.Finale.mkv",
    ]
    library(conn, root, [f"DragonBall GT Remastered Uncut/{name}" for name in names], minutes=21)
    web = internet(tmdb=False)

    identify(paths, conn, web)

    assert placed(conn) == {
        names[0]: ("sure", "Dragon Ball GT", "series", 1, 1),
        names[1]: ("sure", "Dragon Ball GT", "series", 1, 2),
        names[2]: ("sure", "Dragon Ball GT", "series", 1, 64),
    }
    searched = [
        variables["search"]
        for asked in web.asked
        if "search" in (variables := cast("dict[str, object]", asked.payload["variables"]))
    ]
    assert searched == ["Dragonball GT", "Dragonball", "dragon ball gt"]


def test_a_special_numbered_past_a_shows_episodes_holds_up_none_of_them(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    # It has 26 episodes, and no such special.
    names = ("Cowboy Bebop - S00E27.mkv", "Cowboy Bebop - S01E01.mkv")
    library(conn, root, [f"Cowboy Bebop/{name}" for name in names])

    identify(paths, conn, internet())

    assert placed(conn) == {
        names[0]: ("unsure", None, None, None, None),
        names[1]: ("sure", "Cowboy Bebop", "series", 1, 1),
    }


def test_extras_are_marked_and_never_looked_up(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Cowboy Bebop/Extras/NCOP01.mkv"])
    web = internet()

    identify(paths, conn, web)

    assert placed(conn) == {"NCOP01.mkv": ("extra", None, None, None, None)}
    assert web.asked == []


def test_a_trailer_taken_for_an_episode_once_leaves_its_title_when_looked_up_again(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = ["Cowboy Bebop - S01E01.mkv", "Trailer 2.mkv"]
    library(conn, root, [f"TV/Cowboy Bebop (1998)/Season 01/{name}" for name in names])
    identify(paths, conn, internet())
    with conn:  # as an earlier Kura had it
        conn.execute(
            """UPDATE files SET matched = 'sure', confidence = 95, season = 1, episode = 2,
                      title_id = (SELECT id FROM titles), identified_at = NULL
               WHERE path LIKE '%Trailer 2.mkv'"""
        )

    identify(paths, conn, internet())

    assert placed(conn)["Trailer 2.mkv"] == ("extra", None, None, None, None)


def test_offline_the_files_wait_for_the_next_scan(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 001.mkv"])
    web = internet()
    web.offline = True

    done = identify(paths, conn, web)

    assert "Titles wait for the next scan: AniList couldn't be asked" in str(done.note)
    row = conn.execute("SELECT matched, identified_at FROM files").fetchone()
    assert (row["matched"], row["identified_at"]) == (None, None)


def _anilist_failing(failure: Reply | WebError, *names: str) -> FakeWeb:
    """The internet, but AniList answers `failure` to a search for any of these names."""
    web = internet()
    answer = cast("Callable[[Asked], object]", web.answers[f"POST {ANILIST}"])

    def failing(asked: Asked) -> object:
        variables = cast("dict[str, object]", asked.payload["variables"])
        if str(variables.get("search", "")).casefold() not in names:
            return answer(asked)
        if isinstance(failure, WebError):
            raise failure
        return failure

    web.answers[f"POST {ANILIST}"] = failing
    return web


def test_when_anilist_goes_away_what_it_told_goes_in(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = ("Cowboy Bebop - 01", "Dragon Ball Z - 001", "Trigun - 01", "A Show Of No Name - 01")
    library(conn, root, [f"Downloads/{name}.mkv" for name in names])
    away = _anilist_failing(WebError("Kura couldn't reach AniList."), "dragon ball z", "trigun")

    done = identify(paths, conn, away)

    assert "Titles wait for the next scan: AniList couldn't be asked" in str(done.note)
    assert (done.sure, done.unsure) == (1, 0)  # nothing's asked of the owner yet
    now = placed(conn)
    assert now["Cowboy Bebop - 01.mkv"] == ("sure", "Cowboy Bebop", "series", 1, 1)
    assert now["Dragon Ball Z - 001.mkv"][0] is None

    done = identify(paths, conn, internet())

    assert (done.sure, done.unsure, done.note) == (1, 2, None)
    assert placed(conn)["Dragon Ball Z - 001.mkv"] == ("sure", "Dragon Ball Z", "series", 1, 1)


def test_a_name_anilist_refuses_holds_up_no_other(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = ("A Show Of No Name - 01", "Cowboy Bebop - 01", "Dragon Ball Z - 001")
    library(conn, root, [f"Downloads/{name}.mkv" for name in names])
    refusing = _anilist_failing(reply({"errors": []}, status=400), "cowboy bebop")

    done = identify(paths, conn, refusing)

    assert "AniList couldn't be asked" in str(done.note)
    assert (done.sure, done.unsure) == (1, 2)
    now = placed(conn)
    assert now["Cowboy Bebop - 01.mkv"][0] == "none"  # the owner can say what it is meanwhile
    assert now["Dragon Ball Z - 001.mkv"] == ("sure", "Dragon Ball Z", "series", 1, 1)

    done = identify(paths, conn, internet())  # the next scan looks it up again

    assert (done.sure, done.unsure, done.note) == (1, 0, None)
    assert placed(conn)["Cowboy Bebop - 01.mkv"] == ("sure", "Cowboy Bebop", "series", 1, 1)


def test_a_show_tmdb_refuses_holds_up_no_other(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = ("Cowboy Bebop - 01", "Dragon Ball Z - 001")
    library(conn, root, [f"Downloads/{name}.mkv" for name in names])
    refusing = internet()
    refusing.answers[f"GET {TMDB}/tv/30991"] = reply({"status_message": "No."}, status=400)

    done = identify(paths, conn, refusing)

    assert "TMDB couldn't be asked" in str(done.note)
    now = placed(conn)
    assert now["Cowboy Bebop - 01.mkv"][0] == "unsure"
    assert now["Dragon Ball Z - 001.mkv"] == ("sure", "Dragon Ball Z", "series", 1, 1)
    identify(paths, conn, internet())
    assert placed(conn)["Cowboy Bebop - 01.mkv"] == ("sure", "Cowboy Bebop", "series", 1, 1)


def test_what_tmdb_couldnt_be_asked_about_is_looked_up_at_the_next_scan(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    turtle = "The Red Turtle (2016).mp4"  # AniList doesn't list it
    library(conn, root, ["Downloads/Cowboy Bebop - 01.mkv", f"Movies/{turtle}"], minutes=80)
    failing = internet()

    def no_answer(asked: Asked) -> object:
        raise WebError("Kura couldn't reach TMDB.")

    failing.answers[f"GET {TMDB}/search/movie"] = no_answer

    done = identify(paths, conn, failing)

    assert "Titles wait for the next scan: TMDB couldn't be asked" in str(done.note)
    assert placed(conn)[turtle][0] is None

    identify(paths, conn, internet())

    assert placed(conn)[turtle] == ("sure", "The Red Turtle", "movie", None, None)


def test_a_video_that_cant_be_looked_up_again_keeps_its_match(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Downloads/Cowboy Bebop - 01.mkv"])
    identify(paths, conn, internet())
    with conn:
        conn.execute("UPDATE files SET identified_at = NULL")  # as a new version may
    shutil.rmtree(paths.cache)

    done = identify(
        paths, conn, _anilist_failing(reply({"errors": []}, status=400), "cowboy bebop")
    )

    assert done.unsure == 0
    assert placed(conn)["Cowboy Bebop - 01.mkv"] == ("sure", "Cowboy Bebop", "series", 1, 1)


def test_a_special_that_cant_be_looked_up_holds_up_none_of_its_series(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    special = "Cowboy Bebop - Special 07 - Yoseatsume Blues.mkv"
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - 01.mkv", f"Cowboy Bebop/{special}"])
    refusal = reply({"errors": []}, status=400)

    done = identify(paths, conn, _anilist_failing(refusal, "cowboy bebop: yoseatsume blues"))

    assert "AniList couldn't be asked" in str(done.note)
    assert (done.sure, done.unsure) == (1, 1)
    assert placed(conn)["Cowboy Bebop - 01.mkv"][0] == "sure"
    assert placed(conn)[special][0] == "unsure"

    identify(paths, conn, internet())

    assert placed(conn)[special] == ("sure", "Cowboy Bebop", "series", 0, 2)


def test_two_series_specials_that_cant_be_looked_up_mean_the_service_is_away(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    shows = ("Cowboy Bebop", "Dragon Ball Z", "My Hero Academia")
    kinds = ("01", "Special 07 - The Lost Tape")
    library(conn, root, [f"{show}/{show} - {name}.mkv" for show in shows for name in kinds])
    unreachable = WebError("Kura couldn't reach AniList.")
    away = _anilist_failing(unreachable, *(f"{show}: the lost tape".casefold() for show in shows))

    done = identify(paths, conn, away)

    assert "AniList couldn't be asked" in str(done.note)
    assert (done.sure, done.unsure) == (2, 0)  # nothing's asked of the owner yet
    now = [placed(conn)[f"{show} - {name}.mkv"][0] for show in shows for name in kinds]
    assert now == ["sure", None, "sure", None, None, None]


def test_a_file_the_owner_placed_is_left_alone(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 001.mkv"])
    with conn:
        conn.execute("UPDATE files SET pinned = 1")
    web = internet()

    identify(paths, conn, web)

    assert web.asked == []
    assert conn.execute("SELECT matched FROM files").fetchone()[0] is None


def test_a_second_scan_asks_nobody_again(paths: DataPaths, conn: sqlite3.Connection, root: Path):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Dragon Ball Z/Dragon Ball Z - 001.mkv"])
    identify(paths, conn, internet())
    (root / "Dragon Ball Z" / "Dragon Ball Z - 002.mkv").write_bytes(b"new")
    [folder] = folders(conn)
    find_files(conn, folder, stamp=(NOW + timedelta(hours=1)).isoformat())
    for file_id, path in unread(conn):
        read_file(conn, file_id, path, lambda _: REPORT, now=NOW)
    web = internet()

    identify(paths, conn, web)

    assert placed(conn)["Dragon Ball Z - 002.mkv"] == ("sure", "Dragon Ball Z", "series", 1, 2)
    assert web.asked == []  # AniList's and TMDB's searches were kept; the episode list is fresh


def test_an_ova_goes_into_its_shows_specials_by_date(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - 01.mkv"])
    identify(paths, conn, internet())

    entries = json.loads((SAVED / "cowboy-bebop.json").read_text(encoding="utf-8"))
    yoseatsume = next(
        m for m in entries["data"]["Page"]["media"] if m["id"] == 4037
    )  # first aired 26 June 1998
    web = internet()
    web.answers[f"POST {ANILIST}"] = lambda asked: {"data": {"Page": {"media": [yoseatsume]}}}
    (root / "Cowboy Bebop" / "Cowboy Bebop - Yoseatsume Blues - OVA.mkv").write_bytes(b"ova")
    [folder] = folders(conn)
    find_files(conn, folder, stamp=(NOW + timedelta(hours=1)).isoformat())
    for file_id, path in unread(conn):
        read_file(conn, file_id, path, lambda _: REPORT, now=NOW)

    identify(paths, conn, web)

    assert placed(conn)["Cowboy Bebop - Yoseatsume Blues - OVA.mkv"] == (
        "sure",
        "Cowboy Bebop",
        "series",
        0,
        2,
    )


def test_an_ovas_numbered_files_go_into_its_shows_specials_not_its_episodes(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - 01.mkv"])
    identify(paths, conn, internet())
    web = internet()
    web.answers[f"POST {ANILIST}"] = lambda asked: {"data": {"Page": {"media": [YOSEATSUME]}}}
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - Yoseatsume Blues - 01.mkv"])

    identify(paths, conn, web)

    found = placed(conn)
    assert found["Cowboy Bebop - Yoseatsume Blues - 01.mkv"] == (
        "sure",
        "Cowboy Bebop",
        "series",
        0,
        2,
    )
    assert found["Cowboy Bebop - 01.mkv"] == ("sure", "Cowboy Bebop", "series", 1, 1)


def test_an_ova_goes_under_a_show_only_if_its_part_of_it(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - 01.mkv"])
    identify(paths, conn, internet())
    edges = YOSEATSUME["relations"]["edges"]
    crossover = {  # only its characters appear in Cowboy Bebop
        **YOSEATSUME,
        "relations": {"edges": [{**edge, "relationType": "CHARACTER"} for edge in edges]},
    }
    web = internet()
    web.answers[f"POST {ANILIST}"] = lambda asked: {"data": {"Page": {"media": [crossover]}}}
    library(conn, root, ["Cowboy Bebop/Cowboy Bebop - Yoseatsume Blues - 01.mkv"])

    identify(paths, conn, web)

    where = placed(conn)["Cowboy Bebop - Yoseatsume Blues - 01.mkv"]
    assert where[1:] != ("Cowboy Bebop", "series", 0, 2)


def test_the_same_episode_named_two_ways_isnt_a_clash(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(
        conn,
        root,
        [
            "Dragon Ball Z (1989)/Season 01/05.mkv",
            "Dragon Ball Z (1989)/Dragon Ball Z - S01E05.mkv",
            "Dragon Ball Z (1989)/Dragon Ball Z - 05.mkv",
        ],
    )

    identify(paths, conn, internet())

    assert set(placed(conn).values()) == {("sure", "Dragon Ball Z", "series", 1, 5)}


def test_the_owner_says_which_episode_when_its_name_doesnt(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Old DVDs/VTS_01_1.VOB"])
    identify(paths, conn, internet())
    [file_id] = [row[0] for row in conn.execute("SELECT id FROM files")]
    owner = Identifier(paths, internet(), now=lambda: NOW)

    with pytest.raises(UnplacedError, match="Which episode is it"):
        owner.choose(conn, file_id, 813, Kind.EPISODE)
    assert placed(conn)["VTS_01_1.VOB"] == ("none", None, None, None, None)

    assert owner.choose(conn, file_id, 813, Kind.EPISODE, episode=150) == 1
    assert placed(conn)["VTS_01_1.VOB"] == ("sure", "Dragon Ball Z", "series", 5, 11)


def _waiting(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, names: list[str], *, tmdb: bool = True
) -> tuple[Identifier, dict[str, int]]:
    """These files in Downloads, waiting for the owner, and the owner to choose for them."""
    if tmdb:
        credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"Downloads/{name}" for name in names])
    identify(paths, conn, internet(tmdb=tmdb))
    ids = {Path(row["path"]).name: row["id"] for row in conn.execute("SELECT id, path FROM files")}
    assert all(placed(conn)[name][0] != "sure" for name in names)
    return Identifier(paths, internet(tmdb=tmdb), now=lambda: NOW), ids


def test_the_owner_says_which_season_an_episode_is_in(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    names = ["[subs] ep08 final.mkv", "[subs] ep09 final.mkv", "[subs] S02E05 final.mkv"]
    owner, ids = _waiting(paths, conn, root, names)

    count = owner.choose(
        conn,
        ids["[subs] ep08 final.mkv"],
        813,
        Kind.EPISODE,
        also=[ids["[subs] ep09 final.mkv"], ids["[subs] S02E05 final.mkv"]],
        season=3,
    )

    assert count == 3
    found = placed(conn)
    assert found["[subs] ep08 final.mkv"] == ("sure", "Dragon Ball Z", "series", 3, 8)
    # Its look-alike says no season either: it's in the same one. The other says its own.
    assert found["[subs] ep09 final.mkv"] == ("sure", "Dragon Ball Z", "series", 3, 9)
    assert found["[subs] S02E05 final.mkv"] == ("sure", "Dragon Ball Z", "series", 2, 5)


def test_the_owners_season_counts_whatever_the_entrys_first_day_says(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    owner, ids = _waiting(paths, conn, root, ["[subs] ep08 final.mkv"])
    file_id = ids["[subs] ep08 final.mkv"]
    third = 100166  # My Hero Academia Season 3 on AniList

    owner.choose(conn, file_id, third, Kind.EPISODE)
    # Counted from the entry's first day, which TMDB's list here (a week an episode) has in
    # season 5.
    assert placed(conn)["[subs] ep08 final.mkv"][3:] == (5, 25)

    owner.choose(conn, file_id, third, Kind.EPISODE, season=3)
    assert placed(conn)["[subs] ep08 final.mkv"] == ("sure", "My Hero Academia", "series", 3, 8)


def test_a_season_or_episode_the_show_doesnt_have_is_asked_about(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    owner, ids = _waiting(paths, conn, root, ["[subs] ep08 final.mkv"])
    file_id = ids["[subs] ep08 final.mkv"]

    with pytest.raises(UnplacedError) as no_season:
        owner.choose(conn, file_id, 813, Kind.EPISODE, season=10)
    with pytest.raises(UnplacedError) as no_episode:
        owner.choose(conn, file_id, 813, Kind.EPISODE, episode=40, season=3)
    with pytest.raises(UnplacedError) as nowhere:
        owner.choose(conn, file_id, 813, Kind.EPISODE, episode=999)

    assert str(no_season.value) == "Which season is it? Dragon Ball Z has seasons 1 to 9."
    assert str(nowhere.value) == "Which episode is it? Dragon Ball Z has no episode 999."
    assert (
        str(no_episode.value) == "Which episode is it? Season 3 of Dragon Ball Z has 33 episodes."
    )
    assert placed(conn)["[subs] ep08 final.mkv"][0] != "sure"  # it still waits


def test_without_tmdb_each_season_is_an_anime_of_its_own(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    owner, ids = _waiting(paths, conn, root, ["[subs] ep08 final.mkv"], tmdb=False)
    file_id = ids["[subs] ep08 final.mkv"]

    with pytest.raises(UnplacedError) as first_season:
        owner.choose(conn, file_id, 21459, Kind.EPISODE, season=3)  # My Hero Academia
    owner.choose(conn, file_id, 100166, Kind.EPISODE, season=3)  # its Season 3

    assert str(first_season.value) == (
        "Which season is it? Kura knows My Hero Academia from AniList alone, where each season is"
        " an anime of its own: search for its season 3 and choose that."
    )
    assert placed(conn)["[subs] ep08 final.mkv"] == (
        "sure",
        "My Hero Academia Season 3",
        "series",
        1,
        8,
    )


def test_without_tmdb_a_later_seasons_files_arent_its_first_ones(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # On AniList alone, "My Hero Academia" is the first season, and has 13 episodes of its own.
    names = [f"My Hero Academia - S0{season}E0{n}.mkv" for season in (3, 4) for n in (5, 6)]
    library(conn, root, [f"My Hero Academia/{name}" for name in names])
    library(conn, root, ["My Hero Academia/My Hero Academia - S01E07.mkv"])
    identify(paths, conn, internet(tmdb=False))
    first = ("sure", "My Hero Academia", "series", 1, 7)

    assert [matched for matched, *_ in placed(conn).values()] == [*["unsure"] * 4, "sure"]
    assert placed(conn)["My Hero Academia - S01E07.mkv"] == first
    owner = Identifier(paths, internet(tmdb=False), now=lambda: NOW)
    waiting, *others = [row[0] for row in conn.execute("SELECT id FROM files ORDER BY id LIMIT 4")]
    with pytest.raises(UnplacedError) as no_season:
        owner.choose(conn, waiting, 21459, Kind.EPISODE)
    assert str(no_season.value) == (
        "Which season is it? Kura knows My Hero Academia from AniList alone, where each season is"
        " an anime of its own: search for its season 3 and choose that."
    )

    # Its Season 3 chosen for one file is the other one's of that season, and no other's.
    assert owner.choose(conn, waiting, 100166, Kind.EPISODE, also=others) == 2

    third = [("sure", "My Hero Academia Season 3", "series", 1, number) for number in (5, 6)]
    assert [placed(conn)[name] for name in names[:2]] == third
    assert [placed(conn)[name][0] for name in names[2:]] == ["unsure", "unsure"]


@pytest.mark.parametrize("tmdb", [True, False])
def test_a_season_folders_numbers_can_give_the_season_too(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, tmdb: bool
):
    if tmdb:
        credentials.save(paths, "tmdb", "a-test-key")
    names = [
        f"{show}/Season 1/{show} 1{n:02}.avi"
        for show in ("Cowboy Bebop", "Pokemon")
        for n in (1, 2, 26)
    ]
    library(conn, root, names)

    identify(paths, conn, internet(tmdb=tmdb))

    assert list(placed(conn).values()) == [
        ("sure", name, "series", 1, n) for name in ("Cowboy Bebop", "Pokémon") for n in (1, 2, 26)
    ]


def test_without_tmdb_a_long_anime_is_numbered_through_its_seasons(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    # AniList has the first five seasons of Pokémon as one anime of 276 episodes, and doesn't say
    # where each begins.
    library(conn, root, ["Pokemon/Season 5/Pokemon - S05E06.mkv"])
    identify(paths, conn, internet(tmdb=False))
    assert placed(conn)["Pokemon - S05E06.mkv"][0] == "unsure"
    owner = Identifier(paths, internet(tmdb=False), now=lambda: NOW)
    [file_id] = [row[0] for row in conn.execute("SELECT id FROM files")]

    with pytest.raises(UnplacedError) as which:
        owner.choose(conn, file_id, 527, Kind.EPISODE)
    owner.choose(conn, file_id, 527, Kind.EPISODE, episode=217)

    assert str(which.value) == (
        "Which episode of Pokémon is it, counted from its first? Kura knows it from AniList alone,"
        " which doesn't say where its season 5 begins. TMDB does: add your key in Settings."
    )
    assert placed(conn)["Pokemon - S05E06.mkv"] == ("sure", "Pokémon", "series", 1, 217)


def test_look_alikes_kura_cant_place_keep_waiting(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Downloads/[subs] ep03 final.mkv", "Downloads/[subs] ep999 final.mkv"])
    identify(paths, conn, internet())
    ids = {Path(row["path"]).name: row["id"] for row in conn.execute("SELECT id, path FROM files")}
    owner = Identifier(paths, internet(), now=lambda: NOW)

    count = owner.choose(
        conn,
        ids["[subs] ep03 final.mkv"],
        813,
        Kind.EPISODE,
        also=[ids["[subs] ep999 final.mkv"]],
    )

    assert count == 1
    assert placed(conn)["[subs] ep03 final.mkv"] == ("sure", "Dragon Ball Z", "series", 1, 3)
    assert placed(conn)["[subs] ep999 final.mkv"][0] != "sure"


def test_a_special_or_extra_kura_cant_number_still_belongs_to_its_show(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Old DVDs/VTS_02_1.VOB"])
    identify(paths, conn, internet())
    [file_id] = [row[0] for row in conn.execute("SELECT id FROM files")]

    Identifier(paths, internet(), now=lambda: NOW).choose(conn, file_id, 1, Kind.SPECIAL)

    assert placed(conn)["VTS_02_1.VOB"] == ("sure", "Cowboy Bebop", "series", 0, None)


def test_without_a_key_a_special_is_numbered_as_its_own_title(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    library(conn, root, ["Downloads/Yoseatsume Blues.mkv"])
    identify(paths, conn, internet(tmdb=False))
    [file_id] = [row[0] for row in conn.execute("SELECT id FROM files")]

    Identifier(paths, internet(tmdb=False), now=lambda: NOW).choose(
        conn, file_id, 4037, Kind.SPECIAL
    )

    assert placed(conn)["Yoseatsume Blues.mkv"] == (
        "sure",
        "Cowboy Bebop: Yoseatsume Blues",
        "special",
        1,
        1,
    )


def test_two_files_claiming_one_episode_with_different_numbers_wait_for_the_owner(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(
        conn,
        root,
        [
            "Dragon Ball Z/Dragon Ball Z - 040.mkv",  # straight through: season 2, episode 1
            "Dragon Ball Z/Season 02/Dragon Ball Z - 01.mkv",  # season 2, episode 1 by number
        ],
    )

    identify(paths, conn, internet())

    assert {row[0] for row in conn.execute("SELECT matched FROM files")} == {"unsure"}


def test_a_special_tmdb_keeps_among_its_films_is_still_a_special(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, ["Downloads/Pokemon - Mewtwo Returns (2000).mkv"], minutes=63)

    identify(paths, conn, special_as_a_film())

    # One video, as a film is, and called what AniList calls it.
    assert placed(conn) == {
        "Pokemon - Mewtwo Returns (2000).mkv": (
            "sure",
            "Pokémon: Mewtwo Returns",
            "special",
            None,
            None,
        )
    }
    found = conn.execute("SELECT tmdb_type, tmdb_id, anilist_id FROM titles").fetchall()
    assert [tuple(row) for row in found] == [("movie", MEWTWO_RETURNS[0], 1709)]
