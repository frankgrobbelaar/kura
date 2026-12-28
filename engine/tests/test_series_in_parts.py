"""Short series told in parts, whose videos say which part each is as a film's files do."""

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from kura import credentials, review
from kura.config import DataPaths
from kura.core.names import Kind
from kura.identify import Identifier
from tests.fake_web import Asked, FakeWeb
from tests.services import ANILIST, SAVED, TMDB, internet
from tests.shelf import NOW, identify, library
from tests.tmdb_data import tv_details, tv_search

BEBOP = json.loads((SAVED / "cowboy-bebop.json").read_text(encoding="utf-8"))
SPECIAL = next(m for m in BEBOP["data"]["Page"]["media"] if m["id"] == 4037)


def entry(number: int, name: str, kind: str, episodes: int, minutes: int, year: int) -> object:
    """An AniList entry with nothing related."""
    return {
        **SPECIAL,
        "id": number,
        "title": {"romaji": name, "english": name, "native": None},
        "synonyms": [],
        "format": kind,
        "episodes": episodes,
        "duration": minutes,
        "startDate": {"year": year, "month": 2, "day": 2},
        "relations": {"edges": []},
    }


FERRY = entry(91001, "Night Ferry", "OVA", 3, 45, 2001)
FILM = entry(91002, "Night Ferry", "MOVIE", 1, 118, 1988)
LOW_TIDE = entry(91003, "Low Tide", "TV", 12, 24, 2015)


def services(*entries: object) -> FakeWeb:
    """AniList and TMDB, with these entries found by every word asked for."""
    web = internet()

    def answer(asked: Asked) -> object:
        wanted = str(cast("dict[str, object]", asked.payload["variables"]).get("search", ""))
        found = [
            each
            for each in cast("list[dict[str, dict[str, str]]]", entries)
            if set(wanted.casefold().split()) <= set(each["title"]["romaji"].casefold().split())
        ]
        return {"data": {"Page": {"media": found}}}

    web.answers[f"POST {ANILIST}"] = answer
    show = tv_details(91001, "Night Ferry", (3,), first_aired=date(2001, 2, 2))
    web.answers[f"GET {TMDB}/tv/91001"] = show
    web.answers[f"GET {TMDB}/search/tv"] = lambda asked: tv_search(
        *([(91001, "Night Ferry", date(2001, 2, 2))] if "Ferry" in asked.query["query"] else [])
    )
    return web


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "Videos"


def placed(conn: sqlite3.Connection) -> dict[str, tuple[str, int, int] | None]:
    """Where each video sits, by its name without its ending: None for a waiting one."""
    rows = conn.execute(
        """SELECT f.path, f.season, f.episode, t.name FROM files f
           LEFT JOIN titles t ON t.id = f.title_id AND f.matched = 'sure'"""
    ).fetchall()
    return {
        Path(row["path"]).stem: (row["name"], row["season"], row["episode"])
        if row["name"]
        else None
        for row in rows
    }


@pytest.mark.parametrize("keyed", [True, False])
@pytest.mark.parametrize(
    ("name", "episode"),
    [
        ("Downloads/Night Ferry (1 of 3)", 1),
        ("Downloads/Night.Ferry.2of3.DVDRip.x264-GRP", 2),
        ("Downloads/Night.Ferry.Part.2.DVDRip.x264-GRP", 2),
        ("Downloads/[Group] Night Ferry - Part 3 [DVD]", 3),
        ("Downloads/[Group] Night Ferry OVA - Part 3 [DVD]", 3),
        ("Downloads/[Group] Night Ferry OVA Part 2 of 3 [DVD]", 2),
        ("Downloads/Night Ferry (2001) - Part 3", 3),
        ("Night Ferry/Part 1", 1),
        ("Night Ferry/OVA/Part 1", 1),
        ("Night Ferry (2001)/Part One", 1),
        ("Night Ferry (2001)/Night Ferry Part 1", 1),
    ],
)
def test_a_part_of_a_short_series_is_its_episode(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str, episode: int, keyed: bool
):
    if keyed:
        credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"{name}.mkv"], minutes=44)

    done = identify(paths, conn, services(FERRY))

    assert placed(conn) == {Path(name).name: ("Night Ferry", 1, episode)}
    assert done.unsure == 0


@pytest.mark.parametrize("name", ["Night Ferry - Part {}", "Night Ferry ({} of 3)"])
def test_all_of_its_parts_are_its_episodes(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = [name.format(part) for part in (1, 2, 3)]
    library(conn, root, [f"Downloads/{each}.mkv" for each in names], minutes=44)

    identify(paths, conn, services(FERRY))

    assert placed(conn) == {n: ("Night Ferry", 1, at) for at, n in enumerate(names, 1)}


@pytest.mark.parametrize(
    ("name", "minutes", "title"),
    [
        ("Night.Ferry.1of2.DVDRip.x264-GRP", 44, "Night Ferry"),  # the series has three
        ("Night Ferry - Part 4", 44, "Night Ferry"),
        ("Night Ferry - Part 1", 15, "Night Ferry"),  # a third of one, by its length
        ("Night Ferry CD1", 44, "Night Ferry"),
        ("Low Tide Special - Part 2", 24, "Low Tide"),  # a special in two files
    ],
)
def test_what_may_be_a_part_of_something_else_waits(
    paths: DataPaths, conn: sqlite3.Connection, root: Path, name: str, minutes: float, title: str
):
    credentials.save(paths, "tmdb", "a-test-key")
    library(conn, root, [f"Downloads/{name}.mkv"], minutes=minutes)

    assert identify(paths, conn, services(FERRY, LOW_TIDE)).sure == 0

    [file] = review.waiting(conn)
    assert file.guesses[0]["title"] == title


def test_a_part_beside_a_seasons_episodes_is_none_of_them(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    episodes = [f"Night Ferry - S01E0{number}" for number in (1, 2, 3)]
    folder, web = "Night Ferry/Season 1", services(FERRY)
    library(conn, root, [f"{folder}/{name}.mkv" for name in (*episodes, "Part 1")], minutes=44)
    identify(paths, conn, web)
    library(conn, root, [f"{folder}/Part 2.mkv"], minutes=44)

    identify(paths, conn, web)

    where = {name: ("Night Ferry", 1, at) for at, name in enumerate(episodes, 1)}
    assert placed(conn) == {**where, "Part 1": None, "Part 2": None}


def test_a_film_of_its_name_may_be_the_one_in_parts(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    waiting = [f"Night Ferry - Part {part}" for part in (1, 2, 3)]
    where = {
        **dict.fromkeys(waiting),
        "Night Ferry (2001) - Part 2": ("Night Ferry", 1, 2),
        "Night Ferry OVA - Part 3": ("Night Ferry", 1, 3),  # no film, it says
    }
    library(conn, root, [f"Downloads/{name}.mkv" for name in where], minutes=44)

    identify(paths, conn, services(FERRY, FILM))

    assert placed(conn) == where


def test_a_part_the_owner_says_is_a_series_is_that_episode(
    paths: DataPaths, conn: sqlite3.Connection, root: Path
):
    credentials.save(paths, "tmdb", "a-test-key")
    names = [f"Dragon Ball Z - Part {part}" for part in (2, 3)]
    library(conn, root, [f"Downloads/{name}.mkv" for name in names])
    identify(paths, conn, internet())
    ids = {Path(row["path"]).stem: row["id"] for row in conn.execute("SELECT id, path FROM files")}
    owner = Identifier(paths, internet(), now=lambda: NOW)

    chosen, also = ids[names[0]], [ids[names[1]]]
    assert owner.choose(conn, chosen, 813, Kind.EPISODE, also=also, season=2) == 2

    assert placed(conn) == {n: ("Dragon Ball Z", 2, at) for at, n in enumerate(names, 2)}
